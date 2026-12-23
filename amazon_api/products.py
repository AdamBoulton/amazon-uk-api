"""Product lookup: single product page (price/title/rating) + structured product JSON API."""

import re

from bs4 import BeautifulSoup

from .parse import visible_text
from .session import APP_XRW, BASE, DATA_HOST, MARKETPLACE, AmazonError


def product(s, asin):
    """Scrape /dp/<asin> for title, price, rating, availability."""
    r = s.get(f"/dp/{asin}")
    soup = BeautifulSoup(r.text, "html.parser")
    h1 = soup.find("h1", id="title") or soup.find("h1")
    title = h1.get_text(" ", strip=True) if h1 else None
    price = None
    el = soup.select_one("#corePrice_feature_div span.a-offscreen") or soup.select_one(
        "span.a-price > span.a-offscreen"
    )
    if el:
        t = el.get_text(strip=True)
        if t.startswith("£"):
            price = t
    text = visible_text(r.text)
    if not price:
        m = re.search(r"£([\d,]+\.\d{2})", text)
        price = "£" + m.group(1) if m else None
    rt = soup.select_one("span.a-icon-alt")
    rating = rt.get_text(strip=True) if rt else None
    avail = None
    for k in ("In stock", "Currently unavailable", "Temporarily out of stock", "Only 1 left in stock"):
        if k in text:
            avail = k
            break
    return {
        "asin": asin,
        "title": title,
        "price": price,
        "rating": rating,
        "availability": avail,
        "url": r.url,
    }


def get_products(s, asins):
    """Batch product lookup via the app's structured product JSON API (images/category)."""
    asins = [a.strip() for a in asins if a and a.strip()][:20]
    if not asins:
        return []
    accept = (
        'application/vnd.com.amazon.api+json; type="collection(product/v2)/v1"; '
        'expand="productImages(product.product-images/v2),'
        'productCategory(product.offer.product-category/v1)"'
    )
    r = s.get(
        f"{DATA_HOST}/api/marketplaces/{MARKETPLACE}/products/{','.join(asins)}",
        headers={
            "Accept": accept,
            "x-api-csrf-token": s.csrf(),
            "Origin": BASE,
            "Referer": BASE + "/",
            "X-Requested-With": APP_XRW,
        },
    )
    if r.status_code != 200:
        raise AmazonError(f"Product JSON API returned HTTP {r.status_code}: {r.text[:200]}")
    d = r.json()
    out = []
    for ent in d.get("entities", []):
        e = ent.get("entity", {})
        img_alt = None
        img_url = None
        try:
            images = e["productImages"]["entity"]["images"]
            if images:
                hi = images[0].get("hiRes") or {}
                img_alt = hi.get("altText")
                img_url = hi.get("url")
        except Exception:
            pass
        cat = None
        try:
            cat = e["productCategory"]["entity"].get("categoryName")
        except Exception:
            pass
        out.append({"asin": e.get("asin"), "image_alt": img_alt, "image_url": img_url, "category": cat})
    return out
