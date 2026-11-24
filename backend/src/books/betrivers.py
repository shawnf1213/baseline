"""
BetRivers player props via the Kambi offering API (FREEZE_LOG 104).

SOURCE. eu-offering-api.kambicdn.com, operator `rsiusnj` (BetRivers NJ),
plain requests, no challenge (probed 11/23):

    /listView/{path}/matches.json        the sport's events (one call)
    /betoffer/event/{id}.json            that event's whole menu (one call each)

Paths: basketball/nba/all/all, american_football/nfl/all/all,
ice_hockey/nhl/all/all. Tennis on Kambi is moneylines and service-game
markets only (no totals or player props on the 11/23 menus) and esports
listed nothing, so neither is here.

READING A BET OFFER. Player props are betOfferType "Player Occurrence Line".
- O/U: outcomes Over/Under; `line` is the line x1000 (11500 = 11.5);
  `oddsAmerican` a string ("-105", "104"); `participant` the player;
  `eventParticipantId` the player's team in the event's participants.
- "N+ ... By The Player": one "Yes" outcome on at least N -> OVER N-0.5, a
  one-sided ladder rung. When the book also prices "No", it is a genuine
  two-way rung (NHL "at least 1 assists").
Only full-game criteria are read ("- Including Overtime"); halves, quarters
(except NBA 1Q points, a market of its own) and "next/first scorer" are not.

GAME LINES (fetch_games). The listView asked with `useCombined=true` carries
every event's three MAIN offers — "Moneyline" (betOfferType Match, tag MAIN),
"Point Spread" / "Puck Line" (Handicap, MAIN_LINE), "Total Points" / "Total
Goals" (Over/Under, MAIN_LINE) — so games are one call per sport. Outcome
`participant` names the team (OT_ONE is the home side); the home outcome's
line/1000 is the home spread. The props fetch reads the same listing, kept
SHARED_TTL seconds, so collect() then collect_games() cost one listing.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone

from .http import Unavailable, get_json
from .schema import GameLine, Offer, american_from_decimal, parse_american

NAME = "betrivers"
LABEL = "BetRivers"
KIND = "sportsbook"
SPORTS = ("nba", "nfl", "nhl")
SHARED_TTL = 60.0

_BASE = "https://eu-offering-api.kambicdn.com/offering/v2018/rsiusnj"
_Q = {"lang": "en_US", "market": "US"}
_LIST_Q = dict(_Q, useCombined="true")
_PATHS = {"nba": "basketball/nba/all/all", "nfl": "american_football/nfl/all/all",
          "nhl": "ice_hockey/nhl/all/all"}
_HORIZON_H = {"nba": 36, "nhl": 36, "nfl": 168}
_MAX_EVENTS = 20

_OT = r"\s*-\s*including overtime$"
# two-way O/U criteria: regex on the lower-cased label -> market
_OU = {
    "nba": [(r"^points scored by the player" + _OT, "points"),
            (r"^rebounds by the player" + _OT, "rebounds"),
            (r"^assists by the player" + _OT, "assists"),
            (r"^3-point field goals made by the player" + _OT, "threes"),
            (r"^points & assists by the player" + _OT, "pts_ast"),
            (r"^points & rebounds by the player" + _OT, "pts_reb"),
            (r"^rebounds & assists by the player" + _OT, "reb_ast"),
            (r"^points, rebounds & assists by the player" + _OT, "pts_reb_ast"),
            (r"^steals by the player" + _OT, "steals"),
            (r"^blocks by the player" + _OT, "blocks"),
            (r"^turnovers by the player" + _OT, "turnovers"),
            (r"^points scored by the player\s*-\s*quarter 1$", "first_q_points")],
    "nfl": [(r"^total touchdown passes thrown by the player" + _OT, "pass_tds"),
            (r"^total pass attempts(?: by the player)?(?:" + _OT + r"|$)", "pass_att"),
            (r"^total interceptions thrown by the player" + _OT, "ints"),
            (r"^total passing yards by the player" + _OT, "pass_yds"),
            (r"^total rushing yards by the player" + _OT, "rush_yds"),
            (r"^total receptions by the player" + _OT, "receptions"),
            (r"^total pass completions by the player" + _OT, "pass_cmp"),
            (r"^total rushing attempts by the player" + _OT, "rush_att"),
            (r"^total receiving yards by the player" + _OT, "rec_yds"),
            (r"^total passing & rushing yards by the player" + _OT, "pass_rush_yds"),
            (r"^total rushing & receiving yards by the player" + _OT, "rush_rec_yds"),
            (r"^total yards of longest reception by the player" + _OT, "longest_rec"),
            (r"^total yards of longest rush by the player" + _OT, "longest_rush"),
            (r"^total kicking points by the player" + _OT, "kicking_pts")],
    "nhl": [(r"^player's shots on goal" + _OT, "shots")],
}
# "N+ <stat> By The Player - Including Overtime" ladders: <stat> -> market
_LADDER_STAT = {
    "nba": {"points scored": "points", "rebounds": "rebounds", "assists": "assists",
            "three-point field goals made": "threes", "steals": "steals", "blocks": "blocks",
            "steals & blocks": "stl_blk", "points & rebounds": "pts_reb",
            "points & assists": "pts_ast", "rebounds & assists": "reb_ast",
            "points, rebounds & assists": "pts_reb_ast"},
    "nfl": {"receptions": "receptions", "rushing yards": "rush_yds",
            "receiving yards": "rec_yds", "passing yards": "pass_yds",
            "touchdown passes": "pass_tds", "pass completions": "pass_cmp",
            "rush attempts": "rush_att", "interceptions thrown": "ints",
            "passing & rushing yards": "pass_rush_yds",
            "rushing & receiving yards": "rush_rec_yds"},
}
_LADDER_RE = re.compile(r"^(\d+)\+ (.+?) by the player" + _OT)
# fixed-threshold ladders: regex -> (market, N or None to read it from group 1)
_FIXED = {
    "nba": [(r"^to record a double-double" + _OT, "double_double", 1)],
    "nfl": [(r"^touchdown scorer$", "anytime_td", 1),
            (r"^(\d+)\+ pass attempts$", "pass_att", None)],
    "nhl": [(r"^to score" + _OT, "goals", 1),
            (r"^to score at least (\d+) goals" + _OT, "goals", None),
            (r"^player to score at least (\d+) points" + _OT, "hockey_points", None),
            (r"^player to record at least (\d+) assists" + _OT, "hockey_assists", None)],
}

stats = {"unmapped": 0}


def _iso(s) -> str:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch(iso: str) -> float:
    return datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def _price(o: dict):
    p = parse_american(o.get("oddsAmerican"))
    if p is None and o.get("odds"):
        p = american_from_decimal(float(o["odds"]) / 1000.0)
    return p


def _classify(sport: str, label: str):
    """criterion label -> (market, kind, N) or None. kind 'ou' or 'ladder'."""
    lab = (label or "").strip().lower()
    for pat, market in _OU.get(sport, []):
        if re.match(pat, lab):
            return market, "ou", None
    for pat, market, n in _FIXED.get(sport, []):
        m = re.match(pat, lab)
        if m:
            return market, "ladder", n if n is not None else int(m.group(1))
    m = _LADDER_RE.match(lab)
    if m:
        market = _LADDER_STAT.get(sport, {}).get(m.group(2).strip())
        if market:
            return market, "ladder", int(m.group(1))
    return None


def parse_event(sport: str, payload: dict, now: float = None) -> list:
    """One betoffer/event payload -> Offers. Pure; tests call it on fixtures."""
    now = time.time() if now is None else now
    evs = payload.get("events") or []
    ev = evs[0] if evs else {}
    start = _iso(ev.get("start"))
    teams = {p.get("participantId"): p.get("name") for p in ev.get("participants") or []}
    home, away = ev.get("homeName"), ev.get("awayName")
    eid = str(ev.get("id") or "")
    out = []
    ou_keys = set()
    rungs = []
    for bo in payload.get("betOffers") or []:
        if (bo.get("betOfferType") or {}).get("name") != "Player Occurrence Line":
            continue
        label = (bo.get("criterion") or {}).get("label") or ""
        cls = _classify(sport, label)
        if not cls:
            stats["unmapped"] += 1
            continue
        market, kind, n = cls
        outs = [o for o in bo.get("outcomes") or [] if (o.get("status") or "OPEN") == "OPEN"]
        if not outs:
            continue
        player = next((o.get("participant") for o in outs if o.get("participant")), None)
        if not player:
            continue
        team_pid = next((o.get("eventParticipantId") for o in outs if o.get("eventParticipantId")), None)
        team = teams.get(team_pid)
        opp = next((nm for pid, nm in teams.items() if pid != team_pid), None) if team else None
        common = dict(book=NAME, sport=sport, market=market, player=player, team=team,
                      opponent=opp, home=home, away=away, start=start, event_id=eid,
                      book_market=label, fetched_at=now)
        if kind == "ou":
            over = under = line = None
            for o in outs:
                t = (o.get("type") or o.get("label") or "").upper()
                if "OVER" in t:
                    over = _price(o)
                elif "UNDER" in t:
                    under = _price(o)
                if o.get("line") is not None:
                    line = float(o["line"]) / 1000.0
            if line is None or (over is None and under is None):
                continue
            ou_keys.add((player, market))
            out.append(Offer(line=line, over=over, under=under, kind="main", **common))
        else:
            yes = next((o for o in outs if (o.get("type") or o.get("label") or "").upper().endswith("YES")), None)
            no = next((o for o in outs if (o.get("type") or o.get("label") or "").upper().endswith("NO")), None)
            if yes is None:
                continue
            rungs.append((player, market, Offer(line=n - 0.5, over=_price(yes),
                                                under=_price(no) if no else None,
                                                kind="ladder", **common)))
    # A priced Yes/No rung is two-way: a candidate for the main line when the book
    # has no O/U for that player and market ("at least 1 assists").
    for player, market, o in rungs:
        if o.under is not None and (player, market) not in ou_keys:
            o.kind = "main"
        elif o.under is not None:
            o.kind = "alt"
        out.append(o)
    _one_main(out)
    return [o for o in out if o.ok()]


def _implied(a: int) -> float:
    return (-a) / ((-a) + 100.0) if a < 0 else 100.0 / (a + 100.0)


def _one_main(offers: list) -> None:
    """Exactly one main line per (player, market): Kambi sometimes lists two O/U
    offers for one player (11/23: Josh Allen pass + rush yards 274.5 AND 275.5)
    and several priced Yes/No rungs (at least 1 / 2 assists). The most balanced
    two-way price stays main; the others become "alt"."""
    groups = {}
    for o in offers:
        if o.kind == "main":
            groups.setdefault((o.player_key, o.market), []).append(o)
    for grp in groups.values():
        if len(grp) < 2:
            continue

        def gap(o):
            if o.over is None or o.under is None:
                return 9.0
            return abs(_implied(o.over) - _implied(o.under))
        keep = min(grp, key=lambda o: (gap(o), o.line))
        for o in grp:
            if o is not keep:
                o.kind = "alt"


_lock = threading.Lock()
_shared = {}            # path -> (fetched at, listing): props and games share it


def _listing(path: str) -> dict:
    with _lock:
        hit = _shared.get(path)
        if hit and time.time() - hit[0] < SHARED_TTL:
            return hit[1]
    js = get_json(f"{_BASE}/listView/{path}/matches.json", params=_LIST_Q)
    with _lock:
        _shared[path] = (time.time(), js)
    return js


def _game_market(bo: dict):
    """A listing bet offer -> 'moneyline' / 'spread' / 'total', or None."""
    typ = (bo.get("betOfferType") or {}).get("name")
    tags = set(bo.get("tags") or [])
    if typ == "Match" and "MAIN" in tags:
        return "moneyline"
    if typ == "Handicap" and "MAIN_LINE" in tags:
        return "spread"
    if typ == "Over/Under" and "MAIN_LINE" in tags:
        return "total"
    return None


def parse_games(sport: str, listing: dict, now: float = None) -> list:
    """The combined listing's main offers -> GameLines. Pure."""
    now = time.time() if now is None else now
    horizon = now + _HORIZON_H.get(sport, 36) * 3600
    out = []
    for item in listing.get("events") or []:
        ev = item.get("event") or {}
        if ev.get("state") != "NOT_STARTED":
            continue
        start = _iso(ev.get("start"))
        home, away = ev.get("homeName"), ev.get("awayName")
        if not start or not home or not away or not (now < _epoch(start) <= horizon):
            continue
        common = dict(book=NAME, sport=sport, home=home, away=away, start=start,
                      event_id=str(ev.get("id")), fetched_at=now)
        seen = set()
        for bo in item.get("betOffers") or []:
            market = _game_market(bo)
            if not market or market in seen:
                continue
            side = {}
            line = None
            for o in bo.get("outcomes") or []:
                if (o.get("status") or "OPEN") != "OPEN":
                    continue
                t = (o.get("type") or "").upper()
                who = o.get("participant")
                if t == "OT_OVER":
                    key = "over"
                elif t == "OT_UNDER":
                    key = "under"
                elif who == home or (who is None and t == "OT_ONE"):
                    key = "home"
                elif who == away or (who is None and t == "OT_TWO"):
                    key = "away"
                else:
                    continue
                side[key] = _price(o)
                if o.get("line") is not None:
                    ln = float(o["line"]) / 1000.0
                    if key in ("home", "over", "under"):
                        line = ln
                    elif key == "away" and line is None:
                        line = -ln
            if market == "total":
                g = GameLine(market="total", line=line, over=side.get("over"), under=side.get("under"), **common)
            else:
                g = GameLine(market=market, line=line if market == "spread" else None,
                             home_price=side.get("home"), away_price=side.get("away"), **common)
            if g.ok():
                seen.add(market)
                out.append(g)
    return out


