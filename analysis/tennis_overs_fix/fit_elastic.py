"""Fit the scenario-conditional break model the fix ships:

    E[breaks | scenario s, level L] = A_s * L^G_s        (Poisson, log link)
    Var = PHI_s * mean                                   (dispersion index)

L is the level production hands the mixture (src/bp_points matchup base /
population, replayed walk-forward by level_replay.py — the exact live code).
TRAIN ONLY: matches before 2026-07-01. Everything after is holdout.
Writes elastic_params.json beside this file and prints the constants.

usage: python fit_elastic.py
"""
import json
import math
import os
import pickle
import sys
from datetime import datetime, timezone

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
T_TRAIN_END = datetime(2026, 7, 1, tzinfo=timezone.utc).timestamp()
LO, HI = 0.5, 2.0       # props._BP_SCALE_LO / _HI — the mixture clamps the level the same way


def poisson_fit(x, y):
    X = np.c_[np.ones(len(x)), np.log(x)]
    b = np.array([math.log(max(1e-3, y.mean())), 0.5])
    for _ in range(60):
        mu = np.exp(X @ b)
        step = np.linalg.solve((X * mu[:, None]).T @ X, X.T @ (y - mu))
        b += step
        if np.abs(step).max() < 1e-10:
            break
    mu = np.exp(X @ b)
    cov = np.linalg.inv((X * mu[:, None]).T @ X)
    return b, np.sqrt(np.diag(cov)), mu


out = {}
for tour in ("ATP", "WTA"):
    recs = [r for r in pickle.load(open(os.path.join(HERE, f"{tour.lower()}_level_records.pkl"), "rb"))
            if r["level"] and r["ts"] < T_TRAIN_END]
    out[tour] = {}
    print(tour, "train records", len(recs))
    for s in ("S1", "S2", "S3", "S4"):
        g = [r for r in recs if r["scen"] == s]
        x = np.clip(np.array([r["level"] for r in g]), LO, HI)
        y = np.array([r["B"] for r in g])
        b, se, mu = poisson_fit(x, y)
        phi = float(np.sum((y - mu) ** 2) / np.sum(mu))
        out[tour][s] = {"A": round(float(math.exp(b[0])), 4), "G": round(float(b[1]), 4),
                        "PHI": round(phi, 4), "n": len(g), "se_logA": round(float(se[0]), 4),
                        "se_G": round(float(se[1]), 4)}
        print(f"  {s}: A {math.exp(b[0]):.3f} (se log {se[0]:.3f})  G {b[1]:.3f} (se {se[1]:.3f})  PHI {phi:.3f}  n {len(g)}")
json.dump({"train_end": "2026-07-01", "params": out}, open(os.path.join(HERE, "elastic_params.json"), "w"), indent=1)
print(json.dumps(out))
