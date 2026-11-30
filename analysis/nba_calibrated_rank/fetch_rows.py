"""Fetch the NBA priced-line rows ONCE (read-only HTTP) for the calibrated-rank backtest.

Run under `railway run` from discord-bot so BASELINE_API_URL / BASELINE_SERVICE_TOKEN
are injected. Three GETs, nothing else:
  /api/admin/nba_priced/rows?graded_only=false  -> rows.json  (graded + void + pending,
                                                   a superset of the graded rows, so a DNP
                                                   that would have voided a slip is visible)
  /api/admin/nba_priced                         -> summary.json (per-version cross-check)
  /api/nba/calibration                          -> calibration.json (stored slope fits)
"""
import json
import os
import sys
import time

import requests

OUT = os.path.dirname(os.path.abspath(__file__))
BASE = (os.getenv("BASELINE_API_URL") or "").rstrip("/")
TOK = (os.getenv("BASELINE_SERVICE_TOKEN") or "").strip()
if not BASE or not TOK:
    sys.exit("BASELINE_API_URL / BASELINE_SERVICE_TOKEN not set (run under railway run)")
H = {"x-service-token": TOK}


def get(path, params=None):
    t0 = time.time()
    r = requests.get(BASE + path, headers=H, params=params or {}, timeout=180)
    r.raise_for_status()
    d = r.json()
    print(f"GET {path} {params or ''} -> {r.status_code} in {time.time() - t0:.1f}s")
    return d


rows = get("/api/admin/nba_priced/rows", {"graded_only": "false"})
with open(os.path.join(OUT, "rows.json"), "w", encoding="utf-8") as f:
    json.dump({"fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **rows}, f)
print("rows:", rows.get("n"))

summ = get("/api/admin/nba_priced")
with open(os.path.join(OUT, "summary.json"), "w", encoding="utf-8") as f:
    json.dump(summ, f)

cal = get("/api/nba/calibration")
with open(os.path.join(OUT, "calibration.json"), "w", encoding="utf-8") as f:
    json.dump(cal, f)
print("slopes:", json.dumps(cal.get("slopes") or {}, indent=0)[:3000])
