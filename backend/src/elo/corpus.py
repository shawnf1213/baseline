"""
The results corpus behind our own Elo (FREEZE_LOG 17, Signal 2).

SOURCE. Sofascore's per-category day schedule, the same endpoint the slate
already reads for ATP and WTA (`/category/{id}/scheduled-events/{date}` on the
www host; the sport-level endpoint 404s). Five categories cover the pools the
operator asked for:

    ATP 3 · WTA 6 · Challenger 72 · ITF Men 785 · ITF Women 213

Measured 2026-10-13 (one mid-October day): 14 / 44 / 159 / 433 / 405 events,
about 770 finished singles results a day across the five. The response is one
page per category per day. Every fetch goes through sofascore_client._get —
the throttled proxy path with its breaker — and the backfill paces itself
(seconds between requests, never a burst).

WHAT IS KEPT. Singles only (a "/" in either name is doubles), finished results
with a winner: status 100 (ended), 92 (retired — the match reached a decision)
and 93 (defaulted). Walkovers (91), cancellations and postponements are not
results. Surface comes from the client's own groundType resolver, so it is
the same read the projections use.

RESUMABLE. Each (category, day) that returned HTTP 200 is marked in the
durable cache; a refused or failed day is left unmarked and retried on the
next pass. A day older than the 48-hour refresh window is never re-read once
marked — results are immutable.
"""
from __future__ import annotations

import json
import logging
import random
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.elo.corpus")

CATEGORIES = {3: ("ATP", "ATP"), 6: ("WTA", "WTA"), 72: ("Challenger", "ATP"),
              785: ("ITF Men", "ATP"), 213: ("ITF Women", "WTA"),
              # WTA 125 is its OWN Sofascore category (871) and was missing from
              # the corpus until 2026-10-15 — the women's Challenger tier, and the
              # home of tournaments we post (Montreux, Ljubljana, Contrexéville).
              871: ("WTA 125", "WTA")}
# NOT FETCHED (stated gap): Davis Cup (76), Billie Jean King Cup (74) and
# United Cup (1705) — real singles results, but ties are a few weeks a year and
# the per-day schedule would cost a request for every day of five years.
RESULT_CODES = {100, 92, 93}
_MARK = "elo_day:%s:%s"


def _mark_key(cat_id, day):
    return _MARK % (cat_id, day)


def normalize(e: dict, cat_id: int) -> dict | None:
    """One schedule event -> a tennis_matches row, or None when it is not a
    singles result."""
    ht, at = e.get("homeTeam") or {}, e.get("awayTeam") or {}
    hn, an = ht.get("name") or "", at.get("name") or ""
    if not hn or not an or "/" in hn or "/" in an:
        return None
    if ht.get("subTeams") or at.get("subTeams"):
        return None
    st = e.get("status") or {}
    code = st.get("code")
    if st.get("type") != "finished" or code not in RESULT_CODES:
        return None
    winner = e.get("winnerCode")
    if winner not in (1, 2):
        return None
    ts = int(e.get("startTimestamp") or 0)
    if not ts:
        return None
    try:
        from ..api.sofascore_client import _infer_surface_from_event, tie_meta_for_event
    except Exception:  # noqa: BLE001
        _infer_surface_from_event = lambda ev: None  # noqa: E731
        tie_meta_for_event = lambda ev: None         # noqa: E731
    try:
        surface = _infer_surface_from_event(e)
    except Exception:  # noqa: BLE001
        surface = None
    indoor = None
    try:
        gt = " ".join(str(x) for x in (e.get("groundType"),
                                        (e.get("tournament") or {}).get("groundType"),
                                        ((e.get("tournament") or {}).get("uniqueTournament") or {}).get("groundType"))
                      if x).lower()
        if gt:
            indoor = 1 if "indoor" in gt else 0
    except Exception:  # noqa: BLE001
        indoor = None
    hs, as_ = e.get("homeScore") or {}, e.get("awayScore") or {}
    sets = []
    for i in range(1, 6):
        a, b = hs.get("period%d" % i), as_.get("period%d" % i)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            sets.append("%d-%d" % (a, b))
    cat_name, tour = CATEGORIES.get(cat_id, ("?", "?"))
    t = e.get("tournament") or {}
    return {
        "event_id": int(e.get("id")),
        "start_timestamp": ts,
        "day": datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d"),
        "category": cat_name, "tour": tour,
        "tournament": (t.get("uniqueTournament") or {}).get("name") or t.get("name"),
        "unique_tournament_id": (t.get("uniqueTournament") or {}).get("id"),
        "round_name": (e.get("roundInfo") or {}).get("name"),
        "surface": surface if surface in ("Hard", "Clay", "Grass") else None,
        "indoor": indoor,
        "home_id": ht.get("id"), "away_id": at.get("id"),
        "home_name": hn, "away_name": an,
        "winner": int(winner), "status_code": int(code),
        "home_sets": hs.get("current"), "away_sets": as_.get("current"),
        "score": " ".join(sets),
    }


