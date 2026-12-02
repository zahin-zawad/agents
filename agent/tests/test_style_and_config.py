"""Style presets (F29) and the shop configuration file (F25)."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.composer import ensure_greeting
from app.db import Base
from app.models import Shop
from app.plan import Plan
from app.shop_config import apply_config, load_config
from app.style import greeting_line, resolve_style
from app.validator import validate


def test_presets_set_length_and_tone():
    casual = resolve_style({"preset": "casual_short"}, "Demo")
    balanced = resolve_style({"preset": "friendly_balanced"}, "Demo")
    professional = resolve_style({"preset": "professional_detailed"}, "Demo")

    assert casual["max_sentences"] == 2
    assert balanced["max_sentences"] == 4
    assert professional["max_sentences"] == 8
    assert casual["emoji"] == "light"
    assert professional["emoji"] == "none"
    assert professional["address_style"] == "sir_madam"


def test_preset_aliases_and_overrides():
    style = resolve_style(
        {"preset": "Casual and Short", "greeting": "Hello", "max_sentences": 1},
        "Demo",
        {"max_sentences": 3},
    )
    assert style["preset"] == "casual_short"
    assert style["greeting"] == "Hello"
    assert style["max_sentences"] == 3


def test_unknown_preset_falls_back_to_balanced():
    assert resolve_style({"preset": "nonsense"}, "Demo")["preset"] == "friendly_balanced"


def test_greeting_uses_saved_title_only_when_known():
    style = resolve_style({"preset": "casual_short"}, "Demo")
    assert greeting_line(style, "Rahim", None) == "Assalamu Alaikum Rahim!"
    assert greeting_line(style, "Rahim", "apu") == "Assalamu Alaikum Rahim Apu!"
    assert greeting_line(style, None, None) == "Assalamu Alaikum!"


def test_professional_greeting_adds_shop_welcome():
    style = resolve_style({"preset": "professional_detailed"}, "Demo Shop")
    text = ensure_greeting("How can I help?", style, True, "Rahim", None)
    assert text.startswith("Assalamu Alaikum Rahim!")
    assert "Welcome to Demo Shop" in text


def test_validator_enforces_emoji_rule():
    plan = Plan(kind="answer", facts={"product": "Black Polo", "price": 850})
    professional = resolve_style({"preset": "professional_detailed"}, "Demo")
    casual = resolve_style({"preset": "casual_short"}, "Demo")

    ok, reason = validate(
        "Assalamu Alaikum! Black Polo is 850 taka. 😊", plan, professional, True
    )
    assert not ok
    assert reason == "emoji not allowed"

    ok, _ = validate(
        "Assalamu Alaikum! Black Polo is 850 taka. 😊", plan, casual, True
    )
    assert ok

    ok, reason = validate(
        "Assalamu Alaikum! Black Polo is 850 taka. 😊😊", plan, casual, True
    )
    assert not ok
    assert reason == "too many emoji"


@pytest.fixture()
def session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = factory()
    try:
        yield db
    finally:
        db.close()


def test_shop_config_file_is_applied(session, tmp_path):
    path = tmp_path / "shop.yaml"
    path.write_text(
        """
shop_id: shop_test
name: Test Shop
settings:
  currency: BDT
  channel_styles:
    facebook:
      preset: casual_short
style:
  preset: professional_detailed
  greeting: Hello
  closing_line: Thank you
""",
        encoding="utf-8",
    )

    config = load_config(str(path))
    shop = apply_config(session, config)
    session.commit()

    assert shop.id == "shop_test"
    assert shop.name == "Test Shop"
    assert shop.style["preset"] == "professional_detailed"
    assert shop.style["max_sentences"] == 8
    assert shop.style["greeting"] == "Hello"
    assert shop.style["closing_line"] == "Thank you"
    assert shop.settings["currency"] == "BDT"
    assert shop.settings["channel_styles"]["facebook"]["preset"] == "casual_short"


def test_shop_config_is_idempotent(session, tmp_path):
    path = tmp_path / "shop.yaml"
    path.write_text("shop_id: shop_test\nname: One\nstyle:\n  preset: casual_short\n")
    apply_config(session, load_config(str(path)))
    session.commit()

    path.write_text("shop_id: shop_test\nname: Two\nstyle:\n  preset: friendly_balanced\n")
    shop = apply_config(session, load_config(str(path)))
    session.commit()

    assert shop.name == "Two"
    assert shop.style["preset"] == "friendly_balanced"
    assert shop.style["max_sentences"] == 4
    assert session.query(Shop).count() == 1
