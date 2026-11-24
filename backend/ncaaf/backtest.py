"""
NCAAF walk-forward backtest — the 11/03 rule for a new sport (INTERFACE.md).

    cd backend
    py -3 -m ncaaf.backtest                       # full run -> analysis/ncaaf_backtest/
    py -3 -m ncaaf.backtest --until 2025-12-31    # a development run (no report written)
    py -3 -m ncaaf.backtest --write-params        # also install the final fit as ncaaf/params.json

"It ships only if it's better (hit rate and projection error) and calibration
isn't worse", against what members saw before the model: the L10 lean and the
L10 average.

STRICTLY WALK-FORWARD. The store is replayed one Eastern date at a time.
Every game of a date is projected from the State as it stood the night
before (player samples, team volumes, opponent-adjusted ratings, role
means), and only then are that date's box scores ingested — so a game's own
rows can never reach its history, whatever the timestamps say (CS2 had rows
stamped before the listed start; here a date is the unit and a game is only
ever ingested after every game of its date was priced). Everything FITTED —
the script multipliers and sigma, the share-blowout slopes, the market
weights and elasticities, the rate shrinkage, the variance functions, the
shapes, the bias and the calibration slopes — is refitted on the first game
date of each week on rows logged strictly before it (an expanding window).
THE HELD-OUT WEEKS (from HELDOUT_FROM: the last four Saturdays of the 2026
season to date) are priced with the parameters fitted before them and
frozen — nothing is tuned on them.

THE FUNCTION SCORED IS THE FUNCTION THAT SHIPS: model.core /
model.market_distribution / model.price's Dist are the live path.

THE POPULATION (model.in_population — the same test the live path applies):
a player-game is EVALUATED when it is an FBS v FBS game he appeared in (any
box category; a player absent from the box is a void, like a DNP), and,
before it, he had >= 4 FBS games this season with the market's volume floor
per game over them: >= 10 pass attempts (passing markets and Pass + Rush),
>= 5 carries (rushing markets; Rush + Rec for non-quarterbacks), >= 2
receptions (receiving markets). Rows outside it with >= 2 games and half the
floor are logged for the variance and shape fits only.

THE LINES ARE PROXIES AND THAT IS STATED. No stored history of college book
lines exists in this worktree (book_line_moves lives in the production
database, which this run may not touch). A proxy at the L10 average
flatters any model that regresses to the long-run rate (the L10 average is
the noisiest line there is), so every market is scored at THREE line rules,
each floor(x) + 0.5 (no pushes):
    (a) recent   the prior-10 average — L10 needs ten prior games (this
                 season and last); a college player usually has fewer, and
                 then it is the prior-5 average (prior-4 at four games)
    (b) blend    half the recent average, half the season-to-date average
    (c) season   the season-to-date average
The L10 lean (the side he cleared in more of those recent games at that
line; a tie is no lean) and the L10 rate (the share of them over it) are the
baselines at every rule.

PASS (per market, per window — never pooled), the strict reading: MAE below
the recent average's, hit rate above the L10 lean's at all three line rules
(on the rows where the L10 has a lean), calibration slope in [0.8, 1.25] and
Brier no worse than the L10 rate at all three. The INTERFACE minimum (line
rule a only) is reported beside it. A market passes overall when it passes in
the 2025 window AND the held-out 2026 weeks; the 2026 weeks before the
hold-out are the second calibration split, reported beside them.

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

log = logging.getLogger("baseline.ncaaf.backtest")

WINDOWS = (("2025", 2025, "2025-10-01", "2026-02-01"),
           ("2026 pre-holdout", 2026, "2026-08-01", "2026-10-24"),
           ("2026 held-out", 2026, "2026-10-25", "2027-02-01"))
VERDICT_WINDOWS = ("2025", "2026 held-out")
HELDOUT_FROM = "2026-10-25"          # the held-out weeks: 2026-10-25 .. the newest stored date
LOG_MIN_GAMES = 2
L10, L5 = 10, 5
SLOPE_RANGE = (0.8, 1.25)
MIN_N_DECIDE = 300                   # rows a window needs before its verdict is a verdict
RULES = ("a", "b", "c")
RULE_LABEL = {"a": "recent avg (L10, else L5)", "b": "blend (½ recent + ½ season)", "c": "season avg"}
BIAS_MIN_ROWS = 400
BIAS_CLAMP = (0.85, 1.15)
BOOT_N = 100
BOOT_SEED = 7
CAL_MIN_ROWS = 200
CAL_SIDE_MIN = 300
CAL_SIDE_PRIOR_SD = 2.0
DIST_MIN_POP = 600
_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.path.join(_REPO, "analysis", "ncaaf_backtest")

COLS = ("date", "season", "pop", "fit", "role", "y", "mu", "mus", "med", "var", "games", "rn", "ravg", "savg",
        "la", "lb", "lc", "pa", "pb", "pc", "oa", "ob", "oc", "ko", "ku", "b", "has_line",
        "mu_noopp", "mu_nomkt", "mu_noblow", "mu_noscript")
MIN_LINE = 0.5                       # no book posts a line below 0.5
BCOLS = ("ratio", "x0", "x1", "x2", "x3", "xb0", "xb1", "xb2", "xb3", "w")
ROLE_CODE = {"QB": 0.0, "RB": 1.0, "WR": 2.0}

# Earlier full runs kept beside the report (their own report_*.md beside them).
ITERATIONS = (("v1", "metrics_v1_pooled_calibration.json"),)
ITERATION_NOTES = (
    ("v1 = this model", "report_v1_pooled_calibration.md / metrics_v1_pooled_calibration.json are byte copies "
     "of the FIRST full run (the first time any 2026 row was scored). Nothing in the model changed after it; "
     "this report adds only the calibration slopes' bootstrap standard errors, so every number and verdict "
     "matches. The 'pooled_calibration' in the file names is a naming slip: that run already used one slope "
     "per lean side."),
)
# Every model change, in order — all made on the 2025 season (the development
# window) BEFORE any 2026 row was scored. The 2025 window is therefore
# in-sample for these choices (slightly optimistic); 2026 is not.
DEV_LOG = (
    ("Share shrinkage", "a fringe share prior worth one game (the NFL's, built for 17-game seasons) pulled "
     "every evaluated player's share 7-12% below his own while the team volume was unbiased to 1% "
     "(quarterbacks' attempt share 0.908 -> 0.796, actual 0.911). Now: the role's mean share worth 0.3 game."),
    ("Role groups", "quarterbacks' rushing (sacks included) and backs' rushing shared one variance, shape and "
     "calibration; the quarterbacks' calibration slope read 0.13 against the backs' 0.92, and backs' receiving "
     "ran 15% above outcomes. Now each group (rush|qb, receiving|rb) has its own variance, shape, bias and "
     "calibration."),
    ("Recent form", "team completions regressed on the model and the last three games: 0.69 x model + 0.30 x "
     "recent. Now team pass attempts, rushes and completions, and each share kind per role, are blended toward "
     "their recent values by weights fitted walk-forward (fitted 0.11-0.26 for team volume; receivers' share "
     "blend fitted to ~0)."),
    ("Rate shrinkage per role", "one method-of-moments K for yards per carry pooled over roles (~109 carries, set "
     "by the backs) dragged scramblers toward the quarterback mean. Now K per role (quarterbacks ~20 carries)."),
    ("Distribution", "a noise floor d in the variance function (a pocket passer's sack-and-scramble noise does "
     "not shrink with his mean); one shape band per 500 rows (one band had put scramblers' median 24% under "
     "their mean); receptions moved to the measured shape because of the invisible zero (receivers projected "
     "for 2-3 catches show a 0 in 6% of rows against the negative binomial's 14%)."),
    ("Negative yards", "the shape lumped negative yards at 0, so P(over -1.5) was exactly 1 for pocket passers "
     "with a negative recent average — the main cause of the quarterbacks' rushing miscalibration. Negative "
     "outcomes are now carried; proxy lines are floored at 0.5 (no book posts lower)."),
    ("Own-history blend", "regressed on the projection and the player's own averages, outcomes put no weight on "
     "the averages for backs' rushing (0.99 x projection) but real weight for receivers' catches (0.32 / 0.31 "
     "/ 0.19) and quarterbacks' completions. Now each component is blended toward his recent and season "
     "averages by weights fitted walk-forward per market and role group; combos sum the blended components."),
    ("Distribution population", "variance and shape fitted on the priced population once it has 600 rows (the "
     "relaxed rows had made receivers' shape too symmetric: median 13% high, mean right)."),
    ("Calibration per lean side", "receivers' OVER leans claimed ~55% and hit 47-51% while their UNDER leans were "
     "calibrated (the nfl/dist2.py finding); one slope per side (weak prior) keeps the projection-lean agreement. "
     "It did not repair the receivers: their OVER leans hit under 50%, which no confidence map can fix."),
)


def season_of(d: str) -> int:
    y, m = int(d[:4]), int(d[5:7])
    return y if m >= 7 else y - 1


def _dint(d: str) -> float:
    return float(d.replace("-", ""))


def _week(d: str) -> tuple:
    return _dt.date.fromisoformat(d).isocalendar()[:2]


# ── vectorised shape probabilities (the refit's p under today's shape) ──────
def shape_p_over(mu, sd, line, shape):
    """P(over an x.5 line) for arrays under a fitted shape: 1 - G((L - mu)/sd)."""
    import numpy as np
    edges = np.array(shape.get("edges") or [], dtype=float)
    bands = shape.get("bands") or []
    b = np.searchsorted(edges, mu, side="right") if len(edges) else np.zeros(len(mu), dtype=int)
    b = np.minimum(b, len(bands) - 1)
    z = (line - mu) / np.maximum(sd, 1e-9)
    out = np.empty(len(mu))
    pcts = np.array(S.SHAPE_PCTS) / 100.0
    for i, band in enumerate(bands):
        m = b == i
        if m.any():
            out[m] = 1.0 - np.interp(z[m], np.array(band["z"]), pcts)
    return out


# ── the refit (expanding window, strictly before `date`) ────────────────────
def team_script_rows(state, before: str) -> list:
    """Every ingested FBS team-game before `before` with the team's season
    means — the rows stats.fit_scenarios reads."""
    rows = []
    for tid, tgs in state.team_games.items():
        by_season = defaultdict(list)
        for t in tgs:
            if t.date < before and t.pass_rate is not None:
                by_season[t.season].append(t)
        for ss, lst in by_season.items():
            if len(lst) < 3:
                continue
            prm = sum(t.pass_rate for t in lst) / len(lst)
            plm = sum(t.plays for t in lst) / len(lst)
            for t in lst:
                rows.append({"spread": t.spread, "margin": t.margin, "pr": t.pass_rate, "plays": t.plays,
                             "pr_mean": prm, "plays_mean": plm})
    return rows


def refit(state, cols, brow, mrows, params, season, date, trows=None, srows=None) -> tuple:
    """New params from everything logged before `date`. Each fit falls back
    to the previous value when its data is thin."""
    import numpy as np
    p = json.loads(json.dumps(params))
    info = {"date": date}
    k = S.fit_rate_k(state, season)
    p["rate_k"] = k
    info["rate_k"] = {s: {r: round(v, 1) for r, v in kv.items()} for s, kv in k.items()}
    tr = S.fit_team_recent(trows or [])
    if tr:
        p["team_recent"] = {q: tr[q] for q in S.TEAM_RECENT_Q}
    info["team_recent"] = ({q: round(tr[q], 3) for q in S.TEAM_RECENT_Q} | {"n": tr["n"]} if tr
                           else {"n": len(trows or []), "note": "too few rows: previous kept"})
    info["share_blend"] = {}
    p.setdefault("share_blend", json.loads(json.dumps(S.SHARE_BLEND_DEFAULT)))
    for kind in S.SHARES:
        rows_k = (srows or {}).get(kind) or []
        ent = p["share_blend"].get(kind) or {}
        if "g" in ent or "l" in ent:
            ent = {"all": ent}
        info["share_blend"][kind] = {}
        for role in ("all",) + S.ROLES:
            sb = S.fit_share_blend(rows_k if role == "all" else [r for r in rows_k if r.get("role") == role])
            if sb:
                ent[role] = {"g": sb["g"], "l": sb["l"]}
            info["share_blend"][kind][role] = ({"g": round(sb["g"], 3), "l": round(sb["l"], 3), "n": sb["n"]}
                                               if sb else None)
        p["share_blend"][kind] = ent
    sc = S.fit_scenarios(team_script_rows(state, date))
    if sc.get("n", 0) >= 300:
        p["script"] = {kk: sc[kk] for kk in ("sigma", "pr", "plays")}
    info["script"] = {"n": sc.get("n"), "sigma": round(float(sc.get("sigma", 0)), 2),
                      "pr": {s: round(v, 3) for s, v in (sc.get("pr") or {}).items()},
                      "plays": {s: round(v, 3) for s, v in (sc.get("plays") or {}).items()}}
    info["blowout"] = {}
    p.setdefault("blowout", {})
    for kind in S.SHARES:
        b = brow[kind]
        bl = S.fit_blowout([{"ratio": b["ratio"][i], "w": b["w"][i],
                             "x": [b[f"x{j}"][i] for j in range(4)],
                             "xbar": [b[f"xb{j}"][i] for j in range(4)]} for i in range(len(b["ratio"]))])
        if bl.get("n", 0) >= 400:
            p["blowout"][kind] = {kk: bl[kk] for kk in ("from", "fav_starter", "fav_bench", "dog_starter",
                                                         "dog_bench")}
        info["blowout"][kind] = {kk: (round(v, 5) if isinstance(v, float) else v) for kk, v in bl.items()}
    mk = S.fit_market(mrows)
    if mk:
        p["market"] = {"w_pace": mk["w_pace"], "w_score": mk["w_score"], "elastic": mk["elastic"]}
    info["market"] = ({"w_pace": round(mk["w_pace"], 3), "w_score": round(mk["w_score"], 3),
                       "elastic": {s: round(v, 3) for s, v in mk["elastic"].items()}, "n": mk["n_rows"]}
                      if mk else {"n": len(mrows), "note": "too few rows: previous weights kept"})
    p.setdefault("shape", {})
    p.setdefault("bias", {})
    info["shape"], info["variance"], info["calibration"], info["bias"] = {}, {}, {}, {}
    for m, c in cols.items():
        n = len(c["y"])
        if n == 0:
            info["calibration"][m] = {"k": M.calibration_k(p, m), "n": 0}
            continue
        g = {kk: np.frombuffer(c[kk], dtype=float) if len(c[kk]) else np.zeros(0) for kk in
             ("pop", "fit", "role", "y", "mu", "mus", "ravg", "savg", "var", "games", "b", "la", "lb", "lc",
              "pa", "pb", "pc")}
        # the market's own rows, then its role group's (model.GROUP_MARKETS):
        # each key fitted on the rows it prices
        keys = [(m, np.ones(n, dtype=bool))]
        if m in M.GROUP_MARKETS:
            role, tag = M.GROUP_MARKETS[m]
            in_g = g["role"] == ROLE_CODE[role]
            keys = [(m, ~in_g), (f"{m}|{tag}", in_g)]
        for key, km in keys:
            popm = (g["pop"] > 0) & km
            # the distribution is fitted on the population the model prices
            # (model.in_population) once it has DIST_MIN_POP rows; the relaxed
            # rows (2+ games, half the volume floor) only bridge the first
            # weeks. Fitted on the relaxed rows, the receivers' shape was less
            # skewed than the priced receivers' outcomes: their median ran 13%
            # high while their mean was right (development window).
            fitm = popm if int(popm.sum()) >= DIST_MIN_POP else ((g["fit"] > 0) & km)
            # the own-history blend of a component market (stats.fit_own_blend):
            # the structural mean against his recent and season averages
            if m in M.COMP_MARKET.values():
                ob = S.fit_own_blend([{"y": float(y), "mu": float(a), "r": float(r), "s": float(s)}
                                      for y, a, r, s in zip(g["y"][popm], g["mus"][popm], g["ravg"][popm],
                                                            g["savg"][popm])])
                if ob:
                    p.setdefault("own_blend", {})[key] = {"r": ob["r"], "s": ob["s"]}
                info.setdefault("own_blend", {})[key] = ({"r": round(ob["r"], 3), "s": round(ob["s"], 3),
                                                          "n": ob["n"]} if ob else None)
            # the measured shape first, so the calibration below reads the
            # probabilities the current shape gives the earlier rows
            if m in M.SHAPE_MARKETS:
                sh = S.fit_shape([{"mu": float(a), "var": float(v), "y": float(y)}
                                  for a, v, y in zip(g["mu"][fitm], g["var"][fitm], g["y"][fitm])])
                if sh:
                    p["shape"][key] = sh
                cur = p["shape"].get(key)
                info["shape"][key] = ({"edges": [round(e, 1) for e in cur["edges"]],
                                       "z_median": [round(bd["z"][S.SHAPE_PCTS.index(50.0)], 3) for bd in cur["bands"]],
                                       "n": [bd["n"] for bd in cur["bands"]]} if cur else None)
            # the projection's own level (nba prop_bias's role): actual / the
            # mean before any bias, over earlier evaluated rows
            nb = int(popm.sum())
            if nb >= BIAS_MIN_ROWS:
                pre = g["mu"][popm] / np.where(g["b"][popm] > 0, g["b"][popm], 1.0)
                if pre.sum() > 0:
                    p["bias"][key] = float(max(BIAS_CLAMP[0], min(BIAS_CLAMP[1], g["y"][popm].sum() / pre.sum())))
            info["bias"][key] = {"bias": round(float(M._pget(p, "bias", m, key) or 1.0), 4), "n": nb}
            fv = S.fit_variance([{"mu": float(a), "y": float(y), "n": float(nn)}
                                 for a, y, nn in zip(g["mu"][fitm], g["y"][fitm], g["games"][fitm])])
            if fv:
                p["variance"][key] = list(fv)
            info["variance"][key] = [round(x, 4) for x in (fv or M._pget(p, "variance", m, key)
                                                           or M.DEFAULT_VARIANCE[m])]
            # calibration on the evaluated rows at all three line rules (a row
            # whose lines coincide counts once), p under today's shape
            cal = []
            if nb:
                shape_now = M._pget(p, "shape", m, key) if m in M.SHAPE_MARKETS else None
                mu_p, sd_p, y_p = g["mu"][popm], np.sqrt(np.maximum(g["var"][popm], 1e-9)), g["y"][popm]
                seen = None
                for rl, pl in (("la", "pa"), ("lb", "pb"), ("lc", "pc")):
                    L = g[rl][popm]
                    pr = shape_p_over(mu_p, sd_p, L, shape_now) if shape_now else g[pl][popm]
                    keep = np.ones(len(L), dtype=bool) if seen is None else ~np.any(
                        np.stack([L == s for s in seen]), axis=0)
                    seen = [L] if seen is None else seen + [L]
                    for pv, yv, lv in zip(pr[keep], y_p[keep], L[keep]):
                        cal.append({"p": float(min(0.995, max(0.005, pv))), "y": 1 if yv > lv else 0})
            prev = M._pget(p, "calibration", m, key)
            entry = dict(prev) if isinstance(prev, dict) else {
                "all": float(prev if isinstance(prev, (int, float)) else 1.0)}
            kk, nn = S.fit_calibration(cal, min_rows=CAL_MIN_ROWS)
            if nn >= CAL_MIN_ROWS:
                entry["all"] = kk
                # one slope per lean side (model.calibration_k), each on its own
                # side's rows, MAP toward the pooled slope with a WEAK prior: a
                # side's rows sit near 50% and carry little information, and a
                # N(k, 0.5) prior held the receivers' OVER side at ~0.87 while
                # those leans hit 47-49% (development window)
                for side, sel in (("over", lambda r: r["p"] >= 0.5), ("under", lambda r: r["p"] < 0.5)):
                    ks, ns = S.fit_calibration([r for r in cal if sel(r)], prior_k=kk, prior_sd=CAL_SIDE_PRIOR_SD,
                                               min_rows=CAL_SIDE_MIN)
                    if ns >= CAL_SIDE_MIN:
                        entry[side] = ks
                    else:
                        entry.pop(side, None)
                p["calibration"][key] = entry
            elif key == m:
                p["calibration"][key] = entry
            info["calibration"][key] = {"k": round(M.calibration_k(p, m, key=key), 4), "n": nn,
                                        "over": round(M.calibration_k(p, m, key=key, side="over"), 4),
                                        "under": round(M.calibration_k(p, m, key=key, side="under"), 4)}
    p["fitted_through"] = date
    return p, info


# ── the walk-forward ─────────────────────────────────────────────────────────
def _hist_vals(p, season, parts):
    """(recent values, season values) of a market before the game: recent =
    the last 10 games (this season and last) when he has ten, else the last
    5 (fewer at four games); season = this season's games."""
    cur = p.season_games(season)
    allg = p.season_games(season - 1) + cur
    win = allg[-L10:] if len(allg) >= L10 else allg[-L5:]
    rv = [sum(g.stat(s) or 0.0 for s in parts) for g in win]
    sv = [sum(g.stat(s) or 0.0 for s in parts) for g in cur]
    return rv, sv


