"""
Every book's offers -> one row per (sport, player, market) (FREEZE_LOG 104).

collect(sport)  fans the adapters out, each in its OWN error boundary
                (NORTH_STAR rule 2): a book that raises, times out or serves a
                challenge is recorded in `status` and costs only itself.
group(offers)   one dict per prop:
                  books      {book: {line, over, under, kind, alts}}  main line per book
                  line       the consensus line (most books; ties -> the median)
                  fair       no-vig P(over)/P(under) at the consensus line, from the
                             SHARP books' two-way prices (Pinnacle weighted double),
                             via core.odds.devig_two_way — the shared anchor (rule 6)
                  best       the best OVER and UNDER price at the consensus line
                  ev         {book: {side: {ev, price}}}: fair_p x decimal - 1, at the
                             consensus line only (a different line is a different bet)
                  better     books whose line beats the consensus for a side
                             (a lower OVER line, a higher UNDER line)

Display data. Nothing here feeds a projection, a pick, a confidence or a record.
"""
from __future__ import annotations

import logging
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone

from . import KINDS, SHARP, SPORTSBOOKS, available
from .http import Blocked
from .schema import MARKETS, Offer, group_key

log = logging.getLogger("baseline.books.aggregate")

BOOK_TIMEOUT = 75.0          # one book's whole fetch; slower books are cut, not waited on

# Each pick'em app scores "Fantasy Score" with its own formula (11/23: one
# player at PrizePicks 39.5, Underdog 35.0, Sleeper 35.5), so a fantasy line is
# never merged across books: its group's market is "fantasy:<book>".
PER_BOOK_MARKETS = ("fantasy", "tennis_fantasy", "fantasy_m12")
SHARP_WEIGHT = {"pinnacle": 2.0}


def _et_date(iso: str) -> str:
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        # ET without zoneinfo dependence: EST/EDT by the US rule is close enough
        # for a day key (games never start 00:00-01:00 ET).
        return (dt.astimezone(timezone.utc) - timedelta(hours=5)).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return ""


# ── collect ──────────────────────────────────────────────────────────────────
def collect(sport: str, books: list = None, timeout: float = BOOK_TIMEOUT) -> dict:
    """{"offers": [Offer], "status": {book: {...}}, "at": ts}. Never raises."""
    mods = [(n, m) for n, m in available(sport) if not books or n in books]
    status, offers = {}, []
    lock = threading.Lock()

    def run(name, mod):
        t0 = time.time()
        st = {"ok": False, "n": 0, "ms": 0, "error": None, "blocked": False}
        try:
            rows = mod.fetch(sport) or []
            good = []
            now = time.time()
            for o in rows:
                if isinstance(o, Offer) and o.ok():
                    o.fetched_at = o.fetched_at or now
                    good.append(o)
            st.update(ok=True, n=len(good), dropped=len(rows) - len(good))
            with lock:
                offers.extend(good)
        except Blocked as exc:
            st.update(error=str(exc)[:200], blocked=True)
            log.warning("books: %s blocked for %s: %s", name, sport, exc)
        except Exception as exc:  # noqa: BLE001 — rule 2: one book never reaches another
            st.update(error=f"{type(exc).__name__}: {str(exc)[:180]}")
            log.warning("books: %s failed for %s: %s", name, sport, st["error"])
        st["ms"] = int((time.time() - t0) * 1000)
        with lock:
            status[name] = st

    if not mods:
        return {"offers": [], "status": {}, "at": time.time()}
    ex = ThreadPoolExecutor(max_workers=min(8, len(mods)), thread_name_prefix=f"books-{sport}")
    futs = {ex.submit(run, n, m): n for n, m in mods}
    done, pending = wait(futs, timeout=timeout)
    for f in pending:
        n = futs[f]
        with lock:
            status.setdefault(n, {"ok": False, "n": 0, "ms": int(timeout * 1000),
                                  "error": "timed out", "blocked": False})
    ex.shutdown(wait=False, cancel_futures=True)
    with lock:
        return {"offers": list(offers), "status": dict(status), "at": time.time()}


# ── group ────────────────────────────────────────────────────────────────────
def _decimal(american):
    if american is None:
        return None
    a = float(american)
    return 1.0 + (a / 100.0 if a > 0 else 100.0 / -a)


def _consensus(lines: list):
    if not lines:
        return None
    counts = {}
    for ln in lines:
        counts[ln] = counts.get(ln, 0) + 1
    top = max(counts.values())
    tied = sorted(ln for ln, c in counts.items() if c == top)
    if len(tied) == 1:
        return tied[0]
    med = statistics.median(lines)
    return min(tied, key=lambda x: (abs(x - med), x))


