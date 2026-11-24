"""
OpenDota client for Dota 2 — read-only, paced, budgeted, never raises.

PROBED 2026-11-24. Base https://api.opendota.com/api, public, no key.

RATE LIMITS (free tier, read from the response headers 11/24):
    X-Rate-Limit-Remaining-Minute   60 per minute
    X-Rate-Limit-Remaining-Day      3,000 per day
The limit is per calling IP, and the Board's hit windows already spend from it
(src/books/dota_logs.py: /proPlayers daily + /players/{id}/matches per Board
player). So this client
  - goes through src.books.http.get_json with the SAME per-host pacing
    (min_interval 1.1 s): dota_logs and this package together stay under
    ~55 calls a minute in one process;
  - keeps its own daily budget (DOTA2_OPENDOTA_DAILY_CAP, default 600 calls
    per UTC day) and stops for the day when it is spent, so a backfill can
    never starve the Board. The deep backfill costs ~80 calls; a refresh 3-6.

WHAT ANSWERS, AND HOW IT IS USED
  /explorer?sql=SELECT ...         read-only SQL over OpenDota's pro-match
        database. One call returns thousands of rows: the efficient path.
        A QUERY TIMES OUT AT ~15 s ("Query read timeout"): `player_matches` is
        huge and has no time index, so a join filtered on matches.start_time
        times out even over 40 days. Player rows are therefore read by an
        explicit match_id list (the primary key): 300 games -> 3,000 rows in
        0.5 s. `matches` (pro games only) is small: a month of games by
        start_time answers in about a second.
        Tables used: matches (one row per GAME — OpenDota's "match" is one
        map), player_matches, leagues (tier: premium / professional /
        excluded / amateur), teams, notable_players (pro names).
  /proMatches?less_than_match_id=  the newest 100 pro games (fallback list)
  /matches/{match_id}              one game with its ten players (fallback
        detail; lane_role is null until OpenDota parses the replay)

SERIES. A game carries series_id and series_type (0 = BO1, 1 = BO3,
2 = BO5, 3 = BO2). The game number inside a series is the order of the
stored games' start times (store.rebuild_series).
"""
from __future__ import annotations

import datetime as _dt
import logging
import os
import threading
from urllib.parse import quote

log = logging.getLogger("baseline.esports.dota2.client")

BASE = "https://api.opendota.com/api"
PACE = float(os.getenv("DOTA2_OPENDOTA_PACE", "1.1") or 1.1)        # same as src/books/dota_logs.py
TIMEOUT = float(os.getenv("DOTA2_OPENDOTA_TIMEOUT", "60") or 60)
DAILY_CAP = int(os.getenv("DOTA2_OPENDOTA_DAILY_CAP", "600") or 600)
TIERS = ("premium", "professional", "excluded")                     # OpenDota leagues.tier values kept
PLAYER_CHUNK = 250                                                   # games per player_matches query

# what this process has spent
COUNTERS = {"requests": 0, "ok": 0, "failed": 0, "budget_refused": 0}
_budget = {"day": None, "used": 0}
_lock = threading.Lock()

GAME_COLS = ("match_id", "series_id", "series_type", "start_time", "duration", "radiant_win",
             "radiant_team_id", "dire_team_id", "radiant_score", "dire_score", "leagueid", "lobby_type",
             "game_mode")
PLAYER_COLS = ("match_id", "account_id", "player_slot", "hero_id", "kills", "deaths", "assists",
               "gold_per_min", "xp_per_min", "net_worth", "last_hits", "lane", "lane_role", "is_roaming")


# ── transport ────────────────────────────────────────────────────────────────
def _spend() -> bool:
    """One call from today's budget; False when it is spent."""
    day = _dt.datetime.now(_dt.timezone.utc).date().isoformat()
    with _lock:
        if _budget["day"] != day:
            _budget.update(day=day, used=0)
        if _budget["used"] >= DAILY_CAP:
            COUNTERS["budget_refused"] += 1
            return False
        _budget["used"] += 1
        return True


