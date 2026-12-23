import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from amazon_api import buyagain, cancel, cart, checkout, cli, login, orders, products, search
from amazon_api.session import AmazonError, AmazonSession, AuthError


def _resp(text="", status_code=200, url="https://www.amazon.co.uk/test", json_data=None):
    r = MagicMock()
    r.text = text
    r.status_code = status_code
    r.url = url
    if json_data is not None:
        r.json.return_value = json_data
    else:
        r.json.side_effect = ValueError("not json")
    return r


class TestSession(unittest.TestCase):
    def test_missing_session_file_raises_auth_error(self):
        with self.assertRaises(AuthError):
            AmazonSession(secret_path="/nonexistent/amazon_session.json")

    def test_cookie_parsing_with_and_without_spaces(self):
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".json") as f:
            json.dump({"cookies": "session-id=123;ubid-acbuk=456; Path=/; x-acbuk=789"}, f)
            path = f.name
        try:
            s = AmazonSession(secret_path=path, pace=(0, 0))
            self.assertEqual(s.s.cookies.get("session-id"), "123")
            self.assertEqual(s.s.cookies.get("ubid-acbuk"), "456")
            self.assertEqual(s.s.cookies.get("x-acbuk"), "789")
            self.assertIsNone(s.s.cookies.get("Path"))
        finally:
            os.unlink(path)

    def test_csrf_non_json_raises_amazon_error(self):
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".json") as f:
            json.dump({"cookies": "session-id=123"}, f)
            path = f.name
        try:
            s = AmazonSession(secret_path=path, pace=(0, 0))
            s.get = MagicMock(return_value=_resp("<html>error</html>", status_code=200))
            with self.assertRaises(AmazonError):
                s.csrf(force=True)
        finally:
            os.unlink(path)

    def test_guard_detects_signin_redirect(self):
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".json") as f:
            json.dump({"cookies": "session-id=123"}, f)
            path = f.name
        try:
            s = AmazonSession(secret_path=path, pace=(0, 0))
            with self.assertRaises(AuthError):
                s._guard(_resp(url="https://www.amazon.co.uk/ap/signin?openid.return_to=x"))
        finally:
            os.unlink(path)


class TestOrders(unittest.TestCase):
    def test_parse_tiles_and_list_orders(self):
        html = (
            '<a class="item-card__link" '
            'href="/gp/your-account/order-details?orderId=205-1111111-2222222&asin=B00NU6T14C" '
            'aria-label="Test Kettle, Order placed 12 December 2026, Delivered">'
            '</a>'
        )
        s = MagicMock()
        s.get.return_value = _resp(html)
        res = orders.list_orders(s, time_filter="year-2026")
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["order_id"], "205-1111111-2222222")
        self.assertEqual(res[0]["order_placed"], "12 December 2026")
        self.assertEqual(res[0]["status"], "Delivered")
        self.assertEqual(res[0]["items"][0]["asin"], "B00NU6T14C")


class TestSearchAndProducts(unittest.TestCase):
    def test_search_skips_empty_asin_and_respects_zero_limit(self):
        s = MagicMock()
        self.assertEqual(search.search(s, "kettle", limit=0)["results"], [])
        s.get.assert_not_called()

        html = (
            '<div data-component-type="s-search-result" data-asin=""><h2>Promo</h2></div>'
            '<div data-component-type="s-search-result" data-asin="B00NU6T14C">'
            '<h2>Electric Kettle</h2><span class="a-price"><span class="a-offscreen">£19.99</span></span>'
            '</div>'
        )
        s.get.return_value = _resp(html)
        res = search.search(s, "kettle", limit=5)
        self.assertEqual(len(res["results"]), 1)
        self.assertEqual(res["results"][0]["asin"], "B00NU6T14C")
        self.assertEqual(res["results"][0]["price"], "£19.99")

    def test_get_products_empty_short_circuits_and_raises_amazon_error(self):
        s = MagicMock()
        self.assertEqual(products.get_products(s, ["", "  "]), [])
        s.get.assert_not_called()

        s.csrf.return_value = "tok"
        s.get.return_value = _resp("bad", status_code=500)
        with self.assertRaises(AmazonError):
            products.get_products(s, ["B00NU6T14C"])

    def test_get_products_parses_image_url_and_category(self):
        s = MagicMock()
        s.csrf.return_value = "tok"
        payload = {
            "entities": [
                {
                    "entity": {
                        "asin": "B00NU6T14C",
                        "productImages": {
                            "entity": {
                                "images": [{"hiRes": {"altText": "Kettle img", "url": "https://m.media-amazon.com/k.jpg"}}]
                            }
                        },
                        "productCategory": {"entity": {"categoryName": "Home & Kitchen"}},
                    }
                }
            ]
        }
        s.get.return_value = _resp(status_code=200, json_data=payload)
        res = products.get_products(s, ["B00NU6T14C"])
        self.assertEqual(res[0]["image_url"], "https://m.media-amazon.com/k.jpg")
        self.assertEqual(res[0]["category"], "Home & Kitchen")


