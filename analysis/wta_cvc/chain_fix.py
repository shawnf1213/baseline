"""Calibration candidates for the opponent-adjusted rate at WTA C-v-C: fitted on 2025, scored on 2026."""
import math, pickle, sys, itertools
import numpy as np
sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402
src = open("chain_score.py", encoding="utf-8").read()
exec(src.split("rows = pickle.load")[0])
rows = pickle.load(open("eval_rows.pkl", "rb"))
cvc = [x for x in rows if x["cell"] == "cvc" and x["line"] is not None and x["B"] != x["line"]]
fit = [x for x in cvc if x["day"] < "2026-01-01"]
test = [x for x in cvc if x["day"] >= "2026-01-01"]
print("C-v-C fit 2025:", len(fit), " test 2026:", len(test))
# Elo p calibration (match outcome)
pp = np.array([x["p"] for x in rows]); ww = np.array([x["won"] for x in rows], float)
lg = np.log(pp / (1 - pp)); b = np.polyfit(lg, ww, 1)
print(f"Elo p: Brier {np.mean((pp - ww) ** 2):.4f}, mean p {pp.mean():.3f} won {ww.mean():.3f}")
def mixture(p, line, base, ls=1.0):
    p = max(0.02, min(0.98, p))
    p3w, p3l = PR._scenario_p3(p, PR._PTGW_SCEN_FIT["WTA"], tour="WTA")
    pr = {"S1": p * (1 - p3w), "S2": p * p3w, "S3": (1 - p) * p3l, "S4": (1 - p) * (1 - p3l)}
    scale = max(PR._BP_SCALE_LO, min(PR._BP_SCALE_HI, base / PR._BP_BASE_POP["WTA"]))
    z = max(-PR._BP_ELASTIC_Z, min(PR._BP_ELASTIC_Z, math.log(p / (1 - p))))
    po = mm = 0.0
    for s in ("S1", "S2", "S3", "S4"):
        A, G, H, PHI = PR._BP_ELASTIC["WTA"][s]
        mu = A * ls * (scale / ls) ** G * math.exp(H * z)
        po += pr[s] * PR._count_sf(line, mu, math.sqrt(PHI * mu))
        mm += pr[s] * mu
    return po, mm
def metrics(sel, fn):
    y = np.array([x["B"] > x["line"] for x in sel], float); a = np.array([x["B"] for x in sel])
    out = [fn(x) for x in sel]
    p = np.clip(np.array([o[0] for o in out]), 1e-4, 1 - 1e-4); m = np.array([o[1] for o in out])
    bins = np.clip((p * 10).astype(int), 0, 9); e = 0.0
    for k in range(10):
        mk = bins == k
        if mk.sum(): e += mk.sum() / len(p) * abs(p[mk].mean() - y[mk].mean())
    return dict(hit=((p >= .5) == y).mean(), brier=np.mean((p - y) ** 2), ece=e, mae=np.mean(np.abs(m - a)), bias=np.mean(m - a),
                dev=np.sum((a - m) ** 2))
mref = float(np.median([x["jbase"] for x in fit]))
for x in cvc:
    x["la"] = 0.5 * (x["lr"] + x["ls"])
cands = {"live chain": lambda x, **k: mixture(x["p"], x["line"], x["base"]),
         "opp-adj": lambda x, **k: mixture(x["p"], x["line"], x["jbase"])}
# (a) level split, (b) factor, (c) spread + factor — grid fitted on 2025 by squared error of the mixture mean
grid = {}
for a in np.linspace(0, 0.2, 9):
    grid[("split", round(a, 3))] = (lambda a: (lambda x: mixture(x["p"], x["line"], x["jbase"], math.exp(a * (2 - x["la"])))))(a)
for f in np.linspace(0.96, 1.08, 13):
    grid[("factor", round(f, 3))] = (lambda f: (lambda x: mixture(x["p"], x["line"], x["jbase"] * f)))(f)
for g, f in itertools.product((1.1, 1.2, 1.3, 1.4, 1.5), (0.98, 1.0, 1.02, 1.04)):
    grid[("spread", g, f)] = (lambda g, f: (lambda x: mixture(x["p"], x["line"], f * mref * (x["jbase"] / mref) ** g)))(g, f)
best = {}
for k, fn in grid.items():
    mt = metrics(fit, fn)
    kind = k[0]
    if kind not in best or mt["dev"] < best[kind][1]["dev"]:
        best[kind] = (k, mt)
print("fitted on 2025 (least squares of the mixture mean):", {k: v[0] for k, v in best.items()})
cands.update({str(v[0]): grid[v[0]] for v in best.values()})
print(f"\n2026 C-v-C n={len(test)}")
for nm, fn in cands.items():
    mt = metrics(test, fn)
    print(f"  {nm:28} hit {mt['hit']:.3f} Brier {mt['brier']:.4f} ECE {mt['ece']:.4f} MAE {mt['mae']:.3f} bias {mt['bias']:+.3f}")
mt = metrics(fit, cands["live chain"]); mt2 = metrics(fit, cands["opp-adj"])
print(f"\n2025 C-v-C (in-sample for the fits) n={len(fit)}: live hit {mt['hit']:.3f} Brier {mt['brier']:.4f} ECE {mt['ece']:.4f} | adj hit {mt2['hit']:.3f} Brier {mt2['brier']:.4f} ECE {mt2['ece']:.4f}")
