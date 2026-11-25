"""
CS2 walk-forward backtest (docs/models/INTERFACE.md; FREEZE_LOG 107/108), v2:
the Valorant and Dota 2 harnesses' structure applied to CS2.

THE QUESTION (the 11/03 rule for a new sport): is the model better than what
members saw on CS2 before it — the L10 lean and the L10 average — on hit rate
AND projection error, with calibration no worse? Only then is it shown.

WALK-FORWARD, NO LOOK-AHEAD.
  - Every evaluated match is cut at its FIRST MAP (the earlier of the listed
    start, the first map's begin_at and its first player row — v1's leak: 7.6%
    of map rows are stamped before their match's listed start), and the
    match's own rows are excluded from every history besides.
  - A player's rates, per-map KPR, form, HS%, role and won-round share come
    from his rows strictly before the cut; strength from a map Elo replayed up
    to the cut (never bo3's rank, which is today's); map pools from each
    team's maps in the POOL_DAYS before the cut.
  - The league reference rates (KPR, HS%, the role labels, the kills per
    won / lost round) come from rows before the match's ISO week.
  - Every v2 population constant — the Elo temperature tau, the series
    strength sd (best-of-three sweeps), the map closeness sd (scorelines), the
    NB dispersion and the shared form frailty (residuals of matches already
    scored, given their real scorelines) — is refitted every REFIT_DAYS on
    data that had finished SETTLE_DAYS before the refit.

THREE PROXY LINES (the L10-average line flatters a model that regresses to a
longer mean; a book's line knows the long run):
  l10    floor(L10 average) + 0.5          (the INTERFACE rule)
  blend  floor((L10 avg + season avg) / 2) + 0.5
  szn    floor(season avg) + 0.5           (season = the 180 days before)
The L10 lean is scored at the same lines on the same rows; L10 ties are no
lean; always-UNDER / always-OVER at the same lines are reported beside it.

CALIBRATION — the production rule (FREEZE_LOG 108): a logistic map of P(lean)
on its logit fitted on the CAL_DAYS (28) days before the cutoff. Walk-forward:
each week's rows use the map fitted on the 28 days of rows that settled before
that week (a weekly release refits it). Reported beside it, v1's form: each
out-of-sample split mapped by one fit on the 28 days before the split began.

PERIODS (v1's, kept so the versions compare).
  dev      EVAL_FROM -> SPLIT2_FROM   every structural choice was made here
  split2   SPLIT2_FROM -> HOLDOUT_FROM the earlier out-of-sample split
  holdout  HOLDOUT_FROM -> end         the held-out last three weeks

THE STRICT BAR (11/24): a market passes a line rule when the full window, the
earlier split and the held-out weeks each beat the L10 average on MAE and the
L10 lean on hit rate (same rows), with a calibration slope of P(lean) in
0.8-1.25 and Brier no worse than the L10 rate; it ships only when it passes
all three line rules.

Usage:
    cd backend
    py -3 -m esports.cs2.backtest --db esports/cs2/_data/cs2_prod2.sqlite --out ../analysis/cs2_backtest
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

MARKETS = ("kills_m1", "hs_m1", "kills_m12", "hs_m12")
RULES = ("l10", "blend", "szn")
TIERS = ("s", "a", "b")
EVAL_FROM = "2026-09-23"      # 28 days after the store began (2026-08-26), v1's warm-up
SPLIT2_FROM = "2026-10-13"
HOLDOUT_FROM = "2026-11-03"
MIN_PRIOR_MAPS = 10           # the population books post lines for
MIN_PRIOR_MATCHES = 5
POOL_DAYS = 60
REFIT_DAYS = 14
FIT_DAYS = 180
SETTLE_DAYS = 0.25            # a refit reads only what had finished: data stamped 6 h before it
SZN_DAYS = 180
CAL_DAYS = 28                 # the production calibration window (FREEZE_LOG 108)
CAL_MIN_ROWS = 150
HOLDOUT_DAYS = 21             # v1's split length

DEFAULT_OPTS = {"structure": "v2", "use_tau": True, "use_sigma_series": True, "use_sigma_map": True,
                "use_frailty": True, "gamma": model.OPP_GAMMA_V2, "form_weight": model.FORM_W, "use_maps": True,
                "disp_mult": 1.0}
V1_OPTS = {"structure": "v1", "use_tau": False, "use_sigma_series": False, "use_sigma_map": False,
           "use_frailty": False, "gamma": stats.ELO_OPP_GAMMA, "form_weight": model.FORM_W, "use_maps": True,
           "disp_mult": 1.0}


# ── data ─────────────────────────────────────────────────────────────────────
def _norm_iso(s):
    """bo3's '2026-11-24T14:38:23.000+00:00' -> '2026-11-24T14:38:23Z' (one
    sortable form for every comparison)."""
    if not s:
        return s
    try:
        d = _dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return s


def load(db: str) -> dict:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True) if os.path.exists(db) else sqlite3.connect(db)
    con.row_factory = sqlite3.Row

    def q(sql):
        return [dict(r) for r in con.execute(sql)]
    out = {"pm": q("select * from cs2_player_maps"), "maps": q("select * from cs2_maps"),
           "matches": q("select * from cs2_matches"),
           "shadow": q("select * from cs2_shadow") if _has(con, "cs2_shadow") else []}
    con.close()
    for r in out["pm"]:
        for k in ("kills", "deaths", "assists", "headshots", "first_kills", "first_deaths", "rounds", "number",
                  "match_id", "game_id", "player_id", "team_id", "opponent_id", "team_rounds", "opp_rounds"):
            if r.get(k) is not None:
                try:
                    r[k] = int(float(r[k]))
                except (TypeError, ValueError):
                    r[k] = None
        r["won"] = bool(int(float(r["won"]))) if r.get("won") not in (None, "") else None
        r["date"] = _norm_iso(r.get("date"))
        for k in ("kast", "adr", "rating"):
            if r.get(k) not in (None, ""):
                try:
                    r[k] = float(r[k])
                except (TypeError, ValueError):
                    r[k] = None
    for g in out["maps"]:
        for k in ("team1_id", "team2_id", "winner_team_id", "match_id", "number", "id", "team1_rounds",
                  "team2_rounds"):
            if g.get(k) not in (None, ""):
                g[k] = int(float(g[k]))
        g["begin_at"] = _norm_iso(g.get("begin_at"))
    for m in out["matches"]:
        m["start"] = _norm_iso(m.get("start"))
        for k in ("id", "team1_id", "team2_id", "team1_score", "team2_score", "bo_type"):
            if m.get(k) not in (None, ""):
                try:
                    m[k] = int(float(m[k]))
                except (TypeError, ValueError):
                    m[k] = None
    for s in out["shadow"]:
        s["start"] = _norm_iso(s.get("start"))
    return out


def _has(con, table) -> bool:
    return bool(con.execute("select 1 from sqlite_master where type='table' and name=?", (table,)).fetchone())


def half(x: float) -> float:
    """The nearest x.5."""
    return math.floor(x) + 0.5


def _iso_minus(iso: str, days: float) -> str:
    d = _dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return (d - _dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_shift(iso: str, days: float) -> str:
    return _iso_minus(iso, -days)


def proxy_line(l10avg: float, szn: float, rule: str = "l10") -> float:
    """The proxy line. "l10" (the INTERFACE default) sits on recent form, where
    any model that expects regression to a player's longer-run rate has an
    edge a real book line may not give; "blend" (the L10 and season averages
    halved) and "szn" put the line where a book that knows the long run would."""
    if rule == "szn":
        return half(szn)
    if rule == "blend":
        return half(0.5 * (l10avg + szn))
    return half(l10avg)


# ── the walk ─────────────────────────────────────────────────────────────────
class Prepared:
    """Everything the walk reads, indexed once."""

    def __init__(self, data: dict):
        self.pm = sorted((r for r in data["pm"] if r.get("date") and r.get("player_id") is not None),
                         key=lambda r: (r["date"], r.get("game_id") or 0))
        self.pm_t = [r["date"] for r in self.pm]
        self.maps = sorted((g for g in data["maps"] if g.get("begin_at")), key=lambda g: (g["begin_at"], g.get("id") or 0))
        self.maps_t = [g["begin_at"] for g in self.maps]
        self.elo = stats.EloBook().feed(self.maps)
        self.elo_log = stats.elo_log(self.maps, self.elo)
        self.totals = stats.team_game_totals(self.pm)
        self.by_player = defaultdict(list)
        for r in self.pm:
            self.by_player[r["player_id"]].append(r)
        self.by_player_t = {p: [r["date"] for r in rows] for p, rows in self.by_player.items()}
        self.by_match = defaultdict(list)
        for r in self.pm:
            self.by_match[r["match_id"]].append(r)
        self.matches = {m["id"]: m for m in data["matches"] if m.get("id") is not None}
        first_map = {}
        for g in self.maps:
            mid = g.get("match_id")
            if mid is not None and (mid not in first_map or g["begin_at"] < first_map[mid]):
                first_map[mid] = g["begin_at"]
        self.t0 = {}
        for mid, m in self.matches.items():
            cands = [x for x in (m.get("start"), first_map.get(mid)) if x]
            cands += [r["date"] for r in self.by_match.get(mid, [])]
            if cands:
                self.t0[mid] = min(cands)
        self.team_maps = defaultdict(list)                     # team -> [(iso, {map, won})]
        for g in self.maps:
            for t in (g.get("team1_id"), g.get("team2_id")):
                if t:
                    self.team_maps[t].append((g["begin_at"], {"map": g.get("map"), "won": g.get("winner_team_id") == t}))
        self.team_maps_t = {t: [x[0] for x in v] for t, v in self.team_maps.items()}

    def prior(self, pid, cut: str, mid) -> list:
        """His rows strictly before the cut, own match excluded, oldest first
        (stats.player_profile sorts what it needs)."""
        ts = self.by_player_t.get(pid) or []
        k = bisect.bisect_left(ts, cut)
        return [r for r in self.by_player[pid][:k] if r.get("match_id") != mid]

    def maps_window(self, lo: str, hi: str) -> list:
        return self.maps[bisect.bisect_left(self.maps_t, lo):bisect.bisect_left(self.maps_t, hi)]

    def team_pool(self, team, cut: str, pool: list, days: float = 90):
        ts = self.team_maps_t.get(team) or []
        hi = bisect.bisect_left(ts, cut)
        lo = bisect.bisect_left(ts, _iso_minus(cut, days))
        rows = [x for _, x in self.team_maps[team][lo:hi]]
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
        p = stats.p_map_tau(P.elo.at(m["team1_id"], t0), P.elo.at(m["team2_id"], t0), tau)
        out.append((p, (s1 + s2) == 2))
    return out


def scoreline_rows(P: Prepared, lo: str, hi: str, tau: float, cap: int = 2500) -> list:
    """(p_map of team1, team1 rounds, team2 rounds) for finished maps in [lo, hi)."""
    out = []
    for g in P.maps_window(lo, hi):
        a, b = g.get("team1_id"), g.get("team2_id")
        if not a or not b or g.get("team1_rounds") is None or g.get("team2_rounds") is None:
            continue
        p = stats.p_map_tau(P.elo.at(a, g["begin_at"]), P.elo.at(b, g["begin_at"]), tau)
        out.append((p, g["team1_rounds"], g["team2_rounds"]))
    if len(out) > cap:                       # evenly thinned, newest kept
        step = len(out) / cap
        out = [out[int(len(out) - 1 - i * step)] for i in range(cap)]
    return out


def refit(P: Prepared, at: str, resid: list, opts: dict) -> dict:
    lo = _iso_minus(at, FIT_DAYS)
    hi = _iso_minus(at, SETTLE_DAYS)
    tau = stats.fit_tau(P.elo_log, lo, hi, elo=P.elo) if opts.get("use_tau") else 1.0
    ss = stats.fit_sweep_sigma(sweep_pairs(P, lo, hi, tau)) if opts.get("use_sigma_series") else 0.0
    sm = stats.fit_sigma_map(scoreline_rows(P, lo, hi, tau), ss, model.scoreline_loglik) \
        if opts.get("use_sigma_map") else 0.0
    rr = [(k, y, mu) for (k, y, mu, d) in resid if lo <= d < hi]
    fd = stats.fit_dispersion(rr)
    d = fd.get("d") or stats.DEFAULT_DISPERSION_V2
    s2 = fd.get("s2")
    if s2 is None:
        s2 = stats.DEFAULT_FRAILTY
    if not opts.get("use_frailty"):
        s2, d = 0.0, (fd.get("d_nofrailty") or d)
    return {"at": at, "tau": round(tau, 4), "sigma_series": ss, "sigma_map": sm, "dispersion": d, "frailty": s2,
            "disp_fit": fd}


def walk(P: Prepared, opts: dict = None, start: str = EVAL_FROM, end: str = None, log_every: int = 200,
         rules=RULES, markets=MARKETS) -> dict:
    opts = {**DEFAULT_OPTS, **(opts or {})}
    order = sorted((mid for mid in P.t0 if P.by_match.get(mid)
                    and ((P.matches.get(mid) or {}).get("tier") or "") in TIERS), key=lambda mid: P.t0[mid])
    warm = [mid for mid in order if P.t0[mid] < start]
    todo = [mid for mid in order if P.t0[mid] >= start and (end is None or P.t0[mid] < end)]
    resid, rows_out, fits = [], [], []
    cur, next_refit = None, None
    refs_cache = {}
    t_start = time.time()
    for phase, mids in (("warm", warm), ("eval", todo)):
        if phase == "warm" and opts["structure"] == "v1":
            continue                                   # v1 reads no residuals
        for i, mid in enumerate(mids):
            t0 = P.t0[mid]
            if opts["structure"] != "v1" and (cur is None or t0 >= next_refit):
                anchor = t0[:10] + "T00:00:00Z"
                cur = refit(P, anchor, resid, opts)
                next_refit = _iso_shift(anchor, REFIT_DAYS)
                if phase == "eval":
                    fits.append({k: v for k, v in cur.items()})
            d0 = _dt.date.fromisoformat(t0[:10])
            monday = (d0 - _dt.timedelta(days=d0.weekday())).isoformat() + "T00:00:00Z"
            if monday not in refs_cache:
                refs_cache[monday] = stats.league_refs(P.pm[:bisect.bisect_left(P.pm_t, monday)])
            _score_match(P, mid, cur or {}, refs_cache[monday], opts, resid, rows_out if phase == "eval" else None,
                         rules, markets)
            if log_every and phase == "eval" and i % log_every == 0:
                print(f"  match {i}/{len(mids)} {t0[:10]} rows={len(rows_out)} {time.time() - t_start:.0f}s",
                      flush=True)
    return {"rows": rows_out, "fits": fits, "opts": opts,
            "refs_last": {k: v for k, v in (refs_cache[max(refs_cache)] if refs_cache else {}).items()
                          if k in ("kpr", "hs_pct", "round", "by_role", "win_ratio", "loss_ratio", "dispersion")}}


def _score_match(P: Prepared, mid, fit: dict, refs: dict, opts: dict, resid: list, out, rules, markets):
    t0 = P.t0[mid]
    m = P.matches.get(mid) or {}
    rows_m = P.by_match.get(mid) or []
    bo = int(m.get("bo_type") or 1)
    by_pl = defaultdict(dict)
    for r in rows_m:
        by_pl[r["player_id"]][r.get("number")] = r
    v1 = opts["structure"] == "v1"
    gamma = opts.get("gamma") or 0.0
    pool = None
    pools = {}
    for pid, gs in by_pl.items():
        if 1 not in gs:
            continue
        r1 = gs[1]
        team, opp = r1.get("team_id"), r1.get("opponent_id")
        prior = P.prior(pid, t0, mid)
        if len(prior) < MIN_PRIOR_MAPS:
            continue
        prof = stats.player_profile(prior, prior, None, refs, totals=P.totals, elo=P.elo)
        r_t, r_o = P.elo.at(team, t0), P.elo.at(opp, t0)
        if v1:
            p = stats.p_map_elo(r_t, r_o)
        else:
            p = stats.p_map_tau(r_t, r_o, fit.get("tau", 1.0))
        opp_f = stats.opponent_factor_elo(r_o, prof.get("ref_elo") or stats.ELO_BASE, gamma) if gamma else 1.0
        mp = None
        if opts.get("use_maps", True):
            if pool is None:
                pool = stats.active_pool([g for g in P.maps_window(_iso_minus(t0, POOL_DAYS), t0)
                                          if g.get("match_id") != mid])
            for t in (team, opp):
                if t not in pools:
                    pools[t] = P.team_pool(t, t0, pool)
            if pools[team] and pools[opp]:
                mp = stats.likely_maps(pools[team], pools[opp], pool)
        kpr_avg, kpr_eff = model._kpr_eff(prof, refs, opts["form_weight"])
        by_map = prof.get("kpr_by_map") or {}
        raw = prof.get("kpr_raw") or kpr_avg
        A, B, _, _, _ = model.round_rates(prof, refs, kpr_eff * opp_f)

        def mf_of(mapname):
            if mapname is not None and mapname in by_map and raw:
                return (by_map[mapname].get("kpr") or raw) / raw
            return 1.0
        # residuals given the real scorelines (dispersion / frailty for later fits)
        mu_real = {}
        for num, r in gs.items():
            if r.get("team_rounds") is None or r.get("opp_rounds") is None or not isinstance(r.get("kills"), int):
                continue
            if max(r["team_rounds"], r["opp_rounds"]) < 13:
                continue
            mu = mf_of(r.get("map")) * (A * r["team_rounds"] + B * r["opp_rounds"])
            mu_real[num] = mu
            if not v1:
                resid.append(((mid, pid), r["kills"], mu, t0))
        if out is None:
            continue
        hs = prof.get("hs_pct") or refs.get("hs_pct") or 0.5
        if v1:
            disp = (refs.get("dispersion") or model.DEFAULT_DISPERSION) * opts.get("disp_mult", 1.0)
            pm = model.v1_pmfs(prof, refs=refs, map_probs=mp, dispersion=disp, form_weight=opts["form_weight"],
                               p_map=p, opp_factor=opp_f)
            pm = {"m1": pm["m1"], "m12": pm["m12"]}
        else:
            mix = [(pr_, mf_of(mm)) for mm, pr_ in (mp or {None: 1.0}).items()]
            pm = model.kill_pmfs(A, B, p_map=p, map_mix=mix, sigma_series=fit.get("sigma_series", 0.0),
                                 sigma_map=fit.get("sigma_map", 0.0),
                                 dispersion=fit.get("dispersion", stats.DEFAULT_DISPERSION_V2) * opts.get("disp_mult", 1.0),
                                 frailty=fit.get("frailty", 0.0))
        thinned = {}
        for market in markets:
            stat, nums = stats.MARKET_STAT[market]
            if len(nums) > 1 and bo < 3:
                continue
            got = {n: gs[n].get(stat) for n in nums if n in gs and isinstance(gs[n].get(stat), int)}
            if len(got) < len(nums):
                continue
            actual = sum(got.values())
            vals_all = stats.match_values(prior, market)
            if len(vals_all) < MIN_PRIOR_MATCHES:
                continue
            l10 = [v["value"] for v in vals_all[:10]]
            lo_szn = _iso_minus(t0, SZN_DAYS)
            szn_vals = [v["value"] for v in vals_all if (v["date"] or "") >= lo_szn] or l10
            l10avg, szn = statistics.fmean(l10), statistics.fmean(szn_vals)
            key = "m12" if len(nums) > 1 else "m1"
            if stat == "headshots":
                if key not in thinned:
                    thinned[key] = model.thin(pm[key], hs)
                pmf = thinned[key]
            else:
                pmf = pm[key]
            mk_known = sum(mu_real.get(n, float("nan")) for n in nums) * (hs if stat == "headshots" else 1.0)
            base = {"match_id": mid, "start": t0, "tier": m.get("tier"), "bo": bo, "player_id": pid,
                    "player": r1.get("nickname"), "market": market, "actual": actual, "l10avg": round(l10avg, 3),
                    "szn": round(szn, 3), "p_map": round(p, 4), "opp_f": round(opp_f, 4),
                    "n_prior": len(prior), "mu_known": None if mk_known != mk_known else round(mk_known, 3),
                    "rounds": sum((gs[n].get("team_rounds") or 0) + (gs[n].get("opp_rounds") or 0) for n in nums),
                    "won_maps": sum(1 for n in nums if gs[n].get("won"))}
            seen = {}
            for rule in rules:
                line = proxy_line(l10avg, szn, rule)
                if line not in seen:
                    seen[line] = model._price(pmf, market, line, calib={})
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
    """Logistic fit of hit ~ a + b·logit(p_lean) (moves confidence, never the side)."""
    return fit_logistic([_logit(r["p_lean"]) for r in rows], [1.0 if _hit(r) else 0.0 for r in rows])


def _apply_cal(r, cal):
    pl = model.calibrated(r["p_lean"], cal) if cal else r["p_lean"]
    return dict(r, p_lean_raw=r["p_lean"], p_lean=pl, p_over=pl if r["lean"] == "OVER" else 1.0 - pl,
                cal_a=(cal or {}).get("a"), cal_b=(cal or {}).get("b"))


def calibrate_walk(rows, window_days=CAL_DAYS) -> list:
    """Each week's rows get the map fitted on the rows that settled before the
    week, within `window_days` (all earlier rows when None); weeks with fewer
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
        hi = bisect.bisect_left(starts, _iso_minus(wk_iso, SETTLE_DAYS))
        lo = 0 if window_days is None else bisect.bisect_left(starts, _iso_minus(wk_iso, window_days))
        fit_rows = rows[lo:hi]
        cal = fit_calibration(fit_rows) if len(fit_rows) >= CAL_MIN_ROWS else None
        out += [_apply_cal(r, cal) for r in weeks[wk]]
    return out


