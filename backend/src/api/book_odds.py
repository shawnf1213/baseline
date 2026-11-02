"""
Sportsbook odds for tennis, scoped to matches already on a DFS board.

WHY THIS EXISTS: PrizePicks and Underdog are pick'em, not a market. Their lines
sit at .5 with a fixed payout, chosen to split action — they are not prices, and
they carry no probability. A sportsbook posts a flat number with juice on both
sides, and de-vigging that gives a real market probability to anchor against.
Every prop we model is currently compared to a pick'em line as if it were a
market estimate; this module is what makes a genuine comparison possible.

FANDUEL, DIRECT, NO PROXY. The July research recorded FanDuel as rejecting the
TLS handshake outright. That is no longer true with curl_cffi browser
impersonation — and the residential proxy makes it WORSE (exit IPs get 403 while
direct gets 200), so this deliberately does not use the proxy pool that
sofascore_client routes through.

THE PARAMS ARE THE UNLOCK, not the host. The obvious
`?page=CUSTOM&customPageId=tennis&_ak=...` form returns {"error":true} from every
US state host, which is exactly what made this look blocked. The full parameter
set below works, and eventTypeId=2 is tennis (FanDuel inherits Betfair's
taxonomy via Flutter; 6423 is American Football).

SCOPED TO THE DFS BOARD ON PURPOSE. The sport-level page returns only ONE
featured market per event, so reading a match's real market set costs a call per
event. Walking all ~86 tennis events every scan would be ~86 calls for props we
never price. Callers pass the players already on the PrizePicks/Underdog board,
so the fan-out is bounded by the board, not by the tour.
"""
from __future__ import annotations

import logging
import os
import re
import time
from typing import Optional

logger = logging.getLogger(__name__)

_AK = os.getenv("FANDUEL_AK", "FhMFpcPWXMeyZxOx").strip()
_REGION = os.getenv("FANDUEL_REGION", "nj").strip().lower()
_BASE = f"https://sbapi.{_REGION}.sportsbook.fanduel.com/api"
_TENNIS_EVENT_TYPE = 2

_PARAMS = (
    "betexRegion=GBR&capiJurisdiction=intl&currencyCode=USD&exchangeLocale=en_US"
    "&includePrices=true&language=en&priceHistory=1&regionCode=" + _REGION.upper()
    + "&_ak=" + _AK + "&timezone=America%2FNew_York"
)
_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "application/json",
    "Accept-Language": "en-US,en;q=0.9",
    "X-Brand": "FANDUEL",
    "X-Currency": "USD",
    "X-Application": "FDBSportsbook",
    "Referer": "https://sportsbook.fanduel.com/",
}

BOARD_TTL = 300      # the board moves slowly; a scan re-reads it many times
EVENT_TTL = 120      # per-match prices move faster
_cache: dict = {}

ENABLED = os.getenv("BOOK_ODDS_ENABLED", "1").strip() not in ("0", "false", "False")


def _cached(key: str, ttl: int):
    hit = _cache.get(key)
    if hit and (time.time() - hit[0]) < ttl:
        return hit[1]
    return None


def _store(key: str, value):
    _cache[key] = (time.time(), value)
    return value


def _get(url: str, timeout: int = 25) -> Optional[dict]:
    """One GET with browser TLS impersonation. Returns None on any failure —
    book odds are an ENRICHMENT, never a dependency: a projection that already
    works without them must not start failing because a book is unreachable."""
    try:
        from curl_cffi import requests as cf
    except Exception:  # noqa: BLE001
        logger.warning("book_odds: curl_cffi unavailable")
        return None
    try:
        r = cf.get(url, headers=_HEADERS, impersonate="chrome124", timeout=timeout)
        if r.status_code != 200:
            logger.info("book_odds: HTTP %s for %s", r.status_code, url.split("?")[0])
            return None
        return r.json()
    except Exception:  # noqa: BLE001
        logger.info("book_odds: fetch failed for %s", url.split("?")[0], exc_info=False)
        return None


def _norm(s: str) -> str:
    """Reuse the canonical normalizer rather than add another. Four near-identical
    ones already exist in this codebase and they drift; this is not a fifth."""
    from ..features import _norm as canonical
    return canonical(s or "")


def _last(s: str) -> str:
    parts = _norm(s).split()
    return parts[-1] if parts else ""


