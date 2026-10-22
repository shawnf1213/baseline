"""The level-calibrated win probability for every 2026 match (the shipped
form, x + x*Lmax + tanh(dL), refitted month by month on the trailing 365 days
— what the production daily refit does), keyed for the prop studies.
Builds winprob_cal_map.pkl once: {(ts, frozenset(h, a)): (home_id, p_raw, p_cal)}.
usage: python cal_map.py   (needs winprob_records.pkl from winprob_study.py)"""
import os
import pickle
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "winprob_cal_map.pkl")
SPLIT, WINDOW = 1767225600, 365 * 86400


def build():
    rec = pickle.load(open(os.path.join(HERE, "winprob_records.pkl"), "rb"))["rec"]

    def lv(c, ev):
        n = sum(c)
        return (2.0 * c[2] + c[1]) / n if n else float(ev)

    P = np.array([x["p"] for x in rec], float)
    Y = np.array([x["y"] for x in rec])
    TS = np.array([x["ts"] for x in rec])
    TOUR = np.array([x["tour"] for x in rec])
    SC = np.array([x["sc"] for x in rec])
    LH = np.array([lv(x["ch"], x["lv"]) for x in rec])
    LA = np.array([lv(x["ca"], x["lv"]) for x in rec])
    Pc = np.clip(P, 1e-4, 1 - 1e-4)
    X = np.log(Pc / (1 - Pc))
    F = np.c_[X, X * np.maximum(LH, LA), np.tanh(LH - LA)]

    def fit(Fm, y, l2=1.0):
        pr = np.zeros(Fm.shape[1]); pr[0] = 1.0
        w = pr.copy()
        for _ in range(60):
            p = 1 / (1 + np.exp(-(Fm @ w)))
            s = np.linalg.solve((Fm * (p * (1 - p))[:, None]).T @ Fm + l2 * np.eye(len(w)),
                                Fm.T @ (p - y) + l2 * (w - pr))
            w -= s
            if np.abs(s).max() < 1e-10:
                break
        return w

    PC = np.full(len(rec), np.nan)
    for mo in sorted({datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m") for t in TS[TS >= SPLIT]}):
        y_, mm = int(mo[:4]), int(mo[5:])
        m0 = int(datetime(y_, mm, 1, tzinfo=timezone.utc).timestamp())
        m1 = int(datetime(y_ + (mm == 12), mm % 12 + 1, 1, tzinfo=timezone.utc).timestamp())
        tr = (TS >= m0 - WINDOW) & (TS < m0) & (SC == 100)
        for t in ("ATP", "WTA"):
            w = fit(F[tr & (TOUR == t)], Y[tr & (TOUR == t)])
            m = (TS >= m0) & (TS < m1) & (TOUR == t)
            PC[m] = 1 / (1 + np.exp(-(F[m] @ w)))
    out = {}
    for i, x in enumerate(rec):
        if x["ts"] >= SPLIT and np.isfinite(PC[i]):
            out[(x["ts"], frozenset((x["h"], x["a"])))] = (x["h"], float(P[i]), float(PC[i]))
    pickle.dump(out, open(OUT, "wb"))
    return out


def load():
    if os.path.exists(OUT):
        return pickle.load(open(OUT, "rb"))
    return build()


if __name__ == "__main__":
    m = build()
    print("2026 matches with a calibrated probability:", len(m))
