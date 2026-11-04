"""Settle the Matchups forward-test snapshots and score the grade (operator
2026-11-03). For every PRE-MATCH line in snapshots/*.json, asks the backend's
own resolver (POST /api/results/resolve — read-only, the grader the record
uses) for the result of the LEAN, then reports per grade tier (A..F) and per
prop: n, the lean's hit rate, and the projection's mean absolute error.

    cd E:\\baseline\\discord-bot
    railway run -p a98a6b90-31b0-4044-b729-cff66387ffe9 -s 40eec350-2998-4423-b6b8-6160ecb673ed \\
        -e production python ../analysis/matchup_grade_test/grade.py
"""
import datetime
import glob
import json
import os
import sys

import requests

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ["BASELINE_API_URL"].rstrip("/")
HDR = {"x-service-token": os.environ.get("BASELINE_SERVICE_TOKEN", "")}


def resolve(x: dict, generated_at: str) -> dict:
    body = {"player": x["player"], "opponent": x["opponent"], "prop_type": x["prop"],
            "line": x["line"], "lean": x["lean"], "generated_at": generated_at, "book": "prizepicks"}
    try:
        r = requests.post(BASE + "/api/results/resolve", json=body, headers=HDR, timeout=240)
        return r.json() if r.status_code == 200 else {"result": f"HTTP {r.status_code}"}
    except Exception as exc:  # noqa: BLE001
        return {"result": "ERROR", "reason": str(exc)[:80]}


def main():
    settled = []
    for path in sorted(glob.glob(os.path.join(HERE, "snapshots", "*.json"))):
        snap = json.load(open(path, encoding="utf-8"))
        gen = snap.get("snapshot_at_iso") or datetime.datetime.now(datetime.timezone.utc).isoformat()
        cache_path = path.replace(".json", ".settled.json")
        cache = json.load(open(cache_path, encoding="utf-8")) if os.path.exists(cache_path) else {}
        for x in snap["lines"]:
            if not x.get("pre_match"):
                continue
            key = f"{x['prop']}|{x['player']}|{x['line']}"
            got = cache.get(key)
            if not got or got.get("result") not in ("W", "L", "PUSH", "VOID"):
                got = resolve(x, gen)
                cache[key] = got
            settled.append(dict(x, result=got.get("result"), value=got.get("value"), card=snap["card"]))
        json.dump(cache, open(cache_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    done = [s for s in settled if s["result"] in ("W", "L")]
    print(f"{len(settled)} pre-match line(s); {len(done)} settled W/L; "
          f"{sum(1 for s in settled if s['result'] not in ('W', 'L', 'PUSH', 'VOID'))} still open")

    def table(rows, key):
        by = {}
        for s in rows:
            by.setdefault(key(s), []).append(s)
        for k in sorted(by):
            g = by[k]
            w = sum(1 for s in g if s["result"] == "W")
            errs = [abs(float(s["value"]) - float(s["projection"])) for s in g
                    if isinstance(s.get("value"), (int, float)) and isinstance(s.get("projection"), (int, float))]
            mae = f"{sum(errs) / len(errs):.2f}" if errs else "—"
            print(f"  {str(k):<26} n={len(g):>3}  lean hit {w}/{len(g)} = {w / len(g):.0%}  proj MAE {mae}")

    print("BY GRADE TIER")
    table(done, lambda s: s["grade"][0])
    print("BY PROP x TIER")
    table(done, lambda s: (s["prop"], s["grade"][0]))
    print("TOP (A) vs BOTTOM (D/F)")
    table([s for s in done if s["grade"][0] in "ADF"],
          lambda s: "A" if s["grade"][0] == "A" else "D/F")


if __name__ == "__main__":
    main()
