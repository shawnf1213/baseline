"""Calibration diagnostics: logistic recalibration (intercept, slope) of P(over), ECE bootstrap CI,
and the curve split by favourite / underdog — 2026 C-v-C, live chain v opp-adj."""
import math, pickle, sys
import numpy as np
exec(open("chain_fix.py", encoding="utf-8").read().split("mref = float")[0])
rng = np.random.default_rng(7)
def recal(p, y):
    lg = np.log(p / (1 - p)); a, b = 0.0, 1.0
    for _ in range(60):
        z = a + b * lg; q = 1 / (1 + np.exp(-z))
        g = np.array([np.sum(y - q), np.sum((y - q) * lg)])
        H = -np.array([[np.sum(q * (1 - q)), np.sum(q * (1 - q) * lg)], [np.sum(q * (1 - q) * lg), np.sum(q * (1 - q) * lg * lg)]])
        a, b = np.array([a, b]) - np.linalg.solve(H, g)
    return a, b
def ece(p, y):
    bins = np.clip((p * 10).astype(int), 0, 9); e = 0.0
    for k in range(10):
        m = bins == k
        if m.sum(): e += m.sum() / len(p) * abs(p[m].mean() - y[m].mean())
    return e
for lab, sel in (("2025", fit), ("2026", test)):
    y = np.array([x["B"] > x["line"] for x in sel], float)
    pl = np.clip(np.array([mixture(x["p"], x["line"], x["base"])[0] for x in sel]), 1e-4, 1 - 1e-4)
    pj = np.clip(np.array([mixture(x["p"], x["line"], x["jbase"])[0] for x in sel]), 1e-4, 1 - 1e-4)
    al, bl = recal(pl, y); aj, bj = recal(pj, y)
    d = []
    idx = np.arange(len(y))
    for _ in range(400):
        s = rng.choice(idx, len(idx))
        d.append(ece(pj[s], y[s]) - ece(pl[s], y[s]))
    d = np.array(d)
    print(f"{lab} n={len(y)}: recalibration live a={al:+.3f} b={bl:.3f} | opp-adj a={aj:+.3f} b={bj:.3f} | "
          f"ECE adj-live {ece(pj, y) - ece(pl, y):+.4f} (bootstrap 90% {np.percentile(d, 5):+.4f}..{np.percentile(d, 95):+.4f})")
    for nm, mask in (("favourite returner (p>0.5)", np.array([x['p'] > 0.5 for x in sel])), ("underdog returner", np.array([x['p'] <= 0.5 for x in sel]))):
        print(f"   {nm:28} n={mask.sum():4} over-rate {y[mask].mean():.3f} | live P {pl[mask].mean():.3f} Brier {np.mean((pl[mask]-y[mask])**2):.4f} | adj P {pj[mask].mean():.3f} Brier {np.mean((pj[mask]-y[mask])**2):.4f}")
