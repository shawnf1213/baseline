"""Points by shot type vs the live single-rate points model, walk-forward.

Fit on 2024-25 (season 2025, prior 2024), score on 2025-26 (season 2026,
prior 2025). Test rows: >= 10 earlier games, >= 45 days into the season,
projected minutes >= 12 (the board floor), player appeared (min > 0)."""
import os
import sys
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "backend"))
import features as F
from nba._ratios import RATIO_TABLE

HERE = os.path.dirname(__file__)
rng = np.random.default_rng(7)


def feats(season):
    path = os.path.join(HERE, f"feat_{season}.parquet")
    if os.path.exists(path):
        return pd.read_parquet(path)
    df, prior = F.load(season), F.load(season - 1)
    f = F.player_features(df, prior)
    f.to_parquet(path, index=False)
    return f


def eb_k(prior_season_df, m, a, min_att):
    """Method-of-moments beta prior strength k for a make rate, from player-
    season totals: var(observed) = var(true) + mean(p(1-p)/n)."""
    t = prior_season_df.groupby("player_id")[[m, a]].sum()
    t = t[t[a] >= min_att]
    p = t[m] / t[a]
    L = t[m].sum() / t[a].sum()
    noise = (p * (1 - p) / t[a]).mean()
    var_true = max(1e-6, p.var() - noise)
    k = L * (1 - L) / var_true - 1
    return L, max(1.0, k)


def add_rates(f, prior_df, w_ls=1.0):
    ks = {}
    for t, (m, a, mn) in {"2": ("fg2m", "fg2a", 150), "3": ("fg3m", "fg3a", 100),
                          "ft": ("ftm", "fta", 60)}.items():
        L, k = eb_k(prior_df, m, a, mn)
        ks[t] = (L, k)
        f[f"p{t}"] = ((w_ls * f[f"ls_{m}"] + f[f"cur_{m}"] + k * L)
                      / (w_ls * f[f"ls_{a}"] + f[f"cur_{a}"] + k))
    return f, ks


def opp_factors(f, season):
    allowed = F.team_allowed(F.load(season))
    dfn = F.monthly_defence(allowed)
    keys = sorted(dfn)
    f = f.copy()
    f["opp"] = f["matchup"].map(F.opponent_of)
    ms = f["game_date"].dt.normalize().apply(lambda d: d.replace(day=1))
    for c in ("pts_p100", "fg2a_p100", "fg3a_p100", "fta_p100", "fg3m_p100", "fg2pct", "fg3pct"):
        f[f"rk_{c}"] = [dfn.get(m, {}).get(o, {}).get(c, 15) for m, o in zip(ms, f["opp"])]
        f[f"adj_{c}"] = f[f"rk_{c}"].map(F.rank_adjust)
    f["has_def"] = [m in dfn for m in ms]
    return f


def means(f, opp=True, pct_opp=0.0):
    fo = (1 + f["adj_pts_p100"]) if opp else 1.0
    f["mu_old"] = f["proj_min"] * f["r_pts"] * fo
    f2a = (1 + f["adj_fg2a_p100"]) if opp else 1.0
    f3a = (1 + f["adj_fg3a_p100"]) if opp else 1.0
    fft = (1 + f["adj_fta_p100"]) if opp else 1.0
    fp2 = (1 + pct_opp * f["adj_fg2pct"]) if opp else 1.0
    fp3 = (1 + pct_opp * f["adj_fg3pct"]) if opp else 1.0
    f["e2a"] = f["proj_min"] * f["r_fg2a"] * f2a
    f["e3a"] = f["proj_min"] * f["r_fg3a"] * f3a
    f["efta"] = f["proj_min"] * f["r_fta"] * fft
    f["q2"] = (f["p2"] * fp2).clip(0.2, 0.85)
    f["q3"] = (f["p3"] * fp3).clip(0.05, 0.6)
    f["mu_new"] = 2 * f["e2a"] * f["q2"] + 3 * f["e3a"] * f["q3"] + f["efta"] * f["pft"]
    return f


