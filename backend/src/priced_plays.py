"""Every priced play, graded — the bias correction's sample (FREEZE_LOG 29).

Operator, 2026-10-18: "bias correction should come from every priced play".

The correction used to be measured on POSTED picks. Those are chosen where the
projection sits far from the line, so the actuals regress toward it and the
error flips sign with the lean (Double Faults: OVER picks -0.94, UNDER picks
+2.35) — a measure of the selection, not of the model. Every play the board
prices is recorded here instead, one row per (match, player, prop), with the
raw projection before any correction; after the match it is graded from the
results corpus and the cached match statistics with the same value rules the
pick grader uses (features._history_value). The bias is then mean(actual - raw)
per prop, on the CURRENT model version only (operator, 10/15).

Rows live in the durable cache under "pp:{event_id}:{player_id}:{prop}" (120
days), so no schema change is needed and a redeploy loses nothing.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.priced_plays")

PREFIX = "pp:"
TTL_S = 120 * 86400
BIAS_PROPS = ("Aces", "Total Games", "Double Faults")   # mean-type props (see database.NO_BIAS_PROPS)
MIN_N = int(os.getenv("PRICED_BIAS_MIN_N", "50") or "50")
GRADE_AFTER_S = 4 * 3600          # a match is graded from 4h after its start
GIVE_UP_S = 6 * 86400             # no corpus result after 6 days -> "no_result"
_state = {"recorded": 0, "last_grade": None, "daily": {"next_at": None, "last_run": None}}
_bias_cache = {"at": 0.0, "val": {}}


def _key(event_id, player_id, prop):
    return f"{PREFIX}{event_id}:{player_id}:{prop}"


def record(req, raw_projection, bias_applied, final_projection, model_version,
           event_id=None, start_timestamp=None, p_over=None, extra: dict = None) -> bool:
    """Upsert the play's latest pricing BEFORE its match starts. The FIRST
    pricing's line and numbers are kept beside the latest (FREEZE_LOG 32): the
    forward test asks whether our number anticipated the book's line move."""
    try:
        if not isinstance(raw_projection, (int, float)) or not req.player_id or not req.opponent_id:
            return False
        if not event_id:
            from .api.sofascore_client import get_player_next_match
            nm = get_player_next_match(req.player_id, req.tour) or {}
            if str(nm.get("opponent_id") or "") == str(req.opponent_id):
                event_id = nm.get("event_id")
                start_timestamp = start_timestamp or nm.get("start_timestamp")
        if not event_id:
            return False
        now = time.time()
        if isinstance(start_timestamp, (int, float)) and start_timestamp and now > start_timestamp:
            return False                  # the match has started; keep the last pre-match price
        from . import database as db
        row = {"event_id": int(event_id), "player_id": str(req.player_id),
               "opponent_id": str(req.opponent_id), "player": req.player_name or "",
               "opponent": req.opponent_name or "", "prop_type": req.prop_type,
               "line": req.prop_line, "raw": round(float(raw_projection), 3),
               "bias": round(float(bias_applied or 0.0), 3),
               "final": (round(float(final_projection), 3)
                         if isinstance(final_projection, (int, float)) else None),
               "p_over": (round(float(p_over), 4) if isinstance(p_over, (int, float)) else None),
               "model_version": model_version, "tour": req.tour, "surface": req.surface,
               "court": req.court or "", "start_ts": start_timestamp, "priced_at": now,
               # The pick format (FREEZE_LOG 33): a demon pays its own multiple,
               # so its break-even is not the standard line's. One row per
               # (match, player, prop) still — the latest pricing, whichever.
               "odds_type": (getattr(req, "odds_type", None) or "standard").lower(),
               "status": "pending"}
        if isinstance(extra, dict):
            row.update(extra)
        key = _key(event_id, req.player_id, req.prop_type)
        prev = db.cache_get(key)
        if isinstance(prev, dict) and prev.get("first_priced_at"):
            for k in ("first_priced_at", "first_line", "first_final", "first_shadow_mean"):
                row[k] = prev.get(k)
        else:
            row.update({"first_priced_at": now, "first_line": req.prop_line,
                        "first_final": row["final"],
                        "first_shadow_mean": (extra or {}).get("shadow_mean")})
        ok = db.cache_set(key, row, ttl_seconds=TTL_S)
        if ok:
            _state["recorded"] += 1
        return ok
    except Exception as exc:  # noqa: BLE001 — never cost a projection
        logger.warning("priced play record failed: %s", str(exc)[:160])
        return False


