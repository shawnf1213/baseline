"""
Pull pro League of Legends games from Leaguepedia into the lol store.

    cd backend
    py -3 -m esports.lol.backfill --since 2024-06-01T00:00:00Z --scope primary --tournaments \
        --db sqlite:///esports/lol/_data/lol.sqlite --cache esports/lol/_data/cargo_cache

COST, NOT TIME, IS THE CONSTRAINT (client.py: 500 rows a query, anonymous
rate limit, a 1,500-query daily budget). The window is read in monthly
slices; each slice is three paged queries — the games (ScoreboardGames), the
series (MatchSchedule) and the player rows (ScoreboardPlayers, ~10-15 pages a
month in season for the top leagues). The tier-1 backfill 2024-06-01 ->
2026-11-24 took 249 queries in 54 minutes (11/24); a 3-day refresh is 4-8.

SCOPE. "primary" (every Primary tournament: the top leagues, the
internationals, the preseason cups) is what the model was backtested on and
what the data job should read; "secondary" adds the tier-2 leagues
(client.SECONDARY_LEAGUES — not backtested); "all" is both.

RESUMABLE AND IDEMPOTENT. Every row is merged on its natural key, so a re-run
rewrites the same rows and adds none. A slice whose three reads all succeeded
is marked done in lol_windows; a done slice that ended more than FROZEN_DAYS
ago is skipped on the next run (results on the wiki can be corrected for a few
days after a game, so recent slices are always re-read). With --cache, every
response of a frozen slice is also kept on disk, so a re-run costs nothing.

Read-only against Leaguepedia; writes only to the store it is pointed at.
Never posts anything.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import logging
import os
import sys
import time

from . import client, store

log = logging.getLogger("baseline.esports.lol.backfill")

FROZEN_DAYS = 5


def _iso(d: _dt.datetime) -> str:
    return d.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(iso: str) -> _dt.datetime:
    return _dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))


def months(t0: _dt.datetime, t1: _dt.datetime):
    """[a, b) slices on calendar-month boundaries (the first and last cut to
    the window)."""
    a = t0
    while a < t1:
        nxt = (a.replace(day=1, hour=0, minute=0, second=0, microsecond=0) + _dt.timedelta(days=32)).replace(day=1)
        b = min(t1, nxt)
        yield a, b
        a = b


def run(days: float = 3, since: str = None, until: str = None, db: str = None, cache_dir: str = None,
        verbose: bool = False, now: _dt.datetime = None, force: bool = False, teams: bool = True,
        tournaments: bool = False, scope: str = "all", upcoming_days: float = 8) -> dict:
    """Backfill [since or now-days, until or now) for one scope ("all",
    "primary", "secondary" — client.scope_where). Returns a summary. When the
    window runs to now, the next `upcoming_days` of the schedule are stored
    too (the format of an upcoming series: service.series_type_for)."""
    if store.init(db) is None:
        return {"error": "no database — pass --db or set ESPORTS_DB_URL"}
    if scope not in client.SCOPES:
        return {"error": f"unknown scope {scope!r}"}
    if cache_dir:
        client.CACHE["dir"] = cache_dir
    now = now or _dt.datetime.now(_dt.timezone.utc)
    t1 = _parse(until) if until else now
    t0 = _parse(since) if since else now - _dt.timedelta(days=float(days))
    req0 = dict(client.COUNTERS)
    summ = {"window": [_iso(t0), _iso(t1)], "scope": scope, "slices": 0, "skipped_done": 0, "failed_slices": 0,
            "games": 0, "player_rows": 0, "series_rows": 0, "series_rebuilt": 0}
    t_start = time.time()
    series_ids = set()
    if tournaments:
        tr = client.tournaments_between(_iso(t0 - _dt.timedelta(days=120)), _iso(t1 + _dt.timedelta(days=1)),
                                        cache=False)
        summ["tournaments"] = store.save_tournaments(tr or [])
    frozen_before = now - _dt.timedelta(days=FROZEN_DAYS)
    for a, b in months(t0, t1):
        a_iso, b_iso = _iso(a), _iso(b)
        wkey = a_iso if scope == "all" else f"{scope}:{a_iso}"
        frozen = b <= frozen_before
        if frozen and not force and (store.window_done(wkey) or (scope != "all" and store.window_done(a_iso))):
            summ["skipped_done"] += 1
            continue
        summ["slices"] += 1
        gs = client.games_between(a_iso, b_iso, cache=frozen, scope=scope)
        ss = client.series_between(a_iso, b_iso, cache=frozen, scope=scope)
        ps = client.players_between(a_iso, b_iso, cache=frozen, scope=scope) if gs is not None else None
        ok = gs is not None and ss is not None and ps is not None
        if gs:
            store.save_games(gs)
            series_ids.update(g["series_id"] for g in gs if g.get("series_id"))
        if ss:
            store.save_series_rows(ss)
            series_ids.update(s["id"] for s in ss if s.get("id"))
        n_pr = store.save_players(gs or [], ps) if ps else 0
        cnt = {"games": len(gs or []), "players": n_pr, "series": len(ss or [])}
        store.mark_window(wkey, b_iso, cnt, done=ok)
        summ["games"] += cnt["games"]
        summ["player_rows"] += n_pr
        summ["series_rows"] += cnt["series"]
        if not ok:
            summ["failed_slices"] += 1
            if client.budget_left() <= 0:
                summ["stopped"] = "daily budget spent"
                break
        if verbose:
            print(f"  {a_iso[:10]} -> {b_iso[:10]}: games {cnt['games']}, series {cnt['series']}, "
                  f"player rows {n_pr}{'' if ok else ' (INCOMPLETE)'} | requests {client.COUNTERS['requests']} "
                  f"cache {client.COUNTERS['cache_hits']} ratelimited {client.COUNTERS['ratelimited']} "
                  f"pace {client.pace_now():.1f}s {time.time() - t_start:.0f}s", flush=True)
    if until is None and upcoming_days and summ.get("stopped") is None:
        up = client.series_between(_iso(now), _iso(now + _dt.timedelta(days=float(upcoming_days))), scope=scope)
        summ["upcoming_series"] = store.save_series_rows(up or [])
    summ["series_rebuilt"] = store.rebuild_series(series_ids)
    summ["players"] = store.refresh_players()
    if teams:
        summ["teams"] = refresh_teams()
    spent = {k: client.COUNTERS[k] - req0.get(k, 0) for k in client.COUNTERS}
    summ.update(requests=spent, seconds=round(time.time() - t_start, 1), store_counts=store.counts())
    return summ


def refresh_teams() -> int:
    """Short codes ("GEN") for team names not yet in lol_teams; a name
    Leaguepedia has no Teams row for is stored without one (not re-asked)."""
    known = set(store.teams())
    names = set()
    for g in store.fetch("games", ("team1", "team2")):
        for t in (g.get("team1"), g.get("team2")):
            if t and t not in known:
                names.add(t)
    if not names:
        return 0
    got = {t["name"]: t for t in client.teams_named(sorted(names))}
    by_page = {t.get("overview_page"): t for t in got.values() if t.get("overview_page")}
    when = store._now()
    out = []
    for n in sorted(names):
        t = got.get(n) or by_page.get(n) or {}
        out.append({"name": n, "short": t.get("short"), "region": t.get("region"),
                    "overview_page": t.get("overview_page"), "updated_at": when})
    return store.upsert("teams", out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Backfill pro LoL games from Leaguepedia (read-only).")
    ap.add_argument("--days", type=float, default=3)
    ap.add_argument("--since", default=None, help="ISO start (overrides --days)")
    ap.add_argument("--until", default=None, help="ISO end (default now)")
    ap.add_argument("--db", default=None, help="SQLAlchemy URL; default ESPORTS_DB_URL / the backend DB")
    ap.add_argument("--cache", default=None, help="directory for cached Cargo responses of frozen slices")
    ap.add_argument("--force", action="store_true", help="re-read slices already marked done")
    ap.add_argument("--no-teams", action="store_true")
    ap.add_argument("--tournaments", action="store_true")
    ap.add_argument("--scope", default="all", choices=client.SCOPES)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if not a.quiet else logging.WARNING)
    if a.cache:
        os.makedirs(a.cache, exist_ok=True)
    out = run(a.days, a.since, a.until, a.db, a.cache, verbose=not a.quiet, force=a.force,
              teams=not a.no_teams, tournaments=a.tournaments, scope=a.scope)
    print(json.dumps(out, indent=1, default=str))
    return 0 if "error" not in out else 2


if __name__ == "__main__":
    sys.exit(main())
