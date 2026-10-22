"""How each break-rate model should enter the production mixture. The mixture
scales its population scenario means by base_scale = base / base_pop (full in
the win scenarios, BP_LOSS_MATCHUP_WEIGHT in the losses). Fit, per model and
per tour, base_scale = (rate / tour-level rate) ** gamma and the loss weight
on 2025 (raw Elo as the win probability — no calibrated one before 2026), by
the Bernoulli likelihood of over/under at the trailing-10 line; score 2026
with the calibrated win probability.
usage: python fit_mix.py   (after fit.py)"""
import math
import os
import pickle
import sys

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
sys.path.insert(0, r"E:\baseline\analysis\level")
from src.calculations import props as PR  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
recs = pickle.load(open(os.path.join(HERE, "records_h365.pkl"), "rb"))
fo = pickle.load(open(os.path.join(HERE, "fit_out.pkl"), "rb"))
PRED, psel26 = fo["PRED"], fo["psel"]
wp = pickle.load(open(os.path.join(r"E:\baseline\analysis\level", "winprob_records.pkl"), "rb"))["rec"]
raw = {(x["ts"], frozenset((x["h"], x["a"]))): (x["h"], x["p"]) for x in wp if x["ts"] >= 1735689600}
TS = np.array([r["ts"] for r in recs])
line = np.array([r["line"] if r["line"] is not None else np.nan for r in recs], float)
B = np.array([r["B"] for r in recs])
tour = np.array([r["tour"] for r in recs])


def maj(c, ev):
    return max((2, 1, 0), key=lambda k: (c[k], k)) if sum(c) else int(ev)


lab = np.array([f"{['itf', 'chall', 'tour'][maj(r['lv_r'], r['lv_ev'])]} v "
                f"{['itf', 'chall', 'tour'][maj(r['lv_s'], r['lv_ev'])]}" for r in recs])
fit_m = (TS >= 1735689600) & (TS < 1767225600) & np.isfinite(line) & (B != line)   # 2025
p25 = np.full(len(recs), np.nan)
for i in np.where(fit_m)[0]:
    r = recs[i]
    v = raw.get((r["ts"], frozenset((r["ret"], r["srv"]))))
    if v:
        p25[i] = v[1] if v[0] == r["ret"] else 1 - v[1]
fit_m &= np.isfinite(p25)
sub = np.where(fit_m)[0][::3]                    # every third 2025 record keeps the grid quick
print("fit records", len(sub))


def p_over(i, rate, gamma, lw, p):
    r = recs[i]
    fmt = "best_of_5" if r["bo5"] else "best_of_3"
    base_pop = PR._BP_BASE_POP_BO5 if r["bo5"] else PR._BP_BASE_POP[r["tour"]]
    base = base_pop * (rate / r["mu_tourlvl"]) ** gamma
    return PR.bp_scenario_mixture(p, line[i], base, r["tour"], fmt, loss_weight=lw)["p_over"]


def nll(idx, rate, gamma, lw, P):
    y = B[idx] > line[idx]
    po = np.array([p_over(i, rate[i], gamma, lw, P[i]) for i in idx])
    po = np.clip(po, 1e-3, 1 - 1e-3)
    return float(-np.mean(y * np.log(po) + (1 - y) * np.log(1 - po)))


best = {}
for k in ("naive", "joint"):
    for t in ("ATP", "WTA"):
        idx = sub[tour[sub] == t]
        grid = [(g, lw) for g in (0.6, 0.8, 1.0, 1.2) for lw in (0.0, 0.35, 0.7)]
        sc = sorted((nll(idx, PRED[k], g, lw, p25), (g, lw)) for g, lw in grid)
        best[(k, t)] = sc[0][1]
        print(f"  {k} {t}: best gamma/loss weight {sc[0][1]} nll {sc[0][0]:.4f} | production default (1.0, 0.35) "
              f"{dict((v, s) for s, v in sc)[(1.0, 0.35)]:.4f}")

hold = (TS >= 1767225600) & np.isfinite(line) & (B != line) & np.isfinite(psel26)
print("\n2026 holdout, calibrated win prob, mixture mapping fitted on 2025:")
res = {}
for k in ("naive", "joint"):
    po = np.full(len(recs), np.nan)
    for i in np.where(hold)[0]:
        g, lw = best[(k, tour[i])]
        po[i] = p_over(i, PRED[k][i], g, lw, psel26[i])
    res[k] = po
y = B > line
for name, m in [("ALL", hold), ("ATP", hold & (tour == "ATP")), ("WTA", hold & (tour == "WTA"))] + [
        (f"{t} {l}", hold & (tour == t) & (lab == l)) for t in ("ATP", "WTA")
        for l in ("tour v tour", "tour v chall", "chall v tour", "chall v chall", "tour v itf", "itf v tour")]:
    if m.sum() < 80:
        continue
    cells = [f"{k}: hit {((res[k][m] >= .5) == y[m]).mean():.3f} Brier {np.mean((res[k][m] - y[m]) ** 2):.4f}"
             for k in res]
    print(f"  {name:20} n={m.sum():6} | " + " | ".join(cells))
pickle.dump({"best": best, "res": res}, open(os.path.join(HERE, "fit_mix_out.pkl"), "wb"))
