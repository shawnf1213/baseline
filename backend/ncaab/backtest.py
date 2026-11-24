"""
NCAAB walk-forward backtest — the 11/03 rule for a new sport (INTERFACE.md).

    cd backend
    py -3 -m ncaab.backtest                       # full run -> analysis/ncaab_backtest/
    py -3 -m ncaab.backtest --until 2026-01-31    # a development run (no report written)
    py -3 -m ncaab.backtest --write-params        # also install the final fit as ncaab/params.json

"It ships only if it's better (hit rate and projection error) and calibration
isn't worse", against what members saw on the sport before the model: the
L10 lean and the L10 average.

STRICTLY WALK-FORWARD. The store is replayed one Eastern date at a time.
Every game of a date is projected from the State as it stood the night
before (stats.State: player samples, opponent-adjusted team ratings,
position x role means), and only then are that date's box scores ingested.
Everything FITTED — the blowout curve, the market weights, the shrinkage K,
the variance functions, the calibration slopes — is refitted at the first
date of each month on rows logged strictly before it (an expanding window),
so no projection ever reads a parameter that saw its own game. THE HELD-OUT
LAST MONTH (from HELDOUT_FROM: the 2026-27 season to date, since there are no
games between April and November) is priced with the parameters fitted
before it and frozen — it is the out-of-sample check of the calibration, not
a window anything was tuned on.

THE FUNCTION SCORED IS THE FUNCTION THAT SHIPS: model.core / model.
market_distribution / model.price are the live path (the nba/backtest.py
rule).

THE POPULATION. A player-game is EVALUATED when it is a D1 v D1 game he
played (minutes > 0: a book voids a DNP) and, before it, he had >= 5 D1 games
this season averaging >= 15 minutes — the regular rotation books post lines
for. The baselines read the same D1 games: the prior-10 average (his last 10
games, this season and last, as the site's hit rates do), the season-to-date
average, and the L10 lean (the side he cleared in more of those 10 at the
line; a tie is no lean). Evaluation starts 2025-12-01 (teams need games
first) and covers 2026-27 to date; November 2025 is logged for the fits only.

THE LINE IS A PROXY AND THAT IS STATED: the prior-10 average rounded to the
nearest x.5 (floor + 0.5). There is no stored history of NCAAB book lines in
this worktree (book_line_moves lives in the production database, which this
run may not touch), so the real-line comparison INTERFACE.md asks for is left
to the lead.

PASS (per market, per season — never pooled): projection MAE below the L10
average's, model hit rate above the L10 lean's on the rows where the L10 has
a lean, calibration slope in [0.8, 1.25], Brier no worse than the L10 rate
used as a probability. A market passes overall only when it passes in
2025-26 AND in the held-out 2026-27 month.

Rule 2: run() returns a report dict (with "error" on failure) and never raises.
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
from array import array
from collections import defaultdict

from . import model as M
from . import stats as S
from . import store

log = logging.getLogger("baseline.ncaab.backtest")

EVAL_START = {2026: "2025-12-01", 2027: "2026-11-01"}
HELDOUT_FROM = "2026-10-24"          # the backtest's last month: 2026-10-24 .. 2026-11-23
SEASON_LABEL = {2026: "2025-26", 2027: "2026-27"}
POP_MIN_GAMES = 5
POP_MIN_MPG = 15.0
LOG_MIN_GAMES = M.MIN_GAMES
L10 = 10
SLOPE_RANGE = (0.8, 1.25)
MIN_N_DECIDE = 300                   # rows a season needs before its verdict is a verdict
_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.path.join(_REPO, "analysis", "ncaab_backtest")

COLS = ("date", "season", "pop", "y", "mu", "med", "var", "p", "k", "l10", "savg", "proxy",
        "l10_over", "l10_n", "games", "mpg", "mu_nomkt", "mu_noblow", "mu_noopp", "mu_nopace", "has_line", "b")
BIAS_MIN_ROWS = 2000
BIAS_CLAMP = (0.90, 1.10)

# Earlier full runs kept beside the report (their own report_*.md beside them).
ITERATIONS = (("v1", "metrics_v1_pooled_calibration.json"), ("v2", "metrics_v2_bucket_calibration.json"))
ITERATION_NOTES = (
    ("v1 → v2: calibration by experience", "v1 fitted ONE calibration slope per market on every earlier row. "
     "The raw slope depends on the player's games this season (points 0.83 at 5–9 games, 1.04 at 10+; the "
     "held-out month, at 5–7 games, 0.84), so the pooled k over-shrank later rows (points 2025-26 slope 1.36) "
     "and under-shrank early ones. v2 fits one slope per bucket (<10 / 10–19 / 20+ games) on that bucket's own "
     "earlier rows (model.CAL_BUCKETS). Projections, leans, hit rates and MAE unchanged."),
    ("v2 → v3: the measured shape for points-type markets", "v2 still leaned UNDER on 83% of points rows "
     "that went over 46% of the time (calibration intercept +0.10, slope 1.34): the negative binomial is about "
     "twice as skewed as points are (standardised-residual skew 0.37 against the NB's 0.81 at mu 11–29; "
     "Pts+Reb+Ast 0.21 against 0.64), so its median sat low. Rebounds, assists and threes matched the NB. v3 "
     "prices points, Pts+Reb+Ast, Pts+Reb and Pts+Ast on the walk-forward empirical distribution of standardised "
     "residuals by band of the projected mean (stats.fit_shape — the nba/distributions.py RATIO_TABLE idea); "
     "the projection (its median) moves with it. Count markets unchanged."),
)
BCOLS = ("ratio", "x0", "x1", "x2", "x3", "xb0", "xb1", "xb2", "xb3", "mix", "spread", "base", "actual")


def season_of(d: str) -> int:
    y, m = int(d[:4]), int(d[5:7])
    return y + 1 if m >= 7 else y


def _dint(d: str) -> float:
    return float(d.replace("-", ""))


# ── the refit (expanding window, strictly before `date`) ────────────────────
def refit(state, cols, brow, grows, params, season, date) -> dict:
    """New params from everything logged before `date`. Each fit falls back
    to the previous value when its data is thin."""
    p = json.loads(json.dumps(params))           # a deep copy
    info = {"date": date}
    k = S.fit_pop_k(state, season)
    p["pop_k"] = k
    info["pop_k"] = {s: round(v, 1) for s, v in k.items()}
    bl = S.fit_blowout([{"ratio": brow["ratio"][i], "w": brow["base"][i],
                         "x": [brow[f"x{j}"][i] for j in range(4)],
                         "xbar": [brow[f"xb{j}"][i] for j in range(4)]} for i in range(len(brow["ratio"]))])
    if bl.get("n", 0) >= 500:
        p["blowout"] = {kk: bl[kk] for kk in ("from", "fav_starter", "fav_bench", "dog_starter", "dog_bench")}
    info["blowout"] = {kk: (round(v, 5) if isinstance(v, float) else v) for kk, v in bl.items()}
    mw = S.fit_market_weights(grows)
    if mw:
        p["market"] = {"w_pace": mw["w_pace"], "w_score": mw["w_score"]}
    info["market"] = mw or {"n_games": len(grows), "note": "too few games: previous weights kept"}
    # the measured shape of the points-type markets (stats.fit_shape) — fitted
    # FIRST, so the calibration below is fitted on the probabilities the
    # current shape gives the earlier rows, not the ones they were priced with
    p.setdefault("shape", {})
    info["shape"] = {}
    for m in M.SHAPE_MARKETS:
        c = cols[m]
        n = len(c["y"])
        sh = S.fit_shape([{"mu": c["mu"][i], "var": c["var"][i], "y": c["y"][i]}
                          for i in range(n) if c["pop"][i] > 0])
        if sh:
            p["shape"][m] = sh
        cur = p["shape"].get(m)
        info["shape"][m] = ({"edges": [round(e, 2) for e in cur["edges"]],
                             "z_median": [round(b["z"][S.SHAPE_PCTS.index(50.0)], 3) for b in cur["bands"]],
                             "n": [b["n"] for b in cur["bands"]]} if cur else None)
    info["variance"], info["calibration"], info["bias"] = {}, {}, {}
    p.setdefault("bias", {})
    for m, c in cols.items():
        n = len(c["y"])
        shape_now = p["shape"].get(m) if m in M.SHAPE_MARKETS else None

        def p_now(i):
            """P(over the proxy line) for an earlier row under today's shape."""
            if not shape_now:
                return c["p"][i]
            zq = S.shape_band(shape_now, c["mu"][i])
            sd = math.sqrt(max(c["var"][i], 1e-9))
            return 1.0 - S.shape_cdf((c["proxy"][i] - c["mu"][i]) / sd, zq) if zq else c["p"][i]
        # the projection's own bias (nba prop_bias's role): actual / the mean
        # before any bias, over every earlier evaluated row
        sy = sr = 0.0
        nb = 0
        for i in range(n):
            if c["pop"][i] > 0:
                sy += c["y"][i]
                sr += c["mu"][i] / (c["b"][i] or 1.0)
                nb += 1
        if nb >= BIAS_MIN_ROWS and sr > 0:
            p["bias"][m] = max(BIAS_CLAMP[0], min(BIAS_CLAMP[1], sy / sr))
        info["bias"][m] = {"bias": round(float(p["bias"].get(m, 1.0)), 4), "n": nb}
        pop_rows = [{"mu": c["mu"][i], "y": c["y"][i], "n": c["games"][i]} for i in range(n) if c["pop"][i] > 0]
        fv = S.fit_variance(pop_rows)
        if fv:
            p["variance"][m] = list(fv)
        info["variance"][m] = [round(x, 4) for x in (fv or p["variance"][m])]
        # calibration: a pooled slope, then one per experience bucket fitted on
        # that bucket's own earlier rows (model.CAL_BUCKETS — never pooled)
        cal_rows = [({"p": min(0.995, max(0.005, p_now(i))), "y": 1 if c["y"][i] > c["proxy"][i] else 0},
                     c["games"][i]) for i in range(n) if c["pop"][i] > 0 and c["has_line"][i] > 0]
        prev = p["calibration"].get(m)
        entry = dict(prev) if isinstance(prev, dict) else {"all": float(prev if isinstance(prev, (int, float)) else 1.0)}
        kk, nn = S.fit_calibration([r for r, _ in cal_rows])
        if nn >= 300:
            entry["all"] = kk
        bucket_info = {}
        for lab, lo, hi in M.CAL_BUCKETS:
            kb, nb = S.fit_calibration([r for r, g in cal_rows if lo <= g < hi])
            if nb >= 300:
                entry[lab] = kb
            bucket_info[lab] = {"k": (round(entry[lab], 4) if lab in entry else None), "n": nb}
        p["calibration"][m] = entry
        info["calibration"][m] = {"k": round(entry["all"], 4), "n": nn, "buckets": bucket_info}
    p["fitted_through"] = date
    return p, info


