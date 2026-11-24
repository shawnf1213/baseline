"""
The NHL walk-forward backtest — docs/models/INTERFACE.md, the 11/03 rule:
"it ships only if it's better (hit rate and projection error) and calibration
isn't worse", measured against what members saw on the NHL before the model:
the L10 lean and the L10 average.

    cd backend
    py -3 -m nhl.backtest                        # local store (backend/nhl/_data/nhl.sqlite)
    py -3 -m nhl.backtest --lines-db URL         # also grade captured book lines (book_line_moves)

Writes analysis/nhl_backtest/report.md and metrics.json.

PROTOCOL (fixed before any result was read)

  Data          every finished regular-season game of 2025-26 and of
                2026-27 to date (backfill.py), the members' L10 population.

  Walk-forward  the store is replayed date by date (stats.replay). Every
                player-game is projected from the State BEFORE its date is
                added: rates, TOI, opponent allowances, arena factors and
                league levels only ever contain earlier games.

  Who counts    skaters with >= 10 prior games (so the L10 is ten games) and
                not absent for 10+ of their team's games; goalies who STARTED,
                with >= 10 prior appearances and a start within their team's
                last 10 games — model.MIN_GAMES / MAX_MISSED / … exactly. The
                model and both baselines are scored on the same rows.

  Windows       evaluation from 2025-11-15 (earlier rows, from a player's 5th
                game, are a burn-in used only to fit the first block's
                dispersion and calibration) to the last stored date.
                  - structural constants (half-lives, shrinkage, opponent
                    regression, home / arena on-off, the points spread
                    weight, the saves blend) are grid-searched ONCE on the
                    2025-26 evaluation rows (Poisson deviance of the mean;
                    TOI on its own MAE) and frozen;
                  - the NB dispersions, the cut-short-start mixture and the
                    calibration slope are refitted at every block boundary
                    (calendar months; 2026-27 to 10-23; the held-out month)
                    on ALL earlier rows only — walk-forward;
                  - the HELD-OUT LAST MONTH (2026-10-24 to the end) is scored
                    with constants fitted only on earlier rows, and nothing
                    is tuned on it.

  Baselines     prior-10 average and season-to-date average (last season's
                when he has no game yet this season). The L10 lean: the side
                he cleared in more of his last 10 at the line; a tie is no
                lean. The L10 over-rate (overs / 10) as a probability for
                the Brier comparison.

  Proxy lines   floor(prior-10 average) + 0.5 — the nearest x.5 (0.5 when
                the average is under 1). x.5 lines never push.

  Pass rule     per market, on the full backtest AND on the held-out month:
                MAE below the L10 average's; hit rate above the L10 lean's
                on the rows where the L10 leans; calibration slope 0.8-1.25;
                Brier no worse than the L10 rate's. Markets are never pooled.

The projection scored is model.py's published number — the continuous (mid-
p) median — and the lean is projection vs line, computed by model.py's own
functions (nb_vec / saves_vec / summarize / line_probs), and the held-out
rows are re-run through model.project() on a State rebuilt from the store
to prove the production path gives the same answers.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import logging
import math
import os
import sys
import time

import numpy as np

from . import model, stats, store

log = logging.getLogger("baseline.nhl.backtest")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.path.join(ROOT, "analysis", "nhl_backtest")

GRID = stats.Grid(toi=(2, 4, 6, 10, 16, None), rate=(10, 20, 40, 80, None),
                  team=(20, 40, None), sv=(None, 40), season=(1.0, 0.7, 0.5, 0.3))
EVAL_START = "2025-11-15"
FIT_END = "2026-05-01"            # structural constants: 2025-26 evaluation rows only
OOS_START = "2026-09-01"          # 2026-27: out of sample for the structural constants
HOLDOUT_START = "2026-10-24"      # the held-out last month
BLOCK_EDGES = ("2025-11-15", "2025-12-01", "2026-01-01", "2026-02-01", "2026-03-01", "2026-04-01",
               "2026-05-01", "2026-10-24")
WARM_MIN = 5

K_GRID = (30.0, 60.0, 120.0, 240.0, 480.0, 960.0, 1920.0)
KSH_GRID = (25.0, 50.0, 100.0, 200.0, 400.0, 800.0, 1600.0)
KOPP_GRID = (5.0, 10.0, 20.0, 40.0, 80.0, 160.0, None)
KTEAM_GRID = (5.0, 10.0, 20.0, 40.0, 80.0, 160.0, None)
KSV_GRID = (250.0, 500.0, 1000.0, 2000.0, 4000.0, 8000.0, 16000.0)
KDISP_GRID = (5.0, 10.0, 20.0, 40.0, 80.0, 160.0, None)
PRIORS = ("position", "role")     # the per-60 shrinkage target: all F / D, or his recent-TOI band

RATE_MARKETS = (("shots", "sog"), ("hits", "hits"), ("blocked_shots", "blocks"), ("hockey_assists", "assists"))
SK_MARKETS = (("shots", "sog"), ("goals", "goals"), ("hockey_assists", "assists"), ("hockey_points", "points"),
              ("blocked_shots", "blocks"), ("hits", "hits"))
SK_COLS = ("toi", "sog", "goals", "assists", "points", "hits", "blocks")
WINDOWS = (("full", EVAL_START, None), ("fit_2025_26", EVAL_START, FIT_END),
           ("oos_2026_27", OOS_START, None), ("holdout", HOLDOUT_START, None))
TOI_BANDS = ((0, 12), (12, 16), (16, 20), (20, 99))


# ── column store for the State's raw features ────────────────────────────────
class _Raw:
    """Accumulates skater_raw / goalie_raw dicts column-wise; .arrays()
    returns the same nested layout with a numpy array in every leaf, which
    stats.flatten_* reads exactly as it reads production scalars."""

    def __init__(self, kind: str):
        self.kind = kind
        self.n = 0
        self.d = None

    def add(self, raw: dict):
        if self.d is None:
            self.d = {}
            for k, v in raw.items():
                if isinstance(v, list):
                    self.d[k] = [({kk: [] for kk in e} if isinstance(e, dict) else
                                  ([[] for _ in e] if isinstance(e, list) else [])) for e in v]
                else:
                    self.d[k] = []
        for k, v in raw.items():
            col = self.d[k]
            if isinstance(v, list):
                for i, e in enumerate(v):
                    if isinstance(e, dict):
                        for kk, vv in e.items():
                            col[i][kk].append(vv)
                    elif isinstance(e, list):
                        for j, vv in enumerate(e):
                            col[i][j].append(vv)
                    else:
                        col[i].append(e)
            else:
                col.append(v)
        self.n += 1

    def arrays(self) -> dict:
        def conv(x):
            if isinstance(x, dict):
                return {k: conv(v) for k, v in x.items()}
            if isinstance(x, list) and x and isinstance(x[0], (list, dict)):
                return [conv(v) for v in x]
            try:
                return np.array(x, dtype=float)
            except (TypeError, ValueError):
                return np.array(x, dtype=object)
        out = {}
        for k, v in (self.d or {}).items():
            if isinstance(v, list) and v and isinstance(v[0], (list, dict)):
                out[k] = [conv(e) for e in v]
            else:
                out[k] = conv(v)
        return out


def mask_raw(x, m):
    """The same nested layout with every array restricted to rows m."""
    if isinstance(x, dict):
        return {k: mask_raw(v, m) for k, v in x.items()}
    if isinstance(x, list):
        return [mask_raw(v, m) for v in x]
    if isinstance(x, np.ndarray):
        return x[m]
    return x


# ── collection: the walk-forward replay ──────────────────────────────────────
def collect(games: list, sk_rows: list, gk_rows: list):
    """Replay the store; before each date, read every playing skater's and
    starting goalie's features. Returns (S raw, S eval cols, G raw, G eval
    cols, final State)."""
    by_s, by_g = {}, {}
    for r in sk_rows:
        by_s.setdefault(r["game_id"], []).append(r)
    for r in gk_rows:
        by_g.setdefault(r["game_id"], []).append(r)
    SR, GR = _Raw("skater"), _Raw("goalie")
    ES = {k: [] for k in ("date", "season", "game_id", "pid", "team", "opp", "home", "neutral")}
    for c in SK_COLS:
        ES[f"y_{c}"] = []
        ES[f"l10_{c}"] = []
        ES[f"szn_{c}"] = []
    EG = {k: [] for k in ("date", "season", "game_id", "pid", "team", "opp", "home", "y_saves", "y_sa",
                          "y_toi", "pulled", "l10_saves", "l10s_saves", "szn_saves")}

    def l10(vals):
        v = list(vals[:10])
        return v + [np.nan] * (10 - len(v))

    def on_date(st: stats.State, day: str, todays: list):
        for g in todays:
            neutral = bool(g.get("neutral_site"))
            for r in by_s.get(g["id"], []):
                pid = r["player_id"]
                p = st.skaters.get(pid)
                if p is None or len(p.log) < WARM_MIN or st.missed(p) >= model.MAX_MISSED:
                    continue
                raw = st.skater_raw(pid, opp=r["opponent"], home=int(r["home"]), neutral=neutral, team=r["team"])
                SR.add(raw)
                ES["date"].append(day)
                ES["season"].append(r["season"])
                ES["game_id"].append(r["game_id"])
                ES["pid"].append(pid)
                ES["team"].append(r["team"])
                ES["opp"].append(r["opponent"])
                ES["home"].append(int(r["home"]))
                ES["neutral"].append(1 if neutral else 0)
                for c in SK_COLS:
                    ES[f"y_{c}"].append(float(r.get(c) or 0))
                    ES[f"l10_{c}"].append(l10(st.values(pid, c, 10)))
                    sa = st.season_avg(pid, c, r["season"])
                    ES[f"szn_{c}"].append(np.nan if sa is None else sa)
            for r in by_g.get(g["id"], []):
                if not r.get("starter"):
                    continue
                pid = r["player_id"]
                gl = st.goalies.get(pid)
                if gl is None or len(gl.log) < WARM_MIN or st.missed_starts(gl) >= model.MAX_MISSED_STARTS:
                    continue
                raw = st.goalie_raw(pid, team=r["team"], opp=r["opponent"], home=int(r["home"]))
                GR.add(raw)
                EG["date"].append(day)
                EG["season"].append(r["season"])
                EG["game_id"].append(r["game_id"])
                EG["pid"].append(pid)
                EG["team"].append(r["team"])
                EG["opp"].append(r["opponent"])
                EG["home"].append(int(r["home"]))
                EG["y_saves"].append(float(r.get("saves") or 0))
                EG["y_sa"].append(float(r.get("shots_against") or 0))
                EG["y_toi"].append(float(r.get("toi") or 0))
                EG["pulled"].append(1 if float(r.get("toi") or 0) < stats.PULLED_TOI else 0)
                EG["l10_saves"].append(l10(st.values(pid, "saves", 10, goalie=True)))
                # information only: his last 10 STARTS (members' L10 includes relief outings)
                EG["l10s_saves"].append(l10([float(x.get("saves") or 0) for x in reversed(gl.log)
                                             if x.get("starter")][:10]))
                sa = st.season_avg(pid, "saves", r["season"], goalie=True)
                EG["szn_saves"].append(np.nan if sa is None else sa)

    st = stats.replay(games, sk_rows, gk_rows, GRID, on_date)

    def typed(k, v):
        if k == "date":
            return np.array(v, dtype="U10")
        if k in ("team", "opp"):
            return np.array(v, dtype=object)
        return np.array(v, dtype=float)
    ES = {k: typed(k, v) for k, v in ES.items()}
    EG = {k: typed(k, v) for k, v in EG.items()}
    return SR.arrays(), ES, GR.arrays(), EG, st


# ── small statistics ─────────────────────────────────────────────────────────
_LGF = np.array([math.lgamma(k + 1.0) for k in range(600)])


def nb_logpmf(y, mu, d):
    """Vectorised log NB pmf, variance = d x mean (core.odds.nb_pmf's
    parameterisation): r = mu / (d - 1), p = 1 / d."""
    y = np.asarray(y, dtype=float).astype(int)
    mu = np.maximum(np.asarray(mu, dtype=float), 1e-9)
    d = np.maximum(np.asarray(d, dtype=float), 1.0 + 1e-6)
    r = np.broadcast_to(mu / (d - 1.0), y.shape).astype(float)
    dd = np.broadcast_to(d, y.shape).astype(float)
    acc = np.zeros(y.shape, dtype=float)
    for j in range(int(y.max()) if y.size else 0):
        m = y > j
        acc[m] += np.log(r[m] + j)
    return acc - _LGF[y] + r * np.log(1.0 / dd) + y * np.log(1.0 - 1.0 / dd)


def golden(fn, lo: float, hi: float, iters: int = 48):
    """argmax of a unimodal fn on [lo, hi] -> (x, fn(x))."""
    g = (math.sqrt(5.0) - 1.0) / 2.0
    a, b = lo, hi
    c, d = b - g * (b - a), a + g * (b - a)
    fc, fd = fn(c), fn(d)
    for _ in range(iters):
        if fc > fd:
            b, d, fd = d, c, fc
            c = b - g * (b - a)
            fc = fn(c)
        else:
            a, c, fc = c, d, fd
            d = a + g * (b - a)
            fd = fn(d)
    x = 0.5 * (a + b)
    return x, fn(x)


def deviance(y, mu) -> float:
    """Mean Poisson deviance — the tuning loss for a count's mean."""
    y = np.asarray(y, dtype=float)
    mu = np.maximum(np.asarray(mu, dtype=float), 1e-9)
    t = np.where(y > 0, y * np.log(np.maximum(y, 1e-12) / mu), 0.0)
    return float(2.0 * np.mean(t - (y - mu)))