def _fair(books: dict, line):
    """Weighted mean of the sharp books' de-vigged P(over) at `line`."""
    from core.odds import devig_two_way
    num = den = 0.0
    used = []
    for b in SHARP:
        e = books.get(b)
        if not e or e["line"] != line or e["over"] is None or e["under"] is None:
            continue
        po, _ = devig_two_way(e["over"], e["under"])
        if po is None:
            continue
        w = SHARP_WEIGHT.get(b, 1.0)
        num += w * po
        den += w
        used.append(b)
    if not den:
        return None
    p = num / den
    return {"over": round(p, 4), "under": round(1 - p, 4), "from": used}


# FREEZE_LOG 106: where no sharp book prices the line two-way (CS2: Bovada and
# the pick'em apps only), the other sportsbooks' de-vigged chance is kept apart
# as `fair_book`, with EV against it in `ev_book`. `fair` and `ev` stay
# sharp-only, so the Pro +EV feed (best_ev) is unchanged.
SOFT = tuple(b for b in SPORTSBOOKS if b not in SHARP)


def _fair_book(books: dict, line):
    """The non-sharp sportsbooks' de-vigged P(over) at `line`, equal weights."""
    from core.odds import devig_two_way
    ps, used = [], []
    for b in SOFT:
        e = books.get(b)
        if not e or e["line"] != line or e["over"] is None or e["under"] is None:
            continue
        po, _ = devig_two_way(e["over"], e["under"])
        if po is None:
            continue
        ps.append(po)
        used.append(b)
    if not ps:
        return None
    p = sum(ps) / len(ps)
    return {"over": round(p, 4), "under": round(1 - p, 4), "from": used}


def _market_label(market: str) -> str:
    base, _, book = market.partition(":")
    label = MARKETS.get(base, base)
    if book:
        from . import adapter as _adapter
        mod = _adapter(book)
        label = f"{label} ({getattr(mod, 'LABEL', book.title())})"
    return label


def group(offers: list) -> list:
    """One dict per (sport, player, market, ET day). Pure; never raises."""
    buckets = {}
    for o in offers or []:
        if not isinstance(o, Offer) or not o.ok():
            continue
        day = _et_date(o.start)
        mk = f"{o.market}:{o.book}" if o.market in PER_BOOK_MARKETS else o.market
        buckets.setdefault((o.sport, group_key(o.sport, o.player_key), mk, day), []).append(o)
    # an undated book row joins the prop's single dated group when there is one
    for key in [k for k in buckets if k[3] == ""]:
        dated = [k for k in buckets if k[:3] == key[:3] and k[3]]
        if len(dated) == 1:
            buckets[dated[0]].extend(buckets.pop(key))

    out = []
    for (sport, pkey, market, day), rows in buckets.items():
        by_book = {}
        for o in rows:
            by_book.setdefault(o.book, []).append(o)
        books = {}
        for b, lst in by_book.items():
            mains = [o for o in lst if o.kind in ("main", "standard")]
            two_way = [o for o in mains if o.over is not None and o.under is not None]
            main = (two_way or mains or [None])[0]
            alts = sorted(({"line": o.line, "over": o.over, "under": o.under, "kind": o.kind}
                           for o in lst if o is not main),
                          key=lambda a: (a["line"], a["kind"] or ""))
            books[b] = {"line": main.line if main else None,
                        "over": main.over if main else None,
                        "under": main.under if main else None,
                        "kind": main.kind if main else None,
                        "url": next((o.url for o in lst if o.url), None),
                        "alts": alts[:40]}

        line = _consensus([e["line"] for e in books.values() if e["line"] is not None])
        fair = _fair(books, line) if line is not None else None
        fair_book = _fair_book(books, line) if line is not None and not fair else None

        best = {"over": None, "under": None}
        ev = {}
        ev_book = {}
        better = {"over": [], "under": []}

        def consider(b, side, price):
            if price is None:
                return
            cur = best[side]
            if cur is None or price > cur["price"]:
                best[side] = {"book": b, "price": price}
            if fair:
                ev.setdefault(b, {})[side] = {"ev": round(fair[side] * _decimal(price) - 1.0, 4),
                                              "price": price}
            elif fair_book:
                ev_book.setdefault(b, {})[side] = {"ev": round(fair_book[side] * _decimal(price) - 1.0, 4),
                                                   "price": price}

        for b, e in books.items():
            if e["line"] is None:
                # a ladder-only book (Kalshi "15+", a FanDuel rung) prices the OVER
                # at the consensus line when it has a rung exactly there; the card
                # shows that rung (`rung`) since the feed sends no alternates
                rung = next((a for a in e["alts"] if a["kind"] == "ladder" and a["line"] == line), None)
                if rung is not None:
                    e["rung"] = {"line": rung["line"], "over": rung["over"]}
                    consider(b, "over", rung["over"])
                continue
            if line is not None and e["line"] < line and e["over"] is not None:
                better["over"].append(b)
            if line is not None and e["line"] > line and e["under"] is not None:
                better["under"].append(b)
            if e["line"] == line:
                consider(b, "over", e["over"])
                consider(b, "under", e["under"])

        display = next((o for b in ("pinnacle", "draftkings", "fanduel", "betrivers")
                        for o in rows if o.book == b), rows[0])
        out.append({
            "sport": sport, "player": display.player, "player_key": pkey,
            "market": market, "market_label": _market_label(market),
            "team": next((o.team for o in rows if o.team), None),
            "opponent": next((o.opponent for o in rows if o.opponent), None),
            "home": next((o.home for o in rows if o.home), None),
            "away": next((o.away for o in rows if o.away), None),
            "start": next((o.start for o in rows if o.start), None), "date": day or None,
            "line": line, "fair": fair, "best": best, "ev": ev, "better": better,
            "fair_book": fair_book, "ev_book": ev_book,
            "books": books, "n_books": len(books),
        })
    out.sort(key=lambda g: (g["start"] or "9", g["player"], g["market"]))
    return out


