#!/usr/bin/env python3
"""Minimal AI agent tool-calling example using amazon-uk-api.

Demonstrates safe human-in-the-loop guardrails for:
  - searching products
  - adding items to the basket (with readback verification)
  - dry-run checkout preview before placing an order
  - dry-run cancel preview before cancelling an order

Run in offline mock mode (no Amazon session required):
    python examples/agent_workflow.py --mock

Run against your own signed-in session (read-only/dry-run by default):
    python examples/agent_workflow.py
"""

from __future__ import annotations

import argparse
import json
from typing import Any


def build_agent_tools(mock: bool = False) -> dict[str, Any]:
    """Return a dict of JSON-friendly tool functions suitable for any LLM agent."""
    if mock:
        return {
            "search_products": lambda query, limit=3: [
                {"asin": "B0EXAMPLE1", "title": "Semi Skimmed Milk, 6x1L", "price": "£6.68", "rating": "4.6"},
                {"asin": "B0EXAMPLE2", "title": "Organic Long-Life Milk, 6x1L", "price": "£7.20", "rating": "4.5"},
            ][:limit],
            "add_to_cart": lambda asin, qty=1: {
                "ok": True,
                "asin": asin,
                "qty": qty,
                "basket_subtotal": "£6.68",
                "verified_readback": True,
            },
            "preview_checkout": lambda: {
                "dry_run": True,
                "items": [{"asin": "B0EXAMPLE1", "title": "Semi Skimmed Milk, 6x1L", "qty": 1}],
                "ship_to": "Home (UK)",
                "payment": "Card ending 0000",
                "total": "£6.68",
            },
            "place_order": lambda approved=False: (
                {"ok": False, "error": "Approval gate: set approved=True after user confirmation."}
                if not approved
                else {"ok": True, "order_id": "203-0000000-0000000", "verified_in_orders": True}
            ),
            "preview_cancel": lambda order_id: {
                "dry_run": True,
                "order_id": order_id,
                "cancellable": True,
                "reasons": ["ordered_by_mistake", "found_cheaper", "delivery_too_slow"],
            },
            "cancel_order": lambda order_id, reason="ordered_by_mistake", approved=False: (
                {"ok": False, "error": "Approval gate: set approved=True after user confirmation."}
                if not approved
                else {"ok": True, "order_id": order_id, "reason": reason, "status": "cancellation_requested"}
            ),
        }

    # Live session mode using your local ~/.hermes/secrets/amazon_session.json
    from amazon_api import AmazonSession, cancel, cart, checkout, search

    session = AmazonSession.from_file()

    def _place_order(approved: bool = False) -> dict[str, Any]:
        if not approved:
            return {"ok": False, "error": "Approval gate: confirm checkout summary with user first."}
        return checkout.place_order(session)

    def _cancel_order(order_id: str, reason: str = "ordered_by_mistake", approved: bool = False) -> dict[str, Any]:
        if not approved:
            return {"ok": False, "error": "Approval gate: confirm cancellation with user first."}
        return cancel.cancel_order(session, order_id, reason=reason)

    return {
        "search_products": lambda query, limit=3: search.search_products(session, query, limit=limit),
        "add_to_cart": lambda asin, qty=1: cart.add_to_cart(session, asin, qty=qty),
        "preview_checkout": lambda: checkout.preview_checkout(session),
        "place_order": _place_order,
        "preview_cancel": lambda order_id: cancel.preview_cancel(session, order_id),
        "cancel_order": _cancel_order,
    }


def run_demo_flow(mock: bool = True) -> None:
    tools = build_agent_tools(mock=mock)

    print("1) Agent searches for products:")
    results = tools["search_products"]("semi skimmed milk 6x1L", limit=2)
    print(json.dumps(results, indent=2))

    asin = results[0]["asin"]
    print(f"\n2) Agent adds top result ({asin}) to basket:")
    print(json.dumps(tools["add_to_cart"](asin, qty=1), indent=2))

    print("\n3) Agent previews checkout (dry-run, zero charge):")
    print(json.dumps(tools["preview_checkout"](), indent=2))

    print("\n4) Safety check (place_order without user approval):")
    print(json.dumps(tools["place_order"](approved=False), indent=2))

    print("\n5) Agent previews pre-shipment order cancellation (dry-run):")
    print(json.dumps(tools["preview_cancel"]("203-0000000-0000000"), indent=2))

    print("\n6) Safety check (cancel_order without user approval):")
    print(json.dumps(tools["cancel_order"]("203-0000000-0000000", approved=False), indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mock", action="store_true", help="Run offline with synthetic demo data")
    args = parser.parse_args()
    run_demo_flow(mock=args.mock)


if __name__ == "__main__":
    main()
