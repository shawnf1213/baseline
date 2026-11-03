"""Does the CONTEXT WEIGHTING (and share recency) survive production's
information? The same harness events (harness_<season>.csv), fixed v2 under
production's rotation rule (rebuilt report + participation), re-priced with
model2's share parameters overridden. v1 and the lines are the harness's own.

usage: python sweep.py NAME LAMBDA_CTX HL_SHARE NKEY_TS NKEY_CS RHO_SHARE
writes sweep_<NAME>.csv (season, week, team, key, prop, mu, vol) beside this file
"""
import os
import sys
import time

import _env
from nfl import model2 as m2

NAME = sys.argv[1]
m2.LAMBDA_CTX = float(sys.argv[2])
m2.HL_SHARE = float(sys.argv[3])
m2.N_KEY = {"ts": int(sys.argv[4]), "cs": int(sys.argv[5]), "ds": 2}
m2.RHO_SHARE = float(sys.argv[6])
ORACLE = len(sys.argv) > 7 and sys.argv[7] == "oracle"
# With this worktree's model2 the share step uses FIX_HL_SHARE / FIX_LAMBDA_CTX
# whenever FIX_SHARES is on (LAMBDA_CTX / HL_SHARE above then only matter with
# NFL_V2_FIX_SHARES=0). SWEEP_PARTIAL_W overrides the left-early weight.
if os.environ.get("SWEEP_PARTIAL_W"):
    m2.PARTIAL_W = float(os.environ["SWEEP_PARTIAL_W"])
KEYS_N = {"ts": 5, "cs": 3, "ds": 2}   # the shipped N_KEY, for the change flag


def _vol(r, prop):
    if prop == "pass_yards":
        return r.get("pass_attempts")
    return r["carries"] if prop == "rush_yards" else r["targets"]


def main():
    import pandas as pd
    t0 = time.time()
    out = []
    for season in (2025, 2026):
        p_ev = os.path.join(_env.HERE, f"harness_{season}_run1.csv")
        if not os.path.exists(p_ev):
            p_ev = os.path.join(_env.HERE, f"harness_{season}.csv")
        ev = pd.read_csv(p_ev)
        sched = _env.games_rows(season)
        m2.prep(season)
        m2.prep(season - 1)
        for (week, team), grp in ev.groupby(["week", "team"]):
            g = sched.get((int(week), team), {})
            kw = dict(opponent=g.get("opp"), spread=g.get("spread"), total=g.get("total"))
            cur = m2.prep(season)
            played = cur["played"].get((team, int(week)), set())
            prev_w = max((w for w in cur["teams"].get(team, {}) if w < int(week)), default=None)
            prev = cur["played"].get((team, prev_w), set()) if prev_w else set()
            if ORACLE:
                S, Q, av = set(played), set(), None
            else:
                S = _env.prod_report_active(team, season, int(week))
                Q = _env.report_q(team, season, int(week))
                av = m2.participation(team, season, int(week), S, Q)
            base = m2.project_team(team, season, int(week), active=S, avail=av, **kw)
            # did a key teammate's in/out actually change from last week (truth)?
            saved = m2.N_KEY
            m2.N_KEY = KEYS_N
            kt = {mm: m2._key_teammates(team, season, int(week), mm) for mm in ("ts", "cs")}
            m2.N_KEY = saved
            cache = {}
            for r in grp.itertuples(index=False):
                k = r.key
                row = base.get(k)
                if row is None and ORACLE:
                    continue
                if row is None:
                    if k not in cache:
                        act = set(S) | {k}
                        a2 = m2.participation(team, season, int(week), act, Q)
                        cache[k] = m2.project_team(team, season, int(week), active=act,
                                                   avail=a2, **kw).get(k)
                    row = cache[k]
                if not row or r.prop not in row["mu"]:
                    continue
                mm = "cs" if r.prop == "rush_yards" else "ts"
                chg = (prev_w is not None and r.prop != "pass_yards"
                       and any((x in played) != (x in prev) for x in kt[mm] if x != k))
                out.append({"season": season, "week": int(week), "team": team, "key": k,
                            "prop": r.prop, "mu": row["mu"][r.prop], "vol": _vol(row, r.prop),
                            "chg": chg})
        print(NAME, season, len(out), f"{time.time() - t0:.0f}s", flush=True)
    pd.DataFrame(out).to_csv(os.path.join(_env.HERE, f"sweep_{NAME}.csv"), index=False)


if __name__ == "__main__":
    main()
