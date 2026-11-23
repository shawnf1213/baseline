"""
Pinnacle player props (FREEZE_LOG 104) — the sharpest two-way prices we can
read, so the aggregator's first choice for the no-vig fair line.

SOURCE. The guest arcadia API the pinnacle.com web app calls, with the public
guest key it ships (probed 11/23: plain requests, no challenge):

    /0.1/leagues/{id}/matchups         every matchup; player props are
                                       type "special", category "Player Props",
                                       description "Jrue Holiday Total Assists",
                                       units "Assists", participants Over/Under
    /0.1/leagues/{id}/markets/straight prices: matchupId, type "total",
                                       prices [{participantId, points, price}]

Two calls per sport. Leagues: NBA 487, NFL 889, NHL 1456. The 11/23 probe's
NFL 403 came from a `?brandId=0` query; the bare path answers. Esports (sport
12) carries team markets only (First Blood, Rounds) — no player props, so no
esports here.

Pinnacle does not say which team a player is on; team/opponent stay None and
home/away come from the parent matchup.
"""
from __future__ import annotations

import re
import time
from collections import defaultdict
from datetime import datetime, timezone

from .http import get_json
from .schema import Offer

NAME = "pinnacle"
LABEL = "Pinnacle"
KIND = "sportsbook"
SPORTS = ("nba", "nfl", "nhl")

_BASE = "https://guest.api.arcadia.pinnacle.com/0.1"
_HEADERS = {"x-api-key": "CmX2KcMrXuFmNg6YFbmTxE0y9CIrOi0R",
            "Referer": "https://www.pinnacle.com/"}
_LEAGUES = {"nba": 487, "nfl": 889, "nhl": 1456}
_HORIZON_H = {"nba": 36, "nhl": 36, "nfl": 168}

# special.units -> market key, per sport (units "Points" is basketball points in
# the NBA and hockey points in the NHL, so the map is per sport)
_UNITS = {
    "nba": {"Points": "points", "Rebounds": "rebounds", "Assists": "assists",
            "Threes Made": "threes", "Pts & Rebs & Asts": "pts_reb_ast",
            "Pts & Rebs": "pts_reb", "Pts & Asts": "pts_ast", "Rebs & Asts": "reb_ast",
            "Steals": "steals", "Blocks": "blocks", "Steals & Blocks": "stl_blk",
            "Turnovers": "turnovers", "Double Double": "double_double"},
    "nfl": {"Passing Yards": "pass_yds", "Touchdown Passes": "pass_tds",
            "Pass Attempts": "pass_att", "Pass Completions": "pass_cmp",
            "Interceptions": "ints", "Rushing Yards": "rush_yds", "Rush Attempts": "rush_att",
            "Receiving Yards": "rec_yds", "Receptions": "receptions",
            "Longest Reception": "longest_rec", "Longest Rush": "longest_rush",
            "Kicking Points": "kicking_pts", "Touchdowns": "anytime_td",
            "Rushing + Receiving Yards": "rush_rec_yds", "Rush & Rec Yards": "rush_rec_yds",
            "Passing + Rushing Yards": "pass_rush_yds"},
    "nhl": {"Points": "hockey_points", "Goals": "goals", "Assists": "hockey_assists",
            "Shots On Goal": "shots", "Saves": "saves", "Blocked Shots": "blocked_shots",
            "Hits": "hits"},
}

stats = {"unmapped": 0}


def _iso(s) -> str:
    """'2026-11-24T00:40:00Z' / '+00:00' forms -> 'YYYY-MM-DDTHH:MM:SSZ'."""
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch(iso: str) -> float:
    return datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def _player(desc: str, units: str) -> str:
    """'Isaiah Hartenstein Total Points' -> 'Isaiah Hartenstein'."""
    d = re.sub(r"\s*\([^)]*\)", "", desc or "").strip()
    suffix = f" Total {units}"
    if units and d.endswith(suffix):
        return d[: -len(suffix)].strip()
    m = re.match(r"^(.*?)\s+Total\s+", d)
    return m.group(1).strip() if m else ""


def parse(sport: str, matchups: list, prices: list, now: float = None) -> list:
    """Pinnacle payloads -> Offers. Pure; the tests call it on saved fixtures."""
    now = time.time() if now is None else now
    horizon = now + _HORIZON_H.get(sport, 36) * 3600
    units_map = _UNITS.get(sport, {})
    by_mid = defaultdict(list)
    for mk in prices or []:
        if isinstance(mk, dict) and mk.get("matchupId") is not None:
            by_mid[mk["matchupId"]].append(mk)
    out = []
    for m in matchups or []:
        if not isinstance(m, dict) or m.get("type") != "special":
            continue
        sp = m.get("special") or {}
        if sp.get("category") != "Player Props":
            continue
        market = units_map.get(m.get("units"))
        if not market:
            stats["unmapped"] += 1
            continue
        player = _player(sp.get("description"), m.get("units"))
        if not player:
            continue
        parent = m.get("parent") or {}
        start = _iso(parent.get("startTime") or m.get("startTime"))
        if start:
            t = _epoch(start)
            if t <= now or t > horizon:
                continue
        home = away = None
        for p in parent.get("participants") or []:
            if p.get("alignment") == "home":
                home = p.get("name")
            elif p.get("alignment") == "away":
                away = p.get("name")
        sides = {p.get("id"): (p.get("name") or "").strip().lower()
                 for p in m.get("participants") or []}
        for mk in by_mid.get(m.get("id"), []):
            if mk.get("type") != "total" or mk.get("period") not in (0, None):
                continue
            over = under = line = None
            for pr in mk.get("prices") or []:
                side = sides.get(pr.get("participantId"))
                try:
                    price = int(pr.get("price"))
                except (TypeError, ValueError):
                    continue
                if side == "over":
                    over, line = price, pr.get("points", line)
                elif side == "under":
                    under, line = price, pr.get("points", line)
            if line is None or (over is None and under is None):
                continue
            if market == "anytime_td" and float(line) != 0.5:
                continue                     # "Total Touchdowns 1.5" is not an anytime TD
            key = str(mk.get("key") or "")
            kind = "alt" if (mk.get("isAlternate") or key.count(";") > 2) else "main"
            out.append(Offer(book=NAME, sport=sport, market=market, player=player,
                             line=line, over=over, under=under, kind=kind,
                             home=home, away=away, start=start,
                             event_id=str(parent.get("id") or m.get("parentId") or m.get("id")),
                             book_market=sp.get("description"), fetched_at=now))
    return [o for o in out if o.ok()]


def fetch(sport: str) -> list:
    lg = _LEAGUES.get(sport)
    if lg is None:
        return []
    matchups = get_json(f"{_BASE}/leagues/{lg}/matchups", headers=_HEADERS)
    prices = get_json(f"{_BASE}/leagues/{lg}/markets/straight", headers=_HEADERS)
    return parse(sport, matchups, prices)