def _event_from_corpus(m) -> dict:
    """A Sofascore-shaped event dict from a tennis_matches row, enough for
    _parse_match_stats (sides, set scores, winner, status, tournament)."""
    hs, as_ = {}, {}
    for i, (h, a) in enumerate(re.findall(r"(\d+)-(\d+)", m.score or "")[:5], start=1):
        hs[f"period{i}"], as_[f"period{i}"] = int(h), int(a)
    hs["current"], as_["current"] = m.home_sets or 0, m.away_sets or 0
    return {"id": m.event_id, "homeTeam": {"id": m.home_id, "name": m.home_name},
            "awayTeam": {"id": m.away_id, "name": m.away_name},
            "homeScore": hs, "awayScore": as_, "winnerCode": m.winner,
            "status": {"code": m.status_code, "type": "finished"},
            "tournament": {"name": m.tournament or ""}, "startTimestamp": m.start_timestamp}


def grade_pending(max_events: int = 80, pace_s: float = 2.0) -> dict:
    """Grade pending plays whose match started 4h+ ago. One statistics read per
    MATCH (shared by both players and every prop), durable-cache first, paced."""
    from . import database as db
    from .api import sofascore_client as ss
    from .features import PROP_FIELD, _history_value
    rows = db.cache_values_with_prefix(PREFIX, limit=60000)
    now = time.time()
    pend: dict = {}
    for r in rows:
        if r.get("status") != "pending":
            continue
        st = r.get("start_ts") or r.get("priced_at") or 0
        if now - float(st) < GRADE_AFTER_S:
            continue
        pend.setdefault(int(r["event_id"]), []).append(r)
    graded = voided = skipped = fetched = 0
    for eid in list(pend.keys())[:max_events]:
        plays = pend[eid]
        try:
            with db._session() as s:
                m = s.get(db.TennisMatch, eid)
                ev = _event_from_corpus(m) if m is not None else None
                code = m.status_code if m is not None else None
        except Exception:  # noqa: BLE001
            ev, code = None, None
        if ev is None:
            st = plays[0].get("start_ts") or plays[0].get("priced_at") or 0
            if now - float(st) > GIVE_UP_S:
                for p in plays:
                    p.update(status="no_result", graded_at=now)
                    db.cache_set(_key(eid, p["player_id"], p["prop_type"]), p, ttl_seconds=TTL_S)
            skipped += 1
            continue
        if code != 100:
            for p in plays:            # retired / walkover: not a full-match outcome
                p.update(status="void", status_code=code, graded_at=now)
                db.cache_set(_key(eid, p["player_id"], p["prop_type"]), p, ttl_seconds=TTL_S)
            voided += len(plays)
            continue
        stats = ss._event_stats_from_db(eid)
        if not stats:
            stats = ss._get_event_statistics(eid)
            fetched += 1
            if stats:
                ss._event_stats_to_db(eid, stats)
            time.sleep(pace_s)
        for p in plays:
            val = None
            try:
                rec = ss._parse_match_stats(stats, ev, int(p["player_id"])) if stats else None
                if rec is not None:
                    rec.setdefault("total_match_games", ss._calc_total_match_games(ev))
                    val = _history_value(rec, p["prop_type"], PROP_FIELD.get(p["prop_type"]),
                                         p.get("tour"))
            except Exception:  # noqa: BLE001
                val = None
            if isinstance(val, (int, float)):
                p.update(status="graded", actual=float(val), graded_at=now)
                graded += 1
            else:
                p.update(status="no_stat", graded_at=now)
            db.cache_set(_key(eid, p["player_id"], p["prop_type"]), p, ttl_seconds=TTL_S)
    out = {"events_pending": len(pend), "graded": graded, "voided": voided,
           "skipped_no_result": skipped, "stats_fetched": fetched}
    _state["last_grade"] = dict(out, at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    logger.info("PRICED_PLAYS | graded | %s", out)
    return out


# A NEW VERSION CARRIES THE NEWEST EARLIER VERSION'S BIAS for a prop until it has
# min_n graded plays of its own (FREEZE_LOG 82). Every version bump used to zero
# the correction of every prop — the 11/03 bump changes WTA Break Points Won
# only, and would have dropped the Total Games correction (+0.766) for days on
# a prop it does not touch. One version's number, never a pool across versions.
# PRICED_BIAS_CARRY=0 restores the strict per-version rule.
BIAS_CARRY = (os.getenv("PRICED_BIAS_CARRY", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")


def bias(days: int = 90, min_n: int = None, clamp: float = 2.5, version: str = None) -> dict:
    """{prop: mean(actual - raw)} over graded priced plays of ONE model version
    (the current one, or — per prop, while it is short of min_n — the newest
    earlier version that is not; see BIAS_CARRY)."""
    from . import database as db
    min_n = MIN_N if min_n is None else min_n
    version = version or db.MODEL_VERSION
    cut = time.time() - days * 86400
    by_ver: dict = {}
    for r in db.cache_values_with_prefix(PREFIX, limit=60000):
        if r.get("status") != "graded":
            continue
        if r.get("prop_type") not in BIAS_PROPS or float(r.get("graded_at") or 0) < cut:
            continue
        if not isinstance(r.get("actual"), (int, float)) or not isinstance(r.get("raw"), (int, float)):
            continue
        by_ver.setdefault(str(r.get("model_version") or ""), {}).setdefault(
            r["prop_type"], []).append(float(r["actual"]) - float(r["raw"]))
    out = {}
    earlier = sorted((v for v in by_ver if v and v < version), reverse=True) if BIAS_CARRY else []
    for prop in BIAS_PROPS:
        for v in [version] + earlier:
            e = (by_ver.get(v) or {}).get(prop) or []
            if len(e) >= min_n:
                out[prop] = round(max(-clamp, min(clamp, sum(e) / len(e))), 3)
                break
    return out


def summary(version: str = None) -> dict:
    from . import database as db
    version = version or db.MODEL_VERSION
    by: dict = {}
    for r in db.cache_values_with_prefix(PREFIX, limit=60000):
        k = (r.get("model_version"), r.get("prop_type"), r.get("status"))
        by[k] = by.get(k, 0) + 1
    rows = [{"model_version": k[0], "prop_type": k[1], "status": k[2], "n": n}
            for k, n in sorted(by.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]), str(kv[0][2])))]
    return {"version": version, "counts": rows, "bias_current": bias(version=version),
            "min_n": MIN_N, "recorded_this_process": _state["recorded"],
            "last_grade": _state["last_grade"], "daily": _state["daily"]}


