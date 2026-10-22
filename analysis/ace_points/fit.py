"""
Fit and backtest the point-level ace / double-fault model against the current
production model, on the walk-forward records from replay.py.

  train   2024-07-01 .. 2025-06-30   regression coefficients
  valid   2025-07-01 .. 2025-12-31   shrinkage strengths chosen here
  holdout 2026-01-01 .. 2026-10-18   every number in the report

The current model's coefficients (src/ace_ratings.COEF) were fitted on data
through 2026-10, so on the holdout it is scored IN-SAMPLE — an edge it keeps.

FANTASY SCORE in both models comes from the production scenario construction
(props._scenario_p3 + props.scenario_games + the FS formula) with the same
pre-match Elo win probability and no hold/margin overlays, so the two differ
ONLY in the aces and double faults they feed it.

usage: python fit.py records_h365.pkl
Writes params.json (the fitted model) and report.md beside this file.
"""
import itertools
import json
import math
import os
import pickle
import sys
import time

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
from src import ace_ratings as AR                      # noqa: E402
from src.calculations import props as P                # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
T_TRAIN0, T_VALID0, T_HOLD0 = 1719792000, 1751328000, 1767225600   # 2024-07-01 / 2025-07-01 / 2026-01-01 UTC
t0 = time.time()
recs = pickle.load(open(sys.argv[1], "rb"))
N = len(recs)
print(f"records {N}", flush=True)


def col(f, dtype=float):
    return np.array([f(r) for r in recs], dtype=dtype)


ts = col(lambda r: r["ts"])
wta = col(lambda r: r["tour"] == "WTA")
chall = col(lambda r: r["cat"] in ("Challenger", "WTA 125"))
surf = np.array([r["surf"] for r in recs])
hard, clay, grass = (surf == "Hard").astype(float), (surf == "Clay").astype(float), (surf == "Grass").astype(float)
ind = col(lambda r: r["ind"])
bo5 = col(lambda r: r["bo5"])
A, DF, SP, FSIN, SG = (col(lambda r, k=k: r[k]) for k in ("A", "DF", "SP", "FSIN", "SG"))
FS = col(lambda r: r["fs"])
pwin = col(lambda r: r["p_win"] if r["p_win"] is not None else 0.5)
elev_km = col(lambda r: (r["elev"] or 0.0) / 1000.0)
pace = col(lambda r: r["pace"] or 0.0)
line_a = col(lambda r: r["line_a"] if r["line_a"] is not None else np.nan)
line_fs = col(lambda r: r["line_fs"] if r["line_fs"] is not None else np.nan)
cur_g, cur_mu, cur_supp = (col(lambda r, k=k: r[k]) for k in ("cur_g", "cur_mu", "cur_supp"))


def popv(lv, j):
    return col(lambda r: r["pop"][r[lv] if lv in ("surf", "io") else "All"][j])


popA = {lv: (popv(lv, 0), popv(lv, 1)) for lv in ("All", "surf", "io")}
popD = {lv: (popv(lv, 2), popv(lv, 3)) for lv in ("All", "surf")}
popQ = (popv("All", 3), popv("All", 5))          # second serves, service points (tour)
s_all = np.array([r["s_all"] for r in recs])
s_s = np.array([r["s_s"] for r in recs])
s_io = np.array([r["s_io"] for r in recs])
r_all = np.array([r["r_all"] for r in recs])
r_s = np.array([r["r_s"] for r in recs])
v = np.array([r["v"] for r in recs])
g_srv = np.array([r["g_srv"] for r in recs])
g_ret = np.array([r["g_ret"] for r in recs])
d_all = np.array([r["d_all"] for r in recs])
d_s = np.array([r["d_s"] for r in recs])
train = (ts >= T_TRAIN0) & (ts < T_VALID0)
valid = (ts >= T_VALID0) & (ts < T_HOLD0)
hold = ts >= T_HOLD0
fitset = (ts >= T_TRAIN0) & (ts < T_HOLD0)
print(f"train {train.sum()} valid {valid.sum()} holdout {hold.sum()} ({time.time() - t0:.0f}s)", flush=True)


