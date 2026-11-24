"""
Bovada player props (FREEZE_LOG 104).

SOURCE. The coupon API bovada.lv's own pages call, plain requests, no
challenge (probed 11/23):

    /services/sports/event/coupon/events/A/description/{path}?preMatchOnly=true
        the sport's events (one call); each event has a `link`
    /services/sports/event/coupon/events/A/description{link}
        that event's displayGroups -> markets -> outcomes (one call each)

Paths: basketball/nba, football/nfl, hockey/nhl, esports/counter-strike-2.

READING A MARKET (period "Game" only, except CS2 "Map 1"):
- "Total Points - Brandon Miller (CHA)": Over/Under outcomes, the line in
  price.handicap. ONE market carries the player's whole O/U ladder (17.5 ...
  25.5); the most balanced pair is the main line, the rest "alt". A team
  total ("Total Points - Charlotte Hornets") has no "(TEAM)" suffix and is
  skipped.
- "Points Milestones - X (CHA)" / "Alternate Receiving Yards - X (WAS)":
  outcomes "To Score 20+ Points" / "40+ Receiving Yards" -> ladder rungs.
- "1+ Blocks", "15+ Pts + Reb", "Player Double Double", "Anytime Touchdown
  Scorer", "Anytime Goalscorer", "Who Will Score 2 Or More Goals": one outcome
  per player ("Zach Edey (MEM)") -> ladder rungs.
- CS2 "Total kills - Allan 'history' Lawrenz": the player is the quoted handle
  (DFS books list handles). Period "Game" is the whole match, so it is Map 1
  kills only when the event is a best-of-one (no Map 2 / Map 3 markets); a
  best-of-three's match total has no canonical key and is skipped.

GAME LINES (fetch_games). The sport listing itself carries each event's
"Game Lines" group — Moneyline, Point Spread (NHL "Puck Line"), Total — per
period; the main lines are period "Game" (period.main true). So games are the
one listing call per sport, no event pages, at the same 1.5 s pacing; the
props fetch reads the same listing, kept SHARED_TTL seconds. The home
outcome's handicap is the home spread. Skipped: the "Away Goals @ Home Goals"
novelty event, and CS2 best-of-one spreads/totals, which are period "Map 1"
ROUND lines (only a best-of-three's period "Game" map lines are match lines).
"""
from __future__ import annotations

import re
import threading
import time

from .http import Unavailable, get_json
from .schema import GameLine, Offer, american_from_decimal, parse_american

NAME = "bovada"
LABEL = "Bovada"
KIND = "sportsbook"
SPORTS = ("nba", "nfl", "nhl", "cs2", "tennis", "dota2", "lol", "val")
SHARED_TTL = 60.0

_BASE = "https://www.bovada.lv/services/sports/event/coupon/events/A/description"
_PATHS = {"nba": "basketball/nba", "nfl": "football/nfl", "nhl": "hockey/nhl",
          "cs2": "esports/counter-strike-2"}
_HORIZON_H = {"nba": 36, "nhl": 36, "nfl": 168, "cs2": 36, "tennis": 30, "dota2": 36, "lol": 36, "val": 36}
# game lines only (no player props on these listings): the listing alone, no event pages
_GAME_PATHS = {"tennis": "tennis", "dota2": "esports/dota-2", "lol": "esports/league-of-legends",
               "val": "esports/valorant"}
_MAX_EVENTS = 20
# Bovada 429s on VOLUME: the 11/23 live pass was refused after ~55 event pages
# at 0.35 s pacing, and again after ~40 at 1.0 s (nba + nfl + nhl, then cs2);
# cs2 alone a minute later read fine. So: 1.5 s between pages, and a refusal
# part-way through a sport keeps the pages already read (stats["partial"])
# instead of losing them — the next refresh picks up the rest.
_MIN_INTERVAL = 1.5

