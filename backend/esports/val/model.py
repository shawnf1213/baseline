"""
Valorant kills model — a scenario mixture over map scorelines (NORTH_STAR
rule 5: a count whose distribution is a mixture is priced as the mixture,
never as one mean). Catered to how Valorant is played; stats.py explains the
inputs.

ONE MAP. First to 13 rounds. At 12-12 the map goes to overtime, which is
WIN-BY-TWO with no cap in pro play: from every tie the next two rounds either
go to one side (the map ends 14-12, 15-13, 16-14, ...) or split (a new tie
one round on). With a per-round win chance q (p = 1 - q):

    13-k, k = 0..11       C(12 + k, k) q^13 p^k             (and mirrored)
    reach 12-12           T = C(24, 12) q^12 p^12
    (14 + j)-(12 + j)     T (2qp)^j q^2,   j = 0, 1, 2 ...  (and mirrored, p^2)

The overtime terms sum to T (q^2 + p^2) / (1 - 2qp) = T, so the scorelines
sum to 1 exactly; the list is cut after OT_PAIRS overtime pairs with the
remaining (2qp)^OT_PAIRS tail put on the last pair (tests pin the sum and the
closed form p_map_from_q). This is NOT CS2's set (MR12 then MR3 blocks of six:
16-14, 19-17): a Valorant overtime map ends two rounds apart, at any length.

q comes from the map-win chance (q_for_pmap inverts the race), and the map-win
chance from the walk-forward Elo. Two extra draws, both catered to a best-of
series:
  - SERIES STRENGTH (sd sigma_series): the two maps of a series share a
    strength, so 2-0s are as common as the data says, not as independent maps
    would make them. This is the term that fixed maps 1-2 calibration for Dota
    2 (CS2 failed exactly there with independent maps).
  - MAP CLOSENESS (sd sigma_map): each map's own strength draw around the
    series', so stomps and overtimes come as often as observed, not as one q
    per matchup would make them.
Both keep the marginal map-win chance (logit-normal, centred: stats.
logitnormal_nodes).

KILLS ON A MAP, GIVEN ITS SCORELINE (team rounds TR, opponent rounds OR):

    kills ~ NB( u x (A x TR + B x OR), d )
    A, B = level x (w, l) of his role mix
           (x an opponent factor and a map factor: both built, both off —
           stats.OPP_GAMMA / stats.USE_MAP_FACTOR and report.md)

  w / l are kills per won / lost round of each agent role, so a won map
  (13 won rounds) and a lost one (13 lost rounds) differ for every scoreline,
  and a 13-11 grind gives a fragger more than a 13-3 stomp on the lost
  rounds alone. The opponent enters through the scoreline: a stronger side
  takes more of the rounds. u is his form frailty (lognormal, mean 1,
  variance s2), SHARED by the series' maps (the second Dota lesson); d the NB
  variance/mean ratio inside a map.

    map 1     = sum_j w_j sum_k v_k pmf(j, k)
    maps 1-2  = sum_j w_j sum_k v_k pmf(j, k) * pmf(j, k)   (convolution)

  j = series-strength node (5), k = frailty node (5); each pmf(j, k) mixes the
  map-closeness nodes' scorelines.

The shown number is the fair line — the median of the mixture — and the lean
and the edge come from it, so they agree by construction (operator
2026-10-12). Confidence = the calibrated P(lean) (CALIB, from the backtest).

KNOWN SIMPLIFICATIONS, LOGGED SO NOBODY MISTAKES THEM FOR FINDINGS:
  - q is one number per map (attack/defence sides and the economy are inside
    the closeness draw, not modelled);
  - the agent is picked after the veto, so the role enters as his recent mix
    (in the mean), not as a known agent;
  - the map pool is not used (the per-map factor showed no gain);
  - the series and closeness draws keep each map's win chance; the closeness
    draw slightly under-predicts overtimes (9.5% vs 11.1% on the development
    period) while matching mean rounds (20.8 vs 21.0) and stomps (26.7% vs
    25.7%).
"""
from __future__ import annotations

import logging
import math

from . import stats

log = logging.getLogger("baseline.esports.val.model")

MODEL_VERSION = "val-2026.11.24-v1"
WIN_TO = 13
OT_PAIRS = 12
MAX_K_MAP = 80
_SQRT_PI = math.sqrt(math.pi)

