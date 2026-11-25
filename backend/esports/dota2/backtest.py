"""
Dota 2 walk-forward backtest (docs/models/INTERFACE.md; the CS2 harness,
esports/cs2/backtest.py, with its lessons applied).

THE QUESTION (the 11/03 rule for a new sport): is the model better than what
members saw on Dota 2 before it — the L10 lean and the L10 average — on hit
rate AND projection error, with calibration no worse? Only then is it shown.

WALK-FORWARD, NO LOOK-AHEAD. Every evaluated series is cut at its FIRST
GAME'S START (CS2's leak: rows timestamped before a listed start entered the
history), and the series' own games are excluded from every history besides.
For each player of a series, from rows strictly before the cut:
  - his per-game rows (rates by result, position, form) within LOOKBACK_DAYS;
  - strength from a game Elo replayed up to the cut (stats.EloBook), never a
    current ranking;
  - every population constant — position reference rates, the duration
    model, the Elo temperature tau, the series strength sd sigma_p, the NB
    dispersion and the series frailty — refitted every REFIT_DAYS on data
    before the refit date only (the frailty / dispersion from residuals of
    games already scored).

THREE PROXY LINES (the L10-average line flatters a model that regresses to a
longer mean, since a book's line knows the long run):
  l10    floor(L10 average) + 0.5          (the INTERFACE rule)
  blend  floor((L10 avg + season avg) / 2) + 0.5
  szn    floor(season avg) + 0.5           (season = the 180 days before)
The L10 lean (members' pre-model signal) is scored at the same lines on the
same rows; L10 ties are no lean.

CALIBRATION. P(lean) is recalibrated (logistic on its logit) walk-forward:
each week's rows use a map fitted on rows that settled before that week, over
a trailing window. The window (28 days / 56 days / everything before) is
chosen on the development period only (before SPLIT2_FROM), then frozen.

PERIODS.
  dev       EVAL_FROM -> SPLIT2_FROM: every structural choice was made here;
  split2    SPLIT2_FROM -> HOLDOUT_FROM: the earlier out-of-sample check;
  holdout   HOLDOUT_FROM -> end: the held-out last four weeks.

Usage:
    cd backend
    py -3 -m esports.dota2.backtest --db esports/dota2/_data/dota2.sqlite --out ../analysis/dota2_backtest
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

MARKETS = ("kills_m12", "assists_m12", "deaths_m12", "kills_m3")
RULES = ("l10", "blend", "szn")
EVAL_TIERS = ("premium", "professional")
EVAL_FROM = "2026-01-20"
SPLIT2_FROM = "2026-09-29"
HOLDOUT_FROM = "2026-10-27"
MIN_PRIOR_GAMES = 10
MIN_PRIOR_SERIES = 5           # maps-1-2 values behind an L10 baseline
REFIT_DAYS = 14
SZN_DAYS = 180
CAL_MIN_ROWS = 150


# ── data ─────────────────────────────────────────────────────────────────────
def load(db: str) -> dict:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row

    def q(sql):
        return [dict(r) for r in con.execute(sql)]
    out = {"games": q("select * from dota2_games"), "pg": q("select * from dota2_player_games"),
           "series": q("select * from dota2_series"), "leagues": q("select * from dota2_leagues"),
           "teams": q("select * from dota2_teams")}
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


class Prepared:
    """Everything the walk reads, indexed once."""

    def __init__(self, data: dict, elo_k: float = stats.ELO_K, elo_k_new: float = stats.ELO_K_NEW):
        self.junk = {lg["id"] for lg in data["leagues"] if lg.get("junk")}
        self.tier = {lg["id"]: lg.get("tier") for lg in data["leagues"]}
        self.games = [g for g in data["games"] if g.get("leagueid") not in self.junk and g.get("start")]
        self.games.sort(key=lambda g: g["start"])
        self.elo = stats.EloBook(k=elo_k, k_new=elo_k_new).feed(self.games)
        self.game_by_id = {g["id"]: g for g in self.games}
        pg = [r for r in data["pg"] if r.get("leagueid") not in self.junk and r.get("date")
              and r.get("duration") and r.get("won") is not None]
        pg.sort(key=lambda r: (r["start_time"], r["match_id"]))
        # the two teams' mean rating BEFORE each game (units of 400 above 1500)
        for r in pg:
            t, o = r.get("team_id"), r.get("opponent_id")
            r["mr"] = ((0.5 * (self.elo.at(t, r["date"]) + self.elo.at(o, r["date"])) - stats.ELO_BASE) / 400.0
                       if (t and o) else None)
        self.pg = pg
        self.pg_t = [r["start_time"] for r in pg]
        self.by_player = defaultdict(list)
        for r in pg:
            self.by_player[r["account_id"]].append(r)
        self.by_player_t = {p: [r["start_time"] for r in rows] for p, rows in self.by_player.items()}
        self.by_series = defaultdict(list)
        for r in pg:
            if r.get("series_id"):
                self.by_series[r["series_id"]].append(r)
        self.series = sorted((s for s in data["series"] if s.get("start")), key=lambda s: s["start"])
        self.teams = {t["id"]: t for t in data["teams"]}
        # each team's tier 1-2 games in time order (the duration model's tempo)
        self.team_games = defaultdict(list)
        for g in self.games:
            if g.get("tier") in stats.PRO_TIERS and g.get("duration") and g.get("radiant_win") is not None:
                for t in (g.get("radiant_team_id"), g.get("dire_team_id")):
                    if t:
                        self.team_games[t].append(g)
        self.team_games_t = {t: [g["start"] for g in gs] for t, gs in self.team_games.items()}

    def team_games_before(self, team, cut_iso: str, n: int = stats.TEMPO_N + 5) -> list:
        """The team's tier 1-2 games strictly before the cut, newest first."""
        ts = self.team_games_t.get(team) or []
        hi = bisect.bisect_left(ts, cut_iso)
        return list(reversed(self.team_games[team][max(0, hi - n):hi]))

    def prior(self, pid, cut_t: int, sid, lookback_days: float = stats.LOOKBACK_DAYS) -> list:
        """His rows strictly before the cut, own series excluded, newest first."""
        ts = self.by_player_t.get(pid) or []
        hi = bisect.bisect_left(ts, cut_t)
        lo = bisect.bisect_left(ts, cut_t - int(lookback_days * 86400))
        rows = [r for r in self.by_player[pid][lo:hi] if r.get("series_id") != sid]
        rows.reverse()
        return rows

    def window_rows(self, t0: int, t1: int) -> list:
        return self.pg[bisect.bisect_left(self.pg_t, t0):bisect.bisect_left(self.pg_t, t1)]


