"""
ONE PrizePicks board fetch per process, for every sport (operator 2026-11-02,
FREEZE_LOG 82).

WHY. Tennis (discord-bot/pick_of_day.py), NBA (nba/lines.py) and NFL
(nfl/lines.py) each downloaded the same `projections?per_page=1000` on their
own timers. PrizePicks rate-limits an address after a handful of calls a
minute, so whenever two schedules met, every caller after the first got a 429
and priced nothing: the 2026-11-02 15:00 tennis poll (NBA and NFL refreshes at
14:59, then the NBA rescan and the tennis poll at 15:00:00), and 29 NBA board
runs since 10/26 ("no lines fetched — nothing to price").

WHAT IT DOES.
- A process-wide lock: concurrent callers wait for ONE request instead of each
  sending their own.
- A short cache (PP_BOARD_TTL, 180 s): a second sport scanning a minute later
  reads the same payload.
- A 429 (or a Cloudflare 1015 / a 5xx / a timeout) is retried with backoff
  (PP_BACKOFF, "30,60,120" seconds; a Retry-After header wins when larger).
- When every retry fails, the last good board is served if it is younger than
  PP_STALE_MAX (1800 s) — a run prices on a board minutes old rather than on
  nothing. Older than that, None: the caller's own "board unavailable" path.
PP_SHARED=0 restores the old per-caller fetch (no cache, no retry) exactly.
"""
from __future__ import annotations

import logging
import os
import threading
import time

log = logging.getLogger("baseline.prizepicks")

URL = "https://partner-api.prizepicks.com/projections?per_page=1000"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"),
    "Accept": "application/json",
}
SHARED = (os.getenv("PP_SHARED", "1") or "1").strip().lower() in ("1", "true", "yes", "on")
TTL = float(os.getenv("PP_BOARD_TTL", "180") or 180)
STALE_MAX = float(os.getenv("PP_STALE_MAX", "1800") or 1800)
BACKOFF = [float(x) for x in (os.getenv("PP_BACKOFF", "30,60,120") or "30,60,120").split(",")
           if x.strip()]
TIMEOUT = float(os.getenv("PP_TIMEOUT", "40") or 40)

_lock = threading.Lock()
_state = {"data": None, "at": 0.0, "fetches": 0, "refused": 0, "stale_served": 0,
          "last_status": None, "last_error": None}


def _once(timeout: float):
    """One GET -> (data, status, retry_after). Never raises."""
    import requests
    try:
        r = requests.get(URL, headers=HEADERS, timeout=timeout)
        ra = r.headers.get("Retry-After")
        try:
            ra = float(ra) if ra is not None else None
        except ValueError:
            ra = None
        if r.status_code == 200:
            return r.json() or {}, 200, None
        return None, r.status_code, ra
    except Exception as exc:  # noqa: BLE001
        _state["last_error"] = str(exc)[:160]
        return None, 0, None


def board(caller: str = "", max_age: float = None):
    """The PrizePicks board JSON ({data, included}) or None. Thread-safe."""
    if not SHARED:
        data, status, _ = _once(TIMEOUT)
        _state["last_status"] = status
        if data is None:
            log.warning("PrizePicks board fetch failed (%s): HTTP %s", caller or "?", status)
        return data
    ttl = TTL if max_age is None else float(max_age)
    with _lock:
        if _state["data"] is not None and (time.time() - _state["at"]) < ttl:
            return _state["data"]
        waits = [0.0] + BACKOFF
        for i, wait in enumerate(waits):
            if wait:
                time.sleep(wait)
            data, status, retry_after = _once(TIMEOUT)
            _state["last_status"] = status
            if data is not None:
                _state.update(data=data, at=time.time())
                _state["fetches"] += 1
                if i:
                    log.warning("PrizePicks board: fetched on retry %d for %s", i, caller or "?")
                return data
            if status in (429, 403) or status == 0 or status >= 500:
                _state["refused"] += 1
                nxt = waits[i + 1] if i + 1 < len(waits) else None
                if retry_after and nxt is not None and retry_after > nxt:
                    waits[i + 1] = min(retry_after, 300.0)
                log.warning("PrizePicks board: HTTP %s for %s (attempt %d/%d)%s", status,
                            caller or "?", i + 1, len(waits),
                            f" — retrying in {waits[i + 1]:.0f}s" if nxt is not None else "")
                continue
            break                            # a 4xx other than 429/403 will not improve
        if _state["data"] is not None and (time.time() - _state["at"]) < STALE_MAX:
            _state["stale_served"] += 1
            log.warning("PrizePicks board: every retry refused for %s — serving the "
                        "board fetched %.0fs ago", caller or "?", time.time() - _state["at"])
            return _state["data"]
        log.error("PrizePicks board: unavailable for %s (last HTTP %s) and no board "
                  "younger than %.0fs to fall back on", caller or "?",
                  _state["last_status"], STALE_MAX)
        return None


# ── one league on its own (FREEZE_LOG 106) ─────────────────────────────────────
# The full board leaves some leagues out: on 2026-11-24 /leagues listed CS2
# (265) with 80 projections and the full board carried none of them, while
# `projections?league_id=265` returned all 80. The books layer asks for such a
# league by id. Same lock as board() (one PrizePicks request at a time), its own
# cache per league, ONE attempt with a short timeout (no backoff sleeps while
# holding the lock the tennis poll waits on), the last good copy when it fails.
LEAGUE_URL = "https://partner-api.prizepicks.com/projections?league_id={}&per_page=1000"
LEAGUE_TTL = float(os.getenv("PP_LEAGUE_TTL", "300") or 300)
LEAGUE_TIMEOUT = float(os.getenv("PP_LEAGUE_TIMEOUT", "15") or 15)
_leagues = {}        # league id -> {"data", "at"}
_league_stats = {"fetches": 0, "refused": 0, "stale_served": 0, "last_status": None}


def league_board(league_id, caller: str = "", max_age: float = None):
    """One league's projections ({data, included}) or None. Thread-safe."""
    import requests
    lid = str(league_id)
    ttl = LEAGUE_TTL if max_age is None else float(max_age)
    with _lock:
        cur = _leagues.get(lid)
        if cur and (time.time() - cur["at"]) < ttl:
            return cur["data"]
        try:
            r = requests.get(LEAGUE_URL.format(lid), headers=HEADERS, timeout=LEAGUE_TIMEOUT)
            status_code = r.status_code
            data = (r.json() or {}) if status_code == 200 else None
        except Exception as exc:  # noqa: BLE001
            status_code, data = 0, None
            _state["last_error"] = str(exc)[:160]
        _league_stats["last_status"] = status_code
        if data is not None:
            _leagues[lid] = {"data": data, "at": time.time()}
            _league_stats["fetches"] += 1
            return data
        _league_stats["refused"] += 1
        log.warning("PrizePicks league %s: HTTP %s for %s", lid, status_code, caller or "?")
        if cur and (time.time() - cur["at"]) < STALE_MAX:
            _league_stats["stale_served"] += 1
            return cur["data"]
        return None


def status() -> dict:
    return {"shared": SHARED, "ttl": TTL, "stale_max": STALE_MAX, "backoff": BACKOFF,
            "age_s": (round(time.time() - _state["at"], 1) if _state["at"] else None),
            **{k: v for k, v in _state.items() if k not in ("data", "at")},
            "leagues": {lid: round(time.time() - v["at"], 1) for lid, v in _leagues.items()},
            "league_stats": dict(_league_stats)}
