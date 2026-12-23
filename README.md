![amazon-uk-api banner](docs/banner.png)

# Amazon Shopping UK API

[![CI](https://github.com/AdamBoulton/amazon-uk-api/actions/workflows/ci.yml/badge.svg)](https://github.com/AdamBoulton/amazon-uk-api/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-emerald.svg)](LICENSE)
[![OpenAPI 3.0](https://img.shields.io/badge/OpenAPI-3.0-informational.svg)](docs/openapi.yaml)

A private, scriptable Amazon UK client that talks to the same endpoints the Amazon Shopping Android app uses,
from your own signed-in session. No scraping of the DOM with Selenium, no browser automation: just HTTP calls
with the session cookies you captured, plus the app's JSON API where it is available.

![CLI Demo](docs/demo.gif)

## Features

| Area | Commands |
|------|----------|
| Orders | `orders` (filter by time / paginate), `order <id>` (line items, subtotal, postage, VAT, grand total, payment method, delivery address), `track <order> <shipment>` |
| Returns | `returns` (return statuses, return-by dates, refund notices) |
| Shopping | `search "query"` (title, ASIN, price, rating, sponsored), `product <ASIN>` (title, price, rating, stock), `products <ASIN...>` (batch JSON API: images/category), `buyagain` (Buy Again tiles) |
| Basket | `cart` (active items + Saved for later), `cart-add <ASIN> [--qty N]`, `cart-remove --asin/--item-id`, `cart-save` (basket → Saved for later), `cart-move` (Saved for later → basket) |
| Checkout | `checkout` (dry-run summary: items, address, payment, totals), `checkout --place` (post the single-page checkout `place-order` form → real order, verified against order history) |
| Cancellation | `cancel <order_id> [--reason CODE] [--item-id ID ...]` (requests pre-shipment cancellation), `cancel --dry-run <order_id>` (cancellable items + reason codes) |
| Session | `whoami` (checks the saved session is still signed in) |

Every command accepts `--json` before the subcommand for machine-readable output.

Tested end-to-end against a live UK account:
read orders/order details/returns/search/product pages, add to basket, save for later, move back to basket, remove,
checkout dry-run + `checkout --place` (verified against order history), and pre-shipment `cancel` request.

## AI Agent Example

See [`examples/agent_workflow.py`](examples/agent_workflow.py) for a runnable tool-calling wrapper showing safe human-in-the-loop guardrails for product search, basket add with readback verification, dry-run checkout preview, and pre-shipment order cancellation:

```bash
python examples/agent_workflow.py --mock   # runs offline with synthetic demo data
```

## Install

```bash
pip install "git+https://github.com/AdamBoulton/amazon-uk-api.git"
# or from a local checkout:
git clone https://github.com/AdamBoulton/amazon-uk-api.git
cd amazon-uk-api
pip install -e .
```

Requires Python 3.10+, `requests`, `beautifulsoup4`, and `websockets` (for `login`).
Installs both `amazon-api` and `amazon-uk-api` CLI commands (or run in place with
`PYTHONPATH=/path/to/amazon-uk-api python -m amazon_api <command>`).

## Session

The client reads `~/.hermes/secrets/amazon_session.json` by default (or the path in `AMAZON_SESSION_FILE`).

### Recommended: assisted Chrome sign-in (no mitmproxy needed)

```bash
amazon-api login
```

This opens a clean visible Chrome window pointed at `amazon.co.uk`, waits while you sign in and approve 2FA yourself,
then automatically captures your `.amazon.co.uk` cookies and `User-Agent`, saves them atomically (`chmod 600`) to
`~/.hermes/secrets/amazon_session.json`, and closes the window. No passwords are stored anywhere.

### Manual session capture (alternative)

Create `~/.hermes/secrets/amazon_session.json` (or point `AMAZON_SESSION_FILE` at a file):

```json
{
  "cookies": "session-id=...; ubid-acbuk=...; x-acbuk=...; at-acbuk=...; sess-at-acbuk=...",
  "user_agent": "Mozilla/5.0 (Linux; Android 14; Pixel 6a ...) AppleWebKit/537.36 ..."
}
```

1. Capture any signed-in `www.amazon.co.uk` request (e.g. `/gp/css/homepage.html`) and copy its full `Cookie` request header and `User-Agent`.
2. Save both into the JSON session file shown above and run `amazon-api whoami` (expect `signed_in: True`).

When cookies expire `whoami` reports `signed_in: False` and commands raise an `AuthError` telling you to
refresh the session. The client keeps a live CSRF token (`GET /lightsaber/csrf/aapi?skipswc=1`) and refreshes it on demand.

## Using as an AI Agent Skill

`SKILL.md` in this repo is a ready-to-use agent skill card (install, CLI commands, Python API, and safety guardrails for checkout/cancellation). Copy or symlink `SKILL.md` into your agent's skills directory (for Hermes: `~/.hermes/skills/amazon-uk-api/SKILL.md`).

## Python API

```python
from amazon_api import AmazonSession
from amazon_api import orders, cart, checkout, cancel

s = AmazonSession()
for o in orders.list_orders(s, time_filter="year-2026"):
    print(o["order_id"], o["order_placed"], o["status"])

res = cart.add_to_cart(s, "B00NU6T14C", qty=1)
print(res["count"], res["subtotal"])
cart.remove_from_cart(s, asin="B00NU6T14C")

pv = checkout.checkout_preview(s)          # read-only: items, address, payment, totals
print(pv["totals"])
res = checkout.place_order(s)              # REAL purchase of the whole basket (verified vs orders)

print(cancel.cancel_preview(s, "205-1234567-8901234"))   # cancellable items + reason codes
print(cancel.cancel_order(s, "205-1234567-8901234"))     # request pre-shipment cancellation
```

## Notes from testing the live endpoints

- `/cart` and `/gp/cart/view.html` return 406 unless they are sent with `X-Requested-With: XMLHttpRequest` and a `Referer`.
- The cart delete/save-for-later POST must use `Accept: */*` — sending `text/html` returns 406 and the action is silently ignored.
- `Content-Type` on cart form posts must be `application/x-www-form-urlencoded;charset=UTF-8`.
- CSRF tokens from `lightsaber/csrf/aapi` are accepted by the app's JSON API (`data.amazon.co.uk/api/marketplaces/A1F83G8C2ARO7P/...`).
  `cart/count` on that host needs mobile attestation and answers 403.1, so the basket is read from `/cart` HTML.
- The product JSON API accepts `expand="productImages(product.product-images/v2),productCategory(product.offer.product-category/v1)"`;
  the price sub-expansion returned `error/v1` in testing, so prices come from `/dp/<asin>`.
- Cart HTML contains many `data-itemid` elements from recommendation widgets; genuine lines have
  `data-itemtype="active"` (basket) or `"saved"` (Saved for later) plus `data-asin` and `data-producttitle`.
- Sessions are cookies, not API keys: they are personal and should never be committed. `.gitignore` excludes
  `amazon_session.json` and `secrets/`.
- Checkout: the cart's "Proceed to checkout" form (`sc-proceed-to-checkout-params-form`) is a GET to
  `/checkout/entry/cart` carrying `sessionID` + one-time `preInitiateExecutionId`. The single-page checkout (SPC)
  page has form `spc-form` posting to `/checkout/p/p-<purchaseId>/spc/place-order` with only
  `anti-csrftoken-a2z`, `consistencyToken` and `placeYourOrder1=Buy now`. That POST creates the order, but its
  response can be a generic pipeline page ("Authorise payment method / Oops. Something went wrong") instead of a
  confirmation — so `place_order()` verifies success by diffing this year's order history before/after.
- Cancel (unshipped only): order details link → `/progress-tracker/package/preship/cancel-items?orderID=<id>`;
  that page embeds `preship-cancel-items-page-state` (`itemIds` = line item ids) and `window.csrfToken`. POST JSON
  to `/progress-tracker/package/actions/preship/cancel?csrfToken=<urlencoded>` with `{orderId,
  originalLineItemIds, reasonCode, instantRefundSelected, csrfToken, lineItemsToCancel:[{lineItemId}],
  itemIdsToCancel}`. The csrfToken must be URL-encoded (`+`/`/`/`=` break otherwise → `INVALID_TOKEN`). Success is
  `{responseCode:"SUCCESS", success:true, cancelGuid}`; the order then reads "Attempting to cancel requested items"
  until Amazon confirms (email).

## Project layout

```
amazon_api/
  session.py   HTTP session, cookie jar loading, CSRF minting, auth/session guard
  login.py     assisted Chrome CDP login + atomic session cookie capture
  orders.py    orders list, order detail, package tracking
  returns.py   returns status page
  search.py    product search results
  products.py  product pages + batch product JSON API
  buyagain.py  Buy Again tiles
  cart.py      basket read/add/remove/save-for-later/move-to-cart
  checkout.py  single-page checkout preview + place order (verified via order history)
  cancel.py    pre-shipment order cancellation (preview + request)
  cli.py       argparse CLI
```

## Documentation & API Spec

- OpenAPI / Swagger spec: [`docs/openapi.yaml`](docs/openapi.yaml)
- Agent skill card: [`SKILL.md`](SKILL.md)

## Running Tests

```bash
python -m unittest discover -s tests -v
```

CI runs automatically on every push to `main` across Python 3.10 and 3.12 (see [`.github/workflows/ci.yml`](.github/workflows/ci.yml)).

## License

MIT — see `LICENSE`.