# The scoreline set, team rounds first, fixed order (regulation wins, losses,
# then overtime pairs won / lost).
SCEN = ([(WIN_TO, k) for k in range(WIN_TO - 1)] + [(k, WIN_TO) for k in range(WIN_TO - 1)]
        + [(WIN_TO + 1 + j, WIN_TO - 1 + j) for j in range(OT_PAIRS)]
        + [(WIN_TO - 1 + j, WIN_TO + 1 + j) for j in range(OT_PAIRS)])
_N_REG = WIN_TO - 1


# ── scorelines ───────────────────────────────────────────────────────────────
def scoreline_probs(q: float, ot_pairs: int = OT_PAIRS) -> list:
    """P of each scoreline in SCEN at per-round win chance q (sums to 1)."""
    q = min(0.999, max(0.001, float(q)))
    p = 1.0 - q
    reg_w = [math.comb(WIN_TO - 1 + k, k) * q ** WIN_TO * p ** k for k in range(_N_REG)]
    reg_l = [math.comb(WIN_TO - 1 + k, k) * p ** WIN_TO * q ** k for k in range(_N_REG)]
    tie = math.comb(2 * (WIN_TO - 1), WIN_TO - 1) * q ** (WIN_TO - 1) * p ** (WIN_TO - 1)
    split = 2.0 * q * p
    ot_w, ot_l = [], []
    t = tie
    for j in range(ot_pairs):
        ot_w.append(t * q * q)
        ot_l.append(t * p * p)
        t *= split
    if ot_pairs and t > 0:                     # the tail past the last pair, on the last pair
        tot = q * q + p * p
        ot_w[-1] += t * q * q / tot
        ot_l[-1] += t * p * p / tot
    return reg_w + reg_l + ot_w + ot_l


def map_scorelines(q: float) -> list:
    """[(team_rounds, opp_rounds, prob)] for one map."""
    return [(a, b, pr) for (a, b), pr in zip(SCEN, scoreline_probs(q))]


def scoreline_prob(q: float, tr: int, orr: int) -> float:
    """Exact P(final score tr-orr) at round chance q, any overtime length; 0
    for a score a Valorant map cannot end on."""
    q = min(0.999, max(0.001, float(q)))
    p = 1.0 - q
    tr, orr = int(tr), int(orr)
    if tr == WIN_TO and 0 <= orr < WIN_TO - 1:
        return math.comb(WIN_TO - 1 + orr, orr) * q ** WIN_TO * p ** orr
    if orr == WIN_TO and 0 <= tr < WIN_TO - 1:
        return math.comb(WIN_TO - 1 + tr, tr) * p ** WIN_TO * q ** tr
    tie = math.comb(2 * (WIN_TO - 1), WIN_TO - 1) * q ** (WIN_TO - 1) * p ** (WIN_TO - 1)
    if tr - orr == 2 and orr >= WIN_TO - 1:
        return tie * (2 * q * p) ** (orr - (WIN_TO - 1)) * q * q
    if orr - tr == 2 and tr >= WIN_TO - 1:
        return tie * (2 * q * p) ** (tr - (WIN_TO - 1)) * p * p
    return 0.0


def p_map_from_q(q: float) -> float:
    """P(win the map) at round chance q, in closed form (overtime included)."""
    q = min(0.999, max(0.001, float(q)))
    p = 1.0 - q
    reg = sum(math.comb(WIN_TO - 1 + k, k) * q ** WIN_TO * p ** k for k in range(_N_REG))
    tie = math.comb(2 * (WIN_TO - 1), WIN_TO - 1) * q ** (WIN_TO - 1) * p ** (WIN_TO - 1)
    return reg + tie * q * q / (q * q + p * p)


_QTAB = None


def _qtab():
    global _QTAB
    if _QTAB is None:
        import numpy as np
        qs = np.linspace(0.2, 0.8, 3001)
        ps = np.array([p_map_from_q(x) for x in qs])
        _QTAB = (ps, qs)
    return _QTAB


def q_for_pmap(p_map: float) -> float:
    """The per-round chance that gives this map-win chance (p_map_from_q is
    increasing in q; inverted on a fine table)."""
    import numpy as np
    ps, qs = _qtab()
    return float(np.interp(min(0.9995, max(0.0005, float(p_map))), ps, qs))


def expected_rounds(scen: list) -> float:
    return sum((a + b) * pr for a, b, pr in scen)


def scenario_weights(p_map: float, sigma_series: float = 0.0, sigma_map: float = 0.0) -> list:
    """[(w_j, probs over SCEN)]: per series-strength node, the map's scoreline
    distribution mixed over its own closeness nodes."""
    out = []
    for pj, wj in stats.logitnormal_nodes(p_map, sigma_series):
        acc = [0.0] * len(SCEN)
        for pm, vm in stats.logitnormal_nodes(pj, sigma_map):
            pr = scoreline_probs(q_for_pmap(pm))
            for i, x in enumerate(pr):
                acc[i] += vm * x
        out.append((wj, acc))
    return out