def _epoch(iso: str) -> int:
    return int(_dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def sweep_pairs(P: Prepared, lo_iso: str, hi_iso: str, tau: float) -> list:
    out = []
    for s in P.series:
        if not (lo_iso <= s["start"] < hi_iso) or s.get("series_type") != 1 or not s.get("complete"):
            continue
        t1, t2 = s.get("team1_id"), s.get("team2_id")
        if not t1 or not t2:
            continue
        p = stats.p_game(P.elo.at(t1, s["start"]), P.elo.at(t2, s["start"]), tau)
        out.append((p, (s.get("games") or 0) == 2))
    return out


# ── the walk ─────────────────────────────────────────────────────────────────
# v1 (dota2-2026.11.24-v1). Every switch was compared on the development period
# only (analysis/dota2_backtest/report.md, "Development, disclosed").
DEFAULT_OPTS = {"half_life": stats.HALF_LIFE, "k_level": stats.K_LEVEL, "k_split": stats.K_SPLIT,
                "gamma": dict(stats.OPP_GAMMA),
                "use_sigma_p": True, "use_frailty": True, "use_tau": True, "use_tempo": True,
                "use_mr": True, "tiered": False, "ref_hl": stats.REF_HL_DAYS, "dur_hl": stats.DUR_HL_DAYS,
                "decider": True,
                # the league level correction (stats.level_multipliers): off in v1
                "level_window": None, "level_alpha": {s: 0.0 for s in stats.STATS}}


def refit(P: Prepared, at_iso: str, resid: dict, opts: dict) -> dict:
    t = _epoch(at_iso)
    refs = stats.tier_refs(P.window_rows(t - stats.REF_DAYS * 86400, t), hi_iso=at_iso, hl_days=opts.get("ref_hl"),
                           use_mr=opts.get("use_mr", True), tiered=opts.get("tiered", False))
    dur = stats.fit_duration(P.games, P.elo, _iso_shift(at_iso, -stats.DUR_DAYS), at_iso,
                             hl_days=opts.get("dur_hl"), decider=opts.get("decider", True))
    tau = stats.fit_tau(P.elo, _iso_shift(at_iso, -180), at_iso) if opts.get("use_tau", True) else 1.0
    sig = stats.fit_sweep_sigma(sweep_pairs(P, _iso_shift(at_iso, -180), at_iso, tau)) \
        if opts.get("use_sigma_p", True) else 0.0
    disp = {}
    lo = _iso_shift(at_iso, -180)
    for s in stats.STATS:
        rr = [(k, y, mu) for (k, y, mu, d) in resid[s] if lo <= d < at_iso]
        fd = stats.fit_dispersion(rr)
        d = fd.get("d") or stats.DEFAULT_DISPERSION[s]
        s2 = fd.get("s2")
        if s2 is None:
            s2 = stats.DEFAULT_FRAILTY[s]
        if not opts.get("use_frailty", True):
            # no shared term: the measured covariance goes back into d
            s2 = 0.0
            d = (fd.get("d_nofrailty") or d)
        disp[s] = {"d": d, "s2": s2, "n": fd.get("n"), "pairs": fd.get("pairs"), "bias": fd.get("bias")}
    return {"at": at_iso, "refs": refs, "dur": dur, "tau": tau, "sigma_p": sig, "disp": disp}


def walk(P: Prepared, opts: dict = None, start: str = EVAL_FROM, end: str = None, log_every: int = 250) -> dict:
    opts = {**DEFAULT_OPTS, **(opts or {})}
    series = [s for s in P.series if s["start"] >= start and (end is None or s["start"] < end)
              and s.get("complete") and (s.get("series_type") in (1, 2, 3)) and (s.get("games") or 0) >= 2
              and s.get("leagueid") not in P.junk and P.tier.get(s.get("leagueid")) in EVAL_TIERS
              and s.get("team1_id") and s.get("team2_id")]
    resid = {s: [] for s in stats.STATS}
    # residuals from games before the evaluation start also feed the first fits:
    # warm the residual store by walking the pre-eval series without scoring them
    rows_out = []
    fits = []
    cur = None
    next_refit = None
    t0 = time.time()
    tempo_cache = {}
    level_cache = {}
    warm = [s for s in P.series if _iso_shift(start, -150) <= s["start"] < start and s.get("complete")
            and (s.get("games") or 0) >= 2 and s.get("leagueid") not in P.junk
            and P.tier.get(s.get("leagueid")) in EVAL_TIERS and s.get("team1_id") and s.get("team2_id")]
    for phase, todo in (("warm", warm), ("eval", series)):
        for i, s in enumerate(todo):
            if cur is None or s["start"] >= next_refit:
                anchor = s["start"][:10] + "T00:00:00Z"
                cur = refit(P, anchor, resid, opts)
                next_refit = _iso_shift(anchor, REFIT_DAYS)
                if phase == "eval":
                    fits.append({k: v for k, v in cur.items() if k != "refs"} | {
                        "refs_pos": {str(pp): {st: {side: {kk: round(vv, 4) for kk, vv in
                                                           ((cur["refs"]["pro"].get(pp, {}).get(st) or {}).get(side)
                                                            or {}).items() if isinstance(vv, (int, float))}
                                                    for side in ("W", "L")}
                                              for st in stats.STATS} for pp in stats.POSITIONS},
                        "refs_rows": {g: cur["refs"].get(g + "_rows") for g in ("pro", "t3")}})
            _score_series(P, s, cur, opts, resid, rows_out if phase == "eval" else None, tempo_cache, level_cache)
            if log_every and phase == "eval" and i % log_every == 0:
                print(f"  series {i}/{len(todo)} {s['start'][:10]} rows={len(rows_out)} {time.time() - t0:.0f}s",
                      flush=True)
    return {"rows": rows_out, "fits": fits, "opts": opts}


def _score_series(P: Prepared, s: dict, fit: dict, opts: dict, resid: dict, out, tempo_cache: dict,
                  level_cache: dict = None):
    sid = s["id"]
    cut_iso = s["start"]
    cut_t = _epoch(cut_iso)
    rows_s = P.by_series.get(sid) or []
    if not rows_s:
        return
    # the league level correction, once a day from residuals that had settled
    # before that day (stats.level_multipliers); 1.0 everywhere when off
    mult = {st_: 1.0 for st_ in stats.STATS}
    if opts.get("level_window"):
        day = cut_iso[:10] + "T00:00:00Z"
        cache = level_cache if level_cache is not None else {}
        if day not in cache:
            cache[day] = stats.level_multipliers(resid, day, opts["level_window"], opts.get("level_alpha") or {})
        mult = cache[day]
    by_pg = defaultdict(dict)
    for r in rows_s:
        by_pg[r["account_id"]][r.get("game_number")] = r
    g1_players = [pid for pid, gs in by_pg.items() if 1 in gs]
    st = s.get("series_type")
    for pid in g1_players:
        gs = by_pg[pid]
        r1 = gs[1]
        prior = P.prior(pid, cut_t, sid)
        if len(prior) < MIN_PRIOR_GAMES:
            continue
        team, opp = r1.get("team_id"), r1.get("opponent_id")
        if not team or not opp:
            continue
        pos = stats.position(prior)["pos"]
        r_t, r_o = P.elo.at(team, cut_iso), P.elo.at(opp, cut_iso)
        edge = stats.elo_edge(r_t, r_o)
        p = stats.p_game(r_t, r_o, fit["tau"])
        mean_rating = (0.5 * (r_t + r_o) - stats.ELO_BASE) / 400.0
        tkey = (sid, "tempo")
        if tkey not in tempo_cache:
            tempo_cache[tkey] = (stats.team_tempo(fit["dur"], P.team_games_before(team, cut_iso), P.elo)
                                 + stats.team_tempo(fit["dur"], P.team_games_before(opp, cut_iso), P.elo)) \
                if opts.get("use_tempo", True) else 0.0
        tempo = tempo_cache[tkey]
        ref_e = None
        profs, pmfs, factors = {}, {}, {}
        recent = prior[:stats.MAX_RATE_GAMES]
        for stat in stats.STATS:
            prof = stats.rate_profile(recent, stat, fit["refs"], pos=pos, half_life=opts["half_life"],
                                      k_level=opts["k_level"], k_split=opts["k_split"])
            g = (opts.get("gamma") or {}).get(stat) or 0.0
            f = 1.0
            if g:
                if ref_e is None:
                    ref_e = stats.ref_elo(prior, P.elo)
                f *= stats.opponent_factor_elo(r_o, ref_e, g)
            dd = fit["disp"][stat]
            pm = None
            if out is not None:                     # the warm-up only needs residuals
                pm = model.stat_pmfs(prof, p_game=p, edge=edge, duration=fit["dur"], sigma_p=fit["sigma_p"],
                                     factor=f * mult[stat], dispersion=dd["d"], frailty=dd["s2"], series_type=st,
                                     max_k=model.MAX_K_GAME[stat],
                                     mean_rating=mean_rating if opts.get("use_mr", True) else 0.0, tempo=tempo)
            profs[stat], pmfs[stat], factors[stat] = prof, pm, f
            # residuals of the games he played in this series, for later fits:
            # what the model would have said had it known each game's result
            # and length
            for num, r in gs.items():
                m = stats.minutes(r)
                v = r.get(stat)
                if m is None or r.get("won") is None or not isinstance(v, (int, float)):
                    continue
                mu = stats.game_mean(prof, bool(r["won"]), m, f, r.get("mr") if opts.get("use_mr", True) else 0.0)
                resid[stat].append(((sid, pid), v, mu, r["date"]))
        if out is None:
            continue
        for market in MARKETS:
            stat, nums = stats.MARKET_STAT[market]
            if market == "kills_m3":
                if st not in (1, 2) or 3 not in gs or 1 not in gs or 2 not in gs:
                    continue
            if not all(n in gs and isinstance(gs[n].get(stat), (int, float)) for n in nums):
                continue
            actual = sum(gs[n][stat] for n in nums)
            vals_all = stats.baseline_values(prior, market)
            need = MIN_PRIOR_GAMES if market == "kills_m3" else MIN_PRIOR_SERIES
            if len(vals_all) < need:
                continue
            l10 = [v["value"] for v in vals_all[:10]]
            lo_szn = _iso_shift(cut_iso, -SZN_DAYS)
            szn_vals = [v["value"] for v in vals_all if (v["date"] or "") >= lo_szn] or l10
            l10avg, szn = statistics.fmean(l10), statistics.fmean(szn_vals)
            pmf = pmfs[stat]["m3"] if market == "kills_m3" else pmfs[stat]["m12"]
            # diagnostics: the mean had the results and lengths been known, the
            # lengths themselves, the share of his history in tier 1-2
            mu_known = sum(stats.game_mean(profs[stat], bool(gs[n]["won"]), stats.minutes(gs[n]), factors[stat],
                                           gs[n].get("mr") if opts.get("use_mr", True) else 0.0)
                           for n in nums)
            act_min = statistics.fmean(stats.minutes(gs[n]) for n in nums)
            dec = market == "kills_m3" and st == 1
            exp_min = sum(pw * sum(mm * wb for mm, wb in stats.duration_scenarios(
                fit["dur"], e, mean_rating, tempo, decider=dec)) for pw, e in ((p, edge), (1 - p, -edge)))
            base = {"series_id": sid, "start": cut_iso, "player_id": pid, "market": market, "series_type": st,
                    "tier": s.get("tier"), "actual": actual, "l10avg": round(l10avg, 3), "szn": round(szn, 3),
                    "pos": pos, "p_game": round(p, 4), "edge": round(edge, 4), "factor": round(factors[stat], 4),
                    "n_prior": len(prior), "mu_known": round(mu_known, 3), "act_min": round(act_min, 2),
                    "exp_min": round(exp_min, 2),
                    "won_games": sum(1 for n in nums if gs[n]["won"]),
                    "pro_share": round(sum(1 for r in prior[:100] if r.get("tier") in stats.PRO_TIERS)
                                       / max(1, len(prior[:100])), 3),
                    "mean_rating": round(mean_rating, 3), "tempo": round(tempo, 4),
                    "level_mult": round(mult[stat], 4)}
            seen = {}
            for rule in RULES:
                line = proxy_line(l10avg, szn, rule)
                if line not in seen:
                    seen[line] = model.price(pmf, market, line, calib={})
                pr = seen[line]
                over10 = sum(1 for v in l10 if v > line)
                under10 = sum(1 for v in l10 if v < line)
                out.append({**base, "rule": rule, "line": line, "proj": pr["projection"], "mean": pr["mean"],
                            "p_over": pr["p_over_settled"], "lean": pr["lean"], "p_lean": pr["p_lean"],
                            "l10_over": over10, "l10_under": under10, "l10_n": len(l10)})


# ── metrics ──────────────────────────────────────────────────────────────────
def _logit(p):
    p = min(0.999, max(0.001, p))
    return math.log(p / (1 - p))


def _hit(r) -> bool:
    return (r["actual"] > r["line"]) == (r["lean"] == "OVER")


def fit_logistic(xs, ys) -> dict:
    """y ~ sigma(a + b x) by Newton's method."""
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
    """hit ~ a + b logit(p_lean): the CS2 map (moves confidence, never the side)."""
    return fit_logistic([_logit(r["p_lean"]) for r in rows], [1.0 if _hit(r) else 0.0 for r in rows])


def calibrate_walk(rows, window_days=28) -> list:
    """Each week's rows get the map fitted on rows that settled before the
    week (within `window_days`, or all earlier rows when None). Weeks with
    fewer than CAL_MIN_ROWS earlier rows stay uncalibrated."""
    if not rows:
        return []
    rows = sorted(rows, key=lambda r: r["start"])
    out = []
    weeks = defaultdict(list)
    for r in rows:
        d = _dt.date.fromisoformat(r["start"][:10])
        monday = d - _dt.timedelta(days=d.weekday())
        weeks[monday.isoformat()].append(r)
    starts = [r["start"] for r in rows]
    for wk in sorted(weeks):
        wk_iso = wk + "T00:00:00Z"
        hi = bisect.bisect_left(starts, wk_iso)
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
    """Every figure for a set of rows (probabilities as given: calibrated if
    calibrate_walk ran)."""
    n = len(rows)
    if not n:
        return {"n": 0}
    mae = statistics.fmean(abs(r["proj"] - r["actual"]) for r in rows)
    mae_mean = statistics.fmean(abs(r["mean"] - r["actual"]) for r in rows)
    rmse = math.sqrt(statistics.fmean((r["proj"] - r["actual"]) ** 2 for r in rows))
    rmse_mean = math.sqrt(statistics.fmean((r["mean"] - r["actual"]) ** 2 for r in rows))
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
           "rmse_mean": round(rmse_mean, 3), "mae_l10": round(mae_l10, 3), "rmse_l10": round(rmse_l10, 3),
           "mae_szn": round(mae_szn, 3), "hit": round(hits / n, 4),
           "hit_same": round(same_hits / len(l10_rows), 4) if l10_rows else None,
           "l10_hit": round(l10_hits / len(l10_rows), 4) if l10_rows else None, "l10_n": len(l10_rows),
           "brier": round(br_m, 4), "brier_l10": round(br_l, 4),
           "cal_slope": slope["b"], "cal_int": slope["a"], "cal_slope_over": slope_over["b"],
           "cal_int_over": slope_over["a"], "over_rate": round(over_rate, 4),
           "always_under": round(1 - over_rate, 4), "always_over": round(over_rate, 4),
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
                   "all_raw": summarize(rr), "holdout_raw": summarize(period(rr, holdout_from, None)),
                   "split2_raw": summarize(period(rr, split2_from, holdout_from)),
                   "dev_raw": summarize(period(rr, None, split2_from))}
            # the strict bar (11/24): the full window AND the earlier split AND
            # the held-out weeks (v1's report read all + holdout only)
            ent["verdict"] = bool(ent["all"].get("pass") and ent["split2"].get("pass") and ent["holdout"].get("pass"))
            res["markets"][mk][rule] = ent
        res["markets"][mk]["strict"] = all((res["markets"][mk].get(rule) or {}).get("verdict") for rule in RULES)
    return res


