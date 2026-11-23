"""
DraftKings player props (FREEZE_LOG 104).

SOURCE. The sportsbook-nash "sportscontent" API the DraftKings web app calls
(probed 11/23). A plain `requests` call gets Akamai's "Access Denied" page;
the house client (curl_cffi chrome124, the FanDuel client since 08/26) gets
JSON with no challenge. So this adapter asks http.get_json for the house
client up front (IMPERSONATE). If DraftKings ever serves a challenge to the
house client, get_json raises Blocked and the book is skipped — nothing here
retries or works around it. IMPERSONATE = False drops DraftKings entirely.

    /leagues/{league}                                   events + the category and
                                                        subcategory catalogue
    /leagues/{league}/categories/{cat}/subcategories/{sub}
                                                        one prop type for every game:
                                                        events, markets, selections

Subcategories are looked up BY NAME in the league catalogue (their ids drift);
one call per mapped subcategory: NBA 1 + 11, NFL 1 + 17, NHL 1 + 6.

The O/U subcategories carry two selections per market (Over/Under, `points`
the line, `displayOdds.american` with a unicode minus, `main` true on the
book's main line). "TD Scorer" / "Anytime Goalscorer" carry one selection per
player: a one-sided 1+ rung -> line 0.5, kind "ladder".

GAME LINES (fetch_games). The league payload already carries each game's
main "Game Lines" markets — Moneyline, Spread (NHL "Puck Line"), Total —
with outcomeType Home/Away/Over/Under, `points`, `main` true. So games cost
no request beyond that one call, and the payload is kept SHARED_TTL seconds
for whichever of fetch / fetch_games runs second.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict
from datetime import datetime, timezone

from .http import get_json
from .schema import GameLine, Offer, parse_american

NAME = "draftkings"
LABEL = "DraftKings"
KIND = "sportsbook"
SPORTS = ("nba", "nfl", "nhl")
IMPERSONATE = True
SHARED_TTL = 60.0

_BASE = "https://sportsbook-nash.draftkings.com/api/sportscontent/dkusnj/v1"
_HEADERS = {"Referer": "https://sportsbook.draftkings.com/",
            "Origin": "https://sportsbook.draftkings.com"}
_LEAGUES = {"nba": 42648, "nfl": 88808, "nhl": 42133}
_HORIZON_H = {"nba": 36, "nhl": 36, "nfl": 168}

# subcategory name (as the league catalogue prints it) -> market key
_SUBS = {
    "nba": {"Points O/U": "points", "Rebounds O/U": "rebounds", "Assists O/U": "assists",
            "Threes O/U": "threes", "Steals O/U": "steals", "Blocks O/U": "blocks",
            "Steals + Blocks O/U": "stl_blk", "Pts + Reb + Ast O/U": "pts_reb_ast",
            "Pts + Ast O/U": "pts_ast", "Pts + Reb O/U": "pts_reb", "Ast + Reb O/U": "reb_ast",
            "Turnovers O/U": "turnovers"},
    "nfl": {"Pass Yards O/U": "pass_yds", "Pass TDs O/U": "pass_tds",
            "Pass Attempts O/U": "pass_att", "Completions O/U": "pass_cmp",
            "Interceptions O/U": "ints", "Rush Yards O/U": "rush_yds",
            "Rush Attempts O/U": "rush_att", "Rush + Rec Yards O/U": "rush_rec_yds",
            "Pass + Rush Yards O/U": "pass_rush_yds", "Longest Rush O/U": "longest_rush",
            "Rec Yards O/U": "rec_yds", "Receptions O/U": "receptions",
            "Longest Reception O/U": "longest_rec", "Kicking Pts O/U": "kicking_pts",
            "Tackles + Assists O/U": "tackles_ast", "Sacks O/U": "sacks",
            "TD Scorer": "anytime_td"},
    "nhl": {"Shots on Goal O/U": "shots", "Points O/U": "hockey_points",
            "Assists O/U": "hockey_assists", "Saves O/U": "saves", "Blocks O/U": "blocked_shots",
            "Anytime Goalscorer": "goals"},
}
# one-selection-per-player markets inside the subcategories above: marketType name
_ANYTIME = {"Anytime Touchdown Scorer", "Anytime Goalscorer"}

stats = {"unmapped": 0}


def _iso(s) -> str:
    """'2026-11-24T00:10:00.0000000Z' -> '2026-11-24T00:10:00Z'."""
    if not s:
        return None
    t = str(s).replace("Z", "")
    if "." in t:
        t = t.split(".")[0]
    try:
        d = datetime.fromisoformat(t).replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch(iso: str) -> float:
    return datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def _events(payload: dict) -> dict:
    """event id -> {start, home, away, home_short, away_short}."""
    out = {}
    for ev in payload.get("events") or []:
        info = {"start": _iso(ev.get("startEventDate")), "name": ev.get("name")}
        for p in ev.get("participants") or []:
            role = (p.get("venueRole") or "").lower()
            if role in ("home", "away"):
                info[role] = p.get("name")
                info[role + "_short"] = (p.get("metadata") or {}).get("shortName") or p.get("name")
        out[str(ev.get("id"))] = info
    return out


def _team(info: dict, venue_role: str):
    role = (venue_role or "").lower()
    if role.startswith("home"):
        return info.get("home_short"), info.get("away_short")
    if role.startswith("away"):
        return info.get("away_short"), info.get("home_short")
    return None, None


def parse_sub(sport: str, market: str, payload: dict, now: float = None) -> list:
    """One subcategory payload -> Offers. Pure; tests call it on fixtures."""
    now = time.time() if now is None else now
    horizon = now + _HORIZON_H.get(sport, 36) * 3600
    events = _events(payload)
    markets = {str(m.get("id")): m for m in payload.get("markets") or []}
    sels = defaultdict(list)
    for s in payload.get("selections") or []:
        sels[str(s.get("marketId"))].append(s)
    out = []
    for mid, m in markets.items():
        info = events.get(str(m.get("eventId"))) or {}
        start = info.get("start")
        if start:
            t = _epoch(start)
            if t <= now or t > horizon:
                continue
        mtype = (m.get("marketType") or {}).get("name") or ""
        group = sels.get(mid) or []
        common = dict(book=NAME, sport=sport, market=market, home=info.get("home"),
                      away=info.get("away"), start=start, event_id=str(m.get("eventId")),
                      book_market=m.get("name"), fetched_at=now)
        if market in ("anytime_td", "goals") and mtype in _ANYTIME:
            for s in group:
                parts = [p for p in s.get("participants") or [] if p.get("type") == "Player"]
                price = parse_american((s.get("displayOdds") or {}).get("american"))
                if not parts or price is None:
                    continue
                team, opp = _team(info, parts[0].get("venueRole"))
                out.append(Offer(player=parts[0].get("name"), line=0.5, over=price, under=None,
                                 kind="ladder", team=team, opponent=opp, **common))
            continue
        if market in ("anytime_td", "goals") and mtype not in _ANYTIME:
            # "goals" only ever comes from the Anytime Goalscorer subcategory; its
            # First Goalscorer / 2+ Goals markets are not this market
            continue
        over = under = None
        line = player = venue = None
        is_main = True
        for s in group:
            side = (s.get("outcomeType") or s.get("label") or "").strip().lower()
            price = parse_american((s.get("displayOdds") or {}).get("american"))
            if price is None:
                continue
            parts = [p for p in s.get("participants") or [] if p.get("type") == "Player"]
            if parts:
                player = player or parts[0].get("name")
                venue = venue or parts[0].get("venueRole")
            if s.get("points") is not None:
                line = s.get("points")
            if s.get("main") is False:
                is_main = False
            if side == "over":
                over = price
            elif side == "under":
                under = price
        if player is None or line is None or (over is None and under is None):
            continue
        team, opp = _team(info, venue)
        out.append(Offer(player=player, line=line, over=over, under=under,
                         kind="main" if is_main else "alt", team=team, opponent=opp, **common))
    return [o for o in out if o.ok()]


_lock = threading.Lock()
_shared = {}            # league id -> (fetched at, league payload)


def _catalogue(lg: int) -> dict:
    """The league payload (catalogue + game lines), shared for SHARED_TTL."""
    with _lock:
        hit = _shared.get(lg)
        if hit and time.time() - hit[0] < SHARED_TTL:
            return hit[1]
    js = get_json(f"{_BASE}/leagues/{lg}", headers=_HEADERS, impersonate=IMPERSONATE)
    with _lock:
        _shared[lg] = (time.time(), js)
    return js


_GAME_MARKETS = {"Moneyline": "moneyline", "Spread": "spread", "Puck Line": "spread",
                 "Run Line": "spread", "Total": "total"}


def parse_games(sport: str, payload: dict, now: float = None) -> list:
    """The league payload's main Moneyline / Spread / Total -> GameLines. Pure."""
    now = time.time() if now is None else now
    horizon = now + _HORIZON_H.get(sport, 36) * 3600
    events = _events(payload)
    sels = defaultdict(list)
    for s in payload.get("selections") or []:
        sels[str(s.get("marketId"))].append(s)
    out, seen = [], set()
    for m in payload.get("markets") or []:
        market = _GAME_MARKETS.get(((m.get("marketType") or {}).get("name") or "").strip())
        eid = str(m.get("eventId"))
        info = events.get(eid) or {}
        start = info.get("start")
        if not market or (eid, market) in seen or not info.get("home") or not info.get("away"):
            continue
        if not start or not (now < _epoch(start) <= horizon):
            continue
        side = {}
        line = None
        for s in sels.get(str(m.get("id"))) or []:
            if s.get("main") is False:
                continue
            price = parse_american((s.get("displayOdds") or {}).get("american"))
            ot = (s.get("outcomeType") or s.get("label") or "").strip().lower()
            if price is None or ot not in ("home", "away", "over", "under"):
                continue
            side[ot] = price
            if s.get("points") is not None and (ot in ("home", "over", "under")
                                                or (ot == "away" and line is None)):
                pts = float(s["points"])
                line = -pts if (ot == "away" and market == "spread") else pts
        common = dict(book=NAME, sport=sport, home=info["home"], away=info["away"], start=start,
                      event_id=eid, fetched_at=now)
        if market == "total":
            g = GameLine(market="total", line=line, over=side.get("over"), under=side.get("under"), **common)
        else:
            g = GameLine(market=market, line=line if market == "spread" else None,
                         home_price=side.get("home"), away_price=side.get("away"), **common)
        if g.ok():
            seen.add((eid, market))
            out.append(g)
    return out


def fetch_games(sport: str) -> list:
    lg = _LEAGUES.get(sport)
    if lg is None:
        return []
    return parse_games(sport, _catalogue(lg))


def fetch(sport: str) -> list:
    lg = _LEAGUES.get(sport)
    if lg is None:
        return []
    catalogue = _catalogue(lg)
    wanted = _SUBS.get(sport, {})
    now = time.time()
    out = []
    seen = set()
    for sub in catalogue.get("subcategories") or []:
        market = wanted.get((sub.get("name") or "").strip())
        if not market or sub.get("id") in seen:
            continue
        seen.add(sub.get("id"))
        payload = get_json(f"{_BASE}/leagues/{lg}/categories/{sub.get('categoryId')}"
                           f"/subcategories/{sub.get('id')}",
                           headers=_HEADERS, impersonate=IMPERSONATE)
        out.extend(parse_sub(sport, market, payload, now=now))
    return out
