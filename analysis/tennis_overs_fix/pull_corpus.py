"""READ-ONLY pull of the stat corpus (GET /api/admin/stat_corpus, paged) into a
local jsonl for the offline replays. Run under `railway run` so the service
token and BASELINE_API_URL are present. Nothing is written to the backend.

usage: python pull_corpus.py <out.jsonl> [since_day]
"""
import json
import os
import sys
import time

import requests

sys.path.insert(0, r"E:\baseline\discord-bot")
import service_token  # noqa: E402

BASE = os.getenv("BASELINE_API_URL", "https://backend-production-84ab.up.railway.app").rstrip("/")
OUT = sys.argv[1]
SINCE = sys.argv[2] if len(sys.argv) > 2 else "2024-01-01"
H = service_token.headers()
after, n, pages, t0 = 0, 0, 0, time.time()
with open(OUT, "w", encoding="utf-8") as fh:
    while True:
        for attempt in range(4):
            try:
                r = requests.get(BASE + "/api/admin/stat_corpus",
                                 params={"since_day": SINCE, "after_event": after, "limit": 10000},
                                 headers=H, timeout=600)
                if r.status_code == 200:
                    body = r.json()
                    break
                print("HTTP", r.status_code, r.text[:200], flush=True)
            except Exception as exc:  # noqa: BLE001
                print("ERR", str(exc)[:200], flush=True)
            time.sleep(10 * (attempt + 1))
        else:
            print("giving up at after_event", after, flush=True)
            break
        for row in body.get("rows") or []:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
        pages += 1
        print(f"page {pages} scanned {body.get('scanned')} with_stats {body.get('with_stats')} "
              f"total {n} next {body.get('next_after')} {time.time() - t0:.0f}s", flush=True)
        if not body.get("next_after"):
            break
        after = body["next_after"]
print("done", n, "rows", flush=True)
