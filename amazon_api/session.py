"""Authenticated Amazon UK HTTP session built from the captured app cookies."""

import json
import os
import random
import time

import requests

BASE = "https://www.amazon.co.uk"
DATA_HOST = "https://data.amazon.co.uk"
MARKETPLACE = "A1F83G8C2ARO7P"  # amazon.co.uk
APP_XRW = "com.amazon.mShop.android.shopping"
SECRET_PATH = os.path.expanduser("~/.hermes/secrets/amazon_session.json")

DEFAULT_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 6a Build/AP1A.240305.019.A1; wv) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.0.0 Mobile Safari/537.36"
)


class AmazonError(RuntimeError):
    """Something went wrong talking to Amazon."""


class AuthError(AmazonError):
    """Session expired / blocked - re-capture cookies."""


class AmazonSession:
    """Thin stateful wrapper around a requests.Session for amazon.co.uk."""

    def __init__(self, secret_path=None, timeout=45, pace=(0.4, 0.9)):
        secret_path = secret_path or os.environ.get("AMAZON_SESSION_FILE") or SECRET_PATH
        try:
            with open(secret_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError as exc:
            raise AuthError(
                f"Amazon session file not found at {secret_path}. "
                "Capture cookies and save them there (or set AMAZON_SESSION_FILE)."
            ) from exc
        except json.JSONDecodeError as exc:
            raise AuthError(f"Invalid JSON in {secret_path}: {exc}") from exc
        self.secret_path = secret_path
        self.user_agent = (data.get("user_agent") or DEFAULT_UA).strip()
        self.timeout = timeout
        self.pace = pace
        self._csrf = None
        self._csrf_ts = 0.0

        self.s = requests.Session()
        self.s.headers.update(
            {
                "User-Agent": self.user_agent,
                "Accept-Language": "en-GB,en;q=0.9",
                "Accept-Encoding": "gzip, deflate",
            }
        )
        raw = (data.get("cookies") or "").strip()
        if not raw:
            raise AuthError(f"No cookies in {secret_path}")
        seen = {}
        for part in raw.split(";"):
            part = part.strip()
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            k = k.strip()
            if k in ("Domain", "Expires", "Path", "Secure", "HttpOnly", "SameSite", "Priority"):
                continue
            if k and v.strip():
                seen[k] = v.strip()
        for k, v in seen.items():
            self.s.cookies.set(k, v, domain=".amazon.co.uk")

    # -- plumbing ---------------------------------------------------------
    @staticmethod
    def url(path):
        return path if path.startswith("http") else BASE + path

    def _sleep(self):
        a, b = self.pace
        time.sleep(random.uniform(a, b))

    def _guard(self, r):
        path = r.url.split("?")[0]
        if "/ap/signin" in path or "/ap/register" in path:
            raise AuthError(
                "Amazon session expired (redirected to sign-in). Re-capture cookies into "
                f"{self.secret_path}"
            )
        if r.status_code == 429:
            raise AuthError("Rate-limited by Amazon (HTTP 429). Slow down and retry.")
        if r.status_code == 403 and ("captcha" in r.text[:20000].lower() or "Robot Check" in r.text):
            raise AuthError("Blocked by Amazon (captcha / robot check). Back off and retry.")

    def get(self, url, *, xhr=False, headers=None, **kw):
        h = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.9"}
        if xhr:
            h.update({"X-Requested-With": "XMLHttpRequest", "Referer": BASE + "/"})
        if headers:
            h.update(headers)
        self._sleep()
        r = self.s.get(self.url(url), headers=h, timeout=self.timeout, **kw)
        self._guard(r)
        return r

    def post(self, url, data, *, headers=None, **kw):
        h = {
            "Accept": "*/*",
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
            "Origin": BASE,
            "Referer": BASE + "/",
            "X-Requested-With": "XMLHttpRequest",
        }
        if headers:
            h.update(headers)
        self._sleep()
        r = self.s.post(self.url(url), data=data, headers=h, timeout=self.timeout, **kw)
        self._guard(r)
        return r

    # -- auth helpers -----------------------------------------------------
    def csrf(self, force=False):
        """Return a live anti-csrftoken-a2z value (minted on demand, cached ~25 min)."""
        if not force and self._csrf and time.time() - self._csrf_ts < 1500:
            return self._csrf
        r = self.get(
            "/lightsaber/csrf/aapi?skipswc=1",
            headers={
                "Accept": "*/*",
                "Origin": BASE,
                "Referer": BASE + "/",
                "X-Requested-With": APP_XRW,
            },
        )
        if r.status_code != 200:
            raise AmazonError(f"Could not mint CSRF token (HTTP {r.status_code})")
        try:
            tok = r.json().get("anti-csrftoken-a2z")
        except ValueError as exc:
            raise AmazonError(f"Non-JSON CSRF response: {r.text[:200]!r}") from exc
        if not tok:
            raise AmazonError("No anti-csrftoken-a2z in CSRF response: %r" % r.text[:200])
        self._csrf, self._csrf_ts = tok, time.time()
        return tok

    def whoami(self):
        from .parse import title_of, visible_text

        r = self.get("/gp/css/homepage.html")
        text = visible_text(r.text)
        signed_in = "Your Account" in text and "/ap/signin" not in r.url
        return {
            "signed_in": signed_in,
            "status": r.status_code,
            "title": title_of(r.text),
            "url": r.url,
        }
