"""Product search on amazon.co.uk search results."""

from urllib.parse import quote_plus

from bs4 import BeautifulSoup


def search(s, query, limit=10, page=1):
    if not limit or limit <= 0:
        return {"query": query, "page": page, "results": []}
    url = "/s?k=" + quote_plus(query) + (f"&page={page}" if page and page > 1 else "")
    r = s.get(url)
    soup = BeautifulSoup(r.text, "html.parser")
    cards = soup.select('div[data-component-type="s-search-result"]')
    out = []
    for c in cards:
        asin = (c.get("data-asin") or "").strip()
        if not asin:
            continue
        el = c.select_one('[data-cy="title-recipe"]') or c.find("h2")
        title = el.get_text(" ", strip=True) if el else ""
        if title.startswith("Sponsored "):
            title = title[len("Sponsored "):]
        p_el = c.select_one("span.a-price > span.a-offscreen")
        price = p_el.get_text(strip=True) if p_el else None
        rt = c.select_one("span.a-icon-alt")
        rating = rt.get_text(strip=True) if rt else None
        sponsored = "Sponsored" in c.get_text(" ", strip=True)[:60]
        out.append(
            {
                "asin": asin,
                "title": title[:160],
                "price": price,
                "rating": rating,
                "sponsored": sponsored,
            }
        )
        if len(out) >= limit:
            break
    return {"query": query, "page": page, "results": out}
