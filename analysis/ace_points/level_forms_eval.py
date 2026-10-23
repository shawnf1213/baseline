"""Read level_forms.py's 2026 predictions the way the board reads aces.

The board posts CONFIDENT plays (projection well clear of the line), and the
ace lean is mean-vs-line (main._resolve_lean). A mean-unbiased model calls
OVER too often right at the line (ace counts are right-skewed: median < mean),
so an all-records hit rate mixes two things. Here, for the shipped model (K0)
and the rolling level correction (K2):

  * hit rate by |projection - line| / line bucket, each model's own leans
    (the plays a model would post are the ones far from the line);
  * hit rate with the lean taken from the negative binomial P(over) >= 0.5
    (the median rule PTGW / Fantasy Score / Break Points already use);
  * per matchup cell, for the edge >= 10% plays.
usage: python level_forms_eval.py"""
import json
import math
import os
import pickle

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
recs = pickle.load(open(os.path.join(HERE, "records_h180.pkl"), "rb"))
lf = pickle.load(open(os.path.join(HERE, "level_forms_out.pkl"), "rb"))
prm = json.load(open(os.path.join(HERE, "params_final.json")))
pred = lf["pred"]
N = len(recs)
A = np.array([r["A"] for r in recs], float)
line = np.array([r["line_a"] if r["line_a"] is not None else np.nan for r in recs], float)
ts = np.array([r["ts"] for r in recs])
tour = np.array([r["tour"] for r in recs])
r_arr = np.array([prm["r_ace"][t] for t in tour])
hold = (ts >= 1767225600) & np.isfinite(line) & np.isfinite(pred["K2"]) & (A != line)

wp = pickle.load(open(os.path.join(HERE, "..", "level", "winprob_records.pkl"), "rb"))["rec"]
lev = {}
for x in wp:
    lev[(x["ts"], x["h"])] = x["ch"]
    lev[(x["ts"], x["a"])] = x["ca"]


def maj(c):
    return max((2, 1, 0), key=lambda k: (c[k], k)) if c and sum(c) else -1


nm = {2: "tour", 1: "chall", 0: "itf", -1: "?"}
lab = np.array([f"{nm[maj(lev.get((r['ts'], r['srv'])))]} v {nm[maj(lev.get((r['ts'], r['ret'])))]}" for r in recs])


def nb_sf(ln, mu, r):
    k = int(math.floor(ln))
    p = r / (r + mu)
    cdf, pmf = 0.0, p ** r
    for i in range(0, k + 1):
        if i > 0:
            pmf *= (i - 1 + r) / i * (1 - p)
        cdf += pmf
    return 1.0 - cdf


idx = np.where(hold)[0]
po = {k: np.full(N, np.nan) for k in ("K0", "K2")}
for k in po:
    for i in idx:
        po[k][i] = nb_sf(line[i], pred[k][i], r_arr[i])
over = A > line
print(f"2026 holdout records: {len(idx)}")
for t in ("ATP", "WTA"):
    m0 = hold & (tour == t)
    print(f"\n{t}: hit rate by edge bucket (|projection - line| / line), mean-vs-line lean | P(over) lean")
    for lo, hi in ((0.0, 0.05), (0.05, 0.10), (0.10, 0.15), (0.15, 0.25), (0.25, 9.9)):
        cells = []
        for k in ("K0", "K2"):
            e = np.abs(pred[k] - line) / line
            m = m0 & (e >= lo) & (e < hi)
            hit_mean = ((pred[k][m] > line[m]) == over[m]).mean() if m.sum() else float("nan")
            hit_p = ((po[k][m] >= 0.5) == over[m]).mean() if m.sum() else float("nan")
            cells.append(f"{k}: n {m.sum():5} mean-lean {hit_mean:.3f} P-lean {hit_p:.3f}")
        print(f"  edge {lo:.2f}-{hi:.2f} | " + " | ".join(cells))
    for k in ("K0", "K2"):
        e = np.abs(pred[k] - line) / line
        m = m0 & (e >= 0.10)
        b = np.mean((po[k][m0] - over[m0]) ** 2)
        print(f"  {k}: edge>=10% plays n {m.sum()} hit {((pred[k][m] > line[m]) == over[m]).mean():.3f} "
              f"(OVER share {(pred[k][m] > line[m]).mean():.2f}) | all records P-lean hit "
              f"{((po[k][m0] >= 0.5) == over[m0]).mean():.3f} Brier {b:.4f}")
    print(f"  {t} edge>=10% by matchup (server v returner): n / hit K0 | n / hit K2")
    for name in ("tour v tour", "tour v chall", "chall v tour", "tour v itf", "chall v chall", "chall v itf",
                 "itf v chall", "itf v itf"):
        cells = []
        for k in ("K0", "K2"):
            e = np.abs(pred[k] - line) / line
            m = m0 & (e >= 0.10) & (lab == name)
            cells.append(f"{m.sum():5} / {((pred[k][m] > line[m]) == over[m]).mean() if m.sum() else float('nan'):.3f}")
        print(f"    {name:13} | " + " | ".join(cells))
