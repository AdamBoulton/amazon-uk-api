"""Checkout: walk the basket to the single-page checkout and place the order.

Flow (verified against the amazon.co.uk Android-app web session, 2026-12-23):
  1. `GET /cart` → the "Proceed to checkout" form (id `sc-proceed-to-checkout-params-form`)
     carries a one-time `preInitiateExecutionId` and the cart `sessionID`.
  2. `GET /checkout/entry/cart` with those params → the single-page checkout (SPC) HTML,
     which contains form `spc-form` whose action is `/checkout/p/p-<purchaseId>/spc/place-order`.
  3. `POST` that action with the form's `anti-csrftoken-a2z` + `consistencyToken` and
     `placeYourOrder1=Buy now` → the order is placed and Amazon answers with the
     order-confirmation page.

`checkout_preview()` is read-only (steps 1-2). `place_order()` performs step 3 — it really
buys whatever is in the basket, so callers should preview first and only call it deliberately.
"""

import html
import re

from .cart import get_cart
from .parse import visible_text
from .session import AmazonError

PROCEED_FORM = "sc-proceed-to-checkout-params-form"
ORDER_ID_RE = re.compile(r"\b(\d{3}-\d{7}-\d{7})\b")
CONFIRM_PHRASES = (
    "thank you for your order",
    "order placed",
    "we've received your order",
    "your order has been placed",
    "order confirmation",
)


def _proceed_params(markup):
    """Collect the hidden inputs of the cart's 'Proceed to checkout' form."""
    m = re.search(r'<form[^>]*id="%s"[^>]*>' % re.escape(PROCEED_FORM), markup)
    if not m:
        raise AmazonError("Cart page has no 'Proceed to checkout' form (is the basket empty?)")
    i = m.start()
    j = markup.find("</form>", i)
    seg = markup[i:j] if j != -1 else markup[i:]
    params = {}
    for a in re.findall(r"<input[^>]*>", seg):
        n = re.search(r"name=['\"]([^'\"]*)['\"]", a)
        v = re.search(r"value=['\"]([^'\"]*)['\"]", a)
        if n and n.group(1):
            params[html.unescape(n.group(1))] = html.unescape(v.group(1)) if v else ""
    return params


def _clean(text):
    return " ".join(text.split())


def _parse_spc(markup):
    """Pull the checkout form + the human-visible summary out of the SPC page."""
    form_m = re.search(r'<form[^>]*id="spc-form"[^>]*>', markup)
    if not form_m:
        raise AmazonError(
            "Checkout page did not contain the SPC form (flow changed, or an item needs attention)"
        )
    tag = form_m.group(0)
    action_m = re.search(r'action="([^"]+)"', tag)
    if not action_m:
        raise AmazonError("spc-form has no action attribute")
    action = html.unescape(action_m.group(1))
    i = form_m.start()
    j = markup.find("</form>", i)
    seg = markup[i:j] if j != -1 else markup[i:]
    tokens = {}
    for a in re.findall(r"<input[^>]*>", seg):
        if 'type="hidden"' not in a:
            continue
        n = re.search(r'name="([^"]*)"', a)
        v = re.search(r'value="([^"]*)"', a)
        if n and n.group(1):
            tokens[n.group(1)] = html.unescape(v.group(1)) if v else ""

    text = visible_text(markup)
    address = None
    m = re.search(r"Delivering to\s+(.+?)\s+Change delivery address", text, re.S)
    if m:
        address = _clean(m.group(1))
    payment = None
    m = re.search(r"(Paying with .+?)\s+Change payment method", text, re.S)
    if m:
        payment = _clean(m.group(1))
    totals = {}
    for key, pat in (
        ("items", r"Items:\s*£([\d,]+\.\d{2})"),
        ("postage", r"Postage & Packing:\s*£([\d,]+\.\d{2})\s*(?:FREE)?"),
        ("gift_certificates", r"Gift Certificates:\s*-£([\d,]+\.\d{2})"),
        ("order_total", r"Order Total:\s*£([\d,]+\.\d{2})"),
    ):
        found = re.findall(pat, text)
        if found:
            # the top summary is the gross total (first match); Order Total repeats at the bottom
            totals[key] = "£" + (found[-1] if key == "order_total" else found[0])
    return {
        "action": action,
        "tokens": tokens,
        "address": address,
        "payment": payment,
        "totals": totals,
    }


def _open_checkout(s):
    cart, markup = get_cart(s, raw=True)
    if cart["empty"]:
        raise AmazonError("Basket is empty — add something before checking out")
    params = _proceed_params(markup)
    params["proceedToRetailCheckout"] = "Proceed to checkout"
    r = s.get("/checkout/entry/cart", params=params)
    return cart, r


def checkout_preview(s):
    """Read-only: what would be ordered (items, address, payment, totals). Places nothing."""
    cart, r = _open_checkout(s)
    page = _parse_spc(r.text)
    return {
        "ready": bool(page["tokens"].get("anti-csrftoken-a2z")),
        "items": cart["items"],
        "count": cart["count"],
        "address": page["address"],
        "payment": page["payment"],
        "totals": page["totals"],
        "checkout_url": r.url.split("?")[0],
        "action": page["action"],
    }


def _recent_order_ids(s, *, required=False):
    """Order ids currently visible in this year's order history (used to verify a new order)."""
    from datetime import datetime

    from . import orders as _orders

    try:
        res = _orders.list_orders(s, time_filter=f"year-{datetime.now().year}")
    except Exception as exc:
        if required:
            raise AmazonError(f"Could not read order history baseline before checkout: {exc}") from exc
        return set(), []
    return {o["order_id"] for o in res}, res


def place_order(s):
    """Place the order for everything in the basket (REAL purchase) and return its confirmation.

    The SPC place-order POST sometimes answers with a generic pipeline page ("Authorise payment
    method / Oops. Something went wrong") even though the order is created, so success is
    verified against the order history (new order id that was not there before the POST).
    """
    cart, r = _open_checkout(s)
    page = _parse_spc(r.text)
    csrf = page["tokens"].get("anti-csrftoken-a2z")
    if not csrf:
        raise AmazonError("Checkout page has no anti-csrftoken-a2z — cannot place the order")
    before, _ = _recent_order_ids(s, required=True)
    data = {
        "anti-csrftoken-a2z": csrf,
        "consistencyToken": page["tokens"].get("consistencyToken", ""),
        "placeYourOrder1": "Buy now",
    }
    r2 = s.post(
        page["action"],
        data=data,
        headers={"Referer": r.url, "Origin": "https://www.amazon.co.uk"},
    )
    text = visible_text(r2.text)
    low = text.lower()
    after, res_list = _recent_order_ids(s)
    new_orders = [o for o in res_list if o["order_id"] not in before]
    order_id = new_orders[0]["order_id"] if new_orders else None
    if not order_id:
        for cand in ORDER_ID_RE.findall(r2.text):
            if cand not in before and cand != page["tokens"].get("sessionId"):
                order_id = cand
                break
    confirmed = bool(new_orders) or any(p in low for p in CONFIRM_PHRASES) or "order-confirmation" in r2.url
    if not order_id and not confirmed:
        raise AmazonError(
            "Order was not confirmed (HTTP %s). Check `amazon-api orders` and the basket before retrying: %s"
            % (r2.status_code, _clean(text)[:200])
        )
    return {
        "order_id": order_id,
        "confirmed": confirmed,
        "verified_in_orders": bool(new_orders),
        "url": r2.url.split("?")[0],
        "items": cart["items"],
        "address": page["address"],
        "payment": page["payment"],
        "totals": page["totals"],
        "message": _clean(text)[:400],
    }