def _ln_nodes_vec(p, sigma: float):
    """Vectorised stats.logitnormal_nodes: (nodes (N, 5), weights (5,)) for an
    array of marginal chances."""
    import numpy as np
    p = np.clip(np.asarray(p, dtype=float), 0.005, 0.995)
    if not sigma or sigma <= 1e-6:
        return p[:, None], np.array([1.0])
    zs = np.array([z for z, _ in stats._ZS])
    ws = np.array([w for _, w in stats._ZS])
    lp = np.log(p / (1 - p))
    m = lp * math.sqrt(1.0 + 0.346 * sigma * sigma)
    for _ in range(8):
        e = 1.0 / (1.0 + np.exp(-(m[:, None] + sigma * zs[None, :])))
        f = e @ ws
        d = (e * (1 - e)) @ ws
        m = m - np.where(d > 1e-12, (f - p) / np.maximum(d, 1e-12), 0.0)
    return 1.0 / (1.0 + np.exp(-(m[:, None] + sigma * zs[None, :]))), ws


def _scoreline_prob_vec(q, tr, orr):
    """Exact P(tr-orr) for arrays (q broadcast against tr / orr)."""
    import numpy as np
    q = np.clip(q, 0.001, 0.999)
    p = 1.0 - q
    tr = np.asarray(tr, dtype=float)
    orr = np.asarray(orr, dtype=float)
    out = np.zeros(np.broadcast(q, tr).shape)
    comb = np.array([math.comb(WIN_TO - 1 + k, k) for k in range(WIN_TO - 1)], dtype=float)
    tie = math.comb(2 * (WIN_TO - 1), WIN_TO - 1) * q ** (WIN_TO - 1) * p ** (WIN_TO - 1)
    win = (tr == WIN_TO) & (orr < WIN_TO - 1)
    loss = (orr == WIN_TO) & (tr < WIN_TO - 1)
    otw = (tr - orr == 2) & (orr >= WIN_TO - 1)
    otl = (orr - tr == 2) & (tr >= WIN_TO - 1)
    ko = np.clip(orr, 0, WIN_TO - 2).astype(int)
    kt = np.clip(tr, 0, WIN_TO - 2).astype(int)
    out = np.where(win, comb[ko] * q ** WIN_TO * p ** orr, out)
    out = np.where(loss, comb[kt] * p ** WIN_TO * q ** tr, out)
    out = np.where(otw, tie * (2 * q * p) ** np.maximum(orr - (WIN_TO - 1), 0) * q * q, out)
    out = np.where(otl, tie * (2 * q * p) ** np.maximum(tr - (WIN_TO - 1), 0) * p * p, out)
    return out


def scoreline_loglik(maps_p, sigma_series: float, sigma_map: float) -> float:
    """Sum of log P(observed scoreline | Elo chance, both draws) over
    maps_p = [(p_map, team_rounds, opp_rounds)] — scoreline_logprob for a
    whole sample at once (what stats.fit_sigma_map maximises)."""
    import numpy as np
    if not maps_p:
        return 0.0
    arr = np.asarray(maps_p, dtype=float)
    p, tr, orr = arr[:, 0], arr[:, 1], arr[:, 2]
    nj, wj = _ln_nodes_vec(p, sigma_series)                       # (N, J)
    ps, qs = _qtab()
    tot = np.zeros(len(p))
    for j in range(nj.shape[1]):
        nm, wm = _ln_nodes_vec(nj[:, j], sigma_map)              # (N, M)
        q = np.interp(np.clip(nm, 0.0005, 0.9995), ps, qs)
        pr = _scoreline_prob_vec(q, tr[:, None], orr[:, None])  # (N, M)
        tot += wj[j] * (pr @ wm)
    return float(np.sum(np.log(np.maximum(tot, 1e-9))))


def scoreline_logprob(p_map: float, sigma_series: float, sigma_map: float, tr: int, orr: int) -> float:
    """log P(observed tr-orr | the map's Elo chance, both draws) — what
    stats.fit_sigma_map maximises. A score outside the Valorant set (a
    non-standard format) gets a floor."""
    tot = 0.0
    for pj, wj in stats.logitnormal_nodes(p_map, sigma_series):
        for pm, vm in stats.logitnormal_nodes(pj, sigma_map):
            tot += wj * vm * scoreline_prob(q_for_pmap(pm), tr, orr)
    return math.log(max(tot, 1e-9))