def budget_left() -> int:
    day = _dt.datetime.now(_dt.timezone.utc).date().isoformat()
    with _lock:
        return DAILY_CAP if _budget["day"] != day else max(0, DAILY_CAP - _budget["used"])


def _get(path: str, timeout: float = None):
    """GET BASE+path -> JSON, or None. Never raises (rule 2)."""
    if not _spend():
        log.info("opendota daily budget spent (%s); not calling %s", DAILY_CAP, path[:60])
        return None
    from src.books.http import Blocked, Unavailable, get_json
    COUNTERS["requests"] += 1
    try:
        js = get_json(BASE + path, timeout=timeout or TIMEOUT, min_interval=PACE)
        COUNTERS["ok"] += 1
        return js
    except Blocked as exc:
        COUNTERS["failed"] += 1
        log.warning("opendota BLOCKED (not pursued): %s", exc)
    except Unavailable as exc:
        COUNTERS["failed"] += 1
        log.info("opendota unavailable: %s", exc)
    except Exception as exc:  # noqa: BLE001 — rule 2
        COUNTERS["failed"] += 1
        log.warning("opendota error on %s: %s", path[:80], str(exc)[:160])
    return None


def explorer(sql: str):
    """Rows of a read-only explorer query, or None (error, timeout, budget)."""
    js = _get("/explorer?sql=" + quote(" ".join(sql.split())))
    if not isinstance(js, dict):
        return None
    if js.get("err"):
        log.info("opendota explorer error: %s", str(js.get("err"))[:160])
        return None
    rows = js.get("rows")
    return rows if isinstance(rows, list) else None


