"""A win-scenario factor for C-v-C (S1/S2 means x w), fitted on 2025, scored on 2026."""
import math, pickle, sys
import numpy as np
exec(open("chain_fix3.py", encoding="utf-8").read().split("for lab, sel in")[0])
def mixture_w(p, line, base, wf):
    p = max(0.02, min(0.98, p))
    p3w, p3l = PR._scenario_p3(p, PR._PTGW_SCEN_FIT["WTA"], tour="WTA")
    pr = {"S1": p * (1 - p3w), "S2": p * p3w, "S3": (1 - p) * p3l, "S4": (1 - p) * (1 - p3l)}
    scale = max(PR._BP_SCALE_LO, min(PR._BP_SCALE_HI, base / PR._BP_BASE_POP["WTA"]))
    z = max(-PR._BP_ELASTIC_Z, min(PR._BP_ELASTIC_Z, math.log(p / (1 - p))))
    po = mm = 0.0
    for s in ("S1", "S2", "S3", "S4"):
        A, G, H, PHI = PR._BP_ELASTIC["WTA"][s]
        mu = A * scale ** G * math.exp(H * z) * (wf if s in ("S1", "S2") else 1.0)
        po += pr[s] * PR._count_sf(line, mu, math.sqrt(PHI * mu))
        mm += pr[s] * mu
    return po, mm
best = None
for wf in np.linspace(0.96, 1.12, 17):
    m = metrics(fit, lambda x: mixture_w(x["p"], x["line"], x["jbase"], wf))
    if best is None or m["dev"] < best[1]["dev"]:
        best = (wf, m)
wf = best[0]
print(f"win-scenario factor fitted on 2025 C-v-C: {wf:.2f}")
for lab, sel in (("2025", fit), ("2026", test)):
    y = np.array([x["B"] > x["line"] for x in sel], float)
    for nm, fn in (("live chain", lambda x: mixture(x["p"], x["line"], x["base"])),
                   ("opp-adj", lambda x: mixture(x["p"], x["line"], x["jbase"])),
                   (f"opp-adj, wins x{wf:.2f}", lambda x: mixture_w(x["p"], x["line"], x["jbase"], wf))):
        out = [fn(x) for x in sel]
        p = np.clip(np.array([o[0] for o in out]), 1e-4, 1 - 1e-4)
        a, b = recal(p, y)
        fav = np.array([x["p"] > 0.5 for x in sel])
        mt = metrics(sel, fn)
        print(f"  {lab} {nm:20} hit {mt['hit']:.3f} Brier {mt['brier']:.4f} ECE {mt['ece']:.4f} MAE {mt['mae']:.3f} | recal a {a:+.3f} b {b:.3f} "
              f"| fav P {p[fav].mean():.3f} v {y[fav].mean():.3f}  dog P {p[~fav].mean():.3f} v {y[~fav].mean():.3f}")
