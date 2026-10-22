"""The shipped form must be monotone in the level gap (a tour regular can
never be marked DOWN against an equally rated ITF player): the dL*|dL| form
peaks at dL ~0.7 and turns negative past ~1.5. Saturating alternatives, on
the same rolling 365-day refit. usage: python winprob_monotone.py"""
import os
import pickle
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
rec = pickle.load(open(os.path.join(HERE, "winprob_records.pkl"), "rb"))["rec"]
SPLIT, WINDOW = 1767225600, 365 * 86400


def logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def sig(z):
    return 1 / (1 + np.exp(-z))


def lv(c, ev):
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else float(ev)


def maj(c, ev):
    return max((2, 1, 0), key=lambda k: (c[k], k)) if sum(c) else ev


P = np.array([x["p"] for x in rec], float)
Y = np.array([x["y"] for x in rec])
TS = np.array([x["ts"] for x in rec])
TOUR = np.array([x["tour"] for x in rec])
SC = np.array([x["sc"] for x in rec])
LH = np.array([lv(x["ch"], x["lv"]) for x in rec])
LA = np.array([lv(x["ca"], x["lv"]) for x in rec])
MH = np.array([maj(x["ch"], x["lv"]) for x in rec])
MA = np.array([maj(x["ca"], x["lv"]) for x in rec])
DL, LM, X = LH - LA, np.maximum(LH, LA), logit(P)


def F(k, m):
    x, dl, lm = X[m], DL[m], LM[m]
    if k == "sq (non-monotone)":
        return np.c_[x, x * lm, dl, dl * np.abs(dl)]
    if k == "clip1":
        return np.c_[x, x * lm, np.clip(dl, -1, 1)]
    if k == "tanh":
        return np.c_[x, x * lm, np.tanh(dl)]
    if k == "clip1 + tail":
        return np.c_[x, x * lm, np.clip(dl, -1, 1), np.sign(dl) * np.clip(np.abs(dl) - 1, 0, 1)]
    if k == "linear":
        return np.c_[x, x * lm, dl]


KINDS = ("sq (non-monotone)", "clip1", "tanh", "clip1 + tail", "linear")


def fit(Fm, y, l2=1.0):
    pr = np.zeros(Fm.shape[1]); pr[0] = 1.0
    w = pr.copy()
    for _ in range(60):
        p = sig(Fm @ w)
        s = np.linalg.solve((Fm * (p * (1 - p))[:, None]).T @ Fm + l2 * np.eye(len(w)),
                            Fm.T @ (p - y) + l2 * (w - pr))
        w -= s
        if np.abs(s).max() < 1e-10:
            break
    return w


def ll(p, y):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


hold = (TS >= SPLIT) & (SC == 100)
pred = {k: np.full(len(rec), np.nan) for k in KINDS}
last = {}
for mo in sorted({datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m") for t in TS[hold]}):
    y_, mm = int(mo[:4]), int(mo[5:])
    m0 = int(datetime(y_, mm, 1, tzinfo=timezone.utc).timestamp())
    m1 = int(datetime(y_ + (mm == 12), mm % 12 + 1, 1, tzinfo=timezone.utc).timestamp())
    tr = (TS >= m0 - WINDOW) & (TS < m0) & (SC == 100)
    for k in KINDS:
        for t in ("ATP", "WTA"):
            w = fit(F(k, tr & (TOUR == t)), Y[tr & (TOUR == t)])
            last[(k, t)] = w
            m = (TS >= m0) & (TS < m1) & (TOUR == t)
            pred[k][m] = sig(F(k, m) @ w)
for t in ("ATP", "WTA"):
    s = hold & (TOUR == t)
    print(f"{t} LL raw {ll(P[s], Y[s]):.4f} | " + " | ".join(f"{k} {ll(pred[k][s], Y[s]):.4f}" for k in KINDS))
for t in ("ATP", "WTA"):
    for hi, lo in ((2, 2), (2, 1), (2, 0), (1, 0)):
        s1 = hold & (TOUR == t) & (MH == hi) & (MA == lo)
        s2 = hold & (TOUR == t) & (MH == lo) & (MA == hi) if hi != lo else np.zeros(len(rec), bool)
        yv = np.r_[Y[s1], 1 - Y[s2]]
        print(f"  {t} {hi}v{lo} n={len(yv):6} actual {yv.mean():.3f} | raw {np.r_[P[s1], 1 - P[s2]].mean():.3f} | "
              + " | ".join(f"{k} {np.r_[pred[k][s1], 1 - pred[k][s2]].mean():.3f}/{ll(np.r_[pred[k][s1], 1 - pred[k][s2]], yv):.4f}"
                           for k in KINDS))
print("level term at equal Elo (logit) for dL = 0.5 / 1 / 1.5 / 2, latest fit:")
for (k, t), w in sorted(last.items()):
    vals = []
    for d in (0.5, 1.0, 1.5, 2.0):
        dl = np.array([d]); x = np.array([0.0]); lm = np.array([2.0])
        f = {"sq (non-monotone)": [0, 0, d, d * d], "clip1": [0, 0, min(d, 1)], "tanh": [0, 0, np.tanh(d)],
             "clip1 + tail": [0, 0, min(d, 1), min(max(d - 1, 0), 1)], "linear": [0, 0, d]}[k]
        vals.append(float(np.dot(w, f)))
    print(f"  {k:18} {t}: w={np.round(w, 4).tolist()} | " + " / ".join(f"{v:+.3f}" for v in vals))
