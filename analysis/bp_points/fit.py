"""
Break Points Won level rebuild — fit on 2024-07..2025-12, score 2026.

Three rate models for breaks per RETURN GAME (Poisson, log link, exposure =
return games), each fitted the same way so the comparison isolates the inputs:

  NAIVE   the returner's own break rate and the server's own concession
          rate, decayed and shrunk, NOT opponent-adjusted — the production
          chain's method (it multiplies per-player averages)
  JOINT   the same counts against expectation on one ITF-to-tour scale
  LEVEL   JOINT + each side's 365-day level, the level gap and the event level

Prop level: each model's rate becomes the production mixture's matchup
level (props.bp_scenario_mixture, base = base_pop x rate / tour-level rate)
with ONE win probability for all three (the level-calibrated Elo, rolling
refit) — so only the break level differs. Lines: trailing-10 breaks, x.5.
usage: python fit.py records_h365.pkl
"""
import collections
import json
import math
import os
import pickle
import sys

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
sys.path.insert(0, r"E:\baseline\analysis\level")
from src.calculations import props as PR  # noqa: E402
import cal_map  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
recs = pickle.load(open(os.path.join(HERE, sys.argv[1]), "rb"))
cmap = cal_map.load()
TRAIN_LO, SPLIT = 1719792000, 1767225600          # 2024-07-01, 2026-01-01
N = len(recs)
print("records", N)


def col(f):
    return np.array([f(r) for r in recs], float)


TS = col(lambda r: r["ts"])
B, RG = col(lambda r: r["B"]), col(lambda r: r["RG"])
wta = col(lambda r: r["tour"] == "WTA")
hard = col(lambda r: r["surf"] == "Hard")
surf = np.array([r["surf"] for r in recs])
io = np.array([r["io"] for r in recs])
tour = np.array([r["tour"] for r in recs])
EV = col(lambda r: r["lv_ev"])


def lvl(c, ev):
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else float(ev)


def maj(c, ev):
    return max((2, 1, 0), key=lambda k: (c[k], k)) if sum(c) else int(ev)


LR = col(lambda r: lvl(r["lv_r"], r["lv_ev"]))
LS = col(lambda r: lvl(r["lv_s"], r["lv_ev"]))
MR = np.array([maj(r["lv_r"], r["lv_ev"]) for r in recs])
MS = np.array([maj(r["lv_s"], r["lv_ev"]) for r in recs])
mu_all = col(lambda r: r["mu"]["All"])
mu_s = col(lambda r: r["mu"].get(r["surf"], r["mu"]["All"]))
mu_io = col(lambda r: r["mu"].get(r["io"], r["mu"].get(r["surf"], r["mu"]["All"])))
mu_ref = col(lambda r: r["mu_tourlvl"])


def get(key, j, lv):
    return col(lambda r: (r.get(f"{key}_{r[lv] if lv != 'All' else 'All'}") or [0, 0, 0])[j]
               if (lv == "All" or r.get(lv)) else 0.0)


nr = {lv: (get("nr", 0, lv), get("nr", 1, lv)) for lv in ("All", "surf", "io")}
ns = {lv: (get("ns", 0, lv), get("ns", 1, lv)) for lv in ("All", "surf", "io")}
jr = {lv: (get("jr", 0, lv), get("jr", 1, lv)) for lv in ("All", "surf", "io")}
js = {lv: (get("js", 0, lv), get("js", 1, lv)) for lv in ("All", "surf", "io")}
train = (TS >= TRAIN_LO) & (TS < SPLIT)
hold = TS >= SPLIT
print(f"train {train.sum()} | holdout {hold.sum()}")


def naive_rates(K1, K2):
    def one(d):
        bA, nA = d["All"]
        bS, nS = d["surf"]
        rA = (bA + K1 * mu_all) / (nA + K1)
        rS = (bS + K2 * rA * mu_s / mu_all) / (nS + K2)
        return rS
    return one(nr), one(ns)


def joint_factors(K1, K2, K3):
    def one(d):
        bA, eA = d["All"]
        bS, eS = d["surf"]
        bI, eI = d["io"]
        fA = (bA + K1) / (eA + K1)
        fS = (bS + K2 * fA) / (eS + K2)
        return np.where(hard > 0, (bI + K3 * fS) / (eI + K3), fS)
    return one(jr), one(js)


def poisson_fit(Xm, y, expo, l2=1e-2):
    w = np.zeros(Xm.shape[1])
    off = np.log(expo)
    w[0] = math.log(max(1e-6, y.sum() / expo.sum()))
    for _ in range(80):
        eta = Xm @ w + off
        m = np.exp(eta)
        g = Xm.T @ (m - y) + l2 * w
        H = (Xm * m[:, None]).T @ Xm + l2 * np.eye(len(w))
        s = np.linalg.solve(H, g)
        w -= s
        if np.abs(s).max() < 1e-9:
            break
    return w


def dev(y, m):
    m = np.maximum(m, 1e-9)
    t = np.where(y > 0, y * np.log(np.maximum(y, 1e-12) / m), 0.0)
    return float(np.mean(2 * (t - (y - m))))


