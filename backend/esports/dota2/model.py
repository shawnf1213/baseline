"""
Dota 2 kills / assists / deaths model — a scenario mixture over each game's
result and length, summed over the series (NORTH_STAR rule 5).

THE SHAPE (catered to Dota 2; every choice explained in stats.py):

    one game:  count ~ NB( A_result x (minutes / 34)^beta_result
                           x exp(kappa_result x mean rating) x factor x u , d )

      A        his expected count in a 34-minute game on a win / a loss: his
               level against his position's curve (stats.rate_profile) —
               winners kill far more, losers die far more;
      result   W with the team's game-win chance p, else L;
      minutes  from the duration model given the result, the Elo edge, the
               two teams' mean rating and tempo, and whether the game is a
               decider (stats.duration_scenarios): a favourite's win is a
               short stomp, an upset is long — 8 equal-probability lengths.
               The count grows with length by his position's elasticity beta
               for that result (a winner's kills grow slowly with length, a
               loser's fast: stats.position_refs);
      kappa    lower-level Dota is bloodier: the two teams' mean pre-game
               rating scales every count;
      factor   the opponent (stats.opponent_factor_elo, CS2's gamma 0.30);
      u        the player's shared form across the series' games (a
               lognormal frailty, mean 1, variance s2), and
      p        itself drawn per series (logit-normal, sd sigma_p, centred so
               the single-game chance is unchanged): two games of one
               series share a strength, so 2-0 sweeps are as common as they
               are in the data, not as independent games would make them.

    maps 1-2 = sum of games 1 and 2:  sum_j w_j sum_k v_k (g_jk * g_jk)
               (g_jk the one-game pmf at strength node j, frailty node k);
               both games are always played in a BO2 / BO3 / BO5.
    map 3    = PRICED CONDITIONAL ON MAP 3 BEING PLAYED — books void a map-3
               line when the series ends 2-0, so the only outcomes that
               settle are deciders. In a BO3 the strength nodes are
               re-weighted by P(1-1 | p_j) = 2 p_j (1 - p_j): reaching a
               decider is evidence the teams are close, which the mixture
               turns into a closer, longer third game. In a BO5 map 3 is
               always played (no re-weighting).

The count distribution is the NB of core.odds / esports.cs2.model (mean,
variance/mean ratio; Poisson at d <= 1). The shown number is the fair line —
the median of the mixture — and the lean and edge come from it, so they agree
by construction (operator 2026-10-12). Confidence = the calibrated P(lean).

Heroes are unknown before the draft and are not used.
"""
from __future__ import annotations

import logging
import math

from . import stats

log = logging.getLogger("baseline.esports.dota2.model")

MODEL_VERSION = "dota2-2026.11.24-v1"
MAX_K_GAME = {"kills": 50, "deaths": 35, "assists": 70}
GH5 = stats.GH5
_SQRT_PI = math.sqrt(math.pi)

# Fitted on the walk-forward backtest (analysis/dota2_backtest/metrics.json,
# the last refit, 2026-11-17), written here by hand, never at runtime: the NB
# within-game variance/mean ratio and the variance of the shared series
# frailty, per stat (stats.fit_dispersion; stable across the year's refits:
# kills d 1.51-1.57, s2 0.027-0.031).
DISPERSION = {"kills": 1.5634, "deaths": 1.0, "assists": 1.4593}
FRAILTY = {"kills": 0.0296, "deaths": 0.0153, "assists": 0.0228}


# ── count distributions ──────────────────────────────────────────────────────
def _nb_matrix(mus, dispersion: float, max_k: int):
    """Rows: the NB pmf over 0..max_k for each mean (variance = d x mean;
    Poisson at d <= 1). Identical to esports.cs2.model._nb_matrix."""
    import numpy as np
    mus = np.maximum(np.asarray(mus, dtype=float), 0.0)
    out = np.empty((len(mus), max_k + 1))
    if dispersion <= 1.0:
        out[:, 0] = np.exp(-mus)
        for k in range(1, max_k + 1):
            out[:, k] = out[:, k - 1] * mus / k
        return out
    r = mus / (dispersion - 1.0)
    q = (dispersion - 1.0) / dispersion
    out[:, 0] = (1.0 / dispersion) ** r
    for k in range(1, max_k + 1):
        out[:, k] = out[:, k - 1] * (k - 1 + r) / k * q
    return out


