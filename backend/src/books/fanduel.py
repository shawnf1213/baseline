"""
FanDuel, through the existing src/fanduel_props.py (FREEZE_LOG 85, 104).

That module already reads FanDuel's sportsbook API (curl_cffi chrome124, no
User-Agent override, paced, cached 7 min, a breaker on 403/429) and applies
its display rule: the compact view is FanDuel's MAIN line for each player and
prop, plus every rung where a ladder is all FanDuel offers (tennis aces).
This adapter only converts its rows; it makes no request of its own and never
changes that module. props() never raises — a FanDuel failure is [] here.

Row -> Offer: prop keys (nba pts/reb/ast/fg3m/pra/pr/pa/ra, nfl
receptions/receiving_yards/rush_yards/pass_yards, tennis "Total Games" /
"Aces" / "Double Faults") map to market keys; row "market" main/alt/ladder is
the kind; tennis Total Games is a match line the module emits under each
player, kept that way so a lookup by either name finds it.
"""
from __future__ import annotations

import time

from .schema import Offer

NAME = "fanduel"
LABEL = "FanDuel"
KIND = "sportsbook"
SPORTS = ("nba", "nfl", "tennis")

_PROPS = {
    "nba": {"pts": "points", "reb": "rebounds", "ast": "assists", "fg3m": "threes",
            "pra": "pts_reb_ast", "pr": "pts_reb", "pa": "pts_ast", "ra": "reb_ast"},
    "nfl": {"receptions": "receptions", "receiving_yards": "rec_yds",
            "rush_yards": "rush_yds", "pass_yards": "pass_yds"},
    "tennis": {"Total Games": "total_games", "Aces": "aces", "Double Faults": "double_faults"},
}
_KINDS = {"main": "main", "alt": "alt", "ladder": "ladder"}

stats = {"unmapped": 0}


def _iso(ts):
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(ts)))
    except (TypeError, ValueError):
        return None


def _split(event_name: str):
    """'Memphis Grizzlies @ Charlotte Hornets' -> (away, home)."""
    t = event_name or ""
    if " @ " in t:
        a, h = t.split(" @ ", 1)
        return a.strip(), h.strip()
    return None, None


def convert(sport: str, rows: list) -> list:
    """fanduel_props rows -> Offers. Pure; tests call it on fixture rows."""
    props = _PROPS.get(sport, {})
    out = []
    for r in rows or []:
        market = props.get(r.get("prop"))
        kind = _KINDS.get(r.get("market"))
        if not market or not kind:
            stats["unmapped"] += 1
            continue
        away, home = _split(r.get("event_name"))
        out.append(Offer(book=NAME, sport=sport, market=market, player=r.get("player"),
                         line=r.get("line"), over=r.get("over_american"),
                         under=r.get("under_american"), kind=kind, team=r.get("team"),
                         opponent=r.get("opponent"), home=home, away=away,
                         start=_iso(r.get("start_ts")),
                         event_id=str(r.get("event_id")) if r.get("event_id") is not None else None,
                         book_market=r.get("market_name"), fetched_at=r.get("fetched_at")))
    return [o for o in out if o.ok()]


def fetch(sport: str) -> list:
    if sport not in SPORTS:
        return []
    from .. import fanduel_props
    return convert(sport, fanduel_props.props(sport))