def fetch_day(cat_id: int, day: str) -> tuple:
    """(rows, http_status, events_seen) for one category on one day."""
    from ..api import sofascore_client as sc
    data, status = sc._get(f"{sc.BASE_URL}/category/{cat_id}/scheduled-events/{day}", with_status=True)
    evs = (data or {}).get("events") if isinstance(data, dict) else None
    evs = evs or []
    rows = []
    for e in evs:
        try:
            r = normalize(e, cat_id)
        except Exception:  # noqa: BLE001
            r = None
        if r:
            rows.append(r)
    # Estimated payload size (uncompressed JSON) for the weekly jobs line.
    try:
        nbytes = len(json.dumps(data, separators=(",", ":"))) if isinstance(data, (dict, list)) else 0
    except Exception:  # noqa: BLE001
        nbytes = 0
    return rows, status, len(evs), nbytes


def store_day(cat_id: int, day: str, mark: bool = True) -> dict:
    """Fetch + upsert one category-day. Marks it done only on HTTP 200."""
    from .. import database
    rows, status, seen, nbytes = fetch_day(cat_id, day)
    written = database.tennis_matches_upsert(rows) if rows else 0
    if status == 200 and mark:
        database.cache_set(_mark_key(cat_id, day), {"n": written, "seen": seen, "at": time.time()})
    return {"cat": cat_id, "day": day, "status": status, "seen": seen, "results": len(rows), "written": written,
            "bytes": nbytes}


def day_done(cat_id: int, day: str) -> bool:
    from .. import database
    return bool(database.cache_get(_mark_key(cat_id, day)))


