"""Fit each scenario's games as a function of the WINNER's pre-match win
probability q, on the Elo-replay rows (margin_replay.py -> margin_rows.csv).

Cells (best of three): straight sets (2-0) and three sets (2-1), winner games
and loser games, per pool (ATP = ATP + Challenger, WTA = WTA + WTA 125).
Model: mean = a + b*logit(q); sd = c + d*logit(q) (from absolute residuals).
Prints the binned check, the level check and the constants to paste.
"""
import csv
import math
import os
import statistics as st
import sys

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
rows = list(csv.DictReader(open(os.path.join(HERE, "margin_rows.csv"), encoding="utf8")))
print("rows:", len(rows))
ts0 = min(int(r["ts"]) for r in rows)
BURN = ts0 + 365 * 86400          # first year of the replay: ratings still forming
N_MIN = 20
POOL = {"ATP": "ATP", "Challenger": "ATP", "WTA": "WTA", "WTA 125": "WTA"}


def logit(p):
    p = min(0.98, max(0.02, p))
    return math.log(p / (1 - p))


def ols(xs, ys):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    b = sxy / sxx if sxx else 0.0
    a = my - b * mx
    res = [y - (a + b * x) for x, y in zip(xs, ys)]
    s2 = sum(e * e for e in res) / max(1, n - 2)
    se_b = math.sqrt(s2 / sxx) if sxx else float("nan")
    return a, b, se_b, res, mx


data = {}
for r in rows:
    if not r["q"] or int(r["ts"]) < BURN:
        continue
    if int(r["n_w"]) < N_MIN or int(r["n_l"]) < N_MIN:
        continue
    pool = POOL.get(r["category"])
    sw, sl = int(r["sets_w"]), int(r["sets_l"])
    if not pool or sw != 2:
        continue
    cell = "2" if sl == 0 else "3"
    data.setdefault((pool, cell), []).append(
        (float(r["q"]), int(r["games_w"]), int(r["games_l"]), r["category"]))

FIT = {}
BINS = [(0.0, 0.3), (0.3, 0.4), (0.4, 0.5), (0.5, 0.6), (0.6, 0.7), (0.7, 0.8),
        (0.8, 0.9), (0.9, 0.95), (0.95, 1.01)]
for pool in ("ATP", "WTA"):
    for cell in ("2", "3"):
        v = data.get((pool, cell)) or []
        if not v:
            continue
        xs = [logit(q) for q, _, _, _ in v]
        out = {}
        for side, idx in (("W", 1), ("L", 2)):
            ys = [t[idx] for t in v]
            a, b, se_b, res, mx = ols(xs, ys)
            # sd as a linear function of logit q, from |residual| * sqrt(pi/2)
            ar = [abs(e) * math.sqrt(math.pi / 2) for e in res]
            c, d, _, _, _ = ols(xs, ar)
            # quadratic check
            xq = [x * x for x in xs]
            a2, b2, se2, _, _ = ols(xq, res)
            out[side] = dict(a=a, b=b, se_b=se_b, c=c, d=d, mean=sum(ys) / len(ys), mx=mx,
                             quad=b2, quad_se=se2)
        FIT[(pool, cell)] = out
        print(f"\n== {pool} {'straight sets (2-0)' if cell == '2' else 'three sets (2-1)'}  n={len(v)}"
              f"  mean q {st.mean(q for q, _, _, _ in v):.3f}")
        for side in ("W", "L"):
            f = out[side]
            print(f"   {side}: mean {f['mean']:.2f} = {f['a']:.3f} + {f['b']:+.3f}*logit(q)"
                  f"  (se {f['se_b']:.3f})  sd = {f['c']:.3f} {f['d']:+.3f}*logit(q)"
                  f"  quad resid slope {f['quad']:+.3f} (se {f['quad_se']:.3f})")
        print("   q band       n    W obs/fit      L obs/fit      margin obs/fit   L sd obs/fit")
        for lo, hi in BINS:
            b = [t for t in v if lo <= t[0] < hi]
            if len(b) < 30:
                continue
            xm = st.mean(logit(t[0]) for t in b)
            wo, lo_ = st.mean(t[1] for t in b), st.mean(t[2] for t in b)
            wf = out["W"]["a"] + out["W"]["b"] * xm
            lf = out["L"]["a"] + out["L"]["b"] * xm
            lsd = st.pstdev([t[2] for t in b])
            lsdf = out["L"]["c"] + out["L"]["d"] * xm
            print(f"   {lo:.2f}-{min(hi, 1):.2f}  {len(b):5d}   {wo:5.2f}/{wf:5.2f}    {lo_:5.2f}/{lf:5.2f}"
                  f"     {wo - lo_:+5.2f}/{wf - lf:+5.2f}      {lsd:4.2f}/{lsdf:4.2f}")
        # level check: residual of L by category at the fitted q
        for cat in sorted({t[3] for t in v}):
            b = [t for t in v if t[3] == cat]
            res = [t[2] - (out["L"]["a"] + out["L"]["b"] * logit(t[0])) for t in b]
            print(f"   level {cat:10s} n={len(b):5d}  loser-games residual {st.mean(res):+.3f}")

print("\n\nPROPOSED (mean a, b on logit(q); sd c, d on logit(q)):")
for (pool, cell), out in sorted(FIT.items()):
    for side in ("W", "L"):
        f = out[side]
        print(f'  ("{pool}", "{side}{cell}"): ({f["a"]:.3f}, {f["b"]:.3f}, {f["c"]:.3f}, {f["d"]:.3f}),')