# ── count distributions ──────────────────────────────────────────────────────
def _nb_matrix(mus, dispersion: float, max_k: int):
    """Rows: the NB pmf over 0..max_k for each mean (variance = d x mean;
    Poisson at d <= 1). The same NB as core.odds / esports.cs2.model."""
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
    """[(u_k, v_k)]: a lognormal multiplier, mean 1, variance s2 (5 nodes)."""
    if not s2 or s2 <= 1e-8:
        return [(1.0, 1.0)]
    sig2 = math.log1p(float(s2))
    sig = math.sqrt(sig2)
    return [(math.exp(-0.5 * sig2 + sig * math.sqrt(2.0) * x), w / _SQRT_PI) for x, w in stats.GH5]


def kill_pmfs(A: float, B: float, *, p_map: float, sigma_series: float = 0.0, sigma_map: float = 0.0,
              dispersion: float = 1.25, frailty: float = 0.0, max_k: int = MAX_K_MAP) -> dict:
    """{"m1", "m12"} pmfs (and the centre's scoreline summary) for a player
    scoring A kills per won round and B per lost round."""
    import numpy as np
    d = max(1.0, min(3.0, float(dispersion or 1.0)))
    sw = scenario_weights(p_map, sigma_series, sigma_map)
    tr = np.array([a for a, _ in SCEN], dtype=float)
    orr = np.array([b for _, b in SCEN], dtype=float)
    base = A * tr + B * orr
    m1 = np.zeros(max_k + 1)
    m12 = np.zeros(2 * max_k + 1)
    for u, vk in frailty_nodes(frailty):
        mat = _nb_matrix(base * u, d, max_k)              # one NB row per scoreline
        for wj, probs in sw:
            g = np.asarray(probs) @ mat
            m1 += wj * vk * g
            m12 += wj * vk * np.convolve(g, g)
    return {"m1": [float(x) for x in m1], "m12": [float(x) for x in m12]}


def fair_line(pmf: list) -> float:
    """The median as a continuous number (esports.cs2.model.fair_line): the
    mass at the median integer spread over [k - 1/2, k + 1/2]."""
    tot = sum(pmf) or 1.0
    cdf = 0.0
    for k, p in enumerate(pmf):
        p = p / tot
        if cdf + p >= 0.5:
            return (k - 0.5 + (0.5 - cdf) / p) if p > 0 else float(k)
        cdf += p
    return float(len(pmf) - 1)


def line_probs(pmf: list, line: float) -> dict:
    over = sum(p for k, p in enumerate(pmf) if k > line)
    push = pmf[int(line)] if float(line).is_integer() and 0 <= int(line) < len(pmf) else 0.0
    tot = sum(pmf) or 1.0
    over, push = over / tot, push / tot
    under = max(0.0, 1.0 - over - push)
    settled = over / (1.0 - push) if push < 1.0 else 0.5
    return {"p_over": over, "p_under": under, "p_push": push, "p_over_settled": settled}


# ── calibration of the posted chance ─────────────────────────────────────────
# P = sigma(a + b logit(p_lean)), written here by hand from
# analysis/val_backtest/metrics.json `production_calibration` (never fitted at
# runtime). The window was chosen on the development period ("all": every
# earlier row beat 28 and 56 days on log-loss), so the map is fitted on every
# walk-forward row (2026-02-02 -> 11-24). It is the SEASON-LINE map, the Dota 2
# precedent: a book's line knows the long run, so the season average is the
# closest of the three proxy lines. (L10-line map: kills_m12 a=0.0049
# b=0.8437, kills_m1 0.0195 / 0.8661; blend: 0.0104 / 0.7967, 0.0158 / 0.857.)
# Only service.LIVE_MARKETS are shown.
CALIB: dict = {
    "kills_m12": {"a": -0.0182, "b": 0.829},
    "kills_m1": {"a": 0.0403, "b": 0.8181},
}


def calibrated(p: float, cal: dict = None) -> float:
    p = min(0.999, max(0.001, float(p)))
    if not cal:
        return p
    x = math.log(p / (1.0 - p))
    z = float(cal.get("a", 0.0)) + float(cal.get("b", 1.0)) * x
    return 1.0 / (1.0 + math.exp(-z))


