"""
FanDuel player-prop prices — FanDuel's line and both prices on the props we
price, for NBA, NFL and tennis (operator 2026-11-03: "the fanduel odds for
where props can be fetched ... shown to end users").

DISPLAY DATA, NEVER A MODEL INPUT. A member sees "FD 24.5 · O -104 / U -128"
beside our own line. Nothing here feeds a projection, a confidence, a
calibration or a pick — the projection is never fitted to the book
(projection-model-independence). It reads FanDuel's public sportsbook API and
returns rows; it writes nothing anywhere.

WHERE THE MARKETS LIVE (probed live 2026-11-03 on the sbapi.nj host with the
book_odds parameter set — the params are the unlock, see src/api/book_odds.py):

  listing  content-managed-page?page=SPORT&eventTypeId=7522   basketball; the NBA is
                                                              competition "NBA" (674 KB;
                                                              the nba custom page is 3 MB
                                                              of futures for the same games)
           content-managed-page?page=CUSTOM&customPageId=nfl  NFL only, competition "NFL"
           content-managed-page?page=SPORT&eventTypeId=2      tennis
  markets  event-page?eventId={id}&tab={tab}

The listing carries one featured market per event, so player props cost one
event-page call per event — per TAB for the NBA, where FanDuel splits the menu
and `popular` carries only the points O/U:

  NBA     tabs player-points, player-rebounds, player-assists, player-threes,
          player-combos. Two-way O/U: PLAYER_{A..}_TOTAL_POINTS ("Jalen Brunson -
          Points", runners "{name} Over" / "{name} Under", line in `handicap`),
          _TOTAL_REBOUNDS, _TOTAL_ASSISTS, _TOTAL_MADE_3_POINT_FIELD_GOALS ("Made
          Threes"), _TOTAL_POINTS_+_REB_+_AST, _TOTAL_POINTS_+_REBOUNDS,
          _TOTAL_POINTS_+_ASSISTS, _TOTAL_REBOUNDS_+_ASSISTS. Ladders:
          TO_SCORE_{N}+_POINTS, TO_RECORD_{N}+_REBOUNDS / _ASSISTS / _PTS_+_REB_+_AST /
          _PTS_+_REB / _PTS_+_AST / _REB_+_AST, {N}+_MADE_THREES — one runner per
          player, one price each. Runners carry teamAbbr.
  NFL     tab popular — it carries every passing / rushing / receiving O/U and
          alt ladder the three props tabs do (checked market-for-market on
          JAX @ BAL). PLAYER_X_PASSING_YARDS_{LOW,MEDIUM,HIGH} ("Bo Nix - Passing
          Yds"), _RUSHING_YARDS_*, _RECEIVING_YARDS_*, _RECEPTIONS_* ("Total
          Receptions"); ladders PLAYER_X_ALT_{same}_* ("Jakobi Meyers 25+ Yards").
          The team is only in the runner's secondaryLogo (".../nfl/baltimore_ravens.png").
  tennis  tab popular — without it event-page returns the 4-6 market Player
          Markets card and none of this. MATCH_TOTAL_GAMES ("Over 21.5" / "Under
          21.5", line in the runner NAME), ALTERNATIVE_MATCH_TOTAL_GAMES (a two-way
          rung ladder), PLAYER_A_ACES / PLAYER_B_ACES ("Carlos Alcaraz Aces":
          "Zero", "1+", "3+", ...). Measured on the 11/04 slate: Total Games on 26
          of 44 ATP/WTA matches, 3 of 3 Challengers, 0 of 39 ITF; ace ladders on
          23 of the 44 tour matches, none below. No tab's catalogue carries a
          double-fault market; the parser takes one if it ever appears.

LADDERS. "N+" is one price on "at least N", i.e. OVER N-0.5. A rung is a row
with that line and its over price, under None, one_sided True — a missing side
is never invented. A tennis ace ladder's "Zero" IS the under of 0.5 (it pays on
exactly none), so it pairs with "1+" into a genuine two-way rung.

ROWS. One per (event, player, prop, line):
  {sport, player, player_key, team, opponent, prop, line, over_american,
   under_american, over_decimal, under_decimal, one_sided, sides, market, scope,
   market_type, market_name, market_id, event_id, event_name, competition,
   start_ts, fetched_at, book}
  market  "main"   FanDuel's two-way line for that player and prop
          "alt"    an alternative two-way rung (tennis Alternative Total Games)
          "ladder" an "N+" rung, normally one-sided
  scope   "player", or "match" for tennis Total Games — emitted once under EACH
          player so a lookup by either name finds it.
  prop    our keys: nba pts/reb/ast/fg3m/pra/pr/pa/ra (nba.props), nfl
          receptions/receiving_yards/rush_yards/pass_yards (nfl.props.SUPPORTED),
          tennis "Total Games"/"Aces"/"Double Faults".
  player_key is nba.client._norm_name — accents stripped, lower case, periods
  and apostrophes dropped, Jr./Sr./II-V removed, initials joined (P.J. -> pj).
  start_ts / fetched_at are epoch seconds (UTC).

props(sport, date) returns the COMPACT view by default: the main line for every
player and prop that has one, and every rung where a ladder is all FanDuel
offers (tennis aces). alt=True returns every rung too (6,800 NBA rows on the
14-game 11/04 slate against 1,160 compact — the reason it is not the default).

TRAFFIC. Fetched only when asked (no background loop), direct with curl_cffi
chrome124 and NO User-Agent header (curl-cffi-never-override-ua), never through
the residential proxy (FanDuel 403s its exit IPs, book_odds). Each (event, tab)
read is cached in-process for TTL (7 min); requests are paced (MIN_INTERVAL
between starts, WORKERS in flight); a 403 or 429 opens a breaker that backs off
60 s doubling to 15 min, and the last good read is served for up to 30 min
meanwhile. A slate costs: NBA 1 + 5 x games, NFL 1 + games in the next 7 days,
tennis 1 + singles matches in the next 30 h (11/04: NBA 71 reads in 10.5 s,
tennis 87 in 12.9 s, NFL 16 in 2.2 s; no refusal in ~400 reads).

Never raises: [] on failure, with the reason logged and in status().
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date as _date_t, datetime, timedelta, timezone
from typing import Optional

from .api.book_odds import _BASE as BASE, _PARAMS as PARAMS, _american

logger = logging.getLogger("baseline.fanduel_props")


def _env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return float(default)


ENABLED = (os.getenv("FANDUEL_PROPS_ENABLED", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")
TTL = _env("FANDUEL_PROPS_TTL", 420)            # one (event, tab) read
LISTING_TTL = 300.0                             # the sport's event list
STALE_MAX = 1800.0                              # last good read, served while refused
WORKERS = max(1, int(_env("FANDUEL_PROPS_WORKERS", 3)))
MIN_INTERVAL = max(0.0, _env("FANDUEL_PROPS_MIN_INTERVAL", 0.15))
MAX_EVENTS = max(1, int(_env("FANDUEL_PROPS_MAX_EVENTS", 160)))
TIMEOUT = 25
IMPERSONATE = "chrome124"
BACKOFF_START, BACKOFF_MAX = 60.0, 900.0

# NO User-Agent. curl_cffi's chrome124 profile sends the UA that belongs to its
# TLS fingerprint; setting one ourselves manufactures an impossible client
# (curl-cffi-never-override-ua: it 403'd every Sofascore request once).
_HEADERS = {
    "Accept": "application/json",
    "Accept-Language": "en-US,en;q=0.9",
    "X-Brand": "FANDUEL",
    "X-Currency": "USD",
    "X-Application": "FDBSportsbook",
    "Referer": "https://sportsbook.fanduel.com/",
}

SPORTS = {
    "nba": {"listing": "content-managed-page?page=SPORT&eventTypeId=7522",
            "competition": "NBA", "sep": " @ ",
            "tabs": ("player-points", "player-rebounds", "player-assists",
                     "player-threes", "player-combos"),
            "horizon_h": 30, "grace_s": 120},
    "nfl": {"listing": "content-managed-page?page=CUSTOM&customPageId=nfl",
            "competition": "NFL", "sep": " @ ", "tabs": ("popular",),
            "horizon_h": 24 * 7, "grace_s": 120},
    # Tennis start times slip ("followed by"), so a match whose scheduled time
    # has passed is still read for a few hours; the in-play flags do the rest.
    "tennis": {"listing": "content-managed-page?page=SPORT&eventTypeId=2",
               "competition": None, "sep": " v ", "tabs": ("popular",),
               "horizon_h": 30, "grace_s": 3 * 3600},
}

PROPS = {
    "nba": ("pts", "reb", "ast", "fg3m", "pra", "pr", "pa", "ra"),
    "nfl": ("receptions", "receiving_yards", "rush_yards", "pass_yards"),
    "tennis": ("Total Games", "Aces", "Double Faults"),
}
_PROP_ORDER = {p: i for s in PROPS.values() for i, p in enumerate(s)}
_MARKET_ORDER = {"main": 0, "alt": 1, "ladder": 2}

# Our prop names as callers spell them -> our keys. Squashed (lower case, no
# spaces) so "Pts + Rebs", "Pts+Rebs" and "pts+rebs" are one key. Mirrors
# nba.lines.PP_PROP_MAP / PROP_MAP, nba.props.PROP_LABEL, nfl.lines and
# src.live_board — the books' spellings and our labels.
_PROP_ALIASES = {
    "nba": {
        "pts": "pts", "points": "pts",
        "reb": "reb", "rebounds": "reb", "rebs": "reb",
        "ast": "ast", "assists": "ast", "asts": "ast",
        "fg3m": "fg3m", "3-ptmade": "fg3m", "3-pointersmade": "fg3m", "3ptmade": "fg3m",
        "threepointersmade": "fg3m", "madethrees": "fg3m", "threes": "fg3m",
        "pra": "pra", "pts+rebs+asts": "pra", "pts+reb+ast": "pra",
        "points+rebounds+assists": "pra",
        "pr": "pr", "pts+rebs": "pr", "pts+reb": "pr", "points+rebounds": "pr",
        "pa": "pa", "pts+asts": "pa", "pts+ast": "pa", "points+assists": "pa",
        "ra": "ra", "rebs+asts": "ra", "reb+ast": "ra", "rebounds+assists": "ra",
    },
    "nfl": {
        "receptions": "receptions",
        "receiving_yards": "receiving_yards", "receivingyards": "receiving_yards",
        "recyds": "receiving_yards",
        "rush_yards": "rush_yards", "rushyards": "rush_yards", "rushingyards": "rush_yards",
        "pass_yards": "pass_yards", "passyards": "pass_yards", "passingyards": "pass_yards",
    },
    "tennis": {
        "totalgames": "Total Games", "gamesplayed": "Total Games",
        "aces": "Aces",
        "doublefaults": "Double Faults", "doublefault": "Double Faults",
    },
}

# ── market classification ────────────────────────────────────────────────────
_NBA_OU = [
    (re.compile(r"^PLAYER_[A-Z]+_TOTAL_POINTS$"), "pts"),
    (re.compile(r"^PLAYER_[A-Z]+_TOTAL_REBOUNDS$"), "reb"),
    (re.compile(r"^PLAYER_[A-Z]+_TOTAL_ASSISTS$"), "ast"),
    (re.compile(r"^PLAYER_[A-Z]+_TOTAL_MADE_3_POINT_FIELD_GOALS$"), "fg3m"),
    (re.compile(r"^PLAYER_[A-Z]+_TOTAL_POINTS_\+_REB_\+_AST$"), "pra"),
    (re.compile(r"^PLAYER_[A-Z]+_TOTAL_POINTS_\+_REBOUNDS$"), "pr"),
    (re.compile(r"^PLAYER_[A-Z]+_TOTAL_POINTS_\+_ASSISTS$"), "pa"),
    (re.compile(r"^PLAYER_[A-Z]+_TOTAL_REBOUNDS_\+_ASSISTS$"), "ra"),
]
_NBA_LADDER = [
    (re.compile(r"^TO_SCORE_(\d+)\+_POINTS$"), "pts"),
    (re.compile(r"^TO_RECORD_(\d+)\+_REBOUNDS$"), "reb"),
    (re.compile(r"^TO_RECORD_(\d+)\+_ASSISTS$"), "ast"),
    (re.compile(r"^(\d+)\+_MADE_THREES$"), "fg3m"),
    (re.compile(r"^TO_RECORD_(\d+)\+_PTS_\+_REB_\+_AST$"), "pra"),
    (re.compile(r"^TO_RECORD_(\d+)\+_PTS_\+_REB$"), "pr"),
    (re.compile(r"^TO_RECORD_(\d+)\+_PTS_\+_AST$"), "pa"),
    (re.compile(r"^TO_RECORD_(\d+)\+_REB_\+_AST$"), "ra"),
]
# FanDuel tiers NFL player markets by the player's billing (LOW/MEDIUM/HIGH).
# Anchored, so PLAYER_X_RUSHING_+_RECEIVING_YARDS and the ALT ladders never
# match an O/U pattern.
_TIER = r"(?:_(?:LOW|MEDIUM|HIGH))?$"
_NFL_OU = [
    (re.compile(r"^PLAYER_[A-Z]+_RECEPTIONS" + _TIER), "receptions"),
    (re.compile(r"^PLAYER_[A-Z]+_RECEIVING_YARDS" + _TIER), "receiving_yards"),
    (re.compile(r"^PLAYER_[A-Z]+_RUSHING_YARDS" + _TIER), "rush_yards"),
    (re.compile(r"^PLAYER_[A-Z]+_PASSING_YARDS" + _TIER), "pass_yards"),
]
_NFL_LADDER = [
    (re.compile(r"^PLAYER_[A-Z]+_ALT_RECEPTIONS" + _TIER), "receptions"),
    (re.compile(r"^PLAYER_[A-Z]+_ALT_RECEIVING_YARDS" + _TIER), "receiving_yards"),
    (re.compile(r"^PLAYER_[A-Z]+_ALT_RUSHING_YARDS" + _TIER), "rush_yards"),
    (re.compile(r"^PLAYER_[A-Z]+_ALT_PASSING_YARDS" + _TIER), "pass_yards"),
]
_TENNIS_PLAYER = [
    (re.compile(r"^PLAYER_[A-Z]+_ACES$"), "Aces"),
    (re.compile(r"^PLAYER_[A-Z]+_(?:TOTAL_)?DOUBLE_FAULTS$"), "Double Faults"),
]
_TENNIS_SUFFIX = re.compile(r"\s*-?\s*(?:total\s+)?(?:aces|double\s+faults?)\s*$", re.I)
_OU_NAME = re.compile(r"^(over|under)\s+(\d+(?:\.\d+)?)$", re.I)
_PLUS = re.compile(r"(\d+)\+")
_LOGO = re.compile(r"/([a-z0-9_]+)\.png$", re.I)

# ── state ────────────────────────────────────────────────────────────────────
_listing_cache: dict = {}          # sport -> (at, [event])
_tab_cache: dict = {}              # (event_id, tab) -> (at, [row])
_tab_fail: dict = {}               # (event_id, tab) -> when its last read failed
RETRY_S = 60.0
_status: dict = {}                 # sport -> last sweep summary
_sweep_locks = {s: threading.Lock() for s in SPORTS}
_rate_lock = threading.Lock()
_next_slot = [0.0]
_breaker = {"until": 0.0, "backoff": BACKOFF_START, "trips": 0, "last_status": None}


# ── names, props, teams ──────────────────────────────────────────────────────
_norm_impl = []


def norm_name(s) -> str:
    """The player-name key. ONE implementation — nba.client._norm_name, which
    the NBA board, game logs and injury report already share (accents,
    suffixes, initials). Falls back to src.features._norm (accents and case
    only) when the nba package is not on the path."""
    if not _norm_impl:
        try:
            from nba.client import _norm_name
            _norm_impl.append(_norm_name)
        except Exception:  # noqa: BLE001
            from .features import _norm as _fallback
            _norm_impl.append(lambda x: " ".join(_fallback(x if isinstance(x, str) else "").split()))
    try:
        return _norm_impl[0](s)
    except Exception:  # noqa: BLE001
        return ""


def canon_prop(sport: str, prop) -> Optional[str]:
    """Our prop key for any spelling of it, or None when we do not price it."""
    s = (sport or "").strip().lower()
    key = re.sub(r"\s+", "", str(prop or "").lower())
    return _PROP_ALIASES.get(s, {}).get(key)


def _team_key(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).split())


_team_maps: dict = {}


def _team_index(sport: str) -> dict:
    """{team key: abbreviation} in the codes our boards use (stats.nba.com for
    the NBA, nflverse for the NFL), from nba/nfl.queries.TEAMS."""
    if sport not in _team_maps:
        idx = {}
        try:
            if sport == "nba":
                from nba.queries import TEAMS
                idx = {_team_key(n): a for a, n in TEAMS.items()}
                # FanDuel spells the Clippers out; stats.nba.com says "LA".
                idx[_team_key("Los Angeles Clippers")] = "LAC"
            elif sport == "nfl":
                from nfl.queries import TEAMS
                idx = {_team_key(n): a for a, n in TEAMS.items()}
        except Exception as exc:  # noqa: BLE001 — teams are context, not the price
            logger.info("FANDUEL_PROPS | no %s team map: %s", sport, str(exc)[:80])
        _team_maps[sport] = idx
    return _team_maps[sport]


def _norm_team(sport: str, abbr: str) -> str:
    try:
        if sport == "nba":
            from nba.client import normalize_team
        else:
            from nfl.client import normalize_team
        return normalize_team(abbr)
    except Exception:  # noqa: BLE001
        return str(abbr or "").strip().upper()


def _team_of(sport: str, runner: dict) -> Optional[str]:
    if sport not in ("nba", "nfl"):
        return None
    ab = str(runner.get("teamAbbr") or "").strip()
    if ab:
        return _norm_team(sport, ab)
    m = _LOGO.search(str(runner.get("secondaryLogo") or ""))
    if m:
        return _team_index(sport).get(_team_key(m.group(1).replace("_", " ")))
    return None


def _opponent_team(ctx: dict, team: Optional[str]) -> Optional[str]:
    if not team:
        return None
    idx = _team_index(ctx["sport"])
    a, b = (idx.get(_team_key(x)) for x in ctx["sides"])
    if team == a:
        return b
    if team == b:
        return a
    return None


# ── fetching ─────────────────────────────────────────────────────────────────
def _pace() -> None:
    with _rate_lock:
        now = time.monotonic()
        at = max(now, _next_slot[0])
        _next_slot[0] = at + MIN_INTERVAL
    if at > now:
        time.sleep(at - now)


def _trip(status, path: str) -> None:
    with _rate_lock:
        if time.time() < _breaker["until"]:
            return                       # another worker already tripped it
        _breaker["until"] = time.time() + _breaker["backoff"]
        _breaker["trips"] += 1
        logger.warning("FANDUEL_PROPS | HTTP %s on %s — backing off %.0fs", status,
                       path.split("?")[0], _breaker["backoff"])
        _breaker["backoff"] = min(_breaker["backoff"] * 2.0, BACKOFF_MAX)


def _fetch_json(path: str):
    """One GET of an sbapi path -> (json or None, status). Never raises."""
    if time.time() < _breaker["until"]:
        return None, "backoff"
    try:
        from curl_cffi import requests as cf
    except Exception:  # noqa: BLE001
        return None, "curl_cffi unavailable"
    _pace()
    url = f"{BASE}/{path}{'&' if '?' in path else '?'}{PARAMS}"
    try:
        r = cf.get(url, headers=_HEADERS, impersonate=IMPERSONATE, timeout=TIMEOUT)
    except Exception as exc:  # noqa: BLE001
        return None, f"error: {str(exc)[:80]}"
    _breaker["last_status"] = r.status_code
    if r.status_code in (403, 429):
        _trip(r.status_code, path)
        return None, r.status_code
    if r.status_code != 200:
        return None, r.status_code
    _breaker["backoff"] = BACKOFF_START
    try:
        return r.json(), 200
    except Exception:  # noqa: BLE001
        return None, "bad json"


# ── parsing (pure: payload in, rows out) ─────────────────────────────────────
def _ts(open_date) -> Optional[int]:
    try:
        return int(datetime.strptime(str(open_date)[:19], "%Y-%m-%dT%H:%M:%S")
                   .replace(tzinfo=timezone.utc).timestamp())
    except Exception:  # noqa: BLE001
        return None


def _et():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001
        return timezone(timedelta(hours=-5))


def et_date(ts) -> Optional[str]:
    """The America/New_York calendar date of an epoch timestamp."""
    try:
        return datetime.fromtimestamp(float(ts), _et()).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return None


def _float(x) -> Optional[float]:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _price(r: dict):
    """(decimal, american) for an active, priced runner, else None. FanDuel's
    own American number where it prints one."""
    if (r.get("runnerStatus") or "ACTIVE") != "ACTIVE":
        return None
    wro = r.get("winRunnerOdds") or {}
    dec = _float(((wro.get("trueOdds") or {}).get("decimalOdds") or {}).get("decimalOdds"))
    if dec is None or dec <= 1.0:
        return None
    am = (wro.get("americanDisplayOdds") or {}).get("americanOddsInt")
    if not isinstance(am, (int, float)) or isinstance(am, bool):
        am = _american(dec)
    return (round(dec, 4), int(am) if am is not None else None)


def _event_info(sport: str, raw: dict, comps: dict) -> Optional[dict]:
    """A listed event we read, or None: the sport's own competition (not
    eBasketball, futures, specials), a real fixture ("A @ B" / "A v B"), not
    tennis doubles."""
    cfg = SPORTS[sport]
    name = str(raw.get("name") or "").strip()
    if cfg["sep"] not in name or (sport == "tennis" and "/" in name):
        return None
    comp = comps.get(str(raw.get("competitionId"))) or ""
    if cfg["competition"] and comp != cfg["competition"]:
        return None
    ts = _ts(raw.get("openDate"))
    if ts is None or raw.get("eventId") is None:
        return None
    a, b = (x.strip() for x in name.split(cfg["sep"], 1))
    return {"event_id": int(raw["eventId"]), "event_name": name, "competition": comp,
            "start_ts": ts, "sides": (a, b)}


def _comps(att: dict) -> dict:
    return {str(c.get("competitionId")): c.get("name") or ""
            for c in (att.get("competitions") or {}).values()}


def parse_listing(sport: str, payload: dict) -> list:
    """Every event we would read from a listing page, soonest first."""
    att = (payload or {}).get("attachments") or {}
    comps = _comps(att)
    out = []
    for raw in (att.get("events") or {}).values():
        ev = _event_info(sport, raw, comps)
        if ev:
            out.append(ev)
    out.sort(key=lambda e: (e["start_ts"], e["event_id"]))
    return out


def _row(ctx: dict, *, player: str, prop: str, line: float, over, under, market: str,
         m: dict, team: Optional[str] = None, opponent: Optional[str] = None,
         scope: str = "player") -> Optional[dict]:
    if (over is None and under is None) or not player or line is None:
        return None
    if opponent is None and ctx["sport"] in ("nba", "nfl"):
        opponent = _opponent_team(ctx, team)
    return {
        "sport": ctx["sport"], "player": player, "player_key": norm_name(player),
        "team": team, "opponent": opponent, "prop": prop, "line": float(line),
        "over_american": over[1] if over else None,
        "under_american": under[1] if under else None,
        "over_decimal": over[0] if over else None,
        "under_decimal": under[0] if under else None,
        "one_sided": over is None or under is None,
        "sides": "both" if (over and under) else ("over" if over else "under"),
        "market": market, "scope": scope,
        "market_type": m.get("marketType"), "market_name": m.get("marketName"),
        "market_id": str(m.get("marketId") or ""),
        "event_id": ctx["event_id"], "event_name": ctx["event_name"],
        "competition": ctx["competition"], "start_ts": ctx["start_ts"],
        "fetched_at": ctx["fetched_at"], "book": "fanduel",
    }


def _ou_side(r: dict) -> Optional[str]:
    t = str((r.get("result") or {}).get("type") or "").upper()
    if t in ("OVER", "UNDER"):
        return t.lower()
    nm = str(r.get("runnerName") or "").strip().lower()
    if nm.endswith(" over"):
        return "over"
    if nm.endswith(" under"):
        return "under"
    return None


def _market_player(m: dict) -> str:
    """"Jalen Brunson - Points" -> "Jalen Brunson"; rsplit, so a hyphenated name
    ("Karl-Anthony Towns - Points") survives."""
    nm = str(m.get("marketName") or "")
    if " - " in nm:
        return nm.rsplit(" - ", 1)[0].strip()
    for r in m.get("runners") or []:
        rn = re.sub(r"\s+(over|under)$", "", str(r.get("runnerName") or ""), flags=re.I)
        if rn.strip():
            return rn.strip()
    return ""


def _ou_rows(ctx: dict, prop: str, m: dict) -> list:
    """A two-way player O/U: runners "{name} Over" / "{name} Under", the line in
    handicap. A suspended side leaves a one-sided row, never a guessed price."""
    player = _market_player(m)
    over = under = team = None
    lines = set()
    for r in m.get("runners") or []:
        side = _ou_side(r)
        h = _float(r.get("handicap"))
        if not side or h is None:
            continue
        lines.add(h)
        px = _price(r)
        if side == "over":
            over = px or over
        else:
            under = px or under
        team = team or _team_of(ctx["sport"], r)
    if len(lines) != 1:
        return []                     # no line, or two lines: not one market
    row = _row(ctx, player=player, prop=prop, line=lines.pop(), over=over, under=under,
               market="main", m=m, team=team)
    return [row] if row else []


def _runner_ladder_rows(ctx: dict, prop: str, m: dict, n: int) -> list:
    """NBA "N+" ladder: each runner is a player, one price on at least N."""
    out = []
    for r in m.get("runners") or []:
        px = _price(r)
        name = str(r.get("runnerName") or "").strip()
        if px is None or not name:
            continue
        row = _row(ctx, player=name, prop=prop, line=n - 0.5, over=px, under=None,
                   market="ladder", m=m, team=_team_of(ctx["sport"], r))
        if row:
            out.append(row)
    return out


def _named_ladder_rows(ctx: dict, prop: str, m: dict) -> list:
    """NFL alt ladder: one player per market ("Mark Andrews - Alt Receptions"),
    a rung per runner ("Mark Andrews 3+ Receptions")."""
    player = _market_player(m)
    runners = m.get("runners") or []
    team = next((t for t in (_team_of(ctx["sport"], r) for r in runners) if t), None)
    out = []
    for r in runners:
        hit = _PLUS.search(str(r.get("runnerName") or ""))
        px = _price(r)
        if not hit or px is None:
            continue
        row = _row(ctx, player=player, prop=prop, line=int(hit.group(1)) - 0.5, over=px,
                   under=None, market="ladder", m=m, team=team)
        if row:
            out.append(row)
    return out


def _rung(name: str):
    """(side, line) for a tennis runner: "Over 21.5", "Under 21.5", "3+" (over
    2.5) or "Zero" (under 0.5); (None, None) for anything else."""
    nm = str(name or "").strip()
    hit = _OU_NAME.match(nm)
    if hit:
        return hit.group(1).lower(), float(hit.group(2))
    hit = re.fullmatch(r"(\d+)\+", nm)
    if hit:
        return "over", int(hit.group(1)) - 0.5
    if nm.lower() in ("zero", "0", "none", "no aces", "no double faults"):
        return "under", 0.5
    return None, None


def _rungs(m: dict) -> dict:
    out: dict = {}
    for r in m.get("runners") or []:
        side, line = _rung(r.get("runnerName"))
        px = _price(r)
        if side and px is not None:
            out.setdefault(line, {})[side] = px
    return out


def _tennis_total_rows(ctx: dict, m: dict, market: str) -> list:
    """Match Total Games, emitted under each player (scope "match")."""
    p1, p2 = ctx["sides"]
    out = []
    for line, s in sorted(_rungs(m).items()):
        for me, them in ((p1, p2), (p2, p1)):
            row = _row(ctx, player=me, opponent=them, prop="Total Games", line=line,
                       over=s.get("over"), under=s.get("under"), market=market, m=m,
                       scope="match")
            if row:
                out.append(row)
    return out


def _tennis_pair(ctx: dict, who: str):
    """(player, opponent) as the event names them, for a market's player."""
    p1, p2 = ctx["sides"]
    k = norm_name(who)
    for me, them in ((p1, p2), (p2, p1)):
        if k and norm_name(me) == k:
            return me, them
    last = (k.split() or [""])[-1]
    hits = [(me, them) for me, them in ((p1, p2), (p2, p1))
            if last and (norm_name(me).split() or [""])[-1] == last]
    if len(hits) == 1:
        return hits[0]
    return (who or None), None


