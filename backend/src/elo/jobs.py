"""
Elo jobs that run INSIDE the backend process (FREEZE_LOG 17, Signal 2).

Why here: the production Postgres is reachable only from Railway's network,
and every Sofascore read must go through the backend's throttled proxy client.
So the corpus backfill and the daily refresh run as daemon threads in the API
process, started from the admin endpoint or the startup hook. One job at a
time; a backfill paces itself (seconds per request, never a burst) and is
resumable — a redeploy kills the thread, the day markers survive, and the next
start carries on where it stopped.

Daily refresh (env ELO_DAILY_REFRESH, default on): at ~05:30 ET, re-read the
last two days for all five categories (10 requests), then replay the new
results into tennis_elo incrementally. Quiet hours, nowhere near a board.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.elo.jobs")

_lock = threading.Lock()
_state = {"job": None, "started_at": None, "finished_at": None, "result": None, "error": None,
          "progress": {}, "daily": {"enabled": None, "last_run": None, "last_result": None, "next_at": None}}


def status() -> dict:
    from .. import database
    from .corpus import _META_KEY
    out = {k: v for k, v in _state.items()}
    out["running"] = bool(_state["job"]) and _state["finished_at"] is None
    try:
        out["corpus"] = database.tennis_matches_stats()
        out["elo_meta"] = database.cache_get(_META_KEY)
        out["market_compare"] = database.cache_get("elo_market_compare")
    except Exception as exc:  # noqa: BLE001
        out["corpus"] = {"error": str(exc)[:120]}
    return out


def _run(name: str, fn, *args, **kwargs) -> bool:
    """Start fn in a daemon thread if nothing else is running."""
    with _lock:
        if _state["job"] and _state["finished_at"] is None:
            return False
        _state.update({"job": name, "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       "finished_at": None, "result": None, "error": None, "progress": {}})

    def _body():
        try:
            res = fn(*args, **kwargs)
            _state["result"] = res
        except Exception as exc:  # noqa: BLE001
            logger.exception("ELO job %s failed", name)
            _state["error"] = str(exc)[:200]
        finally:
            _state["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    threading.Thread(target=_body, name="elo-" + name, daemon=True).start()
    return True


def _backfill_then_rebuild(days: int, pace_s: float) -> dict:
    from . import corpus
    day_list = corpus.days_back(days)
    _state["progress"] = {"days": len(day_list), "pace_s": pace_s}
    out = corpus.backfill(day_list, pace_s=pace_s)
    _state["progress"]["backfill"] = out
    _record("elo_backfill", out)
    reb = corpus.rebuild(full=True)
    return {"backfill": out, "rebuild": reb}


def _record(name: str, out: dict) -> None:
    """One row in the job log (weekly jobs line, operator 2026-10-16)."""
    try:
        from .. import jobs_log
        jobs_log.record(name, requests=out.get("done", out.get("fetched")), bytes_est=out.get("bytes_est"),
                        elapsed_s=out.get("elapsed_s"), via="proxy", results=out.get("results"),
                        refused=out.get("blocked", out.get("refused")), stopped=out.get("stopped"))
    except Exception:  # noqa: BLE001
        logger.exception("job log record failed (ignored)")


def start_backfill(days: int = 730, pace_s: float = 2.5) -> bool:
    return _run("backfill", _backfill_then_rebuild, int(days), float(pace_s))


def start_rebuild(full: bool = False) -> bool:
    from . import corpus
    return _run("rebuild", corpus.rebuild, full)


def start_refresh() -> bool:
    from . import corpus

    def _refresh():
        a = corpus.refresh_recent(days=2)
        b = corpus.rebuild(full=False)
        return {"refresh": a, "rebuild": b}
    return _run("refresh", _refresh)


def start_market_compare(days: int = 14) -> bool:
    from . import compare
    return _run("market_compare", compare.run, int(days))


def start_running_compare() -> bool:
    from . import compare
    return _run("market_running", compare.running)


def start_backfill_then_compare(days: int = 1825, pace_s: float = 2.5, compare_days: int = 14) -> bool:
    """The calibration chain (operator 2026-10-14): extend the corpus, seeded
    full rebuild, then the market comparison — one job, so nothing overlaps."""
    from . import corpus, compare

    def _chain():
        day_list = corpus.days_back(int(days))
        _state["progress"] = {"days": len(day_list), "pace_s": pace_s, "stage": "backfill"}
        bf = corpus.backfill(day_list, pace_s=float(pace_s))
        _state["progress"]["backfill"] = bf
        _record("elo_backfill", bf)
        _state["progress"]["stage"] = "rebuild"
        rb = corpus.rebuild(full=True, seeded=True)
        _state["progress"]["stage"] = "compare"
        cp = compare.run(int(compare_days))
        return {"backfill": bf, "rebuild": rb, "compare": {k: v for k, v in cp.items() if k != "biggest_disagreements"}}
    return _run("calibration", _chain)


# ── daily scheduler ──────────────────────────────────────────────────────────
def _next_run_utc(hour_et: int = 5, minute_et: int = 30) -> datetime:
    try:
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001
        et = timezone(timedelta(hours=-4))
    now = datetime.now(et)
    nxt = now.replace(hour=hour_et, minute=minute_et, second=0, microsecond=0)
    if nxt <= now:
        nxt += timedelta(days=1)
    return nxt.astimezone(timezone.utc)


def start_daily(enabled: bool = True) -> None:
    _state["daily"]["enabled"] = bool(enabled)
    if not enabled:
        return

    def _loop():
        while True:
            nxt = _next_run_utc()
            _state["daily"]["next_at"] = nxt.isoformat(timespec="seconds")
            wait = max(30.0, (nxt - datetime.now(timezone.utc)).total_seconds())
            time.sleep(wait)
            try:
                from . import corpus
                a = corpus.refresh_recent(days=2)
                _record("elo_daily_refresh", a)
                b = corpus.rebuild(full=False)
                _state["daily"]["last_result"] = {"refresh": a, "rebuild": b}
            except Exception as exc:  # noqa: BLE001
                logger.exception("ELO daily refresh failed")
                _state["daily"]["last_result"] = {"error": str(exc)[:200]}
            # MONDAYS: the Elo-vs-market running line for the 09:30 ET weekly
            # log (operator 2026-10-15), and the venue table's new-tournament
            # pass (Signal 4). Both after the refresh, both isolated.
            try:
                from zoneinfo import ZoneInfo
                if datetime.now(ZoneInfo("America/New_York")).weekday() == 0:
                    from . import compare
                    compare.running()
            except Exception:  # noqa: BLE001
                logger.exception("ELO running comparison failed (ignored)")
            try:
                from .. import venues
                venues.refresh_new()
            except Exception:  # noqa: BLE001
                logger.exception("venue table refresh failed (ignored)")
            _state["daily"]["last_run"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            time.sleep(120)

    threading.Thread(target=_loop, name="elo-daily", daemon=True).start()
