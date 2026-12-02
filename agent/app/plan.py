from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Plan:
    """The code-owned decision. Gemini may phrase it but cannot change it."""

    kind: str
    facts: dict[str, Any] = field(default_factory=dict)
    question: str | None = None
    choices: list[dict] = field(default_factory=list)
    order_id: str | None = None
    language: str = "en"
    reason: str | None = None
    order_summary: str | None = None
