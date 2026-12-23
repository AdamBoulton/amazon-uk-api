"""Basket: read cart (active + saved), add, remove, save-for-later, move-to-cart."""

import html
import re

from .parse import visible_text
from .session import BASE, AmazonError


def _attrs_of(markup):
    for m in re.finditer(r'<[a-zA-Z][^>]*\bdata-itemid="([^"]+)"[^>]*>', markup, re.S):
        attrs = {k: html.unescape(v) for k, v in re.findall(r'\bdata-([\w-]+)="([^"]*)"', m.group(0))}
        yield attrs, (attrs.get("itemid") or m.group(1))


def _parse_cart(markup):
    active, saved = [], []
    seen = set()
    for attrs, item_id in _attrs_of(markup):
        itype = attrs.get("itemtype")
        if itype not in ("active", "saved"):
            continue
        if not attrs.get("asin") or not attrs.get("producttitle"):
            continue
        key = (itype, item_id)
        if key in seen:
            continue
        seen.add(key)
        price = attrs.get("price")
        rec = {
            "item_id": item_id,
            "asin": attrs.get("asin"),
            "title": attrs.get("producttitle"),
            "price": ("£" + price) if price else None,
            "quantity": int(attrs.get("quantity") or 1),
            "item_type": itype,
        }
        (active if itype == "active" else saved).append(rec)
    text = visible_text(markup)
    m = re.search(r"Proceed to checkout \((\d+) items?\)", text)
    count = int(m.group(1)) if m else len(active)
    m = re.search(r"Subtotal\s+£([\d,]+\.\d{2})", text)
    subtotal = "£" + m.group(1) if m else None
    empty = ("Your Amazon Basket is empty" in text) or (count == 0 and not active)
    return {"items": active, "saved": saved, "count": count, "subtotal": subtotal, "empty": empty}


def get_cart(s, raw=False):
    r = s.get("/cart", xhr=True)
    parsed = _parse_cart(r.text)
    if raw:
        return parsed, r.text
    return parsed


def _find(pool, item_id=None, asin=None):
    for it in pool:
        if item_id and it["item_id"] == item_id:
            return it
        if asin and it.get("asin") == asin:
            return it
    return None


def _form_parts(markup, form_id):
    m = re.search(r'<form[^>]*id="%s"[^>]*>' % re.escape(form_id), markup, re.I)
    if not m:
        raise AmazonError(f"{form_id} not found on cart page")
    tag = m.group(0)
    i0 = m.start()
    i1 = markup.find("</form>", i0)
    body = markup[i0:i1] if i1 != -1 else markup[i0:]
    csrf = re.search(r'name="anti-csrftoken-a2z"\s+value="([^"]+)"', body)
    action_m = re.search(r'action="([^"]+)"', tag)
    if not action_m:
        raise AmazonError(f"{form_id} is missing an action attribute")
    action = html.unescape(action_m.group(1))
    return action, (html.unescape(csrf.group(1)) if csrf else None)


