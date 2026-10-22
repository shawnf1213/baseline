"""Read-only export of per-match serve statistics for model measurement.

Joins the results corpus (`tennis_matches`, FREEZE_LOG 17) with the match
statistics the projection pipeline has already cached durably
(`ss_stats_{event_id}` in `cache_entries`, immutable, no TTL) and the venue
table's elevation (Signal 4, Wikidata). NEVER fetches from Sofascore: an event
whose statistics were never cached is simply absent.

This is the unselected sample the ace model is measured on — every match with
statistics, not the plays we chose to post (FREEZE_LOG 29).
"""
import json
import logging

logger = logging.getLogger(__name__)

# Sofascore ALL-period statistic names kept, lower-cased.
_KEEP = {
    "aces", "double faults", "first serve", "second serve",
    "first serve points", "second serve points",
    "first serve return points", "second serve return points",
    "break points saved", "break points converted",
    "service games played", "return games played",
    "service points won", "receiver points won", "total won", "tiebreaks",
}


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip().rstrip("%"))
    except Exception:  # noqa: BLE001
        return None


def compact_stats(payload) -> dict:
    """{name: [home_value, home_total, away_value, away_total]} for the ALL
    period. Totals are Sofascore's `homeTotal` / `awayTotal` (e.g. the "First
    serve" item's total is the side's service points); None where absent."""
    out = {}
    try:
        periods = (payload or {}).get("statistics") or []
        allp = next((p for p in periods if (p or {}).get("period") == "ALL"), None)
        if not allp:
            return out
        for g in allp.get("groups") or []:
            for it in (g or {}).get("statisticsItems") or []:
                nm = str((it or {}).get("name") or "").strip().lower()
                if nm not in _KEEP:
                    continue
                out[nm] = [_num(it.get("homeValue")), _num(it.get("homeTotal")),
                           _num(it.get("awayValue")), _num(it.get("awayTotal"))]
    except Exception:  # noqa: BLE001
        return {}
    return out


def export(since_day: str = "", until_day: str = "", after_event: int = 0,
           limit: int = 4000, results_only: bool = False) -> dict:
    """One page of corpus matches that have cached statistics, in event-id
    order after `after_event`. Returns {rows, next_after, scanned, with_stats}.

    `results_only` returns EVERY result in the page, statistics or not and
    without them — the whole results corpus the Elo replays (the level
    program's cross-level win probability, 2026-10-22, is measured on the
    same results the production ratings are built from)."""
    from src import database as db
    if not getattr(db, "_READY", False) or db.TennisMatch is None:
        return {"rows": [], "next_after": None, "error": "database not ready"}
    limit = max(1, min(int(limit or 4000), 10000))
    rows, scanned, last = [], 0, int(after_event or 0)
    try:
        with db._session() as s:
            q = s.query(db.TennisMatch).filter(db.TennisMatch.event_id > last)
            if since_day:
                q = q.filter(db.TennisMatch.day >= since_day)
            if until_day:
                q = q.filter(db.TennisMatch.day <= until_day)
            ms = q.order_by(db.TennisMatch.event_id).limit(limit).all()
            scanned = len(ms)
            if not ms:
                return {"rows": [], "next_after": None, "scanned": 0, "with_stats": 0}
            last = ms[-1].event_id
            if results_only:
                rows = [{"e": m.event_id, "ts": m.start_timestamp, "day": m.day,
                         "cat": m.category, "tour": m.tour, "t": m.tournament,
                         "rnd": m.round_name, "surf": m.surface, "ind": m.indoor,
                         "h": m.home_id, "a": m.away_id, "hn": m.home_name, "an": m.away_name,
                         "w": m.winner, "sc": m.status_code, "score": m.score} for m in ms]
                return {"rows": rows, "next_after": last if scanned >= limit else None,
                        "scanned": scanned, "with_stats": None}
            keys = [f"ss_stats_{m.event_id}" for m in ms]
            cached = {}
            for ce in (s.query(db.CacheEntry)
                        .filter(db.CacheEntry.cache_key.in_(keys)).all()):
                try:
                    cached[ce.cache_key] = json.loads(ce.value)
                except Exception:  # noqa: BLE001
                    continue
            for m in ms:
                st = cached.get(f"ss_stats_{m.event_id}")
                if not st:
                    continue
                cs = compact_stats(st)
                if not cs:
                    continue
                rows.append({
                    "e": m.event_id, "ts": m.start_timestamp, "day": m.day,
                    "cat": m.category, "tour": m.tour, "t": m.tournament,
                    "rnd": m.round_name, "surf": m.surface, "ind": m.indoor,
                    "h": m.home_id, "a": m.away_id, "hn": m.home_name, "an": m.away_name,
                    "w": m.winner, "sc": m.status_code, "hs": m.home_sets, "as": m.away_sets,
                    "score": m.score, "st": cs,
                })
    except Exception as exc:  # noqa: BLE001
        logger.warning("stat_corpus export failed: %s", str(exc)[:200])
        return {"rows": rows, "next_after": None, "error": str(exc)[:200]}
    return {"rows": rows, "next_after": last if scanned >= limit else None,
            "scanned": scanned, "with_stats": len(rows)}


def elo_state() -> dict:
    """The stored Elo ratings and their meta (seeding table included), so an
    offline replay of the results corpus can be checked against production
    before anything is fitted on it."""
    from src import database as db
    out = {"elo_meta": None, "ratings": []}
    if not getattr(db, "_READY", False) or getattr(db, "TennisElo", None) is None:
        return out
    try:
        out["elo_meta"] = db.cache_get("elo_meta")
        with db._session() as s:
            for r in s.query(db.TennisElo).all():
                out["ratings"].append([r.player_id, r.tour, r.overall, r.n, r.hard, r.n_hard,
                                       r.clay, r.n_clay, r.grass, r.n_grass, r.last_ts])
    except Exception as exc:  # noqa: BLE001
        logger.warning("stat_corpus elo_state failed: %s", str(exc)[:200])
        out["error"] = str(exc)[:200]
    return out


def priced_plays() -> list:
    """Every priced-play row (src/priced_plays, FREEZE_LOG 29) — the unselected
    record a model rebuild is compared on (level program, 2026-10-22)."""
    from src import database as db
    try:
        return db.cache_values_with_prefix("pp:", limit=60000)
    except Exception as exc:  # noqa: BLE001
        logger.warning("stat_corpus priced_plays failed: %s", str(exc)[:200])
        return []


def venues() -> list:
    """Venue rows with elevation (Signal 4's table), for the altitude measurement."""
    from src import database as db
    if not getattr(db, "_READY", False) or getattr(db, "TennisVenue", None) is None:
        return []
    out = []
    try:
        with db._session() as s:
            for v in s.query(db.TennisVenue).all():
                out.append({"key": v.venue_key, "city": v.city, "country": v.country,
                            "elevation_m": v.elevation_m, "indoor": v.indoor,
                            "tournaments": v.tournaments})
    except Exception as exc:  # noqa: BLE001
        logger.warning("stat_corpus venues failed: %s", str(exc)[:200])
    return out
