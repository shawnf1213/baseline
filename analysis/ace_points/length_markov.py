"""Service games from BREAKS (operator, 2026-10-22): "the amount of service
games a player will have per set also depends on how many times they will
break their opponent / low breaks in a set is more service games for both
players means more chances for aces".

The shipped length (fit.py LEN) takes expected service games from the
scenario construction at the win probability, then adjusts service points
for the server's points per game, his/her serve points won and the
returner's return points won — never the RETURNER'S OWN HOLD, so two big
servers get the same games per set as two weak ones. On 2026 the server's
actual service points ran ~5% higher (ATP) against opponents who hold well
than against those who do not, relative to the projection (length_check.py).

Here: each side's point-win probability on serve (its serve points won
against the other's return points won, odds-ratio combination against the
tour), the hold probability of a game from it, a set as a Markov chain of
games with alternating serve (tie-break at 6-6, not a service game), so the
server's expected service games PER SET come from both hold rates; the
number of sets stays the shared win probability's (scenario construction).

  LEN0  the shipped features, refitted here (reference)
  LEN1  log(expected service games) from the break model instead
  LEN2  LEN0 + log(break-model service games / scenario service games)

Fitted 2024-07..2025-12 (log service points, smearing), scored on 2026:
service-point error by opponent hold, and aces (the live first-serve rate x
its per-tour calibration) with each length.
usage: python length_markov.py"""
import math
import os
import pickle
import sys

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
from src import ace_points as AP  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
recs = pickle.load(open(os.path.join(HERE, "records_h180.pkl"), "rb"))
SH = pickle.load(open(os.path.join(HERE, "shipped_arrays.pkl"), "rb"))
FO = pickle.load(open(os.path.join(HERE, "fit_fs_out.pkl"), "rb"))
SC = pickle.load(open(os.path.join(HERE, "strength_calib_out.pkl"), "rb"))
N = len(recs)
A, SP, SG, wta, hold, fitset = SH["A"], SH["SP"], SH["SG"], SH["wta"], SH["hold"], SH["fitset"]
line, E_SP0, bo5 = SH["line_a"], SH["E_SP"], SH["bo5"]
tour = np.where(wta > 0, "WTA", "ATP")
LIVE = SC["pred"]["C4"]                    # the live aces (first-serve rate x calibration x shipped length)
pwin = np.array([r["p_win"] if r["p_win"] is not None else 0.5 for r in recs], float)

spw0 = np.where(wta > 0, 0.56, 0.62)
rpw0 = 1.0 - spw0
g_srv = np.array([r["g_srv"] for r in recs])
g_ret = np.array([r["g_ret"] for r in recs])
g_opp = np.array([r["g_opp_srv"] for r in recs])
rg_srv = np.array([r["rg_srv"] for r in recs])
spw_S = (g_srv[:, 2] + 300 * spw0) / (g_srv[:, 0] + 300)
rpw_R = (g_ret[:, 2] + 300 * rpw0) / (g_ret[:, 0] + 300)
spw_R = (g_opp[:, 2] + 300 * spw0) / (g_opp[:, 0] + 300)
rpw_S = (rg_srv[:, 2] + 300 * rpw0) / (rg_srv[:, 0] + 300)


def odds(p):
    return p / (1.0 - p)


def inv(o):
    return o / (1.0 + o)


p_S = inv(odds(spw_S) * odds(1.0 - rpw_R) / odds(spw0))     # S wins a point on S's serve
p_R = inv(odds(spw_R) * odds(1.0 - rpw_S) / odds(spw0))     # R wins a point on R's serve


def hold_prob(p):
    q = 1.0 - p
    return p ** 4 * (1 + 4 * q + 10 * q * q) + 20 * p ** 3 * q ** 3 * p * p / (1 - 2 * p * q)


h_S, h_R = hold_prob(p_S), hold_prob(p_R)


def set_service_games(h_s, h_r, s_first):
    """Expected service games S plays in one set (and the set's games)."""
    P = {(0, 0): np.ones_like(h_s)}
    esg = np.zeros_like(h_s)
    eg = np.zeros_like(h_s)
    for k in range(13):
        for i in range(k + 1):
            j = k - i
            pr = P.get((i, j))
            if pr is None:
                continue
            if (i == 6 and j <= 4) or (j == 6 and i <= 4) or i == 7 or j == 7:
                eg += pr * (i + j)
                continue
            if i == 6 and j == 6:
                eg += pr * 13                                  # the tie-break: a game, not a service game
                continue
            s_serves = (k % 2 == 0) == s_first
            win = h_s if s_serves else (1.0 - h_r)
            if s_serves:
                esg += pr
            P[(i + 1, j)] = P.get((i + 1, j), 0.0) + pr * win
            P[(i, j + 1)] = P.get((i, j + 1), 0.0) + pr * (1.0 - win)
    return esg, eg


a1, g1 = set_service_games(h_S, h_R, True)
a2, g2 = set_service_games(h_S, h_R, False)
sg_per_set = (a1 + a2) / 2.0
games_per_set = (g1 + g2) / 2.0
e_sets = np.array([AP._expected_sets(p, t, bool(b)) for p, t, b in zip(pwin, tour, bo5)])
E_SG_break = e_sets * sg_per_set
E_SG_scen = np.array([AP._expected_total_games(p, t, bool(b)) / 2.0 for p, t, b in zip(pwin, tour, bo5)])
print(f"hold S mean ATP {h_S[wta == 0].mean():.3f} WTA {h_S[wta > 0].mean():.3f} | games per set ATP "
      f"{games_per_set[wta == 0].mean():.2f} WTA {games_per_set[wta > 0].mean():.2f}")
