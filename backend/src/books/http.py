"""
One GET helper for every book adapter (FREEZE_LOG 104).

THE RULE. A book that answers a normal request with JSON is read. A book that
serves a bot CHALLENGE (Cloudflare "Just a moment", a captcha, PerimeterX,
an Akamai denial page) is never pursued: `get_json` raises `Blocked` and the
adapter returns nothing for that run. No challenge is solved, ever.

THE CLIENT. Plain `requests` first. When a host refuses it, the house client
— curl_cffi `chrome124`, the one FanDuel has used since 08/26 — is tried
once. Under curl_cffi the User-Agent is NEVER overridden: the override 403'd
every Sofascore call once (memory: curl-cffi-never-override-ua).

PACING. Each host is called at most once per `min_interval` seconds per
process (default 0.35 s), so a per-event loop cannot hammer a book.
"""
from __future__ import annotations

import logging
import threading
import time
from urllib.parse import urlparse

log = logging.getLogger("baseline.books.http")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
BASE_HEADERS = {"User-Agent": UA, "Accept": "application/json, text/plain, */*",
                "Accept-Language": "en-US,en;q=0.9"}

_host_lock = threading.Lock()
_host_last: dict = {}
# hosts known to need the house client: skip the plain attempt after one refusal
_needs_cffi: set = set()


class Blocked(Exception):
    """The host served a bot challenge. Do not retry; do not work around it."""


class Unavailable(Exception):
    """Network error, non-200, or not JSON."""


def _challenge(status: int, text: str, headers: dict) -> str:
    h = {k.lower(): v for k, v in (headers or {}).items()}
    if h.get("cf-mitigated") == "challenge":
        return "cloudflare challenge"
    if status == 200:
        return ""
    t = (text or "")[:4000].lower()
    for needle, why in (("just a moment", "cloudflare challenge"), ("px-captcha", "perimeterx"),
                        ("captcha", "captcha"), ("_incapsula_", "incapsula"),
                        ("request unsuccessful", "incapsula"), ("access denied", "akamai denial")):
        if needle in t:
            return why
    return ""


def _pace(host: str, min_interval: float):
    with _host_lock:
        wait = _host_last.get(host, 0.0) + min_interval - time.time()
        _host_last[host] = max(time.time(), _host_last.get(host, 0.0) + min_interval)
    if wait > 0:
        time.sleep(wait)


def get_json(url: str, headers: dict = None, params: dict = None, timeout: float = 25.0,
             min_interval: float = 0.35, impersonate: bool = None):
    """GET -> parsed JSON. Raises Blocked on a challenge, Unavailable otherwise.

    impersonate=None: plain first, house client on refusal (remembered per host).
    impersonate=True/False forces one client."""
    host = urlparse(url).netloc
    hh = dict(BASE_HEADERS)
    hh.update(headers or {})
    tries = []
    if impersonate is True or (impersonate is None and host in _needs_cffi):
        tries = [True]
    elif impersonate is False:
        tries = [False]
    else:
        tries = [False, True]
    last = None
    for cffi in tries:
        _pace(host, min_interval)
        try:
            if cffi:
                from curl_cffi import requests as creq
                h2 = {k: v for k, v in hh.items() if k.lower() != "user-agent"}
                r = creq.get(url, headers=h2, params=params, impersonate="chrome124", timeout=timeout)
            else:
                import requests
                r = requests.get(url, headers=hh, params=params, timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            last = f"{type(exc).__name__}: {str(exc)[:120]}"
            continue
        why = _challenge(r.status_code, r.text if r.status_code != 200 else "", dict(r.headers))
        if why:
            raise Blocked(f"{host}: {why} (HTTP {r.status_code})")
        if r.status_code == 200:
            try:
                js = r.json()
            except ValueError:
                last = "not JSON"
                continue
            if cffi and impersonate is None and host not in _needs_cffi:
                _needs_cffi.add(host)
            return js
        last = f"HTTP {r.status_code}"
    raise Unavailable(f"{host}: {last}")
