"""
PrizePicks lines (FREEZE_LOG 104) — a pick'em app: a line, no price.

SOURCE. core.prizepicks.board(), the ONE shared board fetch every sport uses
(FREEZE_LOG 82: separate fetches 429'd each other). This adapter never
requests PrizePicks itself; it reads the shared, cached payload.

A projection: attributes.line_score (the line), stat_type, odds_type
("standard", "goblin" = an easier line paying less, "demon" = harder paying
more), start_time (with an offset), description (the opponent);
relationships -> new_player (display_name, team, combo), league, game.
`kind` is the odds_type and both prices are None: PrizePicks prices a slip,
not a leg.

Leagues map to sports by exact name; quarter/half/period boards (NBA1Q,
NFL1H, NHL1P) and combo players ("Points (Combo)") are skipped.

ESPORTS LEAGUES BY ID (FREEZE_LOG 106). The full board leaves CS2 out (11/24:
/leagues listed 80 CS2 projections, the full board none), so an esports sport
whose league is missing from it is asked for by league id through
core.prizepicks.league_board (same lock, its own 5-minute cache). Dota 2 is
"Dota2" on PrizePicks; single-map lines ("MAP 3 Kills") are their own markets.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone

from .schema import Offer

NAME = "prizepicks"
LABEL = "PrizePicks"
KIND = "dfs"
SPORTS = ("nba", "nfl", "nhl", "tennis", "cbb", "cfb", "wnba", "cs2", "lol", "dota2", "val")

_LEAGUES = {"NBA": "nba", "NFL": "nfl", "NHL": "nhl", "TENNIS": "tennis", "CBB": "cbb",
            "CFB": "cfb", "WNBA": "wnba", "CS2": "cs2", "LoL": "lol", "LOL": "lol",
            "Dota": "dota2", "Dota2": "dota2", "DOTA2": "dota2", "DOTA 2": "dota2", "VAL": "val",
            "VALORANT": "val"}
# PrizePicks league ids (GET /leagues, 2026-11-24) for the esports boards
_LEAGUE_IDS = {"cs2": "265", "dota2": "174", "lol": "121", "val": "159"}

_BASKETBALL = {"Points": "points", "Rebounds": "rebounds", "Assists": "assists",
               "3-PT Made": "threes", "Pts+Rebs+Asts": "pts_reb_ast", "Pts+Rebs": "pts_reb",
               "Pts+Asts": "pts_ast", "Rebs+Asts": "reb_ast", "Steals": "steals",
               "Blocked Shots": "blocks", "Blks+Stls": "stl_blk", "Turnovers": "turnovers",
               "Fantasy Score": "fantasy", "Double-Double": "double_double"}
_FOOTBALL = {"Pass Yards": "pass_yds", "Pass TDs": "pass_tds", "Pass Attempts": "pass_att",
             "Pass Completions": "pass_cmp", "INT": "ints", "Rush Yards": "rush_yds",
             "Rush Attempts": "rush_att", "Receiving Yards": "rec_yds",
             "Receptions": "receptions", "Rush+Rec Yds": "rush_rec_yds",
             "Pass+Rush Yds": "pass_rush_yds", "Anytime TDs": "anytime_td",
             "Longest Reception": "longest_rec", "Longest Rush": "longest_rush",
             "Kicking Points": "kicking_pts", "Tackles+Ast": "tackles_ast", "Sacks": "sacks",
             "Fantasy Score": "fantasy"}
_HOCKEY = {"Shots On Goal": "shots", "Points": "hockey_points", "Assists": "hockey_assists",
           "Goals": "goals", "Goalie Saves": "saves", "Blocked Shots": "blocked_shots",
           "Hits": "hits"}
_TENNIS = {"Total Games": "total_games", "Total Games Won": "games_won",
           "Break Points Won": "bp_won", "Fantasy Score": "tennis_fantasy",
           "1st Set Total Games": "first_set_games", "Aces": "aces",
           "Double Faults": "double_faults"}
_STATS = {"nba": _BASKETBALL, "cbb": _BASKETBALL, "wnba": _BASKETBALL,
          "nfl": _FOOTBALL, "cfb": _FOOTBALL, "nhl": _HOCKEY, "tennis": _TENNIS}
# esports: "MAP 1 Kills", "MAPS 1-2 Headshots", "MAPS 1-3 Kills", "MAP 3 Kills"
_ESPORTS_RE = re.compile(r"^MAPS?\s+(1|2|3|1-2|1-3)\s+(Kills|Headshots|Assists|Deaths|Fantasy Score)$", re.I)
_ESPORTS_KEY = {("1", "kills"): "kills_m1", ("2", "kills"): "kills_m2", ("3", "kills"): "kills_m3",
                ("1-2", "kills"): "kills_m12", ("1-3", "kills"): "kills_m123",
                ("1", "headshots"): "hs_m1", ("2", "headshots"): "hs_m2", ("3", "headshots"): "hs_m3",
                ("1-2", "headshots"): "hs_m12", ("1-2", "assists"): "assists_m12",
                ("1-2", "deaths"): "deaths_m12", ("1-2", "fantasy score"): "fantasy_m12"}
_KINDS = {"standard": "standard", "goblin": "goblin", "demon": "demon"}
_ESPORTS = ("cs2", "lol", "dota2", "val")
_MAP_SUFFIX = re.compile(r"\s+MAPS?\s+[\d-]+$", re.I)

stats = {"unmapped": 0}


def _iso(s) -> str:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _market(sport: str, stat_type: str):
    st = (stat_type or "").strip()
    if sport in _ESPORTS:
        m = _ESPORTS_RE.match(st)
        return _ESPORTS_KEY.get((m.group(1), m.group(2).lower())) if m else None
    return _STATS.get(sport, {}).get(st)


def parse(board: dict, sport: str, now: float = None) -> list:
    """The shared board -> this sport's Offers. Pure; tests call it on fixtures."""
    now = time.time() if now is None else now
    inc = (board or {}).get("included") or []
    leagues = {i.get("id"): (i.get("attributes") or {}).get("name")
               for i in inc if i.get("type") == "league"}
    players = {i.get("id"): i.get("attributes") or {} for i in inc if i.get("type") == "new_player"}
    games = {i.get("id"): i.get("attributes") or {} for i in inc if i.get("type") == "game"}
    out = []
    for p in (board or {}).get("data") or []:
        if p.get("type") != "projection":
            continue
        rel = p.get("relationships") or {}
        lid = ((rel.get("league") or {}).get("data") or {}).get("id")
        if _LEAGUES.get(leagues.get(lid)) != sport:
            continue
        a = p.get("attributes") or {}
        if a.get("is_live") or a.get("in_game") or (a.get("status") or "pre_game") != "pre_game":
            continue
        kind = _KINDS.get((a.get("odds_type") or "").lower())
        market = _market(sport, a.get("stat_type"))
        if not kind or not market:
            stats["unmapped"] += 1
            continue
        pl = players.get(((rel.get("new_player") or {}).get("data") or {}).get("id")) or {}
        if pl.get("combo"):
            continue
        name = pl.get("display_name") or pl.get("name")
        start = _iso(a.get("start_time"))
        gid = ((rel.get("game") or {}).get("data") or {}).get("id")
        g = games.get(gid) or {}
        teams = ((g.get("metadata") or {}).get("game_info") or {}).get("teams") or {}
        home = (teams.get("home") or {}).get("abbreviation")
        away = (teams.get("away") or {}).get("abbreviation")
        opponent = (a.get("description") or "").strip() or None
        if opponent and sport in _ESPORTS:
            opponent = _MAP_SUFFIX.sub("", opponent).strip() or None   # "Imperial MAP 1"
        team = None if sport == "tennis" else pl.get("team")         # tennis "team" is the player
        out.append(Offer(book=NAME, sport=sport, market=market, player=name,
                         line=a.get("line_score"), over=None, under=None, kind=kind,
                         team=team, opponent=opponent,
                         home=home, away=away, start=start,
                         event_id=str(gid) if gid else None,
                         book_market=a.get("stat_type"), fetched_at=now))
    return [o for o in out if o.ok()]


def has_league(board: dict, sport: str) -> bool:
    """Does the board carry any projection of this sport's league?"""
    inc = (board or {}).get("included") or []
    ids = {i.get("id") for i in inc
           if i.get("type") == "league" and _LEAGUES.get((i.get("attributes") or {}).get("name")) == sport}
    return bool(ids) and any(
        (((p.get("relationships") or {}).get("league") or {}).get("data") or {}).get("id") in ids
        for p in (board or {}).get("data") or [])


def fetch(sport: str) -> list:
    from core.prizepicks import board as _board
    js = _board(caller="books")
    if sport in _LEAGUE_IDS and not has_league(js, sport):
        # the full board left this esports league out: ask for it by id
        from core.prizepicks import league_board
        lj = league_board(_LEAGUE_IDS[sport], caller=f"books:{sport}")
        if lj is not None:
            return parse(lj, sport)
    if js is None:
        from .http import Unavailable
        raise Unavailable("prizepicks: shared board unavailable")
    return parse(js, sport)