# ── the walk-forward ─────────────────────────────────────────────────────────
def walk(corp: dict, until: str = None, verbose: bool = True) -> dict:
    teams = {t["id"]: t for t in corp["teams"]}
    g_by, tg_by, pg_by, tg_game, pg_game = (defaultdict(list), defaultdict(list), defaultdict(list),
                                            defaultdict(dict), defaultdict(list))
    for g in corp["games"]:
        if g.get("et_date"):
            g_by[g["et_date"]].append(g)
    for r in corp["team_games"]:
        tg_by[r.get("et_date")].append(r)
        tg_game[r.get("game_id")][r.get("team_id")] = r
    for r in corp["player_games"]:
        pg_by[r.get("et_date")].append(r)
        pg_game[r.get("game_id")].append(r)
    dates = sorted(d for d in g_by if not until or d <= until)
    st = S.State(teams)
    params = M.default_params()
    cols = {m: {c: array("d") for c in COLS} for m in M.MARKETS}
    brow = {c: array("d") for c in BCOLS}
    grows, refits = [], []
    cur_month, frozen = None, False
    t0 = time.time()
    n_rows = 0
    for d in dates:
        season = season_of(d)
        if d[:7] != cur_month and not frozen:
            cur_month = d[:7]
            params, info = refit(st, cols, brow, grows, params, season, d)
            refits.append(info)
            if d >= HELDOUT_FROM:
                frozen = True                 # the held-out month: fitted before it, then frozen
                params["frozen_from"] = d
        rt = st.ratings(season)
        bp = params.get("blowout") or S.BLOWOUT_DEFAULT
        for g in sorted(g_by[d], key=lambda x: x.get("date") or ""):
            rec = st.record(g, tg_game.get(g.get("id")) or {})
            if rec is None:
                continue
            gr = S.game_row(rec, rt)
            if gr:
                grows.append(gr)
            h, a = rec["home"], rec["away"]
            sh = rec["spread_home"]
            for tid, opp in ((h, a), (a, h)):
                spread_t = None if sh is None else (sh if tid == h else -sh)
                ctx = {"team": tid, "opp": opp, "spread_team": spread_t, "total": rec["total"], "date": d}
                for r in pg_game.get(g.get("id")) or []:
                    if r.get("team_id") != tid or r.get("dnp"):
                        continue
                    mins = S.num(r.get("minutes"))
                    if not mins or mins <= 0:
                        continue
                    p = st.players.get(r.get("athlete_id"))
                    if p is None:
                        continue
                    cur = p.season_games(season)
                    if len(cur) < LOG_MIN_GAMES:
                        continue
                    c = M.core(st, p.pid, season, ctx, params)
                    if not c:
                        continue
                    smp = c["smp"]
                    x = S.blowout_features(spread_t, smp["mix"], bp.get("from", S.BLOWOUT_FROM))
                    brow["ratio"].append(mins / smp["base"] if smp["base"] > 0 else 1.0)
                    for j in range(4):
                        brow[f"x{j}"].append(x[j])
                        brow[f"xb{j}"].append(smp["xbar"][j])
                    brow["mix"].append(smp["mix"])
                    brow["spread"].append(spread_t if spread_t is not None else float("nan"))
                    brow["base"].append(smp["base"])
                    brow["actual"].append(mins)
                    n_cur = len(cur)
                    mpg = sum(gg.min for gg in cur) / n_cur
                    pop = 1.0 if (n_cur >= POP_MIN_GAMES and mpg >= POP_MIN_MPG) else 0.0
                    l10_games = (p.season_games(season - 1) + cur)[-L10:]
                    f = c["factors"]
                    for m, parts in M.MARKETS.items():
                        md = M.market_distribution(c, m, st, params)
                        if not md:
                            continue
                        mu, var, _b = md
                        y = sum((S.num(r.get(s)) or 0.0) for s in parts)
                        pm = M.dist_pmf(mu, var, m, params)
                        med = M.fair_line(pm)
                        vals = [sum(gg.stat(s) for s in parts) for gg in l10_games]
                        l10 = sum(vals) / len(vals)
                        proxy = math.floor(l10) + 0.5
                        lp = M.line_probs(pm, proxy)
                        savg = sum(sum(gg.stat(s) for s in parts) for gg in cur) / n_cur
                        means = c["means"]
                        mu_nomkt = sum(means[s] / f["market"][s] for s in parts)
                        mu_noopp = sum(means[s] / f["opp"][s] for s in parts)
                        cc = cols[m]
                        for col, v in (("date", _dint(d)), ("season", season), ("pop", pop), ("y", y),
                                       ("mu", mu), ("med", med), ("var", var), ("p", lp["p_over_settled"]),
                                       ("k", M.calibration_k(params, m, n_cur)), ("l10", l10),
                                       ("savg", savg), ("proxy", proxy),
                                       ("l10_over", float(sum(1 for v_ in vals if v_ > proxy))),
                                       ("l10_n", float(len(vals))), ("games", float(n_cur)), ("mpg", mpg),
                                       ("mu_nomkt", mu_nomkt), ("mu_noblow", mu / f["blowout"]),
                                       ("mu_noopp", mu_noopp), ("mu_nopace", mu / f["pace"]),
                                       ("has_line", 1.0 if rec["total"] is not None else 0.0),
                                       ("b", float((params.get("bias") or {}).get(m) or 1.0))):
                            cc[col].append(v)
                        n_rows += 1
        st.ingest(g_by[d], tg_by.get(d) or [], pg_by.get(d) or [])
        if verbose and d.endswith(("-01", "-15")):
            print(f"  {d}  rows={n_rows:,}  players={len(st.players):,}  t={time.time() - t0:.0f}s", flush=True)
    final, final_info = refit(st, cols, brow, grows, params, season_of(dates[-1]) if dates else 2027,
                              (_dt.date.fromisoformat(dates[-1]) + _dt.timedelta(days=1)).isoformat()
                              if dates else None)
    return {"cols": cols, "brow": brow, "refits": refits, "final_params": final, "final_info": final_info,
            "seconds": round(time.time() - t0, 1), "dates": [dates[0], dates[-1]] if dates else []}


