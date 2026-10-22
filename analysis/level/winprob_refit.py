"""Follow-up to winprob_study.py: the 2022-25 fit over-corrects in 2026 (the
young corpus made the early ratings flatter than today's), so compare
training windows and a ROLLING refit (each holdout month fitted on the 365
days before it — what a daily production refit would do).
usage: python winprob_refit.py   (reads winprob_records.pkl)"""
import collections
import os
import pickle
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
d = pickle.load(open(os.path.join(HERE, "winprob_records.pkl"), "rb"))
rec = d["rec"]
SPLIT = 1767225600
WINDOW = 365 * 86400


def logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def sig(z):
    return 1.0 / (1.0 + np.exp(-z))


def lvl_score(c, ev):
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else float(ev)


def lvl_major(c, ev):
    n = sum(c)
    return max((2, 1, 0), key=lambda k: (c[k], k)) if n else ev


P = np.array([x["p"] for x in rec], float)
Y = np.array([x["y"] for x in rec])
TS = np.array([x["ts"] for x in rec])
TOUR = np.array([x["tour"] for x in rec])
EV = np.array([x["lv"] for x in rec])
SC = np.array([x["sc"] for x in rec])
DL = np.array([lvl_score(x["ch"], x["lv"]) - lvl_score(x["ca"], x["lv"]) for x in rec])
MH = np.array([lvl_major(x["ch"], x["lv"]) for x in rec])
MA = np.array([lvl_major(x["ca"], x["lv"]) for x in rec])
NMIN = np.minimum([x["nh"] for x in rec], [x["na"] for x in rec])
X = logit(P)
LOWN = (NMIN < 20).astype(float)


def F(kind, m):
    x, dl, ev = X[m], DL[m], EV[m]
    cols = [x]
    if kind in ("gap", "gap_ev", "gap_ev_n", "gap_ev_sq"):
        if kind == "gap":
            cols.append(dl)
        else:
            cols += [dl * (ev == 2), dl * (ev == 1), dl * (ev == 0)]
        if kind == "gap_ev_n":
            cols.append(x * LOWN[m])
        if kind == "gap_ev_sq":
            cols.append(dl * np.abs(dl))
    return np.column_stack(cols)


def fit(Fm, y, l2=1.0):
    w = np.zeros(Fm.shape[1])
    w[0] = 1.0
    prior = np.zeros_like(w)
    prior[0] = 1.0
    for _ in range(60):
        p = sig(Fm @ w)
        g = Fm.T @ (p - y) + l2 * (w - prior)
        H = (Fm * (p * (1 - p))[:, None]).T @ Fm + l2 * np.eye(len(w))
        s = np.linalg.solve(H, g)
        w -= s
        if np.abs(s).max() < 1e-10:
            break
    return w


def ll(p, y):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


KINDS = ("slope", "gap", "gap_ev", "gap_ev_n", "gap_ev_sq")
hold = (TS >= SPLIT) & (SC == 100)


def fixed_window(lo_day, hi_ts=SPLIT):
    lo = int(datetime.strptime(lo_day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
    tr = (TS >= lo) & (TS < hi_ts) & (SC == 100)
    out = {}
    for k in KINDS:
        pr = np.full(len(rec), np.nan)
        for t in ("ATP", "WTA"):
            w = fit(F(k, tr & (TOUR == t)), Y[tr & (TOUR == t)])
            m = hold & (TOUR == t)
            pr[m] = sig(F(k, m) @ w)
        out[k] = pr
    return out


def rolling():
    """Month by month through the holdout, each fitted on the 365 days before
    the month starts."""
    out = {k: np.full(len(rec), np.nan) for k in KINDS}
    months = sorted({datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m") for t in TS[hold]})
    for mo in months:
        m0 = int(datetime.strptime(mo + "-01", "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
        y, mm = int(mo[:4]), int(mo[5:])
        m1 = int(datetime(y + (mm == 12), mm % 12 + 1, 1, tzinfo=timezone.utc).timestamp())
        tr = (TS >= m0 - WINDOW) & (TS < m0) & (SC == 100)
        tgt = hold & (TS >= m0) & (TS < m1)
        for k in KINDS:
            for t in ("ATP", "WTA"):
                w = fit(F(k, tr & (TOUR == t)), Y[tr & (TOUR == t)])
                m = tgt & (TOUR == t)
                out[k][m] = sig(F(k, m) @ w)
    return out


def report(name, pr):
    print(f"\n=== {name}")
    for t in ("ATP", "WTA"):
        s = hold & (TOUR == t)
        print(f"  {t} LL raw {ll(P[s], Y[s]):.4f} | " + " | ".join(f"{k} {ll(pr[k][s], Y[s]):.4f}" for k in KINDS))
    for t in ("ATP", "WTA"):
        for hi, lo in ((2, 2), (2, 1), (2, 0), (1, 1), (1, 0), (0, 0)):
            s1 = hold & (TOUR == t) & (MH == hi) & (MA == lo)
            s2 = hold & (TOUR == t) & (MH == lo) & (MA == hi) if hi != lo else np.zeros(len(rec), bool)
            n = s1.sum() + s2.sum()
            if n < 60:
                continue
            yv = np.r_[Y[s1], 1 - Y[s2]]
            raw = np.r_[P[s1], 1 - P[s2]]
            cells = []
            for k in ("gap", "gap_ev", "gap_ev_sq"):
                v = np.r_[pr[k][s1], 1 - pr[k][s2]]
                cells.append(f"{k} {v.mean():.3f}/{ll(v, yv):.4f}")
            print(f"    {t} {hi}v{lo} n={n:6} actual {yv.mean():.3f} | raw {raw.mean():.3f}/{ll(raw, yv):.4f} | "
                  + " | ".join(cells))
    for t in ("ATP", "WTA"):
        s = hold & (TOUR == t)
        for k in ("slope", "gap_ev"):
            v, y = pr[k][s], Y[s]
            fav = np.where(v >= 0.5, v, 1 - v)
            yf = np.where(v >= 0.5, y, 1 - y)
            cells = []
            for lo, hi_ in ((0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.01)):
                b = (fav >= lo) & (fav < hi_)
                if b.sum() >= 30:
                    cells.append(f"{fav[b].mean():.3f}->{yf[b].mean():.3f}")
            print(f"    reliability {t} {k}: " + " | ".join(cells))


report("fit 2025 only", fixed_window("2025-01-01"))
report("fit 2024-2025", fixed_window("2024-01-01"))
roll = rolling()
report("ROLLING 365-day refit, month by month", roll)
pickle.dump({k: v for k, v in roll.items()}, open(os.path.join(HERE, "winprob_rolling.pkl"), "wb"))
