"""Returns: read the 'Your returns' page."""

import re

from .parse import visible_text


def list_returns(s, time_filter=None):
    """Return the return-status summary text and the return entries found on page."""
    url = "/your-returns" + (f"?timeFilter={time_filter}" if time_filter else "")
    r = s.get(url)
    text = visible_text(r.text)
    m = re.search(
        r"Your returns\s+(.*?)(?:Recommendations based on your returns|End of returns|$)",
        text,
    )
    core = (m.group(1) if m else text).strip()
    entries = []
    chunks = re.split(
        r"(?=View your return status|Return complete|Return by\s+\w+\s+\d+|Drop off at|Refund)", core
    )
    for c in chunks:
        c = c.strip()
        if c and any(w in c for w in ("Return", "return", "Drop off", "Refund", "refund", "credited")):
            entries.append(c[:300])
    return {
        "url": r.url,
        "entries": entries[:12],
        "summary": core[:600],
    }