def price(pmf: list, market: str, line: float, calib: dict = None) -> dict:
    """Fair line (the median), the lean from it, settled P(over), calibrated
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


# ── the projection ───────────────────────────────────────────────────────────
# Fitted on the walk-forward backtest (analysis/val_backtest/metrics.json, the
# last refit, 2026-11-23), written here by hand: production reads these; the
# backtest refits them every two weeks from earlier data only. The service
# refits tau and the series sd from the store itself (the same functions);
# sigma_map, d, s2 come from here. Stable across the 22 refits (2026-02-02 ->
# 11-23): sigma_map 1.75 (2.0 twice), d 1.03-1.10, s2 0.0034-0.0053, tau
# 0.62-0.88, sigma_series 0.85-1.25. No mean correction: with the opponent
# factor off, kills given the real scoreline came out at 0.996 of the mean.
FIT = {"sigma_series": 1.0711, "sigma_map": 1.75, "dispersion": 1.0741, "frailty": 0.00398, "tau": 0.6409,
       "bias": 1.0}


def rates_for(prof: dict, rates: dict):
    """(w, l) of his role mix."""
    return stats.mix_rates(prof.get("role_mix") or {"initiator": 1.0}, rates)


def project(prof: dict, market: str, line: float, *, rates: dict, p_map: float, factor: float = 1.0,
            map_factor: float = 1.0, sigma_series: float = None, sigma_map: float = None,
            dispersion: float = None, frailty: float = None, bias: float = None, calib: dict = None) -> dict:
    """Mean and line probabilities for one player-market-line. `prof` is
    stats.profile; `rates` stats.role_rates; `p_map` the (tau-scaled) Elo
    map-win chance; `bias` the population mean correction (FIT). Raises
    ValueError on an unknown market (service.project catches it and returns
    {})."""
    if market not in stats.MARKET_STAT:
        raise ValueError(f"unknown Valorant market {market!r}")
    ss = FIT["sigma_series"] if sigma_series is None else sigma_series
    sm = FIT["sigma_map"] if sigma_map is None else sigma_map
    d = FIT["dispersion"] if dispersion is None else dispersion
    s2 = FIT["frailty"] if frailty is None else frailty
    bz = FIT.get("bias", 1.0) if bias is None else bias
    w, l = rates_for(prof, rates)
    lam = float(prof.get("level") or 1.0)
    lam_w = float(prof.get("level_w") or lam)          # his own won-round / lost-round levels (stats.level_split)
    lam_l = float(prof.get("level_l") or lam)
    A, B = lam_w * factor * map_factor * w * bz, lam_l * factor * map_factor * l * bz
    pm = kill_pmfs(A, B, p_map=p_map, sigma_series=ss, sigma_map=sm, dispersion=d, frailty=s2)
    pmf = pm["m12"] if market == "kills_m12" else pm["m1"]
    out = price(pmf, market, line, calib)
    # the map's scoreline distribution the mixture used (both draws), for the
    # drivers: expected rounds, and kills per map on a win / on a loss
    mix = [0.0] * len(SCEN)
    for wj, probs in scenario_weights(p_map, ss, sm):
        for i, x in enumerate(probs):
            mix[i] += wj * x
    centre = [(a, b, pr) for (a, b), pr in zip(SCEN, mix)]
    pw = sum(pr for a, b, pr in centre if a > b)
    k_win = sum(pr * (A * a + B * b) for a, b, pr in centre if a > b) / pw if pw > 0 else None
    k_loss = sum(pr * (A * a + B * b) for a, b, pr in centre if a < b) / (1 - pw) if pw < 1 else None
    out["inputs"] = {
        "level": round(lam, 4), "level_won_rounds": round(lam_w, 4), "level_lost_rounds": round(lam_l, 4),
        "role": prof.get("role"),
        "role_mix": {k: round(v, 3) for k, v in (prof.get("role_mix") or {}).items()},
        "kills_per_won_round": round(A, 4), "kills_per_lost_round": round(B, 4),
        "kills_map_win": round(k_win, 2) if k_win is not None else None,
        "kills_map_loss": round(k_loss, 2) if k_loss is not None else None,
        "p_map": round(p_map, 4), "q_round": round(q_for_pmap(p_map), 4),
        "exp_rounds_map": round(expected_rounds(centre), 2),
        "opp_factor": round(factor, 4), "map_factor": round(map_factor, 4),
        "sigma_series": round(ss, 4), "sigma_map": round(sm, 4), "dispersion": round(d, 4),
        "frailty_var": round(s2, 5), "mean_correction": round(bz, 4), "maps_sample": prof.get("maps"),
        "acs": round(prof["acs"], 1) if prof.get("acs") else None,
        "kpr": round(prof["kpr"], 3) if prof.get("kpr") else None,
    }
    return out