def _diag_means(c: dict, parts) -> dict:
    """The market's mean with one term switched off (a diagnostic, not a refit)."""
    mm, f = c["means"], c["factors"]
    fo, fm, fb = f["opp"], f["mkt"], f["blow"]
    pr_s = f["pr_script"] or 1.0
    pr = c["ge"]["pass_rate"]
    rush_noscript = (1.0 - pr / pr_s) / (1.0 - pr) if pr < 1.0 else 1.0
    off_opp = {"pass_att": 1.0, "pass_cmp": fo["cmp"], "pass_yds": fo["ypa"], "pass_td": fo["tdr"],
               "rush_att": 1.0, "rush_yds": fo["ypc"], "rec": 1.0, "rec_yds": fo["ypr"]}
    off_mkt = {"pass_att": 1.0, "pass_cmp": fm["cmp"], "pass_yds": fm["ypa"], "pass_td": fm["tdr"],
               "rush_att": 1.0, "rush_yds": fm["ypc"], "rec": fm["cmp"], "rec_yds": fm["cmp"] * fm["ypr"]}
    off_blow = {"pass_att": fb["ds"], "pass_cmp": fb["ds"], "pass_yds": fb["ds"], "pass_td": fb["ds"],
                "rush_att": fb["cs"], "rush_yds": fb["cs"], "rec": fb["rs"], "rec_yds": fb["rs"]}
    off_script = {"pass_att": pr_s, "pass_cmp": pr_s, "pass_yds": pr_s, "pass_td": pr_s,
                  "rush_att": 1.0 / rush_noscript, "rush_yds": 1.0 / rush_noscript, "rec": pr_s, "rec_yds": pr_s}
    out = {}
    for nm, off in (("noopp", off_opp), ("nomkt", off_mkt), ("noblow", off_blow), ("noscript", off_script)):
        out[nm] = sum(mm[s] / (off[s] or 1.0) for s in parts)
    return out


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
    brow = {k: {c: array("d") for c in BCOLS} for k in S.SHARES}
    mrows, refits, trows = [], [], []
    srows = {k: [] for k in S.SHARES}
    cur_week, frozen = None, False
    t0 = time.time()
    n_rows = 0
    for d in dates:
        season = season_of(d)
        if _week(d) != cur_week and not frozen:
            cur_week = _week(d)
            params, info = refit(st, cols, brow, mrows, params, season, d, trows, srows)
            refits.append(info)
            if d >= HELDOUT_FROM:
                frozen = True                 # the held-out weeks: fitted before them, then frozen
                params["frozen_from"] = d
        rt = st.ratings(season)
        for g in sorted(g_by[d], key=lambda x: x.get("date") or ""):
            rec = S.game_record(g, tg_game.get(g.get("id")) or {})
            if rec is None:
                continue
            # the night-before view of this game for the market fit (team pass
            # TDs are not needed by market_row's metrics except tdr: add them)
            ptd = defaultdict(float)
            for r in pg_game.get(g.get("id")) or []:
                ptd[r.get("team_id")] += S._nz(r.get("pass_td"))
            rec["box"] = {tid: dict(b, pass_td=ptd.get(tid, 0.0)) for tid, b in rec["box"].items()}
            mrows.extend(S.market_row(st, rt, rec, params))
            h, a = rec["home"], rec["away"]
            sh = rec["spread_home"]
            for tid, opp in ((h, a), (a, h)):
                spread_t = None if sh is None else (sh if tid == h else -sh)
                ctx = {"team": tid, "opp": opp, "spread_team": spread_t, "total": rec["total"]}
                tb = rec["box"][tid]
                team_vol = {"ds": S._nz(tb.get("pass_att")), "cs": S._nz(tb.get("rush_att")),
                            "rs": S._nz(tb.get("pass_cmp"))}
                # the team's volume as the model saw it before kick-off (cached
                # under core()'s key), beside what happened: the recent-form fit
                gkey = (tid, opp, season, S.num(spread_t), S.num(rec["total"]), params.get("fitted_through"),
                        id(params))
                ge = st.ge_cache.get(gkey)
                if ge is None:
                    ge = S.game_expectation(st, rt, tid, opp, season, S.num(spread_t), S.num(rec["total"]), params)
                    st.ge_cache[gkey] = ge
                if ge and ge.get("volume_recent"):
                    vm, vr = ge["volume_model"], ge["volume_recent"]
                    trows.append({"pass_att_a": team_vol["ds"], "pass_att_m": vm["pass_att"], "pass_att_r": vr["pass_att"],
                                  "rush_att_a": team_vol["cs"], "rush_att_m": vm["rush_att"], "rush_att_r": vr["rush_att"],
                                  "completions_a": team_vol["rs"], "completions_m": vm["completions"],
                                  "completions_r": vr["completions"]})
                for r in pg_game.get(g.get("id")) or []:
                    if r.get("team_id") != tid:
                        continue
                    p = st.players.get(r.get("athlete_id"))
                    if p is None:
                        continue
                    cur = p.season_games(season)
                    if len(cur) < LOG_MIN_GAMES:
                        continue
                    pgm = {s: sum(S._nz(gg.stat(s)) for gg in cur) / len(cur) for s in ("pass_att", "rush_att",
                                                                                     "rec")}
                    if pgm["pass_att"] < 2.0 and pgm["rush_att"] < 1.0 and pgm["rec"] < 0.5:
                        continue
                    c = M.core(st, p.pid, season, ctx, params, min_games=LOG_MIN_GAMES)
                    if not c:
                        continue
                    smp = c["smp"]
                    actual = {s: S._nz(r.get(s)) for s in S.PSTATS}
                    # the share-blowout rows: tonight's actual share over his base;
                    # the share-blend rows: his raw base, last three, role mean
                    floor_of = {"ds": ("pass_att", 5.0), "cs": ("rush_att", 2.5), "rs": ("rec", 1.0)}
                    for kind, (stat, _tstat) in S.SHARES.items():
                        base = smp["shares"][kind]
                        tv = team_vol[kind]
                        if base < 0.02 or tv <= 0:
                            continue
                        fs, ff = floor_of[kind]
                        if c["per_game"].get(fs, 0.0) >= ff and smp["share_recent"][kind] is not None:
                            srows[kind].append({"a": actual[stat] / tv, "b": smp["share_raw"][kind],
                                                "r": smp["share_recent"][kind], "gm": smp["share_group"][kind],
                                                "w": smp["share_raw"][kind] * tv, "role": c["role"]})
                        bp = (params.get("blowout") or {}).get(kind) or S.BLOW_DEFAULT
                        x = S.blow_features(spread_t, smp["mix"][kind], bp.get("from", S.BLOW_FROM))
                        b = brow[kind]
                        b["ratio"].append((actual[stat] / tv) / base)
                        for j in range(4):
                            b[f"x{j}"].append(x[j])
                            b[f"xb{j}"].append(smp["xbar"][kind][j])
                        b["w"].append(base * tv)
                    for m, parts in M.MARKETS.items():
                        stat, floor = M.VOLUME_FLOOR[m]
                        pop = 1.0 if M.in_population(c, m) else 0.0
                        fit = 1.0 if (c["n"] >= LOG_MIN_GAMES and c["per_game"].get(stat, 0.0) >= 0.5 * floor
                                      and not (m in M.NON_QB_MARKETS and c["role"] == "QB")) else 0.0
                        if not pop and not fit:
                            continue
                        md = M.market_distribution(c, m, st, params)
                        if not md:
                            continue
                        mu, var, _b = md
                        y = sum(actual[s] for s in parts)
                        key = M.fit_key(m, c["role"])
                        dist = M.Dist(mu, var, m, params, key)
                        med = M.fair_line(dist)
                        rv, sv = _hist_vals(p, season, parts)
                        ravg = sum(rv) / len(rv)
                        savg = sum(sv) / len(sv)
                        lines = {"a": max(MIN_LINE, math.floor(ravg) + 0.5),
                                 "b": max(MIN_LINE, math.floor(0.5 * ravg + 0.5 * savg) + 0.5),
                                 "c": max(MIN_LINE, math.floor(savg) + 0.5)}
                        dg = _diag_means(c, parts)
                        bias = float(M._pget(params, "bias", m, key) or 1.0)
                        cc = cols[m]
                        vals = {"date": _dint(d), "season": season, "pop": pop, "fit": fit,
                                "role": ROLE_CODE.get(c["role"], 2.0), "y": y, "mu": mu, "med": med, "var": var,
                                "mus": sum(c["struct"][s] for s in parts),
                                "games": float(c["n"]), "rn": float(len(rv)), "ravg": ravg, "savg": savg,
                                "ko": M.calibration_k(params, m, key=key, side="over"),
                                "ku": M.calibration_k(params, m, key=key, side="under"), "b": bias,
                                "has_line": 1.0 if rec["total"] is not None else 0.0,
                                "mu_noopp": dg["noopp"] * bias, "mu_nomkt": dg["nomkt"] * bias,
                                "mu_noblow": dg["noblow"] * bias, "mu_noscript": dg["noscript"] * bias}
                        for rl in RULES:
                            L = lines[rl]
                            vals["l" + rl] = L
                            vals["p" + rl] = M.line_probs(dist, L)["p_over_settled"]
                            vals["o" + rl] = float(sum(1 for v_ in rv if v_ > L))
                        for col in COLS:
                            cc[col].append(vals[col])
                        n_rows += 1
        st.ingest(g_by[d], tg_by.get(d) or [], pg_by.get(d) or [])
        if verbose and _dt.date.fromisoformat(d).weekday() == 5:
            print(f"  {d}  rows={n_rows:,}  players={len(st.players):,}  t={time.time() - t0:.0f}s", flush=True)
    last = dates[-1] if dates else None
    final, final_info = refit(st, cols, brow, mrows, params, season_of(last) if last else 2026,
                              (_dt.date.fromisoformat(last) + _dt.timedelta(days=1)).isoformat() if last else None,
                              trows, srows)
    return {"cols": cols, "brow": brow, "refits": refits, "final_params": final, "final_info": final_info,
            "seconds": round(time.time() - t0, 1), "dates": [dates[0], dates[-1]] if dates else [],
            "n_market_rows": len(mrows)}


