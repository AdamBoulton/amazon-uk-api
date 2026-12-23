---
name: amazon-api
description: Use when querying or managing Amazon UK orders, returns, search, products, cart, checkout, or cancellations.
version: 1.1.1
author: AdamBoulton
license: MIT
metadata:
  hermes:
    tags: [amazon, api, orders, cart, checkout, shopping]
---

# Amazon Shopping UK API

## When to Use

Use when the user asks about their Amazon UK orders, returns, product search/product details, Buy Again items,
basket management, checkout preview/placement, or pre-shipment order cancellation.

## Install

```bash
pip install "git+https://github.com/AdamBoulton/amazon-uk-api.git"
# or from a local checkout:
pip install -e .
```

Requires Python 3.10+, `requests`, `beautifulsoup4`, and `websockets` (for `login`).
Installs both `amazon-api` and `amazon-uk-api` CLI entry points (equivalent to `python -m amazon_api`).

## Session

The tool reads a session file from `$AMAZON_SESSION_FILE` or `~/.hermes/secrets/amazon_session.json`:

```json
{"cookies": "<full Cookie header for www.amazon.co.uk>", "user_agent": "<User-Agent>"}
```

Recommended way to sign in or refresh cookies (opens a visible Chrome window for interactive sign-in + 2FA,
then saves cookies atomically with mode `600` and closes Chrome):

```bash
amazon-api login
```

Alternatively, capture the `Cookie` header + `User-Agent` from a signed-in `www.amazon.co.uk` request and save
them to the JSON file above. The session is cookie-based and will eventually expire: `whoami` returns
`signed_in: false` (or any command exits 2 with `AuthError`) when it needs refreshing.
Cookies are personal credentials — never print them or commit them.

## Commands

```bash
amazon-api whoami
amazon-api login [--timeout 300]
amazon-api orders [--time year-2026|last-3-months] [--start N]
amazon-api order 205-1234567-8901234          # totals/VAT/payment/address/items
amazon-api track <order_id> <shipment_id> [--package-index 0]
amazon-api returns [--time year-2026]
amazon-api search "creatine monohydrate" [--limit N] [--page N]
amazon-api product B00NU6T14C                  # /dp page: title, price, rating, stock
amazon-api products ASIN1 ASIN2                # JSON API: images/category
amazon-api cart                                 # active items + saved list
amazon-api cart-add B00NU6T14C [--qty 1]
amazon-api cart-remove --asin B00NU6T14C        # or --item-id <cart item id>
amazon-api cart-save --asin B00NU6T14C          # basket -> Saved for later
amazon-api cart-move --asin B00NU6T14C          # Saved for later -> basket
amazon-api checkout                            # dry run: items, address, payment, totals
amazon-api checkout --place                    # REAL order of everything in the basket
amazon-api cancel --dry-run 205-1234567-8901234                            # cancellable items + reason codes
amazon-api cancel 205-1234567-8901234 [--reason CODE] [--item-id ID ...]   # request pre-shipment cancellation
amazon-api buyagain                             # Buy Again 'Your regulars'
```

`--json` before the subcommand gives machine-readable JSON on stdout. Errors go to stderr and exit code 2.
Python API: `from amazon_api import AmazonSession`; `amazon_api.orders / returns / search / products / cart /
checkout / cancel / buyagain` functions all take the session as first argument.

## Safety for agents

- Basket add/remove/save/move change the real account. Read `cart` before and after, do one item at a time,
  and never assume success without the readback (the functions already verify and raise on mismatch).
- `checkout` (no flag) is read-only. `checkout --place` **really buys** everything in the basket: run the dry
  run first, show the user the items/total, and only then place. The place-order POST can answer with a generic
  "Oops" page even though the order was created — trust the verification (`verified_in_orders`, new order id).
- `cancel <order_id>` is a real request (unshipped orders only). `--dry-run <order_id>` lists the cancellable
  items + reason codes first. Cancellation is a request: the order then reads "Attempting to cancel requested
  items" until Amazon confirms by email.
- Keep pacing (built in ~0.4-0.9 s per request). On 429/captcha (`AuthError`) back off, don't loop.
- Never echo cookie values into chat, logs or git. `amazon_session.json` and `secrets/` are gitignored.

## Endpoint rules that keep it working

- `/cart` GET needs `X-Requested-With: XMLHttpRequest` + `Referer`; the delete/save POST must keep `Accept: */*`
  (text/html -> 406 and the action silently does nothing). Content-Type must be `application/x-www-form-urlencoded;charset=UTF-8` (typo -> 403).
- CSRF: mint at `GET /lightsaber/csrf/aapi?skipswc=1` with `Origin`, `Referer`, `X-Requested-With: com.amazon.mShop.android.shopping`.
- Add to cart: reuse the `/dp/<asin>` add-to-cart form fields for one item (`items[0.base][asin]`, `[offerListingId]`,
  `[quantity]`, plus `anti-csrftoken-a2z`, `clientName`, `isNeoAddToCart=true`, `customizers`). offerListingId must come from that page.
- Remove/save: POST the `activeCartViewForm` action with `anti-csrftoken-a2z`, `quantityBox`, and
  `submit.delete-active.<item_id>` / `submit.save-for-later.<item_id>`. Move back: `savedCartViewForm` + `submit.move-to-cart.<item_id>`.
- Cart parse: only `data-itemtype="active"` (or `"saved"`) lines with `data-asin` + `data-producttitle` are real lines; dedupe `data-itemid`.
- Checkout: GET `/checkout/entry/cart` with the `sc-proceed-to-checkout-params-form` hidden inputs (`sessionID`,
  `preInitiateExecutionId`, `proceedToRetailCheckout=Proceed to checkout`) → SPC page; POST the `spc-form` action
  (`/checkout/p/p-<purchaseId>/spc/place-order?...`) with `anti-csrftoken-a2z`, `consistencyToken`,
  `placeYourOrder1=Buy now` → order created. Response may be a pipeline page ("Oops. Something went wrong");
  verify by diffing `orders` (year-<current>).
- Cancel (unshipped): GET `/progress-tracker/package/preship/cancel-items?orderID=<id>` → `window.csrfToken` +
  `preship-cancel-items-page-state` (`itemIds`); POST JSON to `/progress-tracker/package/actions/preship/cancel?csrfToken=<urlencoded>`
  with `{orderId, originalLineItemIds, reasonCode, instantRefundSelected, csrfToken, lineItemsToCancel:[{lineItemId}], itemIdsToCancel}`.
  csrfToken must be URL-encoded (else `INVALID_TOKEN`).
- `data.amazon.co.uk/.../cart/count` -> 403.1 (needs mobile attestation); use `/cart`. Product JSON API works with a live
  `x-api-csrf-token` but the price sub-expansion returned `error/v1`; use `/dp/<asin>` for price.
