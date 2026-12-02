#!/usr/bin/env python3
"""Replay Facebook webhook events into the Universal Social Adapter.

Examples:
    python3 scripts/replay.py --scenario chat
    python3 scripts/replay.py --scenario comment --message "dam koto?"
    python3 scripts/replay.py --scenario button --payload confirm
    python3 scripts/replay.py --scenario load --count 25

The demo chat sends four short messages with a delay, so batching produces one
reply. Use `--delay 1` to see the quiet timer restart.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

ADAPTER = os.environ.get("ADAPTER_BASE_URL", "http://localhost:8080")
SECRET = os.environ.get("META_APP_SECRET", "dev-meta-app-secret")
PAGE_ID = os.environ.get("META_PAGE_ID", "100000000000000")
CUSTOMER = os.environ.get("REPLAY_CUSTOMER", "customer-1001")


def signed_headers(body: bytes) -> dict[str, str]:
    digest = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    return {
        "Content-Type": "application/json",
        "X-Hub-Signature-256": f"sha256={digest}",
    }


def post(payload: dict, channel: str = "facebook") -> int:
    body = json.dumps(payload).encode()
    request = urllib.request.Request(
        f"{ADAPTER}/webhook/{channel}",
        data=body,
        headers=signed_headers(body),
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def message_event(text: str, mid: str | None = None, quick_reply: str | None = None) -> dict:
    message: dict = {"mid": mid or f"m.{uuid.uuid4().hex}", "text": text}
    if quick_reply:
        message["quick_reply"] = {"payload": quick_reply, "text": text}
    return {
        "object": "page",
        "entry": [
            {
                "id": PAGE_ID,
                "time": int(time.time() * 1000),
                "messaging": [
                    {
                        "sender": {"id": CUSTOMER},
                        "recipient": {"id": PAGE_ID},
                        "timestamp": int(time.time() * 1000),
                        "message": message,
                    }
                ],
            }
        ],
    }


def comment_event(text: str) -> dict:
    return {
        "object": "page",
        "entry": [
            {
                "id": PAGE_ID,
                "time": int(time.time()),
                "changes": [
                    {
                        "field": "feed",
                        "value": {
                            "item": "comment",
                            "verb": "add",
                            "comment_id": f"c.{uuid.uuid4().hex[:10]}",
                            "post_id": f"{PAGE_ID}_100",
                            "from": {"id": CUSTOMER, "name": "Test Customer"},
                            "message": text,
                            "created_time": int(time.time()),
                        },
                    }
                ],
            }
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenario",
        default="chat",
        choices=["chat", "comment", "button", "duplicate", "load", "text"],
    )
    parser.add_argument("--message", default="Hi")
    parser.add_argument("--payload", default="confirm")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--delay", type=float, default=1.0)
    parser.add_argument("--customer", default=None)
    args = parser.parse_args()

    global CUSTOMER
    if args.customer:
        CUSTOMER = args.customer

    if args.scenario == "chat":
        for text in ["Hi", "black polo", "M size ache?", "dam koto?"]:
            print(text, "->", post(message_event(text)))
            time.sleep(args.delay)
    elif args.scenario == "text":
        print(args.message, "->", post(message_event(args.message)))
    elif args.scenario == "comment":
        print(args.message, "->", post(comment_event(args.message)))
    elif args.scenario == "button":
        print(args.payload, "->", post(message_event("Confirm", quick_reply=args.payload)))
    elif args.scenario == "duplicate":
        payload = message_event("duplicate me")
        first = post(payload)
        second = post(payload)
        print(f"first={first} second={second} (both 200, one message queued)")
    elif args.scenario == "load":
        for index in range(args.count):
            post(message_event(f"load message {index}"))
        print(f"sent {args.count} messages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