def fetch_board() -> list:
    """Every tennis event FanDuel has up, with its featured market only."""
    if not ENABLED:
        return []
    c = _cached("board", BOARD_TTL)
    if c is not None:
        return c
    d = _get(f"{_BASE}/content-managed-page?page=SPORT"
             f"&eventTypeId={_TENNIS_EVENT_TYPE}&{_PARAMS}", timeout=30)
    events = list(((d or {}).get("attachments") or {}).get("events", {}).values())
    logger.info("book_odds: board has %d tennis events", len(events))
    return _store("board", events)


def find_event(player: str, opponent: str) -> Optional[dict]:
    """Match our two players to a FanDuel event.

    Joined on BOTH surnames, unordered. FanDuel names events "A v B" but which
    player is A is theirs to decide, and a single-surname match would happily
    pair the wrong Fernandez. Doubles events carry a "/" and are skipped — we
    never price them, and their names collide with singles surnames.
    """
    if not player or not opponent:
        return None
    pl, ol = _last(player), _last(opponent)
    if not pl or not ol:
        return None
    for e in fetch_board():
        name = str(e.get("name") or "")
        if "/" in name:
            continue
        n = _norm(name)
        if pl in n and ol in n:
            return e
    return None


def _american(decimal_price) -> Optional[int]:
    """Decimal -> American, because that is how a book line is read."""
    try:
        d = float(decimal_price)
    except (TypeError, ValueError):
        return None
    if d <= 1.0:
        return None
    return int(round((d - 1.0) * 100)) if d >= 2.0 else int(round(-100.0 / (d - 1.0)))


def markets_for(player: str, opponent: str) -> dict:
    """Every market FanDuel prices for this matchup, normalized.

    Returns {} rather than raising when the match is not up, the book is
    unreachable, or odds are disabled — see _get().
    """
    out = {"found": False, "source": "fanduel"}
    if not ENABLED:
        return out
    ev = find_event(player, opponent)
    if not ev:
        return out
    eid = ev.get("eventId")
    key = f"ev:{eid}"
    cached = _cached(key, EVENT_TTL)
    if cached is None:
        d = _get(f"{_BASE}/event-page?eventId={eid}&{_PARAMS}", timeout=30)
        cached = _store(key, ((d or {}).get("attachments") or {}).get("markets") or {})
    markets = []
    for m in (cached or {}).values():
        runners = []
        for r in (m.get("runners") or []):
            price = ((r.get("winRunnerOdds") or {}).get("trueOdds") or {}) \
                .get("decimalOdds", {}) or {}
            dec = price.get("decimalOdds")
            runners.append({
                "name": r.get("runnerName"),
                "handicap": r.get("handicap"),
                "decimal": dec,
                "american": _american(dec),
            })
        markets.append({
            "marketName": m.get("marketName"),
            "marketType": m.get("marketType"),
            "runners": runners,
        })
    out.update({
        "found": True,
        "event_id": eid,
        "event_name": ev.get("name"),
        "competition": ev.get("competitionName"),
        "market_count": len(markets),
        "markets": markets,
    })
    return out


def markets_full_for(player: str, opponent: str) -> dict:
    """The FULL FanDuel menu for this matchup — set betting, match total games,
    game handicaps — which `event-page` only returns with `tab=popular`
    (measured 2026-08-30: 4-6 markets without it, 24-43 with). Separate cache
    key and function so `markets_for`, which the moneyline fallback reads, is
    byte-identical to before. Shadow-signal consumer only (FREEZE_LOG 17)."""
    out = {"found": False, "source": "fanduel"}
    if not ENABLED:
        return out
    ev = find_event(player, opponent)
    if not ev:
        return out
    eid = ev.get("eventId")
    key = f"evfull:{eid}"
    cached = _cached(key, EVENT_TTL)
    if cached is None:
        d = _get(f"{_BASE}/event-page?eventId={eid}&tab=popular&{_PARAMS}", timeout=30)
        cached = _store(key, ((d or {}).get("attachments") or {}).get("markets") or {})
    markets = []
    for m in (cached or {}).values():
        runners = []
        for r in (m.get("runners") or []):
            price = ((r.get("winRunnerOdds") or {}).get("trueOdds") or {}) \
                .get("decimalOdds", {}) or {}
            runners.append({"name": r.get("runnerName"), "handicap": r.get("handicap"),
                            "decimal": price.get("decimalOdds")})
        markets.append({"marketName": m.get("marketName"),
                        "marketType": m.get("marketType"), "runners": runners})
    out.update({"found": True, "event_id": eid, "event_name": ev.get("name"),
                "competition": ev.get("competitionName"),
                "market_count": len(markets), "markets": markets})
    return out


