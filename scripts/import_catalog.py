#!/usr/bin/env python3
"""Import the owner's catalog from CSV files (F25: Sheets or CSV).

The CSV headers use the same names as the Google Sheet templates (doc 19), so
the same files can be used for either path:

    catalog/
      products.csv        Product Name, Other Names, Category, Price, ...
      variants.csv        Product ID or Name, Size, Color, Stock
      offers.csv          Offer Name, Product ID or Name, Discount Type, ...
      delivery_rules.csv  Zone, Districts or Areas, Charge, Free Delivery Above

Usage:
    PYTHONPATH=agent python3 scripts/import_catalog.py --dir catalog
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from app.conversation import get_shop
from app.db import SessionLocal, init_db
from app.google_sync import _sheet_rows, _sync_offers, _sync_products, _sync_zones

FILES = {
    "Products": "products.csv",
    "Variants and Stock": "variants.csv",
    "Offers": "offers.csv",
    "Delivery Rules": "delivery_rules.csv",
}


class CsvCatalog:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def read(self, tab: str) -> list[dict]:
        path = self.directory / FILES[tab]
        if not path.exists():
            return []
        with path.open(newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
        return _sheet_rows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", default="catalog", help="directory with the CSV files")
    parser.add_argument("--shop", default="shop_01")
    args = parser.parse_args()

    directory = Path(args.dir)
    if not directory.is_dir():
        print(f"not a directory: {directory}")
        return 2

    init_db()
    session = SessionLocal()
    try:
        shop = get_shop(session, args.shop)
        catalog = CsvCatalog(directory)
        products, product_errors = _sync_products(session, shop.id, catalog)
        offers, offer_errors = _sync_offers(session, shop.id, catalog)
        zones, zone_errors = _sync_zones(session, shop.id, catalog)
        session.commit()

        errors = product_errors + offer_errors + zone_errors
        print(f"imported {products + offers + zones} rows")
        for error in errors:
            print(f"skipped: {error}")
        return 0 if not errors else 1
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