print(f"service games: scenario {E_SG_scen[hold].mean():.2f} v break model {E_SG_break[hold].mean():.2f} v actual "
      f"{SG[hold].mean():.2f} | corr with actual (2026): scenario {np.corrcoef(E_SG_scen[hold], SG[hold])[0, 1]:.3f} "
      f"break {np.corrcoef(E_SG_break[hold], SG[hold])[0, 1]:.3f}")

ppsg = (g_srv[:, 0] + 60 * 6.3) / (g_srv[:, 1] + 60)
pprg = (g_ret[:, 0] + 60 * 6.3) / (g_ret[:, 1] + 60)
base = [np.ones(N), np.log(ppsg), np.log(pprg), spw_S, rpw_R, bo5, wta]
DES = {
    "LEN0": np.column_stack([base[0], np.log(np.maximum(1, E_SG_scen))] + base[1:]),
    "LEN1": np.column_stack([base[0], np.log(np.maximum(1, E_SG_break))] + base[1:]),
    "LEN2": np.column_stack([base[0], np.log(np.maximum(1, E_SG_scen))] + base[1:]
                            + [np.log(E_SG_break / np.maximum(1, E_SG_scen))]),
    # the direct form: the opponent's OWN serve and the server's OWN return
    "LEN3": np.column_stack([base[0], np.log(np.maximum(1, E_SG_scen))] + base[1:] + [spw_R, rpw_S]),
    "LEN4": np.column_stack([base[0], np.log(np.maximum(1, E_SG_scen))] + base[1:]
                            + [spw_R, rpw_S, np.log(E_SG_break / np.maximum(1, E_SG_scen))]),
}
ok = (SP > 0) & np.isfinite(E_SP0)
ESP = {}
for k, L in DES.items():
    m = fitset & ok
    coef, *_ = np.linalg.lstsq(L[m], np.log(SP[m]), rcond=None)
    smear = float(np.mean(np.exp(np.log(SP[m]) - L[m] @ coef)))
    ESP[k] = np.exp(L @ coef) * smear
    print(f"{k}: coef {np.round(coef, 4).tolist()} smear {smear:.4f}")

H = hold & ok
print("\n2026 service points: log-error RMSE | actual/projected by the OPPONENT's own serve strength quintile")
for t, w in (("ATP", 0), ("WTA", 1)):
    m = H & (wta == w)
    qs = np.quantile(spw_R[m], [0.2, 0.4, 0.6, 0.8])
    for k in ("shipped", "LEN0", "LEN1", "LEN2", "LEN3", "LEN4"):
        e = E_SP0 if k == "shipped" else ESP[k]
        res = np.log(SP / e)
        cells = []
        for i in range(5):
            lo = -9 if i == 0 else qs[i - 1]
            hi = 9 if i == 4 else qs[i]
            mm = m & (spw_R >= lo) & (spw_R < hi)
            cells.append(f"{SP[mm].mean() / e[mm].mean():.3f}")
        print(f"  {t} {k:7} RMSE {np.sqrt(np.mean(res[m] ** 2)):.4f} | " + " ".join(cells))


def nb_sf(ln, mu, r):
    k = int(math.floor(ln))
    p = r / (r + mu)
    cdf, pmf = 0.0, p ** r
    for i in range(0, k + 1):
        if i > 0:
            pmf *= (i - 1 + r) / i * (1 - p)
        cdf += pmf
    return 1.0 - cdf


print("\n2026 aces (live rate x calibration) with each length: mean | MAE | hit | confident hit | Brier")
over = A > line
Hl = H & np.isfinite(line) & (A != line) & np.isfinite(LIVE)
big_s = spw_S >= np.quantile(spw_S[Hl], 0.8)
big_r = spw_R >= np.quantile(spw_R[Hl], 0.8)
weak_r = spw_R <= np.quantile(spw_R[Hl], 0.2)
for t, w in (("ATP", 0), ("WTA", 1)):
    for name, g in (("ALL", Hl), ("big server v big server", Hl & big_s & big_r),
                    ("big server v weak server", Hl & big_s & weak_r), ("v a big-serving opponent", Hl & big_r),
                    ("v a weak-serving opponent", Hl & weak_r)):
        g = g & (wta == w)
        if g.sum() < 100:
            continue
        cells = []
        for k in ("live", "LEN1", "LEN3", "LEN4"):
            mu = LIVE if k == "live" else LIVE * ESP[k] / E_SP0
            e = np.abs(mu - line) / line
            c = g & (e >= 0.10)
            po = np.array([nb_sf(line[i], mu[i], FO["r_fs"][t]) for i in np.where(g)[0]])
            cells.append(f"{k} {mu[g].mean():.2f} {np.abs(A[g] - mu[g]).mean():.3f} {((mu[g] > line[g]) == over[g]).mean():.3f} "
                         f"{((mu[c] > line[c]) == over[c]).mean():.3f} {np.mean((po - over[g]) ** 2):.4f}")
        print(f"  {t} {name:26} n={g.sum():5} actual {A[g].mean():.2f} | " + " | ".join(cells))
pickle.dump({"E_SG_break": E_SG_break, "ESP": ESP, "h_S": h_S, "h_R": h_R}, open(os.path.join(HERE, "length_markov_out.pkl"), "wb"))
COEF = {}
for k, L in DES.items():
    m = fitset & ok
    c, *_ = np.linalg.lstsq(L[m], np.log(SP[m]), rcond=None)
    COEF[k] = {"coef": [float(v) for v in c], "smear": float(np.mean(np.exp(np.log(SP[m]) - L[m] @ c)))}
import json
json.dump(COEF, open(os.path.join(HERE, "params_length.json"), "w"), indent=1)
