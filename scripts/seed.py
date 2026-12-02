#!/usr/bin/env python3
"""Seed a demo shop: catalog, variants, delivery zones and an offer.

Usage:
    PYTHONPATH=agent python3 scripts/seed.py
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.db import SessionLocal, init_db
from app.models import Channel, DeliveryZone, Offer, Product, Shop, Variant
from app.shop_config import apply_from_file

SHOP_ID = "shop_01"

PRODUCTS = [
    {
        "name": "Black Polo",
        "other_names": ["কালো পোলো", "kalo polo", "black polo shirt"],
        "category": "T-shirts",
        "price": 850,
        "description": "Cotton polo, regular fit",
        "variants": [
            ("M", "Black", 12),
            ("L", "Black", 8),
            ("XL", "Black", 4),
            ("M", "Navy", 6),
        ],
    },
    {
        "name": "Oversized T-shirt",
        "other_names": ["oversize tee", "ওভারসাইজ টি-শার্ট"],
        "category": "T-shirts",
        "price": 650,
        "description": "Heavy cotton, drop shoulder",
        "variants": [
            ("M", "White", 10),
            ("L", "White", 10),
            ("L", "Grey", 5),
        ],
    },
    {
        "name": "Cotton Panjabi",
        "other_names": ["পাঞ্জাবি", "panjabi"],
        "category": "Panjabi",
        "price": 1450,
        "description": "Summer cotton panjabi",
        "variants": [
            ("M", "White", 6),
            ("L", "White", 6),
            ("L", "Blue", 3),
        ],
    },
]


def main() -> None:
    init_db()
    session = SessionLocal()
    try:
        if not apply_from_file(session=session):
            shop = session.get(Shop, SHOP_ID)
            if shop is None:
                shop = Shop(
                    id=SHOP_ID,
                    name="Demo Shop",
                    settings={
                        "currency": "BDT",
                        "batch_mode": "normal",
                        "cod_only": True,
                        "handoff_level": 4,
                        "reply_window_hours": 24,
                    },
                    style={
                        "preset": "friendly_balanced",
                        "max_sentences": 4,
                        "greeting": "Assalamu Alaikum",
                        "shop_name": "Demo Shop",
                        "use_name_in_greeting": True,
                        "address_style": "vaiya_apu",
                    },
                )
                session.add(shop)

        if session.scalar(select(Channel).where(Channel.shop_id == SHOP_ID)) is None:
            session.add(
                Channel(
                    shop_id=SHOP_ID,
                    type="facebook",
                    profile_version=1,
                    credentials_ref="secret://shop/facebook_page_token",
                    status="connected",
                )
            )

        for data in PRODUCTS:
            existing = session.scalar(
                select(Product).where(
                    Product.shop_id == SHOP_ID, Product.name == data["name"]
                )
            )
            if existing is not None:
                continue
            product = Product(
                shop_id=SHOP_ID,
                name=data["name"],
                other_names=data["other_names"],
                category=data["category"],
                price=data["price"],
                description=data["description"],
                active=True,
            )
            for size, color, stock in data["variants"]:
                product.variants.append(
                    Variant(size=size, color=color, stock=stock, sold_by_assistant=0)
                )
            session.add(product)

        if session.scalar(select(DeliveryZone).where(DeliveryZone.shop_id == SHOP_ID)) is None:
            session.add_all(
                [
                    DeliveryZone(
                        shop_id=SHOP_ID,
                        zone="Inside Dhaka",
                        districts=["dhaka", "savar", "gazipur", "narayanganj"],
                        charge=80,
                        free_delivery_above=2000,
                    ),
                    DeliveryZone(
                        shop_id=SHOP_ID,
                        zone="Outside Dhaka",
                        districts=["chattogram", "sylhet", "khulna", "rajshahi", "barishal", "rangpur", "mymensingh"],
                        charge=130,
                        free_delivery_above=None,
                    ),
                ]
            )

        if session.scalar(select(Offer).where(Offer.shop_id == SHOP_ID)) is None:
            session.add(
                Offer(
                    shop_id=SHOP_ID,
                    name="Weekend Sale",
                    product_ref="All",
                    discount_type="percent",
                    value=10,
                    free_delivery=True,
                    minimum_order=1500,
                    start_date=datetime.now(timezone.utc) - timedelta(days=1),
                    end_date=datetime.now(timezone.utc) + timedelta(days=30),
                    active=True,
                )
            )

        session.commit()
        print(f"seeded {SHOP_ID}")
    finally:
        session.close()


if __name__ == "__main__":
    main()