def start_daily() -> None:
    """Grade at 06:45 and 13:15 ET — after the 05:30 corpus refresh, and well
    before the 15:45 / 16:45 board pre-warms."""
    if (os.getenv("PRICED_PLAYS_GRADE", "1") or "1").strip().lower() not in ("1", "true", "yes", "on"):
        return

    def _next():
        try:
            from zoneinfo import ZoneInfo
            et = ZoneInfo("America/New_York")
        except Exception:  # noqa: BLE001
            et = timezone(timedelta(hours=-4))
        now = datetime.now(et)
        cands = [now.replace(hour=h, minute=mi, second=0, microsecond=0) for h, mi in ((6, 45), (13, 15))]
        cands = [c if c > now else c + timedelta(days=1) for c in cands]
        return min(cands).astimezone(timezone.utc)

    def _loop():
        while True:
            nxt = _next()
            _state["daily"]["next_at"] = nxt.isoformat(timespec="seconds")
            time.sleep(max(60.0, (nxt - datetime.now(timezone.utc)).total_seconds()))
            try:
                grade_pending()
            except Exception:  # noqa: BLE001
                logger.exception("PRICED_PLAYS grading failed")
            _state["daily"]["last_run"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    threading.Thread(target=_loop, name="priced-plays-grade", daemon=True).start()
