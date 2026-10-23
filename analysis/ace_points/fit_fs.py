"""The FIRST-SERVE ace model (operator, 2026-10-22):

  "aces are how many aces a player can generate per point on average and per
  game average and per set on a given surface based on 1st serves in"
  "the opponent whos returner stats affect the aces depend on how many aces
  that player allows per point per game and per set based on 1st serves returned"
  "the scaling calibration per tour gives more context to these numbers"

  E[aces] = E[service points] x first-serve-in % (server, surface, shrunk)
            x aces per first serve IN (server, surface, joint ITF-to-tour scale, shrunk)
            x the returner's aces allowed per first serve FACED (joint, shrunk)
            x the event's factor and the shipped terms
            x the per-tour level calibration (refitted on the trailing 365 days, as live)

Per service game and per set follow from the same rate (points per service
game, service games per set). The live model (Entry 49 + Entry 52) works per
SERVICE POINT, first and second serves together, and never separates the
first-serve percentage. Same records, masks and expected service points as the
shipped study; shrinkage chosen on 2025-07..12 (validation), coefficients
refitted on 2024-07..2025-12 with the shipped recency weighting, scored on 2026.
usage: python fit_fs.py"""
import itertools
import json
import math
import os
import pickle
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
recs = pickle.load(open(os.path.join(HERE, "records_h180.pkl"), "rb"))
SH = pickle.load(open(os.path.join(HERE, "shipped_arrays.pkl"), "rb"))
LF = pickle.load(open(os.path.join(HERE, "level_forms_out.pkl"), "rb"))
prm = json.load(open(os.path.join(HERE, "params_final.json")))
N = len(recs)
A, SP, FSIN, ts = SH["A"], SH["SP"], SH["FSIN"], SH["ts"]
wta, ind, elev, clay, grass, hard = SH["wta"], SH["ind"], SH["elev_km"], SH["clay"], SH["grass"], SH["hard"]
E_SP, line = SH["E_SP"], SH["line_a"]
train, valid, hold, fitset = SH["train"], SH["valid"], SH["hold"], SH["fitset"]
T_HOLD0 = SH["T_HOLD0"]
tour = np.where(wta > 0, "WTA", "ATP")
LS, LR = LF["LS"], LF["LR"]
K0, K2 = LF["pred"]["K0"], LF["pred"]["K2"]           # shipped, live (shipped + rolling level)


def col(f):
    return np.array([f(r) for r in recs], float)


def lvkey(r, lv):
    return r[lv] if lv in ("surf", "io") else "All"


# population first-serve-in % and aces per first serve in, per record's level
qt = {lv: col(lambda r, lv=lv: (r["pop"][lvkey(r, lv)][4] / r["pop"][lvkey(r, lv)][5])
               if r["pop"][lvkey(r, lv)][5] > 20000 else np.nan) for lv in ("All", "surf", "io")}
qt["All"] = np.where(np.isfinite(qt["All"]), qt["All"], 0.62)
qt["surf"] = np.where(np.isfinite(qt["surf"]), qt["surf"], qt["All"])
qt["io"] = np.where(np.isfinite(qt["io"]), qt["io"], qt["surf"])
m1 = {lv: col(lambda r, lv=lv: (r["pop1"][lvkey(r, lv)][0] / r["pop1"][lvkey(r, lv)][1])
               if r["pop1"][lvkey(r, lv)][1] > 12000 else np.nan) for lv in ("All", "surf", "io")}
m1["All"] = np.where(np.isfinite(m1["All"]), m1["All"], np.where(wta > 0, 0.06, 0.12))
m1["surf"] = np.where(np.isfinite(m1["surf"]), m1["surf"], m1["All"])
m1["io"] = np.where(np.isfinite(m1["io"]), m1["io"], m1["surf"])
d = {k: np.array([r[k] for r in recs]) for k in ("d_all", "d_s", "d_io")}
s1 = {k: np.array([r[k] for r in recs]) for k in ("s1_all", "s1_s", "s1_io")}
r1 = {k: np.array([r[k] for r in recs]) for k in ("r1_all", "r1_s")}
v1 = np.array([r["v1"] for r in recs])


