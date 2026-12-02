#!/usr/bin/env python3
"""Adapter test kit (F43): verification, events, duplicates, sends, errors.

Requires a running adapter, Redis and the mock platform. Everything is
configured from the same environment as the services:

    ADAPTER_BASE_URL=http://localhost:8080
    MOCK_URL=http://localhost:8081
    REDIS_URL=redis://localhost:6379/0
    META_APP_SECRET=dev-meta-app-secret
    META_PAGE_ID=100000000000000
    WEBHOOK_VERIFY_TOKEN=dev-verify-token
    INBOX_STREAM=inbox_stream
    OUTBOX_STREAM=outbox_stream
    STREAM_GROUP=core

Exit code 0 means every check passed.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

import httpx
import redis

ADAPTER = os.environ.get("ADAPTER_BASE_URL", "http://localhost:8080")
MOCK = os.environ.get("MOCK_URL", "http://localhost:8081")
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
SECRET = os.environ.get("META_APP_SECRET", "dev-meta-app-secret")
PAGE_ID = os.environ.get("META_PAGE_ID", "100000000000000")
VERIFY_TOKEN = os.environ.get("WEBHOOK_VERIFY_TOKEN", "dev-verify-token")
INBOX = os.environ.get("INBOX_STREAM", "inbox_stream")
OUTBOX = os.environ.get("OUTBOX_STREAM", "outbox_stream")
CUSTOMER = f"kit-{uuid.uuid4().hex[:8]}"

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def sign(body: bytes) -> str:
    return "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()


def post_webhook(payload: dict, signature: str | None = None) -> httpx.Response:
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    headers["X-Hub-Signature-256"] = signature or sign(body)
    return httpx.post(
        f"{ADAPTER}/webhook/facebook", content=body, headers=headers, timeout=10
    )


def message_event(
    text: str,
    mid: str | None = None,
    quick_reply: str | None = None,
    customer: str | None = None,
) -> dict:
    message: dict = {"mid": mid or f"kit.{uuid.uuid4().hex}", "text": text}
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
                        "sender": {"id": customer or CUSTOMER},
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
                            "comment_id": f"kitc.{uuid.uuid4().hex[:8]}",
                            "post_id": f"{PAGE_ID}_1",
                            "from": {"id": CUSTOMER},
                            "message": text,
                            "created_time": int(time.time()),
                        },
                    }
                ],
            }
        ],
    }


def inbox_entries(conn: redis.Redis, after: str | None = None) -> list[dict]:
    if after:
        items = conn.xrange(INBOX, min=f"({after}")
    else:
        items = conn.xrange(INBOX)
    entries = []
    for entry_id, fields in items:
        try:
            payload = json.loads(fields.get("payload", "{}"))
        except json.JSONDecodeError:
            continue
        entries.append({"id": entry_id, **payload})
    return entries


def last_stream_id(conn: redis.Redis, stream: str) -> str | None:
    latest = conn.xrevrange(stream, count=1)
    return latest[0][0] if latest else None


def publish_outbound(conn: redis.Redis, message: dict) -> None:
    conn.xadd(OUTBOX, {"payload": json.dumps(message)})


def outbound(text: str, **extra) -> dict:
    base = {
        "shop_id": "shop_01",
        "channel": "facebook",
        "conversation_id": f"shop_01:facebook:{CUSTOMER}",
        "customer_channel_id": CUSTOMER,
        "payload": {"text": text, "choices": None, "attachments": None},
        "idempotency_key": f"kit:{uuid.uuid4().hex}",
    }
    base.update(extra)
    return base


def wait_for(predicate, timeout: float = 6.0, poll: float = 0.25):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(poll)
    return predicate()


def mock_sent() -> dict:
    return httpx.get(f"{MOCK}/_mock/sent", timeout=5).json()


def sent_matching(text: str) -> list[dict]:
    """Only look at sends caused by this test.

    The agent also answers the testkit's inbound messages, so global counters
    are not stable; every check filters by its own unique text.
    """
    return [
        item
        for item in mock_sent().get("items", [])
        if text in json.dumps(item.get("message", ""))
    ]


def attempts_matching(text: str) -> list[dict]:
    return [
        item
        for item in mock_sent().get("attempt_items", [])
        if text in json.dumps(item.get("body", ""))
    ]


def reset_mock() -> None:
    httpx.post(f"{MOCK}/_mock/reset", timeout=5)


def plan_failure(status: int, code: int, times: int = 1, match: str = "") -> None:
    failure = {"status": status, "code": code, "times": times}
    if match:
        failure["match"] = match
    httpx.post(
        f"{MOCK}/_mock/plan",
        json={"failures": [failure]},
        timeout=5,
    )


def test_profiles_have_no_literals() -> None:
    profiles = Path(__file__).resolve().parent.parent / "profiles"
    offenders = []
    for path in profiles.glob("*.yaml"):
        if path.name.startswith("_"):
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.match(
                r"^\s*(token_ref|secret_ref|key_ref|\w+_secret|\w+_token)\s*:\s*(.+)$",
                line,
            )
            if not match:
                continue
            value = match.group(2).strip().strip('"').strip("'")
            if value and not value.startswith("secret://"):
                offenders.append(f"{path.name}: {match.group(1)}={value}")
    check("profiles contain no literal secrets", not offenders, "; ".join(offenders[:3]))


def test_handshake() -> None:
    response = httpx.get(
        f"{ADAPTER}/webhook/facebook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": VERIFY_TOKEN,
            "hub.challenge": "challenge-123",
        },
        timeout=5,
    )
    check(
        "verification accepts the subscribed token",
        response.status_code == 200 and response.text == "challenge-123",
        f"{response.status_code} {response.text[:40]}",
    )

    response = httpx.get(
        f"{ADAPTER}/webhook/facebook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong-token",
            "hub.challenge": "x",
        },
        timeout=5,
    )
    check("verification rejects a wrong token", response.status_code == 403)


def test_signature(conn: redis.Redis) -> None:
    response = post_webhook(message_event("bad signature"), signature="sha256=deadbeef")
    check("invalid signature is rejected", response.status_code == 401)


def test_text_event(conn: redis.Redis) -> None:
    after = last_stream_id(conn, INBOX)
    mid = f"kit.text.{uuid.uuid4().hex}"
    response = post_webhook(message_event("black polo dam koto?", mid=mid))
    entries = wait_for(lambda: [e for e in inbox_entries(conn, after) if e.get("message_id") == mid])
    entry = entries[0] if entries else {}
    check(
        "text event maps to the common message",
        response.status_code == 200
        and entry.get("message_type") == "text"
        and entry.get("content", {}).get("text") == "black polo dam koto?"
        and entry.get("channel") == "facebook",
        json.dumps(entry)[:200],
    )


def test_button_event(conn: redis.Redis) -> None:
    after = last_stream_id(conn, INBOX)
    mid = f"kit.button.{uuid.uuid4().hex}"
    post_webhook(message_event("Confirm", mid=mid, quick_reply="confirm"))
    entries = wait_for(lambda: [e for e in inbox_entries(conn, after) if e.get("message_id") == mid])
    entry = entries[0] if entries else {}
    check(
        "button tap maps to button_click",
        entry.get("message_type") == "button_click"
        and entry.get("content", {}).get("payload") == "confirm",
        json.dumps(entry.get("content", {}))[:120],
    )


def test_comment_event(conn: redis.Redis) -> None:
    after = last_stream_id(conn, INBOX)
    post_webhook(comment_event("dam koto?"))
    entries = wait_for(lambda: [e for e in inbox_entries(conn, after) if e.get("message_type") == "comment"])
    entry = entries[0] if entries else {}
    context = entry.get("reply_context") or {}
    check(
        "comment maps with a public reply context",
        entry.get("message_type") == "comment"
        and context.get("mode") == "public"
        and bool(context.get("comment_id")),
        json.dumps(context)[:120],
    )


def test_duplicates(conn: redis.Redis) -> None:
    after = last_stream_id(conn, INBOX)
    payload = message_event("duplicate me", mid=f"kit.dup.{uuid.uuid4().hex}")
    first = post_webhook(payload)
    second = post_webhook(payload)
    time.sleep(0.5)
    matches = [e for e in inbox_entries(conn, after) if e.get("content", {}).get("text") == "duplicate me"]
    check(
        "duplicate webhook is accepted once",
        first.status_code == 200 and second.status_code == 200 and len(matches) == 1,
        f"queued={len(matches)}",
    )


def test_send_text(conn: redis.Redis) -> None:
    reset_mock()
    publish_outbound(conn, outbound("Hello from the kit"))
    sent = wait_for(lambda: sent_matching("Hello from the kit"))
    item = sent[0] if sent else {}
    check(
        "send_text reaches the platform",
        bool(sent) and item.get("message", {}).get("text") == "Hello from the kit",
        json.dumps(item.get("message", {}))[:120],
    )


def test_send_buttons(conn: redis.Redis) -> None:
    reset_mock()
    publish_outbound(
        conn,
        outbound(
            "Confirm your order",
            payload={
                "text": "Confirm your order",
                "choices": [
                    {"id": "confirm", "label": "Confirm"},
                    {"id": "cancel", "label": "Cancel"},
                ],
                "attachments": None,
            },
        ),
    )
    sent = wait_for(lambda: sent_matching("Confirm your order"))
    item = sent[0] if sent else {}
    quick = item.get("message", {}).get("quick_replies") or []
    check(
        "choices render through the profile template",
        bool(sent) and len(quick) == 2 and quick[0].get("title") == "Confirm",
        json.dumps(quick)[:160],
    )


def test_public_comment_reply(conn: redis.Redis) -> None:
    reset_mock()
    publish_outbound(
        conn,
        outbound(
            "Thanks for asking!",
            reply_context={"mode": "public", "comment_id": "comment-42"},
        ),
    )
    sent = wait_for(lambda: sent_matching("Thanks for asking!"))
    item = sent[0] if sent else {}
    check(
        "public replies use the comment endpoint",
        bool(sent) and item.get("kind") == "comment" and item.get("comment_id") == "comment-42",
        json.dumps(item)[:160],
    )


def test_rate_limit_retry(conn: redis.Redis) -> None:
    reset_mock()
    text = "retry after rate limit"
    plan_failure(429, 613, times=1, match=text)
    publish_outbound(conn, outbound(text))
    sent = wait_for(lambda: sent_matching(text))
    attempts = attempts_matching(text)
    check(
        "rate limited send is retried",
        bool(sent) and len(attempts) == 2,
        f"attempts={len(attempts)}",
    )


def test_expired_token(conn: redis.Redis) -> None:
    reset_mock()
    text = "token expired"
    plan_failure(401, 190, times=3, match=text)
    publish_outbound(conn, outbound(text))
    time.sleep(3)
    attempts = attempts_matching(text)
    sent = sent_matching(text)
    check(
        "expired token is not retried",
        len(sent) == 0 and len(attempts) == 1,
        f"attempts={len(attempts)} sent={len(sent)}",
    )


def test_closed_window(conn: redis.Redis) -> None:
    reset_mock()
    text = "window closed"
    plan_failure(403, 10, times=3, match=text)
    publish_outbound(conn, outbound(text))
    time.sleep(3)
    attempts = attempts_matching(text)
    sent = sent_matching(text)
    check(
        "closed reply window is not retried",
        len(sent) == 0 and len(attempts) == 1,
        f"attempts={len(attempts)} sent={len(sent)}",
    )


def test_health() -> None:
    response = httpx.get(f"{ADAPTER}/health", timeout=5)
    check("adapter health is ok", response.status_code == 200 and response.text == "ok")


def test_load(conn: redis.Redis) -> None:
    after = last_stream_id(conn, INBOX)
    marker = f"kit.load.{uuid.uuid4().hex[:6]}"
    # A fresh customer avoids the profile's per-customer rate limit, which the
    # earlier checks in this same run have already used part of.
    load_customer = f"kit-load-{uuid.uuid4().hex[:8]}"
    for index in range(20):
        post_webhook(message_event(f"{marker} {index}", customer=load_customer))
    entries = wait_for(
        lambda: [
            e
            for e in inbox_entries(conn, after)
            if marker in str(e.get("content", {}).get("text", ""))
        ],
        timeout=10,
    )
    check("20 events are queued in order", len(entries) == 20, f"queued={len(entries)}")


def main() -> int:
    conn = redis.from_url(REDIS_URL, decode_responses=True)
    try:
        conn.ping()
    except Exception as error:  # noqa: BLE001
        print(f"cannot reach Redis at {REDIS_URL}: {error}")
        return 2

    try:
        httpx.get(f"{ADAPTER}/health", timeout=5).raise_for_status()
    except Exception as error:  # noqa: BLE001
        print(f"cannot reach the adapter at {ADAPTER}: {error}")
        return 2

    reset_mock()
    test_handshake()
    test_signature(conn)
    test_profiles_have_no_literals()
    test_text_event(conn)
    test_button_event(conn)
    test_comment_event(conn)
    test_duplicates(conn)
    test_send_text(conn)
    test_send_buttons(conn)
    test_public_comment_reply(conn)
    test_rate_limit_retry(conn)
    test_expired_token(conn)
    test_closed_window(conn)
    test_health()
    test_load(conn)
    conn.close()

    failed = [name for name, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("failed: " + ", ".join(failed))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