# "<base> - <player> (<TEAM>)" two-way bases
_OU = {
    "nba": {"Total Points": "points", "Total Rebounds": "rebounds", "Total Assists": "assists",
            "Total Made 3 Points Shots": "threes", "Total Points and Rebounds": "pts_reb",
            "Total Points and Assists": "pts_ast", "Total Rebounds and Assists": "reb_ast",
            "Total Points, Rebounds and Assists": "pts_reb_ast", "Total Steals": "steals",
            "Total Blocks": "blocks", "Total Turnovers": "turnovers",
            "Total Steals and Blocks": "stl_blk"},
    "nfl": {"Total Passing Yards": "pass_yds", "Total Passing Touchdowns": "pass_tds",
            "Total Completions": "pass_cmp", "Total Passing Attempts": "pass_att",
            "Total Interceptions Thrown": "ints", "Total Rushing Yards": "rush_yds",
            "Total Rush Attempts": "rush_att", "Total Receptions": "receptions",
            "Total Receiving Yards": "rec_yds", "Total Rushing & Receiving Yards": "rush_rec_yds",
            "Total Passing & Rushing Yards O/U": "pass_rush_yds",
            "Total Passing & Rushing Yards": "pass_rush_yds",
            "Longest Reception": "longest_rec", "Longest Rushing Attempt": "longest_rush"},
    "nhl": {"Total Shots on Goal": "shots", "Total Points": "hockey_points",
            "Total Assists": "hockey_assists", "Total Saves": "saves",
            "Total Blocked Shots": "blocked_shots"},
}
# "<base> - <player> (<TEAM>)" ladder bases: outcomes carry "N+"
_MILESTONE = {
    "nba": {"Points Milestones": "points", "Rebounds Milestones": "rebounds",
            "Assists Milestones": "assists", "Total Made Threes Milestones": "threes"},
    "nfl": {"Alternate Passing Yards": "pass_yds", "Alternate Passing Touchdowns": "pass_tds",
            "Alternate Passing Completions": "pass_cmp", "Alternate Receiving Yards": "rec_yds",
            "Alternate Receptions": "receptions", "Alternate Rush Attempts": "rush_att",
            "Alternate Rushing Yards": "rush_yds",
            "Alternate Rushing & Receiving Yards": "rush_rec_yds"},
}
# whole-market ladders, one outcome per player: description regex -> (market, N or None)
_PER_PLAYER = {
    "nba": [(r"^(\d+)\+ Blocks$", "blocks", None), (r"^(\d+)\+ Steals$", "steals", None),
            (r"^(\d+)\+ Pts \+ Reb \+ Ast$", "pts_reb_ast", None),
            (r"^(\d+)\+ Pts \+ Reb$", "pts_reb", None), (r"^(\d+)\+ Pts \+ Ast$", "pts_ast", None),
            (r"^(\d+)\+ Reb \+ Ast$", "reb_ast", None),
            (r"^Player Double Double$", "double_double", 1)],
    "nfl": [(r"^Anytime Touchdown Scorer$", "anytime_td", 1)],
    "nhl": [(r"^Anytime Goalscorer$", "goals", 1),
            (r"^Who Will Score (\d+) Or More Goals$", "goals", None)],
}
_PLAYER_TEAM = re.compile(r"^(?P<player>.+?)\s*\((?P<team>[A-Z0-9]{2,4})\)$")
_N_PLUS = re.compile(r"(\d+(?:\.\d+)?)\+")
_HANDLE = re.compile(r"""['"]([^'"]+)['"]""")

stats = {"unmapped": 0}


def _price(o: dict):
    pr = o.get("price") or {}
    p = parse_american(pr.get("american"))
    if p is None and pr.get("decimal"):
        p = american_from_decimal(pr.get("decimal"))
    return p


def _iso_ms(ms) -> str:
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(ms) / 1000.0))
    except (TypeError, ValueError):
        return None


def _open(o: dict) -> bool:
    return (o.get("status") or "O") == "O"


def parse_event(sport: str, payload, now: float = None) -> list:
    """One event-page payload (a list of groups) -> Offers. Pure."""
    now = time.time() if now is None else now
    out = []
    for grp in payload if isinstance(payload, list) else []:
        for ev in grp.get("events") or []:
            out.extend(_event_offers(sport, ev, now))
    return [o for o in out if o.ok()]


