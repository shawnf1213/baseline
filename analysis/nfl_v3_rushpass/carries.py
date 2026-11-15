"""Where do v3's carries go wrong? Projected carries against actual, by band,
season, spread and share; the team's carries against the backs' share."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _env  # noqa: E402,F401
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

df = pd.concat([pd.read_csv(os.path.join(_env.OUT, f"h3_{s}.csv")) for s in (2023, 2024, 2025, 2026)],
               ignore_index=True)
r = df[(df["prop"] == "rush_yards") & (df["pos"] == "RB")].copy()
r["car_ratio"] = r["a_car"] / r["carries"]
r["ypc_ratio"] = (r["a_rush_yds"] / r["a_car"].where(r["a_car"] > 0)) / (r["ypc"] * r["of_ypc"])
print("RB rush rows", len(r))
for lo, hi in ((6, 10), (10, 14), (14, 18), (18, 22), (22, 40)):
    x = r[(r["carries"] >= lo) & (r["carries"] < hi)]
    print(f"proj carries {lo}-{hi}: n {len(x):5d} proj {x['carries'].mean():5.1f} act {x['a_car'].mean():5.1f} "
          f"ratio(mean) {x['a_car'].sum() / x['carries'].sum():.3f} | share {x['cs'].mean():.3f} | "
          f"team car proj {x['tv_car'].mean():.1f} | ypc ratio {np.nanmean(x['ypc_ratio']):.3f} | "
          f"yds ratio {x['actual'].sum() / x['mu'].sum():.3f}")
print()
for s in (2023, 2024, 2025, 2026):
    x = r[(r["season"] == s) & (r["carries"] >= 16)]
    print(f"{s} proj>=16: n {len(x)} carries ratio {x['a_car'].sum() / x['carries'].sum():.3f} "
          f"yds ratio {x['actual'].sum() / x['mu'].sum():.3f}")
print()
# the share: projected share vs actual share of TEAM carries
cur_team = df.groupby(["season", "week", "team"])  # noqa: F841
r["act_share"] = r["a_car"] / (r["carries"] / r["cs"]).where(r["cs"] > 0)
for lo, hi in ((0.0, 0.3), (0.3, 0.45), (0.45, 0.6), (0.6, 0.75), (0.75, 1.01)):
    x = r[(r["cs"] >= lo) & (r["cs"] < hi)]
    print(f"proj share {lo:.2f}-{hi:.2f}: n {len(x):5d} proj carries {x['carries'].mean():5.1f} act {x['a_car'].mean():5.1f} "
          f"ratio {x['a_car'].sum() / x['carries'].sum():.3f}")
print()
# by spread (team side; negative = favoured)
for lo, hi in ((-30, -7), (-7, -3), (-3, 3), (3, 7), (7, 30)):
    x = r[(r["spread"] >= lo) & (r["spread"] < hi) & (r["carries"] >= 12)]
    print(f"spread [{lo},{hi}) proj>=12: n {len(x):4d} carries ratio {x['a_car'].sum() / x['carries'].sum():.3f} "
          f"yds ratio {x['actual'].sum() / x['mu'].sum():.3f}")
print()
# the share's history: n (effective games) — thin shares?
for lo, hi in ((0, 3), (3, 6), (6, 10), (10, 99)):
    x = r[(r["games_current"] >= lo) & (r["games_current"] < hi) & (r["carries"] >= 12)]
    if len(x):
        print(f"games this season {lo}-{hi} proj>=12: n {len(x):4d} carries ratio {x['a_car'].sum() / x['carries'].sum():.3f}")
print()
# the trailing carries (last four games) against the projection for the heavy band
x = r[r["carries"] >= 18]
print("proj>=18: trailing-4 carries mean", round(x["trail_vol"].mean(), 1), "proj", round(x["carries"].mean(), 1),
      "actual", round(x["a_car"].mean(), 1))
x = r[(r["carries"] >= 14)]
b = np.polyfit(x["carries"], x["a_car"], 1)
print("proj>=14 OLS actual carries = %.2f + %.3f * proj" % (b[1], b[0]))
b = np.polyfit(r["carries"], r["a_car"], 1)
print("all RB OLS actual carries = %.2f + %.3f * proj" % (b[1], b[0]))
b = np.polyfit(r["trail_vol"], r["a_car"], 1)
print("all RB OLS actual carries = %.2f + %.3f * trailing4" % (b[1], b[0]))
