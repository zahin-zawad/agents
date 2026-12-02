"""Code-only helpers for language, intent, heat and batching.

These run without any AI call. Gemini call 1 is used when available; these
heuristics keep the system useful offline and provide the fast heat check and
message-batching wait (F44/F45).
"""

from __future__ import annotations

import re

from .schemas import CommonMessage, Temperature, Understanding, VariantGuess

BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
PHONE_RE = re.compile(r"(?:\+?88)?(01[3-9]\d{8})")


def normalize_digits(text: str) -> str:
    return text.translate(BANGLA_DIGITS)


def normalize_phone(text: str) -> str | None:
    digits = re.sub(r"[^\d]", "", normalize_digits(text))
    if digits.startswith("88") and len(digits) == 13:
        digits = digits[2:]
    match = PHONE_RE.search(digits)
    return match.group(1) if match else None


def _has(text: str, keyword: str) -> bool:
    if keyword.isascii() and keyword.replace(" ", "").isalpha():
        return re.search(rf"\b{re.escape(keyword)}\b", text) is not None
    return keyword in text


def _has_any(text: str, keywords: list[str]) -> bool:
    return any(_has(text, keyword) for keyword in keywords)


def _looks_like_address(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    lower = stripped.lower()
    if _has_any(lower, ADDRESS_HINTS):
        return True
    if len(stripped) < 6:
        return False
    if "," in stripped:
        return True
    return any(character.isdigit() for character in stripped) and len(stripped.split()) >= 2


def _without_phone(text: str) -> str:
    cleaned = PHONE_RE.sub("", normalize_digits(text))
    return cleaned.strip(" \t\r\n,.-")


def _looks_like_name(text: str) -> str | None:
    """A cautious fallback for the name step.

    Sizes, colours, quantities and questions must never be stored as a name:
    a customer answering "M" to a size question is not called M.
    """
    candidate = text.strip()
    if not candidate or len(candidate.split()) > 4:
        return None
    if _looks_like_address(candidate):
        return None
    if any(character.isdigit() for character in candidate):
        return None
    if "," in candidate:
        return None
    lower = candidate.lower()
    if lower in QUANTITY_WORDS or lower in COLORS:
        return None
    if SIZE_RE.fullmatch(lower):
        return None
    if any(_has(lower, keyword) for keyword in _all_intent_keywords()):
        return None
    return candidate


def _all_intent_keywords() -> list[str]:
    return [keyword for keywords in INTENT_KEYWORDS.values() for keyword in keywords]


INTENT_KEYWORDS: dict[str, list[str]] = {
    "price_query": ["dam", "dam koto", "price", "koto", "rate", "দাম", "কত"],
    "stock_query": ["stock", "ache", "available", "nai", "স্টক", "আছে"],
    "order_intent": ["nibo", "kinbo", "lagbe", "order", "book", "কিনব", "নিব"],
    "order_confirm": ["confirm", "confirmed", "konfirm", "নিশ্চিত", "কনফার্ম"],
    "order_cancel": ["cancel", "cancelled", "batal", "বাতিল"],
    "order_edit": ["edit", "change", "পরিবর্তন"],
    "delivery_query": ["delivery", "shipping", "kobe pabo", "ডেলিভারি", "কবে পাবো"],
    "payment_query": ["bkash", "nagad", "cod", "payment", "পেমেন্ট"],
    "policy_query": ["return", "exchange", "warranty", "policy", "ফেরত", "বদল"],
    "human_request": ["human", "agent", "manager", "manush", "talk to", "ম্যানেজার"],
    "complaint": ["bhanga", "damaged", "problem", "refund", "ferot", "ভাঙা", "সমস্যা"],
    "greeting": ["hi", "hello", "salam", "assalamu", "হাই", "আসসালামু"],
    "discount_request": ["discount", "kom kore", "cheap", "কম"],
}

SIZE_RE = re.compile(r"\b(xxl|xl|xs|s|m|l)\b", re.IGNORECASE)
COLORS = [
    "black", "white", "red", "blue", "green", "navy", "grey", "gray", "pink",
    "কালো", "সাদা", "লাল", "নীল", "সবুজ",
]
QUANTITY_WORDS = {
    "one": 1, "ek": 1, "dui": 2, "two": 2, "duita": 2, "tin": 3, "three": 3,
}

ADDRESS_HINTS = [
    "house", "road", "street", "lane", "block", "sector", "area", "thana",
    "district", "bazar", "bazar", "mirpur", "uttara", "dhanmondi", "gulshan",
    "banani", "savar", "gazipur", "narayanganj", "dhaka", "chattogram",
    "sylhet", "khulna", "rajshahi", "barishal", "rangpur", "mymensingh",
]

ANGER_SIGNALS = [
    "ferot", "refund", "police", "consumer", "review dibo", "post korbo",
    "থানা", "ভাঙা", "চোর", "fraud", "worst", "useless",
]
HUMAN_SIGNALS = ["human", "agent", "manager", "manush", "talk to", "ম্যানেজার"]
NUISANCE_SIGNALS = ["kobe pabo", "reply den", "keu ase", "waiting", "কবে পাবো"]


def detect_language(text: str) -> str:
    if re.search(r"[\u0980-\u09FF]", text):
        return "bn"
    latin = re.findall(r"[a-zA-Z]+", text.lower())
    banglish = {
        "dam", "koto", "ache", "nai", "nibo", "kinbo", "lagbe", "kobe",
        "pabo", "beshi", "kom", "vai", "vaiya", "apu", "ektu", "ki",
    }
    if sum(1 for word in latin if word in banglish) >= 1:
        return "banglish"
    return "en"


def fast_heat_check(text: str) -> Temperature:
    lower = text.lower()
    if _has_any(lower, ANGER_SIGNALS):
        return Temperature(level=4, score=80, emotion="angry", reasons=["complaint"])
    if text.count("!") >= 3 or text.count("?") >= 3:
        return Temperature(level=3, score=55, emotion="frustrated", reasons=["impatience"])
    if _has_any(lower, NUISANCE_SIGNALS):
        return Temperature(level=2, score=30, emotion="impatient", reasons=["slow reply"])
    return Temperature(level=1, score=5, emotion="calm", reasons=[])


def heuristic_understanding(text: str, step: str | None = None) -> Understanding:
    raw = text or ""
    lower = normalize_digits(raw).lower()
    intents: list[str] = []

    # Complaint is checked first so "damaged" is not read as "dam".
    for intent, keywords in INTENT_KEYWORDS.items():
        if _has_any(lower, keywords):
            intents.append(intent)
    if not intents:
        intents = ["other"]

    size_match = SIZE_RE.search(lower)
    color = next((color for color in COLORS if color in lower), None)
    variant = None
    if size_match or color:
        variant = VariantGuess(
            size=size_match.group(1).upper() if size_match else None,
            color=color,
        )

    phone = normalize_phone(raw)

    quantity = None
    if step in (None, "product", "variant", "quantity") and not phone:
        qty_match = re.search(r"(\d+)\s*(?:pcs|pc|piece|ta|টা)?", lower)
        if qty_match:
            quantity = int(qty_match.group(1))
        else:
            for word, value in QUANTITY_WORDS.items():
                if _has(lower, word):
                    quantity = value
                    break

    name = None
    address = None
    if step in {"variant", "quantity", "name", "phone", "address"}:
        # A batch can carry several details at once ("Rahim", the phone and the
        # address). Split it into segments and classify each one instead of
        # looking only at the whole string.
        segments = [
            part.strip()
            for part in re.split(r"[\n,]+", normalize_digits(raw))
            if part.strip()
        ]
        non_phone = [cleaned for cleaned in (_without_phone(part) for part in segments) if cleaned]

        # At the variant/quantity step a name is only taken from a clearly
        # separate line, so "black polo" or "M Rahim" never becomes a name.
        name_step = step == "name" or (step in {"variant", "quantity"} and len(segments) > 1)
        if name_step:
            for segment in non_phone:
                if _looks_like_address(segment):
                    continue
                candidate = _looks_like_name(segment)
                if candidate:
                    name = candidate
                    break

        if step in {"name", "phone", "address"}:
            if step == "address":
                address = raw.strip() or None
            else:
                address_parts = [
                    segment
                    for segment in non_phone
                    if segment != name
                    and not SIZE_RE.fullmatch(segment.lower())
                    and segment.lower() not in COLORS
                ]
                candidate_address = ", ".join(address_parts)
                if candidate_address and _looks_like_address(candidate_address):
                    address = candidate_address

    confidence = 0.72 if intents != ["other"] else 0.45

    return Understanding(
        language=detect_language(raw),
        intents=intents,
        product_text=raw.strip() or None,
        variant=variant,
        quantity=quantity,
        temperature=fast_heat_check(raw),
        confidence=confidence,
        name=name,
        phone=phone,
        address=address,
    )


def message_wait(
    message: CommonMessage,
    fast: float = 3.0,
    mid: float = 5.0,
    slow: float = 8.0,
) -> float:
    """How long to wait after this message (F44, code only)."""
    if message.message_type == "button_click":
        return 0.0

    text = str(message.content.get("text") or "").strip()
    lower = normalize_digits(text).lower()

    if not text:
        return slow  # media with no text
    if _has_any(lower, ANGER_SIGNALS) or _has_any(lower, HUMAN_SIGNALS):
        return 0.0
    if _is_unfinished(lower, text):
        return slow
    if "?" in text or _looks_complete(lower):
        return fast
    return mid


def _is_unfinished(lower: str, original: str) -> bool:
    stripped = lower.strip()
    if stripped in {"hi", "hello", "salam", "assalamu", "hey", "হাই"}:
        return True
    if stripped.endswith((",", "...", " and", " ar", " ebong", "&")):
        return True
    if stripped in {"wait", "ektu", "ek minute", "hold on"}:
        return True
    if len(stripped.split()) <= 1 and "?" not in stripped:
        return True
    return False


def _looks_complete(lower: str) -> bool:
    if _has_any(lower, ["price", "dam", "koto", "stock", "ache", "delivery", "order"]):
        return True
    return len(lower.split()) >= 4