def _tennis_player_rows(ctx: dict, prop: str, m: dict) -> list:
    """Per-player aces / double faults: an "N+" ladder ("Zero" = under 0.5), or
    a two-way O/U if FanDuel ever posts one (then it is the main line)."""
    who = _TENNIS_SUFFIX.sub("", str(m.get("marketName") or "")).strip()
    player, opponent = _tennis_pair(ctx, who)
    if not player:
        return []
    rungs = _rungs(m)
    names = [str(r.get("runnerName") or "") for r in m.get("runners") or []]
    two_way = len(rungs) == 1 and names and all(_OU_NAME.match(n.strip()) for n in names)
    out = []
    for line, s in sorted(rungs.items()):
        row = _row(ctx, player=player, opponent=opponent, prop=prop, line=line,
                   over=s.get("over"), under=s.get("under"),
                   market="main" if two_way else "ladder", m=m)
        if row:
            out.append(row)
    return out


def _market_rows(ctx: dict, m: dict) -> list:
    sport = ctx["sport"]
    mt = str(m.get("marketType") or "")
    if sport == "nba":
        for rx, prop in _NBA_OU:
            if rx.match(mt):
                return _ou_rows(ctx, prop, m)
        for rx, prop in _NBA_LADDER:
            hit = rx.match(mt)
            if hit:
                return _runner_ladder_rows(ctx, prop, m, int(hit.group(1)))
    elif sport == "nfl":
        for rx, prop in _NFL_OU:
            if rx.match(mt):
                return _ou_rows(ctx, prop, m)
        for rx, prop in _NFL_LADDER:
            if rx.match(mt):
                return _named_ladder_rows(ctx, prop, m)
    elif sport == "tennis":
        if mt == "MATCH_TOTAL_GAMES":
            return _tennis_total_rows(ctx, m, "main")
        if mt == "ALTERNATIVE_MATCH_TOTAL_GAMES":
            return _tennis_total_rows(ctx, m, "alt")
        for rx, prop in _TENNIS_PLAYER:
            if rx.match(mt):
                return _tennis_player_rows(ctx, prop, m)
    return []


