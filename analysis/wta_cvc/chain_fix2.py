"""Is the opp-adj's OVER-side under-confidence the corpus Elo's flatness? Calibrate the Elo
(logistic slope fitted on 2025 match outcomes), then rescore 2026 C-v-C."""
import math, pickle, sys
import numpy as np
exec(open("chain_fix.py", encoding="utf-8").read().split("mref = float")[0])
fit_all = [x for x in rows if x["day"] < "2026-01-01"]
lg = np.array([math.log(x["p"] / (1 - x["p"])) for x in fit_all]); w = np.array([x["won"] for x in fit_all], float)
k = 1.0
for _ in range(50):                       # Newton on the logistic slope (no intercept: symmetric)
    pr = 1 / (1 + np.exp(-k * lg))
    g = np.sum((w - pr) * lg); h = -np.sum(pr * (1 - pr) * lg * lg)
    k -= g / h
print(f"Elo logistic slope on 2025 outcomes: {k:.3f} (>1 = the Elo is too flat)")
def pc(p):
    z = k * math.log(p / (1 - p)); return 1 / (1 + math.exp(-z))
for x in rows:
    x["pc"] = pc(x["p"])
tw = np.array([x["won"] for x in rows if x["day"] >= "2026-01-01"], float)
tp = np.array([x["p"] for x in rows if x["day"] >= "2026-01-01"]); tc = np.array([x["pc"] for x in rows if x["day"] >= "2026-01-01"])
print(f"2026 match Brier: Elo {np.mean((tp - tw) ** 2):.4f} -> calibrated {np.mean((tc - tw) ** 2):.4f}")
for nm, fn in (("live chain", lambda x: mixture(x["pc"], x["line"], x["base"])),
               ("opp-adj", lambda x: mixture(x["pc"], x["line"], x["jbase"])),
               ("opp-adj x1.03", lambda x: mixture(x["pc"], x["line"], x["jbase"] * 1.03))):
    for lab, sel in (("2026", test), ("2025", fit)):
        mt = metrics(sel, fn)
        print(f"  calibrated p | {nm:14} {lab} hit {mt['hit']:.3f} Brier {mt['brier']:.4f} ECE {mt['ece']:.4f} MAE {mt['mae']:.3f} bias {mt['bias']:+.3f}")