def components(K1, K2_, K3, Kr, Kv, Kq):
    qa = (d["d_all"][:, 2] + Kq * qt["All"]) / (d["d_all"][:, 3] + Kq)
    qs = (d["d_s"][:, 2] + 4 * Kq * qa * qt["surf"] / qt["All"]) / (d["d_s"][:, 3] + 4 * Kq)
    qio = np.where(hard > 0, (d["d_io"][:, 2] + 8 * Kq * qs * qt["io"] / qt["surf"]) / (d["d_io"][:, 3] + 8 * Kq), qs)
    ra = (s1["s1_all"][:, 0] + K1 * m1["All"]) / (s1["s1_all"][:, 1] + K1)
    rs = (s1["s1_s"][:, 0] + K2_ * ra * m1["surf"] / m1["All"]) / (s1["s1_s"][:, 1] + K2_)
    rio = np.where(hard > 0, (s1["s1_io"][:, 0] + K3 * rs * m1["io"] / m1["surf"]) / (s1["s1_io"][:, 1] + K3), rs)
    fa = (r1["r1_all"][:, 0] + Kr) / (r1["r1_all"][:, 1] + Kr)
    fr = (r1["r1_s"][:, 0] + Kr * fa) / (r1["r1_s"][:, 1] + Kr)
    fv = (v1[:, 0] + Kv) / (v1[:, 1] + Kv)
    return qio, rio, fr, fv


def design(qio, rio, fr, fv):
    st = np.log(np.maximum(1e-4, rio / m1["io"]))
    lf = np.log(np.maximum(0.2, fr))
    lq = np.log(np.maximum(0.3, qio / qt["io"]))
    return np.column_stack([np.ones(N), lf, lf * st, st, np.log(np.maximum(0.3, fv)), ind, elev, clay, grass, wta,
                            st * grass, st * ind, st * clay, lq])


def pfit(X, y, off, mask, w=None, ridge=1e-6):
    Xm, ym, om = X[mask], y[mask], off[mask]
    ww = np.ones(mask.sum()) if w is None else w[mask]
    b = np.zeros(X.shape[1])
    b[0] = math.log(max(1e-9, ym.sum() / np.exp(om).sum()))
    for _ in range(60):
        mu = np.exp(om + Xm @ b)
        s = np.linalg.solve((Xm.T * (mu * ww)) @ Xm + ridge * np.eye(len(b)), Xm.T @ (ww * (ym - mu)))
        b += s
        if np.max(np.abs(s)) < 1e-10:
            break
    return b


def pdev(y, mu):
    mu = np.maximum(mu, 1e-9)
    t = np.where(y > 0, y * np.log(np.maximum(y, 1e-9) / mu), 0.0)
    return 2.0 * np.mean(t - (y - mu))


ok = (SP > 0) & (FSIN > 0)
best = None
grid = list(itertools.product((30, 120, 480), (600, 1200, 2400), (1200, 2400), (25, 50, 100), (25, 50), (100, 300)))
for K in grid:
    qio, rio, fr, fv = components(*K)
    X = design(qio, rio, fr, fv)
    off = np.log(np.maximum(SP, 1e-9)) + np.log(np.maximum(qio * rio, 1e-9))
    b = pfit(X, A, off, train & ok)
    dv = pdev(A[valid & ok], np.exp(off[valid & ok] + X[valid & ok] @ b))
    if best is None or dv < best[0]:
        best = (dv, K)
print(f"grid {len(grid)} | best shrinkage {best[1]} valid deviance {best[0]:.5f}")
K = best[1]
qio, rio, fr, fv = components(*K)
X = design(qio, rio, fr, fv)
off = np.log(np.maximum(SP, 1e-9)) + np.log(np.maximum(qio * rio, 1e-9))
wrec = np.exp(-np.log(2) / (180 * 86400.0) * np.maximum(0, T_HOLD0 - ts))
beta = pfit(X, A, off, fitset & ok, wrec)
names = ["const", "log_ret", "log_ret_x_log_str", "log_str", "log_venue", "indoor", "elev_km", "clay", "grass", "wta",
         "log_str_x_grass", "log_str_x_indoor", "log_str_x_clay", "log_first_serve_pct"]
print("beta:", {n: round(float(v), 5) for n, v in zip(names, beta)})
rate_pt = qio * rio * np.exp(X @ beta)
F0 = rate_pt * E_SP


def nb_r(mu, m):
    den = np.sum((A[m] - mu[m]) ** 2 - mu[m])
    return float(np.sum(mu[m] ** 2) / den) if den > 0 else 1e6


r_fs = {t: nb_r(F0, fitset & ok & (tour == t)) for t in ("ATP", "WTA")}
print("negative binomial r (first-serve model):", {t: round(v, 3) for t, v in r_fs.items()},
      "| shipped:", {t: round(v, 3) for t, v in prm["r_ace"].items()})

