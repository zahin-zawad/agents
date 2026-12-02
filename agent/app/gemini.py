"""The two Gemini calls (doc 2.4).

Call 1 understands the batch. Call 2 writes the reply. Both are optional: with
no API key the deterministic fallback keeps the slice runnable and testable.
"""

from __future__ import annotations

import dataclasses
import json
import logging
from typing import Any

import httpx

from .config import settings
from .plan import Plan
from .schemas import Understanding
from .understanding import heuristic_understanding

log = logging.getLogger(__name__)

INTENTS = [
    "greeting", "product_info", "price_query", "stock_query", "order_intent",
    "order_details", "order_confirm", "order_cancel", "order_edit",
    "delivery_query", "payment_query", "policy_query", "order_status",
    "discount_request", "complaint", "human_request", "other",
]

UNDERSTANDING_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "language": {"type": "STRING", "enum": ["bn", "en", "banglish", "mixed"]},
        "intents": {"type": "ARRAY", "items": {"type": "STRING", "enum": INTENTS}},
        "product_text": {"type": "STRING", "nullable": True},
        "variant": {
            "type": "OBJECT",
            "nullable": True,
            "properties": {
                "size": {"type": "STRING", "nullable": True},
                "color": {"type": "STRING", "nullable": True},
            },
        },
        "quantity": {"type": "INTEGER", "nullable": True},
        "temperature": {
            "type": "OBJECT",
            "properties": {
                "level": {"type": "INTEGER"},
                "score": {"type": "INTEGER"},
                "emotion": {"type": "STRING"},
                "reasons": {"type": "ARRAY", "items": {"type": "STRING"}},
            },
        },
        "confidence": {"type": "NUMBER"},
        "name": {"type": "STRING", "nullable": True},
        "phone": {"type": "STRING", "nullable": True},
        "address": {"type": "STRING", "nullable": True},
    },
    "required": ["language", "intents", "temperature", "confidence"],
}

GLOSSARY = (
    "Banglish glossary: dam=koto?=price, ache/available, nai=out of stock, "
    "lagbe=I want, nibo/kinbo=I will buy, delivery charge koto, kobe pabo=when, "
    "vaiya/apu=respectful title. Bangla digits ০-৯ must be read as 0-9."
)


class GeminiClient:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self.api_key = settings.gemini_api_key if api_key is None else api_key
        self.model = model or settings.gemini_model
        self.base_url = base_url or settings.gemini_base_url

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    async def _generate(
        self,
        system: str,
        user: str,
        schema: dict[str, Any] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 800,
    ) -> str | None:
        url = f"{self.base_url}/models/{self.model}:generateContent?key={self.api_key}"
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if schema is not None:
            body["generationConfig"]["responseMimeType"] = "application/json"
            body["generationConfig"]["responseSchema"] = schema

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
                response = await client.post(url, json=body)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPError as error:
            log.warning("gemini request failed: %s", error)
            return None

        try:
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(part.get("text", "") for part in parts).strip()
        except (KeyError, IndexError, TypeError):
            log.warning("unexpected gemini response: %s", json.dumps(data)[:300])
            return None

    async def understand(
        self,
        batch_text: str,
        step: str | None,
        recent: list[str],
    ) -> Understanding:
        if not self.enabled:
            return heuristic_understanding(batch_text, step)

        system = (
            "You extract structured shopping intents from customer messages in "
            "Bangla, English or Banglish. " + GLOSSARY + " "
            f"Allowed intents: {', '.join(INTENTS)}. "
            "Use product_text for product words only. Capture order details "
            "(name, phone, address) only when the customer gave them. "
            f"The current order step is: {step or 'none'}. Return JSON only."
        )
        user = json.dumps({"messages": batch_text, "recent": recent[-6:]})

        raw = await self._generate(system, user, schema=UNDERSTANDING_SCHEMA)
        if not raw:
            return heuristic_understanding(batch_text, step)
        try:
            return Understanding.model_validate_json(raw)
        except Exception:  # noqa: BLE001 - any parse failure falls back
            log.warning("gemini understanding parse failed: %s", raw[:300])
            return heuristic_understanding(batch_text, step)

    async def write_reply(
        self,
        plan: Plan,
        style: dict[str, Any],
        language: str,
        is_new_chat: bool,
        recent: list[str],
    ) -> str | None:
        if not self.enabled:
            return None

        preset = style.get("label") or style.get("preset", "friendly_balanced")
        max_sentences = style.get("max_sentences", 4)
        greeting = style.get("greeting", "Assalamu Alaikum")
        tone = style.get("tone", "warm and clear")
        emoji = style.get("emoji", "light")
        address_style = style.get("address_style", "vaiya_apu")
        agent_name = str(style.get("agent_name") or "").strip()
        closing = str(style.get("closing_line") or "").strip()
        words_avoid = [str(word) for word in (style.get("words_avoid") or []) if str(word).strip()]
        samples = [str(item) for item in (style.get("sample_replies") or []) if str(item).strip()]
        language_name = {
            "bn": "Bangla",
            "en": "English",
            "banglish": "Bangla script (the customer wrote Banglish)",
            "mixed": "the customer's language",
        }.get(language, "the customer's language")

        rules = [
            f"You are the AI sales assistant for {style.get('shop_name', 'the shop')}.",
            f"Write in {language_name}.",
            f"Style preset: {preset}. Tone: {tone}.",
            f"Keep the reply to at most {max_sentences} sentences.",
            (
                "Use no emoji."
                if emoji == "none"
                else "Use at most one emoji, and only when it feels natural."
            ),
            (
                "Address the customer as Vaiya or Apu only when their title is known; "
                "otherwise use their name with polite wording."
                if address_style == "vaiya_apu"
                else "Address the customer as Sir or Madam only when their title is known; "
                "otherwise use their name with polite wording."
            ),
            "Use ONLY the facts in the plan JSON. Never invent or change a price, "
            "stock number, delivery charge or total. Style changes wording only.",
            "In Bangla use the respectful আপনি, never তুমি or তুই.",
            f"If is_new_chat is true, start with the greeting '{greeting}'.",
            "Ask at most one question.",
            "Do not promise refunds, discounts or policies that are not in the facts.",
        ]
        if agent_name:
            rules.append(f"If you introduce yourself, say you are {agent_name}.")
        if closing:
            rules.append(f"End with this closing line: {closing}")
        if words_avoid:
            rules.append("Never use these words: " + ", ".join(words_avoid) + ".")
        if samples:
            rules.append("Match the shop's voice. Example replies: " + " | ".join(samples[:5]))
        rules.append("Return only the message text.")

        system = " ".join(rules)
        user = json.dumps(
            {
                "plan": dataclasses.asdict(plan),
                "language": language,
                "is_new_chat": is_new_chat,
                "recent": recent[-4:],
            },
            ensure_ascii=False,
        )
        return await self._generate(system, user)