def _logit(p):
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    return np.log(p / (1.0 - p))


def _sig(z):
    return 1.0 / (1.0 + np.exp(-z))


def fit_k(p_raw, y) -> float:
    """The calibration slope: max likelihood of y ~ sigmoid(k x logit(p))."""
    z = _logit(p_raw)
    y = np.asarray(y, dtype=float)
    if len(y) < 50:
        return 1.0

    def ll(k):
        q = np.clip(_sig(k * z), 1e-9, 1 - 1e-9)
        return float(np.sum(y * np.log(q) + (1 - y) * np.log(1 - q)))
    return golden(ll, 0.02, 3.0)[0]


def logit_slope(p, y):
    """(intercept, slope) of logistic y ~ a + b x logit(p): the calibration
    slope reported (1 = calibrated, < 1 = overconfident)."""
    x = _logit(np.clip(p, 1e-4, 1 - 1e-4))
    y = np.asarray(y, dtype=float)
    if len(y) < 30 or np.std(x) < 1e-9:
        return None, None
    A = np.column_stack([np.ones_like(x), x])
    w = np.zeros(2)
    for _ in range(50):
        q = _sig(A @ w)
        W = q * (1 - q) + 1e-9
        H = (A.T * W) @ A + np.eye(2) * 1e-8
        step = np.linalg.solve(H, A.T @ (y - q))
        w = w + step
        if np.max(np.abs(step)) < 1e-10:
            break
    return float(w[0]), float(w[1])


# ── tuning (2025-26 evaluation rows only) ────────────────────────────────────
def _fS(S, P):
    return stats.flatten_skater(S, stats.skater_index(GRID, P))


def _fG(G, P):
    return stats.flatten_goalie(G, stats.goalie_index(GRID, P))


def _copy(P):
    return json.loads(json.dumps(P))


def fit_pull(sa_team, y_sa, y_saves, pulled) -> dict:
    """The cut-short-start mixture from earlier starts: share, shot fractions
    (actual over projected team shots) and the short starts' save %."""
    pl = np.asarray(pulled, dtype=bool)
    out = {"p": float(np.mean(pl)) if len(pl) else model.PULL["p"]}
    full = ~pl
    out["phi_full"] = float(np.sum(y_sa[full]) / max(np.sum(sa_team[full]), 1e-9)) if full.any() else 1.0
    out["phi_pull"] = float(np.sum(y_sa[pl]) / max(np.sum(sa_team[pl]), 1e-9)) if pl.any() else 0.5
    out["sv_pull"] = float(np.sum(y_saves[pl]) / max(np.sum(y_sa[pl]), 1e-9)) if pl.any() else 0.8
    return {k: round(v, 4) for k, v in out.items()}


