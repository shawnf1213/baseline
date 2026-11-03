"""Where does fixR's extra volume come from? For every team-game, the sum of
the projected target shares (and back carry shares) over the receivers (backs)
who actually played and are modelled, per arm. The replay sums to TOT by
construction. Variants isolate the two halves of the fix:
  fixR      participation in the normalisation AND the context weights
  fixR_norm participation in the normalisation only (context weights hard,
            as production: every man in the rotation counted as playing)
usage: python diag_mass.py 2025 [w0 w1]
"""
import sys

import _env
from nfl import model2 as m2

SEASON = int(sys.argv[1]) if len(sys.argv) > 1 else 2025
W0 = int(sys.argv[2]) if len(sys.argv) > 2 else 2
W1 = int(sys.argv[3]) if len(sys.argv) > 3 else 18

_orig = m2._ctx_weight_p


def _hard(g, team, key_p, played, lam=None):
    return m2._ctx_weight(g, team, [(k, p > 0) for k, p in key_p], played, lam)


def main():
    cur = m2.prep(SEASON)
    m2.prep(SEASON - 1)
    acc = {}
    nb = {}
    weeks = sorted({w for t in cur["teams"].values() for w in t})
    for week in weeks:
        if week < W0 or week > W1:
            continue
        for team, tw in cur["teams"].items():
            g = tw.get(week)
            if not g:
                continue
            kw = dict(opponent=g["opp"], spread=g["spread"], total=g["total"])
            played = cur["played"].get((team, week), set())
            S = _env.prod_report_active(team, SEASON, week)
            av = m2.participation(team, SEASON, week, S, _env.report_q(team, SEASON, week))
            nlow = sum(1 for k, p in av["ts"].items() if p < 0.9 and m2._pos(cur["pos"].get(k)) in ("WR", "TE", "RB"))
            arms = {"replay": m2.project_team(team, SEASON, week, active=played, shares=False, **kw),
                    "prodR": m2.project_team(team, SEASON, week, active=S, shares=False, **kw),
                    "fixR": m2.project_team(team, SEASON, week, active=S, avail=av, shares=False, **kw)}
            m2._ctx_weight_p = _hard
            arms["fixR_norm"] = m2.project_team(team, SEASON, week, active=S, avail=av, shares=False, **kw)
            m2._ctx_weight_p = _orig
            for nm, rows in arms.items():
                ts = sum(r["ts"] for k, r in rows.items()
                         if k in played and r["position"] in ("WR", "TE", "RB"))
                cs = sum(r["cs"] for k, r in rows.items() if k in played and r["position"] == "RB")
                a = acc.setdefault(nm, [0.0, 0.0, 0])
                a[0] += ts
                a[1] += cs
                a[2] += 1
                b = nb.setdefault((nm, min(nlow, 3)), [0.0, 0])
                b[0] += ts
                b[1] += 1
        print(f"w{week}", {k: round(v[0] / v[2], 4) for k, v in acc.items()}, flush=True)
    print("mean sum of target shares over receivers who played (TOT", m2.TOT_TARGETS, ")")
    for k, v in acc.items():
        print(f"  {k:10} targets {v[0] / v[2]:.4f}  carries {v[1] / v[2]:.4f}  n {v[2]}")
    print("by number of rotation receivers with P(plays) < 0.9:")
    for k in sorted(nb):
        print(f"  {k[0]:10} nlow {k[1]}: {nb[k][0] / nb[k][1]:.4f} (n {nb[k][1]})")


if __name__ == "__main__":
    main()