def frailty_nodes(s2: float):
    """[(u_k, v_k)]: a lognormal multiplier with mean 1 and variance s2
    (Gauss-Hermite, 5 nodes). s2 = 0 -> [(1, 1)]."""
    if not s2 or s2 <= 1e-8:
        return [(1.0, 1.0)]
    sig2 = math.log1p(float(s2))
    sig = math.sqrt(sig2)
    return [(math.exp(-0.5 * sig2 + sig * math.sqrt(2.0) * x), w / _SQRT_PI) for x, w in GH5]


def stat_pmfs(prof: dict, *, p_game: float, edge: float, duration: dict,
              sigma_p: float = 0.0, factor: float = 1.0, dispersion: float = 1.3, frailty: float = 0.0,
              series_type: int = 1, max_k: int = 50, mean_rating: float = 0.0, tempo: float = 0.0) -> dict:
    """{"game": one-game pmf, "m12": maps 1-2 pmf, "m3": map-3 pmf given map 3
    is played (None in a BO2 / BO1)} for one stat. `prof` is
    stats.rate_profile (A_W, A_L, beta_W, beta_L, m_ref); `edge` is the team's
    Elo edge (stats.elo_edge), `mean_rating` the two teams' mean rating and
    `tempo` their tempo sum, all three read by the duration model; `p_game`
    the single-game win chance (stats.p_game, tau-scaled)."""
    import numpy as np
    d = max(1.0, min(3.0, float(dispersion or 1.0)))
    bo3 = series_type in (1, None)
    scen = {"W": stats.duration_scenarios(duration, edge, mean_rating, tempo),          # we win: our edge
            "L": stats.duration_scenarios(duration, -edge, mean_rating, tempo)}         # we lose: theirs
    if bo3:                                     # a BO3's map 3 is a decider: it runs longer
        scen["W3"] = stats.duration_scenarios(duration, edge, mean_rating, tempo, decider=True)
        scen["L3"] = stats.duration_scenarios(duration, -edge, mean_rating, tempo, decider=True)
    unodes = frailty_nodes(frailty)
    pnodes = stats.logitnormal_nodes(p_game, sigma_p)
    # one NB row per (frailty node, result [+ decider], length)
    mus, meta = [], []
    for ui, (u, _) in enumerate(unodes):
        for res, sc in scen.items():
            for mins, wb in sc:
                mus.append(max(0.0, stats.game_mean(prof, res[0] == "W", mins, factor * u, mean_rating)))
                meta.append((ui, res, wb))
    mat = _nb_matrix(mus, d, max_k)
    w_res = np.array([wb for _, _, wb in meta])
    res_arr = np.array([r for _, r, _ in meta])
    ui_arr = np.array([ui for ui, _, _ in meta])
    # The strength nodes enter only through these moments, because the two
    # games' results are independent GIVEN the series strength p_j:
    #   conv(p gW + (1-p) gL, same) = p^2 WW + 2p(1-p) WL + (1-p)^2 LL
    s_ww = sum(w * p * p for p, w in pnodes)
    s_wl = sum(w * 2.0 * p * (1.0 - p) for p, w in pnodes)            # = P(1-1) = P(map 3 in a BO3)
    s_ll = sum(w * (1.0 - p) * (1.0 - p) for p, w in pnodes)
    p_bar = sum(w * p for p, w in pnodes)
    p_dec = (sum(w * 2.0 * p * (1.0 - p) * p for p, w in pnodes) / s_wl) if s_wl > 0 else p_bar
    game_marg = np.zeros(max_k + 1)
    m12 = np.zeros(2 * max_k + 1)
    m3 = np.zeros(max_k + 1)
    def g_of(ui, res):
        sel = (ui_arr == ui) & (res_arr == res)
        return w_res[sel] @ mat[sel]                       # pmf given the result (lengths mixed)
    for ui, (u, vk) in enumerate(unodes):
        gW, gL = g_of(ui, "W"), g_of(ui, "L")
        m12 += vk * (s_ww * np.convolve(gW, gW) + s_wl * np.convolve(gW, gL) + s_ll * np.convolve(gL, gL))
        game_marg += vk * (p_bar * gW + (1.0 - p_bar) * gL)
        # map 3: a BO5 always plays it; a BO3 only after 1-1, where the
        # series strength is re-weighted by 2 p (1 - p) and the game is a
        # decider (longer)
        if bo3:
            m3 += vk * (p_dec * g_of(ui, "W3") + (1.0 - p_dec) * g_of(ui, "L3"))
        else:
            m3 += vk * (p_bar * gW + (1.0 - p_bar) * gL)
    out = {"game": [float(x) for x in game_marg], "m12": [float(x) for x in m12],
           "m3": [float(x) for x in m3] if series_type in (1, 2, None) else None,
           "p_decider": float(s_wl) if series_type in (1, None) else (1.0 if series_type == 2 else 0.0),
           "p_win_decider": float(p_dec)}
    return out


