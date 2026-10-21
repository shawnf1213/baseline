"""3PM and early-season checks for the points-by-shot model."""
import os, sys, json, math
import numpy as np
import pandas as pd
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "backend"))
import features as F
import study as S
from nba.distributions import _nb_over

HERE = os.path.dirname(__file__)
par = json.load(open(os.path.join(HERE, "par.json")))
par["resid"] = {tuple(int(x) for x in k.split("-")): np.array(v) for k, v in par["resid"].items()}

# ── 3PM, mid-season test set ────────────────────────────────────────────────
te = S.feats(2026)
te, _ = S.add_rates(te, F.load(2025))
te = S.opp_factors(te, 2026)
start = te["game_date"].min() + pd.Timedelta(days=45)
te = te[(te["game_date"] >= start) & (te["proj_min"] >= 12) & te["has_def"]].copy()
S.means(te, True, 0.0)
sims, m3 = S.simulate(te, par, N=3000, center_resid=False)
te["mu3_old"] = te["proj_min"] * te["r_fg3m"] * (1 + te["adj_fg3m_p100"])
te["mu3_new"] = te["e3a"] * te["q3"]
y3 = te["act_fg3m"].to_numpy()
print(f"3PM rows {len(te)}  MAE old {np.mean(np.abs(te.mu3_old - y3)):.3f} new {np.mean(np.abs(te.mu3_new - y3)):.3f}"
      f"  bias old {np.mean(te.mu3_old - y3):+.3f} new {np.mean(te.mu3_new - y3):+.3f}")
shooters = (te["med10_fg3m"] >= 1).to_numpy()
rows = []
for off in (-1, 0, 1):
    line = np.floor(te["med10_fg3m"].to_numpy()) + 0.5 + off
    ok = shooters & (line > 0)
    yo = (y3 > line).astype(float)
    p_old = np.array([_nb_over(mu, l, sd * max(0.25, min(4.0, 1.0)) if sd > 0 else math.sqrt(max(mu, 1e-3)))["p_over"]
                      for mu, l, sd in zip(te.mu3_old, line, te.sd20_fg3m)])
    p_new = (m3 > line[:, None]).mean(1)
    rows.append({"line": f"median{off:+d}", "n": int(ok.sum()), "hit": yo[ok].mean(), "p_old": p_old[ok].mean(),
                 "p_new": p_new[ok].mean(), "brier_old": S.brier(p_old[ok], yo[ok]), "brier_new": S.brier(p_new[ok], yo[ok]),
                 "ll_old": S.logloss(p_old[ok], yo[ok]), "ll_new": S.logloss(p_new[ok], yo[ok])})
print(pd.DataFrame(rows).round(4).to_string(index=False))

# ── EARLY SEASON: games 1-9, blended with last season like usage._early_usage
path = os.path.join(HERE, "feat_2026_early.parquet")
if os.path.exists(path):
    ea = pd.read_parquet(path)
else:
    ea = F.player_features(F.load(2026), F.load(2025), min_prior=1)
    ea = ea[ea["n_prior"] < 10]
    ea.to_parquet(path, index=False)
ea = ea[(ea["ls_games"] >= 10) & (ea["ls_min"] > 0)].copy()
n = ea["n_prior"]
p_min = ea["ls_min"] / ea["ls_games"]
cur_min = ea["proj_min"]
ea["proj_min_e"] = (n * cur_min + 1.0 * p_min) / (n + 1.0)
K = {"pts": 6.0, "fg2a": 6.0, "fg3a": 8.0, "fta": 6.0}
for k in K:
    prior_rate = ea[f"ls_{k}"] / ea["ls_min"]
    ea[f"re_{k}"] = (n * ea[f"r_{k}"] + K[k] * prior_rate) / (n + K[k])
ea, _ = S.add_rates(ea, F.load(2025))
ea = ea[ea["proj_min_e"] >= 12].copy()
ea["mu_old"] = ea["proj_min_e"] * ea["re_pts"]
ea["e2a"] = ea["proj_min_e"] * ea["re_fg2a"]
ea["e3a"] = ea["proj_min_e"] * ea["re_fg3a"]
ea["efta"] = ea["proj_min_e"] * ea["re_fta"]
ea["q2"], ea["q3"] = ea["p2"].clip(0.2, 0.85), ea["p3"].clip(0.05, 0.6)
ea["mu_new"] = 2 * ea["e2a"] * ea["q2"] + 3 * ea["e3a"] * ea["q3"] + ea["efta"] * ea["pft"]
ea["proj_min"] = ea["proj_min_e"]
y = ea["act_pts"].to_numpy()
print(f"\nEARLY SEASON (games 1-9, 2025-26) rows {len(ea)}  MAE old {np.mean(np.abs(ea.mu_old - y)):.3f} new {np.mean(np.abs(ea.mu_new - y)):.3f}"
      f"  bias old {np.mean(ea.mu_old - y):+.3f} new {np.mean(ea.mu_new - y):+.3f}")
sims_e, _ = S.simulate(ea, par, N=3000, center_resid=True)
base = (n.loc[ea.index] * (ea["cur_pts"] / n.loc[ea.index]) + 6 * ea["ls_pts"] / ea["ls_games"]) / (n.loc[ea.index] + 6)
rows = []
for k in (0.8, 0.9, 1.0, 1.1, 1.2):
    line = np.floor(base.to_numpy() * k) + 0.5
    yo = (y > line).astype(float)
    p_old = S.table_p_over(ea.mu_old.to_numpy(), line, ea.proj_min.to_numpy())
    p_new = (sims_e > line[:, None]).mean(1)
    rows.append({"line": k, "n": len(ea), "hit": yo.mean(), "p_old": p_old.mean(), "p_new": p_new.mean(),
                 "brier_old": S.brier(p_old, yo), "brier_new": S.brier(p_new, yo),
                 "ll_old": S.logloss(p_old, yo), "ll_new": S.logloss(p_new, yo)})
R = pd.DataFrame(rows)
print(R.round(4).to_string(index=False))
print(f"early overall Brier old {R.brier_old.mean():.5f} new {R.brier_new.mean():.5f}; log loss old {R.ll_old.mean():.5f} new {R.ll_new.mean():.5f}")

# ── centred vs raw minutes residuals on the mid-season set ─────────────────
sims_c, _ = S.simulate(te, par, N=3000, center_resid=True)
y = te["act_pts"].to_numpy()
bs_raw, bs_c = [], []
for k in (0.8, 0.9, 1.0, 1.1, 1.2):
    line = np.floor(te["med10_pts"].to_numpy() * k) + 0.5
    yo = (y > line).astype(float)
    bs_raw.append(S.brier((sims > line[:, None]).mean(1), yo))
    bs_c.append(S.brier((sims_c > line[:, None]).mean(1), yo))
print(f"\nmid-season Brier, minutes residuals raw {np.mean(bs_raw):.5f} vs centred {np.mean(bs_c):.5f}")
