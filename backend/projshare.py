"""
Projections shared between the website and Discord — NBA and NFL.

OPERATOR, 2026-10-22: "is there a way so that if a projection is ran on the
website or discord they cache into one another? for all sports? this speeds up
projection time and reduces proxy usage".

WHY ONLY NBA AND NFL. Tennis already works this way: Discord and the website
both price through the backend's /api/prop/calculate, whose 30-minute cache
(_PROJ_CACHE in main.py) is keyed on exactly the fields both send, so a board
the bot priced is instant on the website and the reverse. NBA and NFL were the
gap: the bot computes them in its own container (board scans, /nbaprop,
/nflprop) and the website in the backend's, each fetching its own schedule,
injury report and logs, and neither kept the answer.

HOW. One store, in the backend process (it is a single uvicorn worker):
  - the backend's /api/nba/project and /api/nfl/project read it first and write
    what they compute;
  - the bot reads it before computing a /nbaprop or /nflprop and writes what it
    computes (GET/POST /api/projshare, service token);
  - every scheduled bot scan — the NBA 11:00 board, 15:00 rescan and 45-minute
    website refresh, and the NFL board and refresh — writes EVERY line it priced,
    so most website and command requests are answered without computing or
    fetching anything.

THE KEY is everything that changes the answer and nothing that does not:
sport | code fingerprint | player | prop | line | opponent | game date (ET).
  - The LINE is in the key, as in tennis: a moved line is a new key, so it
    re-prices; there is no invalidation logic to get wrong.
  - The CODE FINGERPRINT is a hash of the sport package's source. The bot and
    the backend deploy minutes apart; until both run identical code their keys
    differ and nothing crosses, so no old-model number is served by a new
    build or the reverse.
  - The book is NOT in the key: the projection does not depend on it.

FRESHNESS. Entries live SHARED_TTL seconds (50 minutes: the NBA website board
re-prices every 45, so a scan's rows bridge to the next scan). A failure is
never stored — the tennis cache's rule, for the same reason (a transient
refusal must not become sticky).

Rule 2: nothing here raises; a cache that fails costs a computation, never an
answer.
"""

import hashlib
import json
import logging
import math
import os
import time
import unicodedata

log = logging.getLogger("baseline.projshare")

API_BASE = os.getenv(
    "BASELINE_API_URL", "https://backend-production-84ab.up.railway.app").rstrip("/")
SHARED_TTL = int(os.getenv("PROJ_SHARED_TTL", "3000") or 3000)
SHARED_MAX = int(os.getenv("PROJ_SHARED_MAX", "3000") or 3000)
GET_TIMEOUT = 4
PUT_TIMEOUT = 25
PUT_CHUNK = 150
SPORTS = ("nba", "nfl")

_fp: dict = {}


def fingerprint(sport: str) -> str:
    """A hash of the sport package's .py source — equal in two processes only
    when they run the same code. '' when it cannot be read."""
    if sport in _fp:
        return _fp[sport]
    try:
        import importlib
        pkg = importlib.import_module(sport)
        d = os.path.dirname(os.path.abspath(pkg.__file__))
        h = hashlib.sha1()
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".py"):
                with open(os.path.join(d, fn), "rb") as f:
                    # Line endings normalised, so a checkout's CRLF cannot split
                    # the bot's container from the backend's.
                    h.update(fn.encode())
                    h.update(f.read().replace(b"\r\n", b"\n"))
        _fp[sport] = h.hexdigest()[:12]
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("projshare: no fingerprint for %s: %s", sport, exc)
        _fp[sport] = ""
    return _fp[sport]


def _norm(s) -> str:
    s = "".join(c for c in unicodedata.normalize("NFKD", str(s or ""))
                if not unicodedata.combining(c))
    return " ".join(s.lower().replace(".", "").replace("-", " ")
                    .replace("'", "").split())