def safe_rate(num, den, fallback):
    return np.where(den > 20000, num / np.maximum(den, 1e-9), fallback)


MU_FALLBACK = np.where(wta > 0, 0.035, 0.07)
mu_all = safe_rate(*popA["All"], MU_FALLBACK)
mu_s = safe_rate(*popA["surf"], mu_all)
mu_io = safe_rate(*popA["io"], mu_s)

# ── EXPECTED MATCH LENGTH, from the production scenario construction ────────
_cache = {}


def scen(p, tour, is_bo5):
    k = (round(p, 3), tour, is_bo5)
    if k not in _cache:
        fmt = "best_of_5" if is_bo5 else "best_of_3"
        fit = P._PTGW_SCEN_BO5 if is_bo5 else P._PTGW_SCEN_FIT.get(tour, P._PTGW_SCEN_FIT["ATP"])
        p3w, p3l = P._scenario_p3(max(0.02, min(0.98, p)), fit, tour=tour)
        pr = {"S1": p * (1 - p3w), "S2": p * p3w, "S3": (1 - p) * p3l, "S4": (1 - p) * (1 - p3l)}
        sg = P.scenario_games(max(0.02, min(0.98, p)), tour, fmt)
        etg = sum(pr[s] * (sg[s][0][0] + sg[s][1][0]) for s in pr)
        _cache[k] = (pr, sg, etg)
    return _cache[k]


tours = np.array([r["tour"] for r in recs])
E_TG = np.array([scen(pwin[i], tours[i], bool(bo5[i]))[2] for i in range(N)])
E_SG = E_TG / 2.0
print(f"length done ({time.time() - t0:.0f}s)", flush=True)

# ── THE CURRENT MODEL (production multiplier, src/ace_ratings.multiplier) ───
C = AR.COEF
s_cur = np.maximum(1e-6, cur_g / cur_mu)
lr = np.log(np.maximum(0.2, cur_supp))
mult_cur = np.exp(C["const"] + (C["log_ret"] + C["ret_x_strength"] * np.log(s_cur)) * lr
                  + C["log_strength"] * np.log(s_cur) + C["pace"] * pace / 10.0
                  + C["elev_km"] * elev_km + C["indoor"] * ind + C["clay"] * clay
                  + C["grass"] * grass + C["wta"] * wta)
cur_rate_sg = cur_g * mult_cur
cur_full = cur_rate_sg * E_SG          # what production prices (TG/2 ~ scenario length here)
cur_actexp = cur_rate_sg * SG          # the rate alone, on the games actually served


# ── THE NEW MODEL ────────────────────────────────────────────────────────────
def server_rate(K1, K2, K3):
    ra = (s_all[:, 0] + K1 * mu_all) / (s_all[:, 1] + K1)
    rs = (s_s[:, 0] + K2 * ra * mu_s / mu_all) / (s_s[:, 1] + K2)
    rio = np.where(hard > 0, (s_io[:, 0] + K3 * rs * mu_io / mu_s) / (s_io[:, 1] + K3), rs)
    return ra, rs, rio


def ret_factor(Kr):
    fa = (r_all[:, 0] + Kr) / (r_all[:, 1] + Kr)
    return (r_s[:, 0] + Kr * fa) / (r_s[:, 1] + Kr)


def ven_factor(Kv):
    return (v[:, 0] + Kv) / (v[:, 1] + Kv)


def design(rio, mu_lv, fret, fven):
    st = np.log(np.maximum(1e-4, rio / mu_lv))
    lf = np.log(np.maximum(0.2, fret))
    # No tournament-level term: it fitted -0.012 and production cannot tell a
    # Challenger from a tour event by its name (memory: rank-band-not-tour-level).
    # Strength x surface / indoor: a big server gains more from grass and from
    # a roof than an average one does — one surface term cannot say that.
    return np.column_stack([np.ones(N), lf, lf * st, st, np.log(np.maximum(0.3, fven)),
                            ind, elev_km, clay, grass, wta, st * grass, st * ind, st * clay])