def parse_event(sport: str, payload: dict, event: Optional[dict] = None,
                fetched_at: Optional[int] = None) -> list:
    """Rows from one event-page payload. Pre-match only: an event or market in
    play, or a market not OPEN, contributes nothing. `event` is the listing's
    entry; without it the payload's own event is used (and must pass the same
    competition filter)."""
    att = (payload or {}).get("attachments") or {}
    evs = att.get("events") or {}
    raw = None
    if event:
        raw = evs.get(str(event["event_id"])) or evs.get(event["event_id"])
    elif evs:
        raw = next(iter(evs.values()))
    if event is None:
        event = _event_info(sport, raw or {}, _comps(att))
        if event is None:
            return []
    if raw and raw.get("inPlay"):
        return []
    ctx = dict(event, sport=sport,
               fetched_at=int(fetched_at if fetched_at is not None else time.time()))
    out = []
    for m in (att.get("markets") or {}).values():
        if m.get("inPlay") or (m.get("marketStatus") or "OPEN") != "OPEN":
            continue
        if m.get("eventId") is not None and str(m.get("eventId")) != str(ctx["event_id"]):
            continue
        try:
            out.extend(_market_rows(ctx, m))
        except Exception as exc:  # noqa: BLE001 — one odd market never costs the event
            logger.info("FANDUEL_PROPS | skipped market %s: %s", m.get("marketId"),
                        str(exc)[:80])
    return out


