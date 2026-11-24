"""
CS2 walk-forward backtest (docs/models/INTERFACE.md; FREEZE_LOG 107).

THE QUESTION (the 11/03 rule for a new sport): is the model better than what
members saw on CS2 before it — the L10 lean and the L10 average — on hit rate
AND projection error, with calibration no worse? Only then is it shown.

WALK-FORWARD, NO LOOK-AHEAD. For every finished match in the window, every
player's projection is built from rows strictly before the match start:
  - his per-map rows (KPR, per-map KPR, form, HS%, role) before the match;
  - the league reference rates from rows before the match's ISO week;
  - strength from a map Elo replayed up to the match (stats.EloBook) — NOT
    bo3's rank, which is today's rank and would leak the future;
  - map pools from each team's maps in the POOL_DAYS before the match.
The line is a PROXY (books' lines for 11/23 onward are scored separately, see
`real_lines`): the prior-10 average of the market rounded to the nearest x.5,
where the L10 lean is informative (the stats are right-skewed, so the mean sits
above most outcomes).

Pass bar per market (INTERFACE.md): MAE below the L10 average's, hit rate above
the L10 lean's at the proxy lines, calibration slope 0.8–1.25 and Brier no
worse than the L10 rate. Calibration (a, b) is fitted on the period before
HOLDOUT_DAYS and every figure is also reported on the held-out last stretch.

Usage:
    cd backend
    py -3 -m esports.cs2.backtest --db PATH.sqlite --out ../analysis/cs2_backtest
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
MIN_PRIOR_MAPS = 10           # the population books post lines for
MIN_PRIOR_MATCHES = 5
POOL_DAYS = 60
WARMUP_DAYS = 28              # store history before the first evaluated match
HOLDOUT_DAYS = 21
TIERS = ("s", "a", "b")


# ── data ─────────────────────────────────────────────────────────────────────
def load(db: str) -> dict:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row

    def q(sql):
        return [dict(r) for r in con.execute(sql)]
    out = {"pm": q("select * from cs2_player_maps"), "maps": q("select * from cs2_maps"),
           "matches": q("select * from cs2_matches"),
           "shadow": q("select * from cs2_shadow") if _has(con, "cs2_shadow") else []}
    con.close()
    for r in out["pm"]:
        for k in ("kills", "deaths", "assists", "headshots", "first_kills", "first_deaths", "rounds", "number",
                  "match_id", "game_id", "player_id", "team_id", "opponent_id"):
            if r.get(k) is not None:
                try:
                    r[k] = int(float(r[k]))
                except (TypeError, ValueError):
                    r[k] = None
        r["won"] = bool(int(float(r["won"]))) if r.get("won") not in (None, "") else None
        for k in ("kast", "adr", "rating"):
            if r.get(k) not in (None, ""):
                try:
                    r[k] = float(r[k])
                except (TypeError, ValueError):
                    r[k] = None
    for g in out["maps"]:
        for k in ("team1_id", "team2_id", "winner_team_id", "match_id", "number", "id"):
            if g.get(k) not in (None, ""):
                g[k] = int(float(g[k]))
    return out


def _has(con, table) -> bool:
    return bool(con.execute("select 1 from sqlite_master where type='table' and name=?", (table,)).fetchone())


def half(x: float) -> float:
    """The nearest x.5."""
    return math.floor(x) + 0.5


def _iso_minus(iso: str, days: float) -> str:
    d = _dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return (d - _dt.timedelta(days=days)).isoformat()


# ── the walk ─────────────────────────────────────────────────────────────────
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


def walk(data: dict, start: str = None, form_weight: float = model.FORM_W, gamma: float = stats.ELO_OPP_GAMMA,
         disp_mult: float = 1.0, use_maps: bool = True, markets=MARKETS, log_every: int = 200,
         line_rule: str = "l10") -> list:
    pm = sorted((r for r in data["pm"] if r.get("date") and r.get("player_id") is not None),
                key=lambda r: r["date"])
    elo = stats.EloBook().feed(data["maps"])
    totals = stats.team_game_totals(pm)
    by_player = defaultdict(list)
    for r in pm:
        by_player[r["player_id"]].append(r)
    pdates = {p: [r["date"] for r in rows] for p, rows in by_player.items()}
    by_match = defaultdict(list)
    for r in pm:
        by_match[r["match_id"]].append(r)
    maps_sorted = sorted((g for g in data["maps"] if g.get("begin_at")), key=lambda g: g["begin_at"])
    map_dates = [g["begin_at"] for g in maps_sorted]
    team_maps = defaultdict(list)                     # team -> [(iso, {map, won})]
    for g in maps_sorted:
        for t in (g.get("team1_id"), g.get("team2_id")):
            if t:
                team_maps[t].append((g["begin_at"], {"map": g.get("map"), "won": g.get("winner_team_id") == t}))
    pm_dates = [r["date"] for r in pm]

    first = pm[0]["date"] if pm else None
    start = start or (_iso_minus(first, -WARMUP_DAYS) if first else None)
    matches = sorted((m for m in data["matches"] if m.get("start") and m["start"] >= start
                      and (m.get("tier") or "") in TIERS and by_match.get(int(float(m["id"])))),
                     key=lambda m: m["start"])
    refs_cache = {}
    out = []
    t0 = time.time()
    for i, m in enumerate(matches):
        mid = int(float(m["id"]))
        rows_m = by_match[mid]
        # THE CUTOFF IS THE MATCH'S FIRST MAP, NOT ITS SCHEDULED START: 7.6% of
        # stored map rows (3,010 of 39,489 on 11/24) are timestamped minutes
        # BEFORE their match's `start` (a map began before the listed time), so
        # "date < start" let a player's own map 1 into his history — and into
        # the Elo and the L10 baseline. Everything below reads strictly before
        # the earlier of the two, and the match's own rows are excluded besides.
        ms = min([m["start"]] + [r["date"] for r in rows_m if r.get("date")])
        bo = int(float(m.get("bo_type") or 1))
        week = ms[:4] + "-W" + str(_dt.date.fromisoformat(ms[:10]).isocalendar()[1])
        if week not in refs_cache:
            cut = bisect.bisect_left(pm_dates, ms[:10])
            refs_cache[week] = stats.league_refs(pm[:cut])
        refs = refs_cache[week]
        lo_i = bisect.bisect_left(map_dates, _iso_minus(ms, POOL_DAYS))
        hi_i = bisect.bisect_left(map_dates, ms)
        pool = stats.active_pool([g for g in maps_sorted[lo_i:hi_i] if g.get("match_id") != mid])
        players = {}
        for r in rows_m:
            if r.get("number") == 1:
                players[r["player_id"]] = (r.get("team_id"), r.get("opponent_id"), r.get("nickname"))

        def tpool(team):
            ln = [x for (t, x) in team_maps.get(team, []) if _iso_minus(ms, 90) <= t < ms]
            return stats.team_map_pool(ln, pool) if ln else None
        pools = {}
        for pid, (team, opp, nick) in players.items():
            k = bisect.bisect_left(pdates.get(pid, []), ms)
            prior = [r for r in by_player[pid][:k] if r.get("match_id") != mid]
            if len(prior) < MIN_PRIOR_MAPS:
                continue
            prof = stats.player_profile(prior, prior, None, refs, totals=totals, elo=elo)
            r_team, r_opp = elo.at(team, ms), elo.at(opp, ms)
            p_map = stats.p_map_elo(r_team, r_opp)
            opp_f = stats.opponent_factor_elo(r_opp, prof.get("ref_elo") or stats.ELO_BASE, gamma)
            mp = None
            if use_maps:
                if team not in pools:
                    pools[team] = tpool(team)
                if opp not in pools:
                    pools[opp] = tpool(opp)
                if pools[team] and pools[opp]:
                    mp = stats.likely_maps(pools[team], pools[opp], pool)
            mine = [r for r in rows_m if r["player_id"] == pid]
            for market in markets:
                stat, nums = stats.MARKET_STAT[market]
                if len(nums) > 1 and bo < 3:
                    continue
                got = {r["number"]: r.get(stat) for r in mine if isinstance(r.get(stat), int)}
                if not all(n in got for n in nums):
                    continue
                actual = sum(got[n] for n in nums)
                vals = [v["value"] for v in stats.match_values(prior, market)]
                if len(vals) < MIN_PRIOR_MATCHES:
                    continue
                l10 = vals[:10]
                l10avg = statistics.fmean(l10)
                line = proxy_line(l10avg, statistics.fmean(vals), line_rule)
                try:
                    pr = model.project(prof, market, line, refs=refs, map_probs=mp, p_map=p_map,
                                       opp_factor=opp_f, form_weight=form_weight,
                                       dispersion=(refs.get("dispersion") or model.DEFAULT_DISPERSION) * disp_mult,
                                       calib={})
                except Exception:  # noqa: BLE001 — a row the model cannot price is skipped, and counted
                    continue
                over10 = sum(1 for v in l10 if v > line)
                under10 = sum(1 for v in l10 if v < line)
                out.append({
                    "match_id": mid, "start": ms, "tier": m.get("tier"), "bo": bo, "player_id": pid,
                    "player": nick, "market": market, "line": line, "actual": actual,
                    "proj": pr["projection"], "mean": pr["mean"], "p_over": pr["p_over_settled"],
                    "lean": pr["lean"], "p_lean": pr["p_lean"],
                    "l10avg": l10avg, "szn": statistics.fmean(vals), "l10_over": over10, "l10_under": under10,
                    "l10_n": len(l10), "p_map": round(p_map, 3), "opp_f": round(opp_f, 3),
                })
        if log_every and i % log_every == 0:
            print(f"  match {i}/{len(matches)} {ms[:10]} rows={len(out)} {time.time() - t0:.0f}s", flush=True)
    return out


# ── metrics ──────────────────────────────────────────────────────────────────
def _logit(p):
    p = min(0.999, max(0.001, p))
    return math.log(p / (1 - p))


def fit_calibration(rows) -> dict:
    """Logistic fit of hit ~ a + b·logit(p_lean) by Newton's method."""
    xs = [_logit(r["p_lean"]) for r in rows]
    ys = [1.0 if _hit(r) else 0.0 for r in rows]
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
    return {"a": round(a, 4), "b": round(b, 4), "n": len(rows)}


