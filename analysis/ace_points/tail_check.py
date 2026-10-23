"""Is the tour-server v lower-level-returner shortfall in the TAIL or the CENTRE?
Shipped model (K0) on 2026: actual vs projected mean, actual median vs the
negative binomial median, the share of big nights, by matchup cell."""
import json, math, os, pickle
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
recs = pickle.load(open(os.path.join(HERE, "records_h180.pkl"), "rb"))
pred = pickle.load(open(os.path.join(HERE, "level_forms_out.pkl"), "rb"))["pred"]
prm = json.load(open(os.path.join(HERE, "params_final.json")))
A = np.array([r["A"] for r in recs], float)
ts = np.array([r["ts"] for r in recs]); tour = np.array([r["tour"] for r in recs])
r_arr = np.array([prm["r_ace"][t] for t in tour])
wp = pickle.load(open(os.path.join(HERE, "..", "level", "winprob_records.pkl"), "rb"))["rec"]
lev = {}
for x in wp:
    lev[(x["ts"], x["h"])] = x["ch"]; lev[(x["ts"], x["a"])] = x["ca"]
def maj(c): return max((2, 1, 0), key=lambda k: (c[k], k)) if c and sum(c) else -1
nm = {2: "tour", 1: "chall", 0: "itf", -1: "?"}
lab = np.array([f"{nm[maj(lev.get((r['ts'], r['srv'])))]} v {nm[maj(lev.get((r['ts'], r['ret'])))]}" for r in recs])
hold = ts >= 1767225600
def nb_cdf(k, mu, r):
    p = r / (r + mu); pmf = p ** r; c = pmf
    for i in range(1, k + 1):
        pmf *= (i - 1 + r) / i * (1 - p); c += pmf
    return c
def nb_median(mu, r):
    k = 0
    while nb_cdf(k, mu, r) < 0.5: k += 1
    return k
def nb_tail(k, mu, r): return 1 - nb_cdf(k - 1, mu, r)   # P(X >= k)
print("cell | n | mean act/pred | median act / mean of NB medians | P(>=12) act/pred | P(<=3) act/pred")
for t in ("ATP", "WTA"):
    for name in ("tour v tour", "tour v chall", "chall v tour", "tour v itf", "chall v chall", "chall v itf", "itf v chall"):
        m = hold & (tour == t) & (lab == name) & np.isfinite(pred["K0"])
        if m.sum() < 150: continue
        mu, rr, a = pred["K0"][m], r_arr[m], A[m]
        med = np.array([nb_median(x, y) for x, y in zip(mu, rr)])
        big = 12 if t == "ATP" else 7
        pt = np.mean([nb_tail(big, x, y) for x, y in zip(mu, rr)])
        pl = np.mean([nb_cdf(3 if t == "ATP" else 1, x, y) for x, y in zip(mu, rr)])
        print(f"  {t} {name:13} | {m.sum():5} | {a.mean():.2f}/{mu.mean():.2f} | {np.median(a):.1f} / {med.mean():.2f} | "
              f"{(a >= big).mean():.3f}/{pt:.3f} | {(a <= (3 if t == 'ATP' else 1)).mean():.3f}/{pl:.3f}")
