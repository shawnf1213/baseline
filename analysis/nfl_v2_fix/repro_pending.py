"""Exact production reproduction on tonight's slate (2026-11-02 MNF, week 8):
production priced these lines at ~19:28 ET with the ESPN report it read then;
the pending rows (read-only GET /api/nfl/priced/pending) carry its numbers.
Re-price each with model2.project() — the production entry point itself — fed
the ESPN report read at ~22:45 ET tonight (injuries_now.json), with the fix
OFF and ON, and with no report at all."""
import json
import os

import _env
from nfl import model2 as m2

SEASON = 2026


def main():
    rows = json.load(open(os.path.join(_env.PROD_DIR, "priced_pending.json"), encoding="utf-8"))["rows"]
    inj = json.load(open(os.path.join(_env.HERE, "injuries_now.json"), encoding="utf-8"))
    sched = _env.games_rows(SEASON)
    seen = set()
    print("| player | prop | line | prod mean (P side, lean) | rebuilt v2 live | fixed v2 | v2 without report |")
    print("|---|---|---|---|---|---|---|")
    diffs = []
    for r in sorted(rows, key=lambda r: (r["team"], r["player"], r["prop_type"])):
        k = (r["player"], r["prop_type"])
        if k in seen:
            continue
        seen.add(k)
        wk = int(r["week"])
        g = sched.get((wk, r["team"]), {})
        game = {"player_team": r["team"], "opponent_team": g.get("opp"),
                "player_spread": g.get("spread"), "total": g.get("total")}
        out = []
        for fix, rep in ((False, inj), (True, inj), (False, {})):
            m2.FIX = m2.FIX_SHARES = fix
            m2._TEAM_CACHE.clear()
            o = m2.project(r["player"], r["prop_type"], line=r["line"], game=game,
                           season=SEASON, week=wk, inj=rep)
            if not o or o.get("skipped"):
                out.append("-")
                continue
            side = o["p_over"] if o.get("lean") == "OVER" else o.get("p_under")
            out.append(f"{o['projection_mean']:.2f} ({side:.3f} {o.get('lean')})")
            if not fix and rep:
                diffs.append(o["projection_mean"] - (r.get("projection_mean") or 0))
        ps = r.get("p_side")
        print(f"| {r['player']} | {r['prop_type']} | {r['line']} | {r.get('projection_mean')} "
              f"({ps} {r.get('lean')}) | " + " | ".join(out) + " |")
    m2.FIX = m2.FIX_SHARES = True
    if diffs:
        print(f"\nrebuilt v2-live minus production mean: mean {sum(diffs)/len(diffs):+.3f}, "
              f"max |d| {max(abs(d) for d in diffs):.3f} over {len(diffs)} lines")


if __name__ == "__main__":
    main()
