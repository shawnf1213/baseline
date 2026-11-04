"""Live, READ-ONLY probe of the FanDuel prop layer (src/fanduel_props.py).

For each sport: the ET dates FanDuel lists, then for TODAY and the NEXT SLATE
the rows per prop (main two-way lines, ladder-only players, one-sided rows)
with sample rows, then COVERAGE — how many of our own book lines (PrizePicks,
and Underdog with --underdog) have a FanDuel price, and how many at the same
line.

    cd <worktree>
    PATH="/c/Users/shawn/AppData/Local/Python/pythoncore-3.14-64:$PATH" \\
    PYTHONIOENCODING=utf-8 python analysis/fanduel_props/probe.py [--sports nba,nfl,tennis]
        [--underdog] [--verify-nfl-tabs] [--check-match-markets] [--samples 5]

Traffic: FanDuel public GETs only (NBA 1 + 5 per game, NFL 1 + 1 per game in
the next 7 days, tennis 1 + 1 per singles match in the next 30 h, paced and
cached by the module), one PrizePicks board read per book family, and three
Underdog reads with --underdog. Writes nothing: no database, no Discord, no
files. FanDuel needs no credentials, so no `railway run` is required.
"""
import argparse
import collections
import logging
import os
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.abspath(os.path.join(HERE, "..", "..", "backend"))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("baseline.fanduel_props").setLevel(logging.INFO)

from src import fanduel_props as fdp  # noqa: E402


def _et_today() -> str:
    return fdp.et_date(time.time())


def _iso_et_date(iso):
    if not iso:
        return None
    try:
        return fdp.et_date(datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp())
    except Exception:  # noqa: BLE001
        return None


def _fmt(r: dict) -> str:
    o = f"O {r['over_american']:+d}" if r.get("over_american") is not None else "O —"
    u = f"U {r['under_american']:+d}" if r.get("under_american") is not None else "U —"
    tag = "" if r["market"] == "main" else f" [{r['market']}{', one-sided' if r['one_sided'] else ''}]"
    who = r["player"] + (f" ({r['team']})" if r.get("team") else "")
    vs = f" vs {r['opponent']}" if r.get("opponent") else ""
    when = datetime.fromtimestamp(r["start_ts"], fdp._et()).strftime("%m-%d %H:%M ET")
    return (f"{who}{vs} | {r['prop']} | FD {r['line']:g} · {o} / {u}{tag} | "
            f"{r['event_name']} {when}")


def _summary(sport: str, label: str, day, samples: int) -> list:
    t0 = time.time()
    rows = fdp.props(sport, day)
    st = fdp.status(sport)
    ev = len({r["event_id"] for r in rows})
    print(f"\n  {label} {day or '(window)'}: {st.get('events', 0)} events read, "
          f"{ev} with props, {len(rows)} rows ({time.time() - t0:.1f}s, listing {st.get('reason')})")
    if not rows:
        return rows
    print(f"    {'prop':16s} {'main lines':>10s} {'ladder-only players':>20s} {'one-sided rows':>15s}")
    for p in fdp.PROPS[sport]:
        pr = [r for r in rows if r["prop"] == p]
        if not pr:
            print(f"    {p:16s} {0:>10d} {0:>20d} {0:>15d}")
            continue
        mains = sum(1 for r in pr if r["market"] == "main")
        ladder_players = len({(r["event_id"], r["player_key"]) for r in pr if r["market"] != "main"})
        one = sum(1 for r in pr if r["one_sided"])
        print(f"    {p:16s} {mains:>10d} {ladder_players:>20d} {one:>15d}")
    print("    samples:")
    seen_props, picked = set(), []
    for r in rows:                         # one per prop first, then fill
        if r["prop"] not in seen_props:
            seen_props.add(r["prop"])
            picked.append(r)
    for r in rows:
        if len(picked) >= samples:
            break
        if r not in picked:
            picked.append(r)
    for r in picked[:samples]:
        print("     ", _fmt(r))
    return rows


