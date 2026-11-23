"""
Sleeper Picks lines and payouts (FREEZE_LOG 104).

SOURCE. Open endpoints, plain requests (probed 11/23):

    api.sleeper.app/lines/available?dynamic=true&include_preseason=true&eg=15.control
        every sport's lines in one payload (kept CACHE_TTL seconds)
    api.sleeper.app/players/{sport}
        the player dictionary for a sport (kept PLAYERS_TTL = 12 h)

A line: subject_id (the player), sport, wager_type, options[] {outcome
over/under, outcome_value (the line), payout_multiplier, subject_team}, and
recent_performance {values: [{date, opponent, value}]} — the book's own last
games/maps for that stat. Prices: the multiplier is the per-leg decimal
payout, so american_from_decimal turns it into an American price. All lines
are line_type "normal" (Sleeper's main line) -> kind "main".

recent_performance stays out of Offer; recent(sport, market) exposes it for
the hit-rate work.

Esports names: Sleeper's CS players carry the real name in first/last_name
and the handle in `username` ("Slash"); DFS books list handles, so esports
use the handle.
"""
from __future__ import annotations

import threading
import time

from .http import get_json
from .schema import Offer, american_from_decimal, player_key

NAME = "sleeper"
LABEL = "Sleeper"
KIND = "dfs"
SPORTS = ("nba", "nfl", "nhl", "cbb", "cfb", "wnba", "cs2", "lol", "dota2", "val")

LINES_URL = "https://api.sleeper.app/lines/available"
LINES_PARAMS = {"dynamic": "true", "include_preseason": "true", "eg": "15.control"}
PLAYERS_URL = "https://api.sleeper.app/players/{sport}"
CACHE_TTL = 120.0
PLAYERS_TTL = 12 * 3600.0

# our sport -> Sleeper's sport key
_SLEEPER_SPORT = {"nba": "nba", "nfl": "nfl", "nhl": "nhl", "cbb": "cbb", "cfb": "cfb",
                  "wnba": "wnba", "cs2": "cs", "lol": "lol", "dota2": "dota", "val": "val"}
_ESPORTS = ("cs2", "lol", "dota2", "val")
_BASKETBALL = {"points": "points", "rebounds": "rebounds", "assists": "assists",
               "threes_made": "threes", "pts_reb_ast": "pts_reb_ast",
               "points_and_rebounds": "pts_reb", "points_and_assists": "pts_ast",
               "rebounds_and_assists": "reb_ast", "steals": "steals", "blocks": "blocks",
               "blocks_and_steals": "stl_blk", "turnovers": "turnovers",
               "fantasy_points": "fantasy", "double_double": "double_double",
               "first_qtr_points": "first_q_points"}
_FOOTBALL = {"passing_yards": "pass_yds", "passing_touchdowns": "pass_tds",
             "passing_attempts": "pass_att", "pass_completions": "pass_cmp",
             "interceptions": "ints", "rushing_yards": "rush_yds",
             "rushing_attempts": "rush_att", "receiving_yards": "rec_yds",
             "receptions": "receptions", "rushing_and_receiving_yards": "rush_rec_yds",
             "passing_and_rushing_yards": "pass_rush_yds", "anytime_touchdowns": "anytime_td",
             "longest_reception": "longest_rec", "longest_rush": "longest_rush",
             "kicking_points": "kicking_pts", "tackles_and_assists": "tackles_ast",
             "sacks": "sacks", "fantasy_points": "fantasy"}
_HOCKEY = {"points": "hockey_points", "assists": "hockey_assists", "shots": "shots",
           "goals": "goals", "saves": "saves", "hits": "hits", "blocked_shots": "blocked_shots"}
_ESPORT_STATS = {"kills_map_1": "kills_m1", "kills_maps_1_2": "kills_m12",
                 "kills_maps_1_2_3": "kills_m123", "headshots_map_1": "hs_m1",
                 "headshots_maps_1_2": "hs_m12", "assists_maps_1_2": "assists_m12",
                 "deaths_maps_1_2": "deaths_m12", "fantasy_points_maps_1_2": "fantasy_m12"}
_STATS = {"nba": _BASKETBALL, "cbb": _BASKETBALL, "wnba": _BASKETBALL, "nfl": _FOOTBALL,
          "cfb": _FOOTBALL, "nhl": _HOCKEY, "cs2": _ESPORT_STATS, "lol": _ESPORT_STATS,
          "dota2": _ESPORT_STATS, "val": _ESPORT_STATS}

