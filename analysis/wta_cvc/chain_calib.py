"""Calibration curves (P(over) bins v realised) and monthly stability, live chain v opp-adj."""
import math, pickle, sys
import numpy as np
sys.path.insert(0, r"E:\baseline\backend")
src = open("chain_score.py", encoding="utf-8").read()
exec(src.split("rows = pickle.load")[0])
rows = pickle.load(open("eval_rows.pkl", "rb"))
test = [x for x in rows if x["day"] >= "2026-01-01" and x["line"] is not None and x["B"] != x["line"]]
for x in test:
    x["pl"], x["ml"] = elastic(x["p"], x["line"], x["base"])
    x["pj"], x["mj"] = elastic(x["p"], x["line"], x["jbase"])
    x["la"] = 0.5 * ((x["lr"] if x["lr"] is not None else 2.0) + (x["ls"] if x["ls"] is not None else 2.0))
def ece(sel, key):
    y = np.array([x["B"] > x["line"] for x in sel], float); p = np.array([x[key] for x in sel])
    bins = np.clip((p * 10).astype(int), 0, 9); e = 0.0; out = []
    for b in range(10):
        m = bins == b
        if m.sum() >= 30:
            out.append(f"{b/10:.1f}:{p[m].mean():.2f}/{y[m].mean():.2f}(n{m.sum()})")
        if m.sum():
            e += m.sum() / len(p) * abs(p[m].mean() - y[m].mean())
    return e, out
def rep(sel, label):
    y = np.array([x["B"] > x["line"] for x in sel], float)
    for key, mk, nm in (("pl", "ml", "live chain"), ("pj", "mj", "opp-adj")):
        p = np.array([x[key] for x in sel]); m = np.array([x[mk] for x in sel]); a = np.array([x["B"] for x in sel])
        e, out = ece(sel, key)
        print(f"{label:30} {nm:10} n={len(sel):5} hit {((p >= .5) == y).mean():.3f} Brier {np.mean((p - y) ** 2):.4f} ECE {e:.4f} MAE {np.mean(np.abs(m - a)):.3f}")
    print("      live :", " ".join(ece(sel, "pl")[1]))
    print("      adj  :", " ".join(ece(sel, "pj")[1]))
rep([x for x in test if x["cell"] == "cvc"], "C-v-C 2026")
rep([x for x in test if x["cell"] == "mix" and x["cat"] == "WTA 125"], "mixed at WTA 125 events")
rep([x for x in test if x["cell"] == "mix" and x["la"] < 1.5], "mixed, mean level < 1.5")
rep([x for x in test if x["cell"] == "mix" and x["la"] >= 1.5], "mixed, mean level >= 1.5")
print("\nmonthly, C-v-C: hit live / adj | Brier live / adj")
for ym in sorted({x["day"][:7] for x in test}):
    sel = [x for x in test if x["cell"] == "cvc" and x["day"][:7] == ym]
    if len(sel) < 50: continue
    y = np.array([x["B"] > x["line"] for x in sel], float)
    pl = np.array([x["pl"] for x in sel]); pj = np.array([x["pj"] for x in sel])
    print(f"  {ym} n={len(sel):4}  hit {((pl >= .5) == y).mean():.3f} / {((pj >= .5) == y).mean():.3f}  Brier {np.mean((pl - y) ** 2):.4f} / {np.mean((pj - y) ** 2):.4f}")