# ── our lines ────────────────────────────────────────────────────────────────
def our_lines(sport: str, underdog: bool) -> list:
    """[{book, player, prop, line, opponent?, date?}] for the props FanDuel can price."""
    out = []
    books = ("prizepicks", "underdog") if underdog else ("prizepicks",)
    if sport in ("nba", "nfl"):
        mod = __import__(f"{sport}.lines", fromlist=["fetch_lines"])
        for b in books:
            for (_, prop), v in (mod.fetch_lines(b) or {}).items():
                if prop in fdp.PROPS[sport]:
                    out.append({"book": b, "player": v["player"], "prop": prop,
                                "line": v["line"], "team": v.get("team"),
                                "date": _iso_et_date(v.get("start"))})
    else:
        from src import live_board
        for b in books:
            try:
                rows = live_board._underdog_rows() if b == "underdog" else live_board._prizepicks_rows()
            except Exception as exc:  # noqa: BLE001
                print(f"    {b} tennis board unavailable: {exc}")
                rows = []
            for v in rows:
                p = fdp.canon_prop("tennis", v.get("prop_type"))
                if p:
                    out.append({"book": b, "player": v["player"], "prop": p, "line": v["line"],
                                "opponent": v.get("opponent"),
                                "date": _iso_et_date(v.get("starts_at"))})
    return out


def coverage(sport: str, day, lines: list, label: str) -> None:
    if not lines:
        print(f"\n  coverage {label}: no lines from our books")
        return
    qs = [{"player": q["player"], "prop": q["prop"], "line": q["line"],
           "opponent": q.get("opponent") if sport == "tennis" else None} for q in lines]
    res = fdp.match_many(sport, qs, day)
    tot = collections.Counter()
    got = collections.Counter()
    same = collections.Counter()
    alt_exact = collections.Counter()
    misses = collections.defaultdict(list)
    for q, m in zip(lines, res):
        k = (q["book"], q["prop"])
        tot[k] += 1
        if m:
            got[k] += 1
            same[k] += bool(m["line_equal"])
            alt_exact[k] += bool(m.get("exact_alt"))
        else:
            misses[k].append(q["player"])
    n, g, s = sum(tot.values()), sum(got.values()), sum(same.values())
    print(f"\n  coverage {label}: {n} of our lines, FanDuel price on {g} "
          f"({100.0 * g / n:.0f}%), same line on {s} ({100.0 * s / n:.0f}%)")
    for k in sorted(tot):
        print(f"    {k[0]:10s} {k[1]:16s} {got[k]:>4d}/{tot[k]:<4d} priced, {same[k]:>4d} same line, "
              f"{alt_exact[k]:>4d} with an alt price at our line"
              + (f" | e.g. missing: {', '.join(misses[k][:4])}" if misses[k] else ""))
    explain_misses(sport, day, [q for q, m in zip(lines, res) if not m])


def explain_misses(sport: str, day, missed: list) -> None:
    """Why a line has no FanDuel price: the player is on no FanDuel market this
    slate, he is but not for this prop, or a near-miss name (same surname) —
    the one that would be a matching bug. Reads the module's cache only."""
    if not missed:
        return
    rows = fdp.props(sport, day, alt=True)
    keys = {r["player_key"] for r in rows}
    by_last = collections.defaultdict(set)
    for r in rows:
        by_last[(r["player_key"].split() or [""])[-1]].add(r["player"])
    why = collections.Counter()
    near = []
    for q in missed:
        k = fdp.norm_name(q["player"])
        if k in keys:
            why["player listed, not this prop"] += 1
        elif by_last.get((k.split() or [""])[-1]):
            why["same surname on FanDuel (check the name)"] += 1
            near.append(f"{q['player']} ~ {'/'.join(sorted(by_last[(k.split() or [''])[-1]]))}")
        else:
            why["player on no FanDuel market"] += 1
    print(f"    misses: {dict(why)}")
    for x in sorted(set(near))[:8]:
        print(f"      near-miss: {x}")


def tennis_breakdown(day) -> None:
    """Total Games / aces availability by tour level for the day's matches."""
    events = [e for e in (fdp._listing_cache.get("tennis") or (0, []))[1]
              if fdp.et_date(e["start_ts"]) == day]
    rows = fdp.props("tennis", day)
    tg = {r["event_id"] for r in rows if r["prop"] == "Total Games"}
    ac = {r["event_id"] for r in rows if r["prop"] == "Aces"}

    def level(c):
        c = c or ""
        return ("ATP/WTA tour" if c.startswith(("ATP ", "WTA ")) else
                "Challenger" if "Challenger" in c else "ITF" if c.startswith("ITF") else
                "UTR" if c.startswith("UTR") else "other")
    agg = collections.defaultdict(lambda: [0, 0, 0])
    for e in events:
        a = agg[level(e["competition"])]
        a[0] += 1
        a[1] += e["event_id"] in tg
        a[2] += e["event_id"] in ac
    print(f"    by level ({day}): " + "; ".join(
        f"{k}: {v[0]} listed, Total Games {v[1]}, aces {v[2]}" for k, v in sorted(agg.items())))


