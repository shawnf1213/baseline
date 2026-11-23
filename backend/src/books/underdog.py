"""
Underdog lines and prices (FREEZE_LOG 104).

SOURCE. api.underdogfantasy.com/v1/over_under_lines — open, plain requests
(the beta v5/v6 paths 403). One payload holds every sport, so it is read once
and kept for CACHE_TTL seconds: fetch("nba") then fetch("cs2") cost one
request. (nba/lines.py, live_board.py and the bot's underdog.py each fetch it
on their own; none of them is a shared cached fetch to reuse.)

Payload: over_under_lines[] -> over_under.appearance_stat {appearance_id,
display_stat}, stat_value (the line), options[] {choice higher/lower,
american_price, payout_multiplier}; appearances[] -> player_id, match_id,
team_id; players[] -> first/last name, sport_id; games[] (team sports and
esports: abbreviated_title "CIN @ WAS" / full_team_names_title "NiP vs M80",
away team first in both) and solo_games[] (tennis: home/away player names).

Each option's american_price already folds in the line's payout multiplier,
so it is the price. A line with one option (3,310 of 7,165 on 11/23: first TD
scorer, boosted rungs) is one-sided: under None. Every line is
line_type "balanced" — Underdog's main line — so kind "main".
"""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone

from .http import get_json
from .schema import Offer, parse_american

NAME = "underdog"
LABEL = "Underdog"
KIND = "dfs"
SPORTS = ("nba", "nfl", "nhl", "tennis", "cbb", "cfb", "wnba", "cs2", "lol", "dota2", "val")

URL = "https://api.underdogfantasy.com/v1/over_under_lines"
CACHE_TTL = 120.0

_SPORT_IDS = {"NBA": "nba", "NFL": "nfl", "NHL": "nhl", "TENNIS": "tennis", "CBB": "cbb",
              "CFB": "cfb", "WNBA": "wnba", "CS": "cs2", "LOL": "lol", "DOTA": "dota2",
              "VAL": "val"}
_BASKETBALL = {"Points": "points", "Rebounds": "rebounds", "Assists": "assists",
               "3-Pointers Made": "threes", "Pts + Rebs + Asts": "pts_reb_ast",
               "Points + Rebounds": "pts_reb", "Points + Assists": "pts_ast",
               "Rebounds + Assists": "reb_ast", "Steals": "steals", "Blocks": "blocks",
               "Blocks + Steals": "stl_blk", "Turnovers": "turnovers",
               "Fantasy Points": "fantasy", "To Record a Double Double": "double_double",
               "1Q Points": "first_q_points"}
_FOOTBALL = {"Pass Yards": "pass_yds", "Pass TDs": "pass_tds", "Pass Attempts": "pass_att",
             "Passing Completions": "pass_cmp", "Completions": "pass_cmp",
             "INTs Thrown": "ints", "Rush Yards": "rush_yds", "Rush Attempts": "rush_att",
             "Receiving Yards": "rec_yds", "Receptions": "receptions",
             "Rush + Rec Yards": "rush_rec_yds", "Pass + Rush Yards": "pass_rush_yds",
             "Anytime TD": "anytime_td", "Longest Reception": "longest_rec",
             "Longest Rush": "longest_rush", "Kicking Points": "kicking_pts",
             "Tackles + Assists": "tackles_ast", "Sacks": "sacks", "Fantasy Points": "fantasy"}
_HOCKEY = {"Anytime Goalscorer": "goals", "Goals": "goals", "Assists": "hockey_assists",
           "Points": "hockey_points", "Shots on Goal": "shots", "Saves": "saves",
           "Blocked Shots": "blocked_shots", "Hits": "hits"}
_TENNIS = {"Games Played": "total_games", "Games Won": "games_won", "Aces": "aces",
           "Double Faults": "double_faults", "Breakpoints Won": "bp_won",
           "Break Points Won": "bp_won", "1st Set Games Played": "first_set_games",
           "Fantasy Points": "tennis_fantasy"}
_ESPORTS = {"Kills on Map 1": "kills_m1", "Kills on Maps 1+2": "kills_m12",
            "Kills on Maps 1+2+3": "kills_m123", "Headshots on Map 1": "hs_m1",
            "Headshots on Maps 1+2": "hs_m12", "Assists on Maps 1+2": "assists_m12",
            "Deaths on Maps 1+2": "deaths_m12", "Fantasy Points in Games 1+2": "fantasy_m12",
            "Kills in Games 1+2": "kills_m12", "Assists in Games 1+2": "assists_m12"}
