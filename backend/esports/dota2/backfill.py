"""
Pull pro Dota 2 games from OpenDota into the dota2 store.

    cd backend
    py -3 -m esports.dota2.backfill --days 400 --db sqlite:///esports/dota2/_data/dota2.sqlite

COST, NOT TIME, IS THE CONSTRAINT (client.py: 60 calls/min, 3,000/day per IP,
shared with the Board's hit windows). One explorer call lists a month of
games (~2,500 rows); one call per 250 games reads their player rows. A
13-month backfill is ~80 calls; a 3-day refresh 3-5 (one list, one or two
player reads, the pro names, any new team names).

RESUMABLE AND IDEMPOTENT. Game rows are merged on match_id; a game's players
are read only while `players_loaded = 0` (a game OpenDota has not filled in
yet is retried on the next run, up to MAX_ATTEMPTS). Re-running a window
rewrites the same rows and adds none. Junk leagues (streamer shows, in-house
leagues — store.is_junk_league) are listed but their players are never read.

FALLBACK. If the explorer is down, a short window (<= FALLBACK_MAX_DAYS) is
read from /proMatches pages plus one /matches/{id} call per game, capped at
FALLBACK_MAX_DETAIL calls.

Read-only against OpenDota; writes only to the store it is pointed at. Never
posts anything.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import logging
import sys
import time

from . import client, store

log = logging.getLogger("baseline.esports.dota2.backfill")

MAX_ATTEMPTS = 6
WINDOW_DAYS = 31
FALLBACK_MAX_DAYS = 4
FALLBACK_MAX_DETAIL = 150


def _windows(t0: int, t1: int, days: int = WINDOW_DAYS):
    step = int(days * 86400)
    a = t0
    while a < t1:
        b = min(t1, a + step)
        yield a, b
        a = b


def run(days: float = 3, since: str = None, until: str = None, db: str = None, tiers=client.TIERS,
        verbose: bool = False, now: _dt.datetime = None, names: bool = True) -> dict:
    """Backfill [since or now-days, until or now). Returns a summary."""
    if store.init(db) is None:
        return {"error": "no database — pass --db or set ESPORTS_DB_URL"}
    now = now or _dt.datetime.now(_dt.timezone.utc)
    t1 = client.epoch(until) if until else int(now.timestamp())
    t0 = client.epoch(since) if since else int((now - _dt.timedelta(days=float(days))).timestamp())
    req0 = dict(client.COUNTERS)
    summ = {"window": [client.iso(t0), client.iso(t1)], "tiers": list(tiers), "games_listed": 0,
            "list_errors": 0, "player_calls": 0, "player_rows": 0, "games_loaded": 0, "games_missing": 0,
            "series_rebuilt": 0, "fallback": False}
    t_start = time.time()
    listed_ok = True
    series_ids = set()
    for a, b in _windows(t0, t1):
        gs = client.games_between(a, b, tiers)
        if gs is None:
            summ["list_errors"] += 1
            listed_ok = False
            continue
        store.save_leagues(gs)
        store.save_games(gs)
        summ["games_listed"] += len(gs)
        series_ids.update(g["series_id"] for g in gs if g.get("series_id"))
        if verbose:
            print(f"  listed {client.iso(a)[:10]} -> {client.iso(b)[:10]}: {len(gs)} games", flush=True)
    if not listed_ok and (t1 - t0) <= FALLBACK_MAX_DAYS * 86400:
        summ["fallback"] = True
        summ.update(_fallback(t0, t1, tiers, verbose))
    store.refresh_leagues()
    junk = {lid for lid, lg in store.leagues().items() if lg.get("junk")}
    since_iso = client.iso(t0)
    pending = [g for g in store.rows("games", {"players_loaded": 0}, since=since_iso, date_col="start")
               if (g.get("start_time") or 0) < t1 and g.get("leagueid") not in junk
               and int(g.get("attempts") or 0) < MAX_ATTEMPTS]
    pending.sort(key=lambda g: g["start_time"])
    for i in range(0, len(pending), client.PLAYER_CHUNK):
        chunk = pending[i:i + client.PLAYER_CHUNK]
        ps = client.player_rows([g["id"] for g in chunk])
        summ["player_calls"] += 1
        if ps is None:
            if client.budget_left() <= 0:
                summ["stopped"] = "daily budget spent"
                break
            continue
        got = store.save_players(chunk, ps)
        summ["player_rows"] += got["player_rows"]
        summ["games_loaded"] += got["games_loaded"]
        summ["games_missing"] += got["games_missing"]
        series_ids.update(g["series_id"] for g in chunk if g.get("series_id"))
        if verbose:
            print(f"  players {chunk[0]['start'][:10]}..{chunk[-1]['start'][:10]}: {got}", flush=True)
    summ["series_rebuilt"] = store.rebuild_series(series_ids)
    if names:
        summ["names"] = refresh_names()
    spent = {k: client.COUNTERS[k] - req0.get(k, 0) for k in client.COUNTERS}
    summ.update(requests=spent, seconds=round(time.time() - t_start, 1), store_counts=store.counts())
    return summ


def refresh_names() -> dict:
    """Pro names (notable_players) and the names of teams without one."""
    out = {"players": 0, "teams": 0}
    pros = client.notable_players()
    if pros:
        when = store._now()
        out["players"] = store.upsert("players", [{**p, "updated_at": when} for p in pros])
    known = set(store.teams())
    ids = set()
    for g in store.rows("games"):
        for t in (g.get("radiant_team_id"), g.get("dire_team_id")):
            if t and t not in known:
                ids.add(t)
    ids = sorted(ids)
    for i in range(0, len(ids), 400):
        tm = client.teams(ids[i:i + 400])
        if tm:
            when = store._now()
            out["teams"] += store.upsert("teams", [{**t, "updated_at": when} for t in tm])
    return out


def _fallback(t0: int, t1: int, tiers, verbose: bool) -> dict:
    """/proMatches pages + one detail call per game (explorer down)."""
    rep = {"fallback_listed": 0, "fallback_details": 0}
    games, before = [], None
    for _ in range(10):
        page = client.pro_matches(before)
        if not page:
            break
        games.extend(g for g in page if t0 <= (g.get("start_time") or 0) < t1)
        before = min(g["id"] for g in page if g.get("id"))
        if min(g.get("start_time") or 0 for g in page) < t0:
            break
    if not games:
        return rep
    store.save_leagues(games)
    store.save_games(games)
    rep["fallback_listed"] = len(games)
    loaded = {g["id"] for g in store.rows("games", {"id": [g["id"] for g in games]}) if g.get("players_loaded")}
    for g in games:
        if g["id"] in loaded or rep["fallback_details"] >= FALLBACK_MAX_DETAIL:
            continue
        det = client.match_detail(g["id"])
        rep["fallback_details"] += 1
        if not det:
            continue
        gg = {**g, **{k: v for k, v in det["game"].items() if v is not None}}
        if gg.get("tier") and gg["tier"] not in tiers:
            continue
        store.save_games([gg])
        store.save_players([gg], det["players"])
        if det.get("teams"):
            store.upsert("teams", [{**t, "updated_at": store._now()} for t in det["teams"]])
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Backfill pro Dota 2 games from OpenDota (read-only).")
    ap.add_argument("--days", type=float, default=3)
    ap.add_argument("--since", default=None, help="ISO start (overrides --days)")
    ap.add_argument("--until", default=None, help="ISO end (default now)")
    ap.add_argument("--db", default=None, help="SQLAlchemy URL; default ESPORTS_DB_URL / the backend DB")
    ap.add_argument("--tiers", default=",".join(client.TIERS))
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    tiers = tuple(t.strip() for t in a.tiers.split(",") if t.strip())
    out = run(a.days, a.since, a.until, a.db, tiers, verbose=not a.quiet)
    print(json.dumps(out, indent=1, default=str))
    return 0 if "error" not in out else 2


if __name__ == "__main__":
    sys.exit(main())