def design(kind, K):
    one = np.ones(N)
    if kind == "naive":
        r, s = naive_rates(*K[:2])
        X = np.c_[one, np.log(r / mu_s), np.log(s / mu_s), np.log(mu_io), wta]
    else:
        fr, fs = joint_factors(*K)
        X = np.c_[one, np.log(np.maximum(fr, 0.05)), np.log(np.maximum(fs, 0.05)), np.log(mu_io), wta]
        if kind == "level":
            X = np.c_[X, LR, LS, np.tanh(LR - LS), (EV == 2).astype(float), (EV == 1).astype(float)]
    return X


# ── shrinkage strengths: chosen on the LAST half-year of training ────────────
val = (TS >= 1751328000) & (TS < SPLIT)          # 2025-07-01 .. 2025-12-31
fit_lo = train & ~val
best = {}
for kind, grid in (("naive", [(k1, k2, 0) for k1 in (10, 30, 100) for k2 in (30, 100, 300)]),
                   ("joint", [(k1, k2, k3) for k1 in (10, 30, 100) for k2 in (30, 100, 300) for k3 in (100, 300)])):
    scores = []
    for K in grid:
        X = design(kind, K)
        w = poisson_fit(X[fit_lo], B[fit_lo], RG[fit_lo])
        scores.append((dev(B[val], np.exp(X[val] @ w) * RG[val]), K))
    scores.sort()
    best[kind] = scores[0][1]
    print(f"  {kind}: best K {scores[0][1]} dev {scores[0][0]:.5f} | worst {scores[-1][0]:.5f}")
best["level"] = best["joint"]

W, PRED = {}, {}
for kind in ("naive", "joint", "level"):
    X = design(kind, best[kind])
    W[kind] = poisson_fit(X[train], B[train], RG[train])
    PRED[kind] = np.exp(X @ W[kind])              # breaks per return game
    print(f"  fit {kind}: w = {np.round(W[kind], 4).tolist()}")

# ── 1. RATE accuracy on 2026 (actual return games, so length does not enter) ─
print("\n1. RATE (breaks = rate x actual return games), 2026 holdout: deviance / MAE / mean pred vs actual")
labels = np.array([f"{['itf', 'chall', 'tour'][a]} v {['itf', 'chall', 'tour'][b]}" for a, b in zip(MR, MS)])
groups = [("ALL", hold)] + [(f"{t} all", hold & (tour == t)) for t in ("ATP", "WTA")]
for t in ("ATP", "WTA"):
    for lab in ("tour v tour", "tour v chall", "chall v tour", "tour v itf", "itf v tour", "chall v chall",
                "chall v itf", "itf v chall", "itf v itf"):
        groups.append((f"{t} {lab} (returner v server)", hold & (tour == t) & (labels == lab)))
for name, m in groups:
    if m.sum() < 80:
        continue
    cells = []
    for kind in ("naive", "joint", "level"):
        mm = PRED[kind][m] * RG[m]
        cells.append(f"{dev(B[m], mm):.4f}/{np.abs(B[m] - mm).mean():.3f}/{mm.mean():.2f}")
    print(f"  {name:38} n={m.sum():6} actual {B[m].mean():.2f} | naive {cells[0]} | joint {cells[1]} | level {cells[2]}")

# ── 2. PROP: the production mixture at the calibrated win probability ───────
print("\n2. PROP (production mixture, same win prob for all; line = trailing-10 breaks, x.5)")
pmix = {k: np.full(N, np.nan) for k in PRED}
pmed = {k: np.full(N, np.nan) for k in PRED}
psel = np.full(N, np.nan)
line = np.array([r["line"] if r["line"] is not None else np.nan for r in recs], float)
bo5 = np.array([r["bo5"] for r in recs])
for i in np.where(hold & np.isfinite(line))[0]:
    r = recs[i]
    key = (r["ts"], frozenset((r["ret"], r["srv"])))
    cm = cmap.get(key)
    if cm is None:
        continue
    home, p_raw, p_cal = cm
    p = p_cal if home == r["ret"] else 1.0 - p_cal
    psel[i] = p
    fmt = "best_of_5" if bo5[i] else "best_of_3"
    base_pop = PR._BP_BASE_POP_BO5 if bo5[i] else PR._BP_BASE_POP[r["tour"]]
    for k in PRED:
        base = base_pop * PRED[k][i] / mu_ref[i]
        out = PR.bp_scenario_mixture(p, line[i], base, r["tour"], fmt)
        pmix[k][i] = out["p_over"]
        pmed[k][i] = out["mixture_mean"]
ok = hold & np.isfinite(psel) & np.isfinite(line) & (B != line)
over = B > line
print(f"  scored {ok.sum()} records")
for name, m0 in groups:
    m = m0 & ok
    if m.sum() < 80:
        continue
    cells = []
    for k in ("naive", "joint", "level"):
        po = pmix[k][m]
        cells.append(f"hit {((po >= 0.5) == over[m]).mean():.3f} Brier {np.mean((po - over[m]) ** 2):.4f} "
                     f"mean {pmed[k][m].mean():.2f}")
    print(f"  {name:38} n={m.sum():6} actual {B[m].mean():.2f} | " + " | ".join(
        f"{k}: {c}" for k, c in zip(("naive", "joint", "level"), cells)))
json.dump({"K": {k: list(v) for k, v in best.items()}, "w": {k: v.tolist() for k, v in W.items()}},
          open(os.path.join(HERE, "fit_params.json"), "w"), indent=1)
pickle.dump({"PRED": PRED, "pmix": pmix, "psel": psel}, open(os.path.join(HERE, "fit_out.pkl"), "wb"))