class TestCart(unittest.TestCase):
    def test_parse_cart_active_and_saved(self):
        markup = (
            '<div data-itemid="I1" data-itemtype="active" data-asin="B001111111" '
            'data-producttitle="Active Item" data-price="12.50" data-quantity="2"></div>'
            '<div data-itemid="I2" data-itemtype="saved" data-asin="B002222222" '
            'data-producttitle="Saved Item" data-price="5.00" data-quantity="1"></div>'
            '<span>Subtotal £25.00 Proceed to checkout (2 items)</span>'
        )
        c = cart._parse_cart(markup)
        self.assertEqual(c["count"], 2)
        self.assertEqual(c["subtotal"], "£25.00")
        self.assertFalse(c["empty"])
        self.assertEqual(len(c["items"]), 1)
        self.assertEqual(len(c["saved"]), 1)

    def test_form_parts_missing_action_raises_amazon_error(self):
        with self.assertRaises(AmazonError):
            cart._form_parts('<form id="activeCartViewForm"><input name="x"/></form>', "activeCartViewForm")

    def test_add_to_cart_rejects_invalid_qty(self):
        with self.assertRaises(AmazonError):
            cart.add_to_cart(MagicMock(), "B00NU6T14C", qty=0)

    def test_add_to_cart_verifies_quantity_delta(self):
        dp_html = (
            '<form id="addToCart" action="/cart/add-to-cart">'
            '<input name="anti-csrftoken-a2z" value="TOK"/>'
            '<input name="items[0.base][asin]" value="B00NU6T14C"/>'
            '<input name="items[0.base][offerListingId]" value="OFFER"/>'
            '<input name="items[0.base][quantity]" value="1"/>'
            "</form>"
        )
        cart_before = (
            '<div data-itemid="I1" data-itemtype="active" data-asin="B00NU6T14C" '
            'data-producttitle="Kettle" data-price="12.50" data-quantity="1"></div>'
            "<span>Subtotal £12.50 Proceed to checkout (1 item)</span>"
        )
        cart_after_ok = (
            '<div data-itemid="I1" data-itemtype="active" data-asin="B00NU6T14C" '
            'data-producttitle="Kettle" data-price="12.50" data-quantity="2"></div>'
            "<span>Subtotal £25.00 Proceed to checkout (2 items)</span>"
        )
        s = MagicMock()
        s.get.side_effect = [_resp(cart_before), _resp(dp_html), _resp(cart_after_ok)]
        res = cart.add_to_cart(s, "B00NU6T14C", qty=1)
        self.assertEqual(res["count"], 2)

        s2 = MagicMock()
        s2.get.side_effect = [_resp(cart_before), _resp(dp_html), _resp(cart_before)]
        with self.assertRaises(AmazonError):
            cart.add_to_cart(s2, "B00NU6T14C", qty=1)


class TestBuyAgainAndCli(unittest.TestCase):
    def test_buy_again_dedupes(self):
        html = (
            '<div data-asin="B001234567"><img alt="Coffee Beans"/></div>'
            '<div data-asin="B001234567"><img alt="Coffee Beans"/></div>'
        )
        s = MagicMock()
        s.get.return_value = _resp(html)
        res = buyagain.buy_again(s)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["asin"], "B001234567")

    def test_cli_parser_builds(self):
        args = cli.build_parser().parse_args(["--json", "search", "coffee", "--limit", "5"])
        self.assertTrue(args.json)
        self.assertEqual(args.cmd, "search")
        self.assertEqual(args.limit, 5)

        largs = cli.build_parser().parse_args(["login", "--timeout", "120"])
        self.assertEqual(largs.cmd, "login")
        self.assertEqual(largs.timeout, 120)

    def test_login_cookie_helpers(self):
        cookies = [
            {"name": "at-acbuk", "value": "abc", "domain": ".amazon.co.uk"},
            {"name": "other", "value": "skip", "domain": ".example.com"},
            {"name": "ubid-acbuk", "value": "xyz", "domain": ".amazon.co.uk"},
            {"name": "at-acbuk", "value": "dup", "domain": ".amazon.co.uk"},
        ]
        self.assertTrue(login._has_auth_cookie(cookies))
        self.assertEqual(login._format_cookie_header(cookies), "at-acbuk=abc; ubid-acbuk=xyz")
        self.assertFalse(login._has_auth_cookie([{"name": "ubid-acbuk", "value": "xyz", "domain": ".amazon.co.uk"}]))

        with tempfile.TemporaryDirectory() as td:
            dest = os.path.join(td, "session.json")
            login._write_session_atomic(dest, "at-acbuk=abc", "TestUA/1.0")
            self.assertEqual(oct(os.stat(dest).st_mode & 0o777), "0o600")
            with open(dest, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["cookies"], "at-acbuk=abc")
            self.assertEqual(saved["user_agent"], "TestUA/1.0")


