"""Is the scenario-conditional break count also a function of the win
probability (a bigger favourite who wins breaks more), so that the
elasticities fitted on the level alone are confounded? Poisson fits
    B | s ~ A_s * L^G_s * exp(H_s * logit(p))
on the corpus records (Elo p_sel, recalibrated), train < 2026-07-01."""
import math
import os
import pickle
import sys
from datetime import datetime, timezone

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
T_TRAIN_END = datetime(2026, 7, 1, tzinfo=timezone.utc).timestamp()
ev = pickle.load(open(os.path.join(HERE, "corpus_mixture_out.pkl"), "rb"))["ev"]


def pfit(X, y):
    b = np.zeros(X.shape[1])
    b[0] = math.log(max(1e-3, y.mean()))
    for _ in range(80):
        mu = np.exp(X @ b)
        step = np.linalg.solve((X * mu[:, None]).T @ X, X.T @ (y - mu))
        b += step
        if np.abs(step).max() < 1e-10:
            break
    mu = np.exp(X @ b)
    se = np.sqrt(np.diag(np.linalg.inv((X * mu[:, None]).T @ X)))
    return b, se


import json
out = {}
for tour in ("ATP", "WTA"):
    tr = [r for r in ev if r["tour"] == tour and r["ts"] < T_TRAIN_END]
    print(tour, len(tr))
    out[tour] = {}
    for s in ("S1", "S2", "S3", "S4"):
        g = [r for r in tr if r["scen"] == s]
        L = np.log(np.clip([r["level"] for r in g], 0.5, 2.0))
        z = np.array([math.log(r["ps"] / (1 - r["ps"])) for r in g])
        y = np.array([r["B"] for r in g])
        b1, s1 = pfit(np.c_[np.ones(len(g)), L], y)
        b2, s2 = pfit(np.c_[np.ones(len(g)), L, z], y)
        mu = np.exp(np.c_[np.ones(len(g)), L, z] @ b2)
        phi = float(np.sum((y - mu) ** 2) / np.sum(mu))
        out[tour][s] = {"A": round(float(math.exp(b2[0])), 4), "G": round(float(b2[1]), 4),
                        "H": round(float(b2[2]), 4), "PHI": round(phi, 4), "n": len(g)}
        print(f"  {s}: level only G {b1[1]:.3f} | with p: A {math.exp(b2[0]):.3f} G {b2[1]:.3f} (se {s2[1]:.3f})"
              f"  H {b2[2]:+.3f} (se {s2[2]:.3f}) PHI {phi:.3f}  corr(logL, logit p) {np.corrcoef(L, z)[0, 1]:+.2f}")
json.dump({"train_end": "2026-07-01", "p_source": "walk-forward Elo, logistic-recalibrated on train",
           "params": out}, open(os.path.join(HERE, "elastic_p_params.json"), "w"), indent=1)
