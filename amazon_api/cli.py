"""Command line interface for the amazon_api package."""

import argparse
import json
import sys

from . import buyagain, cancel, cart, checkout, login, orders, products, returns, search
from .session import AmazonError, AmazonSession, AuthError


def _out(obj, as_json):
    if as_json:
        print(json.dumps(obj, indent=2, ensure_ascii=False))
    return None


def build_parser():
    p = argparse.ArgumentParser(prog="amazon-api", description="Amazon UK account API (orders, returns, search, products, cart)")
    p.add_argument("--json", action="store_true", help="print machine-readable JSON")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("whoami", help="check the session is signed in")

    pl = sub.add_parser("login", help="open Chrome for one-time sign-in + 2FA and save refreshed cookies")
    pl.add_argument("--timeout", type=int, default=300, help="seconds to wait for sign-in (default: 300)")
    pl.add_argument("--port", type=int, default=9277, help="local CDP port (default: 9277)")
    pl.add_argument("--chrome", default=None, help="optional path to Chrome/Chromium binary")

    po = sub.add_parser("orders", help="list recent orders")
    po.add_argument("--time", default=None, help="timeFilter e.g. year-2026, last-3-months (default: current year)")
    po.add_argument("--start", type=int, default=None, help="startIndex for pagination")

    pd = sub.add_parser("order", help="show one order's details")
    pd.add_argument("order_id")

    pt = sub.add_parser("track", help="track a package")
    pt.add_argument("order_id")
    pt.add_argument("shipment_id")
    pt.add_argument("--package-index", type=int, default=0)

    pr = sub.add_parser("returns", help="list returns")
    pr.add_argument("--time", default=None, help="timeFilter e.g. year-2026")

    ps = sub.add_parser("search", help="search products")
    ps.add_argument("query")
    ps.add_argument("--limit", type=int, default=10)
    ps.add_argument("--page", type=int, default=1)

    pp = sub.add_parser("product", help="show one product page (title/price/rating)")
    pp.add_argument("asin")

    pps = sub.add_parser("products", help="batch product lookup via JSON API")
    pps.add_argument("asins", nargs="+")

    pc = sub.add_parser("cart", help="show basket contents")

    pa = sub.add_parser("cart-add", help="add an item to the basket")
    pa.add_argument("asin")
    pa.add_argument("--qty", type=int, default=1)

    pd2 = sub.add_parser("cart-remove", help="remove an item from the basket")
    pd2.add_argument("--item-id", default=None)
    pd2.add_argument("--asin", default=None)

    psv = sub.add_parser("cart-save", help="move an item from the basket to Saved for later")
    psv.add_argument("--item-id", default=None)
    psv.add_argument("--asin", default=None)

    pmv = sub.add_parser("cart-move", help="move a Saved-for-later item back into the basket")
    pmv.add_argument("--item-id", default=None)
    pmv.add_argument("--asin", default=None)

    pco = sub.add_parser("checkout", help="show the checkout summary; --place to actually place the order")
    pco.add_argument("--place", action="store_true", help="place the order (REAL purchase of everything in the basket)")

    pcn = sub.add_parser("cancel", help="cancel an unshipped order (all items, or --item-id ...)")
    pcn.add_argument("order_id")
    pcn.add_argument("--reason", default="", help="reason code from `cancel --dry-run <order>`")
    pcn.add_argument("--item-id", action="append", default=None, help="limit to specific line item id (repeatable)")
    pcn.add_argument("--dry-run", action="store_true", help="show cancellable items and reason codes only")

    sub.add_parser("buyagain", help="items from Buy Again (Your regulars)")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    as_json = args.json
    try:
        if args.cmd == "login":
            res = login.interactive_login(port=args.port, timeout_sec=args.timeout, chrome_bin=args.chrome)
            if as_json:
                _out(res, True)
            else:
                print(f"Signed in! Saved {res['cookie_count']} cookies to {res['session_file']} (mode 600).")
            return
        s = AmazonSession()
        if args.cmd == "whoami":
            res = s.whoami()
            if as_json:
                _out(res, True)
            else:
                print("signed_in:", res["signed_in"], "|", res.get("title"), "|", res["url"])
        elif args.cmd == "orders":
            res = orders.list_orders(s, time_filter=args.time, start=args.start)
            if as_json:
                _out(res, True)
            else:
                print(f"{len(res)} orders")
                for o in res:
                    print(f"- {o['order_id']} | placed {o.get('order_placed')} | {o.get('status') or ''}")
                    for it in o["items"]:
                        print(f"    {it.get('asin') or '?'}  {it['title'][:110]}")
        elif args.cmd == "order":
            res = orders.get_order(s, args.order_id)
            if as_json:
                _out(res, True)
            else:
                print("Order", res["order_id"], "| placed", res.get("order_placed"), "|", res.get("status"))
                for k in ("items_subtotal", "postage", "total_before_vat", "vat", "total", "grand_total"):
                    if res.get(k):
                        print(f"  {k}: {res[k]}")
                if res.get("payment"):
                    print("  payment:", res["payment"])
                if res.get("address"):
                    print("  address:", res["address"])
                for it in res["items"]:
                    print("  item:", it["asin"], it["title"][:120])
        elif args.cmd == "track":
            res = orders.track_package(s, args.order_id, args.shipment_id, args.package_index)
            if as_json:
                _out(res, True)
            else:
                print(res.get("title"))
                print(res["text"])
        elif args.cmd == "returns":
            res = returns.list_returns(s, time_filter=args.time)
            if as_json:
                _out(res, True)
            else:
                print(res["summary"])
                print()
                for e in res["entries"]:
                    print("-", e[:240])
        elif args.cmd == "search":
            res = search.search(s, args.query, limit=args.limit, page=args.page)
            if as_json:
                _out(res, True)
            else:
                print(f"query: {res['query']} (page {res['page']}) -> {len(res['results'])} results")
                for r in res["results"]:
                    print(f"- {r['asin']} | {r['title'][:95]} | {r['price'] or '-'} | {r['rating'] or ''}{' [sponsored]' if r['sponsored'] else ''}")
        elif args.cmd == "product":
            res = products.product(s, args.asin)
            if as_json:
                _out(res, True)
            else:
                print(res["asin"], "|", res.get("title"))
                print("  price:", res.get("price"), "| rating:", res.get("rating"), "| availability:", res.get("availability"))
        elif args.cmd == "products":
            res = products.get_products(s, args.asins)
            if as_json:
                _out(res, True)
            else:
                for r in res:
                    print(r.get("asin"), "| category:", r.get("category"), "|", (r.get("image_alt") or "")[:100])
        elif args.cmd == "cart":
            res = cart.get_cart(s)
            if as_json:
                _out(res, True)
            else:
                print(f"items: {res['count']} | subtotal: {res['subtotal']} | empty: {res['empty']} | saved: {len(res.get('saved', []))}")
                for it in res["items"]:
                    print(f"- {it['item_id']} | {it['asin']} | qty {it['quantity']} | {it['price']} | {it['title']}")
                for it in res.get("saved", []):
                    print(f"  [saved] {it['item_id']} | {it['asin']} | qty {it['quantity']} | {it['price']} | {it['title']}")
        elif args.cmd == "cart-add":
            res = cart.add_to_cart(s, args.asin, qty=args.qty)
            if as_json:
                _out(res, True)
            else:
                print(f"added {args.asin} x{args.qty}; cart now {res['count']} item(s), subtotal {res['subtotal']}")
                for it in res["items"]:
                    print(f"- {it['item_id']} | {it['asin']} | qty {it['quantity']} | {it['price']} | {it['title']}")
        elif args.cmd == "cart-remove":
            res = cart.remove_from_cart(s, item_id=args.item_id, asin=args.asin)
            if as_json:
                _out(res, True)
            else:
                print(f"removed; cart now {res['count']} item(s), subtotal {res['subtotal']} | empty: {res['empty']}")
                for it in res["items"]:
                    print(f"- {it['item_id']} | {it['asin']} | qty {it['quantity']} | {it['title']}")
        elif args.cmd == "cart-save":
            res = cart.save_for_later(s, item_id=args.item_id, asin=args.asin)
            if as_json:
                _out(res, True)
            else:
                print(f"saved for later; cart now {res['count']} item(s), subtotal {res['subtotal']} | saved: {len(res.get('saved', []))}")
        elif args.cmd == "cart-move":
            res = cart.move_to_cart(s, item_id=args.item_id, asin=args.asin)
            if as_json:
                _out(res, True)
            else:
                print(f"moved to basket; cart now {res['count']} item(s), subtotal {res['subtotal']}")
                for it in res["items"]:
                    print(f"- {it['item_id']} | {it['asin']} | qty {it['quantity']} | {it['price']} | {it['title']}")
        elif args.cmd == "checkout":
            if args.place:
                res = checkout.place_order(s)
                if as_json:
                    _out(res, True)
                else:
                    print(f"ORDER PLACED: {res.get('order_id')} | confirmed: {res.get('confirmed')} | verified in orders: {res.get('verified_in_orders')}")
                    for it in res["items"]:
                        print(f"- {it['asin']} | qty {it['quantity']} | {it['price']} | {it['title']}")
                    print("  address:", res.get("address"))
                    print("  payment:", res.get("payment"))
                    print("  totals:", res.get("totals"))
            else:
                res = checkout.checkout_preview(s)
                if as_json:
                    _out(res, True)
                else:
                    print(f"checkout preview | {res['count']} item(s) | ready: {res['ready']}")
                    for it in res["items"]:
                        print(f"- {it['asin']} | qty {it['quantity']} | {it['price']} | {it['title']}")
                    print("  address:", res.get("address"))
                    print("  payment:", res.get("payment"))
                    print("  totals:", res.get("totals"))
                    print("  (dry run — add --place to actually order)")
        elif args.cmd == "cancel":
            if args.dry_run:
                res = cancel.cancel_preview(s, args.order_id)
                if as_json:
                    _out(res, True)
                else:
                    print(f"cancellable items for {args.order_id}: {len(res['cancellable_items'])}")
                    for it in res["cancellable_items"]:
                        print(f"- {it['item_id']} | {it['asin'] or '?'} | {it['price'] or ''} | {it['title']}")
                    print("  reasons:", ", ".join(r["code"] for r in res["reasons"]))
            else:
                res = cancel.cancel_order(s, args.order_id, reason=args.reason, item_ids=args.item_id)
                if as_json:
                    _out(res, True)
                else:
                    print(f"cancel requested: success={res['success']} code={res['response_code']} scope={res.get('scope')} guid={res.get('cancel_guid')}")
                    if res.get("heading") or res.get("message"):
                        print(" ", res.get("heading"), "-", res.get("message"))
                    for it in res.get("cancelled_items", []):
                        print(f"- {it['item_id']} | {it['title']}")
        elif args.cmd == "buyagain":
            res = buyagain.buy_again(s)
            if as_json:
                _out(res, True)
            else:
                print(f"{len(res)} Buy Again items")
                for it in res:
                    print(f"- {it['asin']} | {it['title'][:110]}")
        else:
            raise SystemExit("unknown command")
    except (AuthError, AmazonError) as e:
        print("ERROR:", e, file=sys.stderr)
        sys.exit(2)