# ── the sweep ────────────────────────────────────────────────────────────────
def _note(sport: str, **kw) -> None:
    _status[sport] = dict(_status.get(sport) or {}, **kw)


def _listing(sport: str):
    """(events or None, served_from). A failed read serves the last good
    listing for up to STALE_MAX."""
    hit = _listing_cache.get(sport)
    now = time.time()
    if hit and now - hit[0] < LISTING_TTL:
        return hit[1], "cache"
    data, st = _fetch_json(SPORTS[sport]["listing"])
    if data is None:
        if hit and now - hit[0] < STALE_MAX:
            logger.warning("FANDUEL_PROPS | %s listing refused (%s) — serving the one "
                           "read %.0fs ago", sport, st, now - hit[0])
            return hit[1], f"stale ({st})"
        logger.warning("FANDUEL_PROPS | %s listing unavailable: %s", sport, st)
        return None, f"listing unavailable ({st})"
    events = parse_listing(sport, data)
    _listing_cache[sport] = (now, events)
    return events, "fetched"


def _select(sport: str, events: list, day: Optional[str], now: Optional[float] = None) -> list:
    cfg = SPORTS[sport]
    now = time.time() if now is None else now
    lo = now - cfg["grace_s"]
    if day:
        sel = [e for e in events if e["start_ts"] > lo and et_date(e["start_ts"]) == day]
    else:
        hi = now + cfg["horizon_h"] * 3600
        sel = [e for e in events if lo < e["start_ts"] <= hi]
    return sel[:MAX_EVENTS]


