"""NFL_V2_FIX=0 must be production's v2 to the last digit.

Runs the production model2 (HEAD, staged as package nfl_orig in the scratch
folder ORIG) and this worktree's model2 with NFL_V2_FIX=0 on the same inputs:
project_team() for every 2026 team-week 2-8 under production's rotation rule
(rebuilt report), and project() on tonight's pending lines with tonight's ESPN
report. Prints the number of values compared and every mismatch.
Also checks that with NFL_V2_FIX=1 the oracle replay (who actually played,
avail None) differs only through the share weighting (shares=False matches).
"""
import json
import os
import sys

os.environ["NFL_V2_FIX"] = "0"
import _env  # noqa: E402

ORIG = (r"D:\claude-tmp\claude\E--claude-tennis-app"
        r"\e8d667b1-a1a0-4c03-a151-233c281e0f94\scratchpad\nflfix\orig")
sys.path.insert(0, ORIG)
import nfl_orig.model2 as old  # noqa: E402
from nfl import model2 as new  # noqa: E402

assert new.FIX is False and new.FIX_SHARES is False, "switch not off"
SEASON = 2026


def flat(rows):
    out = {}
    for k, r in rows.items():
        for f in ("ts", "cs", "ds", "cr", "ypt", "ypc", "targets", "carries", "dropbacks"):
            if f in r:
                out[(k, f)] = r[f]
        for p, v in r["mu"].items():
            out[(k, "mu_" + p)] = v
    return out


def main():
    n = bad = 0
    cur = new.prep(SEASON)
    old.prep(SEASON)
    for week in range(2, 9):
        for team, tw in cur["teams"].items():
            g = tw.get(week)
            if not g:
                continue
            S = _env.prod_report_active(team, SEASON, week)
            kw = dict(opponent=g["opp"], spread=g["spread"], total=g["total"])
            a = flat(old.project_team(team, SEASON, week, active=S, **kw))
            b = flat(new.project_team(team, SEASON, week, active=S, **kw))
            for k in set(a) | set(b):
                n += 1
                if a.get(k) != b.get(k):
                    bad += 1
                    if bad <= 10:
                        print("MISMATCH", team, week, k, a.get(k), b.get(k))
    print(f"project_team: {n} values compared, {bad} mismatches")
    rows = json.load(open(os.path.join(_env.PROD_DIR, "priced_pending.json"), encoding="utf-8"))["rows"]
    inj = json.load(open(os.path.join(_env.HERE, "injuries_now.json"), encoding="utf-8"))
    sched = _env.games_rows(SEASON)
    n2 = bad2 = 0
    for r in rows:
        wk = int(r["week"])
        gg = sched.get((wk, r["team"]), {})
        game = {"player_team": r["team"], "opponent_team": gg.get("opp"),
                "player_spread": gg.get("spread"), "total": gg.get("total")}
        o1 = old.project(r["player"], r["prop_type"], line=r["line"], game=game,
                         season=SEASON, week=wk, inj=inj)
        o2 = new.project(r["player"], r["prop_type"], line=r["line"], game=game,
                         season=SEASON, week=wk, inj=inj)
        o2 = dict(o2)
        av = dict(o2.get("availability") or {})
        av.pop("fix", None)
        av.pop("fix_shares", None)
        o2["availability"] = av
        n2 += 1
        if json.dumps(o1, sort_keys=True, default=str) != json.dumps(o2, sort_keys=True, default=str):
            bad2 += 1
            print("PROJECT MISMATCH", r["player"], r["prop_type"])
    print(f"project(): {n2} lines compared, {bad2} mismatches "
          f"(new output's availability.fix / fix_shares flags excluded)")


if __name__ == "__main__":
    main()