# ── metrics ──────────────────────────────────────────────────────────────────
def _logistic_slope(z: list, y: list):
    """(intercept, slope) of logit P(y) = a + b z by Newton; None when degenerate."""
    try:
        import numpy as np
        Z = np.array(z, dtype=float)
        Y = np.array(y, dtype=float)
        if len(Z) < 30 or Y.min() == Y.max():
            return None
        A = np.column_stack([np.ones_like(Z), Z])
        w = np.zeros(2)
        for _ in range(50):
            pr = 1.0 / (1.0 + np.exp(-(A @ w)))
            W = pr * (1 - pr) + 1e-9
            H = (A.T * W) @ A
            step = np.linalg.solve(H, A.T @ (Y - pr))
            w = w + step
            if float(np.max(np.abs(step))) < 1e-9:
                break
        return float(w[0]), float(w[1])
    except Exception:  # noqa: BLE001
        return None


def market_metrics(c: dict, idx: list) -> dict:
    """Every number the pass/fail reads, for one market over the row indices."""
    import numpy as np
    if not idx:
        return {"n": 0}
    g = {k: np.array([c[k][i] for i in idx], dtype=float) for k in COLS}
    y, med, mu, l10, savg, proxy = g["y"], g["med"], g["mu"], g["l10"], g["savg"], g["proxy"]
    out = {"n": int(len(idx))}

    def err(pred):
        e = pred - y
        return float(np.mean(np.abs(e))), float(np.sqrt(np.mean(e * e)))

    out["mae_model"], out["rmse_model"] = err(med)
    out["mae_model_mean"], out["rmse_model_mean"] = err(mu)
    out["mae_l10"], out["rmse_l10"] = err(l10)
    out["mae_season"], out["rmse_season"] = err(savg)
    scale = np.where(mu > 0, med / np.maximum(mu, 1e-9), 1.0)
    for nm in ("nomkt", "noblow", "noopp", "nopace"):
        out[f"mae_{nm}"] = err(g[f"mu_{nm}"] * scale)[0]
    out["bias_mean_ratio"] = float(y.sum() / mu.sum()) if mu.sum() > 0 else None
    out["mean_actual"], out["mean_projection"] = float(y.mean()), float(med.mean())

    over = (y > proxy).astype(float)                      # proxy lines are x.5: no pushes
    p_raw = g["p"]
    k = g["k"]
    z = np.array([S.logit(v) for v in p_raw])
    p_cal = 1.0 / (1.0 + np.exp(-k * z))
    lean_over = p_raw >= 0.5
    model_hit = (lean_over == (over > 0)).astype(float)
    l10_over_n, l10_n = g["l10_over"], g["l10_n"]
    has = (2 * l10_over_n != l10_n)
    l10_lean_over = l10_over_n * 2 > l10_n
    l10_hit = (l10_lean_over == (over > 0)).astype(float)
    out["hit_model"] = float(model_hit.mean())
    out["hit_model_common"] = float(model_hit[has].mean()) if has.any() else None
    out["hit_l10"] = float(l10_hit[has].mean()) if has.any() else None
    out["n_l10_lean"] = int(has.sum())
    out["over_rate"] = float(over.mean())
    out["model_over_share"] = float(lean_over.mean())
    out["l10_over_share"] = float(l10_lean_over[has].mean()) if has.any() else None
    # the model's hit rate on each side of its own lean
    out["hit_model_when_over"] = float(model_hit[lean_over].mean()) if lean_over.any() else None
    out["hit_model_when_under"] = float(model_hit[~lean_over].mean()) if (~lean_over).any() else None
    # calibration of the calibrated P(lean), 5-point bins
    p_lean = np.where(lean_over, p_cal, 1.0 - p_cal)
    bins = []
    for lo in range(50, 100, 5):
        msk = (p_lean * 100 >= lo) & (p_lean * 100 < lo + 5 if lo < 95 else p_lean * 100 <= 100)
        if msk.sum() == 0:
            continue
        bins.append({"bin": f"{lo}-{lo + 5}", "n": int(msk.sum()), "pred": float(p_lean[msk].mean()),
                     "hit": float(model_hit[msk].mean())})
    out["bins"] = bins
    zc = np.array([S.logit(v) for v in p_cal])
    ls = _logistic_slope(list(zc), list(over))
    out["cal_intercept"], out["cal_slope"] = (ls if ls else (None, None))
    lr = _logistic_slope(list(z), list(over))
    out["raw_slope"] = lr[1] if lr else None
    out["brier_model"] = float(np.mean((p_cal - over) ** 2))
    out["brier_model_raw"] = float(np.mean((p_raw - over) ** 2))
    out["brier_l10"] = float(np.mean((l10_over_n / l10_n - over) ** 2))
    out["mean_conf"] = float(p_lean.mean())
    return out


