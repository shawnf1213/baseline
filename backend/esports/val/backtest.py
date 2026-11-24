"""
Valorant walk-forward backtest (docs/models/INTERFACE.md; the CS2 and Dota 2
harnesses, with their lessons applied).

THE QUESTION (the 11/03 rule for a new sport): is the model better than what
members saw on Valorant before it — the L10 lean and the L10 average — on hit
rate AND projection error, with calibration no worse? Only then is it shown.

WALK-FORWARD, NO LOOK-AHEAD.
  - Every evaluated match is cut at its FIRST MAP'S START (the earlier of the
    listed start and the first map's begin_at — CS2's leak: map rows stamped
    before the listed start entered the history), and the match's own rows
    are excluded from every history besides.
  - Each player's level, role mix and map factors come from his rows strictly
    before the cut (LOOKBACK_DAYS); strength from a map Elo replayed up to the
    cut (never a ranking); map pools from each team's maps before the cut.
  - Every population constant — the role kill rates, the Elo temperature tau,
    the series-strength sd (best-of-three sweeps), the map-closeness sd
    (scorelines), the NB dispersion and the shared frailty (residuals of
    matches already scored) — is refitted every REFIT_DAYS on data before the
    refit date only.

THREE PROXY LINES (the L10-average line flatters a model that regresses to a
longer mean; a book's line knows the long run):
  l10    floor(L10 average) + 0.5          (the INTERFACE rule)
  blend  floor((L10 avg + season avg) / 2) + 0.5
  szn    floor(season avg) + 0.5           (season = the 180 days before)
The L10 lean is scored at the same lines on the same rows; L10 ties are no
lean; always-UNDER / always-OVER at the same lines are reported beside it.

CALIBRATION. P(lean) is recalibrated (logistic on its logit) walk-forward:
each week's rows use a map fitted on rows that settled before that week, over
a trailing window chosen on the development period only (28 / 56 days /
everything before), then frozen.

PERIODS.
  dev      EVAL_FROM -> SPLIT2_FROM   every structural choice was made here
  split2   SPLIT2_FROM -> HOLDOUT_FROM the earlier out-of-sample split
  holdout  HOLDOUT_FROM -> end         the held-out last four weeks

Usage:
    cd backend
    py -3 -m esports.val.backtest --db esports/val/_data/val.sqlite --out ../analysis/val_backtest
"""
from __future__ import annotations

import argparse
import bisect
import datetime as _dt
import json
import math
import os
import sqlite3
import statistics
import time
from collections import defaultdict

from . import model, stats

MARKETS = ("kills_m12", "kills_m1")
RULES = ("l10", "blend", "szn")
EVAL_TIERS = ("s", "a", "b", "c")
EVAL_FROM = "2026-02-02"
SPLIT2_FROM = "2026-09-28"
HOLDOUT_FROM = "2026-10-27"
MIN_PRIOR_MAPS = 10
MIN_PRIOR_MATCHES = 5
REFIT_DAYS = 14
SZN_DAYS = 180
LOOKBACK_DAYS = 365
FIT_DAYS = 180
POOL_DAYS = 90
ACTIVE_POOL_DAYS = 60
CAL_MIN_ROWS = 150
WARM_DAYS = 120

DEFAULT_OPTS = {"gamma": stats.OPP_GAMMA, "use_maps": stats.USE_MAP_FACTOR, "use_sigma_series": True,
                "use_sigma_map": True,
                "use_frailty": True, "use_tau": True, "use_bias": False, "half_life": stats.HALF_LIFE,
                "k_level": stats.K_LEVEL, "k_map": stats.K_MAP, "k_split": None, "elo_k": stats.ELO_K,
                "elo_k_new": stats.ELO_K_NEW}


# ── data ─────────────────────────────────────────────────────────────────────
def load(db: str) -> dict:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row

    def q(sql):
        return [dict(r) for r in con.execute(sql)]
    out = {"pm": q("select * from val_player_maps"), "maps": q("select * from val_maps"),
           "matches": q("select * from val_matches"), "teams": q("select * from val_teams")}
    con.close()
    return out


def half(x: float) -> float:
    return math.floor(x) + 0.5


def proxy_line(l10avg: float, szn: float, rule: str) -> float:
    if rule == "szn":
        return half(szn)
    if rule == "blend":
        return half(0.5 * (l10avg + szn))
    return half(l10avg)