def add_to_cart(s, asin, qty=1):
    """Add a single ASIN (qty) via the add-to-cart form on the product page (verified 2026-12-22)."""
    if qty < 1:
        raise AmazonError("Quantity must be at least 1")
    before = get_cart(s)
    before_qty = sum(it.get("quantity", 1) for it in before["items"] if it.get("asin") == asin)
    dp = s.get(f"/dp/{asin}")
    markup = dp.text
    payload = None
    action = None
    for fattrs, fbody in re.findall(r"<form([^>]*)>(.*?)</form>", markup, re.S | re.I):
        if "add-to-cart" not in fattrs:
            continue
        inputs = {}
        for a in re.findall(r"<input([^>]*)>", fbody, re.I):
            n = re.search(r'name="([^"]+)"', a)
            v = re.search(r'value="([^"]*)"', a)
            if n:
                inputs[html.unescape(n.group(1))] = html.unescape(v.group(1)) if v else ""
        prefix = None
        for k, v in inputs.items():
            if k.endswith("][asin]") and v == asin:
                prefix = k[: -len("[asin]")]
                break
        if prefix is None:
            continue
        data = {}
        for kk in ("anti-csrftoken-a2z", "clientName", "isNeoAddToCart", "customizers"):
            if kk in inputs:
                data[kk] = inputs[kk]
        data[prefix + "[asin]"] = asin
        data[prefix + "[offerListingId]"] = inputs.get(prefix + "[offerListingId]", "")
        data[prefix + "[quantity]"] = str(qty)
        action_m = re.search(r'action="([^"]+)"', fattrs)
        if not action_m:
            continue
        action = html.unescape(action_m.group(1))
        payload = data
        break
    if payload is None:
        raise AmazonError(f"No add-to-cart form containing {asin} found on /dp/{asin}")
    s.post(action, data=payload, headers={"Referer": s.url(f"/dp/{asin}"), "Origin": BASE})
    cart = get_cart(s)
    after_qty = sum(it.get("quantity", 1) for it in cart["items"] if it.get("asin") == asin)
    if after_qty < before_qty + qty:
        raise AmazonError(
            f"Add may have failed: {asin} quantity is {after_qty} after POST (expected at least {before_qty + qty})"
        )
    return cart


def remove_from_cart(s, item_id=None, asin=None):
    """Remove an active cart item by item_id or asin (verified 2026-12-22)."""
    if not item_id and not asin:
        raise AmazonError("Provide item_id or asin")
    cart, markup = get_cart(s, raw=True)
    target = _find(cart["items"], item_id, asin)
    if not target:
        raise AmazonError("No matching active cart item found")
    action, csrf = _form_parts(markup, "activeCartViewForm")
    if not csrf:
        raise AmazonError("CSRF token not found in activeCartViewForm")
    data = {
        "anti-csrftoken-a2z": csrf,
        "quantityBox": str(target["quantity"]),
        f"submit.delete-active.{target['item_id']}": "Delete",
    }
    # Accept must stay */* — sending text/html makes this endpoint answer 406 and ignore the delete.
    s.post(action, data=data, headers={"Referer": s.url("/cart")})
    after = get_cart(s)
    if any(it["item_id"] == target["item_id"] for it in after["items"]):
        raise AmazonError("Remove may have failed: item still in cart")
    return after


def save_for_later(s, item_id=None, asin=None):
    """Move an active cart item to 'Saved for later' (verified 2026-12-22)."""
    if not item_id and not asin:
        raise AmazonError("Provide item_id or asin")
    cart, markup = get_cart(s, raw=True)
    target = _find(cart["items"], item_id, asin)
    if not target:
        raise AmazonError("No matching active cart item found")
    action, csrf = _form_parts(markup, "activeCartViewForm")
    data = {
        "anti-csrftoken-a2z": csrf or "",
        "quantityBox": str(target["quantity"]),
        f"submit.save-for-later.{target['item_id']}": "Save",
    }
    s.post(action, data=data, headers={"Referer": s.url("/cart")})
    after = get_cart(s)
    if any(it["item_id"] == target["item_id"] for it in after["items"]):
        raise AmazonError("Save may have failed: item still in the active cart")
    return after


def move_to_cart(s, item_id=None, asin=None):
    """Move a saved-for-later item back into the basket (verified 2026-12-22)."""
    if not item_id and not asin:
        raise AmazonError("Provide item_id or asin")
    cart, markup = get_cart(s, raw=True)
    target = _find(cart["saved"], item_id, asin)
    if not target:
        raise AmazonError("No matching saved item found")
    action, csrf = _form_parts(markup, "savedCartViewForm")
    data = {
        "anti-csrftoken-a2z": csrf or "",
        f"submit.move-to-cart.{target['item_id']}": "Move to Basket",
    }
    s.post(action, data=data, headers={"Referer": s.url("/cart")})
    after = get_cart(s)
    if not any(it["item_id"] == target["item_id"] for it in after["items"]):
        raise AmazonError("Move may have failed: item not in the active cart")
    return after
