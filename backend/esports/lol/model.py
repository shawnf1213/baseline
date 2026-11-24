"""
League of Legends kills / assists / deaths model — a scenario mixture over
each game's result and length, summed over the series (NORTH_STAR rule 5).
The shape is esports/dota2/model.py's (the closest game: a MOBA), catered to
LoL in stats.py.

    one game:  count ~ NB( A(pos, result) x (minutes / 32)^beta(pos, result)
                           x exp(kappa(pos, result) x env) x factor x u , d )

      A        his expected count in a 32-minute game on a win / a loss: his
               level against his POSITION's curve (stats.rate_profile) — the
               role is the main term: mid and bot take the kills, the
               support the assists; winners kill far more, losers die more;
      result   W with the team's game-win chance p, else L;
      minutes  from the duration model given the result, the Elo edge, the
               kill environment and the teams' length tempo, and whether the
               game is a decider (stats.duration_scenarios): a favourite's
               win is a short stomp, an upset long — 8 equal-probability
               lengths. The count grows with length by his position's
               elasticity beta for that result;
      env      the level of play: the two teams' kill tempo (stats.KillEnv) —
               leagues and teams fight at different rates;
      factor   1 in v1: CS2 / Dota 2's opponent factor and per-context rate
               factors were tried on the development period and dropped
               (stats.OPP_GAMMA, CTX_FACTORS) — strength acts through the
               result mixture;
      u        the player's shared form across the series' games (a
               lognormal frailty, mean 1, variance s2), and
      p        itself drawn per series (logit-normal, sd sigma_p, centred so
               the single-game chance is unchanged): two games of one series
               share a strength, so 2-0 sweeps are as common as in the data.

    maps 1-2 = sum of games 1 and 2 (both always played in a BO3 / BO5;
               a BO1 has no maps 1-2 line);
    map 3    = PRICED CONDITIONAL ON MAP 3 BEING PLAYED — books void a map-3
               line when a best-of-three ends 2-0. In a BO3 the strength
               nodes are re-weighted by P(1-1 | p_j) = 2 p_j (1 - p_j) and the
               game is a decider (longer). In a BO5 map 3 is always played;
    map 1    = one game (a BO1, or the first game of any series).

The count distribution is the NB of core.odds (mean, variance/mean ratio;
Poisson at d <= 1). The shown number is the fair line — the median of the
mixture — and the lean and edge come from it, so they agree by construction
(operator 2026-10-12). Confidence = the calibrated P(lean).

Champions are unknown before the draft and are not used.

THE INTERFACE. src/sportmodels.py's registry names `esports.lol.model`; the
interface functions at the bottom of this module (`project`, `price_board`,
`search`, `player_log`, `ready`, `display_drivers`) hand over to service.py,
so the registry works as it stands (or can be repointed to
esports.lol.service, as CS2 / Dota 2 are).
"""
from __future__ import annotations

import logging
import math

from . import stats

log = logging.getLogger("baseline.esports.lol.model")

SPORT = "lol"
MODEL_VERSION = "lol-2026.11.24-v1"
MARKETS = {"kills_m12": "Kills Maps 1-2", "assists_m12": "Assists Maps 1-2", "deaths_m12": "Deaths Maps 1-2",
           "kills_m3": "Kills Map 3", "kills_m1": "Kills Map 1"}
# The markets members see: only those whose backtest passed
# (analysis/lol_backtest/report.md, lol-2026.11.24-v1, tier 1) — the Dota 2
# rule: PASS on the full window AND both out-of-sample splits at ALL THREE
# proxy-line rules. Assists Maps 1-2 and Kills Map 3 did. Kills Maps 1-2,
# Deaths Maps 1-2 and Kills Map 1 beat the L10 baselines on MAE, hit rate and
# Brier in every period at every rule, but each missed the calibration-slope
# band in one period at one rule (kills maps 1-2: 0.76 at the L10 line in
# split 2; deaths: 1.253 at the blend line held out; map 1: 1.26 at the L10
# line in split 2) — held, as Dota 2's were; the lead decides.
LIVE_MARKETS: tuple = ("assists_m12", "kills_m3")

MAX_K_GAME = {"kills": 30, "deaths": 25, "assists": 40}
GH5 = stats.GH5
_SQRT_PI = math.sqrt(math.pi)

# Fitted on the walk-forward backtest (analysis/lol_backtest/metrics.json, the
# last refit, 2026-11-03), written here by hand, never at runtime: the NB
# within-game variance/mean ratio and the variance of the shared series
# frailty, per stat (stats.fit_dispersion on the 180 days of residuals before
# the refit: 15,570 games, 15,993 within-series pairs).
DISPERSION = {"kills": 1.4803, "deaths": 1.0, "assists": 1.4302}
FRAILTY = {"kills": 0.01575, "deaths": 0.01261, "assists": 0.00818}
# Context factors (stats.fit_context_factors) from the backtest's last refit,
# by hand: {stat: {"dec3": ..., "bo5": ..., "inter": ...}} — 1.0 when absent.
CTX_FACTORS: dict = {}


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


