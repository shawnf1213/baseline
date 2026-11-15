"""Does the within-team share normalisation over-give vacated opportunities to
the men already taking the most? Carries (backs) and targets (pass-catchers):
actual / projected by the normalisation factor each man received and by his
share; and the QB attempts among projected starters."""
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
r = df[(df["prop"] == "rush_yards") & (df["pos"] == "RB")].copy()
r["raw_cs"] = r["cs"] / r["norm_cs"]
print("BACKS: carries actual/projected by the normalisation factor")
for lo, hi in ((0, 0.9), (0.9, 1.0), (1.0, 1.1), (1.1, 1.25), (1.25, 1.5), (1.5, 9)):
    x = r[(r["norm_cs"] >= lo) & (r["norm_cs"] < hi)]
    if len(x) < 20:
        continue
    print(f" f {lo:.2f}-{hi:.2f}: n {len(x):5d} | proj {x['carries'].mean():5.1f} act {x['a_car'].mean():5.1f} "
          f"ratio {x['a_car'].sum() / x['carries'].sum():.3f} | trail4 {x['trail_car'].mean():5.1f} | "
          f"raw share {x['raw_cs'].mean():.3f} -> {x['cs'].mean():.3f}")
print("BACKS with f>1.1, by raw share:")
x0 = r[r["norm_cs"] > 1.1]
for lo, hi in ((0, 0.25), (0.25, 0.45), (0.45, 0.6), (0.6, 1.1)):
    x = x0[(x0["raw_cs"] >= lo) & (x0["raw_cs"] < hi)]
    if len(x) < 15:
        continue
    print(f"  raw {lo:.2f}-{hi:.2f}: n {len(x):4d} proj {x['carries'].mean():5.1f} act {x['a_car'].mean():5.1f} "
          f"ratio {x['a_car'].sum() / x['carries'].sum():.3f}; implied share actual/raw-share-proj "
          f"{x['a_car'].sum() / (x['carries'] / x['norm_cs']).sum():.3f}")
# what fraction of the boost materialises? actual = raw_proj * (1 + a (f-1))
x = r[(r["norm_cs"] > 1.02)]
raw_proj = x["carries"] / x["norm_cs"]
a = ((x["a_car"] - raw_proj) * (raw_proj * (x["norm_cs"] - 1))).sum() / ((raw_proj * (x["norm_cs"] - 1)) ** 2).sum()
print(f"share of the normalisation boost that materialises (f>1.02, n {len(x)}): a = {a:.3f}")
for s in (2023, 2024, 2025, 2026):
    xs = x[x["season"] == s]
    rp = xs["carries"] / xs["norm_cs"]
    a_s = ((xs["a_car"] - rp) * (rp * (xs["norm_cs"] - 1))).sum() / ((rp * (xs["norm_cs"] - 1)) ** 2).sum()
    print(f"   {s}: n {len(xs)} a = {a_s:.3f}")

t = df[(df["prop"] == "receiving_yards")].copy()
print("\nPASS-CATCHERS: targets actual/projected by the normalisation factor")
for lo, hi in ((0, 0.95), (0.95, 1.05), (1.05, 1.15), (1.15, 1.3), (1.3, 9)):
    x = t[(t["norm_ts"] >= lo) & (t["norm_ts"] < hi)]
    if len(x) < 20:
        continue
    print(f" f {lo:.2f}-{hi:.2f}: n {len(x):5d} | proj {x['targets'].mean():5.2f} act {x['a_tgt'].mean():5.2f} "
          f"ratio {x['a_tgt'].sum() / x['targets'].sum():.3f} | trail4 {x['trail_tgt'].mean():5.2f}")
x = t[(t["norm_ts"] > 1.02)]
raw_proj = x["targets"] / x["norm_ts"]
a = ((x["a_tgt"] - raw_proj) * (raw_proj * (x["norm_ts"] - 1))).sum() / ((raw_proj * (x["norm_ts"] - 1)) ** 2).sum()
print(f"share of the target boost that materialises (f>1.02, n {len(x)}): a = {a:.3f}")

q = df[(df["prop"] == "pass_yards")].copy()
print("\nQUARTERBACKS: attempts")
for lab, x in (("all", q), ("proj att>=25 (starters)", q[q["pass_attempts"] >= 25]),
               ("starters who played most of it (att>=15)", q[(q["pass_attempts"] >= 25) & (q["a_att"] >= 15)])):
    b, se, n = ols(x["pass_attempts"], x["a_att"])
    b2, se2, _ = ols(x["mu"], x["actual"])
    print(f" {lab}: n {n} att slope {b:.3f}±{se:.3f} bias {np.mean(x['a_att'] - x['pass_attempts']):+.2f} | "
          f"yards slope {b2:.3f}±{se2:.3f} bias {np.mean(x['actual'] - x['mu']):+.1f} MAE {np.mean(np.abs(x['actual'] - x['mu'])):.1f}")
x = q[q["pass_attempts"] >= 25]
print(" starters: share of games under 15 attempts:", round(float((x["a_att"] < 15).mean()), 3),
      " mean ratio when >=15:", round(float((x[x["a_att"] >= 15]["actual"] / x[x["a_att"] >= 15]["mu"]).mean()), 3))