# ── THE THREE MARKETS BASELINE POSTS (operator 2026-11-02) ──────────────────
# "i want to start posting moneylines too, since fanduel can be fetched can we
# limit it to tennis covering to win a set and spreads". On FanDuel's tennis
# menu those are MATCH_BETTING ("Moneyline"), PLAYER_A/B_TO_WIN_AT_LEAST_1_SET
# ("{Player} To Win At Least 1 Set", Yes/No) and MAIN_MATCH_GAME_HANDICAP
# ("Game Spread", the match games handicap — FanDuel prices no set spread, and
# +1.5 sets would be the win-a-set Yes anyway). The spread's handicap sits in
# the runner NAME ("Karen Khachanov -2.5"); the handicap field reads 0.
_SIGNED = re.compile(r"([+-]\d+(?:\.\d+)?)\s*$")


def _tokens(s: str) -> list:
    return _norm(s).split()


def _event_near(player: str, opponent: str, start_ts=None) -> Optional[dict]:
    """find_event, but the CLOSEST event to our scheduled start when several
    carry both surnames, and none further than 18 h from it — FanDuel keeps
    finished events up for a while, and two players meet again."""
    pl, ol = _last(player), _last(opponent)
    if not pl or not ol or pl == ol:
        return None
    best, best_gap = None, None
    for e in fetch_board():
        name = str(e.get("name") or "")
        if "/" in name:
            continue
        toks = _tokens(name)
        if pl not in toks or ol not in toks:
            continue
        ots = _open_ts(e.get("openDate"))
        gap = abs(ots - float(start_ts)) if (ots and isinstance(start_ts, (int, float))) else 0.0
        if isinstance(start_ts, (int, float)) and ots and gap > 18 * 3600:
            continue
        if best is None or gap < best_gap:
            best, best_gap = e, gap
    return best


