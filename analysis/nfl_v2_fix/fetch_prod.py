"""Read-only GETs against the production backend (service token from the
railway-run environment). Saves JSON to NFL_FIX_PROD_DIR (default: the
scratch folder _env.PROD_DIR names — never the repo); prints statuses only.

  railway run -p <project> -s <backend service> -e production python fetch_prod.py
"""
import json
import os
import sys

import requests

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
OUT = os.getenv("NFL_FIX_PROD_DIR",
                os.path.join("D:" + os.sep, "claude-tmp", "claude", "E--claude-tennis-app",
                             "e8d667b1-a1a0-4c03-a151-233c281e0f94", "scratchpad", "nflfix"))
BASE = os.getenv("BASELINE_API_URL", "https://backend-production-84ab.up.railway.app").rstrip("/")
TOK = (os.getenv("BASELINE_SERVICE_TOKEN") or "").strip()
H = {"X-Service-Token": TOK} if TOK else {}
print("token present:", bool(TOK))


def get(path, params, fname):
    try:
        r = requests.get(BASE + path, params=params, headers=H, timeout=120)
        print(path, params, "->", r.status_code, len(r.content))
        if r.status_code == 200:
            with open(os.path.join(OUT, fname), "w", encoding="utf-8") as f:
                json.dump(r.json(), f)
    except Exception as exc:  # noqa: BLE001
        print(path, "failed:", str(exc)[:200])


os.makedirs(OUT, exist_ok=True)
get("/api/nfl/results/record", {"since_days": 75}, "nfl_picks.json")
get("/api/admin/nfl_priced", {"version": "2026.10.26-nfl-v2"}, "priced_summary_v2.json")
get("/api/admin/nfl_priced", {}, "priced_summary_all.json")
get("/api/nfl/priced/pending", {}, "priced_pending.json")
for sd in ("2026-10-25", "2026-10-26", "2026-10-29", "2026-10-30", "2026-11-01", "2026-11-02"):
    for bk in ("prizepicks", "underdog"):
        get("/api/nfl/board", {"slate_date": sd, "book": bk}, f"board_{sd}_{bk}.json")
