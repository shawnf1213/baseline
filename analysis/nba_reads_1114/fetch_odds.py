"""Pre-game spread and total for every NBA game on the dates the priced lines
cover, from ESPN (read-only GETs, bare User-Agent as nba/client.py documents):
the scoreboard for each date gives the events; the core odds API keeps the
pre-game line after the game. Writes odds.json beside this script."""
import json
import os
import sys
import time
from datetime import date, timedelta

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
H = {"User-Agent": "Mozilla/5.0"}
ALIAS = {"GS": "GSW", "SA": "SAS", "NY": "NYK", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS", "PHO": "PHX"}
start = date.fromisoformat(sys.argv[1] if len(sys.argv) > 1 else "2026-10-22")
end = date.fromisoformat(sys.argv[2] if len(sys.argv) > 2 else "2026-11-14")
out = {}
path = os.path.join(HERE, "odds.json")
if os.path.exists(path):
    out = json.load(open(path, encoding="utf-8"))
d = start
while d <= end:
    ds = d.strftime("%Y%m%d")
    try:
        r = requests.get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard",
                         params={"dates": ds}, headers=H, timeout=30)
        evs = (r.json() or {}).get("events") or []
    except Exception as exc:  # noqa: BLE001
        print(ds, "scoreboard failed", str(exc)[:100])
        evs = []
    n_ok = 0
    for e in evs:
        gid = str(e.get("id"))
        if gid in out and out[gid].get("total") is not None:
            n_ok += 1
            continue
        comp = (e.get("competitions") or [{}])[0]
        teams = {c.get("homeAway"): c for c in (comp.get("competitors") or [])}
        ha = ALIAS.get(((teams.get("home") or {}).get("team") or {}).get("abbreviation"),
                       ((teams.get("home") or {}).get("team") or {}).get("abbreviation"))
        aa = ALIAS.get(((teams.get("away") or {}).get("team") or {}).get("abbreviation"),
                       ((teams.get("away") or {}).get("team") or {}).get("abbreviation"))
        spread = total = None
        prov = None
        try:
            o = requests.get(f"https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/events/{gid}"
                             f"/competitions/{gid}/odds", headers=H, timeout=30).json()
            items = o.get("items") or []
            for it in items:
                if it.get("overUnder") is not None and it.get("spread") is not None:
                    total, spread = float(it["overUnder"]), float(it["spread"])
                    prov = (it.get("provider") or {}).get("name")
                    break
        except Exception as exc:  # noqa: BLE001
            print(gid, "odds failed", str(exc)[:100])
        out[gid] = {"date": d.isoformat(), "tipoff": e.get("date"), "home": ha, "away": aa,
                    "spread_home": spread, "total": total, "provider": prov}
        if total is not None:
            n_ok += 1
        time.sleep(0.15)
    print(ds, len(evs), "games,", n_ok, "with a line", flush=True)
    d += timedelta(days=1)
json.dump(out, open(path, "w", encoding="utf-8"), indent=0)
print("games", len(out), "with a line", sum(1 for v in out.values() if v.get("total") is not None))