def best_ev(groups: list, min_ev: float = 0.0) -> list:
    """The +EV feed: (group, book, side, ev) rows at or above min_ev, best first."""
    rows = []
    for g in groups:
        for b, sides in (g.get("ev") or {}).items():
            for side, v in sides.items():
                if v and v.get("ev") is not None and v["ev"] >= min_ev:
                    rows.append({"group": g, "book": b, "side": side, "ev": v["ev"],
                                 "price": v["price"], "line": g["line"],
                                 "kind": KINDS.get(b, "sportsbook")})
    rows.sort(key=lambda r: -r["ev"])
    return rows


def arbitrage(groups: list) -> list:
    """Same-line two-way arbs across SPORTSBOOKS: best OVER + best UNDER implied < 1."""
    out = []
    for g in groups:
        bo = bu = None
        for b, e in (g.get("books") or {}).items():
            if b not in SPORTSBOOKS or e.get("line") is None or e["line"] != g.get("line"):
                continue
            if e.get("over") is not None and (bo is None or e["over"] > bo["price"]):
                bo = {"book": b, "price": e["over"]}
            if e.get("under") is not None and (bu is None or e["under"] > bu["price"]):
                bu = {"book": b, "price": e["under"]}
        if not bo or not bu or bo["book"] == bu["book"]:
            continue
        d1, d2 = _decimal(bo["price"]), _decimal(bu["price"])
        s = 1.0 / d1 + 1.0 / d2
        if s < 1.0:
            out.append({"group": g, "over": bo, "under": bu, "margin": round(1.0 - s, 4)})
    out.sort(key=lambda r: -r["margin"])
    return out


def middles(groups: list, min_gap: float = 1.0) -> list:
    """OVER at a low line on one SPORTSBOOK + UNDER at a higher line on another."""
    out = []
    for g in groups:
        ov = [(b, e) for b, e in g["books"].items()
              if b in SPORTSBOOKS and e["line"] is not None and e["over"] is not None]
        un = [(b, e) for b, e in g["books"].items()
              if b in SPORTSBOOKS and e["line"] is not None and e["under"] is not None]
        best = None
        for bo, eo in ov:
            for bu, eu in un:
                if bo == bu:
                    continue
                gap = eu["line"] - eo["line"]
                if gap >= min_gap and (best is None or gap > best["gap"]):
                    best = {"group": g, "over": {"book": bo, "line": eo["line"], "price": eo["over"]},
                            "under": {"book": bu, "line": eu["line"], "price": eu["under"]}, "gap": gap}
        if best:
            out.append(best)
    out.sort(key=lambda r: -r["gap"])
    return out


