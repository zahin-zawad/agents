"""Reply validator (F21): every number must exist in the verified facts."""

from __future__ import annotations

import re
from typing import Any

from .plan import Plan
from .understanding import normalize_digits

NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def _numbers(text: str):
    for match in NUMBER_RE.findall(normalize_digits(text)):
        yield match.replace(",", "")


def _collect(value: Any, out: set[str]) -> None:
    if isinstance(value, dict):
        for item in value.values():
            _collect(item, out)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect(item, out)
    elif isinstance(value, bool):
        return
    elif isinstance(value, (int, float)):
        out.add(str(int(value)) if float(value).is_integer() else str(value))
    elif isinstance(value, str):
        for number in _numbers(value):
            out.add(number)


def allowed_numbers(plan: Plan) -> set[str]:
    out: set[str] = set()
    _collect(plan.facts, out)
    if plan.order_id:
        _collect(plan.order_id, out)
    if plan.order_summary:
        _collect(plan.order_summary, out)
    # Questions and clarifying prompts are written by code and may contain
    # safe numbers (for example "11 digits"). Facts still gate every claim.
    if plan.question:
        _collect(plan.question, out)
    return out


def validate(
    text: str,
    plan: Plan,
    style: dict[str, Any],
    is_new_chat: bool,
) -> tuple[bool, str]:
    allowed = allowed_numbers(plan)

    for number in _numbers(text):
        if number in allowed:
            continue
        if number.endswith(".0") and number[:-2] in allowed:
            continue
        return False, f"unexpected number {number}"

    if "\u09a4\u09c1\u09ae\u09bf" in text or "\u09a4\u09c1\u0987" in text:
        return False, "disallowed pronoun"

    emoji_rule = style.get("emoji", "light")
    emoji_count = len(EMOJI_RE.findall(text))
    if emoji_rule == "none" and emoji_count:
        return False, "emoji not allowed"
    if emoji_rule == "light" and emoji_count > 1:
        return False, "too many emoji"

    if is_new_chat:
        from .composer import GREETING_MARKERS

        if not any(marker in text.lower() for marker in GREETING_MARKERS):
            return False, "missing greeting"

    max_sentences = style.get("max_sentences")
    if max_sentences:
        sentences = [s for s in re.split(r"[.!?\u0964]+", text) if s.strip()]
        if len(sentences) > max_sentences + 2:
            return False, "too long"

    return True, ""
