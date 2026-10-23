"""The ace shortfall across levels sits in the TAIL (tail_check.py): a tour
server's median is right, but 12+ ace nights come 16-19% more often than the
negative binomial allows (tour v Challenger returner 11.9% v 10.2%, tour v
tour 18.4% v 15.9%). So test the SPREAD by matchup level, with and without
the level-corrected mean (level_forms.py K2), and with the lean taken from
P(over) (the median rule) — the spread cannot move a mean-vs-line lean.

  dispersion r (var = mu + mu^2 / r) per tour x server level x returner
  level, moment-estimated on 2025 with the shipped means; scored on 2026.
usage: python ace_dispersion.py"""
import json
import math
import os
import pickle

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
recs = pickle.load(open(os.path.join(HERE, "records_h180.pkl"), "rb"))
lf = pickle.load(open(os.path.join(HERE, "level_forms_out.pkl"), "rb"))
prm = json.load(open(os.path.join(HERE, "params_final.json")))
st = pickle.load(open(os.path.join(HERE, "records_h180.pkl"), "rb")) if False else None
pred = lf["pred"]
N = len(recs)
A = np.array([r["A"] for r in recs], float)
line = np.array([r["line_a"] if r["line_a"] is not None else np.nan for r in recs], float)
ts = np.array([r["ts"] for r in recs])
tour = np.array([r["tour"] for r in recs])
wp = pickle.load(open(os.path.join(HERE, "..", "level", "winprob_records.pkl"), "rb"))["rec"]
lev = {}
for x in wp:
    lev[(x["ts"], x["h"])] = x["ch"]
    lev[(x["ts"], x["a"])] = x["ca"]


def maj(c):
    return max((2, 1, 0), key=lambda k: (c[k], k)) if c and sum(c) else -1


MSV = np.array([maj(lev.get((r["ts"], r["srv"]))) for r in recs])
MRV = np.array([maj(lev.get((r["ts"], r["ret"]))) for r in recs])
nm = {2: "tour", 1: "chall", 0: "itf", -1: "?"}
lab = np.array([f"{nm[a]} v {nm[b]}" for a, b in zip(MSV, MRV)])

# the shipped means on 2025 (records carry them? recompute from the shipped table is heavy) —
# use K0 where it exists; for 2025 fall back to the shipped point model via shipped_table output
SH = pickle.load(open(os.path.join(HERE, "shipped_new.pkl"), "rb")) if os.path.exists(
    os.path.join(HERE, "shipped_new.pkl")) else None
if SH is None:
    import runpy
    import sys
    os.chdir(HERE)
    sys.argv = ["shipped_table.py"]
    g = runpy.run_path("shipped_table.py", run_name="__st__")
    SH = {"new": g["new"]}
    pickle.dump(SH, open(os.path.join(HERE, "shipped_new.pkl"), "wb"))
mu25 = SH["new"]
tr = (ts >= 1735689600) & (ts < 1767225600) & np.isfinite(mu25)      # 2025
hold = (ts >= 1767225600) & np.isfinite(line) & np.isfinite(pred["K2"]) & (A != line)


def mom_r(m):
    mu, y = mu25[m], A[m]
    den = np.sum((y - mu) ** 2 - mu)
    return float(np.sum(mu ** 2) / den) if den > 0 else 1e6


r_glob = {t: prm["r_ace"][t] for t in ("ATP", "WTA")}
r_cell = {}
for t in ("ATP", "WTA"):
    for a in (2, 1, 0):
        for b in (2, 1, 0):
            m = tr & (tour == t) & (MSV == a) & (MRV == b)
            if m.sum() >= 300:
                r_cell[(t, a, b)] = mom_r(m)
    print(t, "global r", round(r_glob[t], 2), "| by cell:",
          {f"{nm[a]} v {nm[b]}": round(v, 2) for (tt, a, b), v in r_cell.items() if tt == t})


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
over = A > line
VARIANTS = {"K0 + global r": ("K0", False), "K0 + level r": ("K0", True),
            "K2 + global r": ("K2", False), "K2 + level r": ("K2", True)}
po = {}
for name, (k, by_cell) in VARIANTS.items():
    arr = np.full(N, np.nan)
    for i in idx:
        r = r_cell.get((tour[i], MSV[i], MRV[i]), r_glob[tour[i]]) if by_cell else r_glob[tour[i]]
        arr[i] = nb_sf(line[i], pred[k][i], r)
    po[name] = arr
for t in ("ATP", "WTA"):
    print(f"\n{t} 2026 | lean: current = mean-vs-line (K0); others = P(over) >= 0.5")
    for cell in ("ALL", "tour v tour", "tour v chall", "chall v tour", "tour v itf", "chall v chall", "chall v itf",
                 "itf v chall", "itf v itf"):
        m = hold & (tour == t) & ((lab == cell) if cell != "ALL" else True)
        if m.sum() < 100:
            continue
        y = over[m]
        cur_hit = ((pred["K0"][m] > line[m]) == y).mean()
        cells = [f"current hit {cur_hit:.3f}"]
        for name in VARIANTS:
            p = po[name][m]
            pc = np.clip(p, 1e-4, 1 - 1e-4)
            ll = -np.mean(y * np.log(pc) + (1 - y) * np.log(1 - pc))
            cells.append(f"{name}: hit {((p >= 0.5) == y).mean():.3f} Brier {np.mean((p - y) ** 2):.4f} LL {ll:.4f}")
        print(f"  {cell:13} n={m.sum():5} | " + " | ".join(cells))