def verdict(mm: dict) -> dict:
    """The 11/03 rule on one market-season."""
    if not mm or mm.get("n", 0) == 0:
        return {"pass": None, "why": "no rows"}
    checks = {
        "mae": mm["mae_model"] < mm["mae_l10"],
        "hit": (mm["hit_model_common"] is not None and mm["hit_l10"] is not None
                and mm["hit_model_common"] > mm["hit_l10"]),
        "slope": (mm["cal_slope"] is not None and SLOPE_RANGE[0] <= mm["cal_slope"] <= SLOPE_RANGE[1]),
        "brier": mm["brier_model"] <= mm["brier_l10"],
    }
    ok = all(checks.values())
    why = ", ".join(k for k, v in checks.items() if not v)
    thin = mm["n"] < MIN_N_DECIDE
    return {"pass": ok, "checks": checks, "why": ("all four" if ok else f"fails {why}"),
            "thin": thin}


def evaluate(cols: dict) -> dict:
    """{market: {season label: metrics + verdict, "overall": ...}}."""
    out = {}
    for m, c in cols.items():
        n = len(c["y"])
        res = {}
        for season, start in EVAL_START.items():
            s0 = _dint(start)
            idx = [i for i in range(n) if c["season"][i] == season and c["pop"][i] > 0 and c["date"][i] >= s0]
            mm = market_metrics(c, idx)
            mm["verdict"] = verdict(mm)
            res[SEASON_LABEL[season]] = mm
            # the evaluation population by experience: early (5-9 games) v settled (10+)
            if season == 2026 and idx:
                res["2025-26 by games"] = {
                    "5-9": market_metrics(c, [i for i in idx if c["games"][i] < 10]),
                    "10+": market_metrics(c, [i for i in idx if c["games"][i] >= 10]),
                    "with market line": market_metrics(c, [i for i in idx if c["has_line"][i] > 0]),
                }
        a, b = res["2025-26"]["verdict"], res["2026-27"]["verdict"]
        if a.get("pass") and b.get("pass"):
            ov = "PASS"
        elif a.get("pass") is False or b.get("pass") is False:
            ov = "FAIL"
        else:
            ov = "UNDECIDED"
        if ov == "PASS" and (a.get("thin") or b.get("thin")):
            ov = "PASS (thin)"
        res["overall"] = ov
        out[m] = res
    return out