def _hit(r) -> bool:
    return (r["actual"] > r["line"]) == (r["lean"] == "OVER")


def _with_cal(rows, cal: dict) -> list:
    """The rows as a member would see them: P(lean) through the calibration
    fitted on the earlier period (the side and the projection do not move)."""
    out = []
    for r in rows:
        pl = model.calibrated(r["p_lean"], cal)
        out.append(dict(r, p_lean_raw=r["p_lean"], p_lean=pl, p_over=pl if r["lean"] == "OVER" else 1.0 - pl))
    return out


def summarize(rows, cal: dict = None) -> dict:
    """Every pass/fail figure for a set of rows. With `cal`, the probabilities
    are the calibrated ones (what is shown), so the slope and Brier judge the
    confidence a member reads; `cal_slope_raw` keeps the model's own."""
    n = len(rows)
    if not n:
        return {"n": 0}
    raw_slope = None
    if cal:
        raw_slope = fit_calibration(rows)["b"]
        rows = _with_cal(rows, cal)
    mae = statistics.fmean(abs(r["proj"] - r["actual"]) for r in rows)
    mae_mean = statistics.fmean(abs(r["mean"] - r["actual"]) for r in rows)
    rmse = math.sqrt(statistics.fmean((r["proj"] - r["actual"]) ** 2 for r in rows))
    mae_l10 = statistics.fmean(abs(r["l10avg"] - r["actual"]) for r in rows)
    mae_szn = statistics.fmean(abs(r["szn"] - r["actual"]) for r in rows)
    hits = sum(1 for r in rows if _hit(r))
    l10_rows = [r for r in rows if r["l10_over"] != r["l10_under"]]
    l10_hits = sum(1 for r in l10_rows if (r["actual"] > r["line"]) == (r["l10_over"] > r["l10_under"]))
    # Brier on P(over): the model vs the L10 rate (shrunk half a game toward 50%)
    br_m = statistics.fmean((r["p_over"] - (1.0 if r["actual"] > r["line"] else 0.0)) ** 2 for r in rows)
    br_l = statistics.fmean((((r["l10_over"] + 0.5) / (r["l10_n"] + 1)) - (1.0 if r["actual"] > r["line"] else 0.0)) ** 2
                            for r in rows)
    slope = fit_calibration(rows)
    out = {"n": n, "mae": round(mae, 3), "mae_mean": round(mae_mean, 3), "rmse": round(rmse, 3),
           "mae_l10": round(mae_l10, 3), "mae_szn": round(mae_szn, 3),
           "hit": round(hits / n, 4), "l10_hit": round(l10_hits / len(l10_rows), 4) if l10_rows else None,
           "l10_n": len(l10_rows), "brier": round(br_m, 4), "brier_l10": round(br_l, 4),
           "cal_slope": slope["b"], "cal_int": slope["a"]}
    # reliability, 5-point bins of P(lean) (calibrated when `cal` was given)
    bins = defaultdict(lambda: [0, 0])
    for r in rows:
        b = min(95, int(r["p_lean"] * 100) // 5 * 5)
        bins[b][0] += 1
        bins[b][1] += 1 if _hit(r) else 0
    out["reliability"] = {f"{b}-{b + 5}": {"n": c[0], "hit": round(c[1] / c[0], 3)} for b, c in sorted(bins.items())}
    if cal:
        out["calibrated"] = True
        out["cal_slope_raw"] = raw_slope
    out["pass"] = bool(mae < mae_l10 and l10_rows and hits / n > l10_hits / len(l10_rows)
                       and 0.8 <= slope["b"] <= 1.25 and br_m <= br_l)
    return out


def report(rows, holdout_days: int = HOLDOUT_DAYS) -> dict:
    if not rows:
        return {}
    last = max(r["start"] for r in rows)
    cut = _iso_minus(last, holdout_days)
    res = {"generated": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
           "model_version": model.MODEL_VERSION, "window": [min(r["start"] for r in rows)[:10], last[:10]],
           "holdout_from": cut[:10], "markets": {}}
    for mk in MARKETS:
        rr = [r for r in rows if r["market"] == mk]
        fit = [r for r in rr if r["start"] < cut]
        hold = [r for r in rr if r["start"] >= cut]
        cal = fit_calibration(fit) if len(fit) >= 200 else None
        res["markets"][mk] = {"all": summarize(rr), "fit": summarize(fit), "holdout": summarize(hold, cal),
                              "holdout_raw": summarize(hold), "calibration": cal}
    return res


# ── books' real lines (11/23 onward) ─────────────────────────────────────────
def real_lines(data: dict, form_weight: float = model.FORM_W, gamma: float = stats.ELO_OPP_GAMMA,
               disp_mult: float = 1.0) -> dict:
    """The graded shadow rows (real PrizePicks / Underdog / Sleeper lines),
    re-priced walk-forward by this model, against the 11/23 skeleton's lean (as
    logged) and the L10 lean at the same line."""
    pm = sorted((r for r in data["pm"] if r.get("date")), key=lambda r: r["date"])
    pm_dates = [r["date"] for r in pm]
    elo = stats.EloBook().feed(data["maps"])
    totals = stats.team_game_totals(pm)
    by_player = defaultdict(list)
    for r in pm:
        by_player[r["player_id"]].append(r)
    starts = {int(float(m["id"])): m.get("start") for m in data["matches"]}
    teams_of = {}
    t0_of = {}                                       # match -> its first map (the cutoff, see walk())
    matches_of = defaultdict(list)                   # player -> [(t0, match)]
    for r in pm:
        mid = r["match_id"]
        t0_of[mid] = min(t0_of.get(mid) or "9", r["date"], starts.get(mid) or "9")
        if r.get("number") == 1:
            teams_of[(mid, r["player_id"])] = (r.get("team_id"), r.get("opponent_id"))
    for (mid, pid) in teams_of:
        matches_of[pid].append((t0_of[mid], mid))

    def _ts(iso):
        return _dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    out = {"n": 0, "v1_hit": 0, "skeleton_hit": 0, "l10_n": 0, "l10_hit": 0, "by_market": {}}
    refs_by_day = {}
    for s in data.get("shadow") or []:
        if s.get("result") not in ("W", "L") or not s.get("player_id") or not s.get("start"):
            continue
        pid = int(float(s["player_id"]))
        # the shadow log has no match id (11/23-24): the player's match nearest the
        # book's start time, within -3 h / +8 h
        st = _ts(s["start"])
        cands = [(abs(_ts(t) - st), t, mid) for t, mid in matches_of.get(pid, [])
                 if -3 * 3600 <= _ts(t) - st <= 8 * 3600]
        if not cands:
            continue
        _, ms, mid = min(cands)
        line, actual, mk = float(s["line"]), float(s["actual"]), s["market"]
        if ms[:10] not in refs_by_day:
            refs_by_day[ms[:10]] = stats.league_refs(pm[:bisect.bisect_left(pm_dates, ms[:10])])
        refs = refs_by_day[ms[:10]]
        k = bisect.bisect_left([r["date"] for r in by_player[pid]], ms)
        prior = [r for r in by_player[pid][:k] if r.get("match_id") != mid]
        if len(prior) < MIN_PRIOR_MAPS:
            continue
        team, opp = teams_of[(mid, pid)]
        prof = stats.player_profile(prior, prior, None, refs, totals=totals, elo=elo)
        r_team, r_opp = elo.at(team, ms), elo.at(opp, ms)
        pr = model.project(prof, mk, line, refs=refs, p_map=stats.p_map_elo(r_team, r_opp),
                           opp_factor=stats.opponent_factor_elo(r_opp, prof.get("ref_elo") or stats.ELO_BASE, gamma),
                           form_weight=form_weight,
                           dispersion=(refs.get("dispersion") or model.DEFAULT_DISPERSION) * disp_mult, calib={})
        vals = [v["value"] for v in stats.match_values(prior, mk)][:10]
        over10, under10 = sum(1 for v in vals if v > line), sum(1 for v in vals if v < line)
        went_over = actual > line
        b = out["by_market"].setdefault(mk, {"n": 0, "v1_hit": 0, "skeleton_hit": 0, "l10_n": 0, "l10_hit": 0})
        for d in (out, b):
            d["n"] += 1
            d["v1_hit"] += 1 if (pr["lean"] == "OVER") == went_over else 0
            d["skeleton_hit"] += 1 if (s["lean"] == "OVER") == went_over else 0
            if over10 != under10:
                d["l10_n"] += 1
                d["l10_hit"] += 1 if (over10 > under10) == went_over else 0
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", default=os.path.join("..", "analysis", "cs2_backtest"))
    ap.add_argument("--start", default=None)
    ap.add_argument("--form", type=float, default=model.FORM_W)
    ap.add_argument("--gamma", type=float, default=stats.ELO_OPP_GAMMA)
    ap.add_argument("--disp", type=float, default=1.0)
    ap.add_argument("--no-maps", action="store_true")
    ap.add_argument("--line", default="l10", choices=("l10", "blend", "szn"))
    ap.add_argument("--no-real", action="store_true")
    a = ap.parse_args(argv)
    data = load(a.db)
    print(f"loaded {len(data['pm'])} player-maps, {len(data['matches'])} matches", flush=True)
    rows = walk(data, start=a.start, form_weight=a.form, gamma=a.gamma, disp_mult=a.disp, use_maps=not a.no_maps,
                line_rule=a.line)
    res = report(rows)
    res["params"] = {"form_weight": a.form, "gamma": a.gamma, "disp_mult": a.disp, "use_maps": not a.no_maps,
                     "line_rule": a.line}
    res["real_lines"] = None if a.no_real else real_lines(data, a.form, a.gamma, a.disp)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "metrics.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)
    with open(os.path.join(a.out, "rows.json"), "w", encoding="utf-8") as fh:
        json.dump(rows, fh)
    for mk, v in res["markets"].items():
        h = v["holdout"]
        f = v["all"]
        print(f"{mk:9} all n={f.get('n')} mae {f.get('mae')} vs l10 {f.get('mae_l10')} szn {f.get('mae_szn')} | "
              f"hit {f.get('hit')} vs l10 {f.get('l10_hit')} | slope {f.get('cal_slope')} | "
              f"brier {f.get('brier')} vs {f.get('brier_l10')} | PASS {f.get('pass')} || holdout n={h.get('n')} "
              f"hit {h.get('hit')} vs {h.get('l10_hit')} mae {h.get('mae')} vs {h.get('mae_l10')} PASS {h.get('pass')}")
    print("real lines:", json.dumps(res["real_lines"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
