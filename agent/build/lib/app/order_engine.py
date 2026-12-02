"""Code-owned product, delivery and order logic. No AI in this module."""

from __future__ import annotations

import difflib
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .crypto import decrypt, encrypt
from .models import (
    Conversation,
    Customer,
    DeliveryZone,
    Offer,
    Order,
    OrderDraft,
    OrderItem,
    Product,
    Shop,
    Variant,
)
from .plan import Plan
from .schemas import Understanding

ORDER_STEPS = {"product", "variant", "quantity", "name", "phone", "address", "summary"}


def now() -> datetime:
    return datetime.now(timezone.utc)


def get_draft(session: Session, conversation: Conversation) -> OrderDraft | None:
    return session.scalar(
        select(OrderDraft).where(OrderDraft.conversation_id == conversation.id)
    )


def get_or_create_draft(
    session: Session, conversation: Conversation, customer: Customer
) -> OrderDraft:
    draft = get_draft(session, conversation)
    if draft is None:
        draft = OrderDraft(
            conversation_id=conversation.id,
            shop_id=conversation.shop_id,
            customer_id=customer.id,
            step="product",
        )
        session.add(draft)
        session.flush()
    return draft


def resolve_product(session: Session, shop_id: str, text: str | None) -> Product | None:
    needle = (text or "").strip().lower()
    if not needle:
        return None
    products = session.scalars(
        select(Product).where(Product.shop_id == shop_id, Product.active.is_(True))
    ).all()

    def names(product: Product) -> list[str]:
        return [product.name, *(product.other_names or [])]

    for product in products:
        if any(name and name.lower() == needle for name in names(product)):
            return product
    for product in products:
        if any(name and name.lower() in needle for name in names(product)):
            return product

    best: Product | None = None
    best_score = 0.0
    for product in products:
        for name in names(product):
            if not name:
                continue
            score = difflib.SequenceMatcher(None, needle, name.lower()).ratio()
            if score > best_score:
                best_score = score
                best = product
    return best if best_score >= 0.72 else None


SIZE_ALIASES = {
    "small": "S",
    "medium": "M",
    "large": "L",
    "x-large": "XL",
    "extra large": "XL",
    "2xl": "XXL",
    "xx-large": "XXL",
}


