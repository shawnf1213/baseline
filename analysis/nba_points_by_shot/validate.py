"""The LIVE nba/shots.py on the 2025-26 walk-forward set, its parameters fitted
on 2024-25 only (the test season unseen), against the live pooled table."""
import os, sys, json, time
sys.path.insert(0, os.path.dirname(__file__)); sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "backend"))
import numpy as np, pandas as pd
import study as St
from nba import shots as S

par = json.load(open("par.json"))     # fitted on 2024-25 by study.py
qs = np.linspace(0.025, 0.975, 20)
S.P = {"league": {"p2": 0.547, "p3": 0.3652, "pft": 0.7841}, "k": {"p2": 83, "p3": 308, "pft": 25},
       "dispersion": {"usage": par["su2"], "fg2": par["s2"], "fg3": par["s3"], "ft_trips": par["sf"]},
       "minutes_resid": {k: [float(x) for x in np.quantile(np.array(v), qs)] for k, v in par["resid"].items()}}
te = pd.read_parquet("te_scored.parquet")
# live configuration: full-strength 2P% allowed, two-point total clamped at +/-12%
f2a = 1 + te["adj_fg2a_p100"]; fp2 = 1 + te["adj_fg2pct"]
comb = (f2a * fp2).clip(0.88, 1.12)
te["q2"] = (te["p2"] * comb / f2a).clip(0.05, 0.95)
te["q3"] = te["p3"].clip(0.02, 0.8); te["pft"] = te["pft"].clip(0.3, 0.98)
te["mu_new"] = 2 * te.e2a * te.q2 + 3 * te.e3a * te.q3 + te.efta * te.pft
y = te["act_pts"].to_numpy()
print(f"rows {len(te)}  MAE old {np.mean(np.abs(te.mu_old - y)):.3f}  new {np.mean(np.abs(te.mu_new - y)):.3f}  "
      f"bias old {np.mean(te.mu_old - y):+.3f} new {np.mean(te.mu_new - y):+.3f}")
t0 = time.time()
pmfs = []
for r in te.itertuples(index=False):
    D = S.distribution({"minutes": r.proj_min, "e2a": r.e2a, "e3a": r.e3a, "efta": r.efta,
                        "q2": r.q2, "q3": r.q3, "pft": r.pft})
    pmfs.append(D["pmf"])
print(f"exact distributions for {len(te)} rows in {time.time() - t0:.0f}s")
L = max(len(p) for p in pmfs)
M = np.zeros((len(pmfs), L))
for i, p in enumerate(pmfs):
    M[i, :len(p)] = p
C = np.cumsum(M, axis=1)
def p_over(line):
    idx = np.floor(line).astype(int)
    idx = np.clip(idx, 0, L - 1)
    return 1 - C[np.arange(len(line)), idx]
te["sh3"] = 3 * te["cur_fg3m"] / te["cur_pts"].clip(lower=1)
terc = pd.qcut(te["sh3"], 3, labels=["low 3s", "mid", "high 3s"]).to_numpy()
rows = []
for k in (0.8, 0.9, 1.0, 1.1, 1.2):
    line = np.floor(te["med10_pts"].to_numpy() * k) + 0.5
    yo = (y > line).astype(float)
    po = St.table_p_over(te.mu_old.to_numpy(), line, te.proj_min.to_numpy())
    pn = p_over(line)
    for g in ("all", "low 3s", "mid", "high 3s"):
        m = np.ones(len(te), bool) if g == "all" else (terc == g)
        rows.append({"line": k, "grp": g, "hit": yo[m].mean(), "p_old": po[m].mean(), "p_new": pn[m].mean(),
                     "brier_old": St.brier(po[m], yo[m]), "brier_new": St.brier(pn[m], yo[m]),
                     "ll_old": St.logloss(po[m], yo[m]), "ll_new": St.logloss(pn[m], yo[m])})
R = pd.DataFrame(rows)
pd.set_option("display.width", 200)
print(R[R.grp == "all"].round(4).to_string(index=False))
for g in ("all", "low 3s", "mid", "high 3s"):
    x = R[R.grp == g]
    print(f"{g:8s} Brier old {x.brier_old.mean():.5f} new {x.brier_new.mean():.5f}  log loss old {x.ll_old.mean():.5f} new {x.ll_new.mean():.5f}"
          f"  mean |calib| old {np.mean(np.abs(x.p_old - x.hit)):.4f} new {np.mean(np.abs(x.p_new - x.hit)):.4f}")
R.to_csv("validate_live_raw.csv", index=False)
