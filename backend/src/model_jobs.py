"""
The new sports' data jobs (FREEZE_LOG 107/109) — the esports/jobs.py pattern
for every model package that keeps its own store.

Each sport here has a `backfill.run(...)` that fills its tables from its public
source and resumes where it stopped (finished games are skipped):
  - a DEEP pass once, MODEL_JOBS_DELAY_S after boot, over the package's default
    window (the NHL: every game since the 2025-26 season opened);
  - then a short REFRESH every `every_h` hours (the last few days), so the
    model reads last night's games the next morning.

One thread for all sports, each step in its own try (NORTH_STAR rule 2): an
NHL API outage costs that step and nothing else. MODEL_JOBS=0 turns it off;
`<SPORT>_JOBS=0` turns one sport off. Nothing here posts anywhere; the
models are read by the Board and the Projections tab (src/sportmodels.py).
"""
from __future__ import annotations

import importlib
import logging
import os
import threading
import time

log = logging.getLogger("baseline.model_jobs")

ON = (os.getenv("MODEL_JOBS", "1") or "1").strip().lower() not in ("0", "false", "off", "no")
DELAY_S = float(os.getenv("MODEL_JOBS_DELAY_S", "180") or 180)

# sport -> the package's backfill module, the deep-pass and refresh arguments
JOBS = {
    "nhl": {"module": "nhl.backfill", "model": "nhl.model", "deep": {}, "refresh": {"days": 3}, "every_h": 6.0},
    # two seasons of D1 box scores (~7,500 games, ~35 min at ESPN's 3.8/s), then
    # the last 3 days plus today's and tomorrow's boards (the DraftKings spread
    # and total the blowout and market terms read) every 6 hours
    "ncaab": {"module": "ncaab.backfill", "model": "ncaab.model", "deep": {},
              "refresh": {"days": 3, "upcoming": True}, "every_h": 6.0},
    # two seasons of FBS box scores + pre-game lines (~2,900 requests, ~15 min),
    # then 4 days plus the coming boards (opponent, spread, total) every 6 hours
    "ncaaf": {"module": "ncaaf.backfill", "model": "ncaaf.model", "deep": {},
              "refresh": {"days": 4, "upcoming": True}, "every_h": 6.0},
    # 13 months of tier-1/2 pro games from OpenDota (~100 calls: the package
    # batches by match id and keeps its own daily cap, sharing the Board's
    # pacing), then the last 3 days every 6 hours (3-5 calls). Its real-line
    # record (FREEZE_LOG 115): every book line logged to dota2_shadow every 30
    # minutes, graded from the store after each refresh (live and held markets).
    "dota2": {"module": "esports.dota2.backfill", "model": "esports.dota2.service", "deep": {"days": 400},
              "refresh": {"days": 3}, "every_h": 6.0,
              "shadow": "esports.dota2.service:run_shadow", "grade": "esports.dota2.service:grade_pending",
              "shadow_min": 30.0},
    # Valorant (FREEZE_LOG 113): built, NOT shown — no market cleared the strict
    # bar. The store stays current and every Board line is projected and logged
    # to val_shadow (`shadow`, every 30 min) and graded after each refresh
    # (`grade`), so the ship decision rests on ~300 real Underdog lines.
    "val": {"module": "esports.val.backfill", "model": "esports.val.service",
            "deep": {"days": 400, "verbose": False}, "refresh": {"days": 3, "verbose": False}, "every_h": 6.0,
            "shadow": "esports.val.service:run_shadow", "grade": "esports.val.service:grade_pending",
            "shadow_min": 30.0},
}

_state = {"started": False, "sports": {}}


def _on(sport: str) -> bool:
    v = os.getenv(f"{sport.upper()}_JOBS")
    return True if v is None or not v.strip() else v.strip().lower() not in ("0", "false", "off", "no")


def _ready(sport: str) -> bool:
    try:
        fn = getattr(importlib.import_module(JOBS[sport]["model"]), "ready", None)
        return bool(fn()) if callable(fn) else False
    except Exception:  # noqa: BLE001 — unknown readiness: run the deep pass (it resumes)
        return False


def _run(sport: str, kind: str, kw: dict) -> None:
    st = _state["sports"].setdefault(sport, {"errors": 0})
    try:
        mod = importlib.import_module(JOBS[sport]["module"])
        rep = mod.run(**kw)
        # the whole report, scalars only (each package names its own counters:
        # the Dota 2 one says games_listed / player_calls / stopped, 11/24)
        st[kind] = {"at": time.time(), "report": {k: (v if not isinstance(v, str) else v[:200])
                                                   for k, v in rep.items()
                                                   if not isinstance(v, (list, dict)) or k == "window"}
                    if isinstance(rep, dict) else rep}
    except Exception as exc:  # noqa: BLE001 — rule 2
        st["errors"] += 1
        st["last_error"] = f"{kind}: {str(exc)[:160]}"
        log.warning("model jobs: %s %s failed: %s", sport, kind, exc)


def _call(sport: str, kind: str) -> None:
    """A package's `module:function` step (shadow / grade), in its own try."""
    spec = JOBS[sport].get(kind)
    if not spec:
        return
    st = _state["sports"].setdefault(sport, {"errors": 0})
    try:
        mod_name, fn_name = spec.split(":", 1)
        rep = getattr(importlib.import_module(mod_name), fn_name)()
        st[kind] = {"at": time.time(), "report": {k: v for k, v in (rep or {}).items()
                                                   if not isinstance(v, (list, dict))} if isinstance(rep, dict) else rep}
    except Exception as exc:  # noqa: BLE001 — rule 2
        st["errors"] += 1
        st["last_error"] = f"{kind}: {str(exc)[:160]}"
        log.warning("model jobs: %s %s failed: %s", sport, kind, exc)


def status() -> dict:
    return {"on": ON, "delay_s": DELAY_S, **_state}


def start(enabled: bool = None) -> bool:
    on = ON if enabled is None else bool(enabled)
    if not on or _state["started"]:
        return False
    _state["started"] = True

    def loop():
        time.sleep(DELAY_S)                        # let the backend finish booting
        sports = [s for s in JOBS if _on(s)]
        for s in sports:
            # a store that is already current (the package's ready()) needs only
            # the short refresh — a redeploy must not re-walk two seasons
            if _ready(s):
                _run(s, "refresh", JOBS[s]["refresh"])
            else:
                _run(s, "deep", JOBS[s]["deep"])
        last = {s: time.time() for s in sports}
        last_shadow = {s: 0.0 for s in sports}
        for s in sports:
            _call(s, "grade")
        while True:
            now = time.time()
            for s in sports:
                if now - last[s] >= JOBS[s]["every_h"] * 3600:
                    # a store that is still not current (a first pass that was
                    # cut short — Dota 2's stored no games on 11/24) gets the
                    # resumable deep pass again, not just the last few days
                    if _ready(s):
                        _run(s, "refresh", JOBS[s]["refresh"])
                    else:
                        _run(s, "deep", JOBS[s]["deep"])
                    _call(s, "grade")
                    last[s] = now
                if JOBS[s].get("shadow") and now - last_shadow[s] >= JOBS[s].get("shadow_min", 30.0) * 60                         and _ready(s):
                    _call(s, "shadow")
                    last_shadow[s] = now
            time.sleep(60)

    threading.Thread(target=loop, name="model-jobs", daemon=True).start()
    log.info("model data jobs on: %s", ", ".join(s for s in JOBS if _on(s)))
    return True