def _iso_shift(iso: str, days: float) -> str:
    d = _dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return (d + _dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_iso(s: str) -> str:
    """bo3's '2026-11-24T14:38:23.000+00:00' -> '2026-11-24T14:38:23Z' (one
    sortable form for every comparison)."""
    if not s:
        return s
    try:
        d = _dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return s


class Prepared:
    """Everything the walk reads, indexed once."""

    def __init__(self, data: dict, elo_k: float = stats.ELO_K, elo_k_new: float = stats.ELO_K_NEW):
        self.matches = {}
        for m in data["matches"]:
            m = dict(m)
            m["start"] = _norm_iso(m.get("start"))
            self.matches[m["id"]] = m
        maps = []
        for g in data["maps"]:
            g = dict(g)
            g["begin_at"] = _norm_iso(g.get("begin_at")) or (self.matches.get(g.get("match_id")) or {}).get("start")
            if g.get("begin_at"):
                maps.append(g)
        maps.sort(key=lambda g: (g["begin_at"], g.get("id") or 0))
        self.maps = maps
        self.maps_t = [g["begin_at"] for g in maps]
        self.elo = stats.EloBook(k=elo_k, k_new=elo_k_new).feed(maps)
        first_map = {}
        for g in maps:
            mid = g.get("match_id")
            if mid is not None and (mid not in first_map or g["begin_at"] < first_map[mid]):
                first_map[mid] = g["begin_at"]
        pm = []
        for r in data["pm"]:
            r = dict(r)
            r["date"] = _norm_iso(r.get("date"))
            if r.get("date") and r.get("player_id") is not None and stats.usable(r):
                pm.append(r)
        pm.sort(key=lambda r: (r["date"], r.get("game_id") or 0))
        self.pm = pm
        self.pm_t = [r["date"] for r in pm]
        self.by_player = defaultdict(list)
        for r in pm:
            self.by_player[r["player_id"]].append(r)
        self.by_player_t = {p: [r["date"] for r in rows] for p, rows in self.by_player.items()}
        self.by_match = defaultdict(list)
        for r in pm:
            self.by_match[r["match_id"]].append(r)
        # the cut: the earlier of the listed start and the first map / row
        self.t0 = {}
        for mid, m in self.matches.items():
            cands = [x for x in (m.get("start"), first_map.get(mid)) if x]
            cands += [r["date"] for r in self.by_match.get(mid, [])]
            if cands:
                self.t0[mid] = min(cands)
        # each team's maps in time order (map pools)
        self.team_maps = defaultdict(list)
        for g in maps:
            for t in (g.get("team1_id"), g.get("team2_id")):
                if t:
                    self.team_maps[t].append((g["begin_at"], g.get("map")))
        self.team_maps_t = {t: [x[0] for x in v] for t, v in self.team_maps.items()}
        self.teams = {t["id"]: t for t in data.get("teams") or []}

    def prior(self, pid, cut: str, mid, lookback_days: float = LOOKBACK_DAYS) -> list:
        """His rows strictly before the cut, own match excluded, newest first."""
        ts = self.by_player_t.get(pid) or []
        hi = bisect.bisect_left(ts, cut)
        lo = bisect.bisect_left(ts, _iso_shift(cut, -lookback_days))
        rows = [r for r in self.by_player[pid][lo:hi] if r.get("match_id") != mid]
        rows.reverse()
        return rows

    def pm_window(self, lo: str, hi: str) -> list:
        return self.pm[bisect.bisect_left(self.pm_t, lo):bisect.bisect_left(self.pm_t, hi)]

    def maps_window(self, lo: str, hi: str) -> list:
        return self.maps[bisect.bisect_left(self.maps_t, lo):bisect.bisect_left(self.maps_t, hi)]

    def team_pool(self, team, cut: str, pool: list, days: float = POOL_DAYS):
        ts = self.team_maps_t.get(team) or []
        hi = bisect.bisect_left(ts, cut)
        lo = bisect.bisect_left(ts, _iso_shift(cut, -days))
        rows = [{"map": m} for _, m in self.team_maps[team][lo:hi]]
        return stats.team_map_pool(rows, pool) if rows else None


def sweep_pairs(P: Prepared, lo: str, hi: str, tau: float) -> list:
    """(p_map of team1, swept) for complete best-of-threes started in [lo, hi)."""
    out = []
    for mid, m in P.matches.items():
        t0 = P.t0.get(mid)
        if not t0 or not (lo <= t0 < hi) or m.get("bo_type") != 3:
            continue
        s1, s2 = m.get("team1_score"), m.get("team2_score")
        if s1 is None or s2 is None or max(s1, s2) != 2 or not m.get("team1_id") or not m.get("team2_id"):
            continue
        p = stats.p_map_elo(P.elo.at(m["team1_id"], t0), P.elo.at(m["team2_id"], t0), tau)
        out.append((p, (s1 + s2) == 2))
    return out


def scoreline_rows(P: Prepared, lo: str, hi: str, tau: float, cap: int = 2500) -> list:
    """(p_map of team1, team1 rounds, team2 rounds) for finished maps in [lo, hi)."""
    out = []
    for g in P.maps_window(lo, hi):
        a, b = g.get("team1_id"), g.get("team2_id")
        if not a or not b or g.get("team1_rounds") is None or g.get("team2_rounds") is None:
            continue
        p = stats.p_map_elo(P.elo.at(a, g["begin_at"]), P.elo.at(b, g["begin_at"]), tau)
        out.append((p, g["team1_rounds"], g["team2_rounds"]))
    if len(out) > cap:                       # evenly thinned, newest kept
        step = len(out) / cap
        out = [out[int(len(out) - 1 - i * step)] for i in range(cap)]
    return out


SETTLE_DAYS = 0.25            # a refit reads only what had finished: data stamped 6 h before it


def refit(P: Prepared, at: str, resid: list, opts: dict) -> dict:
    lo = _iso_shift(at, -FIT_DAYS)
    hi = _iso_shift(at, -SETTLE_DAYS)        # a match / map that began later may not have finished
    tau = stats.fit_tau(P.elo, lo, hi) if opts.get("use_tau", True) else 1.0
    ss = stats.fit_sweep_sigma(sweep_pairs(P, lo, hi, tau)) if opts.get("use_sigma_series", True) else 0.0
    sm = stats.fit_sigma_map(scoreline_rows(P, lo, hi, tau), ss, loglik=model.scoreline_loglik) \
        if opts.get("use_sigma_map", True) else 0.0
    rates = stats.role_rates(P.pm_window(lo, hi))
    rr = [(k, y, mu) for (k, y, mu, d) in resid if lo <= d < hi]
    # the population mean correction: kills over the model's mean given the
    # real scorelines, on players already scored (before the refit only)
    sy, sm_ = sum(y for _, y, _ in rr), sum(mu for _, _, mu in rr)
    bias = (sy / sm_) if (opts.get("use_bias") and len(rr) >= 1000 and sm_ > 0) else 1.0
    if bias != 1.0:
        rr = [(k, y, mu * bias) for k, y, mu in rr]
    fd = stats.fit_dispersion(rr)
    d = fd.get("d") or stats.DEFAULT_DISPERSION
    s2 = fd.get("s2")
    if s2 is None:
        s2 = stats.DEFAULT_FRAILTY
    if not opts.get("use_frailty", True):
        s2, d = 0.0, (fd.get("d_nofrailty") or d)
    return {"at": at, "tau": round(tau, 4), "sigma_series": ss, "sigma_map": sm, "rates": rates,
            "dispersion": d, "frailty": s2, "disp_fit": fd, "bias": round(bias, 4)}


# ── the walk ─────────────────────────────────────────────────────────────────
def walk(P: Prepared, opts: dict = None, start: str = EVAL_FROM, end: str = None, log_every: int = 250,
         rules=RULES) -> dict:
    opts = {**DEFAULT_OPTS, **(opts or {})}
    order = sorted((mid for mid in P.t0 if P.by_match.get(mid)), key=lambda mid: P.t0[mid])

    def eligible(mid):
        m = P.matches.get(mid) or {}
        return (m.get("tier") or "") in EVAL_TIERS

    warm = [mid for mid in order if _iso_shift(start, -WARM_DAYS) <= P.t0[mid] < start and eligible(mid)]
    todo = [mid for mid in order if P.t0[mid] >= start and (end is None or P.t0[mid] < end) and eligible(mid)]
    resid, rows_out, fits = [], [], []
    cur, next_refit = None, None
    t_start = time.time()
    for phase, mids in (("warm", warm), ("eval", todo)):
        for i, mid in enumerate(mids):
            t0 = P.t0[mid]
            if cur is None or t0 >= next_refit:
                anchor = t0[:10] + "T00:00:00Z"
                cur = refit(P, anchor, resid, opts)
                next_refit = _iso_shift(anchor, REFIT_DAYS)
                if phase == "eval":
                    fits.append({k: v for k, v in cur.items()})
            _score_match(P, mid, cur, opts, resid, rows_out if phase == "eval" else None, rules)
            if log_every and phase == "eval" and i % log_every == 0:
                print(f"  match {i}/{len(mids)} {t0[:10]} rows={len(rows_out)} {time.time() - t_start:.0f}s",
                      flush=True)
    return {"rows": rows_out, "fits": fits, "opts": opts}


def _score_match(P: Prepared, mid, fit: dict, opts: dict, resid: list, out, rules):
    t0 = P.t0[mid]
    m = P.matches.get(mid) or {}
    rows_m = P.by_match.get(mid) or []
    by_pl = defaultdict(dict)
    for r in rows_m:
        by_pl[r["player_id"]][r.get("number")] = r
    pool = None
    pools = {}
    gamma = opts.get("gamma") or 0.0
    rates = fit["rates"]
    for pid, gs in by_pl.items():
        if 1 not in gs:
            continue
        r1 = gs[1]
        team, opp = r1.get("team_id"), r1.get("opponent_id")
        if not team or not opp:
            continue
        prior = P.prior(pid, t0, mid)
        if len(prior) < MIN_PRIOR_MAPS:
            continue
        prof = stats.profile(prior, rates, P.elo if gamma else None, gamma, opts["half_life"], opts["k_level"],
                             opts["k_map"], opts.get("k_split"))
        r_t, r_o = P.elo.at(team, t0), P.elo.at(opp, t0)
        p = stats.p_map_elo(r_t, r_o, fit["tau"])
        factor = stats.opponent_factor_elo(r_o, stats.ELO_BASE, gamma) if gamma else 1.0
        mapf = 1.0
        if opts.get("use_maps", True):
            if pool is None:
                pool = stats.active_pool(P.maps_window(_iso_shift(t0, -ACTIVE_POOL_DAYS), t0))
            for t in (team, opp):
                if t not in pools:
                    pools[t] = P.team_pool(t, t0, pool)
            probs = stats.likely_maps(pools[team], pools[opp], pool) if (pools[team] and pools[opp]) else None
            mapf = stats.expected_map_factor(prof["map_factors"], probs)
        w, l = stats.mix_rates(prof["role_mix"], rates)
        A = prof["level_w"] * factor * mapf * w
        B = prof["level_l"] * factor * mapf * l
        # residuals given the real scorelines, before any mean correction
        # (dispersion / frailty / bias for later fits)
        for num, r in gs.items():
            mu = A * r["team_rounds"] + B * r["opp_rounds"]
            resid.append(((mid, pid), r["kills"], mu, t0))
        if out is None:
            continue
        A, B = A * fit.get("bias", 1.0), B * fit.get("bias", 1.0)
        pmfs = model.kill_pmfs(A, B, p_map=p, sigma_series=fit["sigma_series"], sigma_map=fit["sigma_map"],
                               dispersion=fit["dispersion"], frailty=fit["frailty"])
        bo = int(m.get("bo_type") or 1)
        for market in MARKETS:
            stat, nums = stats.MARKET_STAT[market]
            if len(nums) > 1 and bo < 2:
                continue
            if not all(n in gs for n in nums):
                continue
            actual = sum(gs[n]["kills"] for n in nums)
            vals_all = stats.match_values(prior, market)
            if len(vals_all) < MIN_PRIOR_MATCHES:
                continue
            l10 = [v["value"] for v in vals_all[:10]]
            lo_szn = _iso_shift(t0, -SZN_DAYS)
            szn_vals = [v["value"] for v in vals_all if (v["date"] or "") >= lo_szn] or l10
            l10avg, szn = statistics.fmean(l10), statistics.fmean(szn_vals)
            pmf = pmfs["m12"] if market == "kills_m12" else pmfs["m1"]
            mu_known = sum(A * gs[n]["team_rounds"] + B * gs[n]["opp_rounds"] for n in nums)
            gap = (_dt.datetime.fromisoformat(t0.replace("Z", "+00:00"))
                   - _dt.datetime.fromisoformat(prior[0]["date"].replace("Z", "+00:00"))).total_seconds() / 86400
            base = {"match_id": mid, "start": t0, "tier": m.get("tier"), "bo": bo, "player_id": pid,
                    "market": market, "actual": actual, "l10avg": round(l10avg, 3), "szn": round(szn, 3),
                    "role": prof["role"], "level": round(prof["level"], 4), "p_map": round(p, 4),
                    "factor": round(factor, 4), "mapf": round(mapf, 4), "n_prior": len(prior),
                    "gap_days": round(gap, 1),
                    "mu_known": round(mu_known, 3),
                    "rounds": sum(gs[n]["team_rounds"] + gs[n]["opp_rounds"] for n in nums),
                    "won_maps": sum(1 for n in nums if gs[n].get("won"))}
            seen = {}
            for rule in rules:
                line = proxy_line(l10avg, szn, rule)
                if line not in seen:
                    seen[line] = model.price(pmf, market, line, calib={})
                pr = seen[line]
                out.append({**base, "rule": rule, "line": line, "proj": pr["projection"], "mean": pr["mean"],
                            "p_over": pr["p_over_settled"], "lean": pr["lean"], "p_lean": pr["p_lean"],
                            "l10_over": sum(1 for v in l10 if v > line), "l10_under": sum(1 for v in l10 if v < line),
                            "l10_n": len(l10)})


# ── metrics ──────────────────────────────────────────────────────────────────
def _logit(p):
    p = min(0.999, max(0.001, p))
    return math.log(p / (1 - p))


def _hit(r) -> bool:
    return (r["actual"] > r["line"]) == (r["lean"] == "OVER")


def fit_logistic(xs, ys) -> dict:
    a, b = 0.0, 1.0
    for _ in range(50):
        ga = gb = haa = hab = hbb = 0.0
        for x, y in zip(xs, ys):
            p = 1 / (1 + math.exp(-(a + b * x)))
            w = p * (1 - p)
            ga += y - p
            gb += (y - p) * x
            haa += w
            hab += w * x
            hbb += w * x * x
        det = haa * hbb - hab * hab
        if det <= 1e-12:
            break
        da = (hbb * ga - hab * gb) / det
        db = (haa * gb - hab * ga) / det
        a, b = a + da, b + db
        if abs(da) + abs(db) < 1e-8:
            break
    return {"a": round(a, 4), "b": round(b, 4), "n": len(xs)}


def fit_calibration(rows) -> dict:
    return fit_logistic([_logit(r["p_lean"]) for r in rows], [1.0 if _hit(r) else 0.0 for r in rows])


def calibrate_walk(rows, window_days=28) -> list:
    """Each week's rows get the map fitted on rows that settled before the week
    (within `window_days`, or all earlier rows when None); weeks with fewer
    than CAL_MIN_ROWS earlier rows stay uncalibrated."""
    if not rows:
        return []
    rows = sorted(rows, key=lambda r: r["start"])
    weeks = defaultdict(list)
    for r in rows:
        d = _dt.date.fromisoformat(r["start"][:10])
        weeks[(d - _dt.timedelta(days=d.weekday())).isoformat()].append(r)
    starts = [r["start"] for r in rows]
    out = []
    for wk in sorted(weeks):
        wk_iso = wk + "T00:00:00Z"
        hi = bisect.bisect_left(starts, _iso_shift(wk_iso, -SETTLE_DAYS))     # settled before the week
        lo = 0 if window_days is None else bisect.bisect_left(starts, _iso_shift(wk_iso, -window_days))
        fit_rows = rows[lo:hi]
        cal = fit_calibration(fit_rows) if len(fit_rows) >= CAL_MIN_ROWS else None
        for r in weeks[wk]:
            pl = model.calibrated(r["p_lean"], cal) if cal else r["p_lean"]
            out.append(dict(r, p_lean_raw=r["p_lean"], p_lean=pl, p_over=pl if r["lean"] == "OVER" else 1.0 - pl,
                            cal_a=(cal or {}).get("a"), cal_b=(cal or {}).get("b")))
    return out


def logloss(rows) -> float:
    s = 0.0
    for r in rows:
        p = min(0.999, max(0.001, r["p_lean"]))
        s -= math.log(p) if _hit(r) else math.log(1 - p)
    return s / len(rows) if rows else None


def summarize(rows) -> dict:
    n = len(rows)
    if not n:
        return {"n": 0}
    mae = statistics.fmean(abs(r["proj"] - r["actual"]) for r in rows)
    mae_mean = statistics.fmean(abs(r["mean"] - r["actual"]) for r in rows)
    rmse = math.sqrt(statistics.fmean((r["proj"] - r["actual"]) ** 2 for r in rows))
    mae_l10 = statistics.fmean(abs(r["l10avg"] - r["actual"]) for r in rows)
    rmse_l10 = math.sqrt(statistics.fmean((r["l10avg"] - r["actual"]) ** 2 for r in rows))
    mae_szn = statistics.fmean(abs(r["szn"] - r["actual"]) for r in rows)
    hits = sum(1 for r in rows if _hit(r))
    l10_rows = [r for r in rows if r["l10_over"] != r["l10_under"]]
    l10_hits = sum(1 for r in l10_rows if (r["actual"] > r["line"]) == (r["l10_over"] > r["l10_under"]))
    same_hits = sum(1 for r in l10_rows if _hit(r))
    over = [1.0 if r["actual"] > r["line"] else 0.0 for r in rows]
    br_m = statistics.fmean((r["p_over"] - o) ** 2 for r, o in zip(rows, over))
    br_l = statistics.fmean((((r["l10_over"] + 0.5) / (r["l10_n"] + 1)) - o) ** 2 for r, o in zip(rows, over))
    slope = fit_calibration(rows)
    slope_over = fit_logistic([_logit(r["p_over"]) for r in rows], over)
    over_rate = sum(over) / n
    out = {"n": n, "mae": round(mae, 3), "mae_mean": round(mae_mean, 3), "rmse": round(rmse, 3),
           "mae_l10": round(mae_l10, 3), "rmse_l10": round(rmse_l10, 3), "mae_szn": round(mae_szn, 3),
           "hit": round(hits / n, 4),
           "hit_same": round(same_hits / len(l10_rows), 4) if l10_rows else None,
           "l10_hit": round(l10_hits / len(l10_rows), 4) if l10_rows else None, "l10_n": len(l10_rows),
           "brier": round(br_m, 4), "brier_l10": round(br_l, 4),
           "cal_slope": slope["b"], "cal_int": slope["a"], "cal_slope_over": slope_over["b"],
           "over_rate": round(over_rate, 4), "always_under": round(1 - over_rate, 4),
           "always_over": round(over_rate, 4),
           "model_over_share": round(sum(1 for r in rows if r["lean"] == "OVER") / n, 4),
           "mean_actual": round(statistics.fmean(r["actual"] for r in rows), 3),
           "mean_proj_mean": round(statistics.fmean(r["mean"] for r in rows), 3),
           "logloss": round(logloss(rows), 4)}
    bins = defaultdict(lambda: [0, 0, 0.0])
    for r in rows:
        b = min(95, int(r["p_lean"] * 100) // 5 * 5)
        bins[b][0] += 1
        bins[b][1] += 1 if _hit(r) else 0
        bins[b][2] += r["p_lean"]
    out["reliability"] = {f"{b}-{b + 5}": {"n": c[0], "stated": round(c[2] / c[0], 3), "hit": round(c[1] / c[0], 3)}
                          for b, c in sorted(bins.items())}
    crit = {"mae": mae < mae_l10, "hit": bool(l10_rows) and same_hits / len(l10_rows) > l10_hits / len(l10_rows),
            "slope": 0.8 <= slope["b"] <= 1.25, "brier": br_m <= br_l}
    out["criteria"] = crit
    out["pass"] = all(crit.values())
    return out


def period(rows, lo=None, hi=None):
    return [r for r in rows if (lo is None or r["start"] >= lo) and (hi is None or r["start"] < hi)]


def report(rows, cal_window, holdout_from: str = HOLDOUT_FROM, split2_from: str = SPLIT2_FROM) -> dict:
    res = {"markets": {}}
    for mk in MARKETS:
        res["markets"][mk] = {}
        for rule in RULES:
            rr = [r for r in rows if r["market"] == mk and r["rule"] == rule]
            cal = calibrate_walk(rr, cal_window)
            ent = {"all": summarize(cal), "dev": summarize(period(cal, None, split2_from)),
                   "split2": summarize(period(cal, split2_from, holdout_from)),
                   "holdout": summarize(period(cal, holdout_from, None)),
                   "all_raw": summarize(rr), "holdout_raw": summarize(period(rr, holdout_from, None))}
            ent["verdict"] = bool(ent["all"].get("pass") and ent["holdout"].get("pass")
                                  and ent["split2"].get("pass"))
            res["markets"][mk][rule] = ent
    return res


def choose_cal_window(rows, split2_from: str = SPLIT2_FROM, candidates=(28, 56, None)) -> dict:
    """On the development period only: the trailing window whose walk-forward
    calibration gives the lowest log-loss at the L10 rule, summed over markets
    (scored on the same weeks for every window: after the first 63 days)."""
    out = {}
    for w in candidates:
        tot = 0.0
        per = {}
        for mk in MARKETS:
            rr = [r for r in rows if r["market"] == mk and r["rule"] == "l10" and r["start"] < split2_from]
            if not rr:
                continue
            cal = calibrate_walk(rr, w)
            first = min(r["start"] for r in rr)
            scored = [r for r in cal if r["start"] >= _iso_shift(first[:10] + "T00:00:00Z", 63)]
            ll = logloss(scored)
            per[mk] = round(ll, 5) if ll is not None else None
            tot += ll or 0.0
        out["all" if w is None else str(w)] = {"total": round(tot, 5), "per_market": per}
    best = min(out.items(), key=lambda kv: kv[1]["total"])[0]
    return {"scores": out, "chosen": best}


def final_calibration(rows, rule: str, days, end: str = None) -> dict:
    out = {}
    for mk in MARKETS:
        rr = [r for r in rows if r["market"] == mk and r["rule"] == rule]
        if not rr:
            continue
        last = end or max(r["start"] for r in rr)
        lo = _iso_shift(last, -days) if days else ""
        fit = [r for r in rr if r["start"] >= lo]
        if len(fit) >= CAL_MIN_ROWS:
            out[mk] = fit_calibration(fit)
    return out


# ── sanity reads printed into the report ─────────────────────────────────────
def elo_logloss(P: Prepared, lo: str, hi: str, tau: float = 1.0) -> dict:
    ll, n, br = 0.0, 0, 0.0
    for t, a, b, ea, sa in P.elo.log:
        if lo <= t < hi and P.elo.maps_before(a, t) >= 5 and P.elo.maps_before(b, t) >= 5:
            x = _logit(ea) * tau
            p = min(0.999, max(0.001, 1 / (1 + math.exp(-x))))
            ll -= math.log(p) if sa else math.log(1 - p)
            br += (p - sa) ** 2
            n += 1
    return {"n": n, "logloss": round(ll / n, 5) if n else None, "brier": round(br / n, 5) if n else None}


def scoreline_check(P: Prepared, lo: str, hi: str, fits: list) -> dict:
    """Observed vs modelled map scorelines over [lo, hi) at each map's Elo
    chance and the fit in force: overtime share, mean rounds, share of maps
    won by 8+ rounds — whether the closeness draw is earning its place."""
    obs = {"n": 0, "ot": 0, "rounds": 0.0, "stomp": 0}
    pred = {"ot": 0.0, "rounds": 0.0, "stomp": 0.0}
    pred0 = {"ot": 0.0, "rounds": 0.0, "stomp": 0.0}
    fits = sorted(fits, key=lambda f: f["at"])
    ats = [f["at"] for f in fits]
    for g in P.maps_window(lo, hi):
        a, b = g.get("team1_id"), g.get("team2_id")
        if not a or not b or g.get("team1_rounds") is None or g.get("team2_rounds") is None:
            continue
        i = bisect.bisect_right(ats, g["begin_at"]) - 1
        if i < 0:
            continue
        f = fits[i]
        p = stats.p_map_elo(P.elo.at(a, g["begin_at"]), P.elo.at(b, g["begin_at"]), f["tau"])
        tr, orr = g["team1_rounds"], g["team2_rounds"]
        obs["n"] += 1
        obs["ot"] += 1 if tr + orr > 24 else 0
        obs["rounds"] += tr + orr
        obs["stomp"] += 1 if abs(tr - orr) >= 8 else 0
        for tgt, sm in ((pred, f["sigma_map"]), (pred0, 0.0)):
            sw = model.scenario_weights(p, f["sigma_series"], sm)
            for wj, probs in sw:
                for (x, y), pr in zip(model.SCEN, probs):
                    tgt["ot"] += wj * pr * (1 if x + y > 24 else 0)
                    tgt["rounds"] += wj * pr * (x + y)
                    tgt["stomp"] += wj * pr * (1 if abs(x - y) >= 8 else 0)
    n = obs["n"] or 1
    return {"n": obs["n"],
            "observed": {"ot_share": round(obs["ot"] / n, 4), "mean_rounds": round(obs["rounds"] / n, 3),
                         "stomp_share": round(obs["stomp"] / n, 4)},
            "model": {"ot_share": round(pred["ot"] / n, 4), "mean_rounds": round(pred["rounds"] / n, 3),
                      "stomp_share": round(pred["stomp"] / n, 4)},
            "model_no_closeness_draw": {"ot_share": round(pred0["ot"] / n, 4),
                                        "mean_rounds": round(pred0["rounds"] / n, 3),
                                        "stomp_share": round(pred0["stomp"] / n, 4)}}


# ── the report ───────────────────────────────────────────────────────────────
LABELS = {"kills_m12": "Kills Maps 1-2", "kills_m1": "Kills Map 1"}
RULE_LABEL = {"l10": "L10 line", "blend": "blend line", "szn": "season line"}


def _pc(x):
    return "—" if x is None else f"{100 * x:.1f}%"


def _row(mk, rule, s):
    if not s or not s.get("n"):
        return f"| {LABELS[mk]} | {RULE_LABEL[rule]} | 0 | | | | | | |"
    c = s.get("criteria") or {}
    fails = [k for k, ok in c.items() if not ok]
    return (f"| {LABELS[mk]} | {RULE_LABEL[rule]} | {s['n']:,} | **{s['mae']:.3f}** / {s['mae_l10']:.3f} / "
            f"{s['mae_szn']:.3f} | {_pc(s.get('hit_same'))} vs {_pc(s.get('l10_hit'))} | "
            f"{_pc(s.get('always_under'))} / {_pc(s.get('always_over'))} ({_pc(s.get('model_over_share'))} OVER) | "
            f"{s['cal_slope']:.2f} ({s['cal_slope_over']:.2f}) | {s['brier']:.4f} vs {s['brier_l10']:.4f} | "
            f"{'PASS' if s.get('pass') else 'FAIL (' + ', '.join(fails) + ')'} |")


TABLE_HEAD = ("| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | "
              "always UNDER / OVER (model's OVER share) | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | "
              "bar |\n|---|---|---|---|---|---|---|---|---|")


def render_report(res: dict, extra: str = "") -> str:
    per = res.get("periods") or {}
    lines_ = [f"# Valorant model — walk-forward backtest ({res.get('model_version')})", "",
              f"Generated {res.get('generated')} by `backend/esports/val/backtest.py` on the local bo3.gg store. "
              f"Evaluated window {(res['window'][0] or '')[:10]} → {(res['window'][1] or '')[:10]}; development "
              f"period to {per.get('split2_from')}, the earlier out-of-sample split {per.get('split2_from')} → "
              f"{per.get('holdout_from')}, the held-out last four weeks from {per.get('holdout_from')}.", ""]
    lines_ += ["## Verdict per market (the INTERFACE bar, each market on its own)", "",
               "PASS = MAE below the L10 average's, hit rate above the L10 lean's on the rows where the L10 leans, "
               "calibration slope of P(lean) in 0.8–1.25 and Brier no worse than the L10 rate — on the full "
               "walk-forward window AND the held-out four weeks AND the earlier split.", "",
               "| market | L10 line (INTERFACE rule) | blend line | season line |", "|---|---|---|---|"]
    for mk in MARKETS:
        v = res["markets"].get(mk) or {}
        cells = []
        for rule in RULES:
            e = v.get(rule) or {}
            cells.append(("**PASS**" if e.get("verdict") else "FAIL") +
                         f" (all {'✓' if (e.get('all') or {}).get('pass') else '✗'}, split2 "
                         f"{'✓' if (e.get('split2') or {}).get('pass') else '✗'}, holdout "
                         f"{'✓' if (e.get('holdout') or {}).get('pass') else '✗'}, n "
                         f"{((e.get('holdout') or {}).get('n') or 0):,})")
        lines_.append(f"| {LABELS[mk]} | " + " | ".join(cells) + " |")
    lines_ += ["", extra.strip(), ""] if extra else [""]
    for title, key in (("Full walk-forward window", "all"), ("Held-out last four weeks", "holdout"),
                       ("Earlier out-of-sample split", "split2"), ("Development period", "dev")):
        lines_ += [f"## {title}", "", TABLE_HEAD]
        for mk in MARKETS:
            for rule in RULES:
                lines_.append(_row(mk, rule, ((res["markets"].get(mk) or {}).get(rule) or {}).get(key)))
        lines_.append("")
    lines_ += ["MAE in bold is the model's (the published projection, the median); hit rates are the model's lean "
               "and the L10 lean on the same rows (the rows where the L10 leans; L10 ties are no lean); "
               "'always UNDER / OVER' is the naive side at the same lines. Probabilities are the walk-forward "
               "calibrated ones (each week mapped by a fit on earlier weeks only).", ""]
    cw = res.get("cal_window") or {}
    lines_ += ["## Calibration", "",
               f"Window chosen on the development period only (log-loss of the walk-forward calibrated P(lean), "
               f"L10 lines, both markets): **{cw.get('chosen')}** "
               f"(scores: {json.dumps({k: v['total'] for k, v in (cw.get('scores') or {}).items()})}).", ""]
    for mk in MARKETS:
        for key, lab in (("holdout", "held out"), ("split2", "earlier split")):
            v = (res["markets"].get(mk) or {}).get("szn") or {}
            rel = (v.get(key) or {}).get("reliability") or {}
            lines_.append(f"- {LABELS[mk]}, {lab}, season lines (bin: n / stated / hit): " + "; ".join(
                f"{b}: {x['n']} / {100 * x['stated']:.1f} / {100 * x['hit']:.1f}" for b, x in rel.items()))
    pc = res.get("production_calibration") or {}
    lines_ += ["", "Production map candidates (`model.CALIB`), fitted on the chosen window of rows at each line "
                   "rule:", ""]
    for rule in RULES:
        lines_.append(f"- {RULE_LABEL[rule]}: " + ", ".join(f"{LABELS[m]} a={c['a']}, b={c['b']} (n {c['n']})"
                                                         for m, c in (pc.get(rule) or {}).items()))
    fl = (res.get("fits") or [{}])[-1]
    lines_ += ["", "## The fitted constants at the last refit", "",
               f"- Refit {fl.get('at')}: Elo temperature tau = {fl.get('tau')}, series-strength sd = "
               f"{fl.get('sigma_series')}, map-closeness sd = {fl.get('sigma_map')}, NB dispersion d = "
               f"{fl.get('dispersion')}, shared frailty variance s2 = {fl.get('frailty')} "
               f"(residual bias {(fl.get('disp_fit') or {}).get('bias')}).",
               "- Kills per won / lost round by role: " + "; ".join(
                   f"{r} {v.get('w')} / {v.get('l')} (n {v.get('n')})" for r, v in (fl.get('rates') or {}).items()) + ".",
               "- Elo next-map log-loss (both teams 5+ maps): " + "; ".join(
                   f"{k} {v.get('logloss')} (n {v.get('n')})" for k, v in (res.get('elo') or {}).items()) + ".",
               f"- Scorelines, development period (observed vs model): `{json.dumps(res.get('scorelines'))}`.",
               f"- Options: `{json.dumps(res.get('opts'))}`.", ""]
    return "\n".join(lines_)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", default=os.path.join("..", "analysis", "val_backtest"))
    ap.add_argument("--end", default=None, help="evaluate matches before this ISO date only (development)")
    ap.add_argument("--start", default=EVAL_FROM, help="first evaluated match (default EVAL_FROM)")
    ap.add_argument("--opts", default=None, help="JSON overrides of DEFAULT_OPTS")
    ap.add_argument("--tag", default="")
    ap.add_argument("--notes", default=None, help="markdown placed after the verdict in report.md")
    ap.add_argument("--rows-only", action="store_true", help="dev runs: skip the report sections")
    a = ap.parse_args(argv)
    data = load(a.db)
    print(f"loaded {len(data['pm'])} player-maps, {len(data['maps'])} maps, {len(data['matches'])} matches",
          flush=True)
    opts = {**DEFAULT_OPTS, **(json.loads(a.opts) if a.opts else {})}
    P = Prepared(data, elo_k=opts["elo_k"], elo_k_new=opts["elo_k_new"])
    res_w = walk(P, opts, start=a.start, end=a.end)
    rows = res_w["rows"]
    choice = choose_cal_window(rows)
    w = None if choice["chosen"] == "all" else int(choice["chosen"])
    res = report(rows, w)
    last_tau = (res_w["fits"] or [{}])[-1].get("tau", 1.0)
    res.update(generated=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
               model_version=model.MODEL_VERSION, opts=res_w["opts"], cal_window=choice,
               periods={"eval_from": EVAL_FROM, "split2_from": SPLIT2_FROM, "holdout_from": HOLDOUT_FROM,
                        "end": a.end}, fits=res_w["fits"],
               window=[min((r["start"] for r in rows), default=None), max((r["start"] for r in rows), default=None)],
               elo={"dev": elo_logloss(P, EVAL_FROM, SPLIT2_FROM, last_tau),
                    "split2": elo_logloss(P, SPLIT2_FROM, HOLDOUT_FROM, last_tau),
                    "holdout": elo_logloss(P, HOLDOUT_FROM, "9999", last_tau)})
    if not a.rows_only:
        res["scorelines"] = scoreline_check(P, a.start, a.end or SPLIT2_FROM, res_w["fits"])
    res["production_calibration"] = {r: final_calibration(rows, r, w) for r in RULES}
    os.makedirs(a.out, exist_ok=True)
    tag = ("_" + a.tag) if a.tag else ""
    with open(os.path.join(a.out, f"metrics{tag}.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1, default=str)
    extra = ""
    if a.notes and os.path.exists(a.notes):
        with open(a.notes, encoding="utf-8") as fh:
            extra = fh.read()
    with open(os.path.join(a.out, f"report{tag}.md"), "w", encoding="utf-8") as fh:
        fh.write(render_report(res, extra))
    with open(os.path.join(a.out, f"rows{tag}.json"), "w", encoding="utf-8") as fh:
        json.dump(rows, fh)
    for mk, v in res["markets"].items():
        for rule in RULES:
            f, h, s = v[rule]["all"], v[rule]["holdout"], v[rule]["split2"]
            print(f"{mk:9} {rule:5} n={f.get('n')} mae {f.get('mae')} vs l10 {f.get('mae_l10')} szn {f.get('mae_szn')}"
                  f" | hit {f.get('hit_same')} vs l10 {f.get('l10_hit')} | slope {f.get('cal_slope')}"
                  f" | brier {f.get('brier')} vs {f.get('brier_l10')} | PASS {f.get('pass')}"
                  f" || s2 n={s.get('n')} hit {s.get('hit_same')} vs {s.get('l10_hit')} slope {s.get('cal_slope')}"
                  f" PASS {s.get('pass')} || hold n={h.get('n')} hit {h.get('hit_same')} vs {h.get('l10_hit')}"
                  f" slope {h.get('cal_slope')} PASS {h.get('pass')}", flush=True)
    print("cal window", json.dumps(choice))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