def _load_tab(sport: str, ev: dict, tab: str):
    data, st = _fetch_json(f"event-page?eventId={ev['event_id']}&tab={tab}")
    if data is None:
        _tab_fail[(ev["event_id"], tab)] = time.time()
        return st
    now = time.time()
    _tab_cache[(ev["event_id"], tab)] = (now, parse_event(sport, data, ev, int(now)))
    _tab_fail.pop((ev["event_id"], tab), None)
    return 200


def _purge() -> None:
    cut = time.time() - STALE_MAX
    for k in [k for k, v in list(_tab_cache.items()) if v[0] < cut]:
        _tab_cache.pop(k, None)
    for k in [k for k, v in list(_tab_fail.items()) if v < cut]:
        _tab_fail.pop(k, None)


def _sweep(sport: str, events: list) -> None:
    """Fetch every (event, tab) not fresh in the cache. Serialised per sport, so
    two readers at once cost one sweep. A read that failed is not retried for
    RETRY_S (a delisted event 404s on every call otherwise)."""
    tabs = SPORTS[sport]["tabs"]
    t0 = time.time()
    fresh, waiting, need = [], [], []
    for e in events:
        for t in tabs:
            k = (e["event_id"], t)
            if (_tab_cache.get(k) or (0.0, None))[0] > t0 - TTL:
                fresh.append(k)
            elif _tab_fail.get(k, 0.0) > t0 - RETRY_S:
                waiting.append(k)
            else:
                need.append((e, t))
    results = []
    if need:
        with ThreadPoolExecutor(max_workers=min(WORKERS, len(need))) as ex:
            results = list(ex.map(lambda et: _load_tab(sport, et[0], et[1]), need))
    failed = [r for r in results if r != 200]
    _purge()
    now = time.time()
    # Reads the answer has NO data for (never read, or older than STALE_MAX) —
    # the number that says how complete a response is, whatever this call fetched.
    missing = sum(1 for e in events for t in tabs
                  if now - (_tab_cache.get((e["event_id"], t)) or (0.0, None))[0] > STALE_MAX)
    _note(sport, swept_at=int(now), events=len(events), reads=len(events) * len(tabs),
          fetched=len(results) - len(failed), cached=len(fresh), waiting=len(waiting),
          failed=len(failed), missing=missing,
          refused=any(r in (403, 429, "backoff") for r in failed),
          seconds=round(now - t0, 1))
    if need:
        logger.info("FANDUEL_PROPS | %s | %d events, %d reads (%d fetched, %d failed) in %.1fs",
                    sport, len(events), len(need), len(results) - len(failed), len(failed),
                    time.time() - t0)
    if failed:
        logger.warning("FANDUEL_PROPS | %s | %d reads failed: %s", sport, len(failed),
                       sorted({str(r) for r in failed})[:5])