def tune(S, ES, G, EG, fit_s, fit_g, trans_s=None) -> tuple:
    """Grid-search the structural constants on the 2025-26 rows (and the
    season-boundary discount on `trans_s`, the 2026-27 rows before the
    held-out month). Returns (PARAMS-shaped dict, log of every comparison)."""
    Sf = mask_raw(S, fit_s)
    ys = {c: ES[f"y_{c}"][fit_s] for c in SK_COLS}
    P = _copy(model.PARAMS)
    P["season_disc"] = 1.0           # inert on 2025-26: nobody has a previous season in the store
    tl = {"rows_skater": int(fit_s.sum()), "rows_goalie": int(fit_g.sum())}

    # 1. TOI half-life, on TOI itself
    errs = {}
    for h in GRID.toi:
        P["toi_hl"] = h
        f = _fS(Sf, P)
        toi = (f["n_games"] * f["toi_ew"] + model.TOI_K * f["pos_toi"]) / (f["n_games"] + model.TOI_K)
        errs[str(h)] = round(float(np.mean(np.abs(toi - ys["toi"]))), 4)
    P["toi_hl"] = min(GRID.toi, key=lambda h: errs[str(h)])
    tl["toi_mae_by_halflife"] = errs

    def dev(market, stat, PP):
        return deviance(ys[stat], model.skater_means(_fS(Sf, PP), PP)[stat])

    def tune_market(market, stat, venue: bool) -> dict:
        PP = _copy(P)
        PP[market].update(k_opp=None, home=False)
        if market in ("hits", "blocked_shots"):
            PP[market]["venue"] = venue
        best = None
        grid_log = {}
        for prior in PRIORS:
            for H in GRID.rate:
                for K in K_GRID:
                    PP[market].update(prior=prior, rate_hl=H, k=K)
                    v = dev(market, stat, PP)
                    grid_log[f"{prior}|{H}|{K}"] = round(v, 6)
                    if best is None or v < best[0]:
                        best = (v, prior, H, K)
        PP[market].update(prior=best[1], rate_hl=best[2], k=best[3])
        by_prior = {pr: min(v for k, v in grid_log.items() if k.startswith(pr + "|")) for pr in PRIORS}
        return {"P": PP, "dev_rate": best[0], "grid": grid_log, "best_by_prior": by_prior}

    # 2. per-60 rates with no opponent / home / arena term: the shrinkage
    #    target (all F/D, or players in his role), the half-life and K
    stage = {}
    for market, stat in RATE_MARKETS:
        r = tune_market(market, stat, venue=False)
        P[market].update({k: r["P"][market][k] for k in ("prior", "rate_hl", "k")})
        P[market].update(k_opp=None, home=False)
        if market in ("hits", "blocked_shots"):
            P[market]["venue"] = False
        stage[market] = {"prior": P[market]["prior"], "rate_hl": P[market]["rate_hl"], "k": P[market]["k"],
                         "dev_rate_only": round(r["dev_rate"], 6),
                         "dev_best_by_prior": {k: round(v, 6) for k, v in r["best_by_prior"].items()}}

    # 3. ONE opponent half-life for every skater market (the State reads one),
    #    chosen by the summed relative improvement; then k_opp per market
    th_score = {}
    for th in GRID.team:
        P["team_hl"] = th
        tot = 0.0
        for market, stat in RATE_MARKETS:
            base = dev(market, stat, P)
            PP = _copy(P)
            bestv = base
            for k in KOPP_GRID:
                PP[market]["k_opp"] = k
                bestv = min(bestv, dev(market, stat, PP))
            tot += (base - bestv) / base
        th_score[str(th)] = round(tot, 6)
    P["team_hl"] = max(GRID.team, key=lambda th: th_score[str(th)])
    tl["team_halflife_score"] = th_score
    for market, stat in RATE_MARKETS:
        PP = _copy(P)
        res = {}
        for k in KOPP_GRID:
            PP[market]["k_opp"] = k
            res[str(k)] = round(dev(market, stat, PP), 6)
        P[market]["k_opp"] = min(KOPP_GRID, key=lambda k: res[str(k)])
        stage[market]["k_opp_dev"] = res
        # home factor: kept only if it lowers the deviance
        off = res[str(P[market]["k_opp"])]
        PP = _copy(P)
        PP[market]["home"] = True
        on = dev(market, stat, PP)
        P[market]["home"] = bool(on < off)
        stage[market]["home_dev"] = {"off": off, "on": round(on, 6)}

    # 4. the arena factor (hits, blocked shots): the whole market re-tuned with
    #    it on; kept only if the best venue-on fit beats the best venue-off fit.
    #    The arena factors themselves are walk-forward (estimated from earlier
    #    games only), so the comparison is out of sample for them.
    for market, stat in (("hits", "hits"), ("blocked_shots", "blocks")):
        off_dev = dev(market, stat, P)
        r = tune_market(market, stat, venue=True)
        PV = r["P"]
        res = {}
        for k in KOPP_GRID:
            PV[market]["k_opp"] = k
            res[str(k)] = round(dev(market, stat, PV), 6)
        PV[market]["k_opp"] = min(KOPP_GRID, key=lambda k: res[str(k)])
        on_noh = res[str(PV[market]["k_opp"])]
        PV[market]["home"] = True
        on_h = dev(market, stat, PV)
        PV[market]["home"] = bool(on_h < on_noh)
        on_dev = min(on_h, on_noh)
        stage[market]["venue"] = {"off_best": round(off_dev, 6), "on_best": round(on_dev, 6),
                                  "on_params": {k: PV[market][k] for k in ("prior", "rate_hl", "k", "k_opp", "home")}}
        if on_dev < off_dev:
            P[market] = PV[market]
            P[market]["venue"] = True
        else:
            P[market]["venue"] = False

    # 5. goals = shots x shooting %: the shooting % target (F/D or his role
    #    band), half-life and shrinkage, then finishing against
    best = None
    sh_log = {}
    for prior in PRIORS:
        for H in GRID.rate:
            for K in KSH_GRID:
                PP = _copy(P)
                PP["goals"].update(prior=prior, sh_hl=H, k_sh=K, k_opp=None)
                v = dev("goals", "goals", PP)
                sh_log[f"{prior}|{H}|{K}"] = round(v, 6)
                if best is None or v < best[0]:
                    best = (v, prior, H, K)
    P["goals"].update(prior=best[1], sh_hl=best[2], k_sh=best[3], k_opp=None)
    res = {}
    for k in KOPP_GRID:
        PP = _copy(P)
        PP["goals"]["k_opp"] = k
        res[str(k)] = round(dev("goals", "goals", PP), 6)
    P["goals"]["k_opp"] = min(KOPP_GRID, key=lambda k: res[str(k)])
    stage["goals"] = {"prior": best[1], "sh_hl": best[2], "k_sh": best[3], "k_opp_dev": res,
                      "dev_best_by_prior": {pr: min(v for kk, v in sh_log.items() if kk.startswith(pr + "|"))
                                            for pr in PRIORS}}

    # 6. points: the COMBO-rule spread weight, by NB likelihood
    f = _fS(Sf, P)
    mu = model.skater_means(f, P)["points"]
    kd_ll = {}
    for kd in KDISP_GRID:
        def ll(d, kd=kd):
            return float(np.sum(nb_logpmf(ys["points"], mu, model.points_dispersion(f, d, kd))))
        d_best, l_best = golden(ll, 1.0001, 3.0)
        kd_ll[str(kd)] = {"d_league": round(d_best, 4), "loglik": round(l_best, 3)}
    P["hockey_points"]["k_disp"] = max(KDISP_GRID, key=lambda kd: kd_ll[str(kd)]["loglik"])
    stage["hockey_points"] = {"k_disp_loglik": kd_ll}

    # 6b. the season-boundary discount — the one structural constant 2025-26
    #     cannot inform (nobody has a previous season in the store, so the
    #     half-lives above were only ever tested inside one season). Fitted on
    #     the 2026-27 rows BEFORE the held-out month, the only earlier rows that
    #     cross a season boundary; one discount for every skater rate (points
    #     follow from goals and assists and are not counted twice).
    if trans_s is not None and int(trans_s.sum()) >= 500:
        St = mask_raw(S, trans_s)
        yt = {c: ES[f"y_{c}"][trans_s] for c in SK_COLS}
        lam_log = {}
        for lam in GRID.season:
            PP = _copy(P)
            PP["season_disc"] = lam
            mmt = model.skater_means(_fS(St, PP), PP)
            lam_log[str(lam)] = {stat: round(deviance(yt[stat], mmt[stat]), 6)
                                 for _m, stat in SK_MARKETS if stat != "points"}
        ref = lam_log[str(1.0)]
        score = {lam: sum((ref[s] - v) / ref[s] for s, v in lam_log[lam].items()) for lam in lam_log}
        P["season_disc"] = float(max(score, key=score.get))
        stage["season_disc"] = {"rows": int(trans_s.sum()), "deviance_by_discount": lam_log,
                                "relative_gain": {k: round(v, 6) for k, v in score.items()},
                                "chosen": P["season_disc"]}
    for market, stat in SK_MARKETS:
        PP = P
        stage.setdefault(market, {})["dev_final"] = round(dev(market, stat, PP), 6)

    # 7. saves: the shots-against blend, save % shrinkage, home
    Gf = mask_raw(G, fit_g)
    yg = {k: EG[k][fit_g] for k in ("y_saves", "y_sa", "pulled")}
    best = None
    sv_log = {}
    for th in GRID.team:
        for kt in KTEAM_GRID:
            for svh in GRID.sv:
                for ksv in KSV_GRID:
                    for home in (False, True):
                        PP = _copy(P)
                        PP["saves"].update(team_hl=th, k_team=kt, sv_hl=svh, k_sv=ksv, home=home)
                        gm = model.goalie_mean(_fG(Gf, PP), PP)
                        pull = fit_pull(gm["sa_team"], yg["y_sa"], yg["y_saves"], yg["pulled"])
                        v = deviance(yg["y_saves"], model.saves_mean(gm["sa_team"], gm["sv"], pull))
                        sv_log[f"{th}|{kt}|{svh}|{ksv}|{int(home)}"] = round(v, 6)
                        if best is None or v < best[0]:
                            best = (v, th, kt, svh, ksv, home)
    P["saves"].update(team_hl=best[1], k_team=best[2], sv_hl=best[3], k_sv=best[4], home=best[5])
    # the factor terms against a no-information baseline (league shots, league save %)
    PP = _copy(P)
    PP["saves"].update(k_team=None, k_sv=1e12, home=False)
    gm0 = model.goalie_mean(_fG(Gf, PP), PP)
    pull0 = fit_pull(gm0["sa_team"], yg["y_sa"], yg["y_saves"], yg["pulled"])
    # the save % profile at the chosen team settings: how much his own save % matters
    sv_profile = {f"{svh}|{ksv}": sv_log[f"{best[1]}|{best[2]}|{svh}|{ksv}|{int(best[5])}"]
                  for svh in GRID.sv for ksv in KSV_GRID}
    PP = _copy(P)
    PP["saves"]["k_sv"] = 1e12
    gm1 = model.goalie_mean(_fG(Gf, PP), PP)
    pull1 = fit_pull(gm1["sa_team"], yg["y_sa"], yg["y_saves"], yg["pulled"])
    stage["saves"] = {"best_dev": round(best[0], 6), "league_only_dev":
                      round(deviance(yg["y_saves"], model.saves_mean(gm0["sa_team"], gm0["sv"], pull0)), 6),
                      "league_save_pct_dev": round(deviance(yg["y_saves"],
                                                            model.saves_mean(gm1["sa_team"], gm1["sv"], pull1)), 6),
                      "save_pct_profile": sv_profile, "n_combos": len(sv_log)}
    tl["stages"] = stage
    return P, tl


# ── walk-forward scoring ─────────────────────────────────────────────────────
def _blocks(dates: np.ndarray, warm: np.ndarray, ev: np.ndarray) -> np.ndarray:
    """-1 = burn-in, 0..B-1 = evaluation block, -2 = unused."""
    b = np.full(len(dates), -2, dtype=int)
    b[warm] = -1
    for i, lo in enumerate(BLOCK_EDGES):
        hi = BLOCK_EDGES[i + 1] if i + 1 < len(BLOCK_EDGES) else "9999-12-31"
        m = ev & (dates >= lo) & (dates < hi)
        b[m] = i
    return b


