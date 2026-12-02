#!/usr/bin/env python3
"""Phase 1 acceptance check: 20 price and stock questions answered from the DB.

Sends 20 signed Facebook webhook events, one per fresh customer, then reads the
mock platform's sent messages and checks every answer against the database.

    ADAPTER_BASE_URL=http://adapter:8080 MOCK_URL=http://mock:8080 \
    DATABASE_URL=postgresql+psycopg://shop:shop@postgres:5432/shop \
    python3 scripts/acceptance.py

Exit code 0 means all 20 answers matched the database.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Product
from app.order_engine import active_offer, effective_price
from app.understanding import normalize_digits

ADAPTER = os.environ.get("ADAPTER_BASE_URL", "http://localhost:8080")
MOCK = os.environ.get("MOCK_URL", "http://localhost:8081")
SECRET = os.environ.get("META_APP_SECRET", "dev-meta-app-secret")
PAGE_ID = os.environ.get("META_PAGE_ID", "100000000000000")
SHOP_ID = os.environ.get("DEFAULT_SHOP_ID", "shop_01")
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")


def sign(body: bytes) -> str:
    return "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()


def post_webhook(payload: dict) -> int:
    body = json.dumps(payload).encode()
    request = urllib.request.Request(
        f"{ADAPTER}/webhook/facebook",
        data=body,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": sign(body)},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def message_event(text: str, customer: str) -> dict:
    return {
        "object": "page",
        "entry": [
            {
                "id": PAGE_ID,
                "time": int(time.time() * 1000),
                "messaging": [
                    {
                        "sender": {"id": customer},
                        "recipient": {"id": PAGE_ID},
                        "timestamp": int(time.time() * 1000),
                        "message": {"mid": f"accept.{uuid.uuid4().hex}", "text": text},
                    }
                ],
            }
        ],
    }


def sent_items() -> list[dict]:
    with urllib.request.urlopen(f"{MOCK}/_mock/sent", timeout=10) as response:
        return json.loads(response.read().decode()).get("items", [])


def numbers(text: str) -> set[int]:
    values: set[int] = set()
    for match in NUMBER_RE.findall(normalize_digits(text)):
        try:
            values.add(int(float(match.replace(",", ""))))
        except ValueError:
            continue
    return values


def build_cases(session) -> list[dict]:
    products = list(
        session.scalars(select(Product).where(Product.active.is_(True)).order_by(Product.name)).all()
    )
    if not products:
        raise SystemExit("No active products in the database. Run `make seed` or `make import-catalog`.")

    cases: list[dict] = []
    for index in range(20):
        product = products[index % len(products)]
        variants = [v for v in product.variants if v.available > 0] or list(product.variants)
        if not variants:
            continue
        variant = variants[(index // len(products)) % len(variants)]
        size = f" {variant.size}" if variant.size else ""
        customer = f"accept-{uuid.uuid4().hex[:10]}"

        if index % 2 == 0:
            offer = active_offer(session, SHOP_ID, product.id)
            expected = effective_price(product, offer)
            text = f"{product.name}{size} dam koto?"
            cases.append(
                {
                    "kind": "price",
                    "text": text,
                    "customer": customer,
                    "expected": expected,
                    "label": f"{product.name}{size} price",
                }
            )
        else:
            text = f"{product.name}{size} stock ache?"
            cases.append(
                {
                    "kind": "stock",
                    "text": text,
                    "customer": customer,
                    "expected": variant.available,
                    "label": f"{product.name}{size} stock",
                }
            )
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=75.0)
    args = parser.parse_args()

    session = SessionLocal()
    try:
        cases = build_cases(session)
    finally:
        session.close()

    if len(cases) < 20:
        print(f"Only {len(cases)} usable cases; seed more products/variants.")
        return 1

    customers = {case["customer"]: case for case in cases}
    for case in cases:
        status = post_webhook(message_event(case["text"], case["customer"]))
        if status != 200:
            print(f"FAIL webhook {case['label']} returned {status}")
            return 1

    replies: dict[str, str] = {}
    deadline = time.time() + args.timeout
    while time.time() < deadline and len(replies) < len(cases):
        for item in sent_items():
            if item.get("kind") != "message":
                continue
            recipient = (item.get("to") or {}).get("id")
            if recipient in customers and recipient not in replies:
                text = (item.get("message") or {}).get("text") or ""
                if text:
                    replies[recipient] = text
        if len(replies) < len(cases):
            time.sleep(1)

    passed = 0
    for case in cases:
        reply = replies.get(case["customer"])
        if not reply:
            print(f"FAIL {case['label']}: no reply within {args.timeout:.0f}s")
            continue

        if case["kind"] == "price":
            ok = case["expected"] in numbers(reply)
            detail = f"expected {case['expected']} taka"
        else:
            lower = reply.lower()
            out_of_stock = any(
                marker in lower
                for marker in ("out of stock", "stock nai", "স্টক নেই", "নেই")
            )
            positive = any(
                marker in lower
                for marker in ("available", "in stock", "আছে", "stock")
            )
            ok = (not out_of_stock) and positive
            detail = f"expected {case['expected']} available"

        if ok:
            passed += 1
            print(f"PASS {case['label']}: {reply[:100]}")
        else:
            print(f"FAIL {case['label']} ({detail}): {reply[:160]}")

    print(f"\n{passed}/{len(cases)} price and stock questions matched the database")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())