class TestCheckout(unittest.TestCase):
    def test_proceed_params_parses_hidden_inputs(self):
        markup = (
            '<form id="sc-proceed-to-checkout-params-form" method="get" action="/checkout/entry/cart">'
            "<input type='hidden' name='sessionID' value='260-3857982-1339030' />"
            "<input type='hidden' name='preInitiateExecutionId' value='abc-123' />"
            '</form>'
        )
        p = checkout._proceed_params(markup)
        self.assertEqual(p["sessionID"], "260-3857982-1339030")
        self.assertEqual(p["preInitiateExecutionId"], "abc-123")

    def test_proceed_params_missing_form_raises(self):
        with self.assertRaises(AmazonError):
            checkout._proceed_params("<html>empty basket</html>")

    def test_parse_spc_extracts_action_tokens_and_summary(self):
        markup = (
            '<form id="spc-form" method="post" action="/checkout/p/p-220-7731581-0215558/spc/place-order?pipelineType=Chewbacca">'
            '<input type="hidden" name="anti-csrftoken-a2z" value="TOK123">'
            '<input type="hidden" name="consistencyToken" value="eyJndCJ9">'
            '<input id="placeOrder" name="placeYourOrder1" type="submit" value="Buy now">'
            "</form>"
            "<span>Items: £5.76 Postage &amp; Packing: £4.99 FREE Total: £5.76 "
            "Gift Certificates: -£5.76 Order Total: £0.00</span>"
            "<span>Paying with Visa 1234 Change payment method</span>"
            "<span>Delivering to Test Ltd 1 Test Road, Town, AB1 2CD, United Kingdom Change delivery address</span>"
        )
        page = checkout._parse_spc(markup)
        self.assertIn("/checkout/p/p-220-7731581-0215558/spc/place-order", page["action"])
        self.assertEqual(page["tokens"]["anti-csrftoken-a2z"], "TOK123")
        self.assertEqual(page["tokens"]["consistencyToken"], "eyJndCJ9")
        self.assertEqual(page["totals"]["order_total"], "£0.00")
        self.assertEqual(page["totals"]["items"], "£5.76")
        self.assertEqual(page["address"], "Test Ltd 1 Test Road, Town, AB1 2CD, United Kingdom")
        self.assertEqual(page["payment"], "Paying with Visa 1234")

    def test_parse_spc_without_form_raises(self):
        with self.assertRaises(AmazonError):
            checkout._parse_spc("<html>no checkout here</html>")

    def test_place_order_rejects_empty_basket(self):
        s = MagicMock()
        s.get.return_value = _resp("<html>Your Amazon Basket is empty</html>")
        with self.assertRaises(AmazonError):
            checkout.place_order(s)

    def test_cli_checkout_flags(self):
        a = cli.build_parser().parse_args(["checkout"])
        self.assertFalse(a.place)
        b = cli.build_parser().parse_args(["checkout", "--place"])
        self.assertTrue(b.place)

    def test_place_order_fails_closed_when_baseline_history_fails(self):
        s = MagicMock()
        cart_obj = {"items": [{"asin": "B00NU6T14C", "quantity": 1}], "count": 1, "empty": False}
        page = {
            "action": "/checkout/p/p-x/spc/place-order",
            "tokens": {"anti-csrftoken-a2z": "TOK", "consistencyToken": "C"},
            "address": None,
            "payment": None,
            "totals": {},
        }
        with patch.object(checkout, "_open_checkout", return_value=(cart_obj, _resp())), \
             patch.object(checkout, "_parse_spc", return_value=page), \
             patch.object(orders, "list_orders", side_effect=RuntimeError("network error")):
            with self.assertRaises(AmazonError):
                checkout.place_order(s)
            s.post.assert_not_called()