# ── games: moneyline / spread / total across books ───────────────────────────
def collect_games(sport: str, books: list = None, timeout: float = BOOK_TIMEOUT) -> dict:
    """Like collect(), for adapters that define fetch_games(sport). Never raises."""
    from .schema import GameLine
    mods = [(n, m) for n, m in available(sport) if (not books or n in books) and hasattr(m, "fetch_games")]
    status, lines = {}, []
    lock = threading.Lock()

    def run(name, mod):
        t0 = time.time()
        st = {"ok": False, "n": 0, "ms": 0, "error": None, "blocked": False}
        try:
            got = [g for g in (mod.fetch_games(sport) or []) if isinstance(g, GameLine) and g.ok()]
            now = time.time()
            for g in got:
                g.fetched_at = g.fetched_at or now
            st.update(ok=True, n=len(got))
            with lock:
                lines.extend(got)
        except Blocked as exc:
            st.update(error=str(exc)[:200], blocked=True)
        except Exception as exc:  # noqa: BLE001 — rule 2
            st.update(error=f"{type(exc).__name__}: {str(exc)[:180]}")
            log.warning("books: %s games failed for %s: %s", name, sport, st["error"])
        st["ms"] = int((time.time() - t0) * 1000)
        with lock:
            status[name] = st

    if not mods:
        return {"lines": [], "status": {}, "at": time.time()}
    ex = ThreadPoolExecutor(max_workers=min(8, len(mods)), thread_name_prefix=f"games-{sport}")
    futs = {ex.submit(run, n, m): n for n, m in mods}
    _, pending = wait(futs, timeout=timeout)
    for f in pending:
        with lock:
            status.setdefault(futs[f], {"ok": False, "n": 0, "ms": int(timeout * 1000),
                                        "error": "timed out", "blocked": False})
    ex.shutdown(wait=False, cancel_futures=True)
    with lock:
        return {"lines": list(lines), "status": dict(status), "at": time.time()}


def _fair_pair(books: dict, a: str, b: str, line=None):
    from core.odds import devig_two_way
    num = den = 0.0
    used = []
    for bk in SHARP:
        e = books.get(bk)
        if not e or (line is not None and e.get("line") != line):
            continue
        pa, _ = devig_two_way(e.get(a), e.get(b))
        if pa is None:
            continue
        w = SHARP_WEIGHT.get(bk, 1.0)
        num += w * pa
        den += w
        used.append(bk)
    if not den:
        return None
    return {a: round(num / den, 4), b: round(1 - num / den, 4), "from": used}


def group_games(lines: list) -> list:
    """One dict per game with every book's moneyline / spread / total, the
    consensus number, the best price per side and the sharp no-vig price."""
    from .schema import team_key
    buckets = {}
    for g in lines or []:
        hk, ak = team_key(g.home, g.sport), team_key(g.away, g.sport)
        ordered = g.sport in ("nba", "nfl", "nhl", "mlb", "wnba", "cbb", "cfb")
        key = (g.sport, hk, ak) if ordered else (g.sport,) + tuple(sorted((hk, ak)))
        flip = (not ordered) and (hk, ak) != tuple(sorted((hk, ak)))
        buckets.setdefault((key, _et_date(g.start)), []).append((g, flip))
    out = []
    for (key, day), rows in buckets.items():
        first = rows[0][0]
        home, away = (first.away, first.home) if rows[0][1] else (first.home, first.away)
        game = {"sport": first.sport, "home": home, "away": away, "date": day or None,
                "start": next((g.start for g, _ in rows if g.start), None), "markets": {}}
        for mkt in ("moneyline", "spread", "total"):
            books = {}
            for g, flip in rows:
                if g.market != mkt or g.book in books:
                    continue
                if mkt == "total":
                    books[g.book] = {"line": g.line, "over": g.over, "under": g.under, "url": g.url}
                else:
                    hp, ap = (g.away_price, g.home_price) if flip else (g.home_price, g.away_price)
                    ln = (-g.line if (flip and g.line is not None) else g.line)
                    books[g.book] = {"line": ln, "home": hp, "away": ap, "url": g.url}
            if not books:
                continue
            a, b = ("over", "under") if mkt == "total" else ("home", "away")
            line = None
            if mkt != "moneyline":
                line = _consensus([e["line"] for e in books.values() if e["line"] is not None])
            best = {a: None, b: None}
            for bk, e in books.items():
                if line is not None and e["line"] != line:
                    continue
                for side in (a, b):
                    p = e.get(side)
                    if p is not None and (best[side] is None or p > best[side]["price"]):
                        best[side] = {"book": bk, "price": p}
            game["markets"][mkt] = {"line": line, "books": books, "best": best,
                                    "fair": _fair_pair(books, a, b, line)}
        out.append(game)
    out.sort(key=lambda g: (g["start"] or "9", g["away"]))
    return out