stats = {"unmapped": 0, "no_name": 0}
_lock = threading.Lock()
_lines = {"at": 0.0, "data": None}
_players = {}          # sleeper sport -> {"at": t, "data": {...}}


def lines() -> list:
    """Every sport's lines, cached CACHE_TTL seconds."""
    with _lock:
        if _lines["data"] is not None and time.time() - _lines["at"] < CACHE_TTL:
            return _lines["data"]
        js = get_json(LINES_URL, params=LINES_PARAMS)
        _lines.update(at=time.time(), data=js if isinstance(js, list) else [])
        return _lines["data"]


def players(sport: str) -> dict:
    """Sleeper's player dictionary for our `sport`, cached PLAYERS_TTL."""
    ss = _SLEEPER_SPORT.get(sport)
    if not ss:
        return {}
    with _lock:
        ent = _players.get(ss)
        if ent and time.time() - ent["at"] < PLAYERS_TTL:
            return ent["data"]
    js = get_json(PLAYERS_URL.format(sport=ss))
    data = js if isinstance(js, dict) else {}
    with _lock:
        _players[ss] = {"at": time.time(), "data": data}
    return data


def _name(sport: str, p: dict) -> str:
    if not p:
        return ""
    if sport in _ESPORTS:
        h = p.get("username") or (p.get("metadata") or {}).get("username")
        if h:
            return str(h).strip()
    return f"{p.get('first_name') or ''} {p.get('last_name') or ''}".strip()


def parse(all_lines: list, sport: str, people: dict, now: float = None) -> list:
    """Sleeper lines + the sport's player dictionary -> Offers. Pure."""
    now = time.time() if now is None else now
    ss = _SLEEPER_SPORT.get(sport)
    stat_map = _STATS.get(sport, {})
    out = []
    for ln in all_lines or []:
        if ln.get("sport") != ss or (ln.get("status") or "active") != "active":
            continue
        if (ln.get("game_status") or "pre_game") != "pre_game" or ln.get("subject_type") != "player":
            continue
        market = stat_map.get(ln.get("wager_type"))
        if not market:
            stats["unmapped"] += 1
            continue
        name = _name(sport, people.get(str(ln.get("subject_id"))) or {})
        if not name:
            stats["no_name"] += 1
            continue
        over = under = line = None
        team = None
        for o in ln.get("options") or []:
            if (o.get("status") or "active") != "active":
                continue
            price = american_from_decimal(o.get("payout_multiplier"))
            if o.get("outcome") == "over":
                over = price
            elif o.get("outcome") == "under":
                under = price
            if o.get("outcome_value") is not None:
                line = o.get("outcome_value")
            team = team or o.get("subject_team")
        if line is None or (over is None and under is None):
            continue
        out.append(Offer(book=NAME, sport=sport, market=market, player=name, line=line,
                         over=over, under=under, kind="main", team=team,
                         event_id=str(ln.get("game_id") or "") or None,
                         book_market=ln.get("market_type"), fetched_at=now))
    return [o for o in out if o.ok()]


def fetch(sport: str) -> list:
    if sport not in SPORTS:
        return []
    all_lines = lines()
    ss = _SLEEPER_SPORT.get(sport)
    stat_map = _STATS.get(sport, {})
    if not any(ln.get("sport") == ss and ln.get("wager_type") in stat_map for ln in all_lines):
        return []                            # nothing mappable: skip the player dictionary call
    return parse(all_lines, sport, players(sport))


def recent(sport: str, market: str = None, all_lines: list = None, people: dict = None) -> dict:
    """Sleeper's own recent results per line, oldest first.

    market given -> {player_key: [value, ...]} for that market;
    market None  -> {player_key: {market: [value, ...]}} for every market.
    For hit rates (L5/L10). Values are what Sleeper grades: per game, or per map
    for esports map props."""
    all_lines = lines() if all_lines is None else all_lines
    people = players(sport) if people is None else people
    ss = _SLEEPER_SPORT.get(sport)
    stat_map = _STATS.get(sport, {})
    out = {}
    for ln in all_lines or []:
        if ln.get("sport") != ss:
            continue
        mk = stat_map.get(ln.get("wager_type"))
        if not mk or (market and mk != market):
            continue
        name = _name(sport, people.get(str(ln.get("subject_id"))) or {})
        vals = [v.get("value") for v in sorted(((ln.get("recent_performance") or {}).get("values") or []),
                                               key=lambda v: v.get("date") or "")
                if isinstance(v.get("value"), (int, float))]
        if not name or not vals:
            continue
        k = player_key(name)
        if market:
            out[k] = vals
        else:
            out.setdefault(k, {})[mk] = vals
    return out
