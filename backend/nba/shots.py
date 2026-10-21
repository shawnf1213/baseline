"""
NBA points by shot type (operator, 2026-10-21: "yes build it, but live not
shadow"; model version 2026.10.21-points-by-shot).

POINTS ARE THREE DIFFERENT THINGS ADDED UP, and the model now builds them that
way instead of from one points-per-minute rate:

    points = 2 x two-pointers made + 3 x threes made + free throws made
    made   = attempts x make rate

ATTEMPTS  per minute (usage.SHOT_STATS: the same recency blend and early-season
          prior as every rate) x projected minutes x pace x the opponent's
          attempts ALLOWED of that type per 100 possessions (the rank-band
          schedule every opponent factor uses), x the terms that moved points
          before: home/away, rest, teammates out and the market total (threes
          take the threes versions of the last two).
MAKE RATE the player's own makes over attempts, this season and last, under a
          beta prior toward the league (weights in attempts: twos 72, threes
          281, free throws 25 — the between-player spread on 2025-26 player
          totals). Two-point % also takes the opponent's two-point % allowed;
          a defence's three-point % allowed is mostly luck and made the
          2025-26 walk-forward worse, so it is left out. The two-point
          adjustment in total stays inside the ±12% defence clamp.

EACH PLAYER'S OWN DISTRIBUTION, COMPUTED EXACTLY (no sampling, so the same
inputs always give the same number):
  * minutes vary around the projection by the measured spread of ACTUAL
    minutes for that projected-minutes band (2024-26), including its pull
    toward the middle: a 12-20 minute projection plays ~0.7 more and a 34+
    one ~0.7 fewer, in both seasons. Centring it away cost Brier 0.2290 ->
    0.2294 and doubled the average P(over) error (0.6 -> 1.8 points) in the
    walk-forward. The minutes model itself carries that pull for every stat
    — flagged to the operator, not changed here. Combos keep the projected
    minutes, so their points component is the attempts x rates mean;
  * given minutes, makes are attempts thinned by the make rate: two-point
    makes negative binomial, threes Poisson, free throws in trips of two;
  * a small usage shock moves all three attempt types together.
A scorer who lives at the three-point line spreads wider than a rim runner on
the same average, which the single pooled table (nba/_ratios.py) cannot see.

MEASURED BEFORE IT SHIPPED (analysis/nba_points_by_shot.py; walk-forward on
2025-26 with parameters fitted on 2024-25; FREEZE_LOG 38).

Combos (PRA, P+R, P+A) take the new points mean as their points component;
their spread and shape are unchanged. Fantasy Score is its own stat and is
untouched.

Rule 2 throughout: returns None and the caller keeps the old path.
"""

import logging
import math

import numpy as np

from ._shot_params import SHOT_PARAMS as P

log = logging.getLogger("baseline.nba.shots")

# The combined opponent adjustment on two-pointers (attempts x make rate) is
# held inside the same clamp ratings.DEF_TOTAL_CLAMP applies to a prop.
DEF_CLAMP = 0.12
_RATE_KEYS = (("p2", "fg2m", "fg2a"), ("p3", "fg3m", "fg3a"), ("pft", "ftm", "fta"))

# Three Gauss–Hermite points for the mean-1 usage shock (variance ~0.0025, so
# three are plenty): probabilists' nodes 0, ±sqrt(3), weights 2/3, 1/6, 1/6.
_GH_X = (0.0, -math.sqrt(3.0), math.sqrt(3.0))
_GH_W = (2.0 / 3.0, 1.0 / 6.0, 1.0 / 6.0)


def make_rates(shots: dict) -> dict:
    """The player's make rates under the beta prior. {p2, p3, pft, parts}."""
    cur = (shots or {}).get("cur") or {}
    pri = (shots or {}).get("prior") or {}
    out, parts = {}, {}
    for key, m, a in _RATE_KEYS:
        L, k = float(P["league"][key]), float(P["k"][key])
        made = float(cur.get(m, 0.0)) + float(pri.get(m, 0.0))
        att = float(cur.get(a, 0.0)) + float(pri.get(a, 0.0))
        out[key] = (made + k * L) / (att + k)
        parts[key] = {"made": round(made, 1), "att": round(att, 1),
                      "cur_made": float(cur.get(m, 0.0)), "cur_att": float(cur.get(a, 0.0)),
                      "raw": (round(made / att, 4) if att else None),
                      "league": L, "prior_weight": k}
    out["parts"] = parts
    return out


