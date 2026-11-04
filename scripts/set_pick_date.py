"""Move tennis picks onto another day's recap (or put them back) — no deploy.

    railway run python scripts/set_pick_date.py 2026-11-05 1779 1780 1784
    railway run python scripts/set_pick_date.py --clear 1779 1780 1784

The picks stay in the record, graded as before; only the day they are
recapped on changes (the bot's recap and the website's Picks tab read it).
Posting guards keep the board's own card. First used 2026-11-04: the 11/3
22:00 board's Thursday plays — the ⭐ slip Shubladze + Tjen and Eala — moved
to 11/5 (operator: "Move the whole ⭐ slip (Shubladze + Tjen) and Eala to
Thursday"). Move a slip's legs together, or the recap re-pairs its slips.

`railway run` (pinned to the BACKEND project/service) injects ADMIN_TOKEN into
this process; the token is never printed.
"""
import datetime
import json
import os
import sys
import urllib.request

API = os.getenv("BASELINE_API_URL", "https://backend-production-84ab.up.railway.app").rstrip("/")


def main():
    tok = (os.getenv("ADMIN_TOKEN") or "").strip()
    if not tok:
        print("ADMIN_TOKEN is not in the environment — run through `railway run` on the backend service")
        return 2
    args = sys.argv[1:]
    if len(args) < 2:
        print(__doc__)
        return 2
    if args[0] == "--clear":
        day = None
    else:
        try:
            day = datetime.date.fromisoformat(args[0]).isoformat()
        except ValueError:
            print(__doc__)
            return 2
    if not all(a.isdigit() for a in args[1:]):
        print(__doc__)
        return 2
    ids = [int(a) for a in args[1:]]
    req = urllib.request.Request(f"{API}/api/results/slate",
                                 data=json.dumps({"ids": ids, "slate_date": day}).encode(),
                                 headers={"X-Admin-Token": tok, "Content-Type": "application/json"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        print(f"tennis ids={ids} slate_date={day} ->", json.dumps(json.load(r)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