def fit_dispersion(tr):
    """Poisson-gamma volume with a shared usage shock, beta-binomial makes,
    fitted on the training season conditional on ACTUAL minutes."""
    m = tr["act_min"]
    e2, e3, ef = m * tr["r_fg2a"], m * tr["r_fg3a"], m * tr["r_fta"]
    A2, A3, Af = tr["act_fg2a"], tr["act_fg3a"], tr["act_fta"]
    cov = (((A2 - e2) * (A3 - e3)).mean() / (e2 * e3).mean()
           + ((A2 - e2) * (Af - ef)).mean() / (e2 * ef).mean()
           + ((A3 - e3) * (Af - ef)).mean() / (e3 * ef).mean()) / 3
    su2 = max(0.0, cov)
    s2 = max(0.0, (((A2 - e2) ** 2 - e2).mean() / (e2 ** 2).mean()) - su2)
    s3 = max(0.0, (((A3 - e3) ** 2 - e3).mean() / (e3 ** 2).mean()) - su2)
    sf = max(0.0, (((Af - ef) ** 2 - 2 * ef).mean() / (ef ** 2).mean()) - su2)

    def rho(M, A, p):
        ok = A >= 2
        num = ((M - A * p) ** 2 - A * p * (1 - p))[ok].sum()
        den = (A * (A - 1) * p * (1 - p))[ok].sum()
        return max(0.0, num / den)
    r2 = rho(tr["act_fg2m"], A2, tr["p2"])
    r3 = rho(tr["act_fg3m"], A3, tr["p3"])
    rf = rho(tr["act_ftm"], Af, tr["pft"])
    resid = {}
    for lo, hi in ((12, 20), (20, 28), (28, 34), (34, 60)):
        b = tr[(tr["proj_min"] >= lo) & (tr["proj_min"] < hi)]
        resid[(lo, hi)] = (b["act_min"] - b["proj_min"]).to_numpy()
    return {"su2": su2, "s2": s2, "s3": s3, "sf": sf, "r2": r2, "r3": r3, "rf": rf, "resid": resid}


def _gamma(var, size):
    if var <= 1e-9:
        return np.ones(size)
    return rng.gamma(1.0 / var, var, size)


def _betabin(A, p, rho):
    if rho <= 1e-9:
        return rng.binomial(A, p)
    kappa = 1.0 / rho - 1.0
    pp = rng.beta(np.maximum(p * kappa, 1e-3), np.maximum((1 - p) * kappa, 1e-3))
    return rng.binomial(A, pp)


def simulate(te, par, N=3000, center_resid=False):
    """Simulated points per test row: (rows, N) int array, plus 3PM."""
    rows = len(te)
    pts = np.empty((rows, N), dtype=np.int16)
    m3 = np.empty((rows, N), dtype=np.int16)
    bands = list(par["resid"].items())
    for i, r in enumerate(te.itertuples(index=False)):
        res = next(v for (lo, hi), v in bands if lo <= r.proj_min < hi) if r.proj_min < 60 else bands[-1][1]
        if center_resid:
            res = res - res.mean()
        mins = np.clip(r.proj_min + rng.choice(res, N), 0, 53)
        scale = mins / max(r.proj_min, 1e-6)
        U = _gamma(par["su2"], N)
        a2 = rng.poisson(r.e2a * scale * U * _gamma(par["s2"], N))
        a3 = rng.poisson(r.e3a * scale * U * _gamma(par["s3"], N))
        trips = rng.poisson(r.efta / 2 * scale * U * _gamma(par["sf"], N))
        fta = 2 * trips
        mk2 = _betabin(a2, r.q2, par["r2"])
        mk3 = _betabin(a3, r.q3, par["r3"])
        ftm = _betabin(fta, r.pft, par["rf"])
        pts[i] = 2 * mk2 + 3 * mk3 + ftm
        m3[i] = mk3
    return pts, m3


def table_p_over(mu, line, mins):
    """The live pooled table: P(points > line) for a projection mu."""
    bands = RATIO_TABLE["pts"]
    out = np.empty(len(mu))
    for i, (m, l, mn) in enumerate(zip(mu, line, mins)):
        b = next((b for b in bands if b["lo"] <= mn < b["hi"]), None) or min(bands, key=lambda b: abs(b["mid"] - mn))
        q = b["q"]
        x = l / m if m > 0 else 99
        if x <= q[0]:
            out[i] = 0.99
        elif x >= q[-1]:
            out[i] = 0.01
        else:
            j = int(np.searchsorted(q, x)) - 1
            j = max(0, min(len(q) - 2, j))
            span = (q[j + 1] - q[j]) or 1e-9
            pct = (j + 1) + (x - q[j]) / span
            out[i] = 1 - pct / 100.0
    return out


def brier(p, y):
    return float(np.mean((p - y) ** 2))


def logloss(p, y):
    p = np.clip(p, 0.005, 0.995)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