def expected(u: dict, minutes: float, env: dict, opp: dict) -> dict:
    """Expected attempts and make rates at the projected minutes, or None.

    env: pace, home, rest, vac_pts, vac_3, mk_pts, mk_3 (multipliers).
    opp: ratings.shot_factors(...) — fg2a / fg3a / fta / p2 factors.
    """
    try:
        shots = (u or {}).get("shots") or {}
        rates = shots.get("per_min") or {}
        if not rates or not isinstance(minutes, (int, float)) or minutes <= 0:
            return None
        mr = make_rates(shots)
        common = float(env.get("pace", 1.0)) * float(env.get("home", 1.0)) * float(env.get("rest", 1.0))
        f2a = float((opp.get("fg2a") or {}).get("factor", 1.0))
        f3a = float((opp.get("fg3a") or {}).get("factor", 1.0))
        fta = float((opp.get("fta") or {}).get("factor", 1.0))
        fp2 = float((opp.get("p2") or {}).get("factor", 1.0))
        comb2 = max(1.0 - DEF_CLAMP, min(1.0 + DEF_CLAMP, f2a * fp2))
        fp2_eff = comb2 / f2a if f2a else 1.0
        vp, v3 = float(env.get("vac_pts", 1.0)), float(env.get("vac_3", 1.0))
        mp, m3 = float(env.get("mk_pts", 1.0)), float(env.get("mk_3", 1.0))
        e2a = minutes * float(rates.get("fg2a", 0.0)) * common * f2a * vp * mp
        e3a = minutes * float(rates.get("fg3a", 0.0)) * common * f3a * v3 * m3
        efta = minutes * float(rates.get("fta", 0.0)) * common * fta * vp * mp
        q2 = min(0.95, max(0.05, mr["p2"] * fp2_eff))
        q3 = min(0.80, max(0.02, mr["p3"]))
        pft = min(0.98, max(0.30, mr["pft"]))
        made2, made3, ftm = e2a * q2, e3a * q3, efta * pft
        return {"minutes": float(minutes), "e2a": e2a, "e3a": e3a, "efta": efta,
                "q2": q2, "q3": q3, "pft": pft,
                "made2": made2, "made3": made3, "ftm": ftm,
                "mean": 2.0 * made2 + 3.0 * made3 + ftm,
                "rates": {k: float(v) for k, v in rates.items()},
                "make_rates": mr, "p2_opp_factor": round(fp2_eff, 4),
                "env": {k: round(float(v), 4) for k, v in env.items()}}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba shots.expected failed: %s", str(exc)[:160])
        return None


# ── EXACT DISTRIBUTION ───────────────────────────────────────────────────────
def _kmax(mu: float, var: float) -> int:
    return int(mu + 12.0 * math.sqrt(max(var, mu, 1e-9)) + 8)


def _nb_pmf(mu: float, d: float, kmax: int) -> np.ndarray:
    """Counts with mean mu and variance mu + d mu^2 (Poisson when d = 0)."""
    out = np.zeros(kmax + 1)
    if mu <= 0:
        out[0] = 1.0
        return out
    if d <= 1e-9:
        p = math.exp(-mu)
        out[0] = p
        for k in range(1, kmax + 1):
            p *= mu / k
            out[k] = p
    else:
        r = 1.0 / d
        q = mu / (r + mu)
        p = (1.0 - q) ** r
        out[0] = p
        for k in range(1, kmax + 1):
            p *= (k - 1 + r) / k * q
            out[k] = p
    s = out.sum()
    return out / s if s > 0 else out


def _binom_rows(n_max: int, p: float) -> list:
    """Binomial(n, p) pmfs for n = 0..n_max (made free throws given attempts)."""
    rows = []
    for n in range(n_max + 1):
        row = np.zeros(n + 1)
        for j in range(n + 1):
            row[j] = math.comb(n, j) * (p ** j) * ((1 - p) ** (n - j))
        rows.append(row)
    return rows


