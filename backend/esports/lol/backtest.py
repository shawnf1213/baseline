"""
League of Legends walk-forward backtest (docs/models/INTERFACE.md; the Dota 2
harness, esports/dota2/backtest.py, with its lessons applied).

THE QUESTION (the 11/03 rule for a new sport): is the model better than what
members saw on LoL before it — the L10 lean and the L10 average — on hit rate
AND projection error, with calibration no worse? Only then is it shown.

WALK-FORWARD, NO LOOK-AHEAD. Every evaluated series is cut at its FIRST
GAME'S START (or its scheduled start when that is earlier — CS2's leak: rows
timestamped before a listed start entered the history), and the series' own
games are excluded from every history besides. For each player of a series,
from rows strictly before the cut:
  - his per-game rows (rates by result, position, form) within LOOKBACK_DAYS;
  - strength from a game Elo replayed up to the cut (stats.EloBook, league
    offsets moved by inter-league games), never a current ranking;
  - the kill environment from each team's games before the cut (KillEnv);
  - every population constant — position reference curves, the duration
    model, the Elo temperature tau, the series strength sd sigma_p, the NB
    dispersion and the series frailty — refitted every REFIT_DAYS on data
    before the refit date only (frailty / dispersion from residuals of games
    already scored).

THREE PROXY LINES (the L10-average line flatters a model that regresses to a
longer mean, since a book's line knows the long run):
  l10    floor(L10 average) + 0.5          (the INTERFACE rule)
  blend  floor((L10 avg + season avg) / 2) + 0.5
  szn    floor(season avg) + 0.5           (season = the 180 days before)
The L10 lean is scored at the same lines on the same rows; L10 ties are no
lean.

CALIBRATION. P(lean) is recalibrated (logistic on its logit) walk-forward:
each week's rows use a map fitted on rows that settled before that week, over
a trailing window chosen on the development period only (28 / 56 days /
everything before), then frozen.

PERIODS (LoL's calendar: splits Jan-Sep, MSI mid-year, Worlds Oct-Nov, an
off-season from mid-November):
  dev       EVAL_FROM -> SPLIT2_FROM: the 2025 season and the first 2026
            split; every structural choice was made here;
  split2    SPLIT2_FROM -> HOLDOUT_FROM: 2026 split 2 and MSI, the first
            out-of-sample check;
  holdout   HOLDOUT_FROM -> end: 2026 split 3, playoffs and Worlds, held out.
  last4w    the last four weeks (Worlds' knockouts and autumn tier-2 events),
            reported, too thin to decide.
THE VERDICT (tier 1 — the leagues books post): PASS on the full window AND on
both out-of-sample splits. Tier 2 is reported on its own.

Usage:
    cd backend
    py -3 -m esports.lol.backtest --db esports/lol/_data/lol.sqlite --out ../analysis/lol_backtest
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

MARKETS = ("kills_m12", "assists_m12", "deaths_m12", "kills_m3", "kills_m1")
RULES = ("l10", "blend", "szn")
EVAL_TIERS = (1, 2)
WARM_FROM = "2024-08-01"
EVAL_FROM = "2025-01-01"
SPLIT2_FROM = "2026-04-01"
HOLDOUT_FROM = "2026-07-15"
LAST4_FROM = "2026-10-27"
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
    out = {"games": q("select * from lol_games"), "pg": q("select * from lol_player_games"),
           "series": q("select * from lol_series")}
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


_iso_shift = stats._iso_shift


def _epoch(iso: str) -> int:
    return int(_dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


class Prepared:
    """Everything the walk reads, indexed once."""

    def __init__(self, data: dict, elo_kw: dict = None, env_kw: dict = None):
        series = {s["id"]: s for s in data["series"] if s.get("id")}
        self.series_by_id = series
        games = []
        for g in data["games"]:
            if not g.get("start") or g.get("tier") is None or stats.is_junk(g.get("league"), g.get("overview_page")):
                continue
            s = series.get(g.get("series_id")) or {}
            games.append(dict(g, best_of=s.get("best_of")))
        games.sort(key=lambda g: (g["start"], g["id"]))
        self.games = games
        self.game_by_id = {g["id"]: g for g in games}
        self.elo = stats.EloBook(**(elo_kw or {})).feed(games)
        self.kenv = stats.KillEnv(**(env_kw or {})).feed(games)
        pg = []
        for r in data["pg"]:
            g = self.game_by_id.get(r.get("game_id"))
            if not g or r.get("won") is None or not r.get("duration_min") or not r.get("start_time"):
                continue
            r = dict(r)
            r["lv"] = self.kenv.by_game.get(g["id"])
            r["best_of"] = g.get("best_of")
            pg.append(r)
        pg.sort(key=lambda r: (r["start_time"], r["game_id"], r["player"]))
        self.pg = pg
        self.pg_t = [r["start_time"] for r in pg]
        self.by_player = defaultdict(list)
        for r in pg:
            self.by_player[r["player"]].append(r)
        self.by_player_t = {p: [r["start_time"] for r in rows] for p, rows in self.by_player.items()}
        self.by_series = defaultdict(list)
        for r in pg:
            if r.get("series_id"):
                self.by_series[r["series_id"]].append(r)
        self.series = sorted((dict(s, cut=_cut(s)) for s in series.values() if s.get("start")
                              and not stats.is_junk(s.get("league"), s.get("overview_page"))),
                             key=lambda s: s["cut"])
        self.team_games = defaultdict(list)
        for g in games:
            if g.get("duration_min") and stats.game_ok(g):
                for t in (g["team1"], g["team2"]):
                    self.team_games[t].append(g)
        self.team_games_t = {t: [g["start"] for g in gs] for t, gs in self.team_games.items()}

    def team_games_before(self, team, cut_iso: str, n: int = stats.TEMPO_N + 5) -> list:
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


def _cut(s: dict) -> str:
    """A series' cut: its first stored game's start, or its scheduled start
    when that is earlier."""
    a, b = s.get("start"), s.get("sched_start")
    return min(x for x in (a, b) if x) if (a or b) else None


def sweep_pairs(P: Prepared, lo_iso: str, hi_iso: str, tau: float) -> list:
    out = []
    for s in P.series:
        if not (lo_iso <= s["cut"] < hi_iso) or s.get("best_of") != 3 or not s.get("complete"):
            continue
        t1, t2 = s.get("team1"), s.get("team2")
        if not t1 or not t2:
            continue
        p = stats.p_game(P.elo.at(t1, s["cut"]), P.elo.at(t2, s["cut"]), tau)
        out.append((p, (s.get("games") or 0) == 2))
    return out


# ── the walk ─────────────────────────────────────────────────────────────────
# v1 (lol-2026.11.24-v1). Every switch was compared on the development period
# only (analysis/lol_backtest/report.md, "Development, disclosed").
DEFAULT_OPTS = {"half_life": stats.HALF_LIFE, "k_level": stats.K_LEVEL, "k_split": stats.K_SPLIT,
                "gamma": dict(stats.OPP_GAMMA), "use_sigma_p": True, "use_frailty": True, "use_tau": True,
                "use_tempo": True, "use_lv": True, "ref_hl": stats.REF_HL_DAYS, "dur_hl": stats.DUR_HL_DAYS,
                "decider": True, "ref_tiers": stats.REF_TIERS, "ctx_factors": False, "ctx_days": 365}


def refit(P: Prepared, at_iso: str, resid: dict, opts: dict) -> dict:
    t = _epoch(at_iso)
    tiers = opts.get("ref_tiers", (1, 2))
    hi = bisect.bisect_left(P.pg_t, t)
    lo = bisect.bisect_left(P.pg_t, t - stats.REF_DAYS * 86400)
    rr = [r for r in P.pg[lo:hi] if r.get("tier") in tiers]
    if len(rr) < stats.REF_MIN_ROWS:                       # thin (the off-season): the newest REF_MIN_ROWS rows
        acc, k = [], hi
        while k > 0 and len(acc) < stats.REF_MIN_ROWS:
            k2 = max(0, k - 5000)
            acc = [r for r in P.pg[k2:k] if r.get("tier") in tiers] + acc
            k = k2
        rr = acc[-stats.REF_MIN_ROWS:]
    refs = stats.position_refs(rr, hi_iso=at_iso, hl_days=opts.get("ref_hl"), use_lv=opts.get("use_lv", True))
    dur = stats.fit_duration(P.games, P.elo, _iso_shift(at_iso, -stats.DUR_DAYS), at_iso, kenv=P.kenv,
                             hl_days=opts.get("dur_hl"), decider=opts.get("decider", True))
    tau = stats.fit_tau(P.elo, _iso_shift(at_iso, -180), at_iso) if opts.get("use_tau", True) else 1.0
    sig = stats.fit_sweep_sigma(sweep_pairs(P, _iso_shift(at_iso, -180), at_iso, tau)) \
        if opts.get("use_sigma_p", True) else 0.0
    disp = {}
    lo = _iso_shift(at_iso, -180)
    ctx = stats.fit_context_factors(resid, _iso_shift(at_iso, -opts.get("ctx_days", 365)), at_iso) \
        if opts.get("ctx_factors") else {}
    for s in stats.STATS:
        rs = [(row[0], row[1], row[2]) for row in resid[s] if lo <= row[3] < at_iso]
        fd = stats.fit_dispersion(rs)
        d = fd.get("d") or stats.DEFAULT_DISPERSION[s]
        s2 = fd.get("s2")
        if s2 is None:
            s2 = stats.DEFAULT_FRAILTY[s]
        if not opts.get("use_frailty", True):
            s2 = 0.0
            d = (fd.get("d_nofrailty") or d)
        disp[s] = {"d": d, "s2": s2, "n": fd.get("n"), "pairs": fd.get("pairs"), "bias": fd.get("bias")}
    return {"at": at_iso, "refs": refs, "dur": dur, "tau": tau, "sigma_p": sig, "disp": disp, "ctx": ctx}


def eligible(P: Prepared, s: dict) -> bool:
    return bool(s.get("complete") and s.get("best_of") in (1, 3, 5) and s.get("tier") in EVAL_TIERS
                and s.get("team1") and s.get("team2"))


def walk(P: Prepared, opts: dict = None, start: str = EVAL_FROM, end: str = None, log_every: int = 250,
         tiers=EVAL_TIERS) -> dict:
    opts = {**DEFAULT_OPTS, **(opts or {})}
    series = [s for s in P.series if s["cut"] >= start and (end is None or s["cut"] < end) and eligible(P, s)
              and s.get("tier") in tiers]
    warm = [s for s in P.series if WARM_FROM <= s["cut"] < start and eligible(P, s)]
    resid = {s: [] for s in stats.STATS}
    rows_out, fits = [], []
    cur, next_refit = None, None
    t0 = time.time()
    tempo_cache = {}
    for phase, todo in (("warm", warm), ("eval", series)):
        for i, s in enumerate(todo):
            if cur is None or s["cut"] >= next_refit:
                anchor = s["cut"][:10] + "T00:00:00Z"
                cur = refit(P, anchor, resid, opts)
                next_refit = _iso_shift(anchor, REFIT_DAYS)
                if phase == "eval":
                    fits.append({k: v for k, v in cur.items() if k != "refs"} | {
                        "refs_m_ref": cur["refs"].get("m_ref"),
                        "refs_pos": {str(pp): {st: {side: {kk: round(vv, 4) for kk, vv in
                                                           ((cur["refs"].get(pp, {}).get(st) or {}).get(side)
                                                            or {}).items() if isinstance(vv, (int, float))}
                                                    for side in ("W", "L")}
                                              for st in stats.STATS} for pp in stats.POSITIONS}})
            _score_series(P, s, cur, opts, resid, rows_out if phase == "eval" else None, tempo_cache)
            if log_every and phase == "eval" and i % log_every == 0:
                print(f"  series {i}/{len(todo)} {s['cut'][:10]} rows={len(rows_out)} {time.time() - t0:.0f}s",
                      flush=True)
    return {"rows": rows_out, "fits": fits, "opts": opts}


def _score_series(P: Prepared, s: dict, fit: dict, opts: dict, resid: dict, out, tempo_cache: dict):
    sid = s["id"]
    cut_iso = s["cut"]
    cut_t = _epoch(cut_iso)
    rows_s = P.by_series.get(sid) or []
    if not rows_s:
        return
    by_pg = defaultdict(dict)
    for r in rows_s:
        by_pg[r["player"]][r.get("game_number")] = r
    bo = s.get("best_of")
    use_lv = opts.get("use_lv", True)
    for pid, gs in by_pg.items():
        if 1 not in gs:
            continue
        r1 = gs[1]
        prior = P.prior(pid, cut_t, sid)
        if len(prior) < MIN_PRIOR_GAMES:
            continue
        team, opp = r1.get("team"), r1.get("opponent")
        if not team or not opp:
            continue
        pos = stats.position(prior)["pos"]
        r_t, r_o = P.elo.at(team, cut_iso), P.elo.at(opp, cut_iso)
        edge = stats.elo_edge(r_t, r_o)
        p = stats.p_game(r_t, r_o, fit["tau"])
        tkey = (sid, team)
        if tkey not in tempo_cache:
            env = P.kenv.env(team, opp, cut_iso) if use_lv else 0.0
            tempo = (stats.team_tempo(fit["dur"], P.team_games_before(team, cut_iso), P.elo, P.kenv)
                     + stats.team_tempo(fit["dur"], P.team_games_before(opp, cut_iso), P.elo, P.kenv)) \
                if opts.get("use_tempo", True) else 0.0
            tempo_cache[tkey] = (env, tempo)
        env, tempo = tempo_cache[tkey]
        la, lb = P.elo.league_of(team, cut_iso), P.elo.league_of(opp, cut_iso)
        inter = bool(la and lb and la != lb)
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
            cf = (fit.get("ctx") or {}).get(stat) or {}
            f_ser = cf.get("inter", 1.0) if inter else (cf.get("bo5", 1.0) if bo == 5 else 1.0)
            f3 = cf.get("dec3", 1.0) if (bo == 3 and not inter) else 1.0
            dd = fit["disp"][stat]
            pm = None
            if out is not None:
                pm = model.stat_pmfs(prof, p_game=p, edge=edge, duration=fit["dur"], sigma_p=fit["sigma_p"],
                                     factor=f * f_ser, dispersion=dd["d"], frailty=dd["s2"], best_of=bo,
                                     max_k=model.MAX_K_GAME[stat], env=env, tempo=tempo, factor3=f3)
            profs[stat], pmfs[stat], factors[stat] = prof, pm, f
            # residuals of the games he played in this series (for later fits):
            # what the model would have said had it known each game's result
            # and length — without any context factor, tagged with the context
            for num, r in gs.items():
                m = stats.minutes(r)
                v = r.get(stat)
                if m is None or r.get("won") is None or not isinstance(v, (int, float)):
                    continue
                mu = stats.game_mean(prof, bool(r["won"]), m, f, env)
                resid[stat].append(((sid, pid), v, mu, r["date"], stats.game_context(bo, num, inter)))
        if out is None:
            continue
        for market in MARKETS:
            stat, nums = stats.MARKET_STAT[market]
            if market == "kills_m3" and (bo not in (3, 5) or not all(n in gs for n in (1, 2, 3))):
                continue
            if nums == (1, 2) and bo not in (3, 5):
                continue
            if not all(n in gs and isinstance(gs[n].get(stat), (int, float)) for n in nums):
                continue
            actual = sum(gs[n][stat] for n in nums)
            vals_all = stats.baseline_values(prior, market)
            need = MIN_PRIOR_GAMES if market in ("kills_m3", "kills_m1") else MIN_PRIOR_SERIES
            if len(vals_all) < need:
                continue
            l10 = [v["value"] for v in vals_all[:10]]
            lo_szn = _iso_shift(cut_iso, -SZN_DAYS)
            szn_vals = [v["value"] for v in vals_all if (v["date"] or "") >= lo_szn] or l10
            l10avg, szn = statistics.fmean(l10), statistics.fmean(szn_vals)
            pmf = model.market_pmf(pmfs[stat], market)
            if pmf is None:
                continue
            mu_known = sum(stats.game_mean(profs[stat], bool(gs[n]["won"]), stats.minutes(gs[n]), factors[stat], env)
                           for n in nums)
            act_min = statistics.fmean(stats.minutes(gs[n]) for n in nums)
            dec = market == "kills_m3" and bo == 3
            exp_min = sum(pw * sum(mm * wb for mm, wb in stats.duration_scenarios(
                fit["dur"], e, env, tempo, decider=dec)) for pw, e in ((p, edge), (1 - p, -edge)))
            base = {"series_id": sid, "start": cut_iso, "player_id": pid, "market": market, "best_of": bo,
                    "tier": s.get("tier"), "league": s.get("league"), "intl": s.get("international") or 0,
                    "actual": actual, "l10avg": round(l10avg, 3), "szn": round(szn, 3),
                    "pos": pos, "p_game": round(p, 4), "edge": round(edge, 4), "factor": round(factors[stat], 4),
                    "n_prior": len(prior), "mu_known": round(mu_known, 3), "act_min": round(act_min, 2),
                    "exp_min": round(exp_min, 2), "won_games": sum(1 for n in nums if gs[n]["won"]),
                    "env": round(env, 4), "tempo": round(tempo, 4), "inter": 1 if inter else 0,
                    "t1_share": round(sum(1 for r in prior[:100] if r.get("tier") == 1) / max(1, len(prior[:100])), 3)}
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
    """hit ~ a + b logit(p_lean): moves confidence, never the side."""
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
    model_over = sum(1 for r in rows if r["lean"] == "OVER") / n
    out = {"n": n, "mae": round(mae, 3), "mae_mean": round(mae_mean, 3), "rmse": round(rmse, 3),
           "rmse_mean": round(rmse_mean, 3), "mae_l10": round(mae_l10, 3), "rmse_l10": round(rmse_l10, 3),
           "mae_szn": round(mae_szn, 3), "hit": round(hits / n, 4),
           "hit_same": round(same_hits / len(l10_rows), 4) if l10_rows else None,
           "l10_hit": round(l10_hits / len(l10_rows), 4) if l10_rows else None, "l10_n": len(l10_rows),
           "brier": round(br_m, 4), "brier_l10": round(br_l, 4),
           "cal_slope": slope["b"], "cal_int": slope["a"], "cal_slope_over": slope_over["b"],
           "cal_int_over": slope_over["a"], "over_rate": round(over_rate, 4),
           "always_under": round(1 - over_rate, 4), "always_over": round(over_rate, 4),
           "model_over_share": round(model_over, 4),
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
    # the lean is one-sided when the model picks one side on more than 70% of
    # rows: then it must also beat simply always taking that side
    if model_over >= 0.7 or model_over <= 0.3:
        naive = max(over_rate, 1 - over_rate)
        out["one_sided"] = True
        out["beats_naive_side"] = hits / n > naive
    return out


def period(rows, lo=None, hi=None):
    return [r for r in rows if (lo is None or r["start"] >= lo) and (hi is None or r["start"] < hi)]


PERIODS = (("all", None, None), ("dev", None, SPLIT2_FROM), ("split2", SPLIT2_FROM, HOLDOUT_FROM),
           ("holdout", HOLDOUT_FROM, None), ("last4w", LAST4_FROM, None))


def report(rows, cal_window, tier: int = 1) -> dict:
    res = {"markets": {}}
    for mk in MARKETS:
        res["markets"][mk] = {}
        for rule in RULES:
            rr = [r for r in rows if r["market"] == mk and r["rule"] == rule and r["tier"] == tier]
            cal = calibrate_walk(rr, cal_window)
            ent = {name: summarize(period(cal, lo, hi)) for name, lo, hi in PERIODS}
            ent["all_raw"] = summarize(rr)
            ent["holdout_raw"] = summarize(period(rr, HOLDOUT_FROM, None))
            ent["verdict"] = bool(ent["all"].get("pass") and ent["split2"].get("pass") and ent["holdout"].get("pass"))
            res["markets"][mk][rule] = ent
    return res


def choose_cal_window(rows, candidates=(28, 56, None)) -> dict:
    """On the development period only (tier 1): the trailing window whose
    walk-forward calibration gives the lowest log-loss at the L10 rule,
    summed over the markets."""
    out = {}
    for w in candidates:
        tot = 0.0
        per = {}
        for mk in MARKETS:
            rr = [r for r in rows if r["market"] == mk and r["rule"] == "l10" and r["start"] < SPLIT2_FROM
                  and r["tier"] == 1]
            cal = calibrate_walk(rr, w)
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


def final_calibration(rows, rule: str, days, tier: int = 1) -> dict:
    """The production map per market: fitted on the last `days` of rows
    (every row when None)."""
    out = {}
    for mk in MARKETS:
        rr = [r for r in rows if r["market"] == mk and r["rule"] == rule and r["tier"] == tier]
        if not rr:
            continue
        last = max(r["start"] for r in rr)
        lo = _iso_shift(last, -days) if days else ""
        fit = [r for r in rr if r["start"] >= lo]
        if len(fit) >= CAL_MIN_ROWS:
            out[mk] = fit_calibration(fit)
    return out


def _ctx_group(r) -> str:
    if r.get("intl"):
        return "international event"
    if r.get("best_of") == 5:
        return "domestic best-of-five"
    return f"domestic best-of-{r.get('best_of')}"


def context_diag(rows, tier: int = 1) -> dict:
    """Mean actual vs mean projected (the mixture mean) and the hit rate by
    market x context x period, on the L10-line rows: where the projection
    runs high or low."""
    out = {}
    for name, lo, hi in PERIODS:
        for mk in MARKETS:
            rr = [r for r in period(rows, lo, hi) if r["market"] == mk and r["rule"] == "l10" and r["tier"] == tier]
            by = defaultdict(list)
            for r in rr:
                by[_ctx_group(r)].append(r)
                by["all"].append(r)
            for g, xs in by.items():
                a = statistics.fmean(x["actual"] for x in xs)
                m = statistics.fmean(x["mean"] for x in xs)
                out.setdefault(name, {}).setdefault(mk, {})[g] = {
                    "n": len(xs), "actual": round(a, 3), "proj_mean": round(m, 3),
                    "ratio": round(a / m, 3) if m else None,
                    "hit": round(sum(1 for x in xs if _hit(x)) / len(xs), 4)}
    return out


# ── sanity reads printed into the report ─────────────────────────────────────
def elo_logloss(P: Prepared, lo_iso: str, hi_iso: str, inter: bool = None) -> dict:
    ll, n, br = 0.0, 0, 0.0
    for t, a, b, ea, sa, it in P.elo.log:
        if not (lo_iso <= t < hi_iso) or (inter is not None and bool(it) != inter):
            continue
        if P.elo.games_before(a, t) >= 5 and P.elo.games_before(b, t) >= 5:
            p = min(0.999, max(0.001, ea))
            ll -= math.log(p) if sa else math.log(1 - p)
            br += (p - sa) ** 2
            n += 1
    return {"n": n, "logloss": round(ll / n, 5) if n else None, "brier": round(br / n, 5) if n else None}


# ── the report ───────────────────────────────────────────────────────────────
LABELS = {"kills_m12": "Kills Maps 1-2", "assists_m12": "Assists Maps 1-2", "deaths_m12": "Deaths Maps 1-2",
          "kills_m3": "Kills Map 3", "kills_m1": "Kills Map 1"}
RULE_LABEL = {"l10": "L10 line", "blend": "blend line", "szn": "season line"}


def _pc(x):
    return "—" if x is None else f"{100 * x:.1f}%"


def _row(mk, rule, s):
    if not s or not s.get("n"):
        return f"| {LABELS[mk]} | {RULE_LABEL[rule]} | 0 | | | | | | | |"
    c = s.get("criteria") or {}
    fails = [k for k, ok in c.items() if not ok]
    side = ""
    if s.get("one_sided"):
        side = " (one-sided: " + ("beats" if s.get("beats_naive_side") else "LOSES TO") + " the naive side)"
    return (f"| {LABELS[mk]} | {RULE_LABEL[rule]} | {s['n']:,} | **{s['mae']:.3f}** / {s['mae_l10']:.3f} / "
            f"{s['mae_szn']:.3f} | {_pc(s.get('hit_same'))} vs {_pc(s.get('l10_hit'))} | "
            f"{_pc(s.get('model_over_share'))} / {_pc(s.get('always_under'))}{side} | "
            f"{s['cal_slope']:.2f} ({s['cal_slope_over']:.2f}) | {s['brier']:.4f} vs {s['brier_l10']:.4f} | "
            f"{'PASS' if s.get('pass') else 'FAIL (' + ', '.join(fails) + ')'} |")


TABLE_HEAD = ("| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | "
              "model OVER share / always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |\n"
              "|---|---|---|---|---|---|---|---|---|")


def render_report(res: dict, extra: str = "") -> str:
    per = res.get("periods") or {}
    t1 = res["tiers"]["1"]
    lines_ = [f"# League of Legends model — walk-forward backtest ({res.get('model_version')})", "",
              f"Generated {res.get('generated')} by `backend/esports/lol/backtest.py` on the local Leaguepedia store. "
              f"Evaluated window {res['window'][0][:10]} → {res['window'][1][:10]}; development period to "
              f"{per.get('split2_from')}, the first out-of-sample split {per.get('split2_from')} → "
              f"{per.get('holdout_from')}, the held-out split from {per.get('holdout_from')}.", ""]
    lines_ += ["## Verdict per market (tier 1, the INTERFACE bar, each market on its own)", "",
               "PASS = MAE below the L10 average's, hit rate above the L10 lean's on the rows where the L10 leans, "
               "calibration slope of P(lean) in 0.8–1.25 and Brier no worse than the L10 rate — on the full "
               "walk-forward window AND on both out-of-sample splits.", "",
               "| market | L10 line (INTERFACE rule) | blend line | season line |", "|---|---|---|---|"]
    for mk in MARKETS:
        v = t1["markets"].get(mk) or {}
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
    for title, key in (("Full walk-forward window", "all"),
                       ("Held-out split (2026 split 3, playoffs, Worlds)", "holdout"),
                       ("First out-of-sample split (2026 split 2, MSI)", "split2"),
                       ("Last four weeks (informational)", "last4w"), ("Development period", "dev")):
        lines_ += [f"## {title} — tier 1", "", TABLE_HEAD]
        for mk in MARKETS:
            for rule in RULES:
                lines_.append(_row(mk, rule, ((t1["markets"].get(mk) or {}).get(rule) or {}).get(key)))
        lines_.append("")
    t2 = res["tiers"].get("2")
    if t2:
        for title, key in (("Full walk-forward window", "all"), ("Held-out split", "holdout")):
            lines_ += [f"## Tier 2 (informational) — {title}", "", TABLE_HEAD]
            for mk in MARKETS:
                for rule in RULES:
                    lines_.append(_row(mk, rule, ((t2["markets"].get(mk) or {}).get(rule) or {}).get(key)))
            lines_.append("")
    lines_ += ["MAE in bold is the model's (the published projection, the median); hit rates are the model's lean "
               "and the L10 lean on the same rows (the rows where the L10 leans; L10 ties are no lean); "
               "'always UNDER' is the naive side at the same lines. Probabilities are the walk-forward calibrated "
               "ones (each week mapped by a fit on earlier weeks only).", ""]
    cw = res.get("cal_window") or {}
    lines_ += ["## Calibration", "",
               f"Window chosen on the development period only (log-loss of the walk-forward calibrated P(lean), "
               f"L10 lines, tier 1, all markets): **{cw.get('chosen')}** "
               f"(scores: {json.dumps({k: v['total'] for k, v in (cw.get('scores') or {}).items()})}).", ""]
    for mk in MARKETS:
        v = (t1["markets"].get(mk) or {}).get("l10") or {}
        h = v.get("holdout") or {}
        rel = h.get("reliability") or {}
        lines_.append(f"- {LABELS[mk]}, held out, L10 lines (bin: n / stated / hit): " + "; ".join(
            f"{b}: {x['n']} / {100 * x['stated']:.1f} / {100 * x['hit']:.1f}" for b, x in rel.items()))
    pc = res.get("production_calibration") or {}
    lines_ += ["", "Production map candidates, fitted on the chosen window of rows at each line rule:", ""]
    for rule in RULES:
        lines_.append(f"- {RULE_LABEL[rule]}: " + ", ".join(f"{LABELS[m]} a={c['a']}, b={c['b']} (n {c['n']})"
                                                         for m, c in (pc.get(rule) or {}).items()))
    cx = res.get("context") or {}
    for key, title in (("all", "full window"), ("holdout", "held-out split")):
        d = cx.get(key) or {}
        if not d:
            continue
        lines_ += ["", f"## Where the projection runs high or low — {title} (tier 1, L10-line rows)", "",
                   "actual / projected mean (n, model hit rate). Above 1: the projection ran low.", "",
                   "| market | all | domestic best-of-one | domestic best-of-three | domestic best-of-five | "
                   "international event |", "|---|---|---|---|---|---|"]
        for mk in MARKETS:
            cells = []
            for g in ("all", "domestic best-of-1", "domestic best-of-3", "domestic best-of-five",
                      "international event"):
                e = (d.get(mk) or {}).get(g)
                cells.append(f"{e['ratio']:.3f} ({e['n']:,}, {100 * e['hit']:.1f}%)" if e and e.get("ratio") else "—")
            lines_.append(f"| {LABELS[mk]} | " + " | ".join(cells) + " |")
    fl = (res.get("fits") or [{}])[-1]
    dur = {k: fl.get("dur", {}).get(k) for k in ("a", "b", "c", "t", "e3", "median_min", "n")}
    disp = "; ".join(f"{s} {v.get('d')} / {v.get('s2')} / {v.get('bias')}" for s, v in (fl.get("disp") or {}).items())
    lines_ += ["", "## The fitted constants at the last refit", "",
               f"- Refit {fl.get('at')}: Elo temperature tau = {fl.get('tau')}, series-strength sd sigma_p = "
               f"{fl.get('sigma_p')}.",
               f"- Duration: {json.dumps(dur)}.",
               "- Dispersion d / series frailty variance s2 / residual bias: " + disp + ".",
               "- Elo next-game log-loss: " + "; ".join(f"{k} {v.get('logloss')} (n {v.get('n')})"
                                                       for k, v in (res.get('elo') or {}).items()) + ".",
               f"- Options: `{json.dumps(res.get('opts'), default=str)}`.", ""]
    return "\n".join(lines_)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", default=os.path.join("..", "analysis", "lol_backtest"))
    ap.add_argument("--end", default=None, help="evaluate series before this ISO date only (development)")
    ap.add_argument("--opts", default=None, help="JSON overrides of DEFAULT_OPTS")
    ap.add_argument("--elo", default=None, help="JSON EloBook overrides (k, k_new, league_k)")
    ap.add_argument("--env", default=None, help="JSON KillEnv overrides (n, k)")
    ap.add_argument("--tiers", default="1,2")
    ap.add_argument("--tag", default="")
    ap.add_argument("--notes", default=None, help="markdown placed after the verdict in report.md")
    ap.add_argument("--render-only", action="store_true",
                    help="re-render report.md from an existing metrics.json (with --notes); no walk")
    a = ap.parse_args(argv)
    tag = ("_" + a.tag) if a.tag else ""
    if a.render_only:
        with open(os.path.join(a.out, f"metrics{tag}.json"), encoding="utf-8") as fh:
            res = json.load(fh)
        extra = ""
        if a.notes and os.path.exists(a.notes):
            with open(a.notes, encoding="utf-8") as fh:
                extra = fh.read()
        with open(os.path.join(a.out, f"report{tag}.md"), "w", encoding="utf-8") as fh:
            fh.write(render_report(res, extra))
        return 0
    data = load(a.db)
    print(f"loaded {len(data['games'])} games, {len(data['pg'])} player-games, {len(data['series'])} series",
          flush=True)
    P = Prepared(data, elo_kw=json.loads(a.elo) if a.elo else None, env_kw=json.loads(a.env) if a.env else None)
    opts = json.loads(a.opts) if a.opts else {}
    tiers = tuple(int(x) for x in a.tiers.split(",") if x.strip())
    res_w = walk(P, opts, end=a.end, tiers=tiers)
    rows = res_w["rows"]
    choice = choose_cal_window(rows)
    w = None if choice["chosen"] == "all" else int(choice["chosen"])
    res = {"tiers": {str(t): report(rows, w, tier=t) for t in tiers}}
    res.update(generated=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
               model_version=model.MODEL_VERSION, opts=res_w["opts"], cal_window=choice,
               periods={"eval_from": EVAL_FROM, "split2_from": SPLIT2_FROM, "holdout_from": HOLDOUT_FROM,
                        "last4_from": LAST4_FROM, "end": a.end}, fits=res_w["fits"],
               window=[min((r["start"] for r in rows), default=None), max((r["start"] for r in rows), default=None)],
               elo={"dev": elo_logloss(P, EVAL_FROM, SPLIT2_FROM),
                    "dev_inter_league": elo_logloss(P, EVAL_FROM, SPLIT2_FROM, inter=True),
                    "split2": elo_logloss(P, SPLIT2_FROM, HOLDOUT_FROM),
                    "holdout": elo_logloss(P, HOLDOUT_FROM, "9999")},
               elo_kw=a.elo, env_kw=a.env)
    res["production_calibration"] = {r: final_calibration(rows, r, w) for r in RULES}
    res["context"] = context_diag(rows)
    os.makedirs(a.out, exist_ok=True)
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
    for t in tiers:
        for mk, v in res["tiers"][str(t)]["markets"].items():
            for rule in RULES:
                f, s2, h = v[rule]["all"], v[rule]["split2"], v[rule]["holdout"]
                print(f"t{t} {mk:11} {rule:5} n={f.get('n')} mae {f.get('mae')} vs l10 {f.get('mae_l10')} "
                      f"szn {f.get('mae_szn')} | hit {f.get('hit_same')} vs l10 {f.get('l10_hit')} | slope "
                      f"{f.get('cal_slope')} | brier {f.get('brier')} vs {f.get('brier_l10')} | PASS {f.get('pass')}"
                      f" || s2 n={s2.get('n')} {s2.get('pass')} | hold n={h.get('n')} hit {h.get('hit_same')} vs "
                      f"{h.get('l10_hit')} slope {h.get('cal_slope')} PASS {h.get('pass')}", flush=True)
    print("cal window", json.dumps(choice))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