# ── parsers (pure; tested on saved payloads) ─────────────────────────────────
def _i(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def iso(ts) -> str:
    """Epoch seconds -> ISO-8601 UTC ('2026-11-24T18:03:08Z')."""
    t = _i(ts)
    if t is None:
        return None
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def epoch(iso_str: str) -> int:
    return int(_dt.datetime.fromisoformat(str(iso_str).replace("Z", "+00:00")).timestamp())


def is_radiant(player_slot) -> bool:
    """Slots 0-4 are Radiant, 128-132 Dire."""
    s = _i(player_slot)
    return s is not None and s < 128


def parse_game(raw: dict) -> dict:
    """One explorer `matches` row (or a /proMatches / detail payload) -> the
    columns the store keeps. OpenDota's "match" is one GAME (one map)."""
    raw = raw or {}
    lg = raw.get("league") if isinstance(raw.get("league"), dict) else {}
    out = {
        "id": _i(raw.get("match_id")), "series_id": _i(raw.get("series_id")) or None,
        "series_type": _i(raw.get("series_type")), "start_time": _i(raw.get("start_time")),
        "start": iso(raw.get("start_time")), "duration": _i(raw.get("duration")),
        "radiant_win": None if raw.get("radiant_win") is None else (1 if raw.get("radiant_win") else 0),
        "radiant_team_id": _i(raw.get("radiant_team_id")) or None,
        "dire_team_id": _i(raw.get("dire_team_id")) or None,
        "radiant_score": _i(raw.get("radiant_score")), "dire_score": _i(raw.get("dire_score")),
        "leagueid": _i(raw.get("leagueid")) or _i(lg.get("leagueid")),
        "tier": raw.get("tier") or lg.get("tier"),
        "league_name": raw.get("league_name") or lg.get("name"),
    }
    return out


def parse_player(raw: dict) -> dict:
    """One explorer `player_matches` row (or a detail payload's player)."""
    raw = raw or {}
    acct = _i(raw.get("account_id"))
    if acct in (None, 0, 4294967295):                  # anonymous
        acct = None
    return {
        "match_id": _i(raw.get("match_id")), "account_id": acct, "player_slot": _i(raw.get("player_slot")),
        "is_radiant": 1 if is_radiant(raw.get("player_slot")) else 0, "hero_id": _i(raw.get("hero_id")),
        "kills": _i(raw.get("kills")), "deaths": _i(raw.get("deaths")), "assists": _i(raw.get("assists")),
        "gpm": _i(raw.get("gold_per_min")), "xpm": _i(raw.get("xp_per_min")),
        "net_worth": _i(raw.get("net_worth")), "last_hits": _i(raw.get("last_hits")),
        "lane": _i(raw.get("lane")), "lane_role": _i(raw.get("lane_role")),
        "is_roaming": None if raw.get("is_roaming") is None else (1 if raw.get("is_roaming") else 0),
        "name": raw.get("name"),
    }


def parse_detail(raw: dict) -> dict:
    """/matches/{id} -> {game, players, teams}."""
    raw = raw or {}
    g = parse_game(raw)
    players = []
    for p in raw.get("players") or []:
        r = parse_player(p)
        r["match_id"] = r["match_id"] or g["id"]
        players.append(r)
    teams = []
    for k in ("radiant_team", "dire_team"):
        t = raw.get(k) if isinstance(raw.get(k), dict) else None
        if t and _i(t.get("team_id")):
            teams.append({"id": _i(t.get("team_id")), "name": t.get("name"), "tag": t.get("tag")})
    return {"game": g, "players": players, "teams": teams}


# ── fetches ──────────────────────────────────────────────────────────────────
def games_between(t0: int, t1: int, tiers=TIERS) -> list:
    """Every pro game started in [t0, t1) (epoch seconds), with its league's
    name and tier. One explorer call (a month is ~2,500 rows, ~1 s)."""
    tl = ",".join("'%s'" % t.replace("'", "") for t in tiers)
    rows = explorer(f"""
        select m.match_id, m.series_id, m.series_type, m.start_time, m.duration, m.radiant_win,
               m.radiant_team_id, m.dire_team_id, m.radiant_score, m.dire_score, m.leagueid,
               l.tier, l.name league_name
        from matches m join leagues l using(leagueid)
        where m.start_time >= {int(t0)} and m.start_time < {int(t1)} and l.tier in ({tl})
        order by m.start_time""")
    if rows is None:
        return None
    return [parse_game(r) for r in rows]


def player_rows(match_ids) -> list:
    """player_matches rows for these games (by primary key: fast). None on failure."""
    ids = sorted({int(m) for m in match_ids if m})
    if not ids:
        return []
    cols = ", ".join(f"pm.{c}" for c in PLAYER_COLS)
    rows = explorer(f"select {cols} from player_matches pm where pm.match_id in ({','.join(str(i) for i in ids)})")
    if rows is None:
        return None
    return [parse_player(r) for r in rows]


def notable_players() -> list:
    """OpenDota's pro list (the names books print). ~5,800 rows, one call."""
    rows = explorer("select account_id, name, team_id, team_name, team_tag, fantasy_role, is_pro from notable_players")
    if rows is None:
        return None
    out = []
    for r in rows:
        a = _i(r.get("account_id"))
        if not a:
            continue
        out.append({"id": a, "name": r.get("name"), "team_id": _i(r.get("team_id")) or None,
                    "team_name": r.get("team_name"), "team_tag": r.get("team_tag"),
                    "fantasy_role": _i(r.get("fantasy_role")), "is_pro": 1 if r.get("is_pro") else 0})
    return out


def teams(team_ids) -> list:
    ids = sorted({int(t) for t in team_ids if t})
    if not ids:
        return []
    rows = explorer(f"select team_id, name, tag from teams where team_id in ({','.join(str(i) for i in ids)})")
    if rows is None:
        return None
    return [{"id": _i(r.get("team_id")), "name": r.get("name"), "tag": r.get("tag")} for r in rows if _i(r.get("team_id"))]


def pro_matches(less_than_match_id: int = None) -> list:
    """The newest 100 pro games (fallback list when the explorer is down)."""
    path = "/proMatches" + (f"?less_than_match_id={int(less_than_match_id)}" if less_than_match_id else "")
    js = _get(path)
    return [parse_game(r) for r in js] if isinstance(js, list) else None


def match_detail(match_id) -> dict:
    js = _get(f"/matches/{int(match_id)}")
    return parse_detail(js) if isinstance(js, dict) and js.get("match_id") else None
