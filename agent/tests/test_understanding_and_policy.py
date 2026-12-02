"""Phase 1 unit tests: understanding, batching waits, policy, validator."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models import Conversation
from app.plan import Plan
from app.policy_engine import check_proactive, check_reply
from app.schemas import CommonMessage
from app.understanding import (
    detect_language,
    fast_heat_check,
    heuristic_understanding,
    message_wait,
    normalize_phone,
)
from app.validator import validate


def make_message(text: str, message_type: str = "text") -> CommonMessage:
    return CommonMessage(
        shop_id="shop_01",
        channel="facebook",
        conversation_id="shop_01:facebook:u1",
        customer_channel_id="u1",
        message_id="m1",
        message_type=message_type,
        content={"text": text},
        received_at=datetime.now(timezone.utc),
    )


def make_conversation(**kwargs) -> Conversation:
    defaults = dict(
        id="shop_01:facebook:u1",
        shop_id="shop_01",
        customer_id="c1",
        channel="facebook",
        mode="auto",
        temperature_level=1,
        temperature_score=0,
    )
    defaults.update(kwargs)
    return Conversation(**defaults)


def test_phone_normalization_accepts_bangla_digits_and_country_code():
    assert normalize_phone("০১৭১২৩৪৫৬৭৮") == "01712345678"
    assert normalize_phone("+8801712345678") == "01712345678"
    assert normalize_phone("hello") is None


def test_language_detection():
    assert detect_language("দাম কত?") == "bn"
    assert detect_language("ei polo ta dam koto") == "banglish"
    assert detect_language("what is the price of this polo") == "en"


def test_understanding_finds_price_stock_and_variant():
    result = heuristic_understanding("black polo M size ache? dam koto?")
    assert "price_query" in result.intents
    assert "stock_query" in result.intents
    assert result.variant is not None
    assert result.variant.size == "M"
    assert result.variant.color == "black"


def test_complaint_is_not_read_as_price():
    result = heuristic_understanding("product ta bhanga, refund chai")
    assert "complaint" in result.intents
    assert "price_query" not in result.intents


def test_fast_heat_check_levels():
    assert fast_heat_check("kobe pabo? reply den").level >= 2
    assert fast_heat_check("taka ferot chai, police e jabo").level == 4
    assert fast_heat_check("dam koto?").level == 1


def test_name_step_rejects_size_and_orders():
    assert heuristic_understanding("Rahim", step="name").name == "Rahim"
    assert heuristic_understanding("M", step="name").name is None
    assert heuristic_understanding("black", step="name").name is None
    assert heuristic_understanding("2", step="name").name is None
    assert heuristic_understanding("dam koto?", step="name").name is None


def test_phone_and_address_in_one_batch_are_both_captured():
    result = heuristic_understanding(
        "01712345678\nHouse 12, Mirpur, Dhaka", step="phone"
    )
    assert result.phone == "01712345678"
    assert result.address == "House 12, Mirpur, Dhaka"


def test_name_phone_and_address_in_one_batch_are_all_captured():
    result = heuristic_understanding(
        "M\nRahim\n01712345678, House 12, Mirpur, Dhaka", step="name"
    )
    assert result.name == "Rahim"
    assert result.phone == "01712345678"
    assert result.address == "House 12, Mirpur, Dhaka"

    same_line = heuristic_understanding(
        "Rahim, House 12, Mirpur, Dhaka, 01712345678", step="name"
    )
    assert same_line.name == "Rahim"
    assert same_line.phone == "01712345678"
    assert "House 12" in same_line.address


def test_address_only_batch_is_not_stored_as_a_name():
    result = heuristic_understanding(
        "01712345678, House 12, Mirpur, Dhaka", step="name"
    )
    assert result.name is None
    assert result.address == "House 12, Mirpur, Dhaka"


def test_variant_batch_can_carry_the_name_on_a_separate_line():
    result = heuristic_understanding("M\nRahim", step="variant")
    assert result.variant.size == "M"
    assert result.name == "Rahim"

    # A single line stays ambiguous and is not guessed.
    assert heuristic_understanding("M Rahim", step="variant").name is None
    assert heuristic_understanding("black polo", step="variant").name is None


def test_batching_waits_follow_f44():
    assert message_wait(make_message("Confirm", "button_click")) == 0.0
    assert message_wait(make_message("human please")) == 0.0
    assert message_wait(make_message("black polo dam koto?")) == 3.0
    assert message_wait(make_message("Hi")) == 8.0
    assert message_wait(make_message("black polo,")) == 8.0
    assert message_wait(make_message("")) == 8.0


def test_policy_engine_blocks_closed_window_and_human_mode():
    now = datetime.now(timezone.utc)

    assert check_reply(make_conversation(), now).allow
    assert not check_reply(make_conversation(mode="human"), now).allow

    closed = make_conversation(reply_window_expires_at=now - timedelta(minutes=1))
    assert not check_reply(closed, now).allow
    assert not check_proactive(closed, now).allow


def test_validator_rejects_invented_numbers_and_informal_pronoun():
    plan = Plan(kind="answer", facts={"product": "Black Polo", "price": 850})
    style = {"max_sentences": 4}

    ok, _ = validate("Black Polo is 850 taka.", plan, style, False)
    assert ok

    ok, reason = validate("Black Polo is 999 taka.", plan, style, False)
    assert not ok and "999" in reason

    ok, _ = validate("Black Polo 850 taka. তুমি নিও।", plan, style, False)
    assert not ok


def test_validator_requires_greeting_on_a_new_chat():
    plan = Plan(kind="greeting", facts={})
    style = {"max_sentences": 3}

    ok, _ = validate("How can I help you?", plan, style, True)
    assert not ok

    ok, _ = validate("Assalamu Alaikum! How can I help you?", plan, style, True)
    assert ok
