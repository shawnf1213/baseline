"""
Job run log — operator note 3 on the Phase 6 approval (2026-10-16): the
weekly log reports each background job's daily proxy request count and
estimated data usage, alongside the other jobs.

Every paced job (Elo daily refresh and backfills, venue table refresh,
pressure point-by-point prefetch) records one row per run in the durable
cache under one key — requests actually sent (cache hits are not requests),
the estimated size of what came back (uncompressed JSON, so an upper bound
on the wire), elapsed seconds and the job's own counters. `summary(days)`
folds the last `days` into per-job daily figures for the Monday log.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.jobs_log")

KEY = "job_runs"
KEEP = 400


def record(name: str, requests: int = None, bytes_est: int = None, elapsed_s: float = None, **extra) -> None:
    """Append one run. Never raises; a failed write is logged and ignored."""
    try:
        from . import database
        runs = database.cache_get(KEY) or []
        if not isinstance(runs, list):
            runs = []
        row = {"job": name, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "requests": (int(requests) if isinstance(requests, (int, float)) else None),
               "bytes_est": (int(bytes_est) if isinstance(bytes_est, (int, float)) else None),
               "elapsed_s": (round(float(elapsed_s)) if isinstance(elapsed_s, (int, float)) else None)}
        for k, v in extra.items():
            if isinstance(v, (int, float, str, bool)) or v is None:
                row[k] = v
            elif isinstance(v, dict) and len(v) <= 12:
                row[k] = {str(a): b for a, b in v.items() if isinstance(b, (int, float, str, bool))}
        runs.append(row)
        database.cache_set(KEY, runs[-KEEP:])
        logger.info("JOB RUN | %s | requests %s | ~%s KB | %ss", name, row["requests"],
                    (round(row["bytes_est"] / 1024.0) if row["bytes_est"] is not None else None), row["elapsed_s"])
    except Exception:  # noqa: BLE001
        logger.exception("jobs_log.record failed (ignored)")


def summary(days: int = 7) -> dict:
    """Per job over the last `days`: runs, requests, bytes, per-day averages,
    the busiest day, and the last run."""
    from . import database
    runs = database.cache_get(KEY) or []
    lo = datetime.now(timezone.utc) - timedelta(days=int(days))
    out = {"days": int(days), "since": lo.isoformat(timespec="seconds"), "jobs": {}}
    for r in runs if isinstance(runs, list) else []:
        try:
            at = datetime.fromisoformat(r["at"])
        except Exception:  # noqa: BLE001
            continue
        if at < lo:
            continue
        j = out["jobs"].setdefault(r.get("job") or "?", {"runs": 0, "requests": 0, "bytes_est": 0, "by_day": {},
                                                           "last_at": None, "last": None})
        j["runs"] += 1
        j["requests"] += int(r.get("requests") or 0)
        j["bytes_est"] += int(r.get("bytes_est") or 0)
        d = at.strftime("%Y-%m-%d")
        bd = j["by_day"].setdefault(d, {"runs": 0, "requests": 0, "bytes_est": 0})
        bd["runs"] += 1
        bd["requests"] += int(r.get("requests") or 0)
        bd["bytes_est"] += int(r.get("bytes_est") or 0)
        if j["last_at"] is None or r["at"] > j["last_at"]:
            j["last_at"], j["last"] = r["at"], {k: v for k, v in r.items() if k not in ("job",)}
    for j in out["jobs"].values():
        n_days = max(1, len(j["by_day"]))
        j["requests_per_day"] = round(j["requests"] / n_days, 1)
        j["mb_est_per_day"] = round(j["bytes_est"] / n_days / 1048576.0, 2)
        busiest = max(j["by_day"].items(), key=lambda kv: kv[1]["requests"]) if j["by_day"] else None
        j["busiest_day"] = ({"day": busiest[0], **busiest[1]} if busiest else None)
    return out
