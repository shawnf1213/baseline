"""Level program step 3 candidate — do the server's and the returner's
365-day LEVELS add to the point-level ace model? The diagnostics
(level_diag.py): a tour server against a Challenger returner hits 6.05 aces
against 5.54 projected — the returner's aces-allowed factor was earned against
Challenger servers. Same records, same shrinkage and offsets as the shipped
model (fit.py at params_final.json); only level features are added to the
rate design: L_srv, L_ret (mean level of the previous 365 days' matches,
tour 2 / chall 1 / ITF 0, from the whole results corpus) and tanh(L_srv - L_ret).
Fitted on the shipped fit set, scored on 2026 by matchup level.
usage: python level_terms.py   (from analysis/ace_points; needs ../level/winprob_records.pkl)"""
import collections
import math
import os
import pickle
import runpy
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.argv = ["shipped_table.py"]
g = runpy.run_path("shipped_table.py", run_name="__st__")
recs = pickle.load(open("records_h180.pkl", "rb"))
N = len(recs)
A, hold, line_a, wta = g["A"], g["hold"], g["line_a"], g["wta"]
fg = g["g"]                         # fit.py's own namespace, as shipped_table.py ran it
fitset = fg["fitset"]
X = fg["X"]
off_rate = fg["off_rate"]
E_SP = fg["E_SP"]
poisson_fit, pdev = fg["poisson_fit"], fg["pdev"]
r_arr = g["r_arr"]
new = g["new"]

wp = pickle.load(open(os.path.join(HERE, "..", "level", "winprob_records.pkl"), "rb"))["rec"]
lev = {}
for x in wp:
    lev[(x["ts"], x["h"])] = x["ch"]
    lev[(x["ts"], x["a"])] = x["ca"]


def lvl(c):
    n = sum(c) if c else 0
    return (2.0 * c[2] + c[1]) / n if n else np.nan


def maj(c):
    return max((2, 1, 0), key=lambda k: (c[k], k)) if c and sum(c) else -1


LS = np.array([lvl(lev.get((r["ts"], r["srv"]))) for r in recs])
LR = np.array([lvl(lev.get((r["ts"], r["ret"]))) for r in recs])
MS = np.array([maj(lev.get((r["ts"], r["srv"]))) for r in recs])
MR = np.array([maj(lev.get((r["ts"], r["ret"]))) for r in recs])
have = np.isfinite(LS) & np.isfinite(LR)
print(f"records with both levels: {have.mean():.1%}")
LSf, LRf = np.where(have, LS, 2.0), np.where(have, LR, 2.0)
XL = np.column_stack([X, LSf, LRf, np.tanh(LSf - LRf)])
b_base = poisson_fit(X, A, off_rate, fitset)
b_lvl = poisson_fit(XL, A, off_rate, fitset)
print("level coefficients (L_srv, L_ret, tanh gap):", np.round(b_lvl[-3:], 4).tolist())
m_base = np.exp(off_rate + X @ b_base) / np.maximum(1e-9, fg["SP"]) * E_SP
m_lvl = np.exp(off_rate + XL @ b_lvl) / np.maximum(1e-9, fg["SP"]) * E_SP
print(f"unweighted refit vs shipped (recency-weighted) mean aces on 2026: {np.nanmean(m_base[hold]):.3f} v {np.nanmean(new[hold]):.3f}")


def nb_sf(line, mu, r):
    """P(X > line) for a negative binomial with mean mu and size r."""
    k = int(math.floor(line))
    p = r / (r + mu)
    cdf, pmf = 0.0, p ** r
    for i in range(0, k + 1):
        if i > 0:
            pmf *= (i - 1 + r) / i * (1 - p)
        cdf += pmf
    return 1.0 - cdf


lab = np.array([f"{['itf', 'chall', 'tour'][a] if a >= 0 else '?'} v {['itf', 'chall', 'tour'][b] if b >= 0 else '?'}"
                for a, b in zip(MS, MR)])
print("\n2026: server v returner | n | aces actual / shipped / +levels | MAE | hit | Brier")
for t in ("ATP", "WTA"):
    for name in ("ALL", "tour v tour", "tour v chall", "chall v tour", "tour v itf", "chall v chall", "chall v itf",
                 "itf v chall", "itf v itf"):
        m = hold & ((wta > 0) == (t == "WTA")) & ((lab == name) if name != "ALL" else True)
        m = m & np.isfinite(line_a)
        if m.sum() < 60:
            continue
        ov = A[m] > line_a[m]
        cells = []
        for mm in (m_base, m_lvl):
            po = np.array([nb_sf(line_a[i], mm[i], r_arr[i]) for i in np.where(m)[0]])
            cells.append((mm[m].mean(), np.abs(A[m] - mm[m]).mean(), ((mm[m] > line_a[m]) == ov).mean(),
                          np.mean((po - ov) ** 2)))
        (a0, e0, h0, b0), (a1, e1, h1, b1) = cells
        print(f"  {t} {name:14} | {m.sum():6} | {A[m].mean():.2f} / {a0:.2f} / {a1:.2f} | {e0:.3f} / {e1:.3f} | "
              f"{h0:.3f} / {h1:.3f} | {b0:.4f} / {b1:.4f}")