# ── metrics ──────────────────────────────────────────────────────────────────
def _logistic_slope(z, y):
    """(intercept, slope) of logit P(y) = a + b z by Newton; None when degenerate."""
    try:
        import numpy as np
        Z = np.asarray(z, dtype=float)
        Y = np.asarray(y, dtype=float)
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
    ii = np.array(idx, dtype=np.int64)
    g = {k: np.frombuffer(c[k], dtype=float)[ii] for k in COLS}
    y, med, mu, ravg, savg = g["y"], g["med"], g["mu"], g["ravg"], g["savg"]
    out = {"n": int(len(idx))}

    def err(pred):
        e = pred - y
        return float(np.mean(np.abs(e))), float(np.sqrt(np.mean(e * e)))

    out["mae_model"], out["rmse_model"] = err(med)
    out["mae_model_mean"], out["rmse_model_mean"] = err(mu)
    out["mae_recent"], out["rmse_recent"] = err(ravg)
    out["mae_season"], out["rmse_season"] = err(savg)
    out["share_l10_window"] = float(np.mean(g["rn"] >= L10))
    scale = np.where(mu > 0, med / np.maximum(mu, 1e-9), 1.0)
    for nm in ("noopp", "nomkt", "noblow", "noscript"):
        out[f"mae_{nm}"] = err(g[f"mu_{nm}"] * scale)[0]
    out["bias_mean_ratio"] = float(y.sum() / mu.sum()) if mu.sum() > 0 else None
    out["mean_actual"], out["mean_projection"] = float(y.mean()), float(med.mean())
    out["rules"] = {}
    for rl in RULES:
        L, p_raw, over_n = g["l" + rl], g["p" + rl], g["o" + rl]
        rn = g["rn"]
        over = (y > L).astype(float)
        z = np.log(np.clip(p_raw, 1e-6, 1 - 1e-6) / (1 - np.clip(p_raw, 1e-6, 1 - 1e-6)))
        k = np.where(p_raw >= 0.5, g["ko"], g["ku"])                 # the lean side's slope
        p_cal = 1.0 / (1.0 + np.exp(-k * z))
        lean_over = p_raw >= 0.5
        model_hit = (lean_over == (over > 0)).astype(float)
        has = (2 * over_n != rn)
        l10_lean_over = over_n * 2 > rn
        l10_hit = (l10_lean_over == (over > 0)).astype(float)
        r = {"hit_model": float(model_hit.mean()),
             "hit_model_common": float(model_hit[has].mean()) if has.any() else None,
             "hit_l10": float(l10_hit[has].mean()) if has.any() else None,
             "n_l10_lean": int(has.sum()), "over_rate": float(over.mean()),
             "model_over_share": float(lean_over.mean()),
             "l10_over_share": float(l10_lean_over[has].mean()) if has.any() else None,
             "hit_model_when_over": float(model_hit[lean_over].mean()) if lean_over.any() else None,
             "hit_model_when_under": float(model_hit[~lean_over].mean()) if (~lean_over).any() else None,
             "mean_line": float(L.mean())}
        zc = np.log(np.clip(p_cal, 1e-6, 1 - 1e-6) / (1 - np.clip(p_cal, 1e-6, 1 - 1e-6)))
        ls = _logistic_slope(zc, over)
        r["cal_intercept"], r["cal_slope"] = (ls if ls else (None, None))
        # the slope's sampling error (bootstrap over rows): at a few hundred
        # rows it is +-0.2 or more, which the verdict's 0.8-1.25 band must be
        # read against
        rng = np.random.default_rng(BOOT_SEED)
        bs = []
        for _ in range(BOOT_N):
            ii = rng.integers(0, len(zc), len(zc))
            b_ = _logistic_slope(zc[ii], over[ii])
            if b_:
                bs.append(b_[1])
        r["cal_slope_se"] = float(np.std(bs)) if len(bs) >= 20 else None
        lr = _logistic_slope(z, over)
        r["raw_slope"] = lr[1] if lr else None
        r["brier_model"] = float(np.mean((p_cal - over) ** 2))
        r["brier_model_raw"] = float(np.mean((p_raw - over) ** 2))
        r["brier_l10"] = float(np.mean((over_n / rn - over) ** 2))
        p_lean = np.where(lean_over, p_cal, 1.0 - p_cal)
        r["mean_conf"] = float(p_lean.mean())
        bins = []
        for lo in range(50, 100, 5):
            msk = (p_lean * 100 >= lo) & ((p_lean * 100 < lo + 5) if lo < 95 else (p_lean * 100 <= 100))
            if msk.sum() == 0:
                continue
            bins.append({"bin": f"{lo}-{lo + 5}", "n": int(msk.sum()), "pred": float(p_lean[msk].mean()),
                         "hit": float(model_hit[msk].mean())})
        r["bins"] = bins
        out["rules"][rl] = r
    return out


