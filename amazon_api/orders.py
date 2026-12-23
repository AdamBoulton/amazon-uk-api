"""Orders: list recent orders, fetch an order's details, track a package."""

import datetime
import html
import re

from .parse import title_of, visible_text

_TILE_RE = re.compile(r"<a\b[^>]*item-card__link[^>]*>", re.S)


def _attr(tag, name):
    m = re.search(name + r'="([^"]*)"', tag)
    return html.unescape(m.group(1)) if m else None


def _parse_tiles(markup):
    out = []
    for tag in _TILE_RE.findall(markup):
        href = _attr(tag, "href") or ""
        oid = re.search(r"orderId=([0-9-]+)", href)
        if not oid:
            continue
        label = _attr(tag, "aria-label") or ""
        asin = re.search(r"asin=([A-Z0-9]{10})", href)
        placed = re.search(r"Order placed ([^,]+)", label)
        title = label.split(", Order placed")[0].strip()
        status = None
        if placed:
            rest = label[placed.end():].lstrip(", ").strip()
            status = rest or None
        out.append(
            {
                "order_id": oid.group(1),
                "asin": asin.group(1) if asin else None,
                "title": title,
                "order_placed": placed.group(1).strip() if placed else None,
                "status": status,
            }
        )
    return out


def list_orders(s, time_filter=None, start=None):
    """List orders from 'Your Orders' (mobile web). time_filter e.g. 'year-2026', 'last-3-months'."""
    if time_filter is None:
        time_filter = f"year-{datetime.date.today().year}"
    url = f"/your-orders/orders?timeFilter={time_filter}"
    if start:
        url += f"&startIndex={start}"
    r = s.get(url)
    orders = {}
    for t in _parse_tiles(r.text):
        oid = t["order_id"]
        if oid not in orders:
            orders[oid] = {
                "order_id": oid,
                "order_placed": t["order_placed"],
                "status": t["status"],
                "items": [],
            }
        orders[oid]["items"].append({"asin": t["asin"], "title": t["title"]})
    return list(orders.values())


def get_order(s, order_id):
    """Fetch one order's full detail page and pull out the useful fields."""
    r = s.get(f"/gp/your-account/order-details?orderID={order_id}")
    markup = r.text
    text = visible_text(markup)
    info = {"order_id": order_id, "url": r.url, "title": title_of(markup)}

    m = re.search(r"Order placed\s+(\d{1,2} \w+ \d{4})", text)
    info["order_placed"] = m.group(1) if m else None

    m = re.search(r"Order details\s+(.*?)(?:Hide details|Order summary|$)", text)
    info["status"] = m.group(1).strip()[:200] if m else None

    for label, key in (
        (r"Item\(s\) Subtotal", "items_subtotal"),
        ("Postage & Packing", "postage"),
        ("Total Before VAT", "total_before_vat"),
        (r"(?<!Before )VAT", "vat"),
        ("Grand Total", "grand_total"),
    ):
        m = re.search(label + r":\s*£([\d.,]+)", text)
        if m:
            info[key] = "£" + m.group(1)
    m = re.search(r"(?<!Grand )Total:\s*£([\d.,]+)", text)
    if m:
        info["total"] = "£" + m.group(1)

    m = re.search(r"Payment method\s+(.*?)(?:Dispatch to|Delivery to|Shipping to|United Kingdom|$)", text)
    if m:
        info["payment"] = m.group(1).strip()[:80]

    m = re.search(r"(?:Dispatch to|Delivery to|Shipping to)\s+(.*?)(?:United Kingdom|Phone|$)", text)
    if m:
        info["address"] = m.group(1).strip()[:220]

    items = {}
    for m in re.finditer(r'<a[^>]+href="[^"]*/dp/([A-Z0-9]{10})[^"]*"[^>]*>(.*?)</a>', markup, re.S):
        asin = m.group(1)
        title = visible_text(m.group(2))
        if asin not in items and len(title) > 12:
            items[asin] = title[:200]
    info["items"] = [{"asin": a, "title": t} for a, t in items.items()]
    return info


def track_package(s, order_id, shipment_id, package_index=0):
    """Fetch the progress-tracker page for one shipment."""
    r = s.get(
        f"/progress-tracker/package?orderId={order_id}&shipmentId={shipment_id}"
        f"&packageIndex={package_index}"
    )
    text = visible_text(r.text)
    return {
        "order_id": order_id,
        "shipment_id": shipment_id,
        "title": title_of(r.text),
        "text": text[:800],
    }
