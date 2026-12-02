"""Basic Google Sheets sync (F36-F38, Phase 1 scope).

- Reads Products, Variants and Stock, Offers and Delivery Rules.
- Writes confirmed orders back to the Orders tab once.
- Invalid rows are skipped, reported and never reach customers.
- When Google is not configured the whole module is a no-op, so the slice runs
  from PostgreSQL alone.

Column mapping is by header name (case and spacing tolerant), so owners can use
their own column names as the docs allow.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .conversation import get_shop
from .crypto import decrypt
from .db import SessionLocal
from .models import AuditLog, DeliveryZone, Offer, Order, Product, Variant

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

ALIASES = {
    "product id": "product_id",
    "product name": "name",
    "name": "name",
    "other names": "other_names",
    "category": "category",
    "price": "price",
    "description": "description",
    "image": "image_ref",
    "active": "active",
    "product id or name": "product_ref",
    "size": "size",
    "color": "color",
    "stock": "stock",
    "offer name": "offer_name",
    "discount type": "discount_type",
    "value": "value",
    "free delivery": "free_delivery",
    "minimum order": "minimum_order",
    "zone": "zone",
    "start date": "start_date",
    "end date": "end_date",
    "districts or areas": "districts",
    "charge": "charge",
    "free delivery above": "free_above",
}


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def _truthy(value: Any) -> bool:
    return _norm(str(value)) in {"yes", "true", "1", "active", "y"}


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(float(str(value).replace(",", "").strip()))
    except (TypeError, ValueError):
        return default


def _date(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    for parser in (
        datetime.fromisoformat,
        lambda item: datetime.strptime(item, "%Y-%m-%d"),
        lambda item: datetime.strptime(item, "%d/%m/%Y"),
        lambda item: datetime.strptime(item, "%Y/%m/%d"),
    ):
        try:
            parsed = parser(text)
        except ValueError:
            continue
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def _sheet_rows(values: list[list[Any]]) -> list[dict[str, Any]]:
    if not values:
        return []
    headers = [_norm(h) for h in values[0]]
    rows: list[dict[str, Any]] = []
    for raw in values[1:]:
        if not any(str(cell).strip() for cell in raw):
            continue
        row: dict[str, Any] = {}
        for index, header in enumerate(headers):
            key = ALIASES.get(header, header)
            row[key] = raw[index] if index < len(raw) else ""
        rows.append(row)
    return rows


class Sheets:
    """Minimal wrapper around the Google Sheets API."""

    def __init__(self, service_account_file: str, spreadsheet_id: str) -> None:
        from google.oauth2.service_account import Credentials
        from googleapiclient.discovery import build

        credentials = Credentials.from_service_account_file(
            service_account_file, scopes=SCOPES
        )
        self.service = build("sheets", "v4", credentials=credentials, cache_discovery=False)
        self.spreadsheet_id = spreadsheet_id

    def read(self, tab: str) -> list[dict[str, Any]]:
        result = (
            self.service.spreadsheets()
            .values()
            .get(spreadsheetId=self.spreadsheet_id, range=f"{tab}!A1:Z2000")
            .execute()
        )
        return _sheet_rows(result.get("values", []))

    def append(self, tab: str, rows: list[list[Any]]) -> None:
        if not rows:
            return
        self.service.spreadsheets().values().append(
            spreadsheetId=self.spreadsheet_id,
            range=f"{tab}!A1",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": rows},
        ).execute()


def _client() -> tuple[Sheets | None, Sheets | None]:
    if not settings.google_service_account_file or not os.path.exists(
        settings.google_service_account_file
    ):
        return None, None
    catalog = (
        Sheets(settings.google_service_account_file, settings.google_catalog_sheet_id)
        if settings.google_catalog_sheet_id
        else None
    )
    orders = (
        Sheets(settings.google_service_account_file, settings.google_orders_sheet_id)
        if settings.google_orders_sheet_id
        else None
    )
    return catalog, orders


def _report(session: Session, kind: str, detail: dict[str, Any]) -> None:
    session.add(
        AuditLog(shop_id=settings.default_shop_id, actor="google_sync", action=kind, detail=detail)
    )


def _sync_products(
    session: Session, shop_id: str, catalog: Sheets
) -> tuple[int, list[str]]:
    errors: list[str] = []
    updated = 0

    rows = catalog.read("Products")
    for index, row in enumerate(rows, start=2):
        name = str(row.get("name") or "").strip()
        price = _int(row.get("price"), -1)
        if not name:
            errors.append(f"Products row {index}: missing product name")
            continue
        if price < 0:
            errors.append(f"Products row {index}: missing or invalid price")
            continue

        product = session.scalar(
            select(Product).where(Product.shop_id == shop_id, Product.name == name)
        )
        if product is None:
            product = Product(shop_id=shop_id, name=name)
            session.add(product)
        product.other_names = [
            part.strip()
            for part in str(row.get("other_names") or "").split(",")
            if part.strip()
        ]
        product.category = str(row.get("category") or "") or None
        product.price = price
        product.description = str(row.get("description") or "") or None
        product.image_ref = str(row.get("image_ref") or "") or None
        product.active = _truthy(row.get("active", "yes"))
        updated += 1

    stock_rows = catalog.read("Variants and Stock")
    for index, row in enumerate(stock_rows, start=2):
        reference = str(row.get("product_ref") or "").strip()
        stock = _int(row.get("stock"), -1)
        if not reference:
            errors.append(f"Variants row {index}: missing product id or name")
            continue
        if stock < 0:
            errors.append(f"Variants row {index}: missing or invalid stock")
            continue

        product = session.scalar(
            select(Product).where(
                Product.shop_id == shop_id,
                (Product.id == reference) | (Product.name == reference),
            )
        )
        if product is None:
            errors.append(f"Variants row {index}: unknown product {reference}")
            continue

        size = str(row.get("size") or "").strip() or None
        color = str(row.get("color") or "").strip() or None
        variant = next(
            (
                item
                for item in product.variants
                if (item.size or None) == size and (item.color or None) == color
            ),
            None,
        )
        if variant is None:
            variant = Variant(product=product, size=size, color=color)
            session.add(variant)
        variant.stock = stock
        updated += 1

    return updated, errors


def _sync_offers(session: Session, shop_id: str, catalog: Sheets) -> tuple[int, list[str]]:
    errors: list[str] = []
    updated = 0
    for index, row in enumerate(catalog.read("Offers"), start=2):
        name = str(row.get("offer_name") or "").strip()
        if not name:
            errors.append(f"Offers row {index}: missing offer name")
            continue
        start_text = str(row.get("start_date") or "").strip()
        end_text = str(row.get("end_date") or "").strip()
        start = _date(start_text)
        end = _date(end_text)
        if start_text and start is None:
            errors.append(f"Offers row {index}: invalid start date {start_text}")
            continue
        if end_text and end is None:
            errors.append(f"Offers row {index}: invalid end date {end_text}")
            continue
        offer = session.scalar(
            select(Offer).where(Offer.shop_id == shop_id, Offer.name == name)
        )
        if offer is None:
            offer = Offer(shop_id=shop_id, name=name)
            session.add(offer)
        offer.product_ref = str(row.get("product_ref") or "All").strip()
        offer.discount_type = _norm(str(row.get("discount_type") or "percent")).replace(
            " ", "_"
        )
        offer.value = float(_int(row.get("value"), 0))
        offer.free_delivery = _truthy(row.get("free_delivery"))
        offer.minimum_order = _int(row.get("minimum_order"), 0)
        offer.zone = str(row.get("zone") or "") or None
        offer.start_date = start
        offer.end_date = end
        offer.active = _truthy(row.get("active", "yes"))
        updated += 1
    return updated, errors


def _sync_zones(session: Session, shop_id: str, catalog: Sheets) -> tuple[int, list[str]]:
    errors: list[str] = []
    updated = 0
    for index, row in enumerate(catalog.read("Delivery Rules"), start=2):
        zone_name = str(row.get("zone") or "").strip()
        if not zone_name:
            errors.append(f"Delivery Rules row {index}: missing zone")
            continue
        zone = session.scalar(
            select(DeliveryZone).where(
                DeliveryZone.shop_id == shop_id, DeliveryZone.zone == zone_name
            )
        )
        if zone is None:
            zone = DeliveryZone(shop_id=shop_id, zone=zone_name)
            session.add(zone)
        zone.districts = [
            part.strip().lower()
            for part in str(row.get("districts") or "").split(",")
            if part.strip()
        ]
        zone.charge = _int(row.get("charge"), 130)
        free_above = str(row.get("free_above") or "").strip()
        zone.free_delivery_above = _int(free_above) if free_above else None
        updated += 1
    return updated, errors


def _write_orders(session: Session, shop_id: str, orders_sheet: Sheets) -> int:
    rows = session.scalars(
        select(Order)
        .where(Order.shop_id == shop_id)
        .where(Order.status == "confirmed")
        .where(Order.sheet_synced.is_(False))
        .order_by(Order.created_at)
        .limit(50)
    ).all()
    if not rows:
        return 0

    values = []
    for order in rows:
        items = ", ".join(
            f"{item.quantity} x {item.product_name}"
            + (f" ({item.size})" if item.size else "")
            for item in order.items
        )
        courier = " ".join(
            part for part in (order.courier, order.tracking_id) if part
        )
        values.append(
            [
                order.id,
                order.created_at.strftime("%Y-%m-%d %H:%M") if order.created_at else "",
                (order.channel or "").capitalize(),
                order.name or "",
                decrypt(order.phone_enc) or "",
                decrypt(order.address_enc) or "",
                items,
                order.subtotal,
                order.delivery_charge,
                order.total,
                "Cash on Delivery" if order.payment_method == "cod" else order.payment_method,
                (order.payment_status or "").upper(),
                (order.status or "").capitalize(),
                order.call_result or "",
                courier,
                "",
            ]
        )

    orders_sheet.append("Orders", values)
    for order in rows:
        order.sheet_synced = True
    return len(rows)


_tasks: set[asyncio.Task] = set()


def write_orders_once() -> dict[str, Any]:
    """Write confirmed, not-yet-synced orders to the Orders tab (F38)."""
    _catalog, orders_sheet = _client()
    if orders_sheet is None:
        return {"status": "skipped", "reason": "orders sheet not configured"}

    session = SessionLocal()
    try:
        shop = get_shop(session, settings.default_shop_id)
        count = _write_orders(session, shop.id, orders_sheet)
        session.commit()
        if count:
            log.info("wrote %s order(s) to the Orders sheet", count)
        return {"status": "ok", "orders_written": count}
    except Exception as error:  # noqa: BLE001
        session.rollback()
        log.exception("order write-back failed")
        return {"status": "error", "error": str(error)[:400]}
    finally:
        session.close()


def schedule_order_write() -> None:
    """Run the write-back right after a confirmed order, without blocking."""
    if not settings.google_service_account_file or not settings.google_orders_sheet_id:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(asyncio.to_thread(write_orders_once))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def run_once() -> dict[str, Any]:
    catalog, orders_sheet = _client()
    if catalog is None and orders_sheet is None:
        return {"status": "skipped", "reason": "google not configured"}

    session = SessionLocal()
    result: dict[str, Any] = {"status": "ok", "updated": 0, "errors": [], "orders_written": 0}
    try:
        shop = get_shop(session, settings.default_shop_id)
        if catalog is not None:
            products, product_errors = _sync_products(session, shop.id, catalog)
            offers, offer_errors = _sync_offers(session, shop.id, catalog)
            zones, zone_errors = _sync_zones(session, shop.id, catalog)
            result["updated"] = products + offers + zones
            result["errors"] = product_errors + offer_errors + zone_errors
            if result["errors"]:
                _report(session, "google_sync_errors", {"errors": result["errors"][:50]})
        if orders_sheet is not None:
            result["orders_written"] = _write_orders(session, shop.id, orders_sheet)
        session.commit()
        return result
    except Exception as error:  # noqa: BLE001 - keep the last good DB copy
        session.rollback()
        log.exception("google sync failed")
        _report(session, "google_sync_failed", {"error": str(error)[:400]})
        session.commit()
        return {"status": "error", "error": str(error)[:400]}
    finally:
        session.close()


async def run_forever() -> None:
    interval = int(os.environ.get("GOOGLE_SYNC_INTERVAL", "300"))
    while True:
        try:
            result = await asyncio.to_thread(run_once)
            if result.get("status") != "skipped":
                log.info("google sync: %s", result)
        except Exception:  # noqa: BLE001
            log.exception("google sync loop failed")
        await asyncio.sleep(interval)
