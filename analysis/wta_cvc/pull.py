"""READ-ONLY pulls for the Challenger study (11/24):
  1. the posted tennis record (/api/results/record?full=1) — picks carry
     player_rank / opponent_rank / both_challenger_level since 9/24;
  2. every priced play (cache_entries 'pp:%') — raw projection + graded actual.
Saved to this folder; prints counts only (never a URL or token)."""
import json
import os
import sys

import requests

OUT = os.path.dirname(os.path.abspath(__file__))
mode = sys.argv[1] if len(sys.argv) > 1 else "record"
if mode == "record":
    BASE = "https://backend-production-84ab.up.railway.app"
    H = {"X-Service-Token": (os.getenv("BASELINE_SERVICE_TOKEN") or "").strip()}
    r = requests.get(BASE + "/api/results/record", params={"full": 1}, headers=H, timeout=300)
    js = r.json()
    json.dump(js, open(os.path.join(OUT, "record.json"), "w"))
    picks = js.get("picks") or []
    ud = ((js.get("underdog") or {}).get("picks")) or []
    print("record HTTP", r.status_code, "pp picks", len(picks), "ud picks", len(ud))
    if picks:
        print("fields:", sorted(picks[-1].keys()))
else:
    import psycopg2
    con = psycopg2.connect(os.getenv("DATABASE_PUBLIC_URL"))
    con.set_session(readonly=True, autocommit=True)
    cur = con.cursor()
    cur.execute("select cache_key, value from cache_entries where cache_key like 'pp:%%'")
    rows = []
    for k, v in cur.fetchall():
        try:
            rows.append(v if isinstance(v, dict) else json.loads(v))
        except Exception:  # noqa: BLE001
            pass
    json.dump(rows, open(os.path.join(OUT, "priced_plays.json"), "w"))
    print("priced plays", len(rows))
    if rows:
        print("fields:", sorted(rows[-1].keys()))