def fetch_games(sport: str) -> list:
    path = _PATHS.get(sport)
    if not path:
        return []
    return parse_games(sport, _listing(path))


def fetch(sport: str) -> list:
    path = _PATHS.get(sport)
    if not path:
        return []
    listing = _listing(path)
    now = time.time()
    horizon = now + _HORIZON_H.get(sport, 36) * 3600
    ids = []
    for item in listing.get("events") or []:
        ev = item.get("event") or {}
        if ev.get("state") != "NOT_STARTED":
            continue
        st = _iso(ev.get("start"))
        if not st or not (now < _epoch(st) <= horizon):
            continue
        ids.append(ev.get("id"))
    out = []
    ids = ids[:_MAX_EVENTS]
    # Kambi answers several events' menus in one call (betoffer/event/{a},{b},...):
    # BATCH events per request instead of one request each — a fifth of the
    # calls every poll. A batch that fails falls back to one call per event.
    for i in range(0, len(ids), _BATCH):
        chunk = [str(e) for e in ids[i:i + _BATCH] if e is not None]
        try:
            payload = get_json(f"{_BASE}/betoffer/event/{','.join(chunk)}.json",
                               params=dict(_Q, includeParticipants="true"))
            if len(chunk) > 1 and len(payload.get("betOffers") or []) >= _KAMBI_CAP:
                raise Unavailable("batch hit Kambi's offer cap")     # truncated: read one by one
            for sub in _split_events(payload):
                out.extend(parse_event(sport, sub, now=now))
        except Unavailable:
            for eid in chunk:
                payload = get_json(f"{_BASE}/betoffer/event/{eid}.json",
                                   params=dict(_Q, includeParticipants="true"))
                out.extend(parse_event(sport, payload, now=now))
    return out


# A multi-event answer stops at 2,000 offers (11/23: five NBA games = 2,000
# of 3,734), so two games per call, and a capped answer is re-read per event.
_BATCH = 2
_KAMBI_CAP = 2000


def _split_events(payload: dict) -> list:
    """A multi-event betoffer payload -> one single-event payload per event,
    the shape parse_event reads."""
    evs = (payload or {}).get("events") or []
    if len(evs) <= 1:
        return [payload or {}]
    by = {}
    for bo in payload.get("betOffers") or []:
        by.setdefault(bo.get("eventId"), []).append(bo)
    return [{"events": [ev], "betOffers": by.get(ev.get("id"), [])} for ev in evs]