def _day(date) -> Optional[str]:
    if date is None or date == "":
        return None
    if isinstance(date, datetime):
        return date.strftime("%Y-%m-%d")
    if isinstance(date, _date_t):
        return date.strftime("%Y-%m-%d")
    s = str(date).strip()
    datetime.strptime(s, "%Y-%m-%d")       # ValueError on anything else
    return s


def _rows(sport: str, day: Optional[str]) -> list:
    """Every cached row (ladders included) for the selected events, refreshing
    what has expired. The cache's own dicts — callers copy before handing out."""
    with _sweep_locks[sport]:
        events, served = _listing(sport)
        if events is None:
            _note(sport, available=False, reason=served)
            return []
        sel = _select(sport, events, day)
        _sweep(sport, sel)
    now = time.time()
    rows, seen = [], set()
    for e in sel:
        for t in SPORTS[sport]["tabs"]:
            hit = _tab_cache.get((e["event_id"], t))
            if not hit or now - hit[0] > STALE_MAX:
                continue
            for r in hit[1]:
                k = (r["event_id"], r["market_id"], r["player_key"], r["prop"], r["line"])
                if k not in seen:
                    seen.add(k)
                    rows.append(r)
    _note(sport, available=True, reason=served, rows=len(rows), date=day)
    return rows


