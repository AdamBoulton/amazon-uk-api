"""Cancel (unshipped) order items via the pre-shipment "Cancel items" flow.

Flow verified 2026-12-23 against the amazon.co.uk app-web session:
  1. An order that has not shipped shows a "Cancel items" link on the order-details page:
     `/progress-tracker/package/preship/cancel-items?orderID=<order id>`.
  2. That page embeds `preship-cancel-items-page-state` (the `itemIds` to cancel) and
     `window.csrfToken`, plus a per-item checkbox named after the line item id.
  3. The page's JS POSTs JSON to `/progress-tracker/package/actions/preship/cancel?csrfToken=<urlencoded>`
     with `{orderId, originalLineItemIds, reasonCode, instantRefundSelected, csrfToken,
     lineItemsToCancel: [{lineItemId, cancelQuantity?}], itemIdsToCancel}`.
     The csrfToken MUST be URL-encoded (`+`, `/`, `=`…), otherwise the API answers `INVALID_TOKEN`.
     Success response: `{responseCode:"SUCCESS", success:true, cancelGuid, requestPreShipCancellationDisplayResponse:{...}}`.
     Cancellation is a request: the order then reads "Attempting to cancel requested items" until Amazon confirms.
"""

import html
import json
import re
from urllib.parse import quote

from .parse import visible_text
from .session import AmazonError

CANCEL_ITEMS_PATH = "/progress-tracker/package/preship/cancel-items"
CANCEL_ACTION_PATH = "/progress-tracker/package/actions/preship/cancel"
STATE_RE = re.compile(
    r'data-a-state=["\'][^"\']*preship-cancel-items-page-state[^"\']*["\']>(\{.*?\})</script>', re.S
)
CSRF_RE = re.compile(r"window\.csrfToken\s*=\s*'([^']+)'")


def _parse_cancel_page(markup):
    if "cancel-items-form" not in markup and "preship-cancel-items-page-state" not in markup:
        raise AmazonError(
            "No cancellation page: the order has shipped, is already cancelled, or is not cancellable"
        )
    m = CSRF_RE.search(markup)
    csrf = m.group(1) if m else None
    m = STATE_RE.search(markup)
    state = {}
    if m:
        try:
            state = json.loads(html.unescape(m.group(1)))
        except ValueError:
            state = {}
    items = []
    for blk in re.findall(r'<div data-itemId="([^"]+)"[^>]*>(.*?)(?=<div data-itemId=|<div class="a-form-actions|<select)', markup, re.S):
        iid, body = blk[0], blk[1]
        title = re.search(r'class="item-title"[^>]*>(.*?)</span>', body, re.S)
        price = re.search(r'class="item-price"[^>]*>([^<]+)</span>', body, re.S)
        asin = re.search(r'href="/dp/([A-Z0-9]{10})', body)
        items.append(
            {
                "item_id": iid,
                "title": html.unescape(re.sub(r"<[^>]+>", "", title.group(1)).strip()) if title else None,
                "price": price.group(1).strip() if price else None,
                "asin": asin.group(1) if asin else None,
            }
        )
    reasons = []
    m = re.search(r'<select[^>]*id="cancel-reasons-dropdown".*?</select>', markup, re.S)
    if m:
        for val, label in re.findall(r'<option[^>]*value="([^"]*)"[^>]*>(.*?)</option>', m.group(0), re.S):
            if val:
                reasons.append({"code": val, "label": html.unescape(label).strip()})
    text = visible_text(markup)
    return {
        "csrf": csrf,
        "state": state,
        "item_ids": state.get("itemIds") or [it["item_id"] for it in items],
        "items": items,
        "reasons": reasons,
        "warning": "Cancellation isn't guaranteed" in text,
    }


def _fetch_cancel_page(s, order_id):
    url = f"{CANCEL_ITEMS_PATH}?orderID={quote(order_id)}"
    r = s.get(url)
    page = _parse_cancel_page(r.text)
    if not page["csrf"]:
        raise AmazonError("Cancel-items page had no csrfToken")
    return url, page


def cancel_preview(s, order_id):
    """Read-only: which items of the order can be cancelled and the reason codes."""
    url, page = _fetch_cancel_page(s, order_id)
    return {
        "order_id": order_id,
        "cancellable_items": page["items"],
        "item_ids": page["item_ids"],
        "reasons": page["reasons"],
        "warning": page["warning"],
        "cancel_url": s.url(url),
        "partial_cancellation": bool(page["state"].get("partialCancellationEnabled")),
    }


def cancel_order(s, order_id, reason="", item_ids=None):
    """Request cancellation of an unshipped order (all items by default).

    `reason` is a code from `cancel_preview()["reasons"]` (or "" for none).
    `item_ids` limits the request to specific line item ids (partial cancellation) when allowed.
    """
    url, page = _fetch_cancel_page(s, order_id)
    wanted = list(item_ids) if item_ids else list(page["item_ids"])
    known = set(page["item_ids"]) | {it["item_id"] for it in page["items"]}
    bad = [i for i in wanted if i not in known]
    if bad:
        raise AmazonError(f"Unknown item id(s) for order {order_id}: {', '.join(bad)}")
    if not wanted:
        raise AmazonError("Nothing to cancel — the cancel page lists no items")
    if item_ids and not page["state"].get("partialCancellationEnabled") and set(wanted) != set(page["item_ids"]):
        raise AmazonError(f"Partial cancellation is not enabled for order {order_id}")
    if reason:
        codes = {r["code"] for r in page["reasons"]}
        if codes and reason not in codes:
            raise AmazonError(
                f"Unknown reason code '{reason}'. Valid: {', '.join(sorted(codes))}"
            )
    body = {
        "orderId": order_id,
        "originalLineItemIds": page["item_ids"],
        "reasonCode": reason,
        "instantRefundSelected": False,
        "csrfToken": page["csrf"],
        "lineItemsToCancel": [{"lineItemId": i} for i in wanted],
        "itemIdsToCancel": wanted,
    }
    r = s.post(
        CANCEL_ACTION_PATH + "?csrfToken=" + quote(page["csrf"], safe=""),
        data=json.dumps(body),
        headers={
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Content-Type": "application/json",
            "Referer": s.url(url),
        },
    )
    try:
        res = r.json()
    except ValueError as exc:
        raise AmazonError(f"Non-JSON cancel response (HTTP {r.status_code}): {r.text[:200]!r}") from exc
    disp = res.get("requestPreShipCancellationDisplayResponse") or {}
    if not res.get("success") or res.get("responseCode") != "SUCCESS":
        detail = disp.get("displayableCancelMessage") or disp.get("displayableCancelHeading") or ""
        code = res.get("responseCode") or "unknown"
        raise AmazonError(f"Cancellation failed ({code})" + (f": {detail}" if detail else ""))
    return {
        "order_id": order_id,
        "success": bool(res.get("success")),
        "response_code": res.get("responseCode"),
        "cancel_guid": res.get("cancelGuid"),
        "scope": disp.get("cancellationScope"),
        "type": disp.get("cancellationType"),
        "heading": disp.get("displayableCancelHeading"),
        "message": disp.get("displayableCancelMessage"),
        "cancelled_items": [
            it for it in page["items"] if it["item_id"] in wanted
        ],
    }