def poisson_fit(X, y, off, mask, ridge=1e-6, iters=40):
    Xm, ym, om = X[mask], y[mask], off[mask]
    b = np.zeros(X.shape[1])
    b[0] = math.log(max(1e-9, ym.sum() / np.exp(om).sum()))
    for _ in range(iters):
        eta = om + Xm @ b
        mu = np.exp(eta)
        H = (Xm.T * mu) @ Xm + ridge * np.eye(len(b))
        g = Xm.T @ (ym - mu)
        step = np.linalg.solve(H, g)
        b += step
        if np.max(np.abs(step)) < 1e-8:
            break
    return b


def pdev(y, mu):
    mu = np.maximum(mu, 1e-9)
    t = np.where(y > 0, y * np.log(np.maximum(y, 1e-9) / mu), 0.0)
    return 2.0 * np.mean(t - (y - mu))


best = None
grid = list(itertools.product((50, 100, 200, 400), (800, 1600, 3200, 6400), (800, 1600, 3200, 6400),
                              (25, 50, 100, 200), (10, 25, 50)))
print(f"grid {len(grid)} ...", flush=True)
for K1, K2, K3, Kr, Kv in grid:
    _, _, rio = server_rate(K1, K2, K3)
    X = design(rio, mu_io, ret_factor(Kr), ven_factor(Kv))
    off = np.log(SP) + np.log(np.maximum(rio, 1e-6))
    b = poisson_fit(X, A, off, train)
    d = pdev(A[valid], np.exp(off[valid] + X[valid] @ b))
    if best is None or d < best[0]:
        best = (d, (K1, K2, K3, Kr, Kv))
print(f"best shrinkage {best[1]} valid deviance {best[0]:.4f} ({time.time() - t0:.0f}s)", flush=True)
K1, K2, K3, Kr, Kv = best[1]
ra_new, rs_new, rio_new = server_rate(K1, K2, K3)
fret_new, fven_new = ret_factor(Kr), ven_factor(Kv)
X = design(rio_new, mu_io, fret_new, fven_new)
off_rate = np.log(SP) + np.log(np.maximum(rio_new, 1e-6))
beta = poisson_fit(X, A, off_rate, fitset)            # refit on train + valid
new_rate_pt = rio_new * np.exp(X @ beta)               # aces per service point, this match
new_actexp = new_rate_pt * SP

# ── EXPECTED SERVICE POINTS (big servers play more tiebreaks) ───────────────
ppsg_tour = 6.3
K_G = 60.0
ppsg_srv = (g_srv[:, 0] + K_G * ppsg_tour) / (g_srv[:, 1] + K_G)
pprg_ret = (g_ret[:, 0] + K_G * ppsg_tour) / (g_ret[:, 1] + K_G)
spw_srv = (g_srv[:, 2] + 300 * np.where(wta > 0, 0.56, 0.62)) / (g_srv[:, 0] + 300)
rpw_ret = (g_ret[:, 2] + 300 * np.where(wta > 0, 0.44, 0.38)) / (g_ret[:, 0] + 300)
L = np.column_stack([np.ones(N), np.log(E_SG), np.log(ppsg_srv), np.log(pprg_ret),
                     spw_srv, rpw_ret, bo5, wta])
coef_len, *_ = np.linalg.lstsq(L[fitset], np.log(SP[fitset]), rcond=None)
resid = np.log(SP[fitset]) - L[fitset] @ coef_len
smear = float(np.mean(np.exp(resid)))
E_SP = np.exp(L @ coef_len) * smear
new_full = new_rate_pt * E_SP

# ── DISPERSION (negative binomial: var = mu + mu^2 / r) ─────────────────────
def nb_r(y, mu, mask):
    num = np.sum(mu[mask] ** 2)
    den = np.sum((y[mask] - mu[mask]) ** 2 - mu[mask])
    return float(num / den) if den > 0 else 1e6


r_ace = {t: nb_r(A, new_full, fitset & (wta == (t == "WTA"))) for t in ("ATP", "WTA")}
r_ace_arr = np.where(wta > 0, r_ace["WTA"], r_ace["ATP"])

