"""Intent routing. Every branch produces a code-owned Plan."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import order_engine
from .models import Conversation, Customer, DeliveryZone, Shop
from .plan import Plan
from .schemas import Understanding


def product_plan(
    session: Session,
    shop: Shop,
    understanding: Understanding,
    raw_text: str,
) -> Plan:
    product = order_engine.resolve_product(
        session, shop.id, understanding.product_text or raw_text
    )
    if product is None:
        return Plan(
            kind="clarify",
            facts={},
            question="Which product do you mean? You can send the product name.",
        )

    offer = order_engine.active_offer(session, shop.id, product.id)
    unit_price = order_engine.effective_price(product, offer)
    available = sum(variant.available for variant in product.variants)

    facts: dict = {
        "product": product.name,
        "price": unit_price,
        "stock_available": available,
    }

    if understanding.variant and (
        understanding.variant.size or understanding.variant.color
    ):
        variant = order_engine.select_variant(
            product, understanding.variant.size, understanding.variant.color
        )
        if variant is not None:
            facts["stock_available"] = variant.available
            if variant.size:
                facts["size"] = variant.size
            if variant.color:
                facts["color"] = variant.color

    if facts["stock_available"] <= 0:
        return Plan(
            kind="answer",
            facts=facts,
            question="Would you like me to suggest a similar item?",
        )

    return Plan(kind="answer", facts=facts, question="Would you like to order it?")


def delivery_plan(session: Session, shop: Shop) -> Plan:
    zones = session.scalars(
        select(DeliveryZone).where(DeliveryZone.shop_id == shop.id)
    ).all()
    facts: dict = {}
    for zone in zones:
        if "inside" in zone.zone.lower():
            facts["inside_dhaka"] = zone.charge
        elif "outside" in zone.zone.lower():
            facts["outside_dhaka"] = zone.charge
    question = "Please share your area and district so I can confirm the charge."
    return Plan(kind="answer", facts=facts, question=question)


def route(
    session: Session,
    shop: Shop,
    conversation: Conversation,
    customer: Customer,
    understanding: Understanding,
    raw_text: str,
    channel: str,
) -> Plan:
    intents = set(understanding.intents)
    draft = order_engine.get_draft(session, conversation)

    if "human_request" in intents:
        return Plan(kind="handoff", facts={}, reason="human_request")
    if "complaint" in intents:
        return Plan(kind="handoff", facts={}, reason="complaint")

    if "order_confirm" in intents:
        return order_engine.confirm_order(
            session, shop, conversation, customer, channel
        )
    if "order_cancel" in intents:
        return order_engine.cancel_order(session, conversation)
    if "order_edit" in intents:
        return order_engine.edit_order(session, conversation)

    if (
        intents & {"order_intent", "order_details"}
        or draft is not None
        or (draft is not None and draft.step in order_engine.ORDER_STEPS)
    ):
        return order_engine.advance_order(
            session, conversation, customer, understanding, raw_text
        )

    if intents & {"price_query", "stock_query", "product_info"}:
        return product_plan(session, shop, understanding, raw_text)

    if "delivery_query" in intents:
        return delivery_plan(session, shop)

    if "payment_query" in intents:
        return Plan(
            kind="answer",
            facts={"payment_method": "Cash on Delivery"},
            question="Would you like to order?",
        )

    if "greeting" in intents:
        return Plan(kind="greeting", facts={})

    if "policy_query" in intents:
        # Knowledge base arrives in Phase 2; hand over instead of guessing.
        return Plan(kind="handoff", facts={}, reason="knowledge_base_not_ready")

    # A bare product name ("black polo") is common in Banglish chats. Try the
    # catalog before asking the customer to repeat themselves.
    plan = product_plan(session, shop, understanding, raw_text)
    if plan.kind == "answer" and "product" in plan.facts:
        return plan

    return Plan(
        kind="clarify",
        facts={},
        question="Could you tell me which product you are interested in?",
    )