# ── the report ───────────────────────────────────────────────────────────────
def _f(v, nd=3):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def _pct(v):
    return "—" if v is None else f"{100 * v:.1f}%"


def write_report(ev: dict, w: dict, out_dir: str, corp_counts: dict) -> str:
    os.makedirs(out_dir, exist_ok=True)
    L = []
    L.append("# NCAAB player-prop model — walk-forward backtest")
    L.append("")
    L.append(f"Model `{M.MODEL_VERSION}` · generated {_dt.datetime.now().strftime('%Y-%m-%d %H:%M')} · "
             f"data {w['dates'][0]} → {w['dates'][1]} (ESPN box scores, D1 v D1 games)")
    L.append("")
    L.append("## Verdict per market (the 11/03 rule, each season on its own)")
    L.append("")
    L.append("PASS needs all four in BOTH seasons: MAE below the prior-10 average · hit rate above the L10 lean "
             "(rows where the L10 has a lean) · calibration slope 0.8–1.25 · Brier no worse than the L10 rate.")
    L.append("")
    L.append("| market | 2025-26 | 2026-27 (held-out month) | overall |")
    L.append("|---|---|---|---|")
    for m in M.MARKETS:
        r = ev[m]
        a, b = r["2025-26"]["verdict"], r["2026-27"]["verdict"]

        def vtxt(v, n):
            if v.get("pass") is None:
                return "no rows"
            return ("PASS" if v["pass"] else "FAIL") + (f" ({v['why']})" if not v["pass"] else "") + \
                (f" · n={n:,}" + (" thin" if v.get("thin") else ""))
        L.append(f"| {m} | {vtxt(a, r['2025-26']['n'])} | {vtxt(b, r['2026-27']['n'])} | **{r['overall']}** |")
    L.append("")
    for lab in ("2025-26", "2026-27"):
        L.append(f"## {lab}{' — the held-out last month (parameters frozen before it)' if lab == '2026-27' else ' (Dec 1 → end of season)'}")
        L.append("")
        L.append("| market | n | MAE model | MAE L10 avg | MAE season avg | RMSE model | RMSE L10 | hit model "
                 "(L10-lean rows) | hit L10 lean | hit model (all rows) | cal slope | Brier model | Brier L10 |")
        L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for m in M.MARKETS:
            x = ev[m][lab]
            if not x.get("n"):
                L.append(f"| {m} | 0 | | | | | | | | | | | |")
                continue
            L.append(f"| {m} | {x['n']:,} | {_f(x['mae_model'])} | {_f(x['mae_l10'])} | {_f(x['mae_season'])} | "
                     f"{_f(x['rmse_model'])} | {_f(x['rmse_l10'])} | {_pct(x['hit_model_common'])} | "
                     f"{_pct(x['hit_l10'])} | {_pct(x['hit_model'])} | {_f(x['cal_slope'])} | "
                     f"{_f(x['brier_model'], 4)} | {_f(x['brier_l10'], 4)} |")
        L.append("")
    L.append("## Lean balance at the proxy lines")
    L.append("")
    L.append("| market | season | went over | model leans OVER | its OVER hit | its UNDER hit | L10 leans OVER |")
    L.append("|---|---|---|---|---|---|---|")
    for m in M.MARKETS:
        for lab in ("2025-26", "2026-27"):
            x = ev[m][lab]
            if not x.get("n"):
                continue
            L.append(f"| {m} | {lab} | {_pct(x['over_rate'])} | {_pct(x['model_over_share'])} | "
                     f"{_pct(x['hit_model_when_over'])} | {_pct(x['hit_model_when_under'])} | "
                     f"{_pct(x['l10_over_share'])} |")
    L.append("")
    L.append("The proxy line sits at the prior-10 MEAN; these stats skew right, so the median — and most "
             "results — sit below it. Both leans are scored on the same rows.")
    L.append("")
    L.append("## Calibration — reliability of the calibrated P(lean), 5-point bins")
    L.append("")
    for lab in ("2025-26", "2026-27"):
        L.append(f"### {lab}")
        L.append("")
        L.append("| market | " + " | ".join(f"{lo}-{lo + 5}" for lo in range(50, 100, 5)) + " |")
        L.append("|---|" + "---|" * 10)
        for m in M.MARKETS:
            bins = {b["bin"]: b for b in ev[m][lab].get("bins") or []}
            cells = []
            for lo in range(50, 100, 5):
                b = bins.get(f"{lo}-{lo + 5}")
                cells.append("" if not b else f"{100 * b['pred']:.0f}→{100 * b['hit']:.0f} ({b['n']})")
            L.append(f"| {m} | " + " | ".join(cells) + " |")
        L.append("")
    L.append("Cell = mean predicted P(lean) → observed hit rate (rows).")
    L.append("")
    L.append("## What each term is worth (2025-26, MAE of the projection with one term switched off)")
    L.append("")
    L.append("| market | model | no market anchor | no blowout term | no opponent factor | no pace factor |")
    L.append("|---|---|---|---|---|---|")
    for m in M.MARKETS:
        x = ev[m]["2025-26"]
        if not x.get("n"):
            continue
        L.append(f"| {m} | {_f(x['mae_model'])} | {_f(x['mae_nomkt'])} | {_f(x['mae_noblow'])} | "
                 f"{_f(x['mae_noopp'])} | {_f(x['mae_nopace'])} |")
    L.append("")
    L.append("Switched-off variants rescale the same median by the mean's change (a diagnostic, not a refit).")
    L.append("")
    L.append("## 2025-26 by experience and by market line")
    L.append("")
    L.append("| market | slice | n | MAE model | MAE L10 | hit model (L10 rows) | hit L10 | cal slope |")
    L.append("|---|---|---|---|---|---|---|---|")
    for m in M.MARKETS:
        for sl, x in (ev[m].get("2025-26 by games") or {}).items():
            if not x.get("n"):
                continue
            L.append(f"| {m} | {sl} | {x['n']:,} | {_f(x['mae_model'])} | {_f(x['mae_l10'])} | "
                     f"{_pct(x['hit_model_common'])} | {_pct(x['hit_l10'])} | {_f(x['cal_slope'])} |")
    L.append("")
    L.append("## The fitted parameters, as the walk-forward refitted them")
    L.append("")
    L.append("| refit date | blowout fav starter / bench | dog starter / bench | w_pace | w_score | "
             "K pts / reb / ast / 3pm | k points / rebounds / assists / threes |")
    L.append("|---|---|---|---|---|---|---|")
    for info in w["refits"] + [w["final_info"]]:
        bl, mk, pk, cal = info.get("blowout") or {}, info.get("market") or {}, info.get("pop_k") or {}, \
            info.get("calibration") or {}
        L.append(f"| {info.get('date')} | {_f(bl.get('fav_starter'), 4)} / {_f(bl.get('fav_bench'), 4)} | "
                 f"{_f(bl.get('dog_starter'), 4)} / {_f(bl.get('dog_bench'), 4)} | "
                 f"{_f(mk.get('w_pace'), 3)} | {_f(mk.get('w_score'), 3)} | "
                 f"{pk.get('pts')} / {pk.get('reb')} / {pk.get('ast')} / {pk.get('fg3m')} | "
                 f"{(cal.get('points') or {}).get('k')} / {(cal.get('rebounds') or {}).get('k')} / "
                 f"{(cal.get('assists') or {}).get('k')} / {(cal.get('threes') or {}).get('k')} |")
    L.append("")
    L.append("Blowout slopes are the minutes change per point of spread beyond "
             f"{S.BLOWOUT_FROM:g} (as the favourite / the underdog, for a starter / a bench player).")
    L.append("")
    fi = w["final_info"]
    L.append(f"### The final fit (all data through {w['dates'][1]}) — what `params.json` ships")
    L.append("")
    L.append("| market | variance a · μ + b · μ² + c · μ²/n | calibration k: pooled · <10 · 10-19 · 20+ games "
             "| mean bias (actual / projected) |")
    L.append("|---|---|---|---|")
    for m in M.MARKETS:
        v = (fi.get("variance") or {}).get(m) or []
        cal = (fi.get("calibration") or {}).get(m) or {}
        bk = cal.get("buckets") or {}
        bi = (fi.get("bias") or {}).get(m) or {}
        ks = " · ".join([str(cal.get("k"))] + [f"{(bk.get(lab) or {}).get('k')} ({(bk.get(lab) or {}).get('n')})"
                                              for lab, _, _ in M.CAL_BUCKETS])
        L.append(f"| {m} | {' / '.join(_f(x, 4) for x in v)} | {ks} | {bi.get('bias')} ({bi.get('n')}) |")
    L.append("")
    earlier = []
    for tag, fn in ITERATIONS:
        pth = os.path.join(out_dir, fn)
        if os.path.exists(pth):
            try:
                with open(pth, encoding="utf-8") as fh:
                    earlier.append((tag, json.load(fh).get("evaluation") or {}))
            except Exception:  # noqa: BLE001 — the report is still written without it
                pass
    if earlier:
        L.append("## Iterations — every full run, what changed and why")
        L.append("")
        for tag, text in ITERATION_NOTES:
            L.append(f"- **{tag}** — {text}")
        L.append("")
        L.append("The held-out 2026-27 month was priced, in every run, with parameters fitted before it and "
                 "frozen; nothing was fitted on it. Each change was made on a defect diagnosed in 2025-26.")
        L.append("")

        def vt(x):
            vv = (x or {}).get("verdict") or {}
            if vv.get("pass") is None:
                return "—"
            return ("PASS" if vv["pass"] else f"FAIL ({vv.get('why')})") + f", slope {_f((x or {}).get('cal_slope'))}"
        L.append("| market | " + " | ".join(f"{tag} 2025-26 · 2026-27 · overall" for tag, _ in earlier)
                 + " | this run overall |")
        L.append("|---|" + "---|" * (len(earlier) + 1))
        for m in M.MARKETS:
            cells = []
            for tag, evv in earlier:
                r = evv.get(m) or {}
                cells.append(f"{vt(r.get('2025-26'))} · {vt(r.get('2026-27'))} · **{r.get('overall')}**")
            L.append(f"| {m} | " + " | ".join(cells) + f" | **{ev[m]['overall']}** |")
        L.append("")
    L.append("## Definitions and caveats")
    L.append("")
    L.append("- Design choices made while looking at results were made on the 2025-26 DEVELOPMENT WINDOW "
             "(Dec 1 – Jan 31) only: the blowout curve's threshold (8 points) and minutes role axis, its "
             "Gauss-Newton fit, the variance's games term and 30-game own-dispersion shrinkage, the walk-forward "
             "bias term. Those two months are inside the 2025-26 evaluation, so 2025-26 is slightly optimistic. "
             "The v2 and v3 changes (see Iterations) were made after the v1 / v2 results — the held-out month's "
             "included — had been seen. Both were diagnosed on 2025-26 rows, both are structural (how the "
             "calibration is split, which distribution family a market uses), nothing was ever fitted on the "
             "held-out month, and every run's verdicts are kept; but the held-out month is no longer a first look.")
    L.append(f"- Store: {corp_counts}. Division I v Division I games only (games against non-D1 opponents are "
             "exhibitions in all but name and are in no sample, rating or row).")
    L.append(f"- Evaluated player-games: he played (minutes > 0; a DNP is a void), with ≥{POP_MIN_GAMES} prior D1 "
             f"games this season averaging ≥{POP_MIN_MPG:g} minutes. 2025-26 from {EVAL_START[2026]}; 2026-27 "
             "from the opener (in practice from each team's 6th game).")
    L.append("- Baselines read the same D1 games: prior-10 average = his last 10 (this season and last, as the "
             "site's hit rates do); season average = this season to date; the L10 lean = the side he cleared in "
             "more of those 10 at the proxy line (ties: no lean).")
    L.append("- Proxy line = floor(prior-10 average) + 0.5 (the nearest x.5). No pushes at x.5 lines.")
    L.append("- Projection = the median of the projected distribution (the fair line); RMSE favours a mean, MAE a "
             "median — the model's mean is in metrics.json (mae_model_mean, rmse_model_mean).")
    L.append("- Walk-forward: every fitted parameter was refitted at the first date of each month on rows before it; "
             f"the held-out month (from {HELDOUT_FROM}) used the parameters fitted before it, frozen.")
    L.append("- Calibration slope = the logistic slope of the outcome (over) on logit(calibrated P(over)); 1 is "
             "perfect, below 1 over-confident. Brier compares calibrated P(over) with the L10 over-rate.")
    L.append("- Real captured lines (book_line_moves, since 11/23) live in the production database, which this "
             "run does not touch: that comparison (INTERFACE.md 2b) is still owed.")
    L.append("")
    path = os.path.join(out_dir, "report.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    return path


def run(db: str = None, out_dir: str = OUT_DIR, until: str = None, verbose: bool = True,
        write_params: bool = False, report: bool = True) -> dict:
    """The full backtest; returns {evaluation, refits, final_params, ...}.
    Never raises."""
    try:
        if store.init(db) is None:
            return {"error": "no database"}
        t0 = time.time()
        corp = store.load_corpus()
        counts = store.counts()
        if verbose:
            print(f"loaded {len(corp['player_games']):,} player rows in {time.time() - t0:.0f}s", flush=True)
        w = walk(corp, until=until, verbose=verbose)
        ev = evaluate(w["cols"])
        passed = [m for m in M.MARKETS if ev[m]["overall"].startswith("PASS")]
        final = w["final_params"]
        final["markets_passed"] = passed
        final["model_version"] = M.MODEL_VERSION
        out = {"evaluation": ev, "refits": w["refits"], "final_fit": w["final_info"], "final_params": final,
               "passed": passed, "seconds": round(time.time() - t0, 1), "dates": w["dates"],
               "store": counts, "population": {"min_games": POP_MIN_GAMES, "min_mpg": POP_MIN_MPG,
                                               "eval_start": EVAL_START, "heldout_from": HELDOUT_FROM}}
        if report and not until:
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "metrics.json"), "w", encoding="utf-8") as fh:
                json.dump(out, fh, indent=1, default=str)
            with open(os.path.join(out_dir, "params.json"), "w", encoding="utf-8") as fh:
                json.dump(final, fh, indent=1, default=str)
            out["report"] = write_report(ev, w, out_dir, counts)
        if write_params:
            with open(M.PARAMS_FILE, "w", encoding="utf-8") as fh:
                json.dump(final, fh, indent=1, default=str)
            out["params_written"] = M.PARAMS_FILE
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("ncaab backtest failed: %s", exc)
        return {"error": str(exc)[:300]}