def choose_cal_window(rows, split2_from: str = SPLIT2_FROM, candidates=(28, 56, None)) -> dict:
    """On the development period only: the trailing window whose walk-forward
    calibration gives the lowest log-loss at the L10 rule, summed over the
    markets."""
    out = {}
    for w in candidates:
        tot = 0.0
        per = {}
        for mk in MARKETS:
            rr = [r for r in rows if r["market"] == mk and r["rule"] == "l10" and r["start"] < split2_from]
            cal = calibrate_walk(rr, w)
            # score only weeks that had a map (the same weeks for every window: after 56 days)
            first = min((r["start"] for r in rr), default=None)
            if first is None:
                continue
            scored = [r for r in cal if r["start"] >= _iso_shift(first[:10] + "T00:00:00Z", 63)]
            ll = logloss(scored)
            per[mk] = round(ll, 5) if ll is not None else None
            tot += ll or 0.0
        out["all" if w is None else str(w)] = {"total": round(tot, 5), "per_market": per}
    best = min(out.items(), key=lambda kv: kv[1]["total"])[0]
    return {"scores": out, "chosen": best}


def final_calibration(rows, rule: str, days: int, end: str = None) -> dict:
    """The production map per market: fitted on the last `days` of rows."""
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
def elo_logloss(P: Prepared, lo_iso: str, hi_iso: str) -> dict:
    ll, n, br = 0.0, 0, 0.0
    for t, a, b, ea, sa in P.elo.log:
        if lo_iso <= t < hi_iso and P.elo.games_before(a, t) >= 5 and P.elo.games_before(b, t) >= 5:
            p = min(0.999, max(0.001, ea))
            ll -= math.log(p) if sa else math.log(1 - p)
            br += (p - sa) ** 2
            n += 1
    return {"n": n, "logloss": round(ll / n, 5) if n else None, "brier": round(br / n, 5) if n else None}


