"""One check: fit the coefficients with recent records weighted more (half-life
180 days on record age), against the unweighted fit; FS mean bias by bucket."""
import runpy, sys
import numpy as np
sys.argv = ["fit.py", "records_h180.pkl"]
g = runpy.run_path("fit.py", run_name="__fit__")
np_, poisson_fit, X, A, off_rate, fitset, ts, hold = (g[k] for k in ("np", "poisson_fit", "X", "A", "off_rate", "fitset", "ts", "hold"))
E_SP, rio, top10, bucket, wta = g["E_SP"], g["rio_new"], g["top10"], g["bucket"], g["wta"]
surf4 = g["surf4"]
T_END = g["T_HOLD0"]
w = np.exp(-np.log(2) / (180 * 86400.0) * np.maximum(0, T_END - ts))


def wfit(Xm, y, off, mask, wt, iters=40):
    Xm_, y_, o_, w_ = Xm[mask], y[mask], off[mask], wt[mask]
    b = np.zeros(Xm.shape[1]); b[0] = np.log(y_.sum() / np.exp(o_).sum())
    for _ in range(iters):
        mu = np.exp(o_ + Xm_ @ b)
        Hm = (Xm_.T * (mu * w_)) @ Xm_ + 1e-6 * np.eye(len(b))
        step = np.linalg.solve(Hm, Xm_.T @ (w_ * (y_ - mu)))
        b += step
        if np.max(np.abs(step)) < 1e-8:
            break
    return b


b_w = wfit(X, A, off_rate, fitset, w)
full_w = rio * np.exp(X @ b_w) * E_SP
full_u = g["new_full"]
cur = g["cur_full"]
for lab, m in (("ALL", hold), ("top 25%", hold & (bucket == "top 25%")), ("top 10%", top10),
               ("indoor hard top 10%", top10 & (surf4 == "indoor hard")),
               ("indoor hard", hold & (surf4 == "indoor hard")), ("clay", hold & (surf4 == "clay")),
               ("outdoor hard", hold & (surf4 == "outdoor hard"))):
    print(f"{lab:22} n {m.sum():5} | actual {A[m].mean():.3f} | cur {cur[m].mean():.3f} | new {full_u[m].mean():.3f} "
          f"| new recency-weighted {full_w[m].mean():.3f} | MAE cur {np.abs(A[m]-cur[m]).mean():.3f} "
          f"new {np.abs(A[m]-full_u[m]).mean():.3f} weighted {np.abs(A[m]-full_w[m]).mean():.3f}")
print("weighted beta", np.round(b_w, 3))
