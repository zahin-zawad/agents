"""Shop style profiles (F29).

A style profile controls wording only. Prices, stock, delivery charges and
policy facts are owned by code and never depend on the profile. The three
presets come from docs/09; any individual setting can be overridden by the shop
configuration or by a per-channel override.
"""

from __future__ import annotations

from typing import Any

PRESETS: dict[str, dict[str, Any]] = {
    "casual_short": {
        "label": "Casual and Short",
        "max_sentences": 2,
        "tone": "friendly and casual, like a helpful shop assistant",
        "emoji": "light",
        "address_style": "vaiya_apu",
        "welcome_line": "How can I help?",
    },
    "friendly_balanced": {
        "label": "Friendly and Balanced",
        "max_sentences": 4,
        "tone": "warm and clear",
        "emoji": "light",
        "address_style": "vaiya_apu",
        "welcome_line": "",
    },
    "professional_detailed": {
        "label": "Professional and Detailed",
        "max_sentences": 8,
        "tone": "formal and complete",
        "emoji": "none",
        "address_style": "sir_madam",
        "welcome_line": "Welcome to {shop_name}. How may I help you?",
    },
}

ALIASES = {
    "casual": "casual_short",
    "casual and short": "casual_short",
    "casual_short": "casual_short",
    "short": "casual_short",
    "friendly": "friendly_balanced",
    "friendly and balanced": "friendly_balanced",
    "friendly_balanced": "friendly_balanced",
    "balanced": "friendly_balanced",
    "professional": "professional_detailed",
    "professional and detailed": "professional_detailed",
    "professional_detailed": "professional_detailed",
    "detailed": "professional_detailed",
}

ADDRESS_TITLES = {
    "vaiya_apu": {"male": "Vaiya", "female": "Apu"},
    "sir_madam": {"male": "Sir", "female": "Madam"},
}


def normalize_preset(value: Any) -> str:
    raw = str(value or "").strip().lower()
    if raw in ALIASES:
        return ALIASES[raw]
    key = " ".join(raw.replace("-", " ").replace("_", " ").split())
    return ALIASES.get(key, "friendly_balanced")


def resolve_style(
    shop_style: dict[str, Any] | None,
    shop_name: str = "our shop",
    channel_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge preset defaults, shop overrides and an optional channel override."""
    raw = dict(shop_style or {})
    preset = normalize_preset(raw.get("preset"))
    style = {
        "preset": preset,
        "shop_name": shop_name or "our shop",
        "greeting": "Assalamu Alaikum",
        "use_name_in_greeting": True,
        "agent_name": "",
        "closing_line": "",
        "words_avoid": [],
        "sample_replies": [],
        **PRESETS[preset],
    }
    style.update({key: value for key, value in raw.items() if value is not None})
    if channel_override:
        style.update({key: value for key, value in channel_override.items() if value is not None})
    style["preset"] = preset
    style["shop_name"] = style.get("shop_name") or shop_name or "our shop"
    return style


def address_title(style: dict[str, Any], saved_title: str | None) -> str:
    """Return the words used after a customer's name, or an empty string.

    The docs say to use neutral wording when the gender is unknown, so no title
    is guessed here. Only a title the customer chose (stored on the customer)
    is used.
    """
    title = (saved_title or "").strip().lower()
    if title in {"vaiya", "bhaiya", "brother"}:
        return "Vaiya"
    if title in {"apu", "sister"}:
        return "Apu"
    if title in {"sir"}:
        return "Sir"
    if title in {"madam", "maam", "mam"}:
        return "Madam"
    return ""


def greeting_line(
    style: dict[str, Any],
    customer_name: str | None,
    saved_title: str | None,
) -> str:
    greeting = str(style.get("greeting") or "Assalamu Alaikum").strip()
    name = (customer_name or "").strip()
    title = address_title(style, saved_title)
    address = " ".join(part for part in (name, title) if part)
    if address:
        return f"{greeting} {address}!"
    return f"{greeting}!"


def welcome_line(style: dict[str, Any]) -> str:
    line = str(style.get("welcome_line") or "").strip()
    if not line:
        return ""
    return line.format(shop_name=style.get("shop_name", "our shop"))