# ── DOUBLE FAULTS: per second serve, the same construction ──────────────────
mu_df_all = safe_rate(*popD["All"], np.where(wta > 0, 0.07, 0.05))
mu_df_s = safe_rate(*popD["surf"], mu_df_all)
q_tour = safe_rate(*popQ, np.where(wta > 0, 0.40, 0.38))
best_d = None
for Kd1, Kd2, Kq in itertools.product((100, 200, 400, 800), (100, 200, 400, 800), (200, 400, 800)):
    rda = (d_all[:, 0] + Kd1 * mu_df_all) / (d_all[:, 1] + Kd1)
    rds = (d_s[:, 0] + Kd2 * rda * mu_df_s / mu_df_all) / (d_s[:, 1] + Kd2)
    Xd = np.column_stack([np.ones(N), np.log(np.maximum(1e-4, rds / mu_df_s)), clay, grass, wta, ind])
    offd = np.log(np.maximum(SP - FSIN, 1.0)) + np.log(np.maximum(rds, 1e-6))
    bd = poisson_fit(Xd, DF, offd, train)
    dd = pdev(DF[valid], np.exp(offd[valid] + Xd[valid] @ bd))
    if best_d is None or dd < best_d[0]:
        best_d = (dd, (Kd1, Kd2, Kq))
Kd1, Kd2, Kq = best_d[1]
rda = (d_all[:, 0] + Kd1 * mu_df_all) / (d_all[:, 1] + Kd1)
rds = (d_s[:, 0] + Kd2 * rda * mu_df_s / mu_df_all) / (d_s[:, 1] + Kd2)
Xd = np.column_stack([np.ones(N), np.log(np.maximum(1e-4, rds / mu_df_s)), clay, grass, wta, ind])
offd = np.log(np.maximum(SP - FSIN, 1.0)) + np.log(np.maximum(rds, 1e-6))
beta_d = poisson_fit(Xd, DF, offd, fitset)
q_srv = ((d_all[:, 3] - d_all[:, 2]) + Kq * q_tour) / (d_all[:, 3] + Kq)
df_rate_ss = rds * np.exp(Xd @ beta_d)
df_new = df_rate_ss * E_SP * q_srv
r_df = {t: nb_r(DF, df_new, fitset & (wta == (t == "WTA"))) for t in ("ATP", "WTA")}
r_df_arr = np.where(wta > 0, r_df["WTA"], r_df["ATP"])
# the current chain's double faults are not replayable here; its stand-in is
# the same per-point history at the match-average length the old chain used
mu_df_sp = safe_rate(popD["All"][0], popQ[1], np.where(wta > 0, 0.028, 0.019))
df_cur = (d_all[:, 0] + 400.0 * mu_df_sp) / (d_all[:, 3] + 400.0) * (E_SG * ppsg_tour)
print(f"fits done ({time.time() - t0:.0f}s): beta {np.round(beta, 3)} | len {np.round(coef_len, 3)} | "
      f"r_ace {r_ace} | DF K {best_d[1]} beta {np.round(beta_d, 3)} r_df {r_df}", flush=True)


# ── DISTRIBUTIONS (exact count tails, no scipy) ──────────────────────────────
def _tail(line, pmf0, step):
    """P(X > line) for half-point lines: 1 - sum_{k <= floor(line)} pmf(k),
    the pmf built by its recurrence pmf(k) = pmf(k-1) * step(k)."""
    kmax = int(np.nanmax(np.floor(line))) if np.isfinite(line).any() else 0
    pmf = pmf0.copy()
    cdf = np.where(np.floor(line) >= 0, pmf, 0.0)
    for k in range(1, kmax + 1):
        pmf = pmf * step(k)
        cdf = cdf + np.where(np.floor(line) >= k, pmf, 0.0)
    return np.clip(1.0 - cdf, 0.0, 1.0)


def p_over_nb(line, mu, r):
    mu = np.maximum(mu, 1e-9)
    q = mu / (r + mu)                       # failure probability
    return _tail(line, (1.0 - q) ** r, lambda k: (k - 1 + r) / k * q)


