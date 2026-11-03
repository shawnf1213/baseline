"""Walk-forward replay for the NFL_V2_FIX decision (2026-11-02).

Every week priced only on data before it (model2's own cuts; the defence
ratings through week-1; v1 rebuilt as production ran it — nfl/backtest2._v1_mu).
For every board-relevant player-game (he played; trailing-four volume at the
prop's floor: 3 targets / 6 carries / 15 attempts; a proxy line exists) one row
per prop with each arm's mean and volume driver:

  v1       2026.10.25-nfl-v1, the build production rolls back to
  v2R      2026.10.26-nfl-v2 AS PRODUCTION RUNS IT: rotation = last two games
           minus the report's OUT list plus the report's listed players, plus
           the priced player (model2.project's rule). The report is rebuilt
           from nflverse's official weekly injury report + weekly rosters
           (analysis/nfl_v2_fix/_env.report): Out/Doubtful/IR are out,
           Questionable or listed-without-status are added if they have history
  fix1R    the same rotation with NFL_V2_FIX's participation weights only
           (NFL_V2_FIX_SHARES=0)
  fixR     the full fix: participation weights + the share weighting
           (FIX_HL_SHARE 10, context selection off) — what NFL_V2_FIX=1 ships
  v2A/fixA v2 and the full fix with NO report at all (worst case: ESPN down)
  replay   v2 with who actually played (the Entry 64 acceptance replay — a
           reference, not something production can run)
  replayF  the full fix's share weighting with who actually played

Writes harness_<season>.csv beside this file.
usage: python harness.py 2026 [first_week last_week]
"""
import math
import os
import sys
import time

import _env
from nfl import model2 as m2
from nfl import backtest2 as bt

SEASON = int(sys.argv[1]) if len(sys.argv) > 1 else 2026
W0 = int(sys.argv[2]) if len(sys.argv) > 2 else 2
W1 = int(sys.argv[3]) if len(sys.argv) > 3 else 18
PROPS = ("receptions", "receiving_yards", "rush_yards", "pass_yards")
ACT = bt.ACT
VOLKEY = bt.VOLKEY
FLOOR = {"receptions": 3.0, "receiving_yards": 3.0, "rush_yards": 6.0, "pass_yards": 15.0}


def _vol(r, prop):
    if prop == "pass_yards":
        return r.get("pass_attempts")
    return r["carries"] if prop == "rush_yards" else r["targets"]


def main():
    import pandas as pd
    t0 = time.time()
    cur = m2.prep(SEASON)
    m2.prep(SEASON - 1)
    out = []
    weeks = sorted({w for t in cur["teams"].values() for w in t})
    for week in weeks:
        if week < W0 or week > W1:
            continue
        dfac = m2._def_factors(SEASON, week)
        for team, tw in cur["teams"].items():
            g = tw.get(week)
            if not g:
                continue
            kw = dict(opponent=g["opp"], spread=g["spread"], total=g["total"])
            played = cur["played"].get((team, week), set())
            S = {"R": _env.prod_report_active(team, SEASON, week),
                 "A": m2.active_set(team, SEASON, week, set())}
            Q = {"R": _env.report_q(team, SEASON, week), "A": set()}
            # arm -> (rotation, participation weights?, fixed share weighting?)
            SPEC = {"v2R": ("R", False, False), "fix1R": ("R", True, False),
                    "fixR": ("R", True, True), "v2A": ("A", False, False),
                    "fixA": ("A", True, True)}
            base = {"replay": m2.project_team(team, SEASON, week, active=played,
                                              shares=False, **kw),
                    "replayF": m2.project_team(team, SEASON, week, active=played,
                                               shares=True, **kw)}
            for arm, (s, use_p, sh) in SPEC.items():
                av = m2.participation(team, SEASON, week, S[s], Q[s]) if use_p else None
                base[arm] = m2.project_team(team, SEASON, week, active=S[s], avail=av,
                                            shares=sh, **kw)
            extra = {}

            def arm_row(arm, k):
                rows = base[arm]
                if k in rows:
                    return rows[k]
                if arm.startswith("replay"):
                    return None
                s, use_p, sh = SPEC[arm]
                if (arm, k) not in extra:
                    act = set(S[s]) | {k}
                    av = m2.participation(team, SEASON, week, act, Q[s]) if use_p else None
                    extra[(arm, k)] = m2.project_team(team, SEASON, week, active=act,
                                                      avail=av, shares=sh, **kw).get(k)
                return extra[(arm, k)]

            tend = bt._v1_tend(team, SEASON, week)
            of_map = dfac.get(g["opp"], {}) if dfac else {}
            game = {"spread": g["spread"], "total": g["total"]}
            for k in played:
                a = cur["pg"].get((team, week, k))
                rr = base["replay"].get(k)
                if a is None or rr is None:
                    continue
                hist = m2._history(k, SEASON, week)
                pos = rr["position"]
                for prop in PROPS:
                    if prop == "pass_yards" and pos != "QB":
                        continue
                    if prop != "pass_yards" and pos == "QB" and prop != "rush_yards":
                        continue
                    if pos not in ("QB", "RB", "WR", "TE"):
                        continue
                    h4 = hist[:4]
                    trail = sum(h[VOLKEY[prop]] for h in h4) / max(1, len(h4))
                    if trail < FLOOR[prop]:
                        continue
                    pl = bt._proxy_line(hist, ACT[prop])
                    if pl is None:
                        continue
                    row = {"season": SEASON, "week": week, "team": team, "opp": g["opp"],
                           "key": k, "name": rr["name"], "pos": pos, "prop": prop,
                           "actual": a[ACT[prop]], "vol_actual": a[VOLKEY[prop]],
                           "proxy_line": pl, "trail_vol": trail,
                           "spread": g["spread"], "total": g["total"],
                           "in_R": k in S["R"], "in_A": k in S["A"]}
                    ok = True
                    for arm in ("replay", "replayF", "v2R", "fix1R", "fixR", "v2A", "fixA"):
                        r = arm_row(arm, k)
                        if not r or prop not in r["mu"]:
                            ok = False
                            break
                        row[f"{arm}_mu"] = r["mu"][prop]
                        row[f"{arm}_vol"] = _vol(r, prop)
                    if not ok:
                        continue
                    try:
                        v1 = bt._v1_mu(rr["name"], prop, SEASON, week, game, tend, of_map)
                    except Exception:  # noqa: BLE001
                        v1 = None
                    if v1:
                        row["v1_mu"] = v1["mu"]
                        row["v1_vol"] = v1["vol"]
                    out.append(row)
        print(f"{SEASON} w{week}: {len(out)} rows ({time.time() - t0:.0f}s)", flush=True)
    df = pd.DataFrame(out)
    df.to_csv(os.path.join(_env.HERE, f"harness_{SEASON}.csv"), index=False)
    print("wrote", len(df))


if __name__ == "__main__":
    main()
