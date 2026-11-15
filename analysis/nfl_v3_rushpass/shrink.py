"""How hard should a player's own efficiency be shrunk? Offline on the v3
replay rows: rebuild yards per carry (rushing) and yards per target (receiving)
from the player's OBSERVED recency-weighted rate and its effective count with a
different k, keep everything else as v3 priced it, and read the projection error
and the calibration slope per season. Chosen on 2023-24, read on 2025-26.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _env  # noqa: E402,F401
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from nfl import model2 as m2  # noqa: E402
from diag import ols  # noqa: E402


def load():
    fr = []
    for s in (2023, 2024, 2025, 2026):
        p = os.path.join(_env.OUT, f"h3_{s}.csv")
        if os.path.exists(p):
            fr.append(pd.read_csv(p))
    return pd.concat(fr, ignore_index=True)


def rebuild(d, rate, k, prior_col=None):
    pr = d[prior_col] if prior_col else d["pos"].map(lambda p: m2.RATE_PRIOR.get(p, m2.RATE_PRIOR["WR"])[rate])
    o, n = d[f"obs_{rate}"].fillna(0.0), d[f"n_{rate}"].fillna(0.0)
    return (o * n + pr * k) / (n + k)


def main():
    df = load()
    # sanity: the stored shrunk rate is (obs*n + prior*k)/(n+k) with v3's k
    r = df[df["prop"] == "rush_yards"].copy()
    chk = rebuild(r, "ypc", m2.K_RATE["ypc"])
    print("ypc rebuild max abs diff:", float(np.nanmax(np.abs(chk - r["ypc"]))))
    rv = df[df["prop"] == "receiving_yards"].copy()
    chk = rebuild(rv, "ypt", m2.K_RATE["ypt"])
    print("ypt rebuild max abs diff:", float(np.nanmax(np.abs(chk - rv["ypt"]))))

    print("\nRUSH YARDS: k for yards per carry (v3 k=40)")
    for grp, sel in (("RB", r["pos"] == "RB"), ("QB", r["pos"] == "QB"), ("ALL", r["pos"].notna())):
        d = r[sel]
        print(f"-- {grp}")
        for k in (40, 80, 120, 160, 200, 300, 400, 600):
            ypc = rebuild(d, "ypc", k)
            mu = d["carries"] * ypc * d["of_ypc"]
            line = []
            for s in (2023, 2024, 2025, 2026):
                m = d["season"] == s
                if m.sum() < 30:
                    continue
                e = d.loc[m, "actual"] - mu[m]
                b, se, _ = ols(mu[m], d.loc[m, "actual"])
                line.append(f"{s}: MAE {e.abs().mean():6.2f} RMSE {np.sqrt((e ** 2).mean()):6.2f} "
                            f"bias {e.mean():+5.2f} slope {b:.2f}")
            print(f"k {k:4d} | " + " | ".join(line))

    print("\nRECEIVING YARDS: k for yards per target (v3 k=25)")
    for k in (25, 50, 75, 100, 150, 200):
        ypt = rebuild(rv, "ypt", k)
        mu = rv["targets"] * ypt * rv["of_ypa"]
        line = []
        for s in (2023, 2024, 2025, 2026):
            m = rv["season"] == s
            if m.sum() < 30:
                continue
            e = rv.loc[m, "actual"] - mu[m]
            b, se, _ = ols(mu[m], rv.loc[m, "actual"])
            line.append(f"{s}: MAE {e.abs().mean():6.2f} RMSE {np.sqrt((e ** 2).mean()):6.2f} "
                        f"bias {e.mean():+5.2f} slope {b:.2f}")
        print(f"k {k:4d} | " + " | ".join(line))

    # league yards per carry by season (backs), to see whether the fixed prior is stale
    print("\nleague RB yards per carry in these rows, by season:")
    for s in (2023, 2024, 2025, 2026):
        d = r[(r["season"] == s) & (r["pos"] == "RB")]
        if len(d):
            print(s, round(d["a_rush_yds"].sum() / d["a_car"].sum(), 3), "QB:",
                  round(r[(r["season"] == s) & (r["pos"] == "QB")]["a_rush_yds"].sum()
                        / max(1, r[(r["season"] == s) & (r["pos"] == "QB")]["a_car"].sum()), 3))


if __name__ == "__main__":
    main()
