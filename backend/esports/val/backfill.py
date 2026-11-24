"""
Pull finished Valorant matches from bo3.gg into the val store.

    cd backend
    py -3 -m esports.val.backfill --days 365 --tiers s,a,b,c --db sqlite:///esports/val/_data/val.sqlite

PACED (client.PACE between calls to one host) and RESUMABLE: a match whose
every finished map already has its player rows (`val_matches.done = 1`) is
skipped, so a run that is stopped part-way picks up where it left off. A match
bo3 has not parsed yet (maps "in_queue", no players) is stored without them
and retried on the next run, up to MAX_ATTEMPTS times.

Cost: 1-2 calls per match (players_stats, plus the lineup only when a Riot
account in the match is not mapped to a bo3 player yet; client.py) and one
list page per 50 matches — the 12-month backfill (3,273 matches) took ~4,700.
Stops at the first bot challenge (never pursued).

Read-only against bo3.gg; writes only to the store it is pointed at. Never
posts anything.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import logging
import sys
import time

from . import client, store

log = logging.getLogger("baseline.esports.val.backfill")

MAX_ATTEMPTS = 4
# bo3 parses a Valorant match hours after it ends (11/24: the day's matches sat
# "waiting"); an unparsed match this young is re-read without spending one of
# its MAX_ATTEMPTS, so the 6-hourly refresh cannot use them up before bo3 has
# had time to parse it.
GRACE_H = 72


def _iso(d: _dt.datetime) -> str:
    return d.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _young(start: str, now: _dt.datetime) -> bool:
    try:
        d = _dt.datetime.fromisoformat(str(start).replace("Z", "+00:00"))
        return (now - d).total_seconds() < GRACE_H * 3600
    except (TypeError, ValueError):
        return False


def run(days: float = 3, tiers=client.TIERS, db: str = None, max_matches: int = None, since: str = None,
        before: str = None, now: _dt.datetime = None, verbose: bool = True) -> dict:
    """Backfill; returns a summary dict (what was fetched, stored and spent)."""
    if store.init(db) is None:
        return {"error": "no database — pass --db or set ESPORTS_DB_URL"}
    now = now or _dt.datetime.now(_dt.timezone.utc)
    after = since or _iso(now - _dt.timedelta(days=float(days)))
    before = before or _iso(now)
    start_req = dict(client.COUNTERS)
    summ = {"window": [after, before], "tiers": list(tiers), "seen": 0, "skipped_done": 0,
            "skipped_attempts": 0, "stored": 0, "no_stats": 0, "unparsed": 0, "maps": 0, "maps_with_stats": 0,
            "player_rows": 0, "lineups_fetched": 0, "lineups_cached": 0, "blocked": False}
    # Riot accounts already mapped to bo3 players: a match whose ten accounts
    # are all known needs no lineup call (one call per match instead of two)
    known = {}
    for p in store.players():
        vid = p.get("vlr_player_id")
        if vid:
            known[vid] = {"vlr_player_id": vid, "player_id": p["id"] if (p.get("id") or 0) > 0 else None,
                          "nickname": p.get("nickname"), "slug": p.get("slug"), "game_name": p.get("game_name"),
                          "team_id": p.get("team_id")}
    t0 = time.time()
    for m in client.iter_matches("finished", tiers, after=after, before=before):
        if client.COUNTERS["blocked"] > start_req.get("blocked", 0):
            summ["blocked"] = True                       # a challenge: stop, never pursue
            break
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
        maps = client.match_stats(m["id"], m)
        young = _young(m.get("start"), now)
        if not maps:
            summ["no_stats"] += 1
            prev = int((st or {}).get("attempts") or 0)
            store.upsert("matches", [{**{k: v for k, v in m.items() if k != "teams"},
                                      "attempts": prev if young else prev + 1, "done": 0,
                                      "fetched_at": _iso(now)}])
            if m.get("teams"):
                store.upsert("teams", [{**t, "updated_at": _iso(now)} for t in m["teams"] if t.get("id")])
            continue
        with_rows = [g for g in maps if g.get("players")]
        names = {}
        if with_rows:
            vids = {p.get("vlr_player_id") for g in with_rows for p in g["players"] if p.get("vlr_player_id")}
            if vids and vids <= known.keys():
                names = {v: known[v] for v in vids}
                summ["lineups_cached"] += 1
            else:
                names = client.lineup(m["id"])
                known.update(names)
                summ["lineups_fetched"] += 1
        else:
            summ["unparsed"] += 1
        wrote = store.save_match(m, maps, names, count_attempt=bool(with_rows) or not young)
        summ["stored"] += 1
        summ["maps"] += len(maps)
        summ["maps_with_stats"] += len(with_rows)
        summ["player_rows"] += int(wrote.get("player_maps") or 0)
        if verbose:
            print(f"  {(m.get('start') or '')[:16]} {m.get('slug')} tier={m.get('tier')} bo{m.get('bo_type')} "
                  f"maps={len(maps)} stats={len(with_rows)} rows={wrote.get('player_maps')} "
                  f"names={len(names)}", flush=True)
    spent = {k: client.COUNTERS[k] - start_req.get(k, 0) for k in client.COUNTERS}
    summ.update(requests=spent, seconds=round(time.time() - t0, 1), store_counts=store.counts())
    return summ


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Backfill finished Valorant matches from bo3.gg (read-only).")
    ap.add_argument("--days", type=float, default=3)
    ap.add_argument("--since", default=None, help="ISO start (overrides --days)")
    ap.add_argument("--before", default=None, help="ISO end (default now)")
    ap.add_argument("--tiers", default="s,a,b,c", help="comma list of bo3 tiers: s,a,b,c")
    ap.add_argument("--db", default=None, help="SQLAlchemy URL; default ESPORTS_DB_URL / the backend DB")
    ap.add_argument("--max-matches", type=int, default=None)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    tiers = tuple(t.strip().lower() for t in a.tiers.split(",") if t.strip())
    out = run(a.days, tiers, a.db, a.max_matches, since=a.since, before=a.before, verbose=not a.quiet)
    import json
    print(json.dumps(out, indent=1, default=str))
    return 0 if "error" not in out else 2


if __name__ == "__main__":
    sys.exit(main())