def verdict(mm: dict) -> dict:
    """The 11/03 rule on one market-window: strict (every line rule) and the
    INTERFACE minimum (line rule a)."""
    if not mm or mm.get("n", 0) == 0:
        return {"pass": None, "pass_min": None, "why": "no rows"}
    checks = {"mae": mm["mae_model"] < mm["mae_recent"]}
    for rl in RULES:
        r = mm["rules"][rl]
        checks[f"hit_{rl}"] = (r["hit_model_common"] is not None and r["hit_l10"] is not None
                               and r["hit_model_common"] > r["hit_l10"])
        checks[f"slope_{rl}"] = (r["cal_slope"] is not None and SLOPE_RANGE[0] <= r["cal_slope"] <= SLOPE_RANGE[1])
        checks[f"brier_{rl}"] = r["brier_model"] <= r["brier_l10"]
    ok = all(checks.values())
    ok_min = checks["mae"] and checks["hit_a"] and checks["slope_a"] and checks["brier_a"]
    why = ", ".join(k for k, v in checks.items() if not v)
    return {"pass": ok, "pass_min": ok_min, "checks": checks, "why": ("all" if ok else f"fails {why}"),
            "thin": mm["n"] < MIN_N_DECIDE}


def evaluate(cols: dict) -> dict:
    """{market: {window: metrics + verdict, "overall": ..., "overall_min": ...}}."""
    import numpy as np
    out = {}
    for m, c in cols.items():
        n = len(c["y"])
        res = {}
        if n:
            season = np.frombuffer(c["season"], dtype=float)
            date = np.frombuffer(c["date"], dtype=float)
            pop = np.frombuffer(c["pop"], dtype=float)
            role = np.frombuffer(c["role"], dtype=float)
        for lab, ss, d0, d1 in WINDOWS:
            if n:
                msk = (season == ss) & (pop > 0) & (date >= _dint(d0)) & (date <= _dint(d1))
                idx = list(np.nonzero(msk)[0])
            else:
                idx = []
            mm = market_metrics(c, idx)
            mm["verdict"] = verdict(mm)
            if idx and m in M.GROUP_MARKETS:
                mm["by_role"] = {rn: market_metrics(c, [i for i in idx if role[i] == rc])
                                 for rn, rc in (("QB", 0.0), ("RB", 1.0), ("WR", 2.0))}
            res[lab] = mm
        vs = [res[w]["verdict"] for w in VERDICT_WINDOWS]
        for key, fld in (("overall", "pass"), ("overall_min", "pass_min")):
            if all(v.get(fld) for v in vs):
                ov = "PASS"
            elif any(v.get(fld) is False for v in vs):
                ov = "FAIL"
            else:
                ov = "UNDECIDED"
            if ov == "PASS" and any(v.get("thin") for v in vs):
                ov = "PASS (thin)"
            res[key] = ov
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