_STATS = {"nba": _BASKETBALL, "cbb": _BASKETBALL, "wnba": _BASKETBALL, "nfl": _FOOTBALL,
          "cfb": _FOOTBALL, "nhl": _HOCKEY, "tennis": _TENNIS, "cs2": _ESPORTS,
          "lol": _ESPORTS, "dota2": _ESPORTS, "val": _ESPORTS}

stats = {"unmapped": 0}
_lock = threading.Lock()
_cache = {"at": 0.0, "data": None}


def _clean(s: str) -> str:
    """'(2) Tristan Schoolkate' -> 'Tristan Schoolkate' (Underdog's seed prefix)."""
    return re.sub(r"^\(\s*\d+\s*\)\s*", "", (s or "").strip()).strip()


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


def _split_title(title: str):
    """'CIN @ WAS' / 'NiP vs M80' -> (away, home)."""
    t = (title or "").strip()
    for sep in (" @ ", " vs ", " vs. "):
        if sep in t:
            a, h = t.split(sep, 1)
            return a.strip(), h.strip()
    return None, None


def parse(board: dict, sport: str, now: float = None) -> list:
    """The board -> this sport's Offers. Pure; tests call it on fixtures."""
    now = time.time() if now is None else now
    board = board or {}
    players = {p.get("id"): p for p in board.get("players") or []
               if _SPORT_IDS.get((p.get("sport_id") or "").upper()) == sport}
    apps = {a.get("id"): a for a in board.get("appearances") or [] if a.get("player_id") in players}
    games = {g.get("id"): g for g in board.get("games") or []}
    solo = {g.get("id"): g for g in board.get("solo_games") or []}
    stat_map = _STATS.get(sport, {})
    out = []
    for ln in board.get("over_under_lines") or []:
        if ln.get("live_event") or (ln.get("status") or "active") != "active":
            continue
        st = (ln.get("over_under") or {}).get("appearance_stat") or {}
        app = apps.get(st.get("appearance_id"))
        if not app:
            continue
        market = stat_map.get((st.get("display_stat") or "").strip())
        if not market:
            stats["unmapped"] += 1
            continue
        over = under = None
        for o in ln.get("options") or []:
            if (o.get("status") or "active") != "active":
                continue
            price = parse_american(o.get("american_price"))
            if o.get("choice") == "higher":
                over = price
            elif o.get("choice") == "lower":
                under = price
        if over is None and under is None:
            continue
        pl = players.get(app.get("player_id")) or {}
        name = _clean(f"{pl.get('first_name') or ''} {pl.get('last_name') or ''}")
        team = opp = home = away = start = None
        mid = app.get("match_id")
        if mid in games:
            g = games[mid]
            start = _iso(g.get("scheduled_at"))
            title = g.get("full_team_names_title") if sport in ("cs2", "lol", "dota2", "val") \
                else (g.get("abbreviated_title") or g.get("full_team_names_title"))
            away, home = _split_title(title)
            if app.get("team_id") and app.get("team_id") == g.get("home_team_id"):
                team, opp = home, away
            elif app.get("team_id") and app.get("team_id") == g.get("away_team_id"):
                team, opp = away, home
        elif mid in solo:
            g = solo[mid]
            start = _iso(g.get("scheduled_at"))
            home, away = _clean(g.get("home_player_name")), _clean(g.get("away_player_name"))
            if app.get("player_id") == g.get("home_player_id"):
                opp = away
            elif app.get("player_id") == g.get("away_player_id"):
                opp = home
        if start:
            try:
                if datetime.strptime(start, "%Y-%m-%dT%H:%M:%SZ").replace(
                        tzinfo=timezone.utc).timestamp() <= now:
                    continue
            except ValueError:
                pass
        out.append(Offer(book=NAME, sport=sport, market=market, player=name,
                         line=ln.get("stat_value"), over=over, under=under, kind="main",
                         team=team, opponent=opp, home=home, away=away, start=start,
                         event_id=str(mid) if mid is not None else None,
                         book_market=st.get("display_stat"), fetched_at=now))
    return [o for o in out if o.ok()]


def board() -> dict:
    """The whole payload, cached for CACHE_TTL seconds across sports."""
    with _lock:
        if _cache["data"] is not None and time.time() - _cache["at"] < CACHE_TTL:
            return _cache["data"]
        js = get_json(URL)
        _cache.update(at=time.time(), data=js)
        return js


def fetch(sport: str) -> list:
    if sport not in SPORTS:
        return []
    return parse(board(), sport)