def proxy_line(l10: np.ndarray) -> np.ndarray:
    """floor(prior-10 average) + 0.5 — the nearest x.5; 0.5 under an average of 1."""
    avg = np.nanmean(l10, axis=1)
    return np.floor(avg) + 0.5


def l10_counts(l10: np.ndarray, line: np.ndarray):
    """(overs, unders) of the prior 10 at the line (x.5: no pushes)."""
    v = l10
    ok = ~np.isnan(v)
    over = np.sum(ok & (v > line[:, None]), axis=1)
    under = np.sum(ok & (v < line[:, None]), axis=1)
    return over.astype(float), under.astype(float)


def walk(S, ES, G, EG, P, warm_s, ev_s, warm_g, ev_g, verbose: bool = False) -> dict:
    """Per market and row: projection (mid-p median), mean, raw settled
    P(over) at the proxy line, calibrated P(over), and the dispersion /
    slope used — with every block's constants fitted on earlier rows."""
    out = {"blocks": {}, "rows": {}}
    fS = _fS(S, P)
    mm = model.skater_means(fS, P)
    bS = _blocks(ES["date"], warm_s, ev_s)
    B = len(BLOCK_EDGES)
    kd = (P.get("hockey_points") or {}).get("k_disp")
    for market, stat in SK_MARKETS:
        t0 = time.time()
        y = ES[f"y_{stat}"]
        L = proxy_line(ES[f"l10_{stat}"])
        yo = (y > L).astype(float)
        mu = np.asarray(mm[stat], dtype=float)
        n = len(y)
        proj, mean, praw, pcal = (np.full(n, np.nan) for _ in range(4))
        dcol, kcol = np.full(n, np.nan), np.full(n, np.nan)

        def fit_d(m):
            if market == "hockey_points":
                fm = {k: fS[k][m] for k in ("pts_mean", "pts_var", "pts_n")}

                def ll(d):
                    return float(np.sum(nb_logpmf(y[m], mu[m], model.points_dispersion(fm, d, kd))))
            else:
                def ll(d):
                    return float(np.sum(nb_logpmf(y[m], mu[m], d)))
            return round(golden(ll, 1.0001, 4.0)[0], 3)

        def score(rows, d, k):
            if market == "hockey_points":
                fm = {kk: fS[kk][rows] for kk in ("pts_mean", "pts_var", "pts_n")}
                drow = np.asarray(model.points_dispersion(fm, d, kd), dtype=float)
            else:
                drow = np.full(len(rows), d)
            for j, i in enumerate(rows):
                pmf = model.nb_vec(mu[i], float(drow[j]))
                sm = model.summarize(pmf)
                lp = model.line_probs(pmf, float(L[i]))
                proj[i], mean[i], praw[i] = sm["median"], sm["mean"], lp["p_over"]
                pcal[i] = float(_sig(k * _logit(lp["p_over"])))
                dcol[i], kcol[i] = float(drow[j]), k

        blog = []
        wm = np.where(bS == -1)[0]
        d_w = fit_d(bS == -1) if len(wm) else model.DISPERSION[market]
        score(wm, d_w, 1.0)
        blog.append({"block": "burn-in", "rows": int(len(wm)), "dispersion": d_w, "k": 1.0})
        for b in range(B):
            rows = np.where(bS == b)[0]
            if not len(rows):
                continue
            prior = (bS >= -1) & (bS < b)
            d_b = fit_d(prior)
            k_b = round(fit_k(praw[prior], yo[prior]), 3)
            score(rows, d_b, k_b)
            blog.append({"block": BLOCK_EDGES[b], "rows": int(len(rows)), "fit_rows": int(prior.sum()),
                         "dispersion": d_b, "k": k_b})
        out["blocks"][market] = blog
        out["rows"][market] = {"y": y, "L": L, "proj": proj, "mean": mean, "praw": praw, "pcal": pcal,
                               "d": dcol, "k": kcol, "block": bS, "mu": mu}
        if verbose:
            print(f"  walk {market}: {time.time() - t0:.1f}s", flush=True)

    # saves
    t0 = time.time()
    fG = _fG(G, P)
    gm = model.goalie_mean(fG, P)
    sa_team = np.asarray(gm["sa_team"], dtype=float)
    sv = np.asarray(gm["sv"], dtype=float)
    bG = _blocks(EG["date"], warm_g, ev_g)
    y = EG["y_saves"]
    L = proxy_line(EG["l10_saves"])
    yo = (y > L).astype(float)
    n = len(y)
    proj, mean, praw, pcal = (np.full(n, np.nan) for _ in range(4))
    dcol, kcol = np.full(n, np.nan), np.full(n, np.nan)
    pulls = {}

    def fit_saves(m):
        pull = fit_pull(sa_team[m], EG["y_sa"][m], EG["y_saves"][m], EG["pulled"][m])

        def ll(d):
            mu_f = sa_team[m] * pull["phi_full"] * sv[m]
            mu_p = sa_team[m] * pull["phi_pull"] * pull["sv_pull"]
            lf = math.log(max(1 - pull["p"], 1e-9)) + nb_logpmf(y[m], mu_f, 1 + sv[m] * (d - 1))
            lpp = math.log(max(pull["p"], 1e-9)) + nb_logpmf(y[m], mu_p, 1 + pull["sv_pull"] * (d - 1))
            return float(np.sum(np.logaddexp(lf, lpp)))
        return round(golden(ll, 1.0001, 4.0)[0], 3), pull

    def score_g(rows, d, k, pull):
        for i in rows:
            pmf = model.saves_vec(sa_team[i], sv[i], d, pull)
            sm = model.summarize(pmf)
            lp = model.line_probs(pmf, float(L[i]))
            proj[i], mean[i], praw[i] = sm["median"], sm["mean"], lp["p_over"]
            pcal[i] = float(_sig(k * _logit(lp["p_over"])))
            dcol[i], kcol[i] = d, k

    blog = []
    wm = np.where(bG == -1)[0]
    if len(wm):
        d_w, pull_w = fit_saves(bG == -1)
    else:
        d_w, pull_w = model.DISPERSION["saves"], dict(model.PULL)
    score_g(wm, d_w, 1.0, pull_w)
    blog.append({"block": "burn-in", "rows": int(len(wm)), "dispersion": d_w, "k": 1.0, "pull": pull_w})
    for b in range(B):
        rows = np.where(bG == b)[0]
        if not len(rows):
            continue
        prior = (bG >= -1) & (bG < b)
        d_b, pull_b = fit_saves(prior)
        k_b = round(fit_k(praw[prior], yo[prior]), 3)
        score_g(rows, d_b, k_b, pull_b)
        pulls[b] = pull_b
        blog.append({"block": BLOCK_EDGES[b], "rows": int(len(rows)), "fit_rows": int(prior.sum()),
                     "dispersion": d_b, "k": k_b, "pull": pull_b})
    out["blocks"]["saves"] = blog
    out["rows"]["saves"] = {"y": y, "L": L, "proj": proj, "mean": mean, "praw": praw, "pcal": pcal,
                            "d": dcol, "k": kcol, "block": bG, "mu": np.asarray(model.saves_mean(sa_team, sv), float),
                            "sa_team": sa_team, "sv": sv}
    out["pulls"] = pulls
    out["toi_proj"] = np.asarray(mm["toi"], dtype=float)
    if verbose:
        print(f"  walk saves: {time.time() - t0:.1f}s", flush=True)
    return out


# ── metrics ──────────────────────────────────────────────────────────────────
def _f(x, nd=4):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), nd)


def reliability(pcal: np.ndarray, yo: np.ndarray) -> list:
    """5-point bins of P(lean): n, mean stated, hit rate."""
    plean = np.maximum(pcal, 1 - pcal)
    hit = np.where(pcal >= 0.5, yo, 1 - yo)
    out = []
    for lo in range(50, 100, 5):
        hi = lo + 5
        m = (plean * 100 >= lo) & ((plean * 100 < hi) if hi < 100 else (plean * 100 <= 100))
        if m.sum():
            out.append({"bin": f"{lo}-{hi}", "n": int(m.sum()), "stated": _f(100 * np.mean(plean[m]), 1),
                        "hit": _f(100 * np.mean(hit[m]), 1)})
    return out


