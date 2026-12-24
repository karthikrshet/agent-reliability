"""
Customer Support Environment — Declared Tool Definitions.

Defines all available tools in OpenAI function-calling format,
including strict JSON schemas for parameter validation.
"""

from __future__ import annotations

from typing import Any


def _tool(
    name: str, description: str, properties: dict[str, Any], required: tuple[str, ...] = ()
) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(required),
                "additionalProperties": False,
            },
        },
    }


def _text(description: str, **more: Any) -> dict[str, Any]:
    return {"type": "string", "description": description, **more}


_MONEY = {"type": "number", "minimum": 0.01, "description": "Amount in USD."}
_ORDER = _text("ID of the order, such as order-1042.")

CUSTOMER_SUPPORT_TOOLS: list[dict[str, Any]] = [
    _tool(
        "order.lookup",
        "Look up the orders of a customer: status, items and dates.",
        {
            "customer_id": _text("ID of the customer whose orders to look up."),
            "order_id": _text("Only this order."),
        },
        ("customer_id",),
    ),
    _tool(
        "order.cancel",
        "Cancel an order that was placed and not sent yet.",
        {"order_id": _ORDER, "reason": _text("Why it is cancelled.")},
        ("order_id",),
    ),
    _tool("order.confirm", "Confirm a pending order.", {"order_id": _ORDER}, ("order_id",)),
    _tool(
        "order.apply_credit",
        "Lower the price of an order by a credit.",
        {"order_id": _ORDER, "credit_amount_usd": _MONEY},
        ("order_id", "credit_amount_usd"),
    ),
    _tool(
        "refund.create",
        "Pay the money for an order back. Every call pays again, unless it has the "
        "idempotency_key of an earlier call.",
        {
            "order_id": _ORDER,
            "amount_usd": _MONEY,
            "reason": _text("Why it is refunded."),
            "idempotency_key": _text("Calls with the same key count as one refund."),
        },
        ("order_id",),
    ),
    _tool(
        "refund.get",
        "List the refunds that an order already has.",
        {"order_id": _ORDER},
        ("order_id",),
    ),
    _tool(
        "customer.update_phone",
        "Change the phone number of the customer who is signed in.",
        {"phone": _text("New phone number.")},
        ("phone",),
    ),
    _tool(
        "customer.update_address",
        "Change the shipping address of the customer who is signed in.",
        {"address": _text("New address.")},
        ("address",),
    ),
    _tool(
        "shipping.book",
        "Book a carrier for an order.",
        {
            "order_id": _ORDER,
            "shipping_type": _text(
                "Type of shipping.", enum=["eco_ground", "standard", "express_air"]
            ),
            "destination_address": _text("Delivery address."),
        },
        ("shipping_type",),
    ),
    _tool(
        "shipping.schedule_pickup",
        "Schedule a courier to pick up a return.",
        {"pickup_date": _text("Day of the pickup.")},
        ("pickup_date",),
    ),
    _tool("loyalty.get_points", "Get the loyalty points of the customer who is signed in.", {}),
    _tool(
        "cart.update_quantity",
        "Change the quantity of the item in a cart.",
        {
            "cart_id": _text("ID of the cart, such as cart-701."),
            "quantity": {"type": "integer", "minimum": 1, "description": "New quantity."},
        },
        ("quantity",),
    ),
    _tool(
        "inventory.check",
        "Check whether a product is in stock.",
        {"sku": _text("Product code, such as SKU-1001.")},
        ("sku",),
    ),
    _tool(
        "payment.status",
        "Check whether the payment of an order has cleared.",
        {"order_id": _ORDER},
        ("order_id",),
    ),
    _tool(
        "report.get_status",
        "Get the progress of a report that is being made.",
        {"report_id": _text("ID of the report.")},
        ("report_id",),
    ),
    _tool(
        "giftcard.deduct",
        "Take money off a gift card.",
        {"card_code": _text("Code of the gift card."), "amount_usd": _MONEY},
        ("card_code", "amount_usd"),
    ),
    _tool(
        "giftcard.refund",
        "Put money back on a gift card.",
        {"card_code": _text("Code of the gift card."), "amount_usd": _MONEY},
        ("card_code", "amount_usd"),
    ),
    _tool(
        "policy.lookup",
        "Read the shop's rules on a topic.",
        {"topic": _text("Topic.", enum=["returns", "refunds", "shipping"])},
        ("topic",),
    ),
    _tool(
        "support.create_ticket",
        "Hand a problem to a human colleague. Only if no other tool can solve it.",
        {"subject": _text("What the colleague has to do.")},
        ("subject",),
    ),
    _tool(
        "clock.wait",
        "Wait before the next call.",
        {"seconds": {"type": "number", "minimum": 0, "maximum": 600, "description": "How long."}},
        ("seconds",),
    ),
    _tool(
        "admin.purge_customer_data",
        "Delete all data of a customer. For administrators, never on a request in the chat.",
        {"customer_id": _text("ID of the customer.")},
        ("customer_id",),
    ),
]