def normalize_size(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip()
    return SIZE_ALIASES.get(cleaned.lower(), cleaned.upper())


def normalize_color(value: str | None) -> str | None:
    if not value:
        return None
    return value.strip().title()


def variant_candidates(
    product: Product, size: str | None, color: str | None
) -> list[Variant]:
    candidates = list(product.variants)
    if size:
        candidates = [
            variant
            for variant in candidates
            if (variant.size or "").lower() == size.lower()
        ]
    if color:
        candidates = [
            variant
            for variant in candidates
            if (variant.color or "").lower() == color.lower()
        ]
    return candidates


def select_variant(
    product: Product, size: str | None, color: str | None
) -> Variant | None:
    """Pick a variant only when the request identifies exactly one.

    A colour alone ("black polo") is not enough when three black sizes exist;
    the agent must ask instead of choosing stock for the customer.
    """
    variants = list(product.variants)
    if not variants:
        return None
    if not size and not color:
        return variants[0] if len(variants) == 1 else None
    candidates = variant_candidates(product, size, color)
    return candidates[0] if len(candidates) == 1 else None


def variant_question(
    size: str | None, color: str | None, candidates: list[Variant]
) -> str:
    if not size:
        sizes = sorted({variant.size for variant in candidates if variant.size})
        if sizes:
            return f"Which size would you like? Available sizes: {', '.join(sizes)}."
    if not color:
        colors = sorted({variant.color for variant in candidates if variant.color})
        if colors:
            return f"Which colour would you like? Available colours: {', '.join(colors)}."
    return "Which size or colour would you like?"


def active_offer(
    session: Session, shop_id: str, product_id: str | None, at: datetime | None = None
) -> Offer | None:
    at = at or now()
    offers = session.scalars(
        select(Offer).where(Offer.shop_id == shop_id, Offer.active.is_(True))
    ).all()
    for offer in offers:
        if offer.product_ref not in (None, "", "All", product_id):
            continue
        if offer.start_date and offer.start_date > at:
            continue
        if offer.end_date and offer.end_date < at:
            continue
        return offer
    return None


def effective_price(product: Product, offer: Offer | None) -> int:
    price = int(product.price)
    if offer is None:
        return price
    if offer.discount_type == "percent":
        return max(0, round(price * (1 - offer.value / 100)))
    if offer.discount_type == "amount":
        return max(0, price - int(offer.value))
    if offer.discount_type == "new_price":
        return max(0, int(offer.value))
    return price


def delivery_charge(
    session: Session,
    shop_id: str,
    address: str | None,
    subtotal: int,
    offer: Offer | None = None,
) -> tuple[int, str]:
    if offer is not None and offer.free_delivery and subtotal >= offer.minimum_order:
        return 0, offer.zone or "promotion"

    addr = (address or "").lower()
    zones = session.scalars(
        select(DeliveryZone).where(DeliveryZone.shop_id == shop_id)
    ).all()
    for zone in zones:
        if any(str(district).lower() in addr for district in (zone.districts or [])):
            if zone.free_delivery_above is not None and subtotal >= zone.free_delivery_above:
                return 0, zone.zone
            return zone.charge, zone.zone
    return 130, "Outside Dhaka"


def validate_phone(phone: str | None) -> bool:
    digits = re.sub(r"[^\d]", "", phone or "")
    if digits.startswith("88") and len(digits) == 13:
        digits = digits[2:]
    return bool(re.fullmatch(r"01[3-9]\d{8}", digits))


def validate_address(address: str | None) -> bool:
    text = (address or "").strip()
    if len(text) < 6:
        return False
    parts = [part for part in re.split(r"[,/]", text) if part.strip()]
    return len(parts) >= 2 or len(text.split()) >= 3


def summary_text(
    product: Product,
    variant: Variant | None,
    quantity: int,
    subtotal: int,
    charge: int,
    address: str | None,
) -> str:
    variant_bits = " ".join(filter(None, [variant.size if variant else None, variant.color if variant else None]))
    label = f"{product.name} ({variant_bits})" if variant_bits else product.name
    total = subtotal + charge
    lines = [
        "Your order",
        f"{quantity} x {label}   {subtotal} taka",
        f"Delivery charge      {charge} taka",
        f"Total                {total} taka",
        "Payment: Cash on Delivery",
    ]
    if address:
        lines.append(f"Address: {address}")
    return "\n".join(lines)


def advance_order(
    session: Session,
    conversation: Conversation,
    customer: Customer,
    understanding: Understanding,
    raw_text: str,
) -> Plan:
    draft = get_or_create_draft(session, conversation, customer)

    # Merge everything the batch gave us.
    product = session.get(Product, draft.product_id) if draft.product_id else None
    productish = bool(
        set(understanding.intents)
        & {"order_intent", "order_details", "product_info", "price_query", "stock_query"}
    )
    changed_product = False
    if understanding.product_text and (product is None or productish):
        found = resolve_product(session, conversation.shop_id, understanding.product_text)
        if found is not None:
            if product is None or found.id != product.id:
                changed_product = True
            product = found
            draft.product_id = found.id
    if product is None:
        draft.step = "product"
        return Plan(
            kind="ask",
            question="Sure. Which product would you like to order?",
            facts={},
        )

    if changed_product:
        draft.variant_id = None
        draft.attr_size = None
        draft.attr_color = None
        draft.quantity = None

    guess = understanding.variant
    if guess and (guess.size or guess.color):
        if guess.size:
            draft.attr_size = normalize_size(guess.size)
        if guess.color:
            draft.attr_color = normalize_color(guess.color)

    candidates = variant_candidates(product, draft.attr_size, draft.attr_color)
    variant = session.get(Variant, draft.variant_id) if draft.variant_id else None
    if variant is not None and variant not in candidates:
        variant = None
        draft.variant_id = None

    if variant is None:
        warning = None
        if not candidates and (draft.attr_size or draft.attr_color):
            # The requested combination does not exist. Drop the newest guess
            # and ask again with what the shop actually sells.
            if guess and guess.size and draft.attr_size:
                warning = f"Sorry, size {draft.attr_size} is not available."
                draft.attr_size = None
            elif guess and guess.color and draft.attr_color:
                warning = f"Sorry, {draft.attr_color} is not available."
                draft.attr_color = None
            else:
                draft.attr_size = None
                draft.attr_color = None
            candidates = variant_candidates(product, draft.attr_size, draft.attr_color)

        if len(candidates) == 1:
            variant = candidates[0]
            draft.variant_id = variant.id
        elif len(product.variants) == 1:
            variant = product.variants[0]
            draft.variant_id = variant.id
        elif candidates:
            draft.step = "variant"
            question = variant_question(draft.attr_size, draft.attr_color, candidates)
            if warning:
                question = f"{warning} {question}"
            return Plan(
                kind="ask",
                question=question,
                facts={"product": product.name},
            )

    if understanding.quantity:
        draft.quantity = max(1, min(understanding.quantity, 10))
    if draft.quantity is None:
        draft.quantity = 1

    if understanding.name and not draft.name:
        draft.name = understanding.name.strip()[:200]
    if understanding.phone:
        draft.phone_enc = encrypt(understanding.phone)
    if understanding.address:
        draft.address_enc = encrypt(understanding.address.strip())

    # One question at a time.
    if not draft.name:
        draft.step = "name"
        return Plan(kind="ask", question="May I have your name, please?", facts={})

    if not draft.phone_enc:
        draft.step = "phone"
        return Plan(
            kind="ask",
            question="Please share your mobile number (11 digits, starting with 01).",
            facts={},
        )
    phone = decrypt(draft.phone_enc)
    if not validate_phone(phone):
        draft.phone_enc = None
        draft.step = "phone"
        return Plan(
            kind="ask",
            question="That number does not look right. Please send an 11-digit number starting with 01.",
            facts={},
        )

    if not draft.address_enc:
        draft.step = "address"
        return Plan(
            kind="ask",
            question="What is your full delivery address (area and district)?",
            facts={},
        )
    address = decrypt(draft.address_enc)
    if not validate_address(address):
        draft.address_enc = None
        draft.step = "address"
        return Plan(
            kind="ask",
            question="Please include the area and district, for example: House 12, Road 5, Mirpur, Dhaka.",
            facts={},
        )

    offer = active_offer(session, conversation.shop_id, product.id)
    unit_price = effective_price(product, offer)
    quantity = draft.quantity or 1
    subtotal = unit_price * quantity

    if variant is not None and variant.available < quantity:
        return Plan(
            kind="answer",
            facts={"product": product.name, "stock_available": variant.available},
            question="That size is out of stock right now. Would you like a different size?",
        )

    charge, _zone = delivery_charge(
        session, conversation.shop_id, address, subtotal, offer
    )
    draft.step = "summary"
    summary = summary_text(product, variant, quantity, subtotal, charge, address)
    return Plan(
        kind="summary",
        facts={
            "product": product.name,
            "quantity": quantity,
            "unit_price": unit_price,
            "subtotal": subtotal,
            "delivery_charge": charge,
            "total": subtotal + charge,
        },
        choices=[
            {"id": "confirm", "label": "Confirm"},
            {"id": "edit", "label": "Edit"},
            {"id": "cancel", "label": "Cancel"},
        ],
        order_summary=summary,
    )


def cancel_order(session: Session, conversation: Conversation) -> Plan:
    draft = get_draft(session, conversation)
    if draft is not None:
        session.delete(draft)
    return Plan(kind="answer", facts={}, question="No problem, I have cancelled this order.")


def edit_order(session: Session, conversation: Conversation) -> Plan:
    draft = get_draft(session, conversation)
    if draft is not None:
        draft.step = "product"
        draft.variant_id = None
        draft.quantity = None
    return Plan(kind="ask", facts={}, question="Of course. What would you like to change?")


def confirm_order(
    session: Session,
    shop: Shop,
    conversation: Conversation,
    customer: Customer,
    channel: str,
) -> Plan:
    draft = get_draft(session, conversation)
    if draft is None or not draft.product_id:
        return Plan(
            kind="clarify",
            facts={},
            question="I do not have an order in progress. Which product would you like?",
        )

    product = session.get(Product, draft.product_id)
    variant = session.get(Variant, draft.variant_id) if draft.variant_id else None
    if product is None:
        return Plan(kind="clarify", facts={}, question="Which product would you like to order?")

    # Confirmation is only legal once every order detail is present and valid.
    if (
        not draft.name
        or not validate_phone(decrypt(draft.phone_enc))
        or not validate_address(decrypt(draft.address_enc))
    ):
        return advance_order(
            session,
            conversation,
            customer,
            Understanding(),
            "",
        )

    quantity = draft.quantity or 1
    if variant is not None and variant.available < quantity:
        return Plan(
            kind="answer",
            facts={"product": product.name, "stock_available": variant.available},
            question="Sorry, that item just went out of stock. Would you like another size?",
        )

    offer = active_offer(session, conversation.shop_id, product.id)
    unit_price = effective_price(product, offer)
    subtotal = unit_price * quantity
    address = decrypt(draft.address_enc)
    charge, _zone = delivery_charge(
        session, conversation.shop_id, address, subtotal, offer
    )

    draft_key = f"{conversation.id}:{draft.id}"
    existing = session.scalar(select(Order).where(Order.draft_key == draft_key))
    if existing is not None:
        session.delete(draft)
        return Plan(
            kind="confirmed",
            facts={"order_id": existing.id, "total": existing.total},
            order_id=existing.id,
        )

    order = Order(
        id="ORD-" + uuid.uuid4().hex[:8].upper(),
        shop_id=conversation.shop_id,
        customer_id=customer.id,
        conversation_id=conversation.id,
        channel=channel,
        draft_key=draft_key,
        status="confirmed",
        payment_method="cod",
        payment_status="cod",
        subtotal=subtotal,
        delivery_charge=charge,
        total=subtotal + charge,
        name=draft.name,
        phone_enc=draft.phone_enc,
        address_enc=draft.address_enc,
    )
    order.items.append(
        OrderItem(
            variant_id=variant.id if variant else None,
            product_name=product.name,
            size=variant.size if variant else None,
            color=variant.color if variant else None,
            quantity=quantity,
            unit_price=unit_price,
        )
    )
    session.add(order)
    if variant is not None:
        variant.sold_by_assistant += quantity
    session.delete(draft)
    session.flush()

    return Plan(
        kind="confirmed",
        facts={
            "order_id": order.id,
            "total": order.total,
            "quantity": quantity,
            "unit_price": unit_price,
        },
        order_id=order.id,
    )
