"""Big servers still run under on 2026 in both bases (ATP top 10% servers
10.29 actual v 10.06-10.15; WTA's biggest 7.24 v 6.54). Test the per-tour
calibration (operator: "the scaling calibration per tour gives more context")
with the SERVER'S STRENGTH added to the levels, refitted monthly on the
trailing 365 days like the live level calibration, on the first-serve basis:

  C2  1 + L_srv + L_ret                       (live, Entry 52 on the new basis)
  C3  C2 + log strength (server's aces per first serve in / the tour's)
  C4  C3 + max(0, log strength)               (the top end only)
usage: python strength_calib.py"""
import json
import math
import os
import pickle
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
recs = pickle.load(open(os.path.join(HERE, "records_h180.pkl"), "rb"))
SH = pickle.load(open(os.path.join(HERE, "shipped_arrays.pkl"), "rb"))
LF = pickle.load(open(os.path.join(HERE, "level_forms_out.pkl"), "rb"))
FO = pickle.load(open(os.path.join(HERE, "fit_fs_out.pkl"), "rb"))
N = len(recs)
A, SP, FSIN, ts, wta, line, hold = SH["A"], SH["SP"], SH["FSIN"], SH["ts"], SH["wta"], SH["line_a"], SH["hold"]
tour = np.where(wta > 0, "WTA", "ATP")
F0, rate_pt, rio = FO["F0"], FO["rate_pt"], FO["rio"]
r_fs = FO["r_fs"]


def lvkey(r, lv):
    return r[lv] if lv in ("surf", "io") else "All"


m1 = {}
for lv in ("All", "surf", "io"):
    m1[lv] = np.array([(r["pop1"][lvkey(r, lv)][0] / r["pop1"][lvkey(r, lv)][1]) if r["pop1"][lvkey(r, lv)][1] > 12000
                       else np.nan for r in recs])
m1["All"] = np.where(np.isfinite(m1["All"]), m1["All"], np.where(wta > 0, 0.06, 0.12))
m1["surf"] = np.where(np.isfinite(m1["surf"]), m1["surf"], m1["All"])
m1["io"] = np.where(np.isfinite(m1["io"]), m1["io"], m1["surf"])
ST = np.log(np.maximum(1e-4, rio / m1["io"]))
LS, LR = LF["LS"], LF["LR"]
LS0, LR0 = np.where(np.isfinite(LS), LS, 2.0), np.where(np.isfinite(LR), LR, 2.0)
have = np.isfinite(LS) & np.isfinite(LR) & (SP > 0) & (FSIN > 0)
one = np.ones(N)
FORMS = {"C2": np.c_[one, LS0, LR0], "C3": np.c_[one, LS0, LR0, ST], "C4": np.c_[one, LS0, LR0, ST, np.maximum(0, ST)]}
pred = {k: np.full(N, np.nan) for k in FORMS}
last = {}
WINDOW = 365 * 86400
off_all = np.log(np.maximum(rate_pt * SP, 1e-9))
for mo in sorted({datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m") for t in ts[hold]}):
    y_, mm = int(mo[:4]), int(mo[5:])
    m0 = datetime(y_, mm, 1, tzinfo=timezone.utc).timestamp()
    m1_ = datetime(y_ + (mm == 12), mm % 12 + 1, 1, tzinfo=timezone.utc).timestamp()
    for t in ("ATP", "WTA"):
        tr = (ts >= m0 - WINDOW) & (ts < m0) & have & (tour == t)
        tg = (ts >= m0) & (ts < m1_) & (tour == t)
        for k, F in FORMS.items():
            w = np.zeros(F.shape[1])
            for _ in range(60):
                mu = np.exp(off_all[tr] + F[tr] @ w)
                s = np.linalg.solve((F[tr] * mu[:, None]).T @ F[tr] + 1e-3 * np.eye(len(w)), F[tr].T @ (A[tr] - mu) - 1e-3 * w)
                w += s
                if np.abs(s).max() < 1e-10:
                    break
            last[(k, t)] = w
            pred[k][tg] = F0[tg] * np.exp(F[tg] @ w)


def nb_sf(ln, mu, r):
    k = int(math.floor(ln))
    p = r / (r + mu)
    cdf, pmf = 0.0, p ** r
    for i in range(0, k + 1):
        if i > 0:
            pmf *= (i - 1 + r) / i * (1 - p)
        cdf += pmf
    return 1.0 - cdf


H = hold & np.isfinite(line) & (A != line) & np.isfinite(pred["C4"]) & (SP > 0) & (FSIN > 0)
over = A > line
po = {}
for k in FORMS:
    arr = np.full(N, np.nan)
    for i in np.where(H)[0]:
        arr[i] = nb_sf(line[i], pred[k][i], r_fs[tour[i]])
    po[k] = arr
for t in ("ATP", "WTA"):
    m = H & (tour == t)
    qs = np.nanquantile(ST[m], [0.5, 0.75, 0.9, 0.97])
    groups = [("ALL", m), ("bottom half", m & (ST < qs[0])), ("50-75%", m & (ST >= qs[0]) & (ST < qs[1])),
              ("75-90%", m & (ST >= qs[1]) & (ST < qs[2])), ("top 10%", m & (ST >= qs[2])), ("top 3%", m & (ST >= qs[3]))]
    print(f"\n{t} by server strength (aces per first serve in vs the tour) | actual | mean C2 C3 C4 | MAE | hit | conf hit | Brier")
    for name, g in groups:
        y = over[g]
        cells = []
        for k in FORMS:
            mu = pred[k]
            e = np.abs(mu - line) / line
            c = g & (e >= 0.10)
            cells.append(f"{k} {mu[g].mean():.2f} {np.abs(A[g] - mu[g]).mean():.3f} {((mu[g] > line[g]) == y).mean():.3f} "
                         f"{((mu[c] > line[c]) == over[c]).mean():.3f} {np.mean((po[k][g] - y) ** 2):.4f}")
        print(f"  {name:11} n={g.sum():5} actual {A[g].mean():.2f} | " + " | ".join(cells))
print("\nlatest monthly fits:", {f"{k}|{t}": np.round(w, 4).tolist() for (k, t), w in last.items()})
pickle.dump({"pred": pred, "ST": ST}, open(os.path.join(HERE, "strength_calib_out.pkl"), "wb"))
