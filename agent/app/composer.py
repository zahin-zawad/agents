"""Turns a code-owned Plan into a message. Gemini phrases; templates are the
deterministic fallback. Style changes wording only (F29)."""

from __future__ import annotations

from typing import Any

from .gemini import GeminiClient
from .plan import Plan
from .schemas import Understanding
from .style import greeting_line, welcome_line

GREETING_MARKERS = [
    "assalamu", "আসসালামু", "wa alaikum", "hello", "hi ", "hi!", "salam",
    "good morning", "good afternoon", "good evening",
]


def template(plan: Plan, language: str) -> str:
    facts = plan.facts
    kind = plan.kind

    if kind == "greeting":
        return "How can I help you today?"
    if kind in {"ask", "clarify"}:
        return plan.question or "Could you tell me a little more?"
    if kind == "answer":
        if "product" in facts and "price" in facts:
            if facts.get("stock_available", 1) <= 0:
                text = f"Sorry, {facts['product']} is out of stock right now."
            else:
                text = f"Yes, {facts['product']} is available. The price is {facts['price']} taka."
        elif "payment_method" in facts:
            text = f"We accept {facts['payment_method']}."
        elif "inside_dhaka" in facts or "outside_dhaka" in facts:
            bits = []
            if "inside_dhaka" in facts:
                bits.append(f"inside Dhaka {facts['inside_dhaka']} taka")
            if "outside_dhaka" in facts:
                bits.append(f"outside Dhaka {facts['outside_dhaka']} taka")
            text = "Delivery charge: " + ", ".join(bits) + "."
        elif facts.get("stock_available") == 0:
            text = "Sorry, that item is out of stock right now."
        else:
            text = "Sure."
        if plan.question:
            text = f"{text} {plan.question}"
        return text
    if kind == "summary":
        return plan.order_summary or "Please confirm your order."
    if kind == "confirmed":
        return (
            f"Your order {plan.order_id} is confirmed. "
            "We will call you shortly to confirm."
        )
    if kind == "handoff":
        return "I am very sorry about this. I am connecting you with our team now."
    if kind == "fallback":
        return "We received your message. Our team will reply shortly."
    return plan.question or "How can I help you?"


def _ensure_greeting(
    text: str,
    style: dict[str, Any],
    is_new_chat: bool,
    customer_name: str | None,
    customer_title: str | None = None,
) -> str:
    if not is_new_chat:
        return text
    lower = text.lower()
    if any(marker in lower for marker in GREETING_MARKERS):
        return text
    greeting = greeting_line(
        style,
        customer_name if style.get("use_name_in_greeting", True) else None,
        customer_title,
    )
    welcome = welcome_line(style)
    if welcome:
        return f"{greeting} {welcome} {text}"
    return f"{greeting} {text}"


def ensure_greeting(
    text: str,
    style: dict[str, Any],
    is_new_chat: bool,
    customer_name: str | None,
    customer_title: str | None = None,
) -> str:
    """Public wrapper used when a validator fallback swaps in a template."""
    return _ensure_greeting(text, style, is_new_chat, customer_name, customer_title)


async def compose(
    plan: Plan,
    understanding: Understanding,
    style: dict[str, Any],
    *,
    is_new_chat: bool,
    customer_name: str | None,
    gemini: GeminiClient,
    recent: list[str],
    customer_title: str | None = None,
) -> str:
    text: str | None = None
    if gemini.enabled:
        text = await gemini.write_reply(
            plan=plan,
            style=style,
            language=understanding.language,
            is_new_chat=is_new_chat,
            recent=recent,
        )
    if not text:
        text = template(plan, understanding.language)
    text = _ensure_greeting(text, style, is_new_chat, customer_name, customer_title)
    closing = str(style.get("closing_line") or "").strip()
    if closing and closing.lower() not in text.lower():
        text = f"{text} {closing}"
    return text