def calibrate_cutoff(rows, lo: str, hi: str, window_days: int = CAL_DAYS) -> tuple:
    """v1's form: the rows in [lo, hi) mapped by ONE fit on the window_days of
    rows before lo. (rows, the map)."""
    fit = [r for r in rows if _iso_minus(lo, window_days) <= r["start"] < lo]
    cal = fit_calibration(fit) if len(fit) >= CAL_MIN_ROWS else None
    return [_apply_cal(r, cal) for r in rows if lo <= r["start"] < hi], cal


def logloss(rows) -> float:
    s = 0.0
    for r in rows:
        p = min(0.999, max(0.001, r["p_lean"]))
        s -= math.log(p) if _hit(r) else math.log(1 - p)
    return s / len(rows) if rows else None


def summarize(rows) -> dict:
    """Every figure for a set of rows (probabilities as given: calibrated when
    a calibration ran)."""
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
    known = [r for r in rows if r.get("mu_known") is not None]
    if known:
        out["actual_over_known_mean"] = round(sum(r["actual"] for r in known) / (sum(r["mu_known"] for r in known) or 1), 4)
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


def report(rows, holdout_from: str = HOLDOUT_FROM, split2_from: str = SPLIT2_FROM, markets=MARKETS) -> dict:
    res = {"markets": {}}
    for mk in markets:
        res["markets"][mk] = {}
        for rule in RULES:
            rr = [r for r in rows if r["market"] == mk and r["rule"] == rule]
            if not rr:
                continue
            cal = calibrate_walk(rr, CAL_DAYS)
            ent = {"all": summarize(cal), "dev": summarize(period(cal, None, split2_from)),
                   "split2": summarize(period(cal, split2_from, holdout_from)),
                   "holdout": summarize(period(cal, holdout_from, None)),
                   "all_raw": summarize(rr), "dev_raw": summarize(period(rr, None, split2_from)),
                   "split2_raw": summarize(period(rr, split2_from, holdout_from)),
                   "holdout_raw": summarize(period(rr, holdout_from, None))}
            s2c, s2map = calibrate_cutoff(rr, split2_from, holdout_from)
            hoc, homap = calibrate_cutoff(rr, holdout_from, "9999")
            ent["split2_cutoff"] = dict(summarize(s2c), cal=s2map)
            ent["holdout_cutoff"] = dict(summarize(hoc), cal=homap)
            ent["verdict"] = bool(ent["all"].get("pass") and ent["split2"].get("pass") and ent["holdout"].get("pass"))
            res["markets"][mk][rule] = ent
        res["markets"][mk]["strict"] = all((res["markets"][mk].get(rule) or {}).get("verdict") for rule in RULES)
    return res