def p_over_pois(line, mu):
    mu = np.maximum(mu, 1e-9)
    return _tail(line, np.exp(-mu), lambda k: mu / k)


# ── FANTASY SCORE: the production scenario construction ─────────────────────
SM = P._FS_SET_MARGIN
MB = P._FS_MARGIN_BOUNDS


def fs_parts(i):
    pr, sg, _ = scen(pwin[i], tours[i], bool(bo5[i]))
    fmt = "best_of_5" if bo5[i] else "best_of_3"
    fm = {s: sg[s][0][0] - sg[s][1][0] for s in pr}
    gv = {s: sg[s][0][1] ** 2 + sg[s][1][1] ** 2 for s in pr}
    out = []
    for s in ("S1", "S2", "S3", "S4"):
        lo, hi = MB[fmt][s]
        out.append((pr[s], max(lo, min(hi, fm[s])) + 3.0 * SM[fmt][s] + 10.0, gv[s]))
    return out


def fs_eval(parts, a_mu, a_var, d_mu, d_var, line):
    mean, po = 0.0, 0.0
    for p, base, gvar in parts:
        mu = base + 0.5 * (a_mu - d_mu)
        sd = math.sqrt(gvar + 0.25 * (a_var + d_var))
        mean += p * mu
        if line == line:
            po += p * P._norm_sf(line, mu, sd)
    return mean, po


def fs_median(parts, a_mu, a_var, d_mu, d_var):
    lo, hi = -10.0, 45.0
    for _ in range(26):
        mid = (lo + hi) / 2
        if fs_eval(parts, a_mu, a_var, d_mu, d_var, mid)[1] > 0.5:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


H = np.where(hold)[0]
fs_cur_med, fs_new_med, fs_cur_po, fs_new_po = (np.full(N, np.nan) for _ in range(4))
for i in H:
    parts = fs_parts(i)
    ac, an = cur_full[i], new_full[i]
    dc, dn = df_cur[i], df_new[i]
    vc = (max(ac, 0.5), max(dc, 0.5))                               # production: Poisson
    vn = (an + an * an / r_ace_arr[i], dn + dn * dn / r_df_arr[i])  # new: negative binomial
    fs_cur_med[i] = fs_median(parts, ac, vc[0], dc, vc[1])
    fs_new_med[i] = fs_median(parts, an, vn[0], dn, vn[1])
    if line_fs[i] == line_fs[i]:
        fs_cur_po[i] = fs_eval(parts, ac, vc[0], dc, vc[1], line_fs[i])[1]
        fs_new_po[i] = fs_eval(parts, an, vn[0], dn, vn[1], line_fs[i])[1]
print(f"fantasy score done ({time.time() - t0:.0f}s)", flush=True)

# ── BUCKETS: the server's pre-match aces per service point, within tour ─────
rate_bucket = ra_new
bucket = np.full(N, "", dtype=object)
for t in (0.0, 1.0):
    m = hold & (wta == t)
    q25, q75, q90 = np.percentile(rate_bucket[m], [25, 75, 90])
    bucket[m & (rate_bucket <= q25)] = "bottom 25%"
    bucket[m & (rate_bucket > q25) & (rate_bucket < q75)] = "middle 50%"
    bucket[m & (rate_bucket >= q75)] = "top 25%"
top10 = np.zeros(N, bool)
for t in (0.0, 1.0):
    m = hold & (wta == t)
    top10 |= m & (rate_bucket >= np.percentile(rate_bucket[m], 90))
surf4 = np.where(hard > 0, np.where(ind > 0, "indoor hard", "outdoor hard"), surf.astype(object))
surf4 = np.where(surf4 == "Clay", "clay", np.where(surf4 == "Grass", "grass", surf4))


