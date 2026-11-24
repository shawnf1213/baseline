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
12) carries team markets only (First Blood, Rounds) — no player props, so
fetch("cs2") is empty; fetch_games("cs2") reads its CS2 leagues' match lines.

Pinnacle does not say which team a player is on; team/opponent stay None and
home/away come from the parent matchup.

GAME LINES (fetch_games, the Games tab). The SAME two payloads: a game is a
matchup of type "matchup", units "Regular", no parent (units "Daily Total" is
the "Home Goals (7 Games)" novelty); its main lines are the straight markets
with isAlternate false in period 0 — "s;0;m" moneyline (designation
home/away), "s;0;s;3.5" spread (the home price carries the home points),
"s;0;ou;233.0" total. Team totals and alternates are not game lines. CS2
leagues are found by name under sport 12 ("CS2 - PGL Major Singapore"); their
period-0 lines are the whole match (best-of-ones carry only the moneyline
there; the map-1 rounds lines are period 1 and are not read).

Both fetches keep the league payloads for SHARED_TTL seconds, so collect()
then collect_games() for one sport cost the two calls once.
"""
from __future__ import annotations

import re
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone

from .http import get_json
from .schema import GameLine, Offer

NAME = "pinnacle"
LABEL = "Pinnacle"
KIND = "sportsbook"
SPORTS = ("nba", "nfl", "nhl", "cs2", "tennis", "dota2", "lol", "val")
SHARED_TTL = 60.0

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


_lock = threading.Lock()
_shared = {}            # url -> (fetched at, payload): props and games share a download


def _get(url: str, ttl: float = None):
    ttl = SHARED_TTL if ttl is None else ttl
    with _lock:
        hit = _shared.get(url)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    js = get_json(url, headers=_HEADERS)
    with _lock:
        _shared[url] = (time.time(), js)
    return js


def _league(lg: int):
    """(matchups, straight prices) for one league, shared for SHARED_TTL."""
    return (_get(f"{_BASE}/leagues/{lg}/matchups"),
            _get(f"{_BASE}/leagues/{lg}/markets/straight"))


def fetch(sport: str) -> list:
    lg = _LEAGUES.get(sport)
    if lg is None:
        return []
    matchups, prices = _league(lg)
    return parse(sport, matchups, prices)


# ── game lines ───────────────────────────────────────────────────────────────
_GAME_HORIZON_H = {"nba": 36, "nhl": 36, "nfl": 168, "cs2": 36, "tennis": 30, "dota2": 36, "lol": 36, "val": 36}


def parse_games(sport: str, matchups: list, prices: list, now: float = None) -> list:
    """Main moneyline / spread / total for every game -> GameLines. Pure."""
    now = time.time() if now is None else now
    horizon = now + _GAME_HORIZON_H.get(sport, 36) * 3600
    by_mid = defaultdict(list)
    for mk in prices or []:
        if isinstance(mk, dict) and mk.get("matchupId") is not None:
            by_mid[mk["matchupId"]].append(mk)
    out = []
    for m in matchups or []:
        if not isinstance(m, dict) or m.get("type") != "matchup" or m.get("parentId"):
            continue
        if (m.get("units") or "Regular") != "Regular" or m.get("isLive"):
            continue                          # "Daily Total" novelties, live games
        home = away = None
        for p in m.get("participants") or []:
            if p.get("alignment") == "home":
                home = p.get("name")
            elif p.get("alignment") == "away":
                away = p.get("name")
        start = _iso(m.get("startTime"))
        if not home or not away or not start or not (now < _epoch(start) <= horizon):
            continue
        common = dict(book=NAME, sport=sport, home=home, away=away, start=start,
                      event_id=str(m.get("id")), fetched_at=now)
        seen = set()
        for mk in by_mid.get(m.get("id"), []):
            if mk.get("period") != 0 or mk.get("isAlternate") or mk.get("status", "open") != "open":
                continue
            typ = mk.get("type")
            if typ not in ("moneyline", "spread", "total") or typ in seen:
                continue
            side = {}
            for pr in mk.get("prices") or []:
                try:
                    side[pr.get("designation")] = (int(pr.get("price")), pr.get("points"))
                except (TypeError, ValueError):
                    continue
            if typ == "total":
                o, u = side.get("over"), side.get("under")
                line = (o or u or (None, None))[1]
                g = GameLine(market="total", line=line, over=o[0] if o else None,
                             under=u[0] if u else None, **common)
            else:
                h, a = side.get("home"), side.get("away")
                line = None
                if typ == "spread":
                    if h is not None and h[1] is not None:
                        line = float(h[1])
                    elif a is not None and a[1] is not None:
                        line = -float(a[1])
                g = GameLine(market=typ, line=line, home_price=h[0] if h else None,
                             away_price=a[0] if a else None, **common)
            if g.ok():
                seen.add(typ)
                out.append(g)
    return out


_ESPORT_LEAGUE = {"cs2": r"^(CS2|Counter-Strike)\b", "dota2": r"^Dota\b",
                  "lol": r"^(League of Legends|LoL)\b", "val": r"^Valorant\b"}


def _esports_leagues(sport: str) -> list:
    """Pinnacle's league ids for one esport, found by name under E Sports (sport 12)."""
    pat = _ESPORT_LEAGUE.get(sport)
    if not pat:
        return []
    js = _get(f"{_BASE}/sports/12/leagues?all=false", ttl=600.0)
    return [lg.get("id") for lg in js or []
            if isinstance(lg, dict) and re.match(pat, lg.get("name") or "", re.I)]