def market_metrics(sel, r: dict, l10: np.ndarray, szn: np.ndarray, starts_l10: np.ndarray = None) -> dict:
    """Every number the pass rule reads, for one market on one window, plus
    context the rule does not read (marked as such in the report)."""
    y, L, proj, mean, pcal = r["y"][sel], r["L"][sel], r["proj"][sel], r["mean"][sel], r["pcal"][sel]
    lv = l10[sel]
    avg10 = np.nanmean(lv, axis=1)
    med10 = np.nanmedian(lv, axis=1)
    sz = szn[sel]
    n = int(len(y))
    if n == 0:
        return {"n": 0}
    out = {"n": n}
    out["mae_model"] = _f(np.mean(np.abs(y - proj)))
    out["rmse_model"] = _f(np.sqrt(np.mean((y - proj) ** 2)))
    out["mae_l10"] = _f(np.mean(np.abs(y - avg10)))
    out["rmse_l10"] = _f(np.sqrt(np.mean((y - avg10) ** 2)))
    okz = ~np.isnan(sz)
    out["n_season"] = int(okz.sum())
    out["mae_season"] = _f(np.mean(np.abs(y[okz] - sz[okz]))) if okz.any() else None
    out["rmse_season"] = _f(np.sqrt(np.mean((y[okz] - sz[okz]) ** 2))) if okz.any() else None
    out["mae_l10_median"] = _f(np.mean(np.abs(y - med10)))
    out["rmse_mean"] = _f(np.sqrt(np.mean((y - mean) ** 2)))
    out["bias_mean"] = _f(np.mean(y - mean))
    out["avg_actual"] = _f(np.mean(y))
    out["avg_projection"] = _f(np.mean(proj))
    yo = (y > L).astype(float)
    lean_over = proj > L
    hit = (yo == 1) == lean_over
    over10, under10 = l10_counts(lv, L)
    has = over10 != under10
    l10_over = over10 > under10
    out["over_rate"] = _f(np.mean(yo))
    out["model_over_share"] = _f(np.mean(lean_over))
    out["hit_model_all"] = _f(np.mean(hit))
    out["n_l10_lean"] = int(has.sum())
    out["hit_l10"] = _f(np.mean(((yo == 1) == l10_over)[has])) if has.any() else None
    out["hit_model_same"] = _f(np.mean(hit[has])) if has.any() else None
    out["disagree_n"] = int(np.sum(has & (lean_over != l10_over)))
    if out["disagree_n"]:
        dm = has & (lean_over != l10_over)
        out["disagree_model_hit"] = _f(np.mean(hit[dm]))
    a, b = logit_slope(pcal, yo)
    out["cal_intercept"], out["cal_slope"] = _f(a), _f(b)
    out["brier_model"] = _f(np.mean((pcal - yo) ** 2), 5)
    out["brier_l10"] = _f(np.mean((over10 / 10.0 - yo) ** 2), 5)
    out["reliability"] = reliability(pcal, yo)
    crit = {
        "mae": out["mae_model"] is not None and out["mae_l10"] is not None and out["mae_model"] < out["mae_l10"],
        "hit": (out["hit_model_same"] is not None and out["hit_l10"] is not None
                and out["hit_model_same"] > out["hit_l10"]),
        "slope": out["cal_slope"] is not None and 0.8 <= out["cal_slope"] <= 1.25,
        "brier": out["brier_model"] is not None and out["brier_l10"] is not None
                 and out["brier_model"] <= out["brier_l10"],
    }
    out["criteria"] = crit
    out["pass"] = all(crit.values())
    # ── context, NOT read by the pass rule ──────────────────────────────────
    # The naive UNDER: proxy lines sit above the median of a right-skewed
    # count, so UNDER wins by default; both leans are shown against it.
    out["hit_under_same"] = _f(np.mean((yo == 0)[has])) if has.any() else None
    # A less noisy line: floor(season-to-date average) + 0.5. The L10 proxy
    # line inherits the L10's noise, which flatters any model that regresses
    # to a longer mean; this line uses more games. The model's lean at any
    # x.5 line is projection > line (the mid-p property), so no re-pricing.
    if okz.any():
        Ls = np.floor(sz[okz]) + 0.5
        yos = y[okz] > Ls
        lean_s = proj[okz] > Ls
        o_s, u_s = l10_counts(lv[okz], Ls)
        has_s = o_s != u_s
        out["season_line"] = {
            "n": int(okz.sum()), "n_l10_lean": int(has_s.sum()), "over_rate": _f(np.mean(yos)),
            "hit_model_all": _f(np.mean(lean_s == yos)),
            "hit_model_same": _f(np.mean((lean_s == yos)[has_s])) if has_s.any() else None,
            "hit_l10": _f(np.mean(((o_s > u_s) == yos)[has_s])) if has_s.any() else None,
            "hit_under_same": _f(np.mean((~yos)[has_s])) if has_s.any() else None}
    # Saves: members' L10 counts relief outings; a starts-only L10 is the
    # stronger naive baseline for a starter's prop.
    if starts_l10 is not None:
        ls = starts_l10[sel]
        avg_s = np.nanmean(ls, axis=1)
        ok = ~np.isnan(avg_s)
        Lst = np.floor(avg_s[ok]) + 0.5
        yo2 = y[ok] > Lst
        lean2 = proj[ok] > Lst
        o2, u2 = l10_counts(ls[ok], Lst)
        has2 = o2 != u2
        out["starts_l10"] = {
            "n": int(ok.sum()), "mae_starts_l10": _f(np.mean(np.abs(y[ok] - avg_s[ok]))),
            "n_lean": int(has2.sum()),
            "hit_model_same": _f(np.mean((lean2 == yo2)[has2])) if has2.any() else None,
            "hit_starts_l10": _f(np.mean(((o2 > u2) == yo2)[has2])) if has2.any() else None}
    return out


def tier_bias(ES, EG, W: dict, lo: str, hi: str = None) -> dict:
    """Coherence check (memory: data must make sense): within tiers of the
    player's own season-to-date average, the model's mean against what
    happened. A prior that drags stars down and depth players up shows here
    long before it shows in a hit rate."""
    out = {}
    tiers = (("bottom 40%", 0.0, 0.4), ("middle 40%", 0.4, 0.8), ("top 20%", 0.8, 0.95), ("top 5%", 0.95, 1.0001))
    for market, stat in SK_MARKETS + (("saves", "saves"),):
        r = W["rows"][market]
        E = EG if market == "saves" else ES
        sel = (r["block"] >= 0) & (E["date"] >= lo) & ((E["date"] < hi) if hi else True)
        sz = E[f"szn_{stat}"][sel]
        mu, y = r["mu"][sel], r["y"][sel]
        ok = ~np.isnan(sz)
        if ok.sum() < 50:
            continue
        sz, mu, y = sz[ok], mu[ok], y[ok]
        row = {}
        for (name, a, b) in tiers:
            qa, qb = np.quantile(sz, a), np.quantile(sz, min(b, 1.0))
            m = (sz >= qa) & ((sz < qb) if b < 1.0 else (sz <= qb))
            if m.sum():
                row[name] = {"n": int(m.sum()), "projected": _f(np.mean(mu[m])), "actual": _f(np.mean(y[m])),
                             "ratio": _f(np.mean(y[m]) / max(np.mean(mu[m]), 1e-9))}
        out[market] = row
    return out


def evaluate(ES, EG, W: dict) -> dict:
    """{window: {market: metrics}} plus TOI-band detail on the full window."""
    res = {}
    for name, lo, hi in WINDOWS:
        res[name] = {}
        for market, stat in SK_MARKETS:
            r = W["rows"][market]
            sel = (r["block"] >= 0) & (ES["date"] >= lo) & ((ES["date"] < hi) if hi else True)
            res[name][market] = market_metrics(sel, r, ES[f"l10_{stat}"], ES[f"szn_{stat}"])
        r = W["rows"]["saves"]
        sel = (r["block"] >= 0) & (EG["date"] >= lo) & ((EG["date"] < hi) if hi else True)
        res[name]["saves"] = market_metrics(sel, r, EG["l10_saves"], EG["szn_saves"], EG["l10s_saves"])
    bands = {}
    for market, stat in SK_MARKETS:
        r = W["rows"][market]
        bands[market] = {}
        for lo, hi in TOI_BANDS:
            sel = (r["block"] >= 0) & (W["toi_proj"] >= lo) & (W["toi_proj"] < hi)
            m = market_metrics(sel, r, ES[f"l10_{stat}"], ES[f"szn_{stat}"])
            m.pop("reliability", None)
            bands[market][f"{lo}-{hi}"] = m
    res["toi_bands_full"] = bands
    return res


# ── checks ───────────────────────────────────────────────────────────────────
def venue_split_check(games: list, sk_rows: list, gk_rows: list) -> dict:
    """Arena factors estimated on Oct-Dec 2025 vs Jan-Apr 2026: does the
    scorer bias persist? Correlation across arenas and the spread."""
    g1 = [g for g in games if "2025-10-01" <= g["date"] < "2026-01-01"]
    g2 = [g for g in games if "2026-01-01" <= g["date"] < "2026-05-01"]
    grid = stats.Grid(toi=(6,), rate=(40,), team=(40,), sv=(None,))
    out = {}
    v = []
    for gs in (g1, g2):
        ids = {g["id"] for g in gs}
        st = stats.replay(gs, [r for r in sk_rows if r["game_id"] in ids],
                          [r for r in gk_rows if r["game_id"] in ids], grid)
        v.append(st.venue_factors())
    for s in stats.VENUE_STATS:
        common = sorted(set(v[0]) & set(v[1]))
        a = np.array([math.log(v[0][t][s]) for t in common if s in v[0][t] and s in v[1][t]])
        b = np.array([math.log(v[1][t][s]) for t in common if s in v[0][t] and s in v[1][t]])
        out[s] = {"arenas": int(len(a)), "corr_log_factor": _f(np.corrcoef(a, b)[0, 1]) if len(a) > 3 else None,
                  "sd_log_first_half": _f(np.std(a)), "sd_log_second_half": _f(np.std(b))}
    return out


