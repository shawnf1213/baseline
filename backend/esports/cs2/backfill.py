"""
Pull the last N days of finished CS2 matches from bo3.gg into the cs2 store.

    cd backend
    py -3 -m esports.cs2.backfill --days 3 --tiers s,a --db sqlite:///D:/path/cs2.sqlite

PACED (client.PACE between calls to one host) and RESUMABLE: a match whose
every finished map already has its player rows (`cs2_matches.done = 1`) is
skipped, so a run that is stopped or fails part-way picks up where it left
off. A match bo3 has not parsed yet (no player stats) is stored without them
and retried on the next run, up to MAX_ATTEMPTS times.

Cost: 1 match-detail call + 1 call per finished map (see client.py). A list
page of 50 matches costs one more call.

Read-only against bo3.gg; writes only to the store it is pointed at. Never
posts anything (SHADOW — esports/__init__.py).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import logging
import sys
import time

from . import client, store

log = logging.getLogger("baseline.esports.cs2.backfill")

MAX_ATTEMPTS = 4


def _iso(d: _dt.datetime) -> str:
    return d.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(days: float = 3, tiers=("s", "a"), db: str = None, max_matches: int = None,
        now: _dt.datetime = None, verbose: bool = True) -> dict:
    """Backfill; returns a summary dict (what was fetched, stored and spent)."""
    if store.init(db) is None:
        return {"error": "no database — pass --db or set ESPORTS_DB_URL"}
    now = now or _dt.datetime.now(_dt.timezone.utc)
    after = _iso(now - _dt.timedelta(days=float(days)))
    before = _iso(now)
    start_req = dict(client.COUNTERS)
    summ = {"window": [after, before], "tiers": list(tiers), "seen": 0, "skipped_done": 0,
            "skipped_attempts": 0, "stored": 0, "no_detail": 0, "maps": 0, "maps_with_stats": 0,
            "player_rows": 0, "per_match_requests": []}
    t0 = time.time()
    for m in client.iter_matches("finished", tiers, after=after, before=before):
        if max_matches and summ["seen"] >= int(max_matches):
            break
        summ["seen"] += 1
        st = store.match_state(m.get("id"))
        if st and st.get("done"):
            summ["skipped_done"] += 1
            continue
        if st and int(st.get("attempts") or 0) >= MAX_ATTEMPTS:
            summ["skipped_attempts"] += 1
            continue
        r0 = client.COUNTERS["requests"]
        det = client.match_detail(m.get("slug") or m.get("id"))
        if not det:
            summ["no_detail"] += 1
            prev = int((st or {}).get("attempts") or 0)
            store.upsert("matches", [{**m, "attempts": prev + 1, "done": 0}])
            continue
        stats = {}
        for g in det["maps"]:
            if g.get("id") is None:
                continue
            if g.get("status") == "finished" or g.get("state") == "done":
                rows = client.game_stats(g["id"])
                if rows:
                    stats[g["id"]] = rows
        wrote = store.save_match(det, stats)
        used = client.COUNTERS["requests"] - r0
        summ["stored"] += 1
        summ["maps"] += len(det["maps"])
        summ["maps_with_stats"] += len(stats)
        summ["player_rows"] += int(wrote.get("player_maps") or 0)
        summ["per_match_requests"].append(used)
        if verbose:
            mm = det["match"]
            print(f"  {mm.get('start', '')[:16]} {mm.get('slug')} tier={mm.get('tier')} "
                  f"bo{mm.get('bo_type')} maps={len(det['maps'])} stats={len(stats)} "
                  f"rows={wrote.get('player_maps')} req={used}", flush=True)
    spent = {k: client.COUNTERS[k] - start_req.get(k, 0) for k in client.COUNTERS}
    pm = summ.pop("per_match_requests")
    summ.update(requests=spent, avg_requests_per_match=(round(sum(pm) / len(pm), 2) if pm else None),
                seconds=round(time.time() - t0, 1), store_counts=store.counts())
    return summ


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Backfill finished CS2 matches from bo3.gg (read-only).")
    ap.add_argument("--days", type=float, default=3)
    ap.add_argument("--tiers", default="s,a", help="comma list of bo3 tiers: s,a,b,c,d")
    ap.add_argument("--db", default=None, help="SQLAlchemy URL; default ESPORTS_DB_URL / the backend DB")
    ap.add_argument("--max-matches", type=int, default=None)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    tiers = tuple(t.strip().lower() for t in a.tiers.split(",") if t.strip())
    out = run(a.days, tiers, a.db, a.max_matches, verbose=not a.quiet)
    import json
    print(json.dumps(out, indent=1, default=str))
    return 0 if "error" not in out else 2


if __name__ == "__main__":
    sys.exit(main())
