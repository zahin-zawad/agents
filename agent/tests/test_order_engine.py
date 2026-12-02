"""Order engine tests on an in-memory SQLite database."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import order_engine
from app.crypto import encrypt
from app.db import Base
from app.models import (
    Conversation,
    Customer,
    DeliveryZone,
    Order,
    OrderDraft,
    Product,
    Shop,
    Variant,
)
from app.schemas import Understanding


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


def build_world(session):
    shop = Shop(id="shop_01", name="Demo", settings={}, style={})
    customer = Customer(id="cust_1", shop_id=shop.id)
    conversation = Conversation(
        id="shop_01:facebook:cust_1",
        shop_id=shop.id,
        customer_id=customer.id,
        channel="facebook",
        mode="auto",
    )
    product = Product(shop_id=shop.id, name="Black Polo", price=1000, active=True)
    product.variants.append(Variant(size="M", color="Black", stock=5))
    product.variants.append(Variant(size="L", color="Black", stock=2))
    session.add_all(
        [
            shop,
            customer,
            conversation,
            product,
            DeliveryZone(
                shop_id=shop.id,
                zone="Inside Dhaka",
                districts=["mirpur", "dhaka"],
                charge=80,
                free_delivery_above=9999,
            ),
        ]
    )
    session.commit()
    return shop, customer, conversation, product


def test_product_resolution_is_fuzzy_but_bounded(session):
    _, _, _, product = build_world(session)
    assert order_engine.resolve_product(session, "shop_01", "black polo").id == product.id
    assert order_engine.resolve_product(session, "shop_01", "kalo polo") is None
    assert order_engine.resolve_product(session, "shop_01", "completely unrelated thing") is None


def test_validators():
    assert order_engine.validate_phone("01712345678")
    assert order_engine.validate_phone("+8801712345678")
    assert not order_engine.validate_phone("12345")
    assert order_engine.validate_address("House 12, Road 5, Mirpur, Dhaka")
    assert not order_engine.validate_address("Dhaka")


def test_order_steps_ask_one_question_at_a_time(session):
    _, _, conversation, product = build_world(session)
    customer = session.get(Customer, conversation.customer_id)

    # The product has more than one variant, so size/colour comes first.
    plan = order_engine.advance_order(
        session,
        conversation,
        customer,
        Understanding(product_text="black polo", variant={"color": "Black"}, quantity=1),
        "black polo",
    )
    assert plan.kind == "ask"
    assert "size" in plan.question.lower()

    plan = order_engine.advance_order(
        session,
        conversation,
        customer,
        Understanding(product_text="M", variant={"size": "M"}),
        "M",
    )
    assert plan.kind == "ask"
    assert "name" in plan.question.lower()

    draft = order_engine.get_draft(session, conversation)
    draft.name = "Rahim"
    plan = order_engine.advance_order(
        session,
        conversation,
        customer,
        Understanding(),
        "",
    )
    assert plan.kind == "ask"
    assert "mobile" in plan.question.lower()


def test_variant_attributes_are_accumulated_across_messages(session):
    _, _, conversation, _ = build_world(session)
    customer = session.get(Customer, conversation.customer_id)

    plan = order_engine.advance_order(
        session,
        conversation,
        customer,
        Understanding(product_text="black polo", variant={"color": "black"}),
        "black polo",
    )
    assert "size" in plan.question.lower()

    plan = order_engine.advance_order(
        session,
        conversation,
        customer,
        Understanding(variant={"size": "M"}),
        "M",
    )
    assert "name" in plan.question.lower()

    draft = order_engine.get_draft(session, conversation)
    variant = session.get(Variant, draft.variant_id)
    assert (variant.size, variant.color) == ("M", "Black")


def test_unavailable_variant_is_reported_not_silently_changed(session):
    _, _, conversation, _ = build_world(session)
    customer = session.get(Customer, conversation.customer_id)

    plan = order_engine.advance_order(
        session,
        conversation,
        customer,
        Understanding(product_text="black polo", variant={"size": "XXL"}),
        "black polo XXL",
    )
    assert plan.kind == "ask"
    assert "xxl" in plan.question.lower()
    assert "size" in plan.question.lower()


def test_confirm_creates_one_order_with_correct_total(session):
    shop, customer, conversation, product = build_world(session)
    draft = OrderDraft(
        conversation_id=conversation.id,
        shop_id=shop.id,
        customer_id=customer.id,
        product_id=product.id,
        variant_id=product.variants[0].id,
        quantity=2,
        name="Rahim",
        phone_enc=encrypt("01712345678"),
        address_enc=encrypt("House 12, Mirpur, Dhaka"),
        step="summary",
    )
    session.add(draft)
    session.commit()

    plan = order_engine.confirm_order(
        session, shop, conversation, customer, "facebook"
    )
    session.commit()

    assert plan.kind == "confirmed"
    order = session.query(Order).one()
    assert order.subtotal == 2000
    assert order.delivery_charge == 80
    assert order.total == 2080
    assert product.variants[0].sold_by_assistant == 2
    assert order.items[0].quantity == 2

    # The draft is gone, so a replay cannot create a second order.
    again = order_engine.confirm_order(
        session, shop, conversation, customer, "facebook"
    )
    assert again.kind == "clarify"
    assert session.query(Order).count() == 1