def final_calibration(rows, rule: str, days=CAL_DAYS, end: str = None, markets=MARKETS) -> dict:
    """The production map per market: fitted on the last `days` of rows."""
    out = {}
    for mk in markets:
        rr = [r for r in rows if r["market"] == mk and r["rule"] == rule]
        if not rr:
            continue
        last = end or max(r["start"] for r in rr)
        lo = _iso_minus(last, days) if days else ""
        fit = [r for r in rr if r["start"] >= lo]
        if len(fit) >= CAL_MIN_ROWS:
            out[mk] = fit_calibration(fit)
    return out


def elo_check(P: Prepared, lo: str, hi: str, tau: float = 1.0) -> dict:
    ll, n = 0.0, 0
    for t, a, b, ea, sa in P.elo_log:
        if lo <= t < hi and P.elo.maps_before(a, t) >= 5 and P.elo.maps_before(b, t) >= 5:
            x = _logit(ea) * tau
            p = min(0.999, max(0.001, 1 / (1 + math.exp(-x))))
            ll -= math.log(p) if sa else math.log(1 - p)
            n += 1
    return {"n": n, "logloss": round(ll / n, 5) if n else None}


def scoreline_check(P: Prepared, lo: str, hi: str, fits: list) -> dict:
    """Observed vs modelled map scorelines over [lo, hi) at each map's
    (tau-scaled) Elo chance and the fit in force: overtime share, mean rounds,
    share of maps won by 8+ rounds."""
    import numpy as np
    tr_, or_ = model._scen_arrays()
    obs = {"n": 0, "ot": 0, "rounds": 0.0, "stomp": 0}
    pred = {"ot": 0.0, "rounds": 0.0, "stomp": 0.0}
    pred0 = {"ot": 0.0, "rounds": 0.0, "stomp": 0.0}
    fits = sorted(fits, key=lambda f: f["at"])
    ats = [f["at"] for f in fits]
    for g in P.maps_window(lo, hi):
        a, b = g.get("team1_id"), g.get("team2_id")
        tr, orr = g.get("team1_rounds"), g.get("team2_rounds")
        if not a or not b or tr is None or orr is None or (tr, orr) not in model._SCEN_INDEX:
            continue
        i = bisect.bisect_right(ats, g["begin_at"]) - 1
        if i < 0:
            continue
        f = fits[i]
        p = stats.p_map_tau(P.elo.at(a, g["begin_at"]), P.elo.at(b, g["begin_at"]), f["tau"])
        obs["n"] += 1
        obs["ot"] += 1 if tr + orr > 24 else 0
        obs["rounds"] += tr + orr
        obs["stomp"] += 1 if abs(tr - orr) >= 8 else 0
        for tgt, sm in ((pred, f["sigma_map"]), (pred0, 0.0)):
            W, PP = model.scenario_weights(p, f["sigma_series"], sm)
            c = W @ PP
            tgt["ot"] += float(c[tr_ + or_ > 24].sum())
            tgt["rounds"] += float((c * (tr_ + or_)).sum())
            tgt["stomp"] += float(c[np.abs(tr_ - or_) >= 8].sum())
    n = obs["n"] or 1
    return {"n": obs["n"],
            "observed": {"ot_share": round(obs["ot"] / n, 4), "mean_rounds": round(obs["rounds"] / n, 3),
                         "stomp_share": round(obs["stomp"] / n, 4)},
            "model": {k: round(v / n, 4) for k, v in pred.items()},
            "model_no_closeness_draw": {k: round(v / n, 4) for k, v in pred0.items()}}