# ── the per-tour level calibration on top, monthly on the trailing 365 days ──
LS0, LR0 = np.where(np.isfinite(LS), LS, 2.0), np.where(np.isfinite(LR), LR, 2.0)
have = np.isfinite(LS) & np.isfinite(LR) & ok
F2 = np.full(N, np.nan)
WINDOW = 365 * 86400
FL = np.c_[np.ones(N), LS0, LR0]
for mo in sorted({datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m") for t in ts[hold]}):
    y_, mm = int(mo[:4]), int(mo[5:])
    m0 = datetime(y_, mm, 1, tzinfo=timezone.utc).timestamp()
    mm1 = datetime(y_ + (mm == 12), mm % 12 + 1, 1, tzinfo=timezone.utc).timestamp()
    for t in ("ATP", "WTA"):
        trm = (ts >= m0 - WINDOW) & (ts < m0) & have & (tour == t)
        o = np.log(np.maximum(rate_pt * SP, 1e-9))
        w = np.zeros(3)
        for _ in range(60):
            mu = np.exp(o[trm] + FL[trm] @ w)
            s = np.linalg.solve((FL[trm] * mu[:, None]).T @ FL[trm] + 1e-3 * np.eye(3), FL[trm].T @ (A[trm] - mu) - 1e-3 * w)
            w += s
            if np.abs(s).max() < 1e-10:
                break
        tg = (ts >= m0) & (ts < mm1) & (tour == t)
        F2[tg] = F0[tg] * np.exp(FL[tg] @ w)

pickle.dump({"F0": F0, "F2": F2, "K": K, "beta": beta.tolist(), "r_fs": r_fs, "rate_pt": rate_pt, "qio": qio,
             "rio": rio, "fr": fr, "fv": fv}, open(os.path.join(HERE, "fit_fs_out.pkl"), "wb"))


# ── 2026 holdout ──────────────────────────────────────────────────────────────
def nb_sf(ln, mu, r):
    k = int(math.floor(ln))
    p = r / (r + mu)
    cdf, pmf = 0.0, p ** r
    for i in range(0, k + 1):
        if i > 0:
            pmf *= (i - 1 + r) / i * (1 - p)
        cdf += pmf
    return 1.0 - cdf


H = hold & np.isfinite(line) & (A != line) & np.isfinite(K2) & np.isfinite(F2) & ok
r_ship = np.array([prm["r_ace"][t] for t in tour])
r_new = np.array([r_fs[t] for t in tour])
MODELS = {"shipped": (K0, r_ship), "live": (K2, r_ship), "first-serve": (F0, r_new), "first-serve+level": (F2, r_new)}
PO = {}
for k, (mu, rr) in MODELS.items():
    po = np.full(N, np.nan)
    for i in np.where(H)[0]:
        po[i] = nb_sf(line[i], mu[i], rr[i])
    PO[k] = po
over = A > line
surf4 = np.array(["indoor hard" if (r["surf"] == "Hard" and r["ind"]) else "outdoor hard" if r["surf"] == "Hard"
                  else r["surf"].lower() for r in recs])
q = np.nanquantile(K0[H], [0.75, 0.90])
bucket = np.where(K0 >= q[1], "top 10%", np.where(K0 >= q[0], "top 25%", "rest"))
wp = pickle.load(open(os.path.join(HERE, "..", "level", "winprob_records.pkl"), "rb"))["rec"]
lev = {}
for x in wp:
    lev[(x["ts"], x["h"])] = x["ch"]
    lev[(x["ts"], x["a"])] = x["ca"]


def maj(c):
    return max((2, 1, 0), key=lambda kk: (c[kk], kk)) if c and sum(c) else -1


nm = {2: "tour", 1: "chall", 0: "itf", -1: "?"}
lab = np.array([f"{nm[maj(lev.get((r['ts'], r['srv'])))]} v {nm[maj(lev.get((r['ts'], r['ret'])))]}" for r in recs])


def row(name, m):
    m = m & H
    if m.sum() < 150:
        return
    y = over[m]
    cells = []
    for k, (mu, _) in MODELS.items():
        e = np.abs(mu - line) / line
        conf = m & (e >= 0.10)
        p = PO[k][m]
        cells.append(f"{k}: {mu[m].mean():.2f} | MAE {np.abs(A[m] - mu[m]).mean():.3f} | hit {((mu[m] > line[m]) == y).mean():.3f}"
                     f" | conf {((mu[conf] > line[conf]) == over[conf]).mean():.3f} ({conf.sum()}) | Brier {np.mean((p - y) ** 2):.4f}")
    print(f"{name:26} n={m.sum():6} actual {A[m].mean():.2f}\n    " + "\n    ".join(cells))


for t in ("ATP", "WTA"):
    tm = tour == t
    row(f"{t} ALL", tm)
    for s4 in ("indoor hard", "outdoor hard", "clay", "grass"):
        row(f"{t} {s4}", tm & (surf4 == s4))
    for b in ("top 25%", "top 10%"):
        row(f"{t} {b} servers", tm & (bucket == b) if b == "top 10%" else tm & np.isin(bucket, ["top 25%", "top 10%"]))
    for c in ("tour v tour", "tour v chall", "chall v tour", "chall v chall"):
        row(f"{t} {c}", tm & (lab == c))