def constants_match(P: dict, W: dict) -> dict:
    """Do model.py's constants equal what this run fitted (structural ones,
    and the held-out block's dispersion / slope / mixture)?"""
    hb = len(BLOCK_EDGES) - 1
    diffs = []

    def same(a, b):
        if isinstance(a, float) or isinstance(b, float):
            try:
                return abs(float(a) - float(b)) < 1e-9
            except (TypeError, ValueError):
                return False
        return a == b
    for k, v in P.items():
        mv = model.PARAMS.get(k)
        if isinstance(v, dict):
            for kk, vv in v.items():
                if not same(vv, (mv or {}).get(kk)):
                    diffs.append(f"PARAMS[{k}][{kk}] fitted {vv} model {(mv or {}).get(kk)}")
        elif not same(v, mv):
            diffs.append(f"PARAMS[{k}] fitted {v} model {mv}")
    for market in model.MARKETS:
        last = [b for b in W["blocks"][market] if b["block"] == BLOCK_EDGES[hb]]
        if not last:
            continue
        if not same(last[0]["dispersion"], model.DISPERSION.get(market)):
            diffs.append(f"DISPERSION[{market}] fitted {last[0]['dispersion']} model {model.DISPERSION.get(market)}")
        if not same(last[0]["k"], model.CALIBRATION_K.get(market)):
            diffs.append(f"CALIBRATION_K[{market}] fitted {last[0]['k']} model {model.CALIBRATION_K.get(market)}")
    pb = W["pulls"].get(hb)
    if pb:
        for k, v in pb.items():
            if not same(v, model.PULL.get(k)):
                diffs.append(f"PULL[{k}] fitted {v} model {model.PULL.get(k)}")
    return {"match": not diffs, "diffs": diffs}


