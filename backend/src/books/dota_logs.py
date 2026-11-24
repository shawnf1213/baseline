"""
Dota 2 series logs for the revamp's hit windows (FREEZE_LOG 104) — OpenDota's
free public API, read-only, no key:

  /proPlayers                          every pro's account_id, name, team (cached 24 h)
  /players/{account_id}/matches        the player's games, newest first

A book's Dota line is per SERIES ("Kills on Maps 1+2"). OpenDota's player
list carries no series id, so a series is read the way it is played: the
player's tournament games (lobby_type 1, Captains Mode) back to back, each
starting within SERIES_GAP of the last. Map 1 + Map 2 = the first two games of
a series; a series of one game has no maps-1+2 value and is left out.

Never raises: an unknown player or an outage returns [].
"""
from __future__ import annotations

import datetime as _dt
import logging
import threading
import time

from .http import Blocked, Unavailable, get_json
from .schema import player_key

log = logging.getLogger("baseline.books.dota_logs")

PRO_URL = "https://api.opendota.com/api/proPlayers"
MATCHES_URL = ("https://api.opendota.com/api/players/{pid}/matches?limit=90"
               "&project=kills&project=deaths&project=assists&project=start_time"
               "&project=lobby_type&project=game_mode")
PRO_TTL = 24 * 3600
LOG_TTL = 3 * 3600
SERIES_GAP = 2.5 * 3600          # seconds between two games' starts in one series
MARKET_STAT = {"kills_m12": "kills", "assists_m12": "assists", "deaths_m12": "deaths"}

_lock = threading.Lock()
_pros = {"at": 0.0, "by": {}}
_logs: dict = {}


def _pro_index() -> dict:
    with _lock:
        if _pros["by"] and time.time() - _pros["at"] < PRO_TTL:
            return _pros["by"]
    try:
        rows = get_json(PRO_URL, timeout=40, min_interval=1.1) or []
    except (Blocked, Unavailable) as exc:
        log.info("opendota proPlayers failed: %s", exc)
        return _pros["by"]
    by = {}
    for p in rows:
        k = player_key(p.get("name") or "")
        if k:
            by.setdefault(k, []).append(p)
    with _lock:
        _pros.update(at=time.time(), by=by)
    return by


def account_id(name: str, team: str = None):
    cands = _pro_index().get(player_key(name)) or []
    if team and len(cands) > 1:
        t = player_key(team)
        same = [c for c in cands if t and t in (player_key(c.get("team_name") or "") + " " + player_key(c.get("team_tag") or ""))]
        cands = same or cands
    if len(cands) > 1:
        recent = sorted(cands, key=lambda c: c.get("last_match_time") or "", reverse=True)
        cands = recent[:1]
    return cands[0].get("account_id") if cands else None


def _matches(pid) -> list:
    with _lock:
        hit = _logs.get(pid)
    if hit and time.time() - hit[0] < LOG_TTL:
        return hit[1]
    try:
        rows = get_json(MATCHES_URL.format(pid=pid), timeout=40, min_interval=1.1) or []
    except (Blocked, Unavailable) as exc:
        log.info("opendota matches failed for %s: %s", pid, exc)
        return []
    with _lock:
        _logs[pid] = (time.time(), rows)
    return rows


def series(pid) -> list:
    """The player's tournament series, newest first: [[game, game, ...], ...],
    each series's games oldest first."""
    games = [m for m in _matches(pid) if m.get("lobby_type") == 1 and m.get("game_mode") == 2
             and isinstance(m.get("start_time"), int)]
    games.sort(key=lambda m: m["start_time"])
    out, cur = [], []
    for g in games:
        if cur and g["start_time"] - cur[-1]["start_time"] > SERIES_GAP:
            out.append(cur)
            cur = []
        cur.append(g)
    if cur:
        out.append(cur)
    out.reverse()
    return out


def games(name: str, market: str, team: str = None) -> list:
    """[{date, label, value}] newest first: maps 1+2 of each series."""
    stat = MARKET_STAT.get(market)
    if not stat:
        return []
    pid = account_id(name, team)
    if not pid:
        return []
    out = []
    for s in series(pid):
        if len(s) < 2 or not all(isinstance(g.get(stat), int) for g in s[:2]):
            continue
        d = _dt.datetime.fromtimestamp(s[0]["start_time"], _dt.timezone.utc)
        out.append({"date": d.strftime("%Y-%m-%d"), "label": f"{d.month}/{d.day}",
                    "value": s[0][stat] + s[1][stat], "games": len(s)})
    return out
