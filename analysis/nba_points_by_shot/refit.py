"""Regenerate nba/_shot_params.py (points by shot type, FREEZE_LOG 38).

    python analysis/nba_points_by_shot/refit.py [--prior-season 2026] [--fit 2025 2026]

Make-rate priors from the prior season's player totals; dispersion and the
minutes spread from walk-forward player-games of the --fit seasons. Prints the
SHOT_PARAMS dict to paste into backend/nba/_shot_params.py — the write is
manual on purpose, as nba/_ratios.py's is. Reads the cached game logs under
backend/nba/_cache (fetch them through the bot's proxy first if missing).
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "backend"))
import numpy as np            # noqa: E402
import pandas as pd           # noqa: E402
import features as F          # noqa: E402
import study as S             # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--prior-season", type=int, default=2026)
ap.add_argument("--fit", type=int, nargs="+", default=[2025, 2026])
a = ap.parse_args()
prior = F.load(a.prior_season)
league, k = {}, {}
for key, (m, att, mn) in {"p2": ("fg2m", "fg2a", 150), "p3": ("fg3m", "fg3a", 100),
                          "pft": ("ftm", "fta", 60)}.items():
    L, kk = S.eb_k(prior, m, att, mn)
    league[key], k[key] = round(float(L), 4), round(float(kk))
frames = []
for season in a.fit:
    f = S.feats(season)
    f, _ = S.add_rates(f, F.load(season - 1))
    f = S.opp_factors(f, season)
    start = f["game_date"].min() + pd.Timedelta(days=45)
    frames.append(f[(f["game_date"] >= start) & (f["proj_min"] >= 12)].copy())
both = pd.concat(frames, ignore_index=True)
S.means(both, True, 0.0)
par = S.fit_dispersion(both)
qs = np.linspace(0.025, 0.975, 20)
out = {"league": league, "k": k,
       "dispersion": {"usage": round(float(par["su2"]), 4), "fg2": round(float(par["s2"]), 4),
                      "fg3": round(float(par["s3"]), 4), "ft_trips": round(float(par["sf"]), 4)},
       "minutes_resid": {f"{lo}-{hi}": [round(float(x), 2) for x in np.quantile(r, qs)]
                         for (lo, hi), r in par["resid"].items()}}
print(f"# {len(both)} walk-forward player-games, seasons {a.fit}; priors from {a.prior_season}")
print("SHOT_PARAMS = " + json.dumps(out, indent=4))