def consistency_check(ES, EG, W, games, n_dates: int = 3, per_date: int = 40) -> dict:
    """Re-run held-out rows through model.project() on a State rebuilt from
    the store by stats.build_state — the production path — and compare."""
    rng = np.random.default_rng(20261124)
    hb = len(BLOCK_EDGES) - 1
    ds = sorted({d for d, b in zip(ES["date"], W["rows"]["shots"]["block"]) if b == hb})
    if not ds:
        return {"checked": 0}
    pick = [ds[0], ds[len(ds) // 2], ds[-1]][:n_dates]
    neutral_by_game = {g["id"]: bool(g.get("neutral_site")) for g in games}
    checked, bad, examples = 0, 0, []
    for day in pick:
        st = stats.build_state(as_of=day, grid=model._grid())
        rows = np.where((ES["date"] == day) & (W["rows"]["shots"]["block"] == hb))[0]
        rows = rng.choice(rows, size=min(per_date, len(rows)), replace=False) if len(rows) else rows
        for i in rows:
            for market, _stat in SK_MARKETS:
                r = W["rows"][market]
                res = model.project(int(ES["pid"][i]), market, float(r["L"][i]), team=ES["team"][i],
                                    opponent=ES["opp"][i], home=int(ES["home"][i]), state=st,
                                    neutral_site=neutral_by_game.get(int(ES["game_id"][i]), False))
                checked += 1
                pc = float(r["pcal"][i])
                want = (round(float(r["proj"][i]), 2), round(float(r["praw"][i]), 4),
                        int(round(100 * max(pc, 1 - pc))))
                got = (res.get("projection"), res.get("p_over"), res.get("confidence")) if res else None
                if got != want:
                    bad += 1
                    if len(examples) < 8:
                        examples.append({"date": day, "pid": int(ES["pid"][i]), "market": market,
                                         "backtest": want, "project": got})
        gr = np.where((EG["date"] == day) & (W["rows"]["saves"]["block"] == hb))[0]
        for i in gr:
            r = W["rows"]["saves"]
            res = model.project(int(EG["pid"][i]), "saves", float(r["L"][i]), team=EG["team"][i],
                                opponent=EG["opp"][i], home=int(EG["home"][i]), state=st)
            checked += 1
            pc = float(r["pcal"][i])
            want = (round(float(r["proj"][i]), 2), round(float(r["praw"][i]), 4), int(round(100 * max(pc, 1 - pc))))
            got = (res.get("projection"), res.get("p_over"), res.get("confidence")) if res else None
            if got != want:
                bad += 1
                if len(examples) < 8:
                    examples.append({"date": day, "pid": int(EG["pid"][i]), "market": "saves",
                                     "backtest": want, "project": got})
    return {"dates": pick, "checked": checked, "mismatches": bad, "examples": examples}


# ── real captured lines (optional; book_line_moves lives in production) ─────
def real_lines(url: str, ES, EG, W) -> dict:
    """Grade the model's lean and the L10 lean at captured MAIN lines
    (src/books/store.py book_line_moves, sport 'nhl'): the last line seen
    before each game's start. Small n informs, never decides."""
    out = {"source": "book_line_moves", "markets": {}}
    try:
        from sqlalchemy import create_engine, text
        eng = create_engine(url)
        with eng.connect() as c:
            rows = c.execute(text("SELECT ts, book, market, player_key, line, start FROM book_line_moves "
                                  "WHERE sport = 'nhl' AND line IS NOT NULL ORDER BY ts")).fetchall()
    except Exception as exc:  # noqa: BLE001
        return {"error": f"could not read book_line_moves: {str(exc)[:160]}"}
    key_to_pid = {}
    for p in store.players():
        key_to_pid.setdefault(p.get("player_key"), []).append(p["id"])
    last = {}
    for ts, book, market, pkey, line, start in rows:
        if market not in model.MARKETS or not start:
            continue
        try:
            st_ts = _dt.datetime.fromisoformat(str(start).replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        if float(ts) >= st_ts:
            continue                                   # captured after the start: not a pre-game line
        last[(book, market, pkey, start)] = float(line)
    idx_s = {(int(p), d): i for i, (p, d) in enumerate(zip(ES["pid"], ES["date"]))}
    idx_g = {(int(p), d): i for i, (p, d) in enumerate(zip(EG["pid"], EG["date"]))}
    for (book, market, pkey, start), line in last.items():
        pids = key_to_pid.get(pkey) or []
        if len(pids) != 1:
            continue
        day = model._et_date(start)
        goalie = market == "saves"
        i = (idx_g if goalie else idx_s).get((pids[0], day))
        if i is None:
            continue
        r = W["rows"][market]
        if np.isnan(r["d"][i]):
            continue
        if goalie:
            pull = W["pulls"].get(int(r["block"][i])) or model.PULL
            pmf = model.saves_vec(r["sa_team"][i], r["sv"][i], r["d"][i], pull)
            l10 = EG["l10_saves"][i]
        else:
            pmf = model.nb_vec(r["mu"][i], r["d"][i])
            l10 = ES[f"l10_{model.STAT[market]}"][i]
        y = r["y"][i]
        if y == line:
            continue                                   # push
        med = model.summarize(pmf)["median"]
        over = y > line
        e = out["markets"].setdefault(market, {"n": 0, "model_hit": 0, "n_l10": 0, "l10_hit": 0, "model_hit_same": 0})
        e["n"] += 1
        e["model_hit"] += int((med > line) == over)
        o, u = int(np.sum(l10 > line)), int(np.sum(l10 < line))
        if o != u:
            e["n_l10"] += 1
            e["l10_hit"] += int((o > u) == over)
            e["model_hit_same"] += int((med > line) == over)
    for e in out["markets"].values():
        e["model_hit_pct"] = _f(100 * e["model_hit"] / e["n"], 1) if e["n"] else None
        e["l10_hit_pct"] = _f(100 * e["l10_hit"] / e["n_l10"], 1) if e["n_l10"] else None
        e["model_hit_same_pct"] = _f(100 * e["model_hit_same"] / e["n_l10"], 1) if e["n_l10"] else None
    return out


# ── report ───────────────────────────────────────────────────────────────────
def _fmt(x, nd=3):
    return "—" if x is None else f"{x:.{nd}f}"


def _pct(x):
    return "—" if x is None else f"{100 * x:.1f}%"


def _table(res: dict, title: str) -> list:
    L = [f"### {title}", "",
         "| market | n | MAE model | MAE L10 avg | MAE season avg | hit model (same rows) | hit L10 lean | n L10 lean | cal slope | Brier model | Brier L10 | verdict |",
         "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for market in model.MARKETS:
        m = res.get(market) or {}
        if not m.get("n"):
            L.append(f"| {market} | 0 | — | — | — | — | — | — | — | — | — | too little data |")
            continue
        crit = m["criteria"]
        fails = [k for k, v in crit.items() if not v]
        verdict = "pass" if not fails else "fail: " + ", ".join(fails)
        L.append(f"| {market} | {m['n']:,} | {_fmt(m['mae_model'])} | {_fmt(m['mae_l10'])} | {_fmt(m['mae_season'])} | "
                 f"{_pct(m['hit_model_same'])} | {_pct(m['hit_l10'])} | {m['n_l10_lean']:,} | {_fmt(m['cal_slope'], 2)} | "
                 f"{_fmt(m['brier_model'], 4)} | {_fmt(m['brier_l10'], 4)} | {verdict} |")
    return L + [""]


def write_report(M: dict, path: str) -> None:
    full, hold = M["windows"]["full"], M["windows"]["holdout"]
    L = [f"# NHL projection model — walk-forward backtest ({model.MODEL_VERSION})", "",
         f"Run {M['run_at']} on {M['data']['games']:,} finished regular-season games "
         f"({M['data']['first_date']} to {M['data']['last_date']}): {M['data']['skater_rows']:,} skater-games and "
         f"{M['data']['goalie_rows']:,} goalie appearances. docs/models/INTERFACE.md; the protocol is in "
         "backend/nhl/backtest.py's docstring and was fixed before any result was read.", "",
         "## Verdict per market", "",
         "PASS needs all four criteria — MAE below the L10 average's, hit rate above the L10 lean's on the rows "
         "where the L10 leans, calibration slope 0.8–1.25, Brier no worse than the L10 over-rate's — on the full "
         "backtest AND on the held-out last month. Markets are never pooled.", ""]
    for market in model.MARKETS:
        v = M["verdict"][market]
        L.append(f"- **{market}: {v['verdict']}**" + (f" — {v['why']}" if v.get("why") else ""))
    L += ["", "Read the verdicts with the context section: the margins are at proxy lines built from the L10 "
          "average, which flatter any model that regresses to a longer mean, and for goals and assists the "
          "model's lean at 0.5 is the naive UNDER for almost every skater — their pass is a handful of "
          "disagreements, and their value is the calibrated probability, not the lean.", "", "## Results", ""]
    L += _table(full, f"Full backtest ({EVAL_START} to {M['data']['last_date']}, walk-forward)")
    L += _table(hold, f"Held-out last month ({HOLDOUT_START} to {M['data']['last_date']})")
    L += _table(M["windows"]["oos_2026_27"], "2026-27 to date (out of sample for the structural constants fitted on "
                "2025-26; the season discount was fitted on its rows before 10-24; information)")
    L += _table(M["windows"]["fit_2025_26"], "2025-26 (the window the structural constants were fitted on; information)")
    L += ["Projection = the published number, the continuous (mid-p) median of the projected distribution. "
          "Season avg = the season to date (last season's for a player's first game of a season). "
          "Hit rates are at proxy lines floor(L10 avg)+0.5; 'same rows' = the rows where the L10 leans (ties are no lean).", "",
          "### Error detail (full backtest)", "",
          "| market | RMSE model | RMSE L10 avg | RMSE season | MAE L10 median | RMSE of the mean | mean actual − mean projected | over rate at proxy | model OVER share | disagreements (model hit) |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for market in model.MARKETS:
        m = full.get(market) or {}
        if not m.get("n"):
            continue
        L.append(f"| {market} | {_fmt(m['rmse_model'])} | {_fmt(m['rmse_l10'])} | {_fmt(m['rmse_season'])} | "
                 f"{_fmt(m['mae_l10_median'])} | {_fmt(m['rmse_mean'])} | {_fmt(m['bias_mean'])} | {_pct(m['over_rate'])} | "
                 f"{_pct(m['model_over_share'])} | {m['disagree_n']:,} ({_pct(m.get('disagree_model_hit'))}) |")
    L += ["", "The median minimises absolute error and the mean squared error, so for the low counts (goals, assists, "
          "points) the MAE comparison favours a median and the RMSE comparison favours an average: both are shown. "
          "Against the L10 MEDIAN (the feed shows members avg10 and median10) the published projection loses on MAE "
          "wherever the 'MAE L10 median' column is below 'MAE model' — for goals, whose L10 median is 0 for nearly "
          "everyone, predicting 0 minimises absolute error. The like-for-like check of the model's information is "
          "the RMSE of its mean against the L10 average's RMSE.", "",
          "### Context — information, not the pass rule (full backtest)", "",
          "Proxy lines are the L10 average, so they carry the L10's noise, and a model that regresses toward a longer "
          "mean beats a noisy line by more than it would beat a book's. Two references: the naive UNDER (these lines "
          "sit above the median of a right-skewed count) and a less noisy line, floor(season-to-date average) + 0.5.", "",
          "| market | over rate at proxy | always UNDER (same rows) | model (same rows) | L10 lean | season-avg line: model / L10 lean / always UNDER (n L10 lean) |",
          "|---|---:|---:|---:|---:|---|"]
    for market in model.MARKETS:
        m = full.get(market) or {}
        if not m.get("n"):
            continue
        s = m.get("season_line") or {}
        L.append(f"| {market} | {_pct(m['over_rate'])} | {_pct(m.get('hit_under_same'))} | {_pct(m['hit_model_same'])} | "
                 f"{_pct(m['hit_l10'])} | {_pct(s.get('hit_model_same'))} / {_pct(s.get('hit_l10'))} / "
                 f"{_pct(s.get('hit_under_same'))} ({s.get('n_l10_lean', 0):,}) |")
    for win, res_w in (("full backtest", full), ("held-out month", hold)):
        sl = (res_w.get("saves") or {}).get("starts_l10") or {}
        if sl:
            L.append("")
            L.append(f"Saves against a starts-only L10 ({win}; members' L10 counts relief outings, which drag their "
                     f"line down): MAE model {_fmt((res_w['saves'] or {}).get('mae_model'))} vs starts-only L10 average "
                     f"{_fmt(sl.get('mae_starts_l10'))}; at floor(starts-only L10)+0.5 the model hit "
                     f"{_pct(sl.get('hit_model_same'))} vs the starts-only L10 lean {_pct(sl.get('hit_starts_l10'))} "
                     f"(n {sl.get('n_lean', 0):,}).")
    tb = (M.get("tier_bias") or {}).get("full") or {}
    if tb:
        L += ["", "### Coherence: the mean by producer tier (full backtest)", "",
              "Within tiers of the player's own season-to-date average: mean projected → mean actual (actual / "
              "projected). A shrinkage target that is too coarse drags stars down and depth players up.", "",
              "| market | bottom 40% | middle 40% | top 20% (80–95th) | top 5% |", "|---|---|---|---|---|"]
        for market in model.MARKETS:
            row = tb.get(market) or {}
            cells = []
            for name in ("bottom 40%", "middle 40%", "top 20%", "top 5%"):
                c = row.get(name)
                cells.append(f"{c['projected']:.3f} → {c['actual']:.3f} ({c['ratio']:.2f})" if c else "—")
            L.append(f"| {market} | " + " | ".join(cells) + " |")
    L += ["", "### Reliability, held-out month (calibrated P(lean), 5-point bins: n / stated / hit)", ""]
    for market in model.MARKETS:
        rel = (hold.get(market) or {}).get("reliability") or []
        L.append(f"- {market}: " + "; ".join(f"{b['bin']}: {b['n']} / {b['stated']} / {b['hit']}" for b in rel))
    L += ["", "### Reliability, full backtest", ""]
    for market in model.MARKETS:
        rel = (full.get(market) or {}).get("reliability") or []
        L.append(f"- {market}: " + "; ".join(f"{b['bin']}: {b['n']} / {b['stated']} / {b['hit']}" for b in rel))
    L += ["", "## Real captured lines", ""]
    rl = M.get("real_lines")
    if not rl:
        L.append("Not graded in this run: book_line_moves is on the production results database (polling began "
                 "11/23, so at most one NHL slate overlaps the store). `py -3 -m nhl.backtest --lines-db URL` grades "
                 "them; at that n they inform, not decide.")
    elif rl.get("error"):
        L.append(f"Not graded: {rl['error']}")
    else:
        for market, e in rl["markets"].items():
            L.append(f"- {market}: n={e['n']} model {e['model_hit_pct']}% | L10 lean {e['l10_hit_pct']}% on "
                     f"{e['n_l10']} (model {e['model_hit_same_pct']}% on the same)")
    P = M["params"]
    sd = M["tuning"]["stages"].get("season_disc") or {}
    L += ["", "## The model's fitted constants", "",
          f"Structural (2025-26 rows): TOI half-life {P['toi_hl']} games; opponent half-life {P['team_hl']} team games. "
          f"Season-boundary discount {P.get('season_disc', 1.0)} (last season's rate sums are multiplied by it at a "
          f"player's first game of a new season; fitted on the {sd.get('rows', 0):,} 2026-27 skater rows before the "
          f"held-out month — the only earlier rows that cross a season boundary; relative deviance gain by discount: "
          f"{sd.get('relative_gain')}).", ""]
    for market, stat in RATE_MARKETS:
        pm = P[market]
        target = "his role band (recent TOI)" if pm.get("prior") == "role" else "F/D"
        L.append(f"- {market}: rate half-life {pm['rate_hl']} games, shrinkage {pm['k']:.0f} min toward {target}, "
                 f"opponent k {pm['k_opp']}, home {'on' if pm['home'] else 'off'}"
                 + (f", arena factor {'on' if pm.get('venue') else 'off'}" if market in ('hits', 'blocked_shots') else ""))
    pg = P["goals"]
    L.append(f"- goals: shooting % half-life {pg['sh_hl']} games, shrinkage {pg['k_sh']:.0f} shots toward "
             f"{'his role band' if pg.get('prior') == 'role' else 'F/D'}, finishing opponent k {pg['k_opp']}")
    L.append(f"- hockey_points: goals + assists; own-spread weight k {P['hockey_points']['k_disp']} games")
    ps = P["saves"]
    L.append(f"- saves: team half-life {ps['team_hl']}, team / opponent k {ps['k_team']}, save % half-life "
             f"{ps['sv_hl']}, save % shrinkage {ps['k_sv']:.0f} shots, home {'on' if ps['home'] else 'off'}")
    L += ["", "Dispersion and calibration slope by block (each fitted on earlier rows only):", ""]
    for market in model.MARKETS:
        L.append(f"- {market}: " + "; ".join(f"{b['block']}: d={b['dispersion']} k={b['k']}" for b in M["blocks"][market]))
    L += ["", "## Checks", ""]
    vc = M["venue_check"]
    for s, e in vc.items():
        L.append(f"- Arena factor persistence, {s}: Oct–Dec 2025 vs Jan–Apr 2026 log-factor correlation "
                 f"{_fmt(e['corr_log_factor'], 2)} over {e['arenas']} arenas (spread sd {_fmt(e['sd_log_first_half'], 3)} / "
                 f"{_fmt(e['sd_log_second_half'], 3)}).")
    for market in ("hits", "blocked_shots"):
        vd = M["tuning"]["stages"][market].get("venue") or {}
        if vd:
            L.append(f"- {market} arena factor on the 2025-26 rows (walk-forward factors): best deviance off "
                     f"{vd['off_best']} vs on {vd['on_best']} → {'used' if P[market].get('venue') else 'not used'}.")
    for market, stat in RATE_MARKETS:
        hd = M["tuning"]["stages"][market].get("home_dev") or {}
        if hd:
            L.append(f"- {market} home factor (venue-off fit): deviance off {hd['off']} vs on {hd['on']}.")
    sv = M["tuning"]["stages"].get("saves") or {}
    if sv.get("league_save_pct_dev") is not None:
        L.append(f"- saves (2025-26 rows): deviance {sv['best_dev']} with the fitted blend; "
                 f"{sv['league_save_pct_dev']} with the league save % in place of his own; "
                 f"{sv['league_only_dev']} with league shots and save % (no team, opponent or goalie term). "
                 "The shots-against terms carry the market; his own save % adds little.")
    cc = M.get("consistency") or {}
    if cc.get("checked"):
        L.append(f"- Production path: {cc['checked']} held-out projections re-run through model.project() on a State "
                 f"rebuilt from the store ({', '.join(cc['dates'])}): {cc['mismatches']} mismatches.")
    elif M.get("constants"):
        L.append(f"- Production path not checked: model.py constants differ from this run's fit "
                 f"({len(M['constants']['diffs'])} differences).")
    L += ["", "## Development notes (disclosed, because the held-out month was seen more than once)", "",
          "The first run shrank every per-60 rate toward one F/D mean and passed all seven markets on every window. "
          "Its coherence table (2025-26 rows) showed the mean dragged toward the middle — points 8 % under for the "
          "80–95th percentile of producers and 14 % over for the bottom 40 %; MacKinnon projected 1.13 points a game "
          "against a 1.5 average. Three structural changes followed, each motivated and fitted on rows BEFORE the "
          "held-out month, never on it: (1) the role-band shrinkage target for the per-60 rates, (2) the same for "
          "shooting %, both chosen per market by 2025-26 deviance; (3) the season-boundary discount, fitted on the "
          "2026-27 rows before 10-24 because 2025-26 holds no season boundary. Every intermediate version also passed "
          "every criterion on the held-out month, so no verdict was moved by a change; the changes reduced the tier "
          "bias and nudged every error and hit rate in the model's favour by small margins. NOT FIXED: elite "
          "playmakers remain the least-fitted group — the top 5 % of assist producers run about 8 % above projection "
          "(coherence table), and MacKinnon still projects 1.17 points against DAL (assists shrunk toward the "
          "20–22-minute band's 1.88 per 60 by 960 minutes, a 0.89 opponent factor, a TOI dip). The data has no "
          "power-play time, the role signal that would separate him from other 21-minute forwards.", "",
          "## Scope and caveats", "",
          "- Starter uncertainty (goalies), scratches and injuries are out of scope for the projection: the backtest "
          "scores games the player actually played, the population a posted prop settles on.",
          "- Book lines: proxy lines only (see above). A book's line is far less noisy than an L10 average, so the "
          "hit-rate margins here are an upper bound on what the lean is worth against real lines; the probabilities "
          "(calibration, Brier) are the part that transfers.",
          "- Goals and assists at 0.5: the model leans UNDER for almost every skater (see 'model OVER share'), as "
          "the probabilities say it should; their pass is the margin of a few disagreements. What those markets "
          "offer a member is the calibrated probability against the book's price, not the lean.",
          "- Two seasons of data. The structural constants were fitted on 2025-26 and frozen, the season discount on "
          "the 2026-27 rows before 10-24; the held-out month is out of sample for every constant.",
          "- Coherence, held-out month: the 80–95th percentile of producers (by season-to-date average, which in late "
          "October rests on 8–20 games) ran above projection on assists and points (see metrics.json tier_bias.holdout). "
          "The same tier on 2025-26 is within 5 %. Not tuned on; worth re-reading at the next monthly refit.",
          ""]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


def _verdict(M: dict) -> dict:
    out = {}
    names = {"mae": "MAE not below the L10 average", "hit": "hit rate not above the L10 lean",
             "slope": "calibration slope outside 0.8–1.25", "brier": "Brier worse than the L10 rate"}
    for market in model.MARKETS:
        f, h = M["windows"]["full"].get(market) or {}, M["windows"]["holdout"].get(market) or {}
        if not f.get("n") or not h.get("n"):
            out[market] = {"verdict": "FAIL", "why": "too little data"}
            continue
        why = []
        for win, m in (("full", f), ("held-out", h)):
            bad = [names[k] for k, v in m["criteria"].items() if not v]
            if bad:
                why.append(f"{win}: " + "; ".join(bad))
        out[market] = {"verdict": "PASS" if not why else "FAIL", "why": " | ".join(why)}
    return out


def _clean(x):
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, (np.floating,)):
        return None if np.isnan(x) else float(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, float) and math.isnan(x):
        return None
    return x


def run(db: str = None, out_dir: str = OUT_DIR, verbose: bool = True, lines_db: str = None,
        check: bool = True) -> dict:
    t0 = time.time()
    if store.init(db or store.LOCAL_DB_URL) is None:
        return {"error": "no store"}
    games = store.games()
    ids = {g["id"] for g in games}
    sk = [r for r in store.all_player_games() if r["game_id"] in ids]
    gk = [r for r in store.all_goalie_games() if r["game_id"] in ids]
    if verbose:
        print(f"loaded {len(games)} games, {len(sk)} skater rows, {len(gk)} goalie rows ({time.time() - t0:.1f}s)", flush=True)
    S, ES, G, EG, st = collect(games, sk, gk)
    if verbose:
        print(f"collected {len(ES['date'])} skater / {len(EG['date'])} goalie rows ({time.time() - t0:.1f}s)", flush=True)
    ds, dg = ES["date"], EG["date"]
    ev_s = (ds >= EVAL_START) & (S["n_games"] >= model.MIN_GAMES)
    warm_s = ds < EVAL_START
    ev_g = (dg >= EVAL_START) & (G["n_app"] >= model.MIN_APPEARANCES)
    warm_g = dg < EVAL_START
    fit_s, fit_g = ev_s & (ds < FIT_END), ev_g & (dg < FIT_END)
    trans_s = ev_s & (ds >= OOS_START) & (ds < HOLDOUT_START)
    P, tl = tune(S, ES, G, EG, fit_s, fit_g, trans_s)
    if verbose:
        print(f"tuned ({time.time() - t0:.1f}s): {json.dumps(P)}", flush=True)
    W = walk(S, ES, G, EG, P, warm_s, ev_s, warm_g, ev_g, verbose=verbose)
    res = evaluate(ES, EG, W)
    M = {"model_version": model.MODEL_VERSION, "run_at": _dt.datetime.now().isoformat(timespec="seconds"),
         "protocol": {"eval_start": EVAL_START, "fit_end": FIT_END, "oos_start": OOS_START,
                      "holdout_start": HOLDOUT_START, "block_edges": list(BLOCK_EDGES), "min_games": model.MIN_GAMES,
                      "max_missed": model.MAX_MISSED, "min_appearances": model.MIN_APPEARANCES,
                      "max_missed_starts": model.MAX_MISSED_STARTS, "grid": vars(GRID)},
         "data": {"games": len(games), "first_date": games[0]["date"] if games else None,
                  "last_date": games[-1]["date"] if games else None, "skater_rows": len(sk), "goalie_rows": len(gk),
                  "eval_skater_rows": int(ev_s.sum()), "eval_goalie_rows": int(ev_g.sum())},
         "params": P, "tuning": tl, "blocks": W["blocks"],
         "held_out_constants": {"dispersion": {m: (W["blocks"][m][-1]["dispersion"]) for m in model.MARKETS},
                                "calibration_k": {m: (W["blocks"][m][-1]["k"]) for m in model.MARKETS},
                                "pull": W["pulls"].get(len(BLOCK_EDGES) - 1)},
         "windows": {k: v for k, v in res.items() if k != "toi_bands_full"},
         "toi_bands_full": res["toi_bands_full"],
         "tier_bias": {"full": tier_bias(ES, EG, W, EVAL_START), "fit_2025_26": tier_bias(ES, EG, W, EVAL_START, FIT_END),
                       "holdout": tier_bias(ES, EG, W, HOLDOUT_START)},
         "venue_check": venue_split_check(games, sk, gk),
         "final_venue_factors": st.venue_factors(),
         "home_ratios_final": {s: st.home_ratio(s) for s in stats.RATE_STATS},
         "goalie_home_ratio_final": st.gsa_home_ratio()}
    M["verdict"] = _verdict(M)
    M["constants"] = constants_match(P, W)
    if check and M["constants"]["match"]:
        M["consistency"] = consistency_check(ES, EG, W, games)
    if lines_db:
        M["real_lines"] = real_lines(lines_db, ES, EG, W)
    M["seconds"] = round(time.time() - t0, 1)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "metrics.json"), "w", encoding="utf-8") as fh:
        json.dump(_clean(M), fh, indent=1)
    write_report(_clean(M), os.path.join(out_dir, "report.md"))
    if verbose:
        print(json.dumps(_clean({"verdict": M["verdict"], "constants": M["constants"],
                                 "consistency": M.get("consistency"), "seconds": M["seconds"]}), indent=1))
    return M


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="NHL walk-forward backtest (writes analysis/nhl_backtest/).")
    ap.add_argument("--db", default=store.LOCAL_DB_URL)
    ap.add_argument("--out", default=OUT_DIR)
    ap.add_argument("--lines-db", default=None, help="read-only URL of the database holding book_line_moves")
    ap.add_argument("--no-check", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    M = run(a.db, a.out, verbose=not a.quiet, lines_db=a.lines_db, check=not a.no_check)
    return 0 if "error" not in M else 2


if __name__ == "__main__":
    sys.exit(main())
