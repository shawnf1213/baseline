"""Freeze the shipped parameters: the H=180 fit with recency-weighted
coefficients (record half-life 180 days), everything else as fitted."""
import json, runpy, sys
import numpy as np
sys.argv = ["fit.py", "records_h180.pkl"]
g = runpy.run_path("fit.py", run_name="__fit__")
rc = runpy.run_path("recency_check.py", run_name="__rc__") if False else None
np_ = np
X, A, off_rate, fitset, ts, T_END = g["X"], g["A"], g["off_rate"], g["fitset"], g["ts"], g["T_HOLD0"]
w = np.exp(-np.log(2) / (180 * 86400.0) * np.maximum(0, T_END - ts))
Xm, y, o, ww = X[fitset], A[fitset], off_rate[fitset], w[fitset]
b = np.zeros(X.shape[1]); b[0] = np.log(y.sum() / np.exp(o).sum())
for _ in range(60):
    mu = np.exp(o + Xm @ b)
    step = np.linalg.solve((Xm.T * (mu * ww)) @ Xm + 1e-6 * np.eye(len(b)), Xm.T @ (ww * (y - mu)))
    b += step
    if np.max(np.abs(step)) < 1e-10:
        break
p = json.load(open("params_records_h180.json"))
p["beta_unweighted"] = p["beta"]
p["beta"] = b.tolist()
p["beta_fit"] = "Poisson, recency-weighted (record half-life 180 days), train+valid 2024-07..2025-12"
full_w = g["rio_new"] * np.exp(X @ b) * g["E_SP"]
wta = g["wta"]
def nb_r(mask):
    num = np.sum(full_w[mask] ** 2); den = np.sum((A[mask] - full_w[mask]) ** 2 - full_w[mask])
    return float(num / den)
p["r_ace"] = {"ATP": nb_r(fitset & (wta == 0)), "WTA": nb_r(fitset & (wta == 1))}
p.pop("table", None)
json.dump(p, open("params_final.json", "w"), indent=1)
print(json.dumps(p, indent=1))
