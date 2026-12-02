"""Conversation state: customers, identities, conversations and transcripts.

One conversation is keyed by the common `conversation_id` that the adapter
derives from the channel profile: `{shop_id}:{channel}:{customer_channel_id}`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .models import Conversation, Customer, CustomerIdentity, Message, OrderDraft, Shop

INACTIVITY = timedelta(hours=24)


def now() -> datetime:
    return datetime.now(timezone.utc)


def default_style(shop_name: str = "our shop") -> dict:
    return {
        "preset": "friendly_balanced",
        "max_sentences": 4,
        "greeting": "Assalamu Alaikum",
        "shop_name": shop_name,
        "use_name_in_greeting": True,
        "address_title": "Apni",
    }


def default_settings() -> dict:
    return {
        "currency": "BDT",
        "batch_mode": "normal",
        "cod_only": True,
        "handoff_level": 4,
    }


@dataclass
class Turn:
    shop: Shop
    customer: Customer
    conversation: Conversation
    is_new_chat: bool
    duplicate: bool = False


def get_shop(session: Session, shop_id: str) -> Shop:
    shop = session.get(Shop, shop_id)
    if shop is None:
        shop = Shop(
            id=shop_id,
            name=shop_id,
            settings=default_settings(),
            style=default_style(),
        )
        session.add(shop)
        session.flush()
    if not shop.settings:
        shop.settings = default_settings()
    if not shop.style:
        shop.style = default_style(shop.name or "our shop")
    return shop


def ensure_customer(session: Session, message) -> tuple[Customer, CustomerIdentity]:
    identity = session.scalar(
        select(CustomerIdentity).where(
            CustomerIdentity.channel == message.channel,
            CustomerIdentity.channel_user_id == message.customer_channel_id,
        )
    )
    if identity is not None:
        customer = session.get(Customer, identity.customer_id)
        if customer is not None:
            return customer, identity

    customer = Customer(shop_id=message.shop_id)
    session.add(customer)
    session.flush()

    identity = CustomerIdentity(
        customer_id=customer.id,
        channel=message.channel,
        channel_user_id=message.customer_channel_id,
    )
    session.add(identity)
    session.flush()
    return customer, identity


def open_conversation(session: Session, message) -> Turn:
    """Get or create the conversation, resetting context after 24h quiet."""
    shop = get_shop(session, message.shop_id)
    customer, _identity = ensure_customer(session, message)

    conversation = session.get(Conversation, message.conversation_id)
    is_new_chat = conversation is None

    if conversation is None:
        conversation = Conversation(
            id=message.conversation_id,
            shop_id=message.shop_id,
            customer_id=customer.id,
            channel=message.channel,
            mode="auto",
            temperature_level=1,
            temperature_score=0,
        )
        session.add(conversation)
    else:
        last = conversation.last_message_at
        if last is not None:
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            if now() - last > INACTIVITY:
                is_new_chat = True
                conversation.mode = "auto"
                conversation.temperature_level = 1
                conversation.temperature_score = 0
                conversation.calm_streak = 0
                conversation.clarify_streak = 0
                conversation.session_started_at = now()
                session.query(OrderDraft).filter(
                    OrderDraft.conversation_id == conversation.id
                ).delete()

    stamp = message.received_at
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    conversation.last_message_at = max(stamp, now())
    conversation.reply_window_expires_at = now() + timedelta(
        hours=settings.reply_window_hours
    )
    session.flush()
    return Turn(
        shop=shop,
        customer=customer,
        conversation=conversation,
        is_new_chat=is_new_chat,
    )


def record_inbound(session: Session, message, batch_id: str | None = None) -> bool:
    """Store the customer message. False means it was already stored."""
    exists = None
    if message.message_id:
        exists = session.scalar(
            select(Message).where(
                Message.channel_message_id == message.message_id
            )
        )
    if exists is not None:
        return False

    session.add(
        Message(
            conversation_id=message.conversation_id,
            direction="in",
            channel_message_id=message.message_id,
            message_type=message.message_type,
            content={
                "content": message.content,
                "reply_context": message.reply_context,
            },
            batch_id=batch_id,
            received_at=message.received_at,
        )
    )
    session.flush()
    return True


def record_outbound(
    session: Session,
    conversation_id: str,
    text: str,
    payload: dict | None = None,
) -> Message:
    row = Message(
        conversation_id=conversation_id,
        direction="out",
        message_type="text",
        content={"content": {"text": text}, "payload": payload or {}},
        sent_at=now(),
    )
    session.add(row)
    session.flush()
    return row


def recent_texts(session: Session, conversation_id: str, limit: int = 10) -> list[str]:
    rows = session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.received_at.desc())
        .limit(limit)
    ).all()
    texts: list[str] = []
    for row in reversed(rows):
        content = (row.content or {}).get("content", {})
        if isinstance(content, dict):
            text = content.get("text") or content.get("payload") or ""
            if text:
                texts.append(f"{row.direction}: {text}")
    return texts


def message_count(session: Session, conversation_id: str) -> int:
    return (
        session.query(Message)
        .filter(Message.conversation_id == conversation_id)
        .count()
    )


def conversation_is_new(session: Session, conversation: Conversation) -> bool:
    """True when the agent has not replied yet in this chat session (F29)."""
    started = conversation.session_started_at
    if started is None:
        return True
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    reply = session.scalar(
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .where(Message.direction == "out")
        .where(Message.received_at >= started)
        .limit(1)
    )
    return reply is None