def _cs2_leagues() -> list:
    return _esports_leagues("cs2")


def _strip_units(name: str) -> str:
    return re.sub(r"\s*\((Games|Sets)\)\s*$", "", name or "").strip()


def parse_tennis_games(matchups: list, prices: list, now: float = None) -> list:
    """Tennis: the "Sets" matchup carries the match moneyline; its "Games"
    child (parentId = the Sets id) carries the game spread and total games.
    One GameLine per market per match, names without the "(Games)" suffix."""
    now = time.time() if now is None else now
    horizon = now + _GAME_HORIZON_H["tennis"] * 3600
    by_mid = defaultdict(list)
    for mk in prices or []:
        if isinstance(mk, dict) and mk.get("matchupId") is not None:
            by_mid[mk["matchupId"]].append(mk)
    sets, games = {}, {}
    for m in matchups or []:
        if not isinstance(m, dict) or m.get("type") != "matchup" or m.get("isLive"):
            continue
        if m.get("units") == "Sets" and not m.get("parentId"):
            sets[m["id"]] = m
        elif m.get("units") == "Games" and m.get("parentId"):
            games[m["parentId"]] = m

    def main(mid, typ):
        for mk in by_mid.get(mid, []):
            if (mk.get("period") == 0 and not mk.get("isAlternate") and mk.get("type") == typ
                    and mk.get("status", "open") == "open"):
                return {pr.get("designation"): pr for pr in mk.get("prices") or []}
        return None

    out = []
    for sid, m in sets.items():
        home = away = None
        for p in m.get("participants") or []:
            if p.get("alignment") == "home":
                home = _strip_units(p.get("name"))
            elif p.get("alignment") == "away":
                away = _strip_units(p.get("name"))
        start = _iso(m.get("startTime"))
        if not home or not away or not start or not (now < _epoch(start) <= horizon):
            continue
        common = dict(book=NAME, sport="tennis", home=home, away=away, start=start,
                      event_id=str(sid), fetched_at=now)

        def price(side, key):
            try:
                return int((side or {}).get(key, {}).get("price"))
            except (TypeError, ValueError):
                return None
        ml = main(sid, "moneyline")
        if ml:
            g = GameLine(market="moneyline", home_price=price(ml, "home"), away_price=price(ml, "away"), **common)
            if g.ok():
                out.append(g)
        child = games.get(sid)
        if child:
            sp = main(child["id"], "spread")
            if sp:
                pts = (sp.get("home") or {}).get("points")
                line = float(pts) if pts is not None else None
                g = GameLine(market="spread", line=line, home_price=price(sp, "home"),
                             away_price=price(sp, "away"), **common)
                if g.ok():
                    out.append(g)
            to = main(child["id"], "total")
            if to:
                pts = (to.get("over") or to.get("under") or {}).get("points")
                g = GameLine(market="total", line=float(pts) if pts is not None else None,
                             over=price(to, "over"), under=price(to, "under"), **common)
                if g.ok():
                    out.append(g)
    return out


def fetch_games(sport: str) -> list:
    if sport == "tennis":
        return parse_tennis_games(_get(f"{_BASE}/sports/33/matchups"),
                                  _get(f"{_BASE}/sports/33/markets/straight"))
    if sport in _ESPORT_LEAGUE:
        out = []
        for lg in _esports_leagues(sport):
            matchups, prices = _league(lg)
            out.extend(parse_games(sport, matchups, prices))
        return out
    lg = _LEAGUES.get(sport)
    if lg is None:
        return []
    matchups, prices = _league(lg)
    return parse_games(sport, matchups, prices)