def write_report(ev: dict, w: dict, out_dir: str, corp_counts: dict, extra: dict = None) -> str:
    os.makedirs(out_dir, exist_ok=True)
    L = []
    L.append("# NCAAF player-prop model — walk-forward backtest")
    L.append("")
    L.append(f"Model `{M.MODEL_VERSION}` · generated {_dt.datetime.now().strftime('%Y-%m-%d %H:%M')} · "
             f"data {w['dates'][0]} → {w['dates'][1]} (ESPN box scores, FBS v FBS games)")
    L.append("")
    L.append("## Verdict per market")
    L.append("")
    L.append("**Strict** = in the window: MAE below the recent average's · hit rate above the L10 lean's at all three "
             "line rules · calibration slope 0.8–1.25 and Brier no worse than the L10 rate at all three. "
             "**INTERFACE minimum** = the same at line rule (a) only. Overall = the 2025 window AND the held-out "
             "2026 weeks; the 2026 weeks before the hold-out are the second calibration split.")
    L.append("")
    L.append("| market | 2025 (Oct → Jan) | 2026 pre-holdout | 2026 held-out | overall (strict) | overall (INTERFACE min) |")
    L.append("|---|---|---|---|---|---|")

    def vtxt(x):
        v = x.get("verdict") or {}
        if v.get("pass") is None:
            return "no rows"
        s = "PASS" if v["pass"] else ("min-PASS" if v.get("pass_min") else "FAIL")
        if not v["pass"]:
            s += f" ({v['why'].replace('fails ', '')})"
        return s + f" · n={x['n']:,}" + (" thin" if v.get("thin") else "")
    for m in M.MARKETS:
        r = ev[m]
        L.append(f"| {m} | {vtxt(r['2025'])} | {vtxt(r['2026 pre-holdout'])} | {vtxt(r['2026 held-out'])} | "
                 f"**{r['overall']}** | {r['overall_min']} |")
    L.append("")
    for lab, _, d0, d1 in WINDOWS:
        L.append(f"## {lab}" + (" — parameters frozen before it" if lab == "2026 held-out" else ""))
        L.append("")
        L.append("Projection error (the published projection = the median):")
        L.append("")
        L.append("| market | n | MAE model | MAE recent avg | MAE season avg | RMSE model | RMSE recent | "
                 "share with a true L10 window |")
        L.append("|---|---|---|---|---|---|---|---|")
        for m in M.MARKETS:
            x = ev[m][lab]
            if not x.get("n"):
                L.append(f"| {m} | 0 | | | | | | |")
                continue
            L.append(f"| {m} | {x['n']:,} | {_f(x['mae_model'])} | {_f(x['mae_recent'])} | {_f(x['mae_season'])} | "
                     f"{_f(x['rmse_model'])} | {_f(x['rmse_recent'])} | {_pct(x['share_l10_window'])} |")
        L.append("")
        L.append("Hit rate (model on the rows where the L10 has a lean · the L10 lean · model on every row), "
                 "calibration slope, Brier (model · L10 rate), by line rule:")
        L.append("")
        L.append("| market | rule | mean line | hit model | hit L10 lean | hit model (all) | n lean | cal slope ± SE | "
                 "Brier model | Brier L10 |")
        L.append("|---|---|---|---|---|---|---|---|---|---|")
        for m in M.MARKETS:
            x = ev[m][lab]
            if not x.get("n"):
                continue
            for rl in RULES:
                r = x["rules"][rl]
                se = r.get("cal_slope_se")
                L.append(f"| {m} | {rl} | {_f(r['mean_line'], 1)} | {_pct(r['hit_model_common'])} | "
                         f"{_pct(r['hit_l10'])} | {_pct(r['hit_model'])} | {r['n_l10_lean']:,} | "
                         f"{_f(r['cal_slope'], 2)}{'' if se is None else f' ± {se:.2f}'} | "
                         f"{_f(r['brier_model'], 4)} | {_f(r['brier_l10'], 4)} |")
        L.append("")
    L.append("Line rules: (a) " + RULE_LABEL["a"] + " · (b) " + RULE_LABEL["b"] + " · (c) " + RULE_LABEL["c"]
             + "; each floor(x) + 0.5.")
    L.append("")
    L.append("## Lean balance (line rule a)")
    L.append("")
    L.append("| market | window | went over | model leans OVER | its OVER hit | its UNDER hit | L10 leans OVER |")
    L.append("|---|---|---|---|---|---|---|")
    for m in M.MARKETS:
        for lab, *_ in WINDOWS:
            x = ev[m][lab]
            if not x.get("n"):
                continue
            r = x["rules"]["a"]
            L.append(f"| {m} | {lab} | {_pct(r['over_rate'])} | {_pct(r['model_over_share'])} | "
                     f"{_pct(r['hit_model_when_over'])} | {_pct(r['hit_model_when_under'])} | "
                     f"{_pct(r['l10_over_share'])} |")
    L.append("")
    L.append("## Calibration — reliability of the calibrated P(lean), 5-point bins (line rule b)")
    L.append("")
    for lab, *_ in WINDOWS:
        L.append(f"### {lab}")
        L.append("")
        L.append("| market | " + " | ".join(f"{lo}-{lo + 5}" for lo in range(50, 100, 5)) + " |")
        L.append("|---|" + "---|" * 10)
        for m in M.MARKETS:
            x = ev[m][lab]
            bins = {b["bin"]: b for b in ((x.get("rules") or {}).get("b") or {}).get("bins") or []}
            cells = []
            for lo in range(50, 100, 5):
                b = bins.get(f"{lo}-{lo + 5}")
                cells.append("" if not b else f"{100 * b['pred']:.0f}→{100 * b['hit']:.0f} ({b['n']})")
            L.append(f"| {m} | " + " | ".join(cells) + " |")
        L.append("")
    L.append("Cell = mean predicted P(lean) → observed hit rate (rows).")
    L.append("")
    L.append("## What each term is worth (2025 window, MAE with one term switched off)")
    L.append("")
    L.append("| market | model | no opponent factor | no market factor | no blowout share term | no pass-rate script |")
    L.append("|---|---|---|---|---|---|")
    for m in M.MARKETS:
        x = ev[m]["2025"]
        if not x.get("n"):
            continue
        L.append(f"| {m} | {_f(x['mae_model'])} | {_f(x['mae_noopp'])} | {_f(x['mae_nomkt'])} | "
                 f"{_f(x['mae_noblow'])} | {_f(x['mae_noscript'])} |")
    L.append("")
    L.append("Switched-off variants rescale the same median by the mean's change (a diagnostic, not a refit).")
    L.append("")
    rr = [(m, lab, ev[m][lab].get("by_role") or {}) for m in M.GROUP_MARKETS for lab, *_ in WINDOWS]
    if any(br for _, _, br in rr):
        L.append("## By role (the role groups are fitted on their own: quarterbacks' rushing — sacks included — "
                 "and backs' receiving)")
        L.append("")
        L.append("| market | window | role | n | MAE model | MAE recent | hit model (b) | hit L10 (b) | slope (b) |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for m, lab, br in rr:
            for role, x in br.items():
                if not x.get("n"):
                    continue
                r = x["rules"]["b"]
                L.append(f"| {m} | {lab} | {role} | {x['n']:,} | {_f(x['mae_model'])} | {_f(x['mae_recent'])} | "
                         f"{_pct(r['hit_model_common'])} | {_pct(r['hit_l10'])} | {_f(r['cal_slope'])} |")
        L.append("")
    L.append("## The fitted parameters, as the walk-forward refitted them (every 4th refit)")
    L.append("")
    L.append("| refit | script σ · pass-rate mult win big / close / lose close / big | w_pace | w_score | "
             "elasticity ypa / ypc | share blowout fav starter (ds / cs / rs) | k pass_yds / rush_yds / rec_yds |")
    L.append("|---|---|---|---|---|---|---|")
    refs = w["refits"][::4] + [w["final_info"]]
    for info in refs:
        sc, mk, bl, cal = (info.get("script") or {}), (info.get("market") or {}), (info.get("blowout") or {}), \
            (info.get("calibration") or {})
        pr = sc.get("pr") or {}
        el = mk.get("elastic") or {}
        L.append(f"| {info.get('date')} | {sc.get('sigma')} · {pr.get('win_big')} / {pr.get('win_close')} / "
                 f"{pr.get('lose_close')} / {pr.get('lose_big')} | {mk.get('w_pace', '—')} | {mk.get('w_score', '—')} | "
                 f"{el.get('ypa', '—')} / {el.get('ypc', '—')} | "
                 f"{(bl.get('ds') or {}).get('fav_starter')} / {(bl.get('cs') or {}).get('fav_starter')} / "
                 f"{(bl.get('rs') or {}).get('fav_starter')} | {(cal.get('pass_yds') or {}).get('k')} / "
                 f"{(cal.get('rush_yds') or {}).get('k')} / {(cal.get('rec_yds') or {}).get('k')} |")
    L.append("")
    fi = w["final_info"]
    L.append(f"### The final fit (all data through {w['dates'][1]}) — what `params.json` ships")
    L.append("")
    L.append("| market | variance a · μ + b · μ² + c · μ²/n | calibration k (rows) | mean bias (rows) | shape bands |")
    L.append("|---|---|---|---|---|")
    for m in M.MARKETS:
        v = (fi.get("variance") or {}).get(m) or []
        cal = (fi.get("calibration") or {}).get(m) or {}
        bi = (fi.get("bias") or {}).get(m) or {}
        sh = (fi.get("shape") or {}).get(m)
        L.append(f"| {m} | {' / '.join(_f(x, 4) for x in v)} | {cal.get('k')} ({cal.get('n')}) | "
                 f"{bi.get('bias')} ({bi.get('n')}) | {('NB' if not sh else len(sh.get('n') or []))} |")
    L.append("")
    L.append(f"Rate shrinkage K (final): {fi.get('rate_k')}. Script (final): {fi.get('script')}. "
             f"Market (final): {fi.get('market')}.")
    L.append("")
    earlier = []
    for tag, fn in ITERATIONS:
        pth = os.path.join(out_dir, fn)
        if os.path.exists(pth):
            try:
                with open(pth, encoding="utf-8") as fh:
                    earlier.append((tag, json.load(fh).get("evaluation") or {}))
            except Exception:  # noqa: BLE001
                pass
    L.append("## Development log — every change, made on the 2025 window before any 2026 row was scored")
    L.append("")
    for i, (tag, text) in enumerate(DEV_LOG, 1):
        L.append(f"{i}. **{tag}** — {text}")
    L.append("")
    L.append("The 2025 window is therefore in-sample for these design choices (slightly optimistic). Every fitted "
             "parameter was still fitted walk-forward; the 2026 weeks (pre-holdout and held-out) were scored once "
             "the design was fixed, and nothing changed after.")
    L.append("")
    if ITERATION_NOTES:
        L.append("## Full runs")
        L.append("")
        for tag, text in ITERATION_NOTES:
            L.append(f"- **{tag}** — {text}")
        L.append("")
        if earlier:
            L.append("| market | " + " | ".join(f"{tag} overall (strict · min)" for tag, _ in earlier)
                     + " | this run (strict · min) |")
            L.append("|---|" + "---|" * (len(earlier) + 1))
            for m in M.MARKETS:
                cells = [f"{(e.get(m) or {}).get('overall')} · {(e.get(m) or {}).get('overall_min')}"
                         for _, e in earlier]
                L.append(f"| {m} | " + " | ".join(cells) + f" | **{ev[m]['overall']}** · {ev[m]['overall_min']} |")
            L.append("")
    L.append("## Definitions and caveats")
    L.append("")
    for line in (extra or {}).get("caveats") or []:
        L.append(f"- {line}")
    L.append(f"- Store: {corp_counts}.")
    L.append("")
    path = os.path.join(out_dir, "report.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    return path


CAVEATS = [
    "FBS v FBS games only: games against FCS opponents are in no sample, rating, team volume or row.",
    "Evaluated player-games: he appeared in the game's box (any category; absent = a void, like a DNP), with ≥4 "
    "prior FBS games this season and the market's volume floor per game over them: ≥10 pass attempts (pass_yds, "
    "pass_att, pass_cmp, pass_tds, pass_rush_yds), ≥5 carries (rush_yds, rush_att; rush_rec_yds for "
    "non-quarterbacks), ≥2 receptions (rec_yds, receptions). Windows: 2025 from 2025-10-01 (September is logged "
    "for the fits only); 2026 pre-holdout to 2026-10-24; 2026 held-out from 2026-10-25.",
    "THE INVISIBLE ZERO flatters every receiving number here: ESPN's box lists a receiver only when he caught "
    "something (or did something else), so a game he played and caught nothing is neither in his sample nor an "
    "evaluation row. Model and baselines are scored on the same rows, so the comparison is fair; the absolute "
    "hit rates and the OVER side are flattered for a book line, which settles that game at 0.",
    "Baselines read the same FBS games: the recent average = the last 10 games (this season and last) when he "
    "has ten, else the last 5 (4 at four games) — college players seldom have ten; the share of rows with a "
    "true L10 window is in each table. Season average = this season to date.",
    "Proxy lines = floor(x) + 0.5 at three rules (no pushes). No real captured college lines exist in this "
    "worktree (book_line_moves is in the production database): the INTERFACE 2b comparison is still owed.",
    "Projection = the median of the projected distribution (the fair line); MAE favours a median, RMSE a mean — "
    "the model's mean is in metrics.json (mae_model_mean, rmse_model_mean).",
    "Walk-forward: every fitted parameter was refitted on the first game date of each week on rows before it; "
    "the held-out weeks used the parameters fitted before them, frozen.",
    "Calibration slope = the logistic slope of the outcome (over) on logit(calibrated P(over)); 1 is perfect, "
    "below 1 over-confident. The calibration map was fitted on the evaluated rows at all three line rules "
    "pooled (a row whose lines coincide counts once). Brier compares calibrated P(over) with the L10 over-rate.",
    "Lines: 2026 games carry ESPN's DraftKings line (pickcenter); 2025 games' pickcenter is empty, so their line "
    "is the core API's pre-game ESPN BET line (the in-game 'Live Odds' provider is never read).",
    "Out of scope: quarterback injuries and depth changes (books post only active players; a promoted backup is "
    "priced on his backup share until his starts enter the sample).",
    "Calibration slopes carry a bootstrap standard error (100 resamples of the window's rows). At a few hundred "
    "rows — the quarterback markets in the held-out weeks have 448 — it is ±0.2-0.3, so the 0.8-1.25 band is "
    "decided by sampling noise as much as by the model there; the 2026 pre-holdout split runs under-confident "
    "(slopes > 1) where the held-out weeks run over-confident, and slopes by games-played bucket show no "
    "consistent pattern to model.",
    "FBS membership is per game, from the conference ids ESPN's board carries that season. Two programs ESPN "
    "listed on the 2025 FBS board under FCS conference ids (12-13 games each) are treated as FCS that season.",
    "Confidence is calibrated with one slope per lean side (model.calibration_k); the lean and the projection "
    "never move. The own-history blend and the recent-form blends are fitted walk-forward like every other "
    "parameter (see the development log).",
]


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
        passed_min = [m for m in M.MARKETS if ev[m]["overall_min"].startswith("PASS")]
        final = w["final_params"]
        final["markets_passed"] = passed
        final["model_version"] = M.MODEL_VERSION
        out = {"evaluation": ev, "refits": w["refits"], "final_fit": w["final_info"], "final_params": final,
               "passed": passed, "passed_interface_min": passed_min, "seconds": round(time.time() - t0, 1),
               "dates": w["dates"], "store": counts,
               "population": {"min_games": M.MIN_GAMES, "volume_floor": M.VOLUME_FLOOR,
                              "windows": WINDOWS, "heldout_from": HELDOUT_FROM}}
        if report and not until:
            os.makedirs(out_dir, exist_ok=True)
            slim = json.loads(json.dumps(out, default=str))
            slim["final_params"] = {k: v for k, v in final.items() if k != "shape"}
            with open(os.path.join(out_dir, "metrics.json"), "w", encoding="utf-8") as fh:
                json.dump(slim, fh, indent=1, default=str)
            out["report"] = write_report(ev, w, out_dir, counts, {"caveats": CAVEATS})
        if write_params:
            with open(M.PARAMS_FILE, "w", encoding="utf-8") as fh:
                json.dump(final, fh, indent=1, default=str)
            out["params_written"] = M.PARAMS_FILE
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("ncaaf backtest failed: %s", exc)
        return {"error": str(exc)[:300]}


def summary_lines(out: dict) -> list:
    L = []
    for m, r in (out.get("evaluation") or {}).items():
        for lab, *_ in WINDOWS:
            x = r.get(lab) or {}
            if not x.get("n"):
                L.append(f"{m:13s} {lab}: no rows")
                continue
            ra, rb, rc = x["rules"]["a"], x["rules"]["b"], x["rules"]["c"]
            L.append(f"{m:13s} {lab:17s} n={x['n']:5d} MAE {x['mae_model']:.3f} vs rec {x['mae_recent']:.3f} "
                     f"seas {x['mae_season']:.3f} | hit a {_pct(ra['hit_model_common'])}/{_pct(ra['hit_l10'])} "
                     f"b {_pct(rb['hit_model_common'])}/{_pct(rb['hit_l10'])} "
                     f"c {_pct(rc['hit_model_common'])}/{_pct(rc['hit_l10'])} | slope {_f(ra['cal_slope'], 2)}/"
                     f"{_f(rb['cal_slope'], 2)}/{_f(rc['cal_slope'], 2)} raw {_f(rb['raw_slope'], 2)} | "
                     f"Brier b {rb['brier_model']:.4f}/{rb['brier_l10']:.4f} | bias {_f(x['bias_mean_ratio'])} | "
                     f"over a {_pct(ra['over_rate'])} lean {_pct(ra['model_over_share'])} | "
                     f"noOpp {x['mae_noopp']:.3f} noMkt {x['mae_nomkt']:.3f} noBlow {x['mae_noblow']:.3f} "
                     f"noScr {x['mae_noscript']:.3f} | {x['verdict']['why']}")
        L.append(f"{m:13s} OVERALL {r.get('overall')} (INTERFACE min {r.get('overall_min')})")
    return L


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="NCAAF walk-forward backtest (INTERFACE.md).")
    ap.add_argument("--db", default=None)
    ap.add_argument("--until", default=None, help="stop after this Eastern date (development run, no report)")
    ap.add_argument("--out", default=OUT_DIR)
    ap.add_argument("--write-params", action="store_true", help="install the final fit as ncaaf/params.json")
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
    print(json.dumps({"passed": out["passed"], "passed_interface_min": out["passed_interface_min"],
                      "seconds": out["seconds"], "report": out.get("report"),
                      "params_written": out.get("params_written")}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
