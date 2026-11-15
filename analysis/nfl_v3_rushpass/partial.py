"""Offline test of a PARTIAL share normalisation: each man keeps his raw share
moved only part of the way to the normalised one,
    share' = raw x (1 + a (f - 1)),   f = the factor v3 gave him,
for carries (backs) and targets (pass-catchers). a = 1 is v3. Everything else
as v3 priced it. Error and calibration slope per season; a chosen on 2023-24."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _env  # noqa: E402,F401
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from diag import ols  # noqa: E402

df = pd.concat([pd.read_csv(os.path.join(_env.OUT, f"h3_{s}.csv")) for s in (2023, 2024, 2025, 2026)],
               ignore_index=True)


def scale(d, metric, a):
    f = d[f"norm_{metric}"]
    s = (1.0 + a * (f - 1.0)) / f
    if metric == "cs":
        s = s.where(d["pos"] == "RB", 1.0)
    else:
        s = s.where(d["pos"].isin(["WR", "TE", "RB"]), 1.0)
    return s


for prop, metric in (("rush_yards", "cs"), ("receiving_yards", "ts"), ("receptions", "ts")):
    d = df[df["prop"] == prop]
    print(f"\n{prop} (share {metric}), n {len(d)}")
    for a in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4):
        mu = d["mu"] * scale(d, metric, a)
        cells = []
        tot_mae = {}
        for s in (2023, 2024, 2025, 2026):
            m = d["season"] == s
            e = d.loc[m, "actual"] - mu[m]
            b, _, _ = ols(mu[m], d.loc[m, "actual"])
            cells.append(f"{s}: MAE {e.abs().mean():6.3f} RMSE {np.sqrt((e ** 2).mean()):6.3f} "
                         f"bias {e.mean():+5.2f} slope {b:.3f}")
        print(f"a {a:.1f} | " + " | ".join(cells))
    # walk-forward least-squares a on 2023-24 (and 2023-25 for 2026)
    for fit_s, test_s in (((2023, 2024), 2025), ((2023, 2024, 2025), 2026)):
        x = d[d["season"].isin(fit_s)]
        best = min(np.arange(0.2, 1.21, 0.05),
                   key=lambda a: float((((x["actual"] - x["mu"] * scale(x, metric, a)) ** 2)).mean()))
        print(f"   least-squares a on {fit_s}: {best:.2f} -> test {test_s}")