def stat_pmfs(prof: dict, *, p_game: float, edge: float, duration: dict, sigma_p: float = 0.0,
              factor: float = 1.0, dispersion: float = 1.3, frailty: float = 0.0, best_of: int = 3,
              max_k: int = 30, env: float = 0.0, tempo: float = 0.0, factor3: float = 1.0) -> dict:
    """{"game": one-game pmf (map 1), "m12": maps 1-2 pmf (None in a BO1),
    "m3": map-3 pmf given map 3 is played (None in a BO1), "p_decider",
    "p_win_decider"} for one stat. `prof` is stats.rate_profile; `edge` the
    team's Elo edge, `env` the kill environment and `tempo` the teams' length
    tempo sum (all read by the duration model; env also by the count curve);
    `p_game` the single-game win chance (tau-scaled); `factor` multiplies
    every game, `factor3` the decider of a best-of-three only."""
    import numpy as np
    d = max(1.0, min(3.0, float(dispersion or 1.0)))
    bo = int(best_of) if best_of in (1, 2, 3, 5) else 3
    scen = {"W": stats.duration_scenarios(duration, edge, env, tempo),           # we win: our edge
            "L": stats.duration_scenarios(duration, -edge, env, tempo)}          # we lose: theirs
    if bo == 3:                                  # a BO3's map 3 is a decider: it runs longer
        scen["W3"] = stats.duration_scenarios(duration, edge, env, tempo, decider=True)
        scen["L3"] = stats.duration_scenarios(duration, -edge, env, tempo, decider=True)
    unodes = frailty_nodes(frailty)
    pnodes = stats.logitnormal_nodes(p_game, sigma_p)
    mus, meta = [], []
    for ui, (u, _) in enumerate(unodes):
        for res, sc in scen.items():
            f = factor * u * (factor3 if res.endswith("3") else 1.0)
            for mins, wb in sc:
                mus.append(max(0.0, stats.game_mean(prof, res[0] == "W", mins, f, env)))
                meta.append((ui, res, wb))
    mat = _nb_matrix(mus, d, max_k)
    w_res = np.array([wb for _, _, wb in meta])
    res_arr = np.array([r for _, r, _ in meta])
    ui_arr = np.array([ui for ui, _, _ in meta])
    # results of two games are independent GIVEN the series strength p_j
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
        return w_res[sel] @ mat[sel]

    for ui, (u, vk) in enumerate(unodes):
        gW, gL = g_of(ui, "W"), g_of(ui, "L")
        game_marg += vk * (p_bar * gW + (1.0 - p_bar) * gL)
        if bo >= 2:
            m12 += vk * (s_ww * np.convolve(gW, gW) + s_wl * np.convolve(gW, gL) + s_ll * np.convolve(gL, gL))
        if bo == 3:
            m3 += vk * (p_dec * g_of(ui, "W3") + (1.0 - p_dec) * g_of(ui, "L3"))
        elif bo == 5:
            m3 += vk * (p_bar * gW + (1.0 - p_bar) * gL)
    return {"game": [float(x) for x in game_marg],
            "m12": [float(x) for x in m12] if bo >= 2 else None,
            "m3": [float(x) for x in m3] if bo in (3, 5) else None,
            "p_decider": float(s_wl) if bo == 3 else (1.0 if bo == 5 else 0.0),
            "p_win_decider": float(p_dec)}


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
# analysis/lol_backtest/metrics.json `production_calibration` (never at
# runtime). The window was chosen on the development period (every earlier row
# beat 28 and 56 days on log-loss), so the map is fitted on every tier-1
# walk-forward row (2025-01-12 -> 2026-11-14). It is the SEASON-LINE map, as
# Dota 2's: a book's line knows the long run, so of the three proxy lines the
# season average is the closest (the L10-line maps would be kills_m12
# a=0.0211 b=0.9209, assists_m12 0.0264 / 0.8616, deaths_m12 -0.0183 / 0.9884,
# kills_m3 0.0093 / 0.9435, kills_m1 -0.052 / 1.0387). Only LIVE_MARKETS are
# shown.
CALIB: dict = {
    "kills_m12": {"a": 0.0145, "b": 0.8811},
    "assists_m12": {"a": -0.0121, "b": 0.8772},
    "deaths_m12": {"a": -0.0277, "b": 0.9865},
    "kills_m3": {"a": 0.0460, "b": 0.8185},
    "kills_m1": {"a": -0.0206, "b": 0.9886},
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


def market_pmf(pm: dict, market: str):
    """The pmf a market settles on: maps 1-2, map 3 (given played) or map 1."""
    _, nums = stats.MARKET_STAT[market]
    if nums == (3,):
        return pm.get("m3")
    if nums == (1,):
        return pm.get("game")
    return pm.get("m12")


def project_profile(prof: dict, market: str, line: float, *, p_game: float, edge: float, duration: dict,
                    sigma_p: float = 0.0, factor: float = 1.0, dispersion: float = None, frailty: float = None,
                    best_of: int = 3, calib: dict = None, env: float = 0.0, tempo: float = 0.0,
                    factor3: float = 1.0) -> dict:
    """Mean and line probabilities for one player-market-line. `prof` is
    stats.rate_profile for the market's stat. Raises ValueError on an unknown
    market or a market the series format does not have (callers —
    service.project — catch and return {})."""
    if market not in stats.MARKET_STAT:
        raise ValueError(f"unknown LoL market {market!r}")
    stat, nums = stats.MARKET_STAT[market]
    bo = int(best_of) if best_of in (1, 2, 3, 5) else 3
    if nums == (3,) and bo not in (3, 5):
        raise ValueError("no map 3 in this series format")
    if nums == (1, 2) and bo < 2:
        raise ValueError("no maps 1-2 in a best-of-one")
    d = dispersion if dispersion is not None else DISPERSION.get(stat, 1.3)
    s2 = frailty if frailty is not None else FRAILTY.get(stat, 0.0)
    pm = stat_pmfs(prof, p_game=p_game, edge=edge, duration=duration, sigma_p=sigma_p, factor=factor,
                   dispersion=d, frailty=s2, best_of=bo, max_k=MAX_K_GAME.get(stat, 30), env=env, tempo=tempo,
                   factor3=factor3)
    out = price(market_pmf(pm, market), market, line, calib)
    mid = len(duration.get("resid_q") or [0]) // 2
    m_win = stats.duration_scenarios(duration, edge, env, tempo)[mid][0]
    m_loss = stats.duration_scenarios(duration, -edge, env, tempo)[mid][0]
    out["inputs"] = {
        "stat": stat, "position": prof.get("pos"),
        "per_game_won": round(stats.game_mean(prof, True, m_win, 1.0, env), 3),
        "per_game_lost": round(stats.game_mean(prof, False, m_loss, 1.0, env), 3),
        "a_won": round(prof["A_W"], 4), "a_lost": round(prof["A_L"], 4),
        "beta_won": round(prof["beta_W"], 3), "beta_lost": round(prof["beta_L"], 3),
        "kappa_won": round(prof.get("kappa_W", 0.0), 3), "kappa_lost": round(prof.get("kappa_L", 0.0), 3),
        "level_vs_position": round(prof.get("level", 1.0), 3), "games_sample": prof.get("n"),
        "p_game": round(p_game, 4), "elo_edge": round(edge, 4), "p_decider": round(pm["p_decider"], 4),
        "sigma_series": round(sigma_p or 0.0, 4), "factor": round(factor, 4), "dispersion": round(d, 3),
        "frailty_var": round(s2 or 0.0, 4), "median_minutes_win": round(m_win, 1),
        "median_minutes_loss": round(m_loss, 1), "kill_env": round(env, 4),
        "kill_tempo_pm": round(stats.ENV_REF * math.exp(env), 3),
        "tempo": round(tempo, 4), "p_win_decider": round(pm["p_win_decider"], 4), "best_of": bo,
    }
    return out


# ── the interface (src/sportmodels.py's registry names this module) ─────────
def project(player: str, market: str, line=None, **ctx) -> dict:
    """docs/models/INTERFACE.md project(): handed to service.project."""
    try:
        from . import service
        return service.project(player, market, line, **ctx)
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("lol model: project failed: %s", str(exc)[:200])
        return {}


def price_board(rows: list, budget_s: float = 20.0) -> dict:
    try:
        from . import service
        return service.price_board(rows, budget_s=budget_s)
    except Exception as exc:  # noqa: BLE001
        log.warning("lol model: price_board failed: %s", str(exc)[:200])
        return {}


def search(query: str, limit: int = 20) -> list:
    try:
        from . import service
        return service.search(query, limit)
    except Exception:  # noqa: BLE001
        return []


def player_log(player: str, n: int = 20) -> list:
    try:
        from . import service
        return service.player_log(player, n)
    except Exception:  # noqa: BLE001
        return []


def ready() -> bool:
    try:
        from . import service
        return service.ready()
    except Exception:  # noqa: BLE001
        return False


def display_drivers(market: str, d: dict) -> dict:
    try:
        from . import service
        return service.display_drivers(market, d)
    except Exception:  # noqa: BLE001
        return {}