def row(m, label):
    n = int(m.sum())
    if n < 30:
        return None
    la = line_a[m]
    hasl = np.isfinite(la)
    ya = A[m]
    pc, pn = p_over_pois(la[hasl], cur_full[m][hasl]), p_over_nb(la[hasl], new_full[m][hasl], r_ace_arr[m][hasl])
    over = (ya[hasl] > la[hasl]).astype(float)
    lf = line_fs[m]
    hasf = np.isfinite(lf) & np.isfinite(fs_cur_po[m])
    ovf = (FS[m][hasf] > lf[hasf]).astype(float)
    return {
        "group": label, "n": n,
        "aces_actual": ya.mean(), "aces_cur": cur_full[m].mean(), "aces_new": new_full[m].mean(),
        "aces_mae_cur": np.abs(ya - cur_full[m]).mean(), "aces_mae_new": np.abs(ya - new_full[m]).mean(),
        "aces_hit_cur": ((pc > 0.5) == over).mean() if hasl.any() else np.nan,
        "aces_hit_new": ((pn > 0.5) == over).mean() if hasl.any() else np.nan,
        "aces_brier_cur": np.mean((pc - over) ** 2) if hasl.any() else np.nan,
        "aces_brier_new": np.mean((pn - over) ** 2) if hasl.any() else np.nan,
        "fs_actual": FS[m].mean(), "fs_cur": fs_cur_med[m].mean(), "fs_new": fs_new_med[m].mean(),
        "fs_mae_cur": np.abs(FS[m] - fs_cur_med[m]).mean(), "fs_mae_new": np.abs(FS[m] - fs_new_med[m]).mean(),
        "fs_hit_cur": ((fs_cur_po[m][hasf] > 0.5) == ovf).mean() if hasf.any() else np.nan,
        "fs_hit_new": ((fs_new_po[m][hasf] > 0.5) == ovf).mean() if hasf.any() else np.nan,
        "fs_brier_cur": np.mean((fs_cur_po[m][hasf] - ovf) ** 2) if hasf.any() else np.nan,
        "fs_brier_new": np.mean((fs_new_po[m][hasf] - ovf) ** 2) if hasf.any() else np.nan,
        "df_actual": DF[m].mean(), "df_cur": df_cur[m].mean(), "df_new": df_new[m].mean(),
        "rate_bias_cur": (ya - cur_actexp[m]).mean(), "rate_bias_new": (ya - new_actexp[m]).mean(),
        "sp_actual": SP[m].mean(), "sp_exp": E_SP[m].mean(), "sg_actual": SG[m].mean(), "sg_exp": E_SG[m].mean(),
    }


groups = [("ALL", hold)]
for b in ("bottom 25%", "middle 50%", "top 25%"):
    groups.append((b, hold & (bucket == b)))
groups.append(("top 10%", top10))
for s4 in ("indoor hard", "outdoor hard", "clay", "grass"):
    groups.append((s4, hold & (surf4 == s4)))
for s4 in ("indoor hard", "outdoor hard", "clay", "grass"):
    for b in ("bottom 25%", "middle 50%", "top 25%"):
        groups.append((f"{s4} / {b}", hold & (surf4 == s4) & (bucket == b)))
    groups.append((f"{s4} / top 10%", top10 & (surf4 == s4)))
table = [x for x in (row(m, lab) for lab, m in groups) if x]
json.dump({"K": {"K1": K1, "K2": K2, "K3": K3, "Kr": Kr, "Kv": Kv}, "beta": beta.tolist(),
           "beta_names": ["const", "log_ret", "log_ret_x_log_str", "log_str", "log_venue", "indoor",
                          "elev_km", "clay", "grass", "wta", "log_str_x_grass", "log_str_x_indoor", "log_str_x_clay"],
           "len_coef": coef_len.tolist(), "len_smear": smear,
           "len_names": ["const", "log_E_SG", "log_ppsg_srv", "log_pprg_ret", "spw_srv", "rpw_ret", "bo5", "wta"],
           "r_ace": r_ace, "df_K": {"Kd1": Kd1, "Kd2": Kd2, "Kq": Kq}, "beta_df": beta_d.tolist(),
           "beta_df_names": ["const", "log_str", "clay", "grass", "wta", "indoor"], "r_df": r_df,
           "half_life_days": float(os.path.basename(sys.argv[1]).split("_h")[-1].split(".")[0]),
           "valid_deviance": best[0], "table": table},
          open(os.path.join(HERE, f"params_{os.path.basename(sys.argv[1]).split('.')[0]}.json"), "w"), indent=1, default=float)
