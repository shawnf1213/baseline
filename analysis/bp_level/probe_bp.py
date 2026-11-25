"""READ-ONLY probe (11/24): the live opponent-adjusted break level and the
level-calibrated Elo for today's posted Playford plays. GET only; prints the
numbers, never a URL or token."""
import json
import os

import requests

BASE = "https://backend-production-84ab.up.railway.app"
H = {"X-Service-Token": (os.getenv("BASELINE_SERVICE_TOKEN") or "").strip()}
PAIRS = [("Schoolkate", "275471", "Ellis", "119140"),
         ("Dellavedova", "192246", "Moriya", "32466"),
         ("Shepp", "337877", "Bouzige", "244418")]
for a, aid, b, bid in PAIRS:
    for ret, rid, srv, sid in ((a, aid, b, bid), (b, bid, a, aid)):
        r = requests.get(BASE + "/api/admin/bp_points", headers=H, timeout=60,
                         params={"returner_id": rid, "server_id": sid, "surface": "Hard", "tour": "ATP"})
        js = r.json()
        m = js.get("matchup")
        print(f"{ret:12} returning v {srv:12}", r.status_code,
              json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in (m or {}).items()
                          if k != "built_at"}))
    r = requests.get(BASE + "/api/admin/elo_levels", headers=H, timeout=60,
                     params={"player_id": aid, "opponent_id": bid, "surface": "Hard", "tour": "ATP"})
    print(f"  elo lookup {a} v {b}:", r.status_code, json.dumps(r.json().get("lookup"))[:600])
r = requests.get(BASE + "/api/admin/bp_points", headers=H, timeout=60)
st = r.json()
print("bp_points status:", {k: st.get(k) for k in ("enabled", "built_at", "matches", "returners", "last_error")})
