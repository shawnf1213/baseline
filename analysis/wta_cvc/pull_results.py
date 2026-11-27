"""READ-ONLY: the results corpus (the Elo's own results) since 2025-10-01,
through the sanctioned export /api/admin/stat_corpus?results=true (paged)."""
import json
import os
import time

import requests

BASE = "https://backend-production-84ab.up.railway.app"
H = {"X-Service-Token": (os.getenv("BASELINE_SERVICE_TOKEN") or "").strip()}
OUT = os.path.dirname(os.path.abspath(__file__))
rows, after, pages = [], 0, 0
while True:
    r = requests.get(BASE + "/api/admin/stat_corpus", params={"results": "true", "since_day": "2026-10-01",
                                                               "after_event": after, "limit": 10000},
                     headers=H, timeout=300)
    js = r.json()
    rows.extend(js.get("rows") or [])
    pages += 1
    after = js.get("next_after")
    print(f"page {pages}: +{len(js.get('rows') or [])} total {len(rows)} next {after}", flush=True)
    if not after or pages > 60:
        break
    time.sleep(0.5)
json.dump(rows, open(os.path.join(OUT, "results_1001.json"), "w"))
import collections  # noqa: E402
print("categories:", collections.Counter(x.get("cat") for x in rows).most_common(20))
print("tours:", collections.Counter(x.get("tour") for x in rows).most_common(8))