if __name__ == "__main__":
    tr = feats(2025)
    te = feats(2026)
    tr, ks_tr = add_rates(tr, F.load(2024))
    te, ks_te = add_rates(te, F.load(2025))
    print("EB priors (league %, k in attempts) fit on prior season:", {k: (round(v[0], 3), round(v[1])) for k, v in ks_te.items()})
    tr = opp_factors(tr, 2025)
    te = opp_factors(te, 2026)

    def sel(f):
        start = f["game_date"].min() + pd.Timedelta(days=45)
        return f[(f["game_date"] >= start) & (f["proj_min"] >= 12) & f["has_def"]].copy()
    tr, te = sel(tr), sel(te)
    print(f"train rows {len(tr)}, test rows {len(te)}")

    # ── MEANS ────────────────────────────────────────────────────────────────
    print("\nMEAN POINTS — MAE / bias on 2025-26 (walk-forward)")
    for label, opp, pct in (("no opponent term", False, 0.0), ("opponent: pts rank vs shot-type ranks", True, 0.0),
                            ("+ half-strength 2P%/3P% allowed", True, 0.5)):
        means(te, opp, pct)
        y = te["act_pts"]
        print(f"  {label:42s} old MAE {np.mean(np.abs(te.mu_old - y)):.3f} bias {np.mean(te.mu_old - y):+.3f}"
              f"   new MAE {np.mean(np.abs(te.mu_new - y)):.3f} bias {np.mean(te.mu_new - y):+.3f}")
    means(te, True, 0.0)
    means(tr, True, 0.0)

    par = fit_dispersion(tr)
    print("\ndispersion fit on 2024-25:", {k: round(v, 4) for k, v in par.items() if k != "resid"},
          {f"{lo}-{hi}": (round(v.mean(), 2), round(v.std(), 2)) for (lo, hi), v in par["resid"].items()})

    sims, m3 = simulate(te, par)
    np.save(os.path.join(HERE, "sims_te.npy"), sims)
    te["sim_mean"] = sims.mean(1)
    te["sim_sd"] = sims.std(1)
    print(f"simulated mean vs analytic new mean: {te.sim_mean.mean():.3f} vs {te.mu_new.mean():.3f};"
          f" sim sd mean {te.sim_sd.mean():.2f}")

    # shot-mix terciles from the player's season-to-date points share from 3s
    te["sh3"] = 3 * te["cur_fg3m"] / te["cur_pts"].clip(lower=1)
    te["terc"] = pd.qcut(te["sh3"], 3, labels=["low 3s", "mid", "high 3s"])
    y = te["act_pts"].to_numpy()
    rows = []
    for k in (0.8, 0.9, 1.0, 1.1, 1.2):
        line = np.floor(te["med10_pts"].to_numpy() * k) + 0.5
        yo = (y > line).astype(float)
        p_old = table_p_over(te.mu_old.to_numpy(), line, te.proj_min.to_numpy())
        p_new = (sims > line[:, None]).mean(1)
        # hybrids: old table on the new mean; new shape rescaled to the old mean
        p_tbl_newmu = table_p_over(te.mu_new.to_numpy(), line, te.proj_min.to_numpy())
        for t in ["all", "low 3s", "mid", "high 3s"]:
            msk = np.ones(len(te), bool) if t == "all" else (te["terc"] == t).to_numpy()
            rows.append({"line": k, "grp": t, "n": int(msk.sum()), "hit": yo[msk].mean(),
                         "p_old": p_old[msk].mean(), "p_new": p_new[msk].mean(),
                         "brier_old": brier(p_old[msk], yo[msk]), "brier_new": brier(p_new[msk], yo[msk]),
                         "brier_tbl_newmu": brier(p_tbl_newmu[msk], yo[msk]),
                         "ll_old": logloss(p_old[msk], yo[msk]), "ll_new": logloss(p_new[msk], yo[msk])})
    R = pd.DataFrame(rows)
    pd.set_option("display.width", 200)
    print("\nP(OVER) AT LINES = k x the player's last-10 median (.5 lines), 2025-26")
    print(R.round(4).to_string(index=False))
    allr = R[R.grp == "all"]
    print(f"\noverall Brier old {allr.brier_old.mean():.5f} new {allr.brier_new.mean():.5f}"
          f" (table on new mean {allr.brier_tbl_newmu.mean():.5f}); log loss old {allr.ll_old.mean():.5f} new {allr.ll_new.mean():.5f}")
    te.to_parquet(os.path.join(HERE, "te_scored.parquet"), index=False)
    import json
    json.dump({k: (v if k != "resid" else {f"{a}-{b}": list(map(float, r)) for (a, b), r in v.items()})
               for k, v in par.items()}, open(os.path.join(HERE, "par.json"), "w"))
    json.dump({k: list(v) for k, v in ks_te.items()}, open(os.path.join(HERE, "ks.json"), "w"))