def _event_offers(sport: str, ev: dict, now: float) -> list:
    start = _iso_ms(ev.get("startTime"))
    home = away = None
    for c in ev.get("competitors") or []:
        if c.get("home"):
            home = c.get("name")
        else:
            away = c.get("name")
    eid = str(ev.get("id") or "")
    link = ev.get("link")
    url = f"https://www.bovada.lv/sports{link}" if link else None
    common = dict(book=NAME, sport=sport, home=home, away=away, start=start, event_id=eid,
                  url=url, fetched_at=now)
    # The same market can sit in two display groups (11/23: "Longest Rushing
    # Attempt - Chase Brown (CIN)" under both Rushing Props and Rushing Yards);
    # read each once.
    markets, seen = [], set()
    for dg in ev.get("displayGroups") or []:
        for m in dg.get("markets") or []:
            key = m.get("id") or (m.get("description"), (m.get("period") or {}).get("description"))
            if key in seen:
                continue
            seen.add(key)
            markets.append((dg.get("description"), m))
    out = []
    if sport == "cs2":
        periods = {((m.get("period") or {}).get("description") or "") for _, m in markets}
        best_of_one = not any(p in periods for p in ("Map 2", "Map 3"))
        for _, m in markets:
            desc = (m.get("description") or "").strip()
            if not desc.lower().startswith("total kills - "):
                continue
            period = (m.get("period") or {}).get("description") or ""
            if not (period == "Map 1" or (period == "Game" and best_of_one)):
                stats["unmapped"] += 1
                continue
            name = desc.split(" - ", 1)[1]
            h = _HANDLE.search(name)
            player = h.group(1).strip() if h else name.strip()
            for r in _ou_rungs(m):
                out.append(Offer(market="kills_m1", player=player, book_market=desc, **r, **common))
        return out
    for _, m in markets:
        if (m.get("period") or {}).get("description") != "Game" or m.get("status", "O") != "O":
            continue
        desc = (m.get("description") or "").strip()
        handled = False
        for pat, market, n in _PER_PLAYER.get(sport, []):
            mm = re.match(pat, desc)
            if not mm:
                continue
            handled = True
            n = n if n is not None else int(mm.group(1))
            for oc in m.get("outcomes") or []:
                pt = _PLAYER_TEAM.match((oc.get("description") or "").strip())
                price = _price(oc)
                if not pt or price is None or not _open(oc):
                    continue                 # "Bengals Defense" has no (TEAM): not a player
                out.append(Offer(market=market, player=pt.group("player"), team=pt.group("team"),
                                 line=n - 0.5, over=price, under=None, kind="ladder",
                                 book_market=desc, **common))
            break
        if handled or " - " not in desc:
            continue
        base, rest = desc.split(" - ", 1)
        pt = _PLAYER_TEAM.match(rest.strip())
        if not pt:
            continue                         # team totals, game props
        player, team = pt.group("player"), pt.group("team")
        if base in _OU.get(sport, {}):
            for r in _ou_rungs(m):
                out.append(Offer(market=_OU[sport][base], player=player, team=team,
                                 book_market=desc, **r, **common))
        elif base in _MILESTONE.get(sport, {}):
            for oc in m.get("outcomes") or []:
                nm = _N_PLUS.search(oc.get("description") or "")
                price = _price(oc)
                if not nm or price is None or not _open(oc):
                    continue
                out.append(Offer(market=_MILESTONE[sport][base], player=player, team=team,
                                 line=float(nm.group(1)) - 0.5, over=price, under=None,
                                 kind="ladder", book_market=desc, **common))
        else:
            stats["unmapped"] += 1
    return out


def _implied(a: int) -> float:
    return (-a) / ((-a) + 100.0) if a < 0 else 100.0 / (a + 100.0)


