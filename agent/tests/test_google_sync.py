"""Google Sheets catalog sync and order write-back (F36-F38) on SQLite."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import google_sync
from app.crypto import encrypt
from app.db import Base
from app.models import DeliveryZone, Offer, Order, OrderItem, Product, Shop, Variant


class FakeSheets:
    def __init__(self, data: dict[str, list[dict]] | None = None) -> None:
        self.data = data or {}
        self.appended: list[tuple[str, list[list]]] = []

    def read(self, tab: str) -> list[dict]:
        return self.data.get(tab, [])

    def append(self, tab: str, rows: list[list]) -> None:
        self.appended.append((tab, rows))


@pytest.fixture()
def session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = factory()
    try:
        yield db
    finally:
        db.close()


def build_shop(session) -> Shop:
    shop = Shop(id="shop_01", name="Demo", settings={}, style={})
    product = Product(shop_id=shop.id, name="Black Polo", price=850, active=True)
    product.variants.append(Variant(size="M", color="Black", stock=12))
    session.add_all([shop, product])
    session.commit()
    return shop


def test_products_sync_updates_price_and_skips_bad_rows(session):
    shop = build_shop(session)
    sheets = FakeSheets(
        {
            "Products": [
                {"name": "Black Polo", "price": "900", "active": "Yes"},
                {"name": "", "price": "100"},
                {"name": "Broken", "price": "not a number"},
            ],
            "Variants and Stock": [
                {"product_ref": "Black Polo", "size": "M", "color": "Black", "stock": "7"},
                {"product_ref": "", "size": "M", "stock": "3"},
            ],
        }
    )

    updated, errors = google_sync._sync_products(session, shop.id, sheets)

    product = session.query(Product).filter_by(name="Black Polo").one()
    assert product.price == 900
    assert product.variants[0].stock == 7
    assert updated == 2
    assert any("missing product name" in error for error in errors)
    assert any("invalid price" in error for error in errors)
    assert any("missing product id or name" in error for error in errors)


def test_offers_and_zones_sync(session):
    shop = build_shop(session)
    sheets = FakeSheets(
        {
            "Offers": [
                {
                    "offer_name": "Weekend",
                    "product_ref": "All",
                    "discount_type": "Percent",
                    "value": "10",
                    "free_delivery": "Yes",
                    "minimum_order": "1500",
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-31",
                }
            ],
            "Delivery Rules": [
                {
                    "zone": "Inside Dhaka",
                    "districts": "Dhaka, Savar",
                    "charge": "80",
                    "free_above": "2000",
                }
            ],
        }
    )

    offers, offer_errors = google_sync._sync_offers(session, shop.id, sheets)
    zones, zone_errors = google_sync._sync_zones(session, shop.id, sheets)

    assert offers == 1 and not offer_errors
    assert zones == 1 and not zone_errors
    offer = session.query(Offer).one()
    assert offer.free_delivery is True
    assert offer.start_date is not None and offer.end_date is not None
    zone = session.query(DeliveryZone).one()
    assert zone.districts == ["dhaka", "savar"]
    assert zone.free_delivery_above == 2000


def build_order(session, shop: Shop) -> Order:
    order = Order(
        id="ORD-TEST01",
        shop_id=shop.id,
        customer_id="cust_1",
        conversation_id="shop_01:facebook:cust_1",
        channel="facebook",
        draft_key="draft-1",
        status="confirmed",
        payment_method="cod",
        payment_status="cod",
        subtotal=850,
        delivery_charge=80,
        total=930,
        name="Rahim",
        phone_enc=encrypt("01712345678"),
        address_enc=encrypt("House 12, Mirpur, Dhaka"),
        created_at=datetime(2026, 12, 2, 10, 30, tzinfo=timezone.utc),
    )
    order.items.append(
        OrderItem(product_name="Black Polo", size="M", color="Black", quantity=1, unit_price=850)
    )
    session.add(order)
    session.commit()
    return order


def test_order_write_back_matches_template_and_runs_once(session):
    shop = build_shop(session)
    order = build_order(session, shop)
    sheets = FakeSheets()

    assert google_sync._write_orders(session, shop.id, sheets) == 1
    assert len(sheets.appended) == 1
    tab, rows = sheets.appended[0]
    assert tab == "Orders"
    row = rows[0]
    assert row == [
        "ORD-TEST01",
        "2026-12-02 10:30",
        "Facebook",
        "Rahim",
        "01712345678",
        "House 12, Mirpur, Dhaka",
        "1 x Black Polo (M)",
        850,
        80,
        930,
        "Cash on Delivery",
        "COD",
        "Confirmed",
        "",
        "",
        "",
    ]
    session.commit()
    assert order.sheet_synced is True

    # The same order is never written twice.
    assert google_sync._write_orders(session, shop.id, sheets) == 0
    assert len(sheets.appended) == 1


def test_write_orders_once_is_skipped_without_google(monkeypatch):
    monkeypatch.setattr(google_sync, "_client", lambda: (None, None))
    assert google_sync.write_orders_once()["status"] == "skipped"


def test_schedule_order_write_is_a_noop_without_config(monkeypatch):
    monkeypatch.setattr(google_sync.settings, "google_service_account_file", "")
    monkeypatch.setattr(google_sync.settings, "google_orders_sheet_id", "")
    # Must not raise even when no event loop is running.
    google_sync.schedule_order_write()