def _compact(rows: list) -> list:
    """The main line where FanDuel has one; every rung where it has only a ladder."""
    has_main = {(r["event_id"], r["player_key"], r["prop"]) for r in rows if r["market"] == "main"}
    return [r for r in rows if r["market"] == "main"
            or (r["event_id"], r["player_key"], r["prop"]) not in has_main]


def _sort_key(r: dict):
    return (r["start_ts"], r["event_id"], r["player_key"], _PROP_ORDER.get(r["prop"], 99),
            _MARKET_ORDER.get(r["market"], 9), r["line"])


def props(sport: str, date=None, alt: bool = False) -> list:
    """FanDuel's prop rows for one sport — see the module docstring for the row.

    date  an ET calendar date ("YYYY-MM-DD", a date or a datetime): events
          starting that day. None: every event in the sport's window (NBA and
          tennis the next 30 h, NFL the next 7 days).
    alt   False (default): the compact view — the main line for each player and
          prop, and every rung where a ladder is all FanDuel offers. True: every
          alternative and ladder rung as well.

    Never raises; [] on failure, the reason logged and kept in status()."""
    s = (sport or "").strip().lower()
    if s not in SPORTS:
        logger.warning("FANDUEL_PROPS | unknown sport %r", sport)
        return []
    if not ENABLED:
        _note(s, available=False, reason="disabled (FANDUEL_PROPS_ENABLED=0)")
        return []
    try:
        day = _day(date)
    except (TypeError, ValueError):
        logger.warning("FANDUEL_PROPS | bad date %r (want YYYY-MM-DD)", date)
        return []
    try:
        rows = _rows(s, day)
        if not alt:
            rows = _compact(rows)
        return [dict(r) for r in sorted(rows, key=_sort_key)]
    except Exception as exc:  # noqa: BLE001 — display data, never a dependency
        logger.warning("FANDUEL_PROPS | %s failed: %s", s, str(exc)[:160])
        _note(s, available=False, reason=f"error: {str(exc)[:120]}")
        return []


# ── matching our lines ───────────────────────────────────────────────────────
def _p_over(r: dict) -> float:
    if r.get("over_decimal"):
        return 1.0 / float(r["over_decimal"])
    if r.get("under_decimal"):
        return 1.0 - 1.0 / float(r["under_decimal"])
    return 0.5


def _candidates(rows: list, player: str) -> list:
    """Rows for this player: the exact name key, else ONE player sharing the
    surname and first initial ("Nic Claxton" / "Nicolas Claxton") — never a
    surname alone, which would pair the wrong Smith."""
    key = norm_name(player)
    if not key:
        return []
    exact = [r for r in rows if r["player_key"] == key]
    if exact:
        return exact
    toks = key.split()
    if len(toks) < 2:
        return []
    loose = []
    for r in rows:
        t = r["player_key"].split()
        if len(t) >= 2 and t[-1] == toks[-1] and t[0][:1] == toks[0][:1]:
            loose.append(r)
    return loose if len({r["player_key"] for r in loose}) == 1 else []