def _open_ts(open_date) -> Optional[float]:
    try:
        import datetime as _dt
        return _dt.datetime.strptime(str(open_date)[:19], "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=_dt.timezone.utc).timestamp()
    except Exception:  # noqa: BLE001
        return None


def _side(r: dict) -> Optional[dict]:
    """A runner's price, FanDuel's own American number beside the decimal. None
    when it is not an active, priced runner."""
    if (r.get("runnerStatus") or "ACTIVE") != "ACTIVE":
        return None
    wro = r.get("winRunnerOdds") or {}
    dec = ((wro.get("trueOdds") or {}).get("decimalOdds") or {}).get("decimalOdds")
    try:
        dec = float(dec)
    except (TypeError, ValueError):
        return None
    if dec <= 1.0:
        return None
    am = (wro.get("americanDisplayOdds") or {}).get("americanOddsInt")
    return {"decimal": round(dec, 4),
            "american": int(am) if isinstance(am, (int, float)) else _american(dec),
            "runner": r.get("runnerName")}


def match_markets(player: str, opponent: str, start_ts=None) -> dict:
    """{found, event_id, event_name, competition, open_ts, moneyline, win_a_set,
    game_spread} for this match from FanDuel's FULL menu (the `tab=popular`
    read, sharing markets_full_for's cache), each side keyed "player" /
    "opponent" from OUR player's point of view:

        moneyline    {player: side, opponent: side}
        win_a_set    {player: {yes: side, no: side}, opponent: {...}}
        game_spread  {player: side + handicap, opponent: side + handicap}

    A market that is closed, in play or not cleanly two-way is left out, and
    the whole event is "found": False once it has started. Never raises."""
    out = {"found": False, "source": "fanduel"}
    if not ENABLED:
        return out
    try:
        ev = _event_near(player, opponent, start_ts)
        if not ev:
            return out
        ots = _open_ts(ev.get("openDate"))
        if ots and ots <= time.time():
            return dict(out, reason="started")
        eid = ev.get("eventId")
        key = f"evfull:{eid}"
        raw = _cached(key, EVENT_TTL)
        if raw is None:
            d = _get(f"{_BASE}/event-page?eventId={eid}&tab=popular&{_PARAMS}", timeout=30)
            raw = _store(key, ((d or {}).get("attachments") or {}).get("markets") or {})
        pl, ol = _last(player), _last(opponent)

        def who(name):
            t = _tokens(name or "")
            mine, theirs = pl in t, ol in t
            return "player" if (mine and not theirs) else "opponent" if (theirs and not mine) else None

        ml, was, gs = {}, {}, {}
        for m in (raw or {}).values():
            if m.get("inPlay") or (m.get("marketStatus") or "OPEN") != "OPEN":
                continue
            mt = m.get("marketType") or ""
            runners = m.get("runners") or []
            if mt == "MATCH_BETTING" and len(runners) == 2:
                for r in runners:
                    s, w = _side(r), who(r.get("runnerName"))
                    if s and w:
                        ml[w] = s
            elif mt in ("PLAYER_A_TO_WIN_AT_LEAST_1_SET", "PLAYER_B_TO_WIN_AT_LEAST_1_SET") \
                    and len(runners) == 2:
                w = who(m.get("marketName"))
                yn = {}
                for r in runners:
                    s = _side(r)
                    last = (_tokens(r.get("runnerName")) or [""])[-1]
                    if s and last in ("yes", "no"):
                        yn[last] = s
                if w and len(yn) == 2:
                    was[w] = yn
            elif mt == "MAIN_MATCH_GAME_HANDICAP" and len(runners) == 2:
                tmp = {}
                for r in runners:
                    s, w = _side(r), who(r.get("runnerName"))
                    hm = _SIGNED.search(str(r.get("runnerName") or ""))
                    if s and w and hm:
                        tmp[w] = dict(s, handicap=float(hm.group(1)))
                if (len(tmp) == 2 and abs(tmp["player"]["handicap"] + tmp["opponent"]["handicap"]) < 1e-9
                        and abs(tmp["player"]["handicap"] % 1.0 - 0.5) < 1e-9):
                    gs = tmp              # a half-game line only: no push to price
        out.update({"found": True, "event_id": eid, "event_name": ev.get("name"),
                    "competition_id": ev.get("competitionId"), "open_ts": ots,
                    "moneyline": ml if len(ml) == 2 else {},
                    "win_a_set": was, "game_spread": gs})
        return out
    except Exception as exc:  # noqa: BLE001 — enrichment, never a dependency
        logger.info("book_odds: match_markets failed: %s", str(exc)[:120])
        return out


def devig_two_way(a_dec, b_dec) -> Optional[float]:
    """Proportional de-vig of a two-way price -> P(a). Same method the Sofascore
    moneyline anchor already uses, so the two are directly comparable."""
    try:
        ia, ib = 1.0 / float(a_dec), 1.0 / float(b_dec)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    tot = ia + ib
    return (ia / tot) if tot > 0 else None


def summary_for(player: str, opponent: str) -> dict:
    """The book markets that map onto props we actually model.

    win_at_least_one_set is the interesting one: we DERIVE that from the
    scenario mixture (P = 1 - S4) and have never had anything to check it
    against. A priced line is both an anchor and a scoreboard for the mixture.
    """
    raw = markets_for(player, opponent)
    if not raw.get("found"):
        return raw
    pl = _last(player)
    out = {k: raw[k] for k in ("found", "source", "event_id", "event_name",
                               "competition", "market_count")}
    for m in raw["markets"]:
        nm = (m.get("marketName") or "")
        low = nm.lower()
        runners = m.get("runners") or []
        if m.get("marketType") == "MATCH_BETTING" and len(runners) == 2:
            p = devig_two_way(runners[0]["decimal"], runners[1]["decimal"])
            if p is not None:
                mine = pl in _norm(runners[0]["name"] or "")
                out["moneyline_p"] = round(p if mine else 1.0 - p, 4)
                out["moneyline_american"] = (runners[0] if mine else runners[1])["american"]
        elif "at least 1 set" in low and pl in _norm(nm) and len(runners) == 2:
            p = devig_two_way(runners[0]["decimal"], runners[1]["decimal"])
            if p is not None:
                yes = "yes" in _norm(runners[0]["name"] or "")
                out["win_at_least_one_set_p"] = round(p if yes else 1.0 - p, 4)
        elif "most aces" in low:
            out["most_aces"] = [{"name": r["name"], "american": r["american"]}
                                for r in runners]
        elif "ace" in low:
            out.setdefault("ace_markets", []).append(
                {"market": nm, "runners": [{"name": r["name"],
                                            "handicap": r["handicap"],
                                            "american": r["american"]}
                                           for r in runners]})
        elif "break" in low:
            out.setdefault("break_markets", []).append(
                {"market": nm, "runners": [{"name": r["name"],
                                            "handicap": r["handicap"],
                                            "american": r["american"]}
                                           for r in runners]})
    return out
