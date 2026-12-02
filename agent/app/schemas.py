from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

MessageType = Literal["text", "voice", "image", "document", "comment", "button_click"]


class CommonMessage(BaseModel):
    shop_id: str
    channel: str
    conversation_id: str
    customer_channel_id: str
    message_id: str | None = None
    message_type: MessageType
    content: dict[str, Any] = Field(default_factory=dict)
    reply_context: dict[str, Any] | None = None
    received_at: datetime


class AgentJob(BaseModel):
    shop_id: str
    channel: str
    conversation_id: str
    customer_channel_id: str
    messages: list[CommonMessage]
    first_at: datetime
    closed_at: datetime


class Choice(BaseModel):
    id: str
    label: str


class Attachment(BaseModel):
    kind: Literal["image", "document"]
    ref: str


class OutboundPayload(BaseModel):
    text: str
    choices: list[Choice] | None = None
    attachments: list[Attachment] | None = None


class OutboundMessage(BaseModel):
    shop_id: str
    channel: str
    conversation_id: str
    customer_channel_id: str
    reply_context: dict[str, Any] | None = None
    payload: OutboundPayload
    idempotency_key: str


# ---- Understanding (Gemini call 1 output, doc 4 F03) ----


class VariantGuess(BaseModel):
    size: str | None = None
    color: str | None = None


class Temperature(BaseModel):
    level: int = 1
    score: int = 0
    emotion: str = "calm"
    reasons: list[str] = Field(default_factory=list)


class Understanding(BaseModel):
    language: str = "mixed"
    intents: list[str] = Field(default_factory=list)
    product_text: str | None = None
    variant: VariantGuess | None = None
    quantity: int | None = None
    temperature: Temperature = Field(default_factory=Temperature)
    confidence: float = 0.0

    # Order details captured from the batch.
    name: str | None = None
    phone: str | None = None
    address: str | None = None
