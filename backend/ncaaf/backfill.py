"""
Pull finished FBS games from ESPN into the ncaaf store.

    cd backend
    py -3 -m ncaaf.backfill                       # both seasons (2025, 2026 to date)
    py -3 -m ncaaf.backfill --days 4              # the last four Eastern dates
    py -3 -m ncaaf.backfill --since 2026-11-01 --until 2026-11-23
    py -3 -m ncaaf.backfill --upcoming            # also the next 7 days' boards (lines), no boxes
    py -3 -m ncaaf.backfill --keep-raw            # also archive each summary locally (_data/raw)

RESUMABLE AND IDEMPOTENT, at two levels:
  - a DATE whose every final game's box is stored (`ncaaf_dates.complete`)
    and that is more than RESCAN_DAYS old is not asked for again;
  - a GAME whose box is stored (`ncaaf_games.done`) is never fetched again; a
    game ESPN could not serve is retried on the next run, up to MAX_ATTEMPTS.
A run stopped part-way (or a network failure) picks up where it left off, and
re-running over stored dates writes the same rows (store.upsert).

THE LINE. A summary's pickcenter carries the DraftKings line for 2026 games
and nothing for 2025 games (the archived season); for a final game stored
without a line, the core API's pre-game line is fetched once (client.
core_odds — the in-game "Live Odds" provider is never read).

COST: one scoreboard call per date (~150 dates a season, most of them empty
weekdays) + one summary per final game (~850-900 a season) + one core-odds
call per final game without a line (the 2025 season). Every call goes
through client._get: at most MAX_RPS per second to ESPN in total, with
retries and backoff. Summaries are fetched by WORKERS threads sharing that
one pacer — the threads hide latency, the pacer sets the rate — and every
database write happens on the calling thread.

Read-only against ESPN; writes only to the store it is pointed at.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import gzip
import json
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import client, store

log = logging.getLogger("baseline.ncaaf.backfill")

MAX_ATTEMPTS = 4
RESCAN_DAYS = 3          # stat corrections land in the first days; older complete dates are final
WORKERS = 4
UPCOMING_DAYS = 7        # books post Saturday's props during the week
# season -> (first Eastern date scanned, last). None = yesterday. The 2025
# season opened 2025-08-23 (week 0) and ended with the national
# championship on 2026-01-19.
SEASONS = {2025: ("2025-08-20", "2026-01-21"), 2026: ("2026-08-20", None)}
RAW_DIR = os.path.join(os.path.dirname(store.LOCAL_DB), "raw")


def today_et() -> _dt.date:
    try:
        from zoneinfo import ZoneInfo
        return _dt.datetime.now(ZoneInfo("America/New_York")).date()
    except Exception:  # noqa: BLE001
        return (_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(hours=5)).date()


def season_of(d: _dt.date) -> int:
    return client.season_of_date(d)


def _span(a: _dt.date, b: _dt.date) -> list:
    out, d = [], a
    while d <= b:
        out.append(d)
        d += _dt.timedelta(days=1)
    return out


def plan_dates(days=None, since=None, until=None, seasons=None, today: _dt.date = None) -> list:
    """The Eastern dates to scan, oldest first."""
    today = today or today_et()
    yday = today - _dt.timedelta(days=1)
    end = _dt.date.fromisoformat(until) if until else yday
    if since:
        return _span(_dt.date.fromisoformat(since), end)
    if days:
        return _span(end - _dt.timedelta(days=max(1, int(days)) - 1), end)
    out = []
    for yr in (seasons or sorted(SEASONS)):
        a, b = SEASONS[yr]
        a, b = _dt.date.fromisoformat(a), (_dt.date.fromisoformat(b) if b else yday)
        out.extend(_span(a, min(b, end)))
    return out


def _fetch(event: dict, need_line: bool):
    js = client.summary(event["id"])
    core = None
    if js is not None and need_line:
        pc = client.parse_odds_block((js or {}).get("pickcenter"))
        if pc["total"] is None and pc["spread_home"] is None:
            od = client.parse_odds_block((js or {}).get("odds"))
            if od["total"] is None and od["spread_home"] is None:
                core = client.core_odds(event["id"])
    return event, js, core


def _archive(season, gid, js) -> None:
    try:
        d = os.path.join(RAW_DIR, str(season))
        os.makedirs(d, exist_ok=True)
        with gzip.open(os.path.join(d, f"{gid}.json.gz"), "wt", encoding="utf-8") as fh:
            json.dump(client.trim_summary(js), fh)
    except Exception as exc:  # noqa: BLE001 — the archive is optional
        log.warning("ncaaf raw archive failed for %s: %s", gid, exc)


def run(days=None, since=None, until=None, verbose: bool = False, db: str = None,
        workers: int = WORKERS, seasons=None, upcoming: bool = False, max_games: int = None,
        keep_raw: bool = False) -> dict:
    """Backfill; returns a report (dates scanned, games stored, requests spent).
    Never raises."""
    t0 = time.time()
    rep = {"dates": 0, "dates_skipped": 0, "dates_failed": [], "events": 0, "finals": 0,
           "stored": 0, "already": 0, "failed": 0, "gave_up": 0, "player_rows": 0, "with_line": 0,
           "core_lines": 0}
    try:
        if store.init(db) is None:
            return {"error": "no database — pass db= / --db or set NCAAF_DB_URL"}
        start_req = dict(client.COUNTERS)
        today = today_et()
        dates = plan_dates(days, since, until, seasons, today)
        if upcoming:
            dates += [today + _dt.timedelta(days=i) for i in range(UPCOMING_DAYS)]
        state = store.dates_state()
        budget = int(max_games) if max_games else None
        for d in dates:
            ds = d.isoformat()
            s = state.get(ds) or {}
            if s.get("complete") and (today - d).days > RESCAN_DAYS:
                rep["dates_skipped"] += 1
                continue
            events = client.scoreboard(ds)
            if events is None:
                rep["dates_failed"].append(ds)
                continue
            rep["dates"] += 1
            rep["events"] += len(events)
            store.save_scoreboard(ds, events)
            finals = [e for e in events if e.get("status") == "STATUS_FINAL"]
            rep["finals"] += len(finals)
            gs = store.game_states([e["id"] for e in finals])
            todo = []
            for e in finals:
                g = gs.get(e["id"]) or {}
                if g.get("done"):
                    rep["already"] += 1
                elif int(g.get("attempts") or 0) >= MAX_ATTEMPTS:
                    rep["gave_up"] += 1
                else:
                    need = g.get("total") is None and g.get("spread_home") is None and e.get("total") is None
                    todo.append((e, int(g.get("attempts") or 0), need))
            if budget is not None:
                todo = todo[:max(0, budget)]
                budget -= len(todo)
            if todo:
                prev = {e["id"]: a for e, a, _ in todo}
                with ThreadPoolExecutor(max_workers=max(1, int(workers))) as ex:
                    futs = [ex.submit(_fetch, e, need) for e, _, need in todo]
                    for fu in as_completed(futs):
                        try:
                            ev, js, core = fu.result()
                        except Exception as exc:  # noqa: BLE001 — Rule 2
                            log.warning("ncaaf summary future failed: %s", exc)
                            continue
                        parsed = client.parse_summary(js, ev) if js else {}
                        if not parsed or not parsed.get("player_games"):
                            store.mark_attempt(ev["id"], prev.get(ev["id"], 0) + 1)
                            rep["failed"] += 1
                            continue
                        src = "pickcenter" if (parsed["game"].get("total") is not None
                                               or parsed["game"].get("spread_home") is not None) else None
                        w = store.save_game(parsed, attempts=prev.get(ev["id"], 0) + 1, odds_source=src)
                        if core is not None:
                            co = client.parse_core_odds(core)
                            if store.save_line(ev["id"], co, "core"):
                                rep["core_lines"] += 1
                                src = "core"
                        if keep_raw:
                            _archive(parsed["game"].get("season"), ev["id"], js)
                        rep["stored"] += 1
                        rep["player_rows"] += int(w.get("player_games") or 0)
                        if src:
                            rep["with_line"] += 1
            gs = store.game_states([e["id"] for e in finals])
            n_done = sum(1 for e in finals if (gs.get(e["id"]) or {}).get("done"))
            store.save_date(ds, season_of(d), len(events), len(finals), n_done,
                            complete=(n_done == len(finals) and d < today))
            if verbose and (events or d.weekday() == 0):
                print(f"  {ds}  events={len(events):3d} final={len(finals):3d} fetched={len(todo):3d} "
                      f"done={n_done:3d}  req={client.COUNTERS['requests'] - start_req.get('requests', 0)} "
                      f"t={time.time() - t0:.0f}s", flush=True)
            if budget is not None and budget <= 0:
                break
        rep["requests"] = {k: client.COUNTERS[k] - start_req.get(k, 0) for k in client.COUNTERS}
        rep["seconds"] = round(time.time() - t0, 1)
        rep["store_counts"] = store.counts()
        return rep
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("ncaaf backfill failed: %s", exc)
        rep["error"] = str(exc)[:200]
        return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Backfill FBS box scores from ESPN (read-only).")
    ap.add_argument("--days", type=int, default=None)
    ap.add_argument("--since", default=None, help="first Eastern date, YYYY-MM-DD")
    ap.add_argument("--until", default=None, help="last Eastern date, YYYY-MM-DD (default yesterday)")
    ap.add_argument("--seasons", default=None, help="comma list of seasons, e.g. 2025,2026")
    ap.add_argument("--db", default=None, help="SQLAlchemy URL; default the local ncaaf/_data/ncaaf.sqlite")
    ap.add_argument("--workers", type=int, default=WORKERS)
    ap.add_argument("--max-games", type=int, default=None)
    ap.add_argument("--upcoming", action="store_true", help="also store the next 7 days' boards")
    ap.add_argument("--keep-raw", action="store_true", help="archive each trimmed summary under _data/raw")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    db = a.db or ("sqlite:///" + store.LOCAL_DB.replace("\\", "/"))
    seasons = [int(x) for x in a.seasons.split(",")] if a.seasons else None
    out = run(a.days, a.since, a.until, verbose=not a.quiet, db=db, workers=a.workers,
              seasons=seasons, upcoming=a.upcoming, max_games=a.max_games, keep_raw=a.keep_raw)
    print(json.dumps(out, indent=1, default=str))
    return 0 if "error" not in out else 2


if __name__ == "__main__":
    sys.exit(main())
