"""Refinements on top of the opponent-adjusted rate at WTA Challenger v Challenger, fitted
on 2025-07..12 and scored out of sample on 2026: (a) a fixed mixture factor, (b) the
elastic mixture's level split (mu_s = A_s ls (scale/ls)^G_s, ls = exp(a (2 - L)))."""
import math, pickle, sys
import numpy as np
sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402
src = open("chain_score.py", encoding="utf-8").read()
exec(src.split("rows = pickle.load")[0])          # imports + elastic()
rows = pickle.load(open("eval_rows.pkl", "rb"))
cvc = [x for x in rows if x["cell"] == "cvc"]

def elastic_ls(p, line, base, ls):
    p = max(0.02, min(0.98, p))
    p3w, p3l = PR._scenario_p3(p, PR._PTGW_SCEN_FIT["WTA"], tour="WTA")
    pr = {"S1": p * (1 - p3w), "S2": p * p3w, "S3": (1 - p) * p3l, "S4": (1 - p) * (1 - p3l)}
    scale = max(PR._BP_SCALE_LO, min(PR._BP_SCALE_HI, base / PR._BP_BASE_POP["WTA"]))
    z = max(-PR._BP_ELASTIC_Z, min(PR._BP_ELASTIC_Z, math.log(p / (1 - p))))
    po = mm = 0.0
    for s in ("S1", "S2", "S3", "S4"):
        A, G, H, PHI = PR._BP_ELASTIC["WTA"][s]
        mu = A * ls * (scale / ls) ** G * math.exp(H * z)
        if line is not None:
            po += pr[s] * PR._count_sf(line, mu, math.sqrt(PHI * mu))
        mm += pr[s] * mu
    return po, mm

fit = [x for x in cvc if "2025-07-01" <= x["day"] < "2026-01-01"]
test = [x for x in cvc if x["day"] >= "2026-01-01" and x["line"] is not None and x["B"] != x["line"]]
for x in fit + test:
    x["la"] = 0.5 * (x["lr"] + x["ls"])
    x["mmj"] = elastic(x["p"], None, x["jbase"])[1]
f = sum(x["B"] for x in fit) / sum(x["mmj"] for x in fit)
print(f"fit 2025-07..12: C-v-C n={len(fit)}  actual/mixture {f:.3f}")
best = None
for a in np.linspace(0.0, 0.3, 13):
    mm = [elastic_ls(x["p"], None, x["jbase"], math.exp(a * (2 - x["la"])))[1] for x in fit]
    dev = sum((x["B"] - m) ** 2 for x, m in zip(fit, mm))
    if best is None or dev < best[0]:
        best = (dev, a)
a = best[1]
print(f"level split a fitted {a:.3f} (ls at L=1: {math.exp(a):.3f})")
y = np.array([x["B"] > x["line"] for x in test], float); act = np.array([x["B"] for x in test])
def sc(name, pairs):
    po = np.clip(np.array([p for p, _ in pairs]), 1e-4, 1 - 1e-4); mm = np.array([m for _, m in pairs])
    print(f"  {name:28} P {po.mean():.3f} hit {((po >= .5) == y).mean():.3f} Brier {np.mean((po - y) ** 2):.4f} bias {np.mean(mm - act):+.3f} MAE {np.mean(np.abs(mm - act)):.3f}")
print(f"2026 C-v-C n={len(test)} over-rate {y.mean():.3f}")
sc("live chain", [elastic(x["p"], x["line"], x["base"]) for x in test])
sc("opp-adj", [elastic(x["p"], x["line"], x["jbase"]) for x in test])
sc(f"opp-adj x {f:.3f} (fixed)", [elastic(x["p"], x["line"], x["jbase"] * f) for x in test])
sc(f"opp-adj + level split a={a:.2f}", [elastic_ls(x["p"], x["line"], x["jbase"], math.exp(a * (2 - x["la"]))) for x in test])
