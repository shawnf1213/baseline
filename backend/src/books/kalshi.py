"""
Kalshi player-prop markets (FREEZE_LOG 104) — an exchange, so a YES price is
what a buyer pays right now, not a bookmaker's quote.

SOURCE. The public trade API, read-only, plain requests (probed 11/23):

    /trade-api/v2/markets?series_ticker=KXNBAPTS&status=open&limit=1000[&cursor=]

One series per prop (KXNBAPTS points, KXNBAREB, KXNFLRECYDS, ...), each market
one player at one threshold: title "Nate Ament: 15+ points", strike_type
"greater", floor_strike 14.5. That is a one-sided "N+" rung: line =
floor_strike, kind "ladder", over = the YES ask converted with
american_from_prob, under None. A market with no ask (nobody selling YES) is
skipped — there is no price to show.

Kalshi's markets carry no reliable start time (occurrence_datetime is the
expected end of the game), so `start` stays None; event_id is the event
ticker, e.g. KXNBAPTS-26NOV23MILTOR.
"""
from __future__ import annotations

import time

from .http import get_json
from .schema import Offer, american_from_prob

NAME = "kalshi"
LABEL = "Kalshi"
KIND = "exchange"
SPORTS = ("nba", "nfl", "nhl", "wnba")

_BASE = "https://api.elections.kalshi.com/trade-api/v2"
_MAX_PAGES = 3
_SERIES = {
    "nba": {"KXNBAPTS": "points", "KXNBAREB": "rebounds", "KXNBAAST": "assists",
            "KXNBA3PT": "threes", "KXNBAPR": "pts_reb", "KXNBAPA": "pts_ast",
            "KXNBARA": "reb_ast", "KXNBAPRA": "pts_reb_ast", "KXNBASTL": "steals",
            "KXNBABLK": "blocks", "KXNBASTOCK": "stl_blk", "KXNBA2D": "double_double"},
    "nfl": {"KXNFLPASSYDS": "pass_yds", "KXNFLPASSTDS": "pass_tds", "KXNFLPASSATT": "pass_att",
            "KXNFLPASSCOMP": "pass_cmp", "KXNFLPASSINT": "ints", "KXNFLRECYDS": "rec_yds",
            "KXNFLREC": "receptions", "KXNFLANYTD": "anytime_td"},
    "nhl": {"KXNHLPTS": "hockey_points", "KXNHLAST": "hockey_assists", "KXNHLGOAL": "goals",
            "KXNHLSAVES": "saves"},
    "wnba": {"KXWNBAPTS": "points", "KXWNBAREB": "rebounds", "KXWNBAAST": "assists",
             "KXWNBA3PT": "threes"},
}

stats = {"unmapped": 0}


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _line(m: dict, market: str):
    st = (m.get("strike_type") or "").lower()
    fs = _f(m.get("floor_strike"))
    if fs is not None:
        if st == "greater":
            return fs
        if st == "greater_or_equal":
            return fs - 0.5
        return None
    if market in ("anytime_td", "double_double", "goals"):
        return 0.5                           # a yes/no "will he" market is the 1+ rung
    return None


def _player(m: dict) -> str:
    for k in ("yes_sub_title", "title"):
        s = (m.get(k) or "").strip()
        if ":" in s:
            return s.split(":", 1)[0].strip()
    return ""


def parse(sport: str, market: str, markets: list, now: float = None) -> list:
    """One series' markets -> Offers. Pure; tests call it on fixtures."""
    now = time.time() if now is None else now
    out = []
    for m in markets or []:
        if (m.get("status") or "active") not in ("active", "open"):
            continue
        ask = _f(m.get("yes_ask_dollars"))
        if ask is None and m.get("yes_ask") is not None:
            ask = _f(m.get("yes_ask")) / 100.0 if _f(m.get("yes_ask")) is not None else None
        if ask is None or not 0.0 < ask < 1.0:
            continue
        line = _line(m, market)
        player = _player(m)
        if line is None or not player:
            stats["unmapped"] += 1
            continue
        out.append(Offer(book=NAME, sport=sport, market=market, player=player, line=line,
                         over=american_from_prob(ask), under=None, kind="ladder",
                         event_id=m.get("event_ticker"), book_market=m.get("ticker"),
                         fetched_at=now))
    return [o for o in out if o.ok()]


def fetch(sport: str) -> list:
    out = []
    now = time.time()
    for series, market in _SERIES.get(sport, {}).items():
        cursor = None
        for _ in range(_MAX_PAGES):
            params = {"series_ticker": series, "status": "open", "limit": 1000}
            if cursor:
                params["cursor"] = cursor
            js = get_json(f"{_BASE}/markets", params=params)
            out.extend(parse(sport, market, js.get("markets") or [], now=now))
            cursor = js.get("cursor")
            if not cursor or not js.get("markets"):
                break
    return out
