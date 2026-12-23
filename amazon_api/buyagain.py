"""Buy Again: items Amazon suggests re-ordering from past purchases."""

from bs4 import BeautifulSoup


def buy_again(s):
    """Return items from the Buy Again page ('Your regulars' tiles: asin + title)."""
    r = s.get("/gp/buyagain")
    soup = BeautifulSoup(r.text, "html.parser")
    out, seen = [], set()
    for el in soup.select("[data-asin]"):
        asin = el.get("data-asin") or ""
        if len(asin) != 10 or asin in seen:
            continue
        img = el.find("img")
        title = img.get("alt") if img else None
        if not title:
            continue
        seen.add(asin)
        out.append({"asin": asin, "title": title[:160]})
    return out
