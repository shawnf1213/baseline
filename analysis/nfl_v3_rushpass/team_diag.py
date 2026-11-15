"""Team volume calibration (v3's model2.team_volume) on every team-game
2024-2026, walk-forward: is the over-dispersion of QB attempts in the team's
pass volume, and if so in its base (own de-scripted pass rate x plays) or in the
game-script multiplier?

log(actual dropbacks) = a + b1 log(base) + b2 log(script) : b = 1 means right.
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _env  # noqa: E402,F401
import numpy as np  # noqa: E402
from nfl import model2 as m2  # noqa: E402
from nfl import volume as V  # noqa: E402


def rows_for(season):
    cur = m2.prep(season)
    m2.prep(season - 1)
    out = []
    for team, tw in cur["teams"].items():
        for week, g in tw.items():
            if week < 2:
                continue
            tv = m2.team_volume(team, season, week, g["spread"], g["total"])
            base_drop = tv["plays"] * tv["pass_rate"]
            base_car = tv["plays"] * (1 - tv["pass_rate"])
            out.append({"season": season, "week": week, "team": team, "spread": g["spread"],
                        "proj_drop": tv["dropbacks"], "proj_car": tv["carries"],
                        "base_drop": base_drop, "base_car": base_car,
                        "base_plays": tv["plays"], "base_pr": tv["pass_rate"],
                        "act_drop": g["dropbacks"], "act_car": g["carries"],
                        "act_plays": g["plays"], "act_pr": g["dropbacks"] / g["plays"],
                        "games": tv["games"]})
    return out


def fit(X, y):
    X = np.column_stack([np.ones(len(y))] + [np.asarray(x, float) for x in X])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    res = y - X @ beta
    s2 = res @ res / max(1, len(y) - X.shape[1])
    cov = s2 * np.linalg.inv(X.T @ X)
    return beta, np.sqrt(np.diag(cov))


if __name__ == "__main__":
    import pandas as pd
    df = pd.DataFrame([r for s in (2024, 2025, 2026) for r in rows_for(s)])
    df.to_csv(os.path.join(_env.OUT, "team_vol.csv"), index=False)
    for lab, d in (("2024", df[df.season == 2024]), ("2025", df[df.season == 2025]),
                   ("2026", df[df.season == 2026]), ("ALL", df)):
        d = d[d["spread"].notna()]
        for kind in ("drop", "car"):
            y = np.log(d[f"act_{kind}"].clip(lower=1))
            lb = np.log(d[f"base_{kind}"])
            ls = np.log(d[f"proj_{kind}"] / d[f"base_{kind}"])
            b, se = fit([lb, ls], y.values)
            b1, se1 = fit([np.log(d[f"proj_{kind}"])], y.values)
            err = d[f"act_{kind}"] - d[f"proj_{kind}"]
            print(f"{lab} {kind}: n {len(d)} bias {err.mean():+.2f} MAE {err.abs().mean():.2f} | "
                  f"log-slope on proj {b1[1]:.3f}±{se1[1]:.3f} | base {b[1]:.3f}±{se[1]:.3f} "
                  f"script {b[2]:.3f}±{se[2]:.3f} | sd log(script) {ls.std():.3f} sd log(base) {lb.std():.3f}")
        # pass rate and plays separately
        y = np.log(d["act_pr"])
        b, se = fit([np.log(d["base_pr"]), np.log(d["proj_drop"] / d["base_drop"])], y.values)
        print(f"{lab} pass-rate: base pr slope {b[1]:.3f}±{se[1]:.3f} script {b[2]:.3f}±{se[2]:.3f}")
        y = np.log(d["act_plays"])
        b, se = fit([np.log(d["base_plays"])], y.values)
        print(f"{lab} plays: base plays slope {b[1]:.3f}±{se[1]:.3f}  (sd log base {np.log(d['base_plays']).std():.3f})")