def _ou_rungs(m: dict) -> list:
    """Over/Under outcomes -> [{line, over, under, kind}], one per handicap.

    Bovada packs a player's whole O/U ladder into ONE market (11/23: "Total
    Points O/U - Brandon Miller" carried 17.5 through 25.5, nine pairs). The
    main line is the rung whose two prices are most balanced (closest implied
    probabilities, e.g. 21.5 -110/-120); every other rung is "alt". A single
    pair is simply the main line."""
    by_line = {}
    for oc in m.get("outcomes") or []:
        if not _open(oc):
            continue
        t = (oc.get("type") or "").upper()
        if t not in ("O", "U"):
            continue
        hc = (oc.get("price") or {}).get("handicap")
        try:
            line = float(hc)
        except (TypeError, ValueError):
            continue
        price = _price(oc)
        if price is None:
            continue
        by_line.setdefault(line, {})["over" if t == "O" else "under"] = price
    if not by_line:
        return []
    full = [ln for ln, s in by_line.items() if "over" in s and "under" in s]
    if full:
        main = min(full, key=lambda ln: (abs(_implied(by_line[ln]["over"]) - _implied(by_line[ln]["under"])), ln))
    else:
        main = sorted(by_line)[len(by_line) // 2]
    return [{"line": ln, "over": s.get("over"), "under": s.get("under"),
             "kind": "main" if ln == main else "alt"} for ln, s in sorted(by_line.items())]


_lock = threading.Lock()
_shared = {}            # path -> (fetched at, listing): props and games share it


def _listing(path: str):
    with _lock:
        hit = _shared.get(path)
        if hit and time.time() - hit[0] < SHARED_TTL:
            return hit[1]
    js = get_json(f"{_BASE}/{path}", params={"preMatchOnly": "true", "lang": "en"},
                  min_interval=_MIN_INTERVAL)
    with _lock:
        _shared[path] = (time.time(), js)
    return js


_GAME_MARKETS = {"Moneyline": "moneyline", "Point Spread": "spread", "Puck Line": "spread",
                 "Run Line": "spread", "Game Spread": "spread", "Total": "total"}
# the full-game period: "Game" for the team sports and esports, "Match" for tennis
_FULL_PERIOD = ("Game", "Match")
_NOVELTY = re.compile(r"^(home|away)\b", re.I)          # "Home Goals" / "Away Goals"


def _spread_rung(m: dict):
    """A spread market -> (home line, home price, away price), the most balanced
    pair when the market carries more than one."""
    by = {}
    for oc in m.get("outcomes") or []:
        if not _open(oc):
            continue
        t = (oc.get("type") or "").upper()
        try:
            hc = float((oc.get("price") or {}).get("handicap"))
        except (TypeError, ValueError):
            continue
        price = _price(oc)
        if price is None or t not in ("H", "A"):
            continue
        home_line = hc if t == "H" else -hc
        by.setdefault(home_line, {})["home" if t == "H" else "away"] = price
    full = [ln for ln, s in by.items() if "home" in s and "away" in s]
    if not full:
        return None
    ln = min(full, key=lambda x: (abs(_implied(by[x]["home"]) - _implied(by[x]["away"])), x))
    return ln, by[ln]["home"], by[ln]["away"]


def parse_games(sport: str, listing, now: float = None) -> list:
    """The sport listing's "Game Lines" (period Game) -> GameLines. Pure."""
    now = time.time() if now is None else now
    horizon = now + _HORIZON_H.get(sport, 36) * 3600
    out = []
    for grp in listing if isinstance(listing, list) else []:
        for ev in grp.get("events") or []:
            try:
                t = float(ev.get("startTime")) / 1000.0
            except (TypeError, ValueError):
                continue
            if ev.get("live") or not (now < t <= horizon):
                continue
            home = away = None
            for c in ev.get("competitors") or []:
                if c.get("home"):
                    home = c.get("name")
                else:
                    away = c.get("name")
            if not home or not away or _NOVELTY.match(home) or _NOVELTY.match(away):
                continue
            link = ev.get("link")
            common = dict(book=NAME, sport=sport, home=home, away=away, start=_iso_ms(ev.get("startTime")),
                          event_id=str(ev.get("id") or ""),
                          url=f"https://www.bovada.lv/sports{link}" if link else None, fetched_at=now)
            seen = set()
            for dg in ev.get("displayGroups") or []:
                if dg.get("description") != "Game Lines":
                    continue
                for m in dg.get("markets") or []:
                    market = _GAME_MARKETS.get((m.get("description") or "").strip())
                    period = m.get("period") or {}
                    if not market or market in seen or period.get("description") not in _FULL_PERIOD:
                        continue                 # halves, quarters, sets, CS2 "Map 1" round lines
                    if period.get("main") is False or m.get("status", "O") != "O":
                        continue
                    g = None
                    if market == "moneyline":
                        side = {}
                        for oc in m.get("outcomes") or []:
                            t = (oc.get("type") or "").upper()
                            if _open(oc) and t in ("H", "A"):
                                side["home" if t == "H" else "away"] = _price(oc)
                        g = GameLine(market="moneyline", home_price=side.get("home"),
                                     away_price=side.get("away"), **common)
                    elif market == "spread":
                        r = _spread_rung(m)
                        if r:
                            g = GameLine(market="spread", line=r[0], home_price=r[1], away_price=r[2], **common)
                    else:
                        rungs = [r for r in _ou_rungs(m) if r["kind"] == "main"]
                        if rungs:
                            r = rungs[0]
                            g = GameLine(market="total", line=r["line"], over=r["over"], under=r["under"],
                                         **common)
                    if g is not None and g.ok():
                        seen.add(market)
                        out.append(g)
    return out


def fetch_games(sport: str) -> list:
    path = _PATHS.get(sport) or _GAME_PATHS.get(sport)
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
    links = []
    for grp in listing if isinstance(listing, list) else []:
        for ev in grp.get("events") or []:
            try:
                t = float(ev.get("startTime")) / 1000.0
            except (TypeError, ValueError):
                continue
            if ev.get("live") or not (now < t <= horizon) or not ev.get("link"):
                continue
            if sport != "cs2" and ev.get("type") not in (None, "GAMEEVENT"):
                continue
            links.append(ev["link"])
    out = []
    read = 0
    for link in links[:_MAX_EVENTS]:
        try:
            payload = get_json(f"{_BASE}{link}", params={"lang": "en"}, min_interval=_MIN_INTERVAL)
        except Unavailable as exc:
            if not read:
                raise                        # nothing read at all: the run failed
            stats["partial"] = stats.get("partial", 0) + 1
            stats["last_error"] = f"{sport}: {exc} after {read} of {min(len(links), _MAX_EVENTS)} events"
            break                            # stop asking; keep what was read
        read += 1
        out.extend(parse_event(sport, payload, now=now))
    return out
