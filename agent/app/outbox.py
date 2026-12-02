"""Durable outbound queue.

An outbound message is written to PostgreSQL first, then published to the
Redis outbox stream for the Rust adapter. If publishing fails, a background
flusher retries. The adapter deduplicates by `idempotency_key`.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import redis.asyncio as redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .models import OutboundOutbox

log = logging.getLogger(__name__)


def build(
    *,
    shop_id: str,
    channel: str,
    conversation_id: str,
    customer_channel_id: str,
    text: str,
    idempotency_key: str,
    choices: list[dict[str, Any]] | None = None,
    attachments: list[dict[str, Any]] | None = None,
    reply_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "shop_id": shop_id,
        "channel": channel,
        "conversation_id": conversation_id,
        "customer_channel_id": customer_channel_id,
        "reply_context": reply_context,
        "payload": {
            "text": text,
            "choices": choices or None,
            "attachments": attachments or None,
        },
        "idempotency_key": idempotency_key,
    }


async def publish(
    conn: redis.Redis,
    session: Session,
    message: dict[str, Any],
    *,
    record_transcript: bool = True,
) -> None:
    """Persist to the outbox table and push to the stream."""
    row = session.scalar(
        select(OutboundOutbox).where(
            OutboundOutbox.idempotency_key == message["idempotency_key"]
        )
    )
    if row is None:
        row = OutboundOutbox(
            shop_id=message["shop_id"],
            channel=message["channel"],
            conversation_id=message["conversation_id"],
            customer_channel_id=message["customer_channel_id"],
            payload={
                **message["payload"],
                "reply_context": message.get("reply_context"),
            },
            idempotency_key=message["idempotency_key"],
            status="queued",
        )
        session.add(row)
        session.commit()

        if record_transcript:
            from .conversation import record_outbound

            record_outbound(
                session,
                message["conversation_id"],
                message["payload"].get("text", ""),
                message["payload"],
            )
            session.commit()

    try:
        await conn.xadd(
            settings.outbox_stream,
            {"payload": json.dumps(message, ensure_ascii=False)},
            maxlen=100_000,
            approximate=True,
        )
        row.status = "published"
        row.last_error = None
        session.commit()
    except Exception as error:  # noqa: BLE001 - retried by the flusher
        row.attempts += 1
        row.last_error = str(error)[:500]
        session.commit()
        log.warning("outbox publish failed, kept queued: %s", error)


async def flush_pending(conn: redis.Redis, session: Session) -> int:
    """Re-publish outbox rows whose stream write failed."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=3)
    rows = session.scalars(
        select(OutboundOutbox)
        .where(OutboundOutbox.status == "queued")
        .where(OutboundOutbox.created_at < cutoff)
        .order_by(OutboundOutbox.created_at)
        .limit(50)
    ).all()

    flushed = 0
    for row in rows:
        message = {
            "shop_id": row.shop_id,
            "channel": row.channel,
            "conversation_id": row.conversation_id,
            "customer_channel_id": row.customer_channel_id,
            "reply_context": (row.payload or {}).get("reply_context"),
            "payload": {
                "text": (row.payload or {}).get("text", ""),
                "choices": (row.payload or {}).get("choices"),
                "attachments": (row.payload or {}).get("attachments"),
            },
            "idempotency_key": row.idempotency_key,
        }
        try:
            await conn.xadd(
                settings.outbox_stream,
                {"payload": json.dumps(message, ensure_ascii=False)},
                maxlen=100_000,
                approximate=True,
            )
            row.status = "published"
            row.last_error = None
            flushed += 1
        except Exception as error:  # noqa: BLE001
            row.attempts += 1
            row.last_error = str(error)[:500]
            log.warning("outbox retry failed for %s: %s", row.idempotency_key, error)
        session.commit()
    return flushed
