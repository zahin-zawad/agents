"""Dashboard API (FastAPI). Read models for the owner panel, plus handoff and
manual replies. The same router is served by the agent and by dashboard-api.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import redis.asyncio as redis
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .config import settings
from .conversation import record_outbound
from .crypto import decrypt
from .db import SessionLocal
from .models import (
    Channel,
    Conversation,
    Customer,
    Message,
    Notification,
    Order,
    OrderDraft,
    Product,
)
from .outbox import build, publish

router = APIRouter(prefix="/api/admin", tags=["admin"])


def get_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def require_token(authorization: str | None = Header(default=None)) -> None:
    expected = os.environ.get("DASHBOARD_TOKEN", "").strip()
    if not expected:
        return
    if authorization != f"Bearer {expected}":
        raise HTTPException(status_code=401, detail="invalid dashboard token")


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _last_message(session: Session, conversation_id: str) -> dict[str, Any] | None:
    row = session.scalar(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.received_at.desc())
        .limit(1)
    )
    if row is None:
        return None
    content = (row.content or {}).get("content", {})
    text_value = ""
    if isinstance(content, dict):
        text_value = str(content.get("text") or content.get("payload") or "")
    return {
        "direction": row.direction,
        "text": text_value[:200],
        "at": _iso(row.received_at),
    }


@router.get("/health", dependencies=[Depends(require_token)])
async def health(session: Session = Depends(get_session)) -> dict[str, Any]:
    database = "ok"
    try:
        session.execute(text("SELECT 1"))
    except Exception as error:  # noqa: BLE001
        database = f"error: {error}"

    queue = "down"
    try:
        conn = redis.from_url(settings.redis_url, decode_responses=True)
        queue = "ok" if await conn.ping() else "down"
        await conn.aclose()
    except Exception as error:  # noqa: BLE001
        queue = f"error: {error}"

    channels = [
        {"id": row.id, "type": row.type, "status": row.status, "shop_id": row.shop_id}
        for row in session.scalars(select(Channel)).all()
    ]
    return {"database": database, "queue": queue, "channels": channels}


@router.get("/overview", dependencies=[Depends(require_token)])
def overview(session: Session = Depends(get_session)) -> dict[str, Any]:
    start = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    orders = session.scalars(
        select(Order).where(Order.created_at >= start)
    ).all()
    messages = session.scalar(
        select(func.count(Message.id)).where(Message.received_at >= start)
    )
    drafts = session.scalar(select(func.count(OrderDraft.id)))
    humans = session.scalar(
        select(func.count(Conversation.id)).where(Conversation.mode == "human")
    )
    hot = session.scalars(
        select(Conversation)
        .where(Conversation.temperature_level >= 3)
        .order_by(Conversation.temperature_level.desc(), Conversation.last_message_at.desc())
        .limit(8)
    ).all()

    return {
        "orders_today": len(orders),
        "revenue_today": sum(order.total for order in orders),
        "messages_today": messages or 0,
        "open_drafts": drafts or 0,
        "waiting_for_human": humans or 0,
        "hot": [
            {
                "conversation_id": row.id,
                "channel": row.channel,
                "level": row.temperature_level,
                "score": row.temperature_score,
                "last_message_at": _iso(row.last_message_at),
            }
            for row in hot
        ],
        "recent_orders": [
            {
                "id": order.id,
                "total": order.total,
                "status": order.status,
                "channel": order.channel,
                "created_at": _iso(order.created_at),
            }
            for order in orders[-8:][::-1]
        ],
    }


@router.get("/conversations", dependencies=[Depends(require_token)])
def conversations(
    mode: str | None = None,
    limit: int = 50,
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    statement = select(Conversation).order_by(Conversation.last_message_at.desc()).limit(
        max(1, min(limit, 200))
    )
    if mode:
        statement = statement.where(Conversation.mode == mode)

    rows = session.scalars(statement).all()
    customers = {
        customer.id: customer
        for customer in session.scalars(
            select(Customer).where(Customer.id.in_([row.customer_id for row in rows]))
        ).all()
    }

    result = []
    for row in rows:
        customer = customers.get(row.customer_id)
        result.append(
            {
                "id": row.id,
                "shop_id": row.shop_id,
                "channel": row.channel,
                "mode": row.mode,
                "level": row.temperature_level,
                "score": row.temperature_score,
                "customer": {
                    "id": row.customer_id,
                    "name": (customer.display_name if customer else None) or "Customer",
                },
                "last_message_at": _iso(row.last_message_at),
                "last_message": _last_message(session, row.id),
                "reply_window_expires_at": _iso(row.reply_window_expires_at),
            }
        )
    return result


@router.get("/conversations/{conversation_id}/messages", dependencies=[Depends(require_token)])
def conversation_messages(
    conversation_id: str,
    limit: int = 200,
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.received_at)
        .limit(max(1, min(limit, 500)))
    ).all()
    result = []
    for row in rows:
        content = (row.content or {}).get("content", {})
        text_value = ""
        if isinstance(content, dict):
            text_value = str(content.get("text") or content.get("payload") or "")
        result.append(
            {
                "id": row.id,
                "direction": row.direction,
                "type": row.message_type,
                "text": text_value,
                "at": _iso(row.received_at),
            }
        )
    return result


class ModeRequest(BaseModel):
    mode: str


@router.post("/conversations/{conversation_id}/mode", dependencies=[Depends(require_token)])
def set_mode(
    conversation_id: str,
    body: ModeRequest,
    session: Session = Depends(get_session),
) -> dict[str, str]:
    if body.mode not in {"auto", "approval", "human"}:
        raise HTTPException(status_code=400, detail="mode must be auto, approval or human")
    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    conversation.mode = body.mode
    if body.mode == "auto":
        conversation.clarify_streak = 0
    session.commit()
    return {"id": conversation_id, "mode": body.mode}


class ReplyRequest(BaseModel):
    text: str


@router.post("/conversations/{conversation_id}/reply", dependencies=[Depends(require_token)])
async def manual_reply(
    conversation_id: str,
    body: ReplyRequest,
    session: Session = Depends(get_session),
) -> dict[str, str]:
    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    text_value = body.text.strip()
    if not text_value:
        raise HTTPException(status_code=400, detail="empty message")

    message = build(
        shop_id=conversation.shop_id,
        channel=conversation.channel,
        conversation_id=conversation.id,
        customer_channel_id=conversation.id.rsplit(":", 1)[-1],
        text=text_value,
        idempotency_key=f"manual:{conversation.id}:{uuid.uuid4().hex[:12]}",
    )
    conn = redis.from_url(settings.redis_url, decode_responses=True)
    try:
        await publish(conn, session, message)
    finally:
        await conn.aclose()
    return {"status": "queued"}


@router.get("/orders", dependencies=[Depends(require_token)])
def orders(
    status: str | None = None,
    limit: int = 100,
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    statement = select(Order).order_by(Order.created_at.desc()).limit(
        max(1, min(limit, 500))
    )
    if status:
        statement = statement.where(Order.status == status)
    rows = session.scalars(statement).all()
    return [
        {
            "id": row.id,
            "status": row.status,
            "channel": row.channel,
            "total": row.total,
            "subtotal": row.subtotal,
            "delivery_charge": row.delivery_charge,
            "name": row.name,
            "phone": decrypt(row.phone_enc),
            "address": decrypt(row.address_enc),
            "payment_method": row.payment_method,
            "call_result": row.call_result,
            "courier": row.courier,
            "tracking_id": row.tracking_id,
            "created_at": _iso(row.created_at),
            "items": [
                {
                    "product": item.product_name,
                    "size": item.size,
                    "color": item.color,
                    "quantity": item.quantity,
                    "unit_price": item.unit_price,
                }
                for item in row.items
            ],
        }
        for row in rows
    ]


class OrderUpdate(BaseModel):
    status: str | None = None
    call_result: str | None = None
    courier: str | None = None
    tracking_id: str | None = None


@router.patch("/orders/{order_id}", dependencies=[Depends(require_token)])
def update_order(
    order_id: str,
    body: OrderUpdate,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    order = session.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="order not found")
    for field in ("status", "call_result", "courier", "tracking_id"):
        value = getattr(body, field)
        if value is not None:
            setattr(order, field, value)
    session.commit()
    return {"id": order.id, "status": order.status}


@router.get("/products", dependencies=[Depends(require_token)])
def products(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    rows = session.scalars(select(Product).order_by(Product.name)).all()
    return [
        {
            "id": row.id,
            "name": row.name,
            "other_names": row.other_names,
            "price": row.price,
            "category": row.category,
            "active": row.active,
            "variants": [
                {
                    "id": variant.id,
                    "size": variant.size,
                    "color": variant.color,
                    "stock": variant.stock,
                    "sold_by_assistant": variant.sold_by_assistant,
                    "available": variant.available,
                }
                for variant in row.variants
            ],
        }
        for row in rows
    ]


@router.get("/notifications", dependencies=[Depends(require_token)])
def notifications(
    limit: int = 50,
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(Notification).order_by(Notification.created_at.desc()).limit(
            max(1, min(limit, 200))
        )
    ).all()
    return [
        {
            "id": row.id,
            "type": row.type,
            "payload": row.payload,
            "created_at": _iso(row.created_at),
            "sent_at": _iso(row.sent_at),
            "error": row.error,
        }
        for row in rows
    ]