def distribution(x: dict) -> dict:
    """{pmf, pmf3, mean, sd, median, mean3, median3} for points and threes made,
    mixed over the minutes spread and the usage shock. None on failure."""
    try:
        mins = float(x["minutes"])
        bands = P["minutes_resid"]
        key = next((b for b in bands
                    if float(b.split("-")[0]) <= mins < float(b.split("-")[1])), None)
        if key is None:
            key = min(bands, key=lambda b: abs((float(b.split("-")[0]) + float(b.split("-")[1])) / 2 - mins))
        resid = [float(r) for r in bands[key]]
        d = P["dispersion"]
        su = math.sqrt(math.log(1.0 + float(d["usage"]))) if float(d["usage"]) > 0 else 0.0

        mu2_0, mu3_0 = x["e2a"] * x["q2"], x["e3a"] * x["q3"]
        trips_0 = x["efta"] / 2.0
        top = max(1.0, (mins + max(resid)) / mins) * (math.exp(3 * su) if su else 1.0)
        k2 = _kmax(mu2_0 * top, mu2_0 * top * (1 + d["fg2"] * mu2_0 * top))
        k3 = _kmax(mu3_0 * top, mu3_0 * top)
        kt = _kmax(trips_0 * top, trips_0 * top * (1 + d["ft_trips"] * trips_0 * top))
        brows = _binom_rows(2 * kt, x["pft"])
        size = 2 * k2 + 3 * k3 + 2 * kt + 1
        pmf = np.zeros(size)
        pmf3 = np.zeros(k3 + 1)
        wj = 1.0 / len(resid)
        for r in resid:
            m = min(53.0, max(0.0, mins + r))
            sc_m = m / mins
            for gx, gw in zip(_GH_X, _GH_W):
                sc = sc_m * (math.exp(su * gx - su * su / 2.0) if su else 1.0)
                w = wj * gw
                p2 = _nb_pmf(mu2_0 * sc, float(d["fg2"]), k2)
                p3 = _nb_pmf(mu3_0 * sc, float(d["fg3"]), k3)
                pt = _nb_pmf(trips_0 * sc, float(d["ft_trips"]), kt)
                ft = np.zeros(2 * kt + 1)
                for t, pr in enumerate(pt):
                    if pr > 1e-12:
                        ft[:2 * t + 1] += pr * brows[2 * t]
                twos = np.zeros(2 * k2 + 1)
                twos[::2] = p2
                threes = np.zeros(3 * k3 + 1)
                threes[::3] = p3
                tot = np.convolve(np.convolve(twos, threes), ft)
                pmf[:len(tot)] += w * tot[:size]
                pmf3 += w * p3
        pmf = pmf / pmf.sum()
        pmf3 = pmf3 / pmf3.sum()
        ks = np.arange(len(pmf))
        mean = float((ks * pmf).sum())
        sd = float(math.sqrt(max(0.0, (ks * ks * pmf).sum() - mean * mean)))
        k3s = np.arange(len(pmf3))
        return {"pmf": pmf, "pmf3": pmf3, "mean": mean, "sd": sd,
                "median": continuous_median(pmf),
                "mean3": float((k3s * pmf3).sum()), "median3": continuous_median(pmf3),
                "minutes_band": key}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba shots.distribution failed: %s", str(exc)[:160])
        return None


def continuous_median(pmf) -> float:
    """The 50% point, each integer's mass spread evenly over [k-0.5, k+0.5] —
    the fair line a .5 market would sit at."""
    c = 0.0
    for k, p in enumerate(pmf):
        if c + p >= 0.5:
            return float(k - 0.5 + ((0.5 - c) / p if p > 0 else 0.5))
        c += p
    return float(len(pmf) - 1)


def p_side(pmf, line: float) -> dict:
    """P(over / under / push) at a line, and the lean."""
    ks = np.arange(len(pmf))
    over = float(pmf[ks > line].sum())
    under = float(pmf[ks < line].sum())
    push = float(pmf[ks == line].sum()) if abs(line - round(line)) < 1e-9 else 0.0
    return {"p_over": over, "p_under": under, "p_push": push,
            "lean": "OVER" if over >= under else "UNDER"}


def drivers(x: dict, opp: dict) -> dict:
    """What the card shows under points: shots, make rates and the defence."""
    mr = x["make_rates"]["parts"]
    return {
        "minutes": round(x["minutes"], 1),
        "fg2a": round(x["e2a"], 2), "fg3a": round(x["e3a"], 2), "fta": round(x["efta"], 2),
        "fg2a_per_min": round(x["rates"].get("fg2a", 0.0), 4),
        "fg3a_per_min": round(x["rates"].get("fg3a", 0.0), 4),
        "fta_per_min": round(x["rates"].get("fta", 0.0), 4),
        "p2": round(x["q2"], 4), "p3": round(x["q3"], 4), "pft": round(x["pft"], 4),
        "p2_raw": mr["p2"]["raw"], "p3_raw": mr["p3"]["raw"], "pft_raw": mr["pft"]["raw"],
        "p2_att": mr["p2"]["att"], "p3_att": mr["p3"]["att"], "pft_att": mr["pft"]["att"],
        "made2": round(x["made2"], 2), "made3": round(x["made3"], 2), "ftm": round(x["ftm"], 2),
        "pts_from_2": round(2 * x["made2"], 2), "pts_from_3": round(3 * x["made3"], 2),
        "pts_from_ft": round(x["ftm"], 2),
        "opp_fg2a_rank": (opp.get("fg2a") or {}).get("rank"),
        "opp_fg3a_rank": (opp.get("fg3a") or {}).get("rank"),
        "opp_fta_rank": (opp.get("fta") or {}).get("rank"),
        "opp_p2_rank": (opp.get("p2") or {}).get("rank"),
        "opp_fg2a_factor": (opp.get("fg2a") or {}).get("factor"),
        "opp_fg3a_factor": (opp.get("fg3a") or {}).get("factor"),
        "opp_fta_factor": (opp.get("fta") or {}).get("factor"),
        "opp_p2_factor": x.get("p2_opp_factor"),
        "opp_basis": opp.get("basis"),
    }