hdr = ("group", "n", "aces act", "cur", "new", "MAE cur", "new", "hit cur", "new", "Brier cur", "new",
       "FS act", "cur", "new", "MAE cur", "new", "hit cur", "new", "Brier cur", "new")
print(" | ".join(hdr))
for x in table:
    print(" | ".join([x["group"], str(x["n"])] + [f"{x[k]:.3f}" if isinstance(x[k], float) else str(x[k]) for k in (
        "aces_actual", "aces_cur", "aces_new", "aces_mae_cur", "aces_mae_new", "aces_hit_cur", "aces_hit_new",
        "aces_brier_cur", "aces_brier_new", "fs_actual", "fs_cur", "fs_new", "fs_mae_cur", "fs_mae_new",
        "fs_hit_cur", "fs_hit_new", "fs_brier_cur", "fs_brier_new")]))
print(f"done ({time.time() - t0:.0f}s)")


# ── FANTASY SCORE: WHERE DOES IT MISS? (diagnostic) ──────────────────────────
fs_cur_mean = np.full(N, np.nan)
for i in H:
    parts = fs_parts(i)
    fs_cur_mean[i] = fs_eval(parts, cur_full[i], max(cur_full[i], 0.5), df_cur[i], max(df_cur[i], 0.5), float("nan"))[0]
print("\nFS by favourite strength (holdout): n | actual mean | model mean | bias | over-rate vs synthetic line | model P(over)")
for lo, hi in ((0.0, 0.3), (0.3, 0.45), (0.45, 0.55), (0.55, 0.7), (0.7, 0.85), (0.85, 1.01)):
    m = hold & (pwin >= lo) & (pwin < hi)
    hasf = m & np.isfinite(fs_cur_po)
    print(f"  p_win {lo:.2f}-{hi:.2f} | {m.sum()} | {FS[m].mean():.2f} | {fs_cur_mean[m].mean():.2f} | "
          f"{(FS[m] - fs_cur_mean[m]).mean():+.2f} | {(FS[hasf] > line_fs[hasf]).mean():.3f} | {fs_cur_po[hasf].mean():.3f}")
print("\nFS by synthetic line level (holdout): n | over-rate | model P(over) cur | new | UNDER-lean share cur | hit cur | new")
for lo, hi in ((0, 10), (10, 14), (14, 18), (18, 22), (22, 26), (26, 60)):
    m = hold & np.isfinite(fs_cur_po) & (line_fs >= lo) & (line_fs < hi)
    if m.sum() < 30:
        continue
    ov = (FS[m] > line_fs[m]).astype(float)
    print(f"  line {lo}-{hi} | {m.sum()} | {ov.mean():.3f} | {fs_cur_po[m].mean():.3f} | {fs_new_po[m].mean():.3f} | "
          f"{(fs_cur_po[m] < 0.5).mean():.3f} | {((fs_cur_po[m] > 0.5) == ov).mean():.3f} | {((fs_new_po[m] > 0.5) == ov).mean():.3f}")
print("\nFS components for favourites p>=0.7 (holdout): actual vs model, per part")
m = hold & (pwin >= 0.7)
print(f"  n {m.sum()} | won {np.mean(col(lambda r: r['won'])[m]):.3f} vs p {pwin[m].mean():.3f} | "
      f"aces {A[m].mean():.2f} vs cur {cur_full[m].mean():.2f} new {new_full[m].mean():.2f} | "
      f"DF {DF[m].mean():.2f} vs cur {df_cur[m].mean():.2f} new {df_new[m].mean():.2f}")
gw_arr, gl_arr, sets_arr = col(lambda r: r['gw']), col(lambda r: r['gl']), col(lambda r: r['sets'])
print(f"  games margin actual {(gw_arr - gl_arr)[m].mean():.2f} | sets played {sets_arr[m].mean():.2f}")