def days_back(n: int, end: datetime = None) -> list:
    """The n calendar days ending yesterday (UTC), newest first."""
    end = end or (datetime.now(timezone.utc) - timedelta(days=1))
    return [(end - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]


def backfill(days: list, pace_s: float = 2.5, categories=None, stop_after_blocked: int = 12,
             log_every: int = 25) -> dict:
    """Walk (day, category) pairs that are not yet marked, pacing requests.
    Stops early after `stop_after_blocked` consecutive non-200 answers so a
    refusal is never hammered. Returns a summary."""
    cats = list(categories or CATEGORIES.keys())
    done = skipped = blocked = results = 0
    nbytes = 0
    consecutive_bad = 0
    t0 = time.time()
    for day in days:
        for cid in cats:
            if day_done(cid, day):
                skipped += 1
                continue
            out = store_day(cid, day)
            nbytes += out.get("bytes") or 0
            if out["status"] == 200:
                consecutive_bad = 0
                done += 1
                results += out["results"]
            else:
                blocked += 1
                consecutive_bad += 1
                logger.warning("ELO corpus | %s cat %s -> HTTP %s", day, cid, out["status"])
                if consecutive_bad >= stop_after_blocked:
                    logger.error("ELO corpus | %d refusals in a row — stopping this pass", consecutive_bad)
                    return {"done": done, "skipped": skipped, "blocked": blocked, "results": results,
                            "stopped": "refused", "elapsed_s": round(time.time() - t0), "bytes_est": nbytes}
            if done and done % log_every == 0:
                logger.info("ELO corpus | %d fetched, %d results, %d refused, %.0fs",
                            done, results, blocked, time.time() - t0)
            time.sleep(max(0.5, pace_s + random.uniform(-0.5, 0.8)))
    return {"done": done, "skipped": skipped, "blocked": blocked, "results": results,
            "stopped": None, "elapsed_s": round(time.time() - t0), "bytes_est": nbytes}


def refresh_recent(days: int = 2, pace_s: float = 2.0) -> dict:
    """Re-read the last `days` days (results land late, and today's day marker
    is never trusted): unmarked re-fetch, upsert, then mark."""
    from .. import database
    todays = days_back(days + 1, end=datetime.now(timezone.utc))
    out = {"fetched": 0, "results": 0, "refused": 0, "bytes_est": 0}
    t0 = time.time()
    for day in todays:
        for cid in CATEGORIES:
            r = store_day(cid, day, mark=(day != todays[0]))
            out["fetched"] += 1
            out["results"] += r["results"]
            out["bytes_est"] += r.get("bytes") or 0
            if r["status"] != 200:
                out["refused"] += 1
            time.sleep(max(0.5, pace_s + random.uniform(-0.3, 0.6)))
    out["elapsed_s"] = round(time.time() - t0)
    return out


# ── ELO REPLAY ───────────────────────────────────────────────────────────────
_META_KEY = "elo_meta"


def _rankings() -> dict:
    try:
        from ..api.sofascore_client import get_current_rankings
        return get_current_rankings() or {}
    except Exception:  # noqa: BLE001
        return {}


def rebuild(full: bool = False, seeded: bool = True) -> dict:
    """Replay results into tennis_elo.

    full=True, seeded=True (the calibration ruling, 2026-10-14): pass 1 is a
    flat-1500 replay of the whole corpus, from which the seed table is fitted
    (src/elo/seeding.fit); pass 2 replays again with level-aware starts and is
    what gets stored, together with the seed table in elo_meta.seeding.
    full=False: incremental — load the stored state, apply every result newer
    than the last processed timestamp with the stored seeds for any newcomer,
    write back the touched players."""
    from .. import database
    from . import Ratings
    from . import seeding as _seed
    meta = database.cache_get(_META_KEY) or {}
    since = 0 if full else int(meta.get("last_ts") or 0)
    rankings = _rankings()
    corpus_end = int(datetime.now(timezone.utc).timestamp())
    seeds = meta.get("seeding") or {}
    passes = 0

    if full and seeded:
        flat = Ratings()
        last_ts = 0
        for m in database.tennis_matches_iter(since_ts=0):
            flat.update(m["winner_id"], m["loser_id"], m.get("surface"), int(m.get("start_timestamp") or 0),
                        m.get("winner_name"), m.get("loser_name"), m.get("tour"), m.get("category"))
            last_ts = max(last_ts, int(m.get("start_timestamp") or 0))
        corpus_end = last_ts or corpus_end
        seeds = _seed.fit(flat.players, rankings)
        passes += 1

    seed_fn = _seed.make_seed_fn(seeds, rankings, corpus_end) if (seeded and seeds) else None
    r = Ratings(seed_fn=seed_fn)
    if not full:
        r.players = database.tennis_elo_load()
    touched = set()
    n = 0
    last_ts = since
    for m in database.tennis_matches_iter(since_ts=since):
        r.update(m["winner_id"], m["loser_id"], m.get("surface"), int(m.get("start_timestamp") or 0),
                 m.get("winner_name"), m.get("loser_name"), m.get("tour"), m.get("category"))
        touched.add(m["winner_id"]); touched.add(m["loser_id"])
        last_ts = max(last_ts, int(m.get("start_timestamp") or 0))
        n += 1
    passes += 1
    written = database.tennis_elo_save(r.players, only_ids=(None if full else touched))
    new_meta = {"last_ts": last_ts, "players": len(r.players), "replayed": n, "full": full,
                "seeded": bool(seed_fn), "seeding": seeds, "passes": passes,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    database.cache_set(_META_KEY, new_meta)
    logger.info("ELO | %s replay (%s): %d results, %d players touched, %d rows written, last_ts %s",
                "full" if full else "incremental", "seeded" if seed_fn else "flat", n, len(touched),
                written, last_ts)
    return {"replayed": n, "players": len(r.players), "touched": len(touched), "written": written,
            "last_ts": last_ts, "full": full, "seeded": bool(seed_fn),
            "seeding": {"levels": seeds.get("levels"), "rank_curve": seeds.get("rank_curve")} if seeds else None}