# ── books' real lines (11/23 onward) ─────────────────────────────────────────
def real_lines(data: dict, P: Prepared, fits: list, opts: dict) -> dict:
    """The graded shadow rows (real PrizePicks / Underdog / Sleeper lines),
    re-priced walk-forward by this run's structure and fit, against the 11/23
    skeleton's lean (as logged) and the L10 lean at the same line. The log
    kept no match id: a row joins the player's match nearest the book's start
    (-3 h / +8 h)."""
    opts = {**DEFAULT_OPTS, **(opts or {})}
    fits = sorted(fits or [], key=lambda f: f["at"])
    ats = [f["at"] for f in fits]
    teams_of, matches_of = {}, defaultdict(list)
    for mid, rows in P.by_match.items():
        t0 = P.t0.get(mid)
        for r in rows:
            if r.get("number") == 1 and t0:
                teams_of[(mid, r["player_id"])] = (r.get("team_id"), r.get("opponent_id"))
                matches_of[r["player_id"]].append((t0, mid))

    def _ts(iso):
        return _dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    out = {"n": 0, "model_hit": 0, "skeleton_hit": 0, "l10_n": 0, "l10_hit": 0, "by_market": {}}
    refs_by_day = {}
    for s in data.get("shadow") or []:
        if s.get("result") not in ("W", "L") or not s.get("player_id") or not s.get("start"):
            continue
        mk = s.get("market")
        if mk not in MARKETS:
            continue
        pid = int(float(s["player_id"]))
        st = _ts(s["start"])
        cands = [(abs(_ts(t) - st), t, mid) for t, mid in matches_of.get(pid, []) if -3 * 3600 <= _ts(t) - st <= 8 * 3600]
        if not cands:
            continue
        _, ms, mid = min(cands)
        line, actual = float(s["line"]), float(s["actual"])
        day = ms[:10] + "T00:00:00Z"
        if day not in refs_by_day:
            refs_by_day[day] = stats.league_refs(P.pm[:bisect.bisect_left(P.pm_t, day)])
        refs = refs_by_day[day]
        prior = P.prior(pid, ms, mid)
        if len(prior) < MIN_PRIOR_MAPS:
            continue
        team, opp = teams_of[(mid, pid)]
        prof = stats.player_profile(prior, prior, None, refs, totals=P.totals, elo=P.elo)
        r_team, r_opp = P.elo.at(team, ms), P.elo.at(opp, ms)
        gamma = opts.get("gamma") or 0.0
        opp_f = stats.opponent_factor_elo(r_opp, prof.get("ref_elo") or stats.ELO_BASE, gamma) if gamma else 1.0
        if opts["structure"] == "v1":
            pr = model.project(prof, mk, line, refs=refs, p_map=stats.p_map_elo(r_team, r_opp), opp_factor=opp_f,
                               form_weight=opts["form_weight"], calib={}, structure="v1",
                               dispersion=refs.get("dispersion") or model.DEFAULT_DISPERSION)
        else:
            i = bisect.bisect_right(ats, ms) - 1
            f = fits[i] if i >= 0 else (fits[0] if fits else {})
            pr = model.project(prof, mk, line, refs=refs, p_map=stats.p_map_tau(r_team, r_opp, f.get("tau", 1.0)),
                               opp_factor=opp_f, form_weight=opts["form_weight"], calib={}, structure="v2",
                               sigma_series=f.get("sigma_series"), sigma_map=f.get("sigma_map"),
                               dispersion=f.get("dispersion"), frailty=f.get("frailty"))
        vals = [v["value"] for v in stats.match_values(prior, mk)][:10]
        over10, under10 = sum(1 for v in vals if v > line), sum(1 for v in vals if v < line)
        went_over = actual > line
        b = out["by_market"].setdefault(mk, {"n": 0, "model_hit": 0, "skeleton_hit": 0, "l10_n": 0, "l10_hit": 0})
        for d in (out, b):
            d["n"] += 1
            d["model_hit"] += 1 if (pr["lean"] == "OVER") == went_over else 0
            d["skeleton_hit"] += 1 if (s["lean"] == "OVER") == went_over else 0
            if over10 != under10:
                d["l10_n"] += 1
                d["l10_hit"] += 1 if (over10 > under10) == went_over else 0
    return out


