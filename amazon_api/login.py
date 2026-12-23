"""Assisted browser login helper: opens Chrome, waits for sign-in, saves cookies atomically."""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import shutil
import subprocess
import time
import urllib.request

from .session import BASE, SECRET_PATH, AmazonError

CHROME_CANDIDATES = (
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)


def _find_chrome() -> str:
    for c in CHROME_CANDIDATES:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    for name in ("google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(name)
        if p:
            return p
    raise AmazonError("Chrome/Chromium not found. Install Chrome or pass --chrome /path/to/chrome.")


def _write_session_atomic(dest_path: str, cookies_header: str, user_agent: str) -> None:
    dest = pathlib.Path(dest_path).expanduser()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    payload = {
        "cookies": cookies_header,
        "user_agent": user_agent.strip(),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, dest)
    os.chmod(dest, 0o600)


def _format_cookie_header(cookies: list[dict]) -> str:
    pairs = []
    seen = set()
    for c in cookies:
        dom = (c.get("domain") or "").lower()
        if "amazon.co.uk" not in dom:
            continue
        name = (c.get("name") or "").strip()
        val = (c.get("value") or "").strip()
        if not name or not val or name in seen:
            continue
        seen.add(name)
        pairs.append(f"{name}={val}")
    return "; ".join(pairs)


def _has_auth_cookie(cookies: list[dict]) -> bool:
    names = {
        (c.get("name") or "").strip()
        for c in cookies
        if "amazon.co.uk" in (c.get("domain") or "").lower()
    }
    return bool(names & {"at-acbuk", "sess-at-acbuk"})


async def _capture_via_cdp(ws_url: str, timeout_sec: int) -> tuple[str, str]:
    try:
        import websockets
    except ImportError as exc:
        raise AmazonError("Missing dependency 'websockets'. Install with: pip install websockets") from exc

    deadline = time.time() + timeout_sec
    async with websockets.connect(ws_url, max_size=10 * 1024 * 1024) as ws:
        mid = 0

        async def send(method: str, params=None):
            nonlocal mid
            mid += 1
            msg = {"id": mid, "method": method}
            if params:
                msg["params"] = params
            await ws.send(json.dumps(msg))
            while True:
                resp = json.loads(await ws.recv())
                if resp.get("id") == mid:
                    return resp

        await send("Network.enable")
        while time.time() < deadline:
            url_res = await send("Runtime.evaluate", {"expression": "location.href", "returnByValue": True})
            cur_url = ((url_res.get("result") or {}).get("result") or {}).get("value") or ""
            cookies_res = await send("Network.getAllCookies")
            cookies = (cookies_res.get("result") or {}).get("cookies") or []
            if _has_auth_cookie(cookies) and "/ap/signin" not in cur_url and "/ap/mfa" not in cur_url:
                ua_res = await send("Runtime.evaluate", {"expression": "navigator.userAgent", "returnByValue": True})
                ua = ((ua_res.get("result") or {}).get("result") or {}).get("value") or ""
                header = _format_cookie_header(cookies)
                if header:
                    return header, ua
            await asyncio.sleep(1.5)
    raise AmazonError(f"Timed out after {timeout_sec}s waiting for Amazon UK sign-in.")


def interactive_login(
    secret_path: str | None = None,
    profile_dir: str | None = None,
    port: int = 9277,
    timeout_sec: int = 300,
    chrome_bin: str | None = None,
) -> dict:
    """Open a visible Chrome window for sign-in + 2FA and save refreshed cookies atomically."""
    dest = secret_path or os.environ.get("AMAZON_SESSION_FILE") or SECRET_PATH
    profile = profile_dir or os.path.expanduser("~/.local/share/amazon-api-chrome")
    pathlib.Path(profile).mkdir(parents=True, exist_ok=True)
    exe = chrome_bin or _find_chrome()

    proc = subprocess.Popen(
        [
            exe,
            f"--user-data-dir={profile}",
            f"--remote-debugging-port={port}",
            "--no-first-run",
            "--no-default-browser-check",
            f"{BASE}/gp/css/homepage.html",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        ws_url = None
        for _ in range(40):
            try:
                tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=1).read())
                page_tabs = [t for t in tabs if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
                if page_tabs:
                    ws_url = page_tabs[0]["webSocketDebuggerUrl"]
                    break
            except Exception:
                time.sleep(0.25)
        if not ws_url:
            raise AmazonError("Could not connect to Chrome remote debugging port.")

        cookies_header, ua = asyncio.run(_capture_via_cdp(ws_url, timeout_sec))
        _write_session_atomic(dest, cookies_header, ua)
        return {"saved": True, "session_file": os.path.expanduser(dest), "cookie_count": cookies_header.count("=") }
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
