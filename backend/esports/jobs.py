"""
The esports background job (FREEZE_LOG 104) — SHADOW ONLY.

NORTH_STAR rule 4: a new prop computes and logs without posting until the
operator reviews it against actuals. This job is that "computes and logs":

  - backfill   finished CS2 matches from bo3.gg into the cs2_* tables: first a
               deep pass (ESPORTS_BACKFILL_DAYS, 90, tiers s/a/b) that resumes
               where it stopped after a restart (finished matches are skipped),
               then the last two days every ESPORTS_REFRESH_H (6) hours;
  - shadow     every ESPORTS_SHADOW_MIN (30) minutes, today's CS2 lines from the
               books layer are joined, projected (esports/cs2/model) and logged
               to cs2_shadow — never posted anywhere;
  - grade      shadow rows whose match is in the store get their actual value
               and W / L / PUSH from the lean's side.

ESPORTS_JOBS=0 turns the whole job off. ESPORTS_ENABLED (posting) is a
different switch and stays off; nothing here reads it except to report.
Isolated: every step in its own try (rule 2); a bo3.gg outage costs the
step, never the backend.
"""
from __future__ import annotations

import datetime as _dt
import logging
import os
import threading
import time

log = logging.getLogger("baseline.esports.jobs")

ON = (os.getenv("ESPORTS_JOBS", "1") or "1").strip().lower() not in ("0", "false", "off", "no")
DEEP_DAYS = float(os.getenv("ESPORTS_BACKFILL_DAYS", "90") or 90)
DEEP_TIERS = tuple(t.strip() for t in (os.getenv("ESPORTS_BACKFILL_TIERS", "s,a,b") or "s,a,b").split(",") if t.strip())
REFRESH_H = float(os.getenv("ESPORTS_REFRESH_H", "6") or 6)
SHADOW_MIN = float(os.getenv("ESPORTS_SHADOW_MIN", "30") or 30)

_state = {"started": False, "deep": None, "refresh": None, "shadow": None, "grade": None,
          "errors": 0, "last_error": None}


def _note(step: str, value) -> None:
    _state[step] = {"at": time.time(), **(value if isinstance(value, dict) else {"result": value})}


def grade_pending(days_back: int = 10) -> dict:
    """Grade shadow rows from the store: the player's per-map values on the
    slate's matches (first map / first two maps), from the lean's side."""
    from esports.cs2 import stats, store
    rep = {"checked": 0, "graded": 0}
    if not store.ready() and store.init() is None:
        return {"error": "no store"}
    today = _dt.datetime.now(_dt.timezone.utc).date()
    for r in store.shadow_rows(result="PENDING"):
        sd = r.get("slate_date") or ""
        try:
            d = _dt.date.fromisoformat(sd)
        except ValueError:
            continue
        if d >= today or (today - d).days > days_back or not r.get("player_id"):
            continue
        rep["checked"] += 1
        lo, hi = (d - _dt.timedelta(days=1)).isoformat(), (d + _dt.timedelta(days=2)).isoformat()
        rows = [x for x in store.player_maps(player_id=r["player_id"]) if lo <= (x.get("date") or "")[:10] <= hi]
        vals = stats.match_values(rows, r.get("market"))
        if r.get("match_id"):
            vals = [v for v in vals if v.get("match_id") == r["match_id"]] or vals
        if not vals:
            continue
        actual = vals[-1]["value"]                      # the earliest match in the window
        if store.grade_shadow(r["id"], float(actual)):
            rep["graded"] += 1
    return rep


def status() -> dict:
    try:
        from esports.cs2 import store
        counts = store.counts() if store.ready() else None
    except Exception:  # noqa: BLE001
        counts = None
    from esports import ESPORTS_ENABLED
    return {"jobs_on": ON, "posting_enabled": ESPORTS_ENABLED, "deep_days": DEEP_DAYS,
            "deep_tiers": DEEP_TIERS, "store": counts, **{k: v for k, v in _state.items()}}


def start(enabled: bool = None) -> bool:
    on = ON if enabled is None else bool(enabled)
    if not on or _state["started"]:
        return False
    _state["started"] = True

    def loop():
        time.sleep(120)                                  # let the backend finish booting
        from esports.cs2 import backfill, model, store
        if store.init() is None:
            log.warning("esports jobs: no database — CS2 store not bound; job idle")
            _note("deep", {"error": "no database"})
            return
        try:
            _note("deep", backfill.run(days=DEEP_DAYS, tiers=DEEP_TIERS, verbose=False))
        except Exception as exc:  # noqa: BLE001
            _state["errors"] += 1
            _state["last_error"] = f"deep: {str(exc)[:160]}"
            log.warning("esports jobs: deep backfill failed: %s", exc)
        last_refresh = time.time()
        last_shadow = 0.0
        while True:
            now = time.time()
            if now - last_refresh >= REFRESH_H * 3600:
                try:
                    _note("refresh", backfill.run(days=2, tiers=("s", "a", "b", "c"), verbose=False))
                    _note("grade", grade_pending())
                except Exception as exc:  # noqa: BLE001
                    _state["errors"] += 1
                    _state["last_error"] = f"refresh: {str(exc)[:160]}"
                last_refresh = now
            if now - last_shadow >= SHADOW_MIN * 60:
                try:
                    _note("shadow", model.run_shadow())
                except Exception as exc:  # noqa: BLE001
                    _state["errors"] += 1
                    _state["last_error"] = f"shadow: {str(exc)[:160]}"
                # FREEZE_LOG 115 / 117: the structure that is NOT live keeps its
                # real-line record beside the live one's (cs2_shadow rows are
                # keyed by model version, never pooled)
                try:
                    from esports.cs2 import service as _svc
                    alt = "v1" if _svc.STRUCTURE == "v2" else "v2"
                    _note("shadow_alt", dict(model.run_shadow(structure=alt), structure=alt))
                except Exception as exc:  # noqa: BLE001
                    _state["errors"] += 1
                    _state["last_error"] = f"shadow_alt: {str(exc)[:160]}"
                last_shadow = now
            time.sleep(60)

    threading.Thread(target=loop, name="esports-shadow", daemon=True).start()
    log.info("esports shadow job on (deep %s days, tiers %s)", DEEP_DAYS, ",".join(DEEP_TIERS))
    return True
