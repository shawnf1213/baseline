"""Aces by level, second pass (operator 2026-10-22: "keep fixing aces by level").

The first pass (level_terms.py) put L_srv, L_ret and tanh(L_srv - L_ret)
into the rate fit on 2024-07..2025-12: it fixed tour server v Challenger
returner but overshot the reverse cells, and overall hit fell. The holdout's
actual/projected ratios read as an ADDITIVE drift instead — tour servers run
~5-6% high against every returner level, each step down in the returner's
level adds ~3-4%, no pure gap effect — and the Elo work showed level drift
SHRINKS as the corpus matures, so a fixed early fit overshoots.

So: a level CORRECTION on top of the shipped model (its frozen coefficients,
params_final.json), refitted month by month on the trailing 365 days (what a
daily production refit would do): aces ~ Poisson(rate_shipped x service
points x exp(gamma . F)), per tour, actual service points as the exposure (so
the correction is a rate multiplier and match length stays the shipped
model's), scored on 2026 with the shipped expected service points.

  K0  none (shipped)
  K1  intercept only (a rolling recalibration of the overall level)
  K2  intercept + L_srv + L_ret (the additive drift)
  K3  K2 + max(0, L_srv - L_ret) (a one-sided gap: server above returner)
  K4  K2 without the intercept (levels only, overall level untouched)

L = mean level of the previous 365 days' matches (tour 2 / chall 1 / ITF 0),
from the whole results corpus (analysis/level/winprob_records.pkl).
usage: python level_forms.py   (from analysis/ace_points)"""
import math
import os
import pickle
import runpy
import sys
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.argv = ["shipped_table.py"]
g = runpy.run_path("shipped_table.py", run_name="__st__")
fg = g["g"]
recs = pickle.load(open("records_h180.pkl", "rb"))
N = len(recs)
A, hold, line_a, wta, new, E_SP = g["A"], g["hold"], g["line_a"], g["wta"], g["new"], g["E_SP"]
SP, ts, r_arr = fg["SP"], fg["ts"], g["r_arr"]
rate_pt = new / np.maximum(E_SP, 1e-9)                 # the shipped rate per service point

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
have = np.isfinite(LS) & np.isfinite(LR) & (SP > 0) & np.isfinite(rate_pt)
LS0, LR0 = np.where(np.isfinite(LS), LS, 2.0), np.where(np.isfinite(LR), LR, 2.0)
one = np.ones(N)
FORMS = {
    "K1": np.c_[one],
    "K2": np.c_[one, LS0, LR0],
    "K3": np.c_[one, LS0, LR0, np.maximum(0.0, LS0 - LR0)],
    "K4": np.c_[LS0, LR0],
}


def pfit(F, y, off, l2=1e-3):
    w = np.zeros(F.shape[1])
    for _ in range(60):
        mu = np.exp(off + F @ w)
        s = np.linalg.solve((F * mu[:, None]).T @ F + l2 * np.eye(len(w)), F.T @ (y - mu) - l2 * w)
        w += s
        if np.abs(s).max() < 1e-10:
            break
    return w


pred = {"K0": new.copy()}
for k in FORMS:
    pred[k] = np.full(N, np.nan)
last = {}
months = sorted({datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m") for t in ts[hold]})
WINDOW = 365 * 86400
for mo in months:
    y_, mm = int(mo[:4]), int(mo[5:])
    m0 = datetime(y_, mm, 1, tzinfo=timezone.utc).timestamp()
    m1 = datetime(y_ + (mm == 12), mm % 12 + 1, 1, tzinfo=timezone.utc).timestamp()
    tr = (ts >= m0 - WINDOW) & (ts < m0) & have
    tg = (ts >= m0) & (ts < m1)
    for t, is_w in (("ATP", 0), ("WTA", 1)):
        trt, tgt = tr & (wta == is_w), tg & (wta == is_w)
        off = np.log(np.maximum(rate_pt[trt] * SP[trt], 1e-9))
        for k, F in FORMS.items():
            w = pfit(F[trt], A[trt], off)
            last[(k, t)] = w
            pred[k][tgt] = new[tgt] * np.exp(F[tgt] @ w)


def nb_sf(line, mu, r):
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
KS = ("K0", "K1", "K2", "K3", "K4")
print("\n2026 (rolling monthly refit on the trailing 365 days) — server v returner")
print("cell | n | actual | mean K0 K1 K2 K3 K4 | MAE K0..K4 | hit K0..K4 | Brier K0..K4")
for t in ("ATP", "WTA"):
    for name in ("ALL", "tour v tour", "tour v chall", "chall v tour", "tour v itf", "itf v tour", "chall v chall",
                 "chall v itf", "itf v chall", "itf v itf"):
        m = hold & ((wta > 0) == (t == "WTA")) & np.isfinite(line_a) & np.isfinite(pred["K4"])
        if name != "ALL":
            m &= lab == name
        if m.sum() < 60:
            continue
        idx = np.where(m)[0]
        ov = A[m] > line_a[m]
        means, maes, hits, briers = [], [], [], []
        for k in KS:
            mu = pred[k][m]
            po = np.array([nb_sf(line_a[i], pred[k][i], r_arr[i]) for i in idx])
            means.append(f"{mu.mean():.2f}")
            maes.append(f"{np.abs(A[m] - mu).mean():.3f}")
            hits.append(f"{((mu > line_a[m]) == ov).mean():.3f}")
            briers.append(f"{np.mean((po - ov) ** 2):.4f}")
        print(f"  {t} {name:13} | {m.sum():5} | {A[m].mean():.2f} | {' '.join(means)} | {' '.join(maes)} | "
              f"{' '.join(hits)} | {' '.join(briers)}")
print("\nlatest monthly fit (the 365 days before October 2026):")
for (k, t), w in sorted(last.items()):
    print(f"  {k} {t}: {np.round(w, 4).tolist()}")
pickle.dump({"pred": pred, "LS": LS, "LR": LR, "last": {f"{k}|{t}": w.tolist() for (k, t), w in last.items()}},
            open(os.path.join(HERE, "level_forms_out.pkl"), "wb"))