def _et_date(tipoff) -> str:
    """The ET calendar date of a tip-off / kickoff, '' when unknown."""
    if not tipoff:
        return ""
    try:
        import datetime
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo("America/New_York")
        except Exception:  # noqa: BLE001
            tz = datetime.timezone(datetime.timedelta(hours=-5))
        dt = datetime.datetime.fromisoformat(str(tipoff).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(tz).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return ""


def key(sport: str, player: str, prop: str, line=None, opponent: str = "",
        tipoff=None) -> str:
    """The shared key. '' when the code fingerprint is unknown (never share)."""
    fp = fingerprint(sport)
    if not fp or not player or not prop:
        return ""
    ln = (f"{float(line):.1f}" if isinstance(line, (int, float))
          and not (isinstance(line, float) and math.isnan(line)) else "-")
    return "|".join((sport, fp, _norm(player), str(prop), ln,
                     str(opponent or "").strip().upper(), _et_date(tipoff)))


def key_for_game(sport: str, player: str, prop: str, line, game: dict) -> str:
    """The key for a projection priced against `game` (a board/_game_for dict)."""
    g = game or {}
    opp = g.get("opponent_team") or g.get("opponent") or ""
    tip = g.get("tipoff") or g.get("kickoff") or g.get("gameday") or ""
    return key(sport, player, prop, line, opp, tip)


def key_for_row(sport: str, r: dict) -> str:
    """The key for a board row (it carries its own opponent and tip-off)."""
    return key(sport, r.get("player"), r.get("prop"), r.get("line"),
               r.get("opponent") or r.get("opponent_team") or "",
               r.get("tipoff") or r.get("kickoff") or r.get("gameday") or "")


def _usable(payload) -> bool:
    """Never store a failure: no projection, an error, or a skipped row."""
    return (isinstance(payload, dict) and not payload.get("error")
            and not payload.get("skipped")
            and isinstance(payload.get("projection"), (int, float)))


def _plain(v, depth: int = 0):
    """JSON-safe copy: numpy scalars to Python numbers, NaN to None, anything
    else unknown to its string. Board rows carry pandas/numpy values."""
    if depth > 12:
        return None
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else v
    if isinstance(v, dict):
        return {str(k): _plain(x, depth + 1) for k, x in v.items()
                if not str(k).startswith("_")}
    if isinstance(v, (list, tuple)):
        return [_plain(x, depth + 1) for x in v]
    try:
        f = float(v)                     # numpy scalar
        if hasattr(v, "dtype") and str(getattr(v, "dtype", "")).startswith("int"):
            return int(f)
        return None if math.isnan(f) or math.isinf(f) else f
    except Exception:  # noqa: BLE001
        return str(v)


# ── THE STORE — lives in the backend process ────────────────────────────────
_STORE: dict = {}
_stats = {"hit": 0, "miss": 0, "put": 0}


def store_get(k: str):
    if not k:
        return None
    try:
        hit = _STORE.get(k)
        if hit and (time.time() - hit[0]) <= SHARED_TTL:
            _stats["hit"] += 1
            return hit[1]
        if hit:
            _STORE.pop(k, None)
        _stats["miss"] += 1
    except Exception:  # noqa: BLE001
        pass
    return None


def store_put(k: str, payload) -> bool:
    if not k or not _usable(payload):
        return False
    try:
        now = time.time()
        if len(_STORE) >= SHARED_MAX:
            for old in [x for x, (t, _) in _STORE.items() if now - t > SHARED_TTL]:
                _STORE.pop(old, None)
            if len(_STORE) >= SHARED_MAX:
                for old in sorted(_STORE, key=lambda x: _STORE[x][0])[:SHARED_MAX // 5]:
                    _STORE.pop(old, None)
        _STORE[k] = (now, _plain(payload))
        _stats["put"] += 1
        return True
    except Exception:  # noqa: BLE001
        return False


def stats() -> dict:
    return {"entries": len(_STORE), "ttl_s": SHARED_TTL, **_stats}


# ── THE CLIENT — the bot's side ─────────────────────────────────────────────
def _headers() -> dict:
    t = (os.getenv("BASELINE_SERVICE_TOKEN") or "").strip()
    return {"X-Service-Token": t, "Content-Type": "application/json"} if t else {}


def remote_get(k: str):
    """The backend's stored projection for `k`, or None. Never raises."""
    if not k or not _headers():
        return None
    try:
        import requests
        r = requests.get(f"{API_BASE}/api/projshare", params={"k": k},
                         headers=_headers(), timeout=GET_TIMEOUT)
        if r.status_code != 200:
            return None
        d = r.json() or {}
        return d.get("payload") if d.get("hit") else None
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.info("projshare GET failed: %s", str(exc)[:120])
        return None


def remote_put(items: list) -> int:
    """Store [(key, payload), ...] on the backend. Returns entries stored."""
    items = [(k, p) for k, p in (items or []) if k and _usable(p)]
    if not items or not _headers():
        return 0
    n = 0
    try:
        import requests
        for i in range(0, len(items), PUT_CHUNK):
            body = {"items": [{"k": k, "payload": _plain(p)}
                              for k, p in items[i:i + PUT_CHUNK]]}
            r = requests.post(f"{API_BASE}/api/projshare",
                              data=json.dumps(body), headers=_headers(),
                              timeout=PUT_TIMEOUT)
            if r.status_code == 200:
                n += int((r.json() or {}).get("stored") or 0)
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.info("projshare PUT failed: %s", str(exc)[:120])
    return n


def put_rows(sport: str, rows: list) -> int:
    """Every priced row of a scheduled scan, to the backend. Never raises."""
    try:
        items = [(key_for_row(sport, r), r) for r in (rows or []) if isinstance(r, dict)]
        n = remote_put(items)
        if n:
            log.info("projshare: %d %s projection(s) shared from a scan", n, sport)
        return n
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.info("projshare put_rows failed: %s", str(exc)[:120])
        return 0
