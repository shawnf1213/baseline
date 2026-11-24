"""
Pull finished NHL regular-season games into the nhl store.

    cd backend
    py -3 -m nhl.backfill                       # 2025-10-01 -> today, local SQLite
    py -3 -m nhl.backfill --days 3              # the last three days
    py -3 -m nhl.backfill --since 2026-11-01 --db sqlite:///D:/path/nhl.sqlite

ENUMERATE BY WEEK, FETCH BY GAME. One schedule call lists seven days of
games (client.schedule_week); a day whose week call fails falls back to the
per-day score endpoint. Each finished regular-season game then costs one
boxscore call. Two seasons are ~1,650 boxscores + ~60 week calls + ~25
name calls, about 15 minutes at the client's 0.4 s pace.

RESUMABLE AND IDEMPOTENT. A game whose final boxscore is stored
(nhl_games.done = 1) is skipped, so a run that is stopped or fails part-way
picks up where it left off; a failed boxscore is retried on the next run,
up to MAX_ATTEMPTS times. Every write is a merge (store.py).

REGULAR SEASON ONLY by default (game type 2): it is what the members' L10
windows read (src/books/nhl_logs uses the regular-season game log), so the
model and its baselines see the same games. Playoffs (3) can be added with
--types 2,3.

NAMES. Boxscores carry "J. Staal"; books print "Jordan Staal". After the
games, the stats API's season summaries supply every full name (two calls
per season for goalies, ten paged calls for skaters) and the player landing
page covers anyone they miss.

Read-only against the NHL; writes only to the store it is pointed at.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import logging
import sys
import time

from . import client, store

log = logging.getLogger("baseline.nhl.backfill")

DEFAULT_START = "2025-10-01"     # the 2025-26 regular season opened 2025-10-07
MAX_ATTEMPTS = 4
MAX_LANDING = 400                # landing-page name lookups per run (bounded)


def _d(s) -> _dt.date:
    return _dt.date.fromisoformat(str(s)[:10])


def _enumerate(start: _dt.date, end: _dt.date, verbose: bool) -> list:
    """Every game stub dated start..end (inclusive), oldest first."""
    seen, out = set(), []
    d = start
    while d <= end:
        wk = client.schedule_week(d.isoformat())
        if wk is None:
            # the week call failed: fall back to seven daily score calls
            for i in range(7):
                day = d + _dt.timedelta(days=i)
                if day > end:
                    break
                for g in client.score_day(day.isoformat()) or []:
                    if g["id"] not in seen:
                        seen.add(g["id"])
                        out.append(g)
            d = d + _dt.timedelta(days=7)
            continue
        for g in wk["games"]:
            if g["id"] not in seen and g.get("date") and start <= _d(g["date"]) <= end:
                seen.add(g["id"])
                out.append(g)
        nxt = wk.get("next")
        nd = _d(nxt) if nxt else d + _dt.timedelta(days=7)
        d = nd if nd > d else d + _dt.timedelta(days=7)
        if verbose:
            print(f"  schedule through {d.isoformat()}: {len(out)} games listed", flush=True)
    out.sort(key=lambda g: (g.get("date") or "", g.get("start_utc") or "", g["id"]))
    return out


def run(days: float = None, since: str = None, verbose: bool = False, db: str = None,
        until: str = None, game_types=(2,), names: bool = True, max_games: int = None) -> dict:
    """Backfill finished games; returns a report (what was fetched, stored and
    spent). Never raises."""
    t0 = time.time()
    try:
        if store.init(db) is None:
            return {"error": "no database — pass db= (the CLI defaults to the local SQLite file)"}
        today = _dt.date.today()
        end = _d(until) if until else today
        if since:
            start = _d(since)
        elif days is not None:
            start = today - _dt.timedelta(days=float(days))
        else:
            start = _d(DEFAULT_START)
        req0 = dict(client.COUNTERS)
        rep = {"window": [start.isoformat(), end.isoformat()], "game_types": list(game_types),
               "listed": 0, "skipped_type": 0, "skipped_done": 0, "skipped_not_final": 0,
               "skipped_attempts": 0, "fetched": 0, "stored": 0, "failed": 0,
               "skater_rows": 0, "goalie_rows": 0}
        stubs = _enumerate(start, end, verbose)
        rep["listed"] = len(stubs)
        seasons = set()
        for g in stubs:
            if max_games and rep["fetched"] >= int(max_games):
                break
            if g.get("game_type") not in tuple(game_types):
                rep["skipped_type"] += 1
                continue
            st = store.game_state(g["id"])
            if st and st.get("done"):
                rep["skipped_done"] += 1
                seasons.add(st.get("season"))
                continue
            store.save_stub(g)
            if str(g.get("state") or "") not in client.DONE_STATES:
                rep["skipped_not_final"] += 1
                continue
            if st and int(st.get("attempts") or 0) >= MAX_ATTEMPTS:
                rep["skipped_attempts"] += 1
                continue
            rep["fetched"] += 1
            box = client.boxscore(g["id"])
            if not box:
                rep["failed"] += 1
                prev = int((st or {}).get("attempts") or 0)
                store.upsert("games", [{**{k: g.get(k) for k in ("id", "season", "game_type", "date", "start_utc",
                                                                  "state", "home", "away", "neutral_site", "venue")},
                                        "done": 0, "attempts": prev + 1}])
                continue
            wrote = store.save_box(box, g)
            seasons.add(box["game"].get("season"))
            rep["stored"] += 1
            rep["skater_rows"] += int(wrote.get("player_games") or 0)
            rep["goalie_rows"] += int(wrote.get("goalie_games") or 0)
            if verbose and rep["stored"] % 25 == 0:
                print(f"  {box['game'].get('date')} {box['game'].get('away')}@{box['game'].get('home')} "
                      f"stored={rep['stored']} requests={client.COUNTERS['requests'] - req0['requests']} "
                      f"{time.time() - t0:.0f}s", flush=True)
        if names:
            rep["names"] = refresh_names(sorted(s for s in seasons if s), verbose=verbose)
        rep["requests"] = {k: client.COUNTERS[k] - req0.get(k, 0) for k in client.COUNTERS}
        rep["seconds"] = round(time.time() - t0, 1)
        rep["store_counts"] = store.counts()
        return rep
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nhl backfill failed: %s", exc)
        return {"error": str(exc)[:200], "seconds": round(time.time() - t0, 1)}


def refresh_names(seasons: list, verbose: bool = False) -> dict:
    """Full names for every stored player: season summaries first, then the
    landing page for whoever is still a boxscore placeholder."""
    out = {"summary_rows": 0, "landing": 0, "still_unnamed": 0}
    for s in seasons:
        sk = client.skater_names(s)
        gk = client.goalie_names(s)
        out["summary_rows"] += store.save_names(sk + gk, source="stats")
        if verbose:
            print(f"  names {s}: {len(sk)} skaters, {len(gk)} goalies", flush=True)
    missing = store.unnamed_player_ids()
    for pid in missing[:MAX_LANDING]:
        e = client.player_landing(pid)
        if e:
            out["landing"] += store.save_names([e], source="landing")
    out["still_unnamed"] = len(store.unnamed_player_ids())
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Backfill finished NHL games from api-web.nhle.com (read-only).")
    ap.add_argument("--days", type=float, default=None)
    ap.add_argument("--since", default=None, help="YYYY-MM-DD (default 2025-10-01)")
    ap.add_argument("--until", default=None, help="YYYY-MM-DD inclusive (default today)")
    ap.add_argument("--db", default=store.LOCAL_DB_URL, help="SQLAlchemy URL (default: backend/nhl/_data/nhl.sqlite)")
    ap.add_argument("--types", default="2", help="game types: 2 regular season, 3 playoffs")
    ap.add_argument("--max-games", type=int, default=None)
    ap.add_argument("--no-names", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    types = tuple(int(t) for t in a.types.split(",") if t.strip())
    out = run(a.days, a.since, verbose=not a.quiet, db=a.db, until=a.until, game_types=types,
              names=not a.no_names, max_games=a.max_games)
    print(json.dumps(out, indent=1, default=str))
    return 0 if "error" not in out else 2


if __name__ == "__main__":
    sys.exit(main())