def verify_nfl_tabs() -> None:
    """Is `popular` really complete for NFL? Compare it with the three props tabs
    on the first Sunday game (3 extra reads)."""
    events, _ = fdp._listing("nfl")
    sunday = [e for e in events or [] if datetime.fromtimestamp(e["start_ts"], fdp._et()).weekday() == 6]
    if not sunday:
        print("\n  verify-nfl-tabs: no Sunday game listed")
        return
    ev = sunday[0]
    keyset = {}
    for tab in ("popular", "passing-props", "receiving-props", "rushing-props"):
        data, st = fdp._fetch_json(f"event-page?eventId={ev['event_id']}&tab={tab}")
        rows = fdp.parse_event("nfl", data, ev) if data else []
        keyset[tab] = {(r["market_id"], r["player_key"], r["line"]) for r in rows}
        print(f"\n  verify-nfl-tabs {ev['event_name']}: {tab:16s} HTTP {st} {len(rows)} rows")
    union = keyset["passing-props"] | keyset["receiving-props"] | keyset["rushing-props"]
    print(f"    in the props tabs but not popular: {len(union - keyset['popular'])} rows")


def check_match_markets(day) -> None:
    """book_odds.match_markets (the FanDuel plays feature) on a live match,
    before and after this module re-reads the same event: its cache must be
    untouched and its answer the same (barring a price move between reads)."""
    import json
    from src.api import book_odds
    tg = [r for r in fdp.props("tennis", day) if r["prop"] == "Total Games"]
    if not tg:
        print("\n  check-match-markets: no tennis match with Total Games")
        return
    r = max(tg, key=lambda x: x["start_ts"])
    p, o, ts = r["player"], r["opponent"], r["start_ts"]
    book_odds._cache.clear()
    a = book_odds.match_markets(p, o, ts)
    snap = json.dumps({k: v[1] for k, v in book_odds._cache.items()}, sort_keys=True, default=str)
    fdp._tab_cache.pop((r["event_id"], "popular"), None)        # force one fresh read here
    fdp.props("tennis", day, alt=True)
    untouched = json.dumps({k: v[1] for k, v in book_odds._cache.items()},
                           sort_keys=True, default=str) == snap
    book_odds._cache.clear()
    b = book_odds.match_markets(p, o, ts)
    print(f"\n  check-match-markets {p} v {o}: found={a.get('found')} moneyline={bool(a.get('moneyline'))} "
          f"win_a_set={sorted((a.get('win_a_set') or {}).keys())} spread={bool(a.get('game_spread'))}; "
          f"book_odds cache untouched by the props read: {untouched}; same answer re-read: "
          f"{json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sports", default="nba,nfl,tennis")
    ap.add_argument("--underdog", action="store_true")
    ap.add_argument("--verify-nfl-tabs", action="store_true")
    ap.add_argument("--check-match-markets", action="store_true")
    ap.add_argument("--samples", type=int, default=5)
    a = ap.parse_args()
    today = _et_today()
    print(f"FanDuel prop probe — {datetime.now(fdp._et()):%Y-%m-%d %H:%M} ET, host {fdp.BASE}")
    for sport in [s.strip() for s in a.sports.split(",") if s.strip()]:
        print(f"\n=== {sport.upper()} ===")
        dates = fdp.slate_dates(sport)
        print(f"  listed ET dates: {', '.join(dates) or '(none)'}")
        nxt = next((d for d in dates if d > today), None)
        _summary(sport, "today", today, a.samples)
        if sport == "tennis":
            tennis_breakdown(today)
        if nxt:
            _summary(sport, "next slate", nxt, a.samples)
            if sport == "tennis":
                tennis_breakdown(nxt)
        if sport == "nfl":
            _summary(sport, "7-day window", None, a.samples)
        lines = our_lines(sport, a.underdog)
        by_date = collections.Counter(q.get("date") for q in lines)
        print(f"\n  our lines (FanDuel-priceable props): {len(lines)} by ET date {dict(by_date)}")
        if sport == "nfl":
            coverage(sport, None, lines, "7-day window (NFL lines carry no date)")
        else:
            for label, day in (("today", today), ("next slate", nxt)):
                if day:
                    coverage(sport, day, [q for q in lines if q.get("date") == day],
                             f"{label} {day}")
        if sport == "nfl" and a.verify_nfl_tabs:
            verify_nfl_tabs()
        if sport == "tennis" and a.check_match_markets:
            check_match_markets(today)
        print(f"\n  status: {fdp.status(sport)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