class TestCancel(unittest.TestCase):
    def test_parse_cancel_page(self):
        markup = (
            "<script>window.csrfToken = 'abc+def/ghi=';</script>"
            '<script type="a-state" data-a-state=\'{"key":"preship-cancel-items-page-state"}\'>'
            '{"orderID":"205-1234567-8901234","itemIds":["pjklpqqq"],"partialCancellationEnabled":true}</script>'
            '<div data-itemId="pjklpqqq" class="a-box"><span class="item-title">Gorilla Epoxy 25ml</span>'
            '<span class="item-price">£5.76</span><a href="/dp/B009NQQJFC?ref=x">x</a></div>'
            '<select id="cancel-reasons-dropdown">'
            '<option value="">Cancellation reason (optional)</option>'
            '<option value="ORDER_WAS_CREATED_BY_MISTAKE">Order Created by Mistake</option>'
            '<option value="OTHER_REASON">Other</option></select>'
            "<span>Cancellation isn't guaranteed</span>"
        )
        page = cancel._parse_cancel_page(markup)
        self.assertEqual(page["csrf"], "abc+def/ghi=")
        self.assertEqual(page["item_ids"], ["pjklpqqq"])
        self.assertEqual(page["items"][0]["title"], "Gorilla Epoxy 25ml")
        self.assertEqual(page["items"][0]["price"], "£5.76")
        self.assertEqual(page["items"][0]["asin"], "B009NQQJFC")
        self.assertEqual([r["code"] for r in page["reasons"]], ["ORDER_WAS_CREATED_BY_MISTAKE", "OTHER_REASON"])
        self.assertTrue(page["warning"])

    def test_parse_cancel_page_without_markers_raises(self):
        with self.assertRaises(AmazonError):
            cancel._parse_cancel_page("<html>order shipped</html>")

    def test_cancel_order_rejects_unknown_item_id(self):
        markup = (
            "<script>window.csrfToken = 'T';</script>"
            '<script type="a-state" data-a-state=\'{"key":"preship-cancel-items-page-state"}\'>'
            '{"itemIds":["AAA"]}</script>'
            '<div data-itemId="AAA" class="a-box"><span class="item-title">X</span></div>'
        )
        s = MagicMock()
        s.get.return_value = _resp(markup)
        with self.assertRaises(AmazonError):
            cancel.cancel_order(s, "205-1234567-8901234", item_ids=["NOPE"])

    def test_cli_cancel_flags(self):
        a = cli.build_parser().parse_args(["cancel", "205-1234567-8901234", "--dry-run"])
        self.assertTrue(a.dry_run)
        self.assertEqual(a.order_id, "205-1234567-8901234")
        b = cli.build_parser().parse_args(["cancel", "205-1234567-8901234", "--reason", "OTHER_REASON"])
        self.assertEqual(b.reason, "OTHER_REASON")

    def test_cancel_order_rejects_partial_when_disabled(self):
        markup = (
            "<script>window.csrfToken = 'T';</script>"
            '<script type="a-state" data-a-state=\'{"key":"preship-cancel-items-page-state"}\'>'
            '{"itemIds":["AAA","BBB"],"partialCancellationEnabled":false}</script>'
            '<div data-itemId="AAA" class="a-box"><span class="item-title">X</span></div>'
            '<div data-itemId="BBB" class="a-box"><span class="item-title">Y</span></div>'
            '<div class="a-form-actions"></div>'
        )
        s = MagicMock()
        s.get.return_value = _resp(markup)
        with self.assertRaises(AmazonError):
            cancel.cancel_order(s, "205-1234567-8901234", item_ids=["AAA"])
        s.post.assert_not_called()

    def test_cancel_order_raises_on_failed_response(self):
        markup = (
            "<script>window.csrfToken = 'T';</script>"
            '<script type="a-state" data-a-state=\'{"key":"preship-cancel-items-page-state"}\'>'
            '{"itemIds":["AAA"],"partialCancellationEnabled":false}</script>'
            '<div data-itemId="AAA" class="a-box"><span class="item-title">X</span></div>'
        )
        s = MagicMock()
        s.get.return_value = _resp(markup)
        s.url.side_effect = lambda path: "https://www.amazon.co.uk" + path
        s.post.return_value = _resp(json_data={"success": False, "responseCode": "INVALID_TOKEN"})
        with self.assertRaises(AmazonError):
            cancel.cancel_order(s, "205-1234567-8901234")


if __name__ == "__main__":
    unittest.main()