# ── the report ───────────────────────────────────────────────────────────────
LABELS = {"kills_m12": "Kills Maps 1-2", "assists_m12": "Assists Maps 1-2", "deaths_m12": "Deaths Maps 1-2",
          "kills_m3": "Kills Map 3"}
RULE_LABEL = {"l10": "L10 line", "blend": "blend line", "szn": "season line"}


def _pc(x):
    return "—" if x is None else f"{100 * x:.1f}%"


def _row(mk, rule, s):
    if not s or not s.get("n"):
        return f"| {LABELS[mk]} | {RULE_LABEL[rule]} | 0 | | | | | | | |"
    c = s.get("criteria") or {}
    fails = [k for k, ok in c.items() if not ok]
    return (f"| {LABELS[mk]} | {RULE_LABEL[rule]} | {s['n']:,} | **{s['mae']:.3f}** / {s['mae_l10']:.3f} / "
            f"{s['mae_szn']:.3f} | {_pc(s.get('hit_same'))} vs {_pc(s.get('l10_hit'))} | {_pc(s.get('always_under'))} | "
            f"{s['cal_slope']:.2f} ({s['cal_slope_over']:.2f}) | {s['brier']:.4f} vs {s['brier_l10']:.4f} | "
            f"{'PASS' if s.get('pass') else 'FAIL (' + ', '.join(fails) + ')'} |")


