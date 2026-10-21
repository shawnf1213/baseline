"""Refined fit for the anchored implementation.

For each pool and cell (W2, L2, W3, L3): y = a + b*x + c*x^2 + d*challenger,
x = logit(q), fitted on tour + Challenger together (the level dummy keeps the
level offset out of the slope). Then the anchor terms on the TOUR-LEVEL
population — the population the current table describes — so that
    mu(q) = table_mu + b*(x - x0) + c*(x^2 - m2)
averages to the table exactly there. Also: per-level slopes as a check.
"""
import csv
import math
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
rows = list(csv.DictReader(open(os.path.join(HERE, "margin_rows.csv"), encoding="utf8")))
ts0 = min(int(r["ts"]) for r in rows)
BURN, N_MIN = ts0 + 365 * 86400, 20
POOL = {"ATP": ("ATP", 0), "Challenger": ("ATP", 1), "WTA": ("WTA", 0), "WTA 125": ("WTA", 1)}


def logit(p):
    p = min(0.98, max(0.02, p))
    return math.log(p / (1 - p))


cells = {}
for r in rows:
    if not r["q"] or int(r["ts"]) < BURN or int(r["n_w"]) < N_MIN or int(r["n_l"]) < N_MIN:
        continue
    if r["category"] not in POOL or int(r["sets_w"]) != 2:
        continue
    pool, ch = POOL[r["category"]]
    cell = "2" if int(r["sets_l"]) == 0 else "3"
    x = logit(float(r["q"]))
    cells.setdefault((pool, "W" + cell), []).append((x, ch, int(r["games_w"])))
    cells.setdefault((pool, "L" + cell), []).append((x, ch, int(r["games_l"])))

TABLE = {"ATP": {"W2": (12.53, 0.63), "W3": (16.49, 1.70), "L3": (13.74, 2.36), "L2": (7.15, 2.31)},
         "WTA": {"W2": (12.36, 0.55), "W3": (15.88, 1.68), "L3": (12.74, 2.31), "L2": (5.99, 2.39)}}
out = {}
for (pool, k), v in sorted(cells.items()):
    X = np.array([[1.0, x, x * x, ch] for x, ch, _ in v])
    y = np.array([t[2] for t in v], dtype=float)
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    res = y - X @ beta
    s2 = res @ res / (len(y) - X.shape[1])
    cov = s2 * np.linalg.inv(X.T @ X)
    se = np.sqrt(np.diag(cov))
    # sd model: |res|*sqrt(pi/2) on x
    Xs = np.array([[1.0, x] for x, _, _ in v])
    ar = np.abs(res) * math.sqrt(math.pi / 2)
    sb, *_ = np.linalg.lstsq(Xs, ar, rcond=None)
    tour_x = np.array([x for x, ch, _ in v if ch == 0])
    x0, m2 = float(tour_x.mean()), float((tour_x ** 2).mean())
    # tour-level observed mean vs table
    tour_y = np.array([t[2] for t in v if t[1] == 0], dtype=float)
    # per-level slope check (linear only)
    sl = {}
    for ch in (0, 1):
        xx = np.array([x for x, c, _ in v if c == ch]); yy = np.array([t[2] for t in v if t[1] == ch], dtype=float)
        A = np.vstack([np.ones_like(xx), xx]).T
        bb, *_ = np.linalg.lstsq(A, yy, rcond=None)
        sl[ch] = bb[1]
    keep_c = abs(beta[2] / se[2]) > 3
    out[(pool, k)] = dict(b=beta[1], c=beta[2] if keep_c else 0.0, d_sd=sb[1], x0=x0, m2=m2)
    print(f"{pool} {k}: n={len(v)}  b={beta[1]:+.3f} (se {se[1]:.3f})  c={beta[2]:+.4f} (se {se[2]:.4f})"
          f"{' KEEP' if keep_c else ' drop'}  chall={beta[3]:+.3f} (se {se[3]:.3f})  sd slope {sb[1]:+.3f}"
          f"  | tour-level: n={len(tour_x)} x0={x0:+.3f} m2={m2:.3f} obs mean {tour_y.mean():.2f}"
          f" vs table {TABLE[pool][k][0]:.2f}  | slope tour {sl[0]:+.3f} / chall {sl[1]:+.3f}")

print("\n_SCEN_WP = {   # (b, c, sd_slope, x0, m2) per cell, anchored on the table")
for pool in ("ATP", "WTA"):
    print(f'    "{pool}": {{')
    for k in ("W2", "L2", "W3", "L3"):
        o = out[(pool, k)]
        print(f'        "{k}": ({o["b"]:.4f}, {o["c"]:.4f}, {o["d_sd"]:.4f}, {o["x0"]:.4f}, {o["m2"]:.4f}),')
    print("    },")
print("}")

# What the anchored curves give: straight-sets win margin by q, vs the flat table
print("\nanchored straight-sets-win margin W2(q) - L2(q) and three-set W3 - L3, by q:")
for pool in ("ATP", "WTA"):
    T = TABLE[pool]
    line = []
    for q in (0.2, 0.35, 0.5, 0.65, 0.8, 0.9, 0.95, 0.98):
        x = logit(q)
        def mu(k):
            o = out[(pool, k)]
            return T[k][0] + o["b"] * (x - o["x0"]) + o["c"] * (x * x - o["m2"])
        line.append(f"q{q:.2f}: {mu('W2') - mu('L2'):+.2f}/{mu('W3') - mu('L3'):+.2f}")
    print(f"  {pool}: flat {T['W2'][0] - T['L2'][0]:+.2f}/{T['W3'][0] - T['L3'][0]:+.2f} | " + "  ".join(line))
