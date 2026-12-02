"""The agent pipeline: understand, decide, phrase, validate, send.

At most two Gemini calls per batch (F03 and reply composition). Everything in
between is code. Facts come from PostgreSQL only.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from . import handlers, order_engine, outbox, policy_engine
from .batcher import Batcher
from .capabilities import get_capabilities
from .composer import compose, ensure_greeting, template
from .config import settings
from .conversation import (
    conversation_is_new,
    default_style,
    get_shop,
    open_conversation,
    recent_texts,
)
from .crypto import decrypt
from .db import SessionLocal
from .gemini import GeminiClient
from .models import AuditLog, Conversation, Customer, Order
from .notify import notify_owner
from .plan import Plan
from .schemas import AgentJob, Understanding
from .style import resolve_style
from .understanding import fast_heat_check
from .validator import validate

log = logging.getLogger(__name__)

BUTTON_INTENTS = {
    "confirm": "order_confirm",
    "cancel": "order_cancel",
    "edit": "order_edit",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _batch_text(messages) -> str:
    parts: list[str] = []
    for message in messages:
        content = message.content or {}
        text = content.get("text") or content.get("title") or ""
        if not text and message.message_type == "button_click":
            text = str(content.get("payload") or "")
        if text:
            parts.append(str(text).strip())
    return "\n".join(part for part in parts if part)


def _button_intents(messages) -> list[str]:
    intents: list[str] = []
    for message in messages:
        if message.message_type != "button_click":
            continue
        payload = str((message.content or {}).get("payload") or "").strip().lower()
        intent = BUTTON_INTENTS.get(payload)
        if intent:
            intents.append(intent)
    return intents


def _job_key(job: AgentJob, epoch: int, suffix: str = "") -> str:
    digest = hashlib.sha1(
        f"{job.conversation_id}:{job.closed_at.isoformat()}:{epoch}:{suffix}".encode()
    ).hexdigest()
    return f"out:{digest}"


def _apply_heat(conversation: Conversation, understanding: Understanding) -> int:
    new_level = max(1, min(5, understanding.temperature.level))
    new_score = max(0, min(100, understanding.temperature.score))

    if new_level >= conversation.temperature_level:
        conversation.temperature_level = new_level
        conversation.temperature_score = max(conversation.temperature_score, new_score)
        conversation.calm_streak = 0
    else:
        conversation.calm_streak += 1
        # Rises quickly, cools slowly: one level after three calm batches.
        if conversation.calm_streak >= 3 and conversation.temperature_level > 1:
            conversation.temperature_level -= 1
            conversation.temperature_score = max(0, conversation.temperature_score - 25)
            conversation.calm_streak = 0
    return conversation.temperature_level


def _reply_context(messages) -> dict | None:
    for message in messages:
        context = message.reply_context
        if context:
            kept = {
                key: context[key]
                for key in ("mode", "comment_id", "post_id")
                if key in context
            }
            return kept or None
    return None


def _with_choice_fallback(
    text: str, plan: Plan, choices: list[dict] | None
) -> tuple[str, list[dict] | None]:
    """If the channel cannot render buttons, spell the options out."""
    if not choices:
        return text, None
    rendered = " / ".join(choice["label"] for choice in choices)
    return f"{text}\nReply with: {rendered}", choices


def _plan_from(
    session: Session,
    shop,
    conversation: Conversation,
    customer: Customer,
    understanding: Understanding,
    batch_text: str,
) -> Plan:
    intents = set(understanding.intents)

    if conversation.temperature_level >= int(shop.settings.get("handoff_level", 4)):
        return Plan(kind="handoff", facts={}, reason="temperature")
    if "human_request" in intents:
        return Plan(kind="handoff", facts={}, reason="human_request")
    if "complaint" in intents:
        return Plan(kind="handoff", facts={}, reason="complaint")

    if understanding.confidence < 0.6 and order_engine.get_draft(session, conversation) is None:
        return Plan(
            kind="clarify",
            facts={},
            question="Sorry, I want to make sure I understood. Which product or order is this about?",
            reason="low_confidence",
        )

    return handlers.route(
        session,
        shop,
        conversation,
        customer,
        understanding,
        batch_text,
        conversation.channel,
    )


async def _phrase(
    plan: Plan,
    understanding: Understanding,
    style: dict,
    customer: Customer,
    is_new_chat: bool,
    recent: list[str],
    gemini: GeminiClient,
) -> tuple[str, str]:
    text = await compose(
        plan,
        understanding,
        style,
        is_new_chat=is_new_chat,
        customer_name=customer.display_name,
        customer_title=customer.title,
        gemini=gemini,
        recent=recent,
    )
    ok, reason = validate(text, plan, style, is_new_chat)
    if ok:
        return text, ""

    log.info("reply rejected (%s), regenerating once", reason)
    retry = await compose(
        plan,
        understanding,
        style,
        is_new_chat=is_new_chat,
        customer_name=customer.display_name,
        customer_title=customer.title,
        gemini=gemini,
        recent=recent,
    )
    ok, reason = validate(retry, plan, style, is_new_chat)
    if ok:
        return retry, ""

    safe = ensure_greeting(
        template(plan, understanding.language),
        style,
        is_new_chat,
        customer.display_name,
        customer.title,
    )
    log.warning("reply fallback used: %s", reason)
    return safe, reason


async def process_job(
    job: AgentJob,
    conn,
    batcher: Batcher,
    gemini: GeminiClient,
    epoch: int,
) -> None:
    session: Session = SessionLocal()
    try:
        first = job.messages[0]
        turn = open_conversation(session, first)
        conversation = turn.conversation
        customer = turn.customer
        shop = get_shop(session, job.shop_id)
        channel_override = (shop.settings or {}).get("channel_styles", {}).get(
            conversation.channel
        )
        style = resolve_style(shop.style or default_style(shop.name), shop.name, channel_override)

        if conversation.mode == "human":
            log.info("conversation %s in human mode; not replying", conversation.id)
            session.commit()
            return

        batch_text = _batch_text(job.messages)
        recent = recent_texts(session, conversation.id)
        draft = order_engine.get_draft(session, conversation)
        step = draft.step if draft is not None else None

        conversation.temperature_level = max(
            conversation.temperature_level,
            max((fast_heat_check(_batch_text([m])).level for m in job.messages), default=1),
        )

        understanding = await gemini.understand(batch_text, step, recent)
        forced = _button_intents(job.messages)
        if forced:
            understanding = understanding.model_copy(
                update={"intents": forced, "confidence": 1.0}
            )
        elif batch_text:
            fast = fast_heat_check(batch_text)
            if fast.level > understanding.temperature.level:
                understanding = understanding.model_copy(update={"temperature": fast})
        _apply_heat(conversation, understanding)
        session.commit()

        plan = _plan_from(
            session, shop, conversation, customer, understanding, batch_text
        )

        if plan.kind == "clarify":
            conversation.clarify_streak += 1
            if conversation.clarify_streak >= 2:
                plan = Plan(kind="handoff", facts={}, reason="repeated_clarify")
        else:
            conversation.clarify_streak = 0

        is_new_chat = conversation_is_new(session, conversation)
        text, reject_reason = await _phrase(
            plan, understanding, style, customer, is_new_chat, recent, gemini
        )

        reply_context = _reply_context(job.messages)
        capabilities = get_capabilities(conversation.channel)
        choices = plan.choices or None
        if choices and not capabilities.get("buttons", True):
            text, choices = _with_choice_fallback(text, plan, choices)

        max_text = int(capabilities.get("max_text", 2000))
        if len(text) > max_text:
            text = text[: max_text - 1].rstrip() + "…"

        decision = policy_engine.check_reply(conversation, _utcnow())
        if not decision.allow:
            session.add(
                AuditLog(
                    shop_id=job.shop_id,
                    actor="policy_engine",
                    action="reply_blocked",
                    detail={
                        "conversation_id": conversation.id,
                        "reason": decision.reason,
                        "text": text,
                    },
                )
            )
            session.commit()
            log.warning("policy blocked reply to %s: %s", conversation.id, decision.reason)
            return

        # Late message arrived after the batch closed: drop this draft and
        # process the combined batch again (at most twice per job).
        current_epoch = epoch
        if epoch >= 0:
            try:
                current_epoch = await batcher.epoch(conversation.id)
            except Exception as error:  # noqa: BLE001 - timer down, send anyway
                log.warning("epoch check failed, sending this batch: %s", error)
        if current_epoch != epoch:
            await batcher.requeue(
                conversation.id,
                [message.model_dump(mode="json") for message in job.messages],
                job.first_at.timestamp(),
            )
            session.rollback()
            log.info("late message for %s; batch requeued", conversation.id)
            return

        message = outbox.build(
            shop_id=job.shop_id,
            channel=conversation.channel,
            conversation_id=conversation.id,
            customer_channel_id=job.customer_channel_id,
            text=text,
            idempotency_key=_job_key(job, epoch),
            choices=choices,
            reply_context=reply_context,
        )
        await outbox.publish(conn, session, message)

        session.add(
            AuditLog(
                shop_id=job.shop_id,
                actor="agent",
                action="reply",
                detail={
                    "conversation_id": conversation.id,
                    "plan": plan.kind,
                    "reason": reject_reason,
                    "language": understanding.language,
                    "temperature": conversation.temperature_level,
                    "text": text,
                },
            )
        )

        if plan.kind == "confirmed" and plan.order_id:
            order = session.get(Order, plan.order_id)
            if order is not None:
                await notify_owner(
                    session,
                    job.shop_id,
                    "new_order",
                    {
                        "order_id": order.id,
                        "name": order.name,
                        "phone": decrypt(order.phone_enc),
                        "address": decrypt(order.address_enc),
                        "total": order.total,
                        "delivery_charge": order.delivery_charge,
                        "channel": order.channel,
                    },
                )

        if plan.kind == "handoff":
            conversation.mode = "human"
            await notify_owner(
                session,
                job.shop_id,
                "handoff",
                {
                    "conversation": conversation.id,
                    "customer": customer.display_name or job.customer_channel_id,
                    "reason": plan.reason or "handoff",
                    "temperature": conversation.temperature_level,
                    "last_messages": [
                        message.model_dump(mode="json") for message in job.messages[-3:]
                    ],
                },
            )

        session.commit()
        if plan.kind == "confirmed" and plan.order_id:
            from .google_sync import schedule_order_write

            schedule_order_write()
        log.info(
            "replied to %s (%s, %s) in %s",
            conversation.id,
            plan.kind,
            understanding.language,
            conversation.channel,
        )

    except Exception as error:  # noqa: BLE001 - never drop a customer message
        session.rollback()
        log.exception("pipeline failed: %s", error)
        await _safe_failure(job, conn, session, error)


async def _safe_failure(job: AgentJob, conn, session: Session, error: Exception) -> None:
    """Tell the customer something and hand the chat to a human."""
    try:
        conversation = session.get(Conversation, job.conversation_id)
        if conversation is not None and conversation.mode != "human":
            message = outbox.build(
                shop_id=job.shop_id,
                channel=conversation.channel,
                conversation_id=conversation.id,
                customer_channel_id=job.customer_channel_id,
                text=(
                    "We received your message. Our team will reply shortly, "
                    "sorry for the delay."
                ),
                idempotency_key=f"fallback:{job.conversation_id}:{int(_utcnow().timestamp())}",
            )
            await outbox.publish(conn, session, message)
            conversation.mode = "human"
            session.commit()

        await notify_owner(
            session,
            job.shop_id,
            "system_failure",
            {"detail": f"{type(error).__name__}: {error}"[:400], "job": job.conversation_id},
        )
    except Exception:  # noqa: BLE001
        session.rollback()
        log.exception("safe failure handler failed")