def fair_line(pmf: list) -> float:
    """The median as a continuous number (esports.cs2.model.fair_line): the
    mass at the median integer is spread over [k - 1/2, k + 1/2]; a half-point
    line below it is an OVER, above it an UNDER."""
    tot = sum(pmf) or 1.0
    cdf = 0.0
    for k, p in enumerate(pmf):
        p = p / tot
        if cdf + p >= 0.5:
            return (k - 0.5 + (0.5 - cdf) / p) if p > 0 else float(k)
        cdf += p
    return float(len(pmf) - 1)


def line_probs(pmf: list, line: float) -> dict:
    """P(over) / P(under) / P(push) at a line, plus the settled P(over)."""
    over = sum(p for k, p in enumerate(pmf) if k > line)
    push = pmf[int(line)] if float(line).is_integer() and 0 <= int(line) < len(pmf) else 0.0
    tot = sum(pmf) or 1.0
    over, push = over / tot, push / tot
    under = max(0.0, 1.0 - over - push)
    settled = over / (1.0 - push) if push < 1.0 else 0.5
    return {"p_over": over, "p_under": under, "p_push": push, "p_over_settled": settled}


# ── calibration of the posted chance ─────────────────────────────────────────
# P = sigma(a + b * logit(p_lean)), written here by hand from
# analysis/dota2_backtest/metrics.json `production_calibration` (never at
# runtime). The window was chosen on the development period (every earlier row
# beat 28 and 56 days on log-loss), so the map is fitted on every walk-forward
# row (2026-01-20 -> 11-24). It is the SEASON-LINE map: a book's line knows the
# long run, so of the three proxy lines the season average is the closest, and
# its map is the most conservative (the L10-line map would be kills_m12
# a=0.0269 b=0.7054, assists_m12 0.0375 / 0.6384, deaths_m12 -0.028 / 1.0401,
# kills_m3 -0.092 / 0.8885). Only service.LIVE_MARKETS are shown.
CALIB: dict = {
    "kills_m12": {"a": 0.0345, "b": 0.6044},
    "assists_m12": {"a": 0.0680, "b": 0.4613},
    "deaths_m12": {"a": 0.0478, "b": 0.8543},
    "kills_m3": {"a": -0.0850, "b": 0.8344},
}


def calibrated(p: float, cal: dict = None) -> float:
    p = min(0.999, max(0.001, float(p)))
    if not cal:
        return p
    x = math.log(p / (1.0 - p))
    z = float(cal.get("a", 0.0)) + float(cal.get("b", 1.0)) * x
    return 1.0 / (1.0 + math.exp(-z))


