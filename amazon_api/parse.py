"""Small shared HTML helpers."""

import html
import re


def visible_text(markup):
    """Strip scripts/styles/tags and collapse whitespace (HTML unescaped)."""
    s = re.sub(r"<script\b.*?</script>", " ", markup, flags=re.S | re.I)
    s = re.sub(r"<style\b.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def title_of(markup):
    m = re.search(r"<title[^>]*>(.*?)</title>", markup, re.S | re.I)
    return html.unescape(m.group(1)).strip() if m else None


def unescape(s):
    return html.unescape(s)
