"""Channel Policy Engine (F31), Phase 1 scope.

Phase 1 only sends replies to a customer who just messaged, so the reply window
is open. The checks still exist so proactive messages cannot bypass them later.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .models import Conversation


@dataclass
class Decision:
    allow: bool
    reason: str = ""


def check_reply(conversation: Conversation, at: datetime) -> Decision:
    if conversation.mode == "human":
        return Decision(False, "human_mode")
    if (
        conversation.reply_window_expires_at is not None
        and conversation.reply_window_expires_at < at
    ):
        return Decision(False, "window_closed")
    return Decision(True)


def check_proactive(conversation: Conversation, at: datetime) -> Decision:
    """Used by follow-ups and alerts in later phases."""
    decision = check_reply(conversation, at)
    if not decision.allow:
        return decision
    return Decision(True)