TABLE_HEAD = ("| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | "
              "always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |\n|---|---|---|---|---|---|---|---|---|")


def render_report(res: dict, extra: str = "") -> str:
    """report.md from a metrics dict (main()); `extra` is the hand-written
    design / disclosure text placed after the verdict."""
    per = res.get("periods") or {}
    lines_ = [f"# Dota 2 model — walk-forward backtest ({res.get('model_version')})", "",
              f"Generated {res.get('generated')} by `backend/esports/dota2/backtest.py` on the local OpenDota store. "
              f"Evaluated window {res['window'][0][:10]} → {res['window'][1][:10]}; development period to "
              f"{per.get('split2_from')}, the earlier out-of-sample split {per.get('split2_from')} → "
              f"{per.get('holdout_from')}, the held-out last four weeks from {per.get('holdout_from')}.", ""]
    lines_ += ["## Verdict per market (the strict bar, each market on its own)", "",
               "PASS at a line rule = MAE below the L10 average's, hit rate above the L10 lean's on the rows where "
               "the L10 leans, calibration slope of P(lean) in 0.8–1.25 and Brier no worse than the L10 rate — on "
               "the full walk-forward window AND the earlier split AND the held-out four weeks. A market ships only "
               "when it passes at all three line rules.", "",
               "| market | L10 line (INTERFACE rule) | blend line | season line | strict |", "|---|---|---|---|---|"]
    for mk in MARKETS:
        v = res["markets"].get(mk) or {}
        cells = []
        for rule in RULES:
            e = v.get(rule) or {}
            ok = bool((e.get("all") or {}).get("pass") and (e.get("split2") or {}).get("pass")
                      and (e.get("holdout") or {}).get("pass"))
            cells.append(("**PASS**" if ok else "FAIL") +
                         f" (all {'✓' if (e.get('all') or {}).get('pass') else '✗'}, split2 "
                         f"{'✓' if (e.get('split2') or {}).get('pass') else '✗'}, holdout "
                         f"{'✓' if (e.get('holdout') or {}).get('pass') else '✗'}, n {((e.get('holdout') or {}).get('n') or 0):,})")
        strict = all(((v.get(rule) or {}).get("all") or {}).get("pass") and ((v.get(rule) or {}).get("split2") or {}).get("pass")
                     and ((v.get(rule) or {}).get("holdout") or {}).get("pass") for rule in RULES)
        lines_.append(f"| {LABELS[mk]} | " + " | ".join(cells) + f" | {'**PASS**' if strict else 'FAIL'} |")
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
               "'always UNDER' is the naive side at the same lines. Probabilities are the walk-forward calibrated "
               "ones (each week mapped by a fit on earlier weeks only).", ""]
    cw = res.get("cal_window") or {}
    lines_ += ["## Calibration", "",
               f"Window chosen on the development period only (log-loss of the walk-forward calibrated P(lean), "
               f"L10 lines, all markets): **{cw.get('chosen')}** days "
               f"(scores: {json.dumps({k: v['total'] for k, v in (cw.get('scores') or {}).items()})}).", ""]
    for mk in MARKETS:
        v = (res["markets"].get(mk) or {}).get("l10") or {}
        h = v.get("holdout") or {}
        rel = h.get("reliability") or {}
        lines_.append(f"- {LABELS[mk]}, held out, L10 lines (bin: n / stated / hit): " + "; ".join(
            f"{b}: {x['n']} / {100 * x['stated']:.1f} / {100 * x['hit']:.1f}" for b, x in rel.items()))
    pc = res.get("production_calibration") or {}
    lines_ += ["", "Production map (`model.CALIB`), fitted on the last window of rows at each line rule:", ""]
    for rule in RULES:
        lines_.append(f"- {RULE_LABEL[rule]}: " + ", ".join(f"{LABELS[m]} a={c['a']}, b={c['b']} (n {c['n']})"
                                                         for m, c in (pc.get(rule) or {}).items()))
    fl = (res.get("fits") or [{}])[-1]
    lines_ += ["", "## The fitted constants at the last refit", "",
               f"- Refit {fl.get('at')}: Elo temperature tau = {fl.get('tau')}, series-strength sd sigma_p = "
               f"{fl.get('sigma_p')}.",
               f"- Duration: {json.dumps({k: fl.get('dur', {}).get(k) for k in ('a', 'b', 'c', 't', 'e3', 'median_min', 'n')})}.",
               "- Dispersion d / series frailty variance s2 / residual bias: " + "; ".join(
                   f"{s} {v.get('d')} / {v.get('s2')} / {v.get('bias')}" for s, v in (fl.get('disp') or {}).items()) + ".",
               f"- Elo (K {res.get('elo_k')}): next-game log-loss "
               + "; ".join(f"{k} {v.get('logloss')} (n {v.get('n')})" for k, v in (res.get('elo') or {}).items()) + ".",
               f"- Options: `{json.dumps(res.get('opts'))}`.", ""]
    return "\n".join(lines_)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", default=os.path.join("..", "analysis", "dota2_backtest"))
    ap.add_argument("--end", default=None, help="evaluate series before this ISO date only (development)")
    ap.add_argument("--opts", default=None, help="JSON overrides of DEFAULT_OPTS")
    ap.add_argument("--elo-k", type=float, default=stats.ELO_K)
    ap.add_argument("--tag", default="")
    ap.add_argument("--notes", default=None, help="markdown placed after the verdict in report.md")
    a = ap.parse_args(argv)
    data = load(a.db)
    print(f"loaded {len(data['games'])} games, {len(data['pg'])} player-games, {len(data['series'])} series",
          flush=True)
    P = Prepared(data, elo_k=a.elo_k)
    opts = json.loads(a.opts) if a.opts else {}
    res_w = walk(P, opts, end=a.end)
    rows = res_w["rows"]
    choice = choose_cal_window(rows)
    w = None if choice["chosen"] == "all" else int(choice["chosen"])
    res = report(rows, w)
    res.update(generated=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
               model_version=model.MODEL_VERSION, opts=res_w["opts"], elo_k=a.elo_k, cal_window=choice,
               periods={"eval_from": EVAL_FROM, "split2_from": SPLIT2_FROM, "holdout_from": HOLDOUT_FROM,
                        "end": a.end}, fits=res_w["fits"],
               window=[min((r["start"] for r in rows), default=None), max((r["start"] for r in rows), default=None)],
               elo={"dev": elo_logloss(P, EVAL_FROM, SPLIT2_FROM), "split2": elo_logloss(P, SPLIT2_FROM, HOLDOUT_FROM),
                    "holdout": elo_logloss(P, HOLDOUT_FROM, "9999")})
    # the production map uses the window the development period chose (None = every row)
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
            f, h = v[rule]["all"], v[rule]["holdout"]
            print(f"{mk:11} {rule:5} n={f.get('n')} mae {f.get('mae')} vs l10 {f.get('mae_l10')} szn {f.get('mae_szn')}"
                  f" | hit {f.get('hit_same')} vs l10 {f.get('l10_hit')} | slope {f.get('cal_slope')}"
                  f" | brier {f.get('brier')} vs {f.get('brier_l10')} | PASS {f.get('pass')}"
                  f" || hold n={h.get('n')} hit {h.get('hit_same')} vs {h.get('l10_hit')} slope {h.get('cal_slope')}"
                  f" PASS {h.get('pass')}", flush=True)
    print("cal window", json.dumps(choice))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