def _pick(cands: list, line, start_ts) -> Optional[dict]:
    """FanDuel's row for one of our lines among one player's rows for one prop."""
    if not cands:
        return None
    starts = {}
    for r in cands:
        starts.setdefault(r["event_id"], r["start_ts"])
    if len(starts) > 1:              # a back-to-back, or a rematch: the right game
        if isinstance(start_ts, (int, float)):
            eid = min(starts, key=lambda e: abs(starts[e] - float(start_ts)))
        else:
            eid = min(starts, key=lambda e: starts[e])
        cands = [r for r in cands if r["event_id"] == eid]
    has_line = isinstance(line, (int, float)) and not isinstance(line, bool)
    mains = [r for r in cands if r["market"] == "main"]
    if mains:
        # FanDuel's own line, even when it differs from ours: showing an alt
        # rung at our number as "FanDuel's line" would misstate the market.
        best = (min(mains, key=lambda r: abs(r["line"] - float(line))) if has_line
                else mains[0])
    elif has_line:
        best = min(cands, key=lambda r: (abs(r["line"] - float(line)), r["one_sided"],
                                         abs(_p_over(r) - 0.5)))
    else:
        pool = [r for r in cands if not r["one_sided"]] or cands
        best = min(pool, key=lambda r: abs(_p_over(r) - 0.5))
    out = dict(best)
    equal = has_line and abs(best["line"] - float(line)) < 1e-9
    exact_alt = None
    if has_line and not equal:
        alts = [r for r in cands if r is not best and abs(r["line"] - float(line)) < 1e-9]
        alts.sort(key=lambda r: (r["one_sided"], _MARKET_ORDER.get(r["market"], 9)))
        exact_alt = dict(alts[0]) if alts else None
    out.update(our_line=(float(line) if has_line else None),
               line_equal=(equal if has_line else None),
               line_diff=(round(best["line"] - float(line), 2) if has_line else None),
               exact_alt=exact_alt)
    return out


def match_many(sport: str, lines: list, date=None) -> list:
    """match() for many lines on one read of the slate. `lines` holds dicts
    {player, prop, line?, opponent?, start_ts?}; the answer is aligned with it,
    None where FanDuel has nothing. Never raises."""
    s = (sport or "").strip().lower()
    out = [None] * len(lines or [])
    try:
        if s not in SPORTS or not lines:
            return out
        rows = _rows(s, _day(date)) if ENABLED else []
        by_prop: dict = {}
        for r in rows:
            by_prop.setdefault(r["prop"], []).append(r)
        for i, q in enumerate(lines):
            p = canon_prop(s, (q or {}).get("prop"))
            if not p or not (q or {}).get("player"):
                continue
            cands = _candidates(by_prop.get(p, []), q["player"])
            opp = q.get("opponent")
            if opp and cands:
                ok = norm_name(opp)
                narrowed = [r for r in cands if r.get("opponent") and
                            (norm_name(r["opponent"]) == ok
                             or str(r["opponent"]).upper() == str(opp).strip().upper())]
                cands = narrowed or cands
            out[i] = _pick(cands, q.get("line"), q.get("start_ts"))
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("FANDUEL_PROPS | match failed (%s): %s", s, str(exc)[:160])
        return out


def match(sport: str, player: str, prop, line=None, date=None, opponent=None,
          start_ts=None) -> Optional[dict]:
    """FanDuel's row for one of our lines, or None when FanDuel does not price it.

    The row is FanDuel's MAIN line for that player and prop when there is one
    (nearest to ours if, rarely, there are several); for a ladder-only prop
    (tennis aces) the rung nearest our line. Added keys:
      our_line    the line asked about (None when none was given)
      line_equal  True when FanDuel's line is ours
      line_diff   FanDuel's line minus ours
      exact_alt   when the lines differ, FanDuel's alt / ladder row AT our line
                  (often one-sided), else None
    `opponent` (tennis: the other player; NBA/NFL: the team code) and
    `start_ts` pick the right game when a player has two. Never raises."""
    return match_many(sport, [{"player": player, "prop": prop, "line": line,
                               "opponent": opponent, "start_ts": start_ts}], date)[0]


# ── reporting ────────────────────────────────────────────────────────────────
def oldest_fetch(rows: list) -> Optional[int]:
    """When the oldest row in a response was read from FanDuel (epoch s)."""
    ts = [r.get("fetched_at") for r in rows or [] if isinstance(r.get("fetched_at"), (int, float))]
    return int(min(ts)) if ts else None


def slate_dates(sport: str) -> list:
    """The ET dates FanDuel lists events for in the sport's window, soonest
    first — what a "next slate" is. Reads the cached listing."""
    s = (sport or "").strip().lower()
    if s not in SPORTS:
        return []
    try:
        with _sweep_locks[s]:
            events, _ = _listing(s)
        cfg = SPORTS[s]
        lo = time.time() - cfg["grace_s"]
        return sorted({et_date(e["start_ts"]) for e in (events or []) if e["start_ts"] > lo})
    except Exception:  # noqa: BLE001
        return []


def status(sport: Optional[str] = None) -> dict:
    """The last sweep per sport, the breaker and the cache size."""
    br = {"open": time.time() < _breaker["until"],
          "until": int(_breaker["until"]) if _breaker["until"] else None,
          "trips": _breaker["trips"], "last_status": _breaker["last_status"]}
    if sport:
        return dict(_status.get((sport or "").strip().lower()) or {}, breaker=br)
    return {"enabled": ENABLED, "ttl": TTL, "workers": WORKERS, "min_interval": MIN_INTERVAL,
            "cached_reads": len(_tab_cache), "sports": dict(_status), "breaker": br}