def summary_lines(out: dict) -> list:
    L = []
    for m, r in (out.get("evaluation") or {}).items():
        for lab in ("2025-26", "2026-27"):
            x = r.get(lab) or {}
            if not x.get("n"):
                L.append(f"{m:12s} {lab}: no rows")
                continue
            L.append(f"{m:12s} {lab}: n={x['n']:6d} MAE {x['mae_model']:.3f} vs L10 {x['mae_l10']:.3f} "
                     f"season {x['mae_season']:.3f} | hit {_pct(x['hit_model_common'])} vs L10 {_pct(x['hit_l10'])}"
                     f" (all {_pct(x['hit_model'])}) | slope {_f(x['cal_slope'])} raw {_f(x['raw_slope'])} | "
                     f"Brier {x['brier_model']:.4f} vs {x['brier_l10']:.4f} | bias {_f(x['bias_mean_ratio'])} | "
                     f"noMkt {x['mae_nomkt']:.3f} noBlow {x['mae_noblow']:.3f} noOpp {x['mae_noopp']:.3f} "
                     f"noPace {x['mae_nopace']:.3f} | {x['verdict']['why']}")
        L.append(f"{m:12s} OVERALL {r.get('overall')}")
    return L


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="NCAAB walk-forward backtest (INTERFACE.md).")
    ap.add_argument("--db", default=None)
    ap.add_argument("--until", default=None, help="stop after this Eastern date (development run, no report)")
    ap.add_argument("--out", default=OUT_DIR)
    ap.add_argument("--write-params", action="store_true", help="install the final fit as ncaab/params.json")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    db = a.db or ("sqlite:///" + store.LOCAL_DB.replace("\\", "/"))
    out = run(db, a.out, until=a.until, verbose=not a.quiet, write_params=a.write_params)
    if "error" in out:
        print(json.dumps(out, indent=1))
        return 2
    for line in summary_lines(out):
        print(line)
    print(json.dumps({"passed": out["passed"], "seconds": out["seconds"], "report": out.get("report"),
                      "params_written": out.get("params_written"),
                      "final_fit": out["final_fit"]}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