def price(pmf: list, market: str, line: float, calib: dict = None) -> dict:
    """The interface's numbers for one pmf at one line: the fair line (the
    median), the lean from it, the settled P(over), the calibrated
    confidence."""
    pmf = [float(x) for x in pmf]
    tot = sum(pmf) or 1.0
    mean = sum(k * p for k, p in enumerate(pmf)) / tot
    fair = float(fair_line(pmf))
    lp = {k: float(v) for k, v in line_probs(pmf, line).items()}
    po = lp["p_over_settled"]
    lean = "OVER" if (fair > float(line) or (fair == float(line) and po >= 0.5)) else "UNDER"
    p_lean = po if lean == "OVER" else 1.0 - po
    cal = calib if calib is not None else CALIB.get(market)
    conf = calibrated(p_lean, cal)
    return {"market": market, "line": float(line), "mean": round(mean, 3), "projection": round(fair, 2),
            "edge": round(fair - float(line), 2), **{k: round(v, 4) for k, v in lp.items()},
            "lean": lean, "p_lean": round(p_lean, 4), "confidence": int(round(100 * conf)),
            "model_version": MODEL_VERSION}


def project(prof: dict, market: str, line: float, *, p_game: float, edge: float, duration: dict,
            sigma_p: float = 0.0, factor: float = 1.0, dispersion: float = None, frailty: float = None,
            series_type: int = 1, calib: dict = None, mean_rating: float = 0.0, tempo: float = 0.0) -> dict:
    """Mean and line probabilities for one player-market-line. `prof` is
    stats.rate_profile for the market's stat. Raises ValueError on an unknown
    market or a map-3 line in a series with no map 3 (callers —
    service.project — catch and return {})."""
    if market not in stats.MARKET_STAT:
        raise ValueError(f"unknown Dota 2 market {market!r}")
    stat, nums = stats.MARKET_STAT[market]
    if nums == (3,) and series_type not in (1, 2, None):
        raise ValueError("no map 3 in this series type")
    d = dispersion if dispersion is not None else DISPERSION.get(stat, 1.3)
    s2 = frailty if frailty is not None else FRAILTY.get(stat, 0.0)
    pm = stat_pmfs(prof, p_game=p_game, edge=edge, duration=duration, sigma_p=sigma_p, factor=factor,
                   dispersion=d, frailty=s2, series_type=series_type, max_k=MAX_K_GAME.get(stat, 50),
                   mean_rating=mean_rating, tempo=tempo)
    pmf = pm["m3"] if nums == (3,) else pm["m12"]
    out = price(pmf, market, line, calib)
    mid = len(duration.get("resid_q") or [0]) // 2
    m_win = stats.duration_scenarios(duration, edge, mean_rating, tempo)[mid][0]
    m_loss = stats.duration_scenarios(duration, -edge, mean_rating, tempo)[mid][0]
    out["inputs"] = {
        "stat": stat, "position": prof.get("pos"),
        "per_game_won": round(stats.game_mean(prof, True, m_win, 1.0, mean_rating), 3),
        "per_game_lost": round(stats.game_mean(prof, False, m_loss, 1.0, mean_rating), 3),
        "a_won": round(prof["A_W"], 4), "a_lost": round(prof["A_L"], 4),
        "beta_won": round(prof["beta_W"], 3), "beta_lost": round(prof["beta_L"], 3),
        "level_vs_position": round(prof.get("level", 1.0), 3), "games_sample": prof.get("n"),
        "p_game": round(p_game, 4), "elo_edge": round(edge, 4), "p_decider": round(pm["p_decider"], 4),
        "sigma_series": round(sigma_p or 0.0, 4), "factor": round(factor, 4), "dispersion": round(d, 3),
        "frailty_var": round(s2 or 0.0, 4), "median_minutes_win": round(m_win, 1),
        "median_minutes_loss": round(m_loss, 1), "mean_rating": round(mean_rating, 3),
        "tempo": round(tempo, 4), "p_win_decider": round(pm["p_win_decider"], 4), "series_type": series_type,
    }
    return out
