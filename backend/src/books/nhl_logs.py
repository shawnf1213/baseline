"""
NHL game logs for the revamp's hit windows (FREEZE_LOG 104) — the NHL's own
public API, read-only, no key:

  search   search.d3.nhle.com/api/v1/search/player?q=NAME   -> playerId
  log      api-web.nhle.com/v1/player/{id}/game-log/{season}/2 (regular season)

A skater's log carries goals, assists, points, shots and the opponent; a
goalie's carries shots and goals against (saves = the difference). Blocked
shots and hits are not in it, so those props get no windows rather than a
guess. Logs are cached 6 hours in-process and in the shared cache table.
Never raises: an unknown player or an outage returns [].
"""
from __future__ import annotations

import datetime as _dt
import logging
import threading
import time
from urllib.parse import quote

from .http import Unavailable, Blocked, get_json
from .schema import player_key

log = logging.getLogger("baseline.books.nhl_logs")

SEARCH = "https://search.d3.nhle.com/api/v1/search/player?culture=en-us&limit=8&q={q}"
LOG = "https://api-web.nhle.com/v1/player/{pid}/game-log/{season}/2"
LOG_TTL = 6 * 3600
ID_TTL = 7 * 86400

_lock = threading.Lock()
_ids: dict = {}
_logs: dict = {}

MARKET_FIELD = {"shots": "shots", "goals": "goals", "hockey_points": "points",
                "hockey_assists": "assists"}


def season_now(today: _dt.date = None) -> str:
    """'20262027' from October; the previous pair before it."""
    d = today or _dt.date.today()
    y = d.year if d.month >= 9 else d.year - 1
    return f"{y}{y + 1}"


def _cache_get(key):
    try:
        from src import database
        return database.cache_get(key)
    except Exception:  # noqa: BLE001
        return None


def _cache_set(key, value, ttl):
    try:
        from src import database
        database.cache_set(key, value, ttl_seconds=int(ttl))
    except Exception:  # noqa: BLE001
        pass


def player_id(name: str, team: str = None):
    k = player_key(name)
    if not k:
        return None
    with _lock:
        hit = _ids.get(k)
    if hit and time.time() - hit[0] < ID_TTL:
        return hit[1]
    cached = _cache_get(f"nhl:id:{k}")
    if isinstance(cached, dict) and "id" in cached:
        with _lock:
            _ids[k] = (time.time(), cached["id"])
        return cached["id"]
    pid = None
    try:
        js = get_json(SEARCH.format(q=quote(name)), min_interval=0.25) or []
        exact = [p for p in js if player_key(p.get("name")) == k]
        if team:
            t = str(team).upper()
            by_team = [p for p in exact if (p.get("teamAbbrev") or p.get("lastTeamAbbrev") or "").upper() == t]
            exact = by_team or exact
        active = [p for p in exact if p.get("active")]
        pick = (active or exact)
        if len(pick) == 1 or (pick and team):
            pid = str(pick[0].get("playerId"))
    except (Blocked, Unavailable) as exc:
        log.info("nhl search failed for %s: %s", name, exc)
        return None
    with _lock:
        _ids[k] = (time.time(), pid)
    _cache_set(f"nhl:id:{k}", {"id": pid}, ID_TTL)
    return pid


def _log(pid: str, season: str) -> list:
    key = (pid, season)
    with _lock:
        hit = _logs.get(key)
    if hit and time.time() - hit[0] < LOG_TTL:
        return hit[1]
    cached = _cache_get(f"nhl:log:{pid}:{season}")
    if isinstance(cached, list):
        with _lock:
            _logs[key] = (time.time(), cached)
        return cached
    try:
        js = get_json(LOG.format(pid=pid, season=season), min_interval=0.25) or {}
        rows = js.get("gameLog") or []
    except (Blocked, Unavailable) as exc:
        log.info("nhl log failed for %s %s: %s", pid, season, exc)
        return []
    slim = [{"date": r.get("gameDate"), "opponent": r.get("opponentAbbrev"),
             "opponent_name": (r.get("opponentCommonName") or {}).get("default"),
             "home": r.get("homeRoadFlag") == "H", "goals": r.get("goals"), "assists": r.get("assists"),
             "points": r.get("points"), "shots": r.get("shots"),
             "shotsAgainst": r.get("shotsAgainst"), "goalsAgainst": r.get("goalsAgainst"),
             "season": season} for r in rows]
    with _lock:
        _logs[key] = (time.time(), slim)
    _cache_set(f"nhl:log:{pid}:{season}", slim, LOG_TTL)
    return slim


def games(name: str, market: str, team: str = None) -> list:
    """[{date, label, opponent, home, value, season}] newest first, this season
    then last. [] when the market is not in the log or the player is unknown."""
    if market != "saves" and market not in MARKET_FIELD:
        return []
    pid = player_id(name, team)
    if not pid:
        return []
    cur = season_now()
    prev = f"{int(cur[:4]) - 1}{int(cur[:4])}"
    out = []
    for season in (cur, prev):
        for r in _log(pid, season):
            if market == "saves":
                sa, ga = r.get("shotsAgainst"), r.get("goalsAgainst")
                v = (sa - ga) if isinstance(sa, int) and isinstance(ga, int) else None
            else:
                v = r.get(MARKET_FIELD[market])
            if not isinstance(v, (int, float)):
                continue
            d = r.get("date") or ""
            out.append({"date": d, "label": f"{int(d[5:7])}/{int(d[8:10])}" if len(d) >= 10 else d,
                        "opponent": r.get("opponent"), "opponent_name": r.get("opponent_name"),
                        "home": r.get("home"), "value": v, "season": season})
        if len(out) >= 20 and season == cur:
            break
    out.sort(key=lambda g: g["date"], reverse=True)
    return out