# ── the report ───────────────────────────────────────────────────────────────
LABELS = {"kills_m1": "Kills Map 1", "hs_m1": "Headshots Map 1", "kills_m12": "Kills Maps 1-2",
          "hs_m12": "Headshots Maps 1-2"}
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
    lines_ = [f"# CS2 model — walk-forward backtest ({res.get('model_version')})", "",
              f"Generated {res.get('generated')} by `backend/esports/cs2/backtest.py` on a read-only copy of the "
              f"production store. Evaluated window {(res['window'][0] or '')[:10]} → {(res['window'][1] or '')[:10]}; "
              f"development period to {per.get('split2_from')}, the earlier out-of-sample split "
              f"{per.get('split2_from')} → {per.get('holdout_from')}, the held-out last three weeks from "
              f"{per.get('holdout_from')}.", ""]
    lines_ += ["## Verdict per market (the strict bar, each market on its own)", "",
               "PASS at a line rule = MAE below the L10 average's, hit rate above the L10 lean's on the rows where "
               "the L10 leans, calibration slope of P(lean) in 0.8–1.25 and Brier no worse than the L10 rate — on "
               "the full walk-forward window AND the earlier split AND the held-out weeks. A market ships only when "
               "it passes at all three line rules.", "",
               "| market | L10 line (INTERFACE rule) | blend line | season line | strict |", "|---|---|---|---|---|"]
    for mk in MARKETS:
        v = res["markets"].get(mk) or {}
        cells = []
        for rule in RULES:
            e = v.get(rule) or {}
            cells.append(("**PASS**" if e.get("verdict") else "FAIL") +
                         f" (all {'✓' if (e.get('all') or {}).get('pass') else '✗'}, split2 "
                         f"{'✓' if (e.get('split2') or {}).get('pass') else '✗'}, holdout "
                         f"{'✓' if (e.get('holdout') or {}).get('pass') else '✗'})")
        lines_.append(f"| {LABELS[mk]} | " + " | ".join(cells) + f" | {'**PASS**' if v.get('strict') else 'FAIL'} |")
    lines_ += ["", extra.strip(), ""] if extra else [""]
    for title, key in (("Full walk-forward window", "all"), ("Held-out last three weeks", "holdout"),
                       ("Earlier out-of-sample split", "split2"), ("Development period", "dev")):
        lines_ += [f"## {title}", "", TABLE_HEAD]
        for mk in MARKETS:
            for rule in RULES:
                lines_.append(_row(mk, rule, ((res["markets"].get(mk) or {}).get(rule) or {}).get(key)))
        lines_.append("")
    lines_ += ["MAE in bold is the model's (the published projection, the median); hit rates are the model's lean "
               "and the L10 lean on the same rows (the rows where the L10 leans; L10 ties are no lean); "
               "'always UNDER / OVER' is the naive side at the same lines. Probabilities are the walk-forward "
               "calibrated ones (each week mapped by a fit on the 28 days before it, the production rule).", ""]
    lines_ += ["## Calibration", "",
               "Raw slope of P(lean) (before any map) and the calibrated slope under v1's form (each split mapped "
               "by one fit on the 28 days before it began):", "",
               "| market | line rule | raw: dev / split2 / holdout | v1-form calibrated: split2 / holdout |",
               "|---|---|---|---|"]
    for mk in MARKETS:
        for rule in RULES:
            e = (res["markets"].get(mk) or {}).get(rule) or {}
            raw = " / ".join(f"{(e.get(k) or {}).get('cal_slope', float('nan')):.2f}"
                             for k in ("dev_raw", "split2_raw", "holdout_raw"))
            cut = " / ".join(f"{(e.get(k) or {}).get('cal_slope', float('nan')):.2f}"
                             for k in ("split2_cutoff", "holdout_cutoff"))
            lines_.append(f"| {LABELS[mk]} | {RULE_LABEL[rule]} | {raw} | {cut} |")
    lines_.append("")
    for mk in MARKETS:
        v = (res["markets"].get(mk) or {}).get("l10") or {}
        rel = (v.get("holdout") or {}).get("reliability") or {}
        lines_.append(f"- {LABELS[mk]}, held out, L10 lines (bin: n / stated / hit): " + "; ".join(
            f"{b}: {x['n']} / {100 * x['stated']:.1f} / {100 * x['hit']:.1f}" for b, x in rel.items()))
    pc = res.get("production_calibration") or {}
    calib_name = "model.CALIB" if res.get("model_version") == model.V1_MODEL_VERSION else "model.CALIB_V2"
    lines_ += ["", f"Production map candidates (`{calib_name}`), fitted on the last 28 days of rows at each line rule:",
               ""]
    for rule in RULES:
        lines_.append(f"- {RULE_LABEL[rule]}: " + ", ".join(f"{LABELS[m]} a={c['a']}, b={c['b']} (n {c['n']})"
                                                         for m, c in (pc.get(rule) or {}).items()))
    fl = (res.get("fits") or [{}])[-1]
    rl = res.get("real_lines") or {}
    lines_ += ["", "## The fitted constants at the last refit", ""]
    if fl:
        lines_ += [f"- Refit {fl.get('at')}: Elo temperature tau = {fl.get('tau')}, series-strength sd = "
                   f"{fl.get('sigma_series')}, map-closeness sd = {fl.get('sigma_map')}, NB dispersion d = "
                   f"{fl.get('dispersion')}, shared frailty variance s2 = {fl.get('frailty')} "
                   f"(residual bias {(fl.get('disp_fit') or {}).get('bias')}, pairs {(fl.get('disp_fit') or {}).get('pairs')})."]
    lines_ += [f"- League refs at the last week: `{json.dumps(res.get('refs_last'), default=str)[:900]}`.",
               "- Elo next-map log-loss (both teams 5+ maps): " + "; ".join(
                   f"{k} {v.get('logloss')} (n {v.get('n')})" for k, v in (res.get('elo') or {}).items()) + ".",
               f"- Scorelines, development period (observed vs model): `{json.dumps(res.get('scorelines'))}`.",
               f"- Real lines (graded 11/23 shadow rows, re-priced): `{json.dumps(rl)}`.",
               f"- Options: `{json.dumps(res.get('opts'))}`.", ""]
    return "\n".join(lines_)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", default=os.path.join("..", "analysis", "cs2_backtest"))
    ap.add_argument("--end", default=None, help="evaluate matches before this ISO date only (development)")
    ap.add_argument("--opts", default=None, help="JSON overrides of DEFAULT_OPTS")
    ap.add_argument("--v1", action="store_true", help="score cs2-2026.11.24-v1 (V1_OPTS) in this harness")
    ap.add_argument("--tag", default="")
    ap.add_argument("--notes", default=None, help="markdown placed after the verdict in report.md")
    ap.add_argument("--no-real", action="store_true")
    a = ap.parse_args(argv)
    data = load(a.db)
    print(f"loaded {len(data['pm'])} player-maps, {len(data['maps'])} maps, {len(data['matches'])} matches", flush=True)
    opts = {**(V1_OPTS if a.v1 else DEFAULT_OPTS), **(json.loads(a.opts) if a.opts else {})}
    P = Prepared(data)
    res_w = walk(P, opts, end=a.end)
    rows = res_w["rows"]
    res = report(rows)
    last_tau = (res_w["fits"] or [{}])[-1].get("tau", 1.0)
    res.update(generated=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
               model_version=model.V1_MODEL_VERSION if opts["structure"] == "v1" else model.V2_MODEL_VERSION,
               opts=res_w["opts"], fits=res_w["fits"], refs_last=res_w["refs_last"],
               periods={"eval_from": EVAL_FROM, "split2_from": SPLIT2_FROM, "holdout_from": HOLDOUT_FROM, "end": a.end},
               window=[min((r["start"] for r in rows), default=None), max((r["start"] for r in rows), default=None)],
               elo={"dev": elo_check(P, EVAL_FROM, SPLIT2_FROM, last_tau),
                    "split2": elo_check(P, SPLIT2_FROM, HOLDOUT_FROM, last_tau),
                    "holdout": elo_check(P, HOLDOUT_FROM, "9999", last_tau)})
    if opts["structure"] != "v1" and res_w["fits"]:
        res["scorelines"] = scoreline_check(P, EVAL_FROM, a.end or SPLIT2_FROM, res_w["fits"])
    res["production_calibration"] = {r: final_calibration(rows, r) for r in RULES}
    res["real_lines"] = None if a.no_real else real_lines(data, P, res_w["fits"], opts)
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
            e = v.get(rule) or {}
            f, s, h, d = e.get("all") or {}, e.get("split2") or {}, e.get("holdout") or {}, e.get("dev") or {}
            print(f"{mk:9} {rule:5} n={f.get('n')} mae {f.get('mae')} vs l10 {f.get('mae_l10')} | hit {f.get('hit_same')}"
                  f" vs {f.get('l10_hit')} | slope {f.get('cal_slope')} raw {(e.get('all_raw') or {}).get('cal_slope')}"
                  f" | brier {f.get('brier')} vs {f.get('brier_l10')} | ll {f.get('logloss')} | PASS {f.get('pass')}"
                  f" || dev slope {d.get('cal_slope')} raw {(e.get('dev_raw') or {}).get('cal_slope')} ll {d.get('logloss')}"
                  f" mean {d.get('mean_proj_mean')} vs {d.get('mean_actual')}"
                  f" || s2 slope {s.get('cal_slope')} PASS {s.get('pass')} || hold slope {h.get('cal_slope')}"
                  f" PASS {h.get('pass')}", flush=True)
        print(f"{mk:9} STRICT {v.get('strict')}", flush=True)
    print("fits", json.dumps([{k: f.get(k) for k in ('at', 'tau', 'sigma_series', 'sigma_map', 'dispersion', 'frailty')}
                              for f in res_w["fits"]]))
    print("real lines:", json.dumps(res["real_lines"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
