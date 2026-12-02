"""Owner notifications (F15) over Telegram, with a dashboard fallback.

Every notification is stored in the database first, so the dashboard inbox is
the source of truth even when Telegram is not configured or is down.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy.orm import Session

from .config import settings
from .models import Notification

log = logging.getLogger(__name__)


def _format(kind: str, payload: dict[str, Any]) -> str:
    order = payload.get("order_id")
    if kind == "new_order":
        return (
            "New order {order}\n{name}\n{phone}\n{address}\n"
            "Total {total} taka (including {charge} delivery)\n"
            "Channel: {channel}"
        ).format(
            order=order,
            name=payload.get("name") or "-",
            phone=payload.get("phone") or "-",
            address=payload.get("address") or "-",
            total=payload.get("total", 0),
            charge=payload.get("delivery_charge", 0),
            channel=payload.get("channel", "-"),
        )
    if kind == "handoff":
        return (
            "Human needed ({reason}).\nCustomer: {customer}\n"
            "Conversation: {conversation}"
        ).format(
            reason=payload.get("reason", "customer request"),
            customer=payload.get("customer", "-"),
            conversation=payload.get("conversation", "-"),
        )
    if kind == "system_failure":
        return "System failure: {detail}".format(detail=payload.get("detail", "-"))
    return f"{kind}: {payload}"


async def notify_owner(
    session: Session,
    shop_id: str,
    kind: str,
    payload: dict[str, Any],
) -> Notification:
    row = Notification(shop_id=shop_id, type=kind, payload=payload)
    session.add(row)
    session.commit()

    if not settings.telegram_bot_token or not settings.telegram_owner_chat_id:
        # The dashboard is the delivery channel in this case.
        row.sent_at = datetime.now(timezone.utc)
        session.commit()
        log.info("notification %s (Telegram not configured): %s", kind, payload)
        return row

    url = (
        f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    )
    body = {
        "chat_id": settings.telegram_owner_chat_id,
        "text": _format(kind, payload),
        "disable_web_page_preview": True,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(url, json=body)
            response.raise_for_status()
        row.sent_at = datetime.now(timezone.utc)
        row.error = None
    except httpx.HTTPError as error:
        row.error = str(error)[:500]
        log.warning("telegram notification failed: %s", error)
    session.commit()
    return row
