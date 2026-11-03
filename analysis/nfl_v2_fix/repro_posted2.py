"""The posted v2 plays (10/26-11/02), re-priced with this worktree's model2 on
data cut before their week: production's own drivers vs v2 as live (rebuilt
report) vs fixed v2, beside his trailing-four volume and what happened.
Volume = team volume x share; the mean = volume x efficiency x defence.
"""
import json
import os

import _env
from nfl import model2 as m2
from nfl import dist2 as D2
from nfl.usage import _norm_player

SEASON = 2026


def main():
    picks = json.load(open(os.path.join(_env.PROD_DIR, "nfl_picks.json"), encoding="utf-8"))["picks"]
    v2 = [p for p in picks if (p.get("model_version") or "") == "2026.10.26-nfl-v2"]
    sched = _env.games_rows(SEASON)
    cur = m2.prep(SEASON)
    seen = set()
    print("| player | wk | prop | line | prod: vol / share / mean / fair | v2 as live: vol / share / mean / P(side) lean "
          "| fixed v2: vol / share / mean / P(side) lean | trailing-4 vol | actual (vol) |")
    print("|---|---|---|---|---|---|---|---|---|")
    for p in sorted(v2, key=lambda p: (p["week"], p["player"])):
        k = (p["player"], p["prop_type"], p["week"])
        if k in seen:
            continue
        seen.add(k)
        dr = json.loads(p.get("drivers") or "{}")
        team, wk, prop = p["team"], int(p["week"]), p["prop_type"]
        g = sched.get((wk, team), {})
        key = _norm_player(p["player"])
        S = _env.prod_report_active(team, SEASON, wk, key)
        av = m2.participation(team, SEASON, wk, S, _env.report_q(team, SEASON, wk))
        kw = dict(opponent=g.get("opp"), spread=g.get("spread"), total=g.get("total"))
        live = m2.project_team(team, SEASON, wk, active=S, shares=False, **kw).get(key)
        fix = m2.project_team(team, SEASON, wk, active=S, avail=av, shares=True, **kw).get(key)
        sh = "cs" if prop == "rush_yards" else "ds" if prop == "pass_yards" else "ts"
        vk = "carries" if sh == "cs" else "pass_attempts" if sh == "ds" else "targets"
        pv = dr.get({"cs": "carries", "ds": "pass_attempts", "ts": "targets"}[sh])
        psh = dr.get({"ts": "target_share", "cs": "carry_share", "ds": "dropback_share"}[sh])

        def cell(r):
            if not r:
                return "-"
            vol = r.get(vk) if vk != "pass_attempts" else r.get("pass_attempts")
            e = D2.p_over(prop, r["mu"][prop], float(p["line"]), vol) or {}
            side = e.get("p_over") if e.get("lean") == "OVER" else e.get("p_under")
            return (f"{vol:.1f} / {r[sh]:.3f} / {r['mu'][prop]:.1f} / "
                    f"{side if side is None else round(side, 3)} {e.get('lean', '')}")
        hist = m2._history(key, SEASON, wk)
        vkey = {"ts": "tgt", "cs": "car", "ds": "att"}[sh]
        trail = sum(h[vkey] for h in hist[:4]) / max(1, len(hist[:4]))
        a = cur["pg"].get((team, wk, key))
        av_ = {"receptions": "rec", "receiving_yards": "rec_yds", "rush_yards": "rush_yds",
               "pass_yards": "pass_yds"}[prop]
        act = f"{a[av_]:.0f} ({a[vkey]:.0f})" if a else "not played yet"
        print(f"| {p['player']} | {wk} | {prop} | {p['line']} | {pv} / {psh} / "
              f"{dr.get('projection_mean')} / {p['model_projection']} | {cell(live)} | {cell(fix)} | "
              f"{trail:.1f} | {act} |")


if __name__ == "__main__":
    main()
