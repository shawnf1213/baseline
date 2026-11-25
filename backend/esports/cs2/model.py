"""
CS2 kills / headshots model — SKELETON, SHADOW ONLY (NORTH_STAR rule 4).

THE SHAPE (docs/revamp/PLAN.md; operator requirements 2026-11-09):

    kills on maps 1-2 = sum over the two maps of  rounds × KPR(player, map,
                                                  opponent strength, role, result)

ROUNDS COME FROM MATCH CLOSENESS, AS A SCENARIO MIXTURE — copied in spirit
from tennis's ptgw_scenario_mixture (src/calculations/props.py): there, the
match-win probability fixes the probabilities of four set scorelines and the
prop is priced as a probability-weighted mixture of per-scenario
distributions, never as one mean (rule 5: a bimodal count priced on its mean
misprices). Here:

  1. P(team wins a map) from the rank gap        stats.p_map_win
  2. the per-round win chance q that gives it     q_for_pmap (MR12 race)
  3. every final scoreline and its probability    map_scorelines(q):
        regulation 13-0 … 13-11 / 0-13 … 11-13 (first to 13, MR12),
        12-12 -> overtime blocks of MR3 (first to 4 of 6: 16-12 … 16-14,
        then 19-15 …), truncated after MAX_OT blocks
  4. per scenario, kills ~ NB(mean = rounds × KPR_result, dispersion d)
     where KPR_result is the player's rate on a WON or a LOST map (role-
     aware win/loss ratios when the store has enough rows per role)
  5. per map slot, the pmf is mixed over the maps likely to be played
     (stats.likely_maps) with the player's shrunk per-map KPR
  6. maps 1-2 = the two slots convolved; headshots = binomial thinning of
     the kills pmf by the player's (shrunk) HS%.

Returns the mean, P(over), P(under) and P(push) at a line. The push is kept
separate and the side priced on settled outcomes, the tennis rule.

v2 (cs2-2026.11.25-v2, DARK — STRUCTURE / service.CS2_STRUCTURE): the
Valorant / Dota 2 structure catered to CS2 (stats.py explains each piece):
  - kills per WON round and per LOST round (his role's ratio, normalised by
    his own won-round share) instead of step 4's map-level won / lost KPR;
  - the map-win chance tau-scaled (the Elo is over-confident);
  - a SERIES strength draw shared by the two maps (logit-normal, sd from
    best-of-three sweeps) and each map's own CLOSENESS draw (sd from the
    scorelines' likelihood): stomps 24% and overtimes 10% as observed, where
    one q per matchup gave 13% and 14%;
  - a shared FORM frailty across the series' maps and the NB dispersion,
    both by method of moments on walk-forward residuals;
  - no per-round opponent penalty (the scoreline prices the opponent).

KNOWN SIMPLIFICATIONS, LOGGED HERE SO NOBODY MISTAKES THEM FOR FINDINGS:
  - q is one number per map: CT/T side and economy swings are ignored;
  - v1: the two map slots are independent; both versions draw each slot from
    the same map mix (a veto never repeats a map in reality);
  - AWP role absent from the data (stats.role_proxy) — no AWP adjustment;
  - BETA_MAP / ALPHA_OPP / dispersion are first guesses, to be fitted on
    the store before anything leaves shadow.
"""
from __future__ import annotations

import datetime as _dt
import logging
import math

from . import stats

log = logging.getLogger("baseline.esports.cs2.model")

# v1 (FREEZE_LOG 108): strength from a walk-forward map Elo (stats.EloBook), the
# fair line = the median, calibrated confidence; backtested walk-forward on the
# store (esports/cs2/backtest.py). The 11/23 skeleton rows stay under their own
# version in cs2_shadow and are never pooled with these.
# cs2-2026.11.24-v1 is what production prices with. v2 (the series / closeness
# / form draws over won- and lost-round kill rates, FREEZE_LOG pending) is
# built and backtested but DARK: under the strict bar it fixes most of maps
# 1-2 and passes Headshots Map 1, but Kills Map 1 misses one cell (held-out
# L10-line slope 0.798 < 0.8) where v1 passes, and maps 1-2 still fail at the
# season line (analysis/cs2_backtest/report.md). STRUCTURE (and the service's
# CS2_STRUCTURE env) picks it; nothing changes until the operator names it.
V1_MODEL_VERSION = "cs2-2026.11.24-v1"
V2_MODEL_VERSION = "cs2-2026.11.25-v2"
MODEL_VERSION = V1_MODEL_VERSION
STRUCTURE = "v1"      # project()'s default: "v1" = cs2-2026.11.24-v1 (live), "v2" = cs2-2026.11.25-v2 (dark)
WIN_TO = 13           # MR12: first to 13
OT_TO = 4             # MR3 overtime: first to 4 of 6
MAX_OT = 4
FORM_W = 0.25         # weight of the last-10-maps KPR in the effective rate
DEFAULT_DISPERSION = 1.35
MAX_K_MAP = 70
MAX_K_MAP_V2 = 90     # v2: the frailty's upper nodes on an overtime map need the longer tail

# v2 (cs2-2026.11.25-v2): the constants production reads, written here by hand
# from the walk-forward backtest's last refit (analysis/cs2_backtest/report.md,
# metrics.json `fits`), never fitted at runtime except where the service
# refits from the store itself (tau and sigma_series, by the backtest's own
# functions). sigma_map: each map's closeness draw (scoreline likelihood);
# dispersion: the NB variance / mean inside a map given its scoreline;
# frailty: the variance of the player's form shared by the series' maps.
# Last refit 2026-11-18 (five refits 09-23 -> 11-18: tau 0.42-0.74 as the
# young ratings matured, sigma_series 0.93-1.00, sigma_map 1.75 every time, d
# 1.03-1.11, frailty 0.003-0.005 — the shared form term is small: given the
# real scorelines the two maps' residuals barely co-move).
FIT = {"tau": 0.7376, "sigma_series": 0.9323, "sigma_map": 1.75, "dispersion": 1.1145, "frailty": 0.00287}
# v2's opponent factor elasticity (v1: stats.ELO_OPP_GAMMA = 0.30): OFF. Kills
# are counted per won / lost round and the scoreline mixture already gives an
# underdog fewer won rounds, so v1's per-round penalty counted the opponent
# twice — the Valorant finding, confirmed on CS2's development period only
# (maps before 2026-10-13): with 0.30 the Kills Maps 1-2 raw calibration slope
# was 0.60 / 0.58 / 0.68 (L10 / blend / season lines), at 0 it is 0.99 / 0.98 /
# 1.04, and the mean given the real scorelines moved from 1.0% low to 0.2%
# (analysis/cs2_backtest/report.md, "Development, disclosed").
OPP_GAMMA_V2 = 0.0


# ── scorelines ───────────────────────────────────────────────────────────────
def map_scorelines(q: float, max_ot: int = MAX_OT) -> list:
    """[(team_rounds, opp_rounds, prob)] for one map at per-round win chance q."""
    q = min(0.999, max(0.001, float(q)))
    p = 1.0 - q
    out = []
    for k in range(0, WIN_TO - 1):                       # 13-0 … 13-11 and mirrors
        c = math.comb(WIN_TO - 1 + k, k)
        out.append((WIN_TO, k, c * q ** WIN_TO * p ** k))
        out.append((k, WIN_TO, c * p ** WIN_TO * q ** k))
    tie = math.comb(2 * (WIN_TO - 1), WIN_TO - 1) * q ** (WIN_TO - 1) * p ** (WIN_TO - 1)
    base = WIN_TO - 1                                    # 12-12
    for n in range(1, max_ot + 1):
        for j in range(0, OT_TO - 1):                    # 4-0 … 4-2 within the block
            c = math.comb(OT_TO - 1 + j, j)
            out.append((base + OT_TO, base + j, tie * c * q ** OT_TO * p ** j))
            out.append((base + j, base + OT_TO, tie * c * p ** OT_TO * q ** j))
        tie *= math.comb(2 * (OT_TO - 1), OT_TO - 1) * q ** (OT_TO - 1) * p ** (OT_TO - 1)
        base += OT_TO - 1                                # 15-15, 18-18, …
    if tie > 0:                                          # residual endless-OT mass
        out.append((base + OT_TO, base + OT_TO - 1, tie * q))
        out.append((base + OT_TO - 1, base + OT_TO, tie * p))
    return out


def p_map_from_q(q: float) -> float:
    return sum(pr for a, b, pr in map_scorelines(q) if a > b)


def q_for_pmap(p_map: float, lo: float = 0.2, hi: float = 0.8) -> float:
    """The per-round chance that gives this map-win probability (bisection;
    p_map_from_q is increasing in q)."""
    target = min(0.995, max(0.005, float(p_map)))
    a, b = lo, hi
    if p_map_from_q(a) > target:
        return a
    if p_map_from_q(b) < target:
        return b
    for _ in range(60):
        m = 0.5 * (a + b)
        if p_map_from_q(m) < target:
            a = m
        else:
            b = m
    return 0.5 * (a + b)


def expected_rounds(scen: list) -> float:
    return sum((a + b) * pr for a, b, pr in scen)


# ── v2: the scoreline set as vectors, the series and closeness draws ─────────
# SCEN is map_scorelines' fixed order (regulation 13-k and k-13, the overtime
# blocks, the endless-overtime tail); its probabilities at any round chance q
# are read off a fine q table (_qtab), and q from the map-win chance by the
# same table, so a whole mixture costs a few numpy calls.
SCEN = [(a, b) for a, b, _ in map_scorelines(0.5)]
_QTAB = None


def _qtab():
    global _QTAB
    if _QTAB is None:
        import numpy as np
        qs = np.linspace(0.2, 0.8, 1201)
        probs = np.array([[pr for _, _, pr in map_scorelines(q)] for q in qs])
        probs = probs / probs.sum(axis=1, keepdims=True)
        win = np.array([a > b for a, b in SCEN])
        ps = probs[:, win].sum(axis=1)
        _QTAB = (ps, qs, probs)
    return _QTAB


def scoreline_matrix(p_maps):
    """(N, len(SCEN)): each row the scoreline distribution of a map won with
    chance p (the round chance q that gives p, then map_scorelines(q))."""
    import numpy as np
    ps, qs, probs = _qtab()
    p = np.clip(np.atleast_1d(np.asarray(p_maps, dtype=float)), ps[0], ps[-1])
    q = np.interp(p, ps, qs)
    i = np.clip(np.searchsorted(qs, q), 1, len(qs) - 1)
    w = ((q - qs[i - 1]) / (qs[i] - qs[i - 1]))[:, None]
    return probs[i - 1] * (1.0 - w) + probs[i] * w


def _scen_arrays():
    import numpy as np
    return (np.array([a for a, _ in SCEN], dtype=float), np.array([b for _, b in SCEN], dtype=float))


_SW_CACHE: dict = {}


def scenario_weights(p_map: float, sigma_series: float = 0.0, sigma_map: float = 0.0):
    """(w_j array, (J, S) array): per series-strength node j, the map's
    scoreline distribution mixed over its own closeness nodes. Both draws are
    logit-normal and centred, so the map-win chance stays p_map."""
    import numpy as np
    key = (round(float(p_map), 5), round(float(sigma_series or 0.0), 4), round(float(sigma_map or 0.0), 4))
    hit = _SW_CACHE.get(key)
    if hit is not None:
        return hit
    W, P = [], []
    for pj, wj in stats.logitnormal_nodes(p_map, sigma_series):
        nm = stats.logitnormal_nodes(pj, sigma_map)
        vm = np.array([v for _, v in nm])
        P.append(vm @ scoreline_matrix([x for x, _ in nm]))
        W.append(wj)
    out = (np.array(W), np.array(P))
    if len(_SW_CACHE) > 20000:
        _SW_CACHE.clear()
    _SW_CACHE[key] = out
    return out


def _ln_nodes_vec(p, sigma: float):
    """Vectorised stats.logitnormal_nodes: (nodes (N, J), weights (J,))."""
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


_SCEN_INDEX = {s: i for i, s in enumerate(SCEN)}


def scoreline_loglik(maps_p, sigma_series: float, sigma_map: float) -> float:
    """Sum of log P(observed scoreline | the map's chance, both draws) over
    maps_p = [(p_map of team1, team1 rounds, team2 rounds)]; scores outside
    the MR12 + MR3-overtime set are skipped (what stats.fit_sigma_map
    maximises)."""
    import numpy as np
    rows = [(p, _SCEN_INDEX[(int(a), int(b))]) for p, a, b in maps_p if (int(a), int(b)) in _SCEN_INDEX]
    if not rows:
        return 0.0
    p = np.array([x for x, _ in rows])
    idx = np.array([i for _, i in rows])
    ps, qs, probs = _qtab()
    col = probs[:, idx]                                          # (Q, N): each map's own scoreline column
    nj, wj = _ln_nodes_vec(p, sigma_series)
    tot = np.zeros(len(p))
    ar = np.arange(len(p))
    for j in range(nj.shape[1]):
        nm, wm = _ln_nodes_vec(nj[:, j], sigma_map)
        for m in range(nm.shape[1]):
            q = np.interp(np.clip(nm[:, m], ps[0], ps[-1]), ps, qs)
            i = np.clip(np.searchsorted(qs, q), 1, len(qs) - 1)
            w = (q - qs[i - 1]) / (qs[i] - qs[i - 1])
            pr = col[i - 1, ar] * (1.0 - w) + col[i, ar] * w
            tot += wj[j] * wm[m] * pr
    return float(np.sum(np.log(np.maximum(tot, 1e-12))))


# ── count distributions ──────────────────────────────────────────────────────
# The same negative binomial as core.odds.nb_pmf (mean, variance/mean ratio;
# Poisson at dispersion <= 1 — rule 6: one count distribution), computed for a
# whole vector of means at once by its recurrence, in numpy. A walk-forward
# backtest prices tens of thousands of lines; the per-k Python loop made each
# projection ~0.1 s. Identical numbers (tests pin it against core.odds).
def _nb_matrix(mus, dispersion: float, max_k: int):
    """Rows: the NB pmf over 0..max_k for each mean in `mus` (numpy array)."""
    import numpy as np
    mus = np.maximum(np.asarray(mus, dtype=float), 0.0)
    out = np.empty((len(mus), max_k + 1))
    if dispersion <= 1.0:
        out[:, 0] = np.exp(-mus)
        for k in range(1, max_k + 1):
            out[:, k] = out[:, k - 1] * mus / k
        return out
    r = mus / (dispersion - 1.0)
    q = (dispersion - 1.0) / dispersion          # 1 − p, with p = r / (r + mu) = 1 / dispersion
    out[:, 0] = (1.0 / dispersion) ** r
    for k in range(1, max_k + 1):
        out[:, k] = out[:, k - 1] * (k - 1 + r) / k * q
    return out


def _nb_pmf_vec(mu: float, dispersion: float, max_k: int) -> list:
    return list(_nb_matrix([mu], dispersion, max_k)[0])


def kills_pmf_map(kpr_win: float, kpr_loss: float, scen: list, dispersion: float,
                  max_k: int = MAX_K_MAP) -> list:
    """Mixture over scorelines of NB(rounds × KPR on that result)."""
    import numpy as np
    sc = [(a, b, pr) for a, b, pr in scen if pr > 1e-12]
    if not sc:
        return [0.0] * (max_k + 1)
    mus = [(a + b) * (kpr_win if a > b else kpr_loss) for a, b, _ in sc]
    w = np.array([pr for _, _, pr in sc])
    return list(w @ _nb_matrix(mus, dispersion, max_k))


def convolve(x: list, y: list) -> list:
    import numpy as np
    return list(np.convolve(np.asarray(x, dtype=float), np.asarray(y, dtype=float)))


def thin(pmf: list, h: float) -> list:
    """Binomial thinning: P(H = j) = Σ_k P(K = k) C(k, j) h^j (1-h)^(k-j)."""
    import numpy as np
    h = min(1.0, max(0.0, float(h)))
    p = np.asarray(pmf, dtype=float)
    n = len(p)
    out = np.zeros(n)
    # row k of the binomial(k, h) pmf by recurrence over j, accumulated
    for k in range(n):
        pk = p[k]
        if pk == 0.0:
            continue
        row = np.empty(k + 1)
        row[0] = (1.0 - h) ** k
        if h >= 1.0:
            row[:] = 0.0
            row[k] = 1.0
        else:
            ratio = h / (1.0 - h)
            for j in range(1, k + 1):
                row[j] = row[j - 1] * (k - j + 1) / j * ratio
        out[: k + 1] += pk * row
    return list(out)


_SQRT_PI = math.sqrt(math.pi)


def frailty_nodes(s2: float):
    """[(u_k, v_k)]: a lognormal multiplier with mean 1 and variance s2
    (Gauss-Hermite, 5 nodes); s2 = 0 -> [(1, 1)]. The player's form, SHARED
    by the series' maps (esports/dota2, esports/val)."""
    if not s2 or s2 <= 1e-8:
        return [(1.0, 1.0)]
    sig2 = math.log1p(float(s2))
    sig = math.sqrt(sig2)
    return [(math.exp(-0.5 * sig2 + sig * math.sqrt(2.0) * x), w / _SQRT_PI) for x, w in stats.GH5]


def kill_pmfs(A: float, B: float, *, p_map: float, map_mix=None, sigma_series: float = 0.0,
              sigma_map: float = 0.0, dispersion: float = 1.1, frailty: float = 0.0, max_k: int = None) -> dict:
    """{"m1", "m12"} kill pmfs for a player scoring A kills per WON round and
    B per LOST round (v2):

        one map, scoreline (TR, OR):  kills ~ NB(u x f_map x (A x TR + B x OR), d)
        map 1    = sum_j w_j sum_k v_k g_jk
        maps 1-2 = sum_j w_j sum_k v_k (g_jk * g_jk)

    j = the series-strength node (both maps share it), k = the form frailty
    node u_k (both maps share it), g_jk = the one-map pmf mixed over the map's
    own closeness nodes and over the likely maps (map_mix = [(P(map),
    f_map)]; the two slots draw their map, closeness and NB noise
    independently given j and k)."""
    import numpy as np
    K = int(max_k or MAX_K_MAP_V2)
    d = max(1.0, min(3.0, float(dispersion or 1.0)))
    W, P = scenario_weights(p_map, sigma_series, sigma_map)               # (J,), (J, S)
    tr, orr = _scen_arrays()
    base = float(A) * tr + float(B) * orr                                  # (S,)
    mix = [(float(pm), float(f)) for pm, f in (map_mix or [(1.0, 1.0)]) if pm > 0] or [(1.0, 1.0)]
    pm_arr = np.array([x for x, _ in mix])
    pm_arr = pm_arr / pm_arr.sum()
    f_arr = np.array([f for _, f in mix])
    un = frailty_nodes(frailty)
    u_arr = np.array([u for u, _ in un])
    v_arr = np.array([v for _, v in un])
    mus = f_arr[:, None, None] * u_arr[None, :, None] * base[None, None, :]       # (M, U, S)
    nb = _nb_matrix(mus.ravel(), d, K).reshape(len(f_arr), len(u_arr), len(base), K + 1)
    H = np.einsum("m,musk->usk", pm_arr, nb)                               # the map mix, per (u, scoreline)
    G = np.einsum("js,usk->juk", P, H)                                     # one-map pmf per (j, u)
    m1 = np.einsum("j,u,juk->k", W, v_arr, G)
    m12 = np.zeros(2 * K + 1)
    for j in range(G.shape[0]):
        for u in range(G.shape[1]):
            m12 += W[j] * v_arr[u] * np.convolve(G[j, u], G[j, u])
    return {"m1": m1, "m12": m12, "W": W, "P": P}


def fair_line(pmf: list) -> float:
    """The median as a continuous number: the line at which the over and the
    under are equally likely (the NBA's published projection is the same
    coin-flip point). For a count, the mass at the median integer is spread
    over [k − ½, k + ½]; with this definition a half-point line below it is an
    OVER and above it an UNDER, and on a whole-number line the side with the
    larger settled probability agrees with it too."""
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
    push = pmf[int(line)] if float(line).is_integer() and int(line) < len(pmf) else 0.0
    tot = sum(pmf) or 1.0
    over, push = over / tot, push / tot
    under = max(0.0, 1.0 - over - push)
    settled = over / (1.0 - push) if push < 1.0 else 0.5
    return {"p_over": over, "p_under": under, "p_push": push, "p_over_settled": settled}


# ── calibration of the posted chance ─────────────────────────────────────────
# The confidence shown is the CALIBRATED chance of the lean, fitted on the
# backtest's earlier months and checked on its held-out last month (the NBA's
# 11/03 rule: "Recalibrate confidence so it matches actual hit rates"). A
# logistic map on the logit of the model's P(lean): P = σ(a + b·logit(p)).
# Identity until a backtest has fitted it; the fitted values are written here
# by hand from analysis/cs2_backtest/metrics.json, never at runtime.
#
# v1: fitted on the walk-forward rows of the most recent 28 days (10/27–11/24;
# the store began 8/26, and September's thin histories made the model more
# overconfident than it is on today's fuller ones — a calibration fitted on
# them over-corrected the later weeks). The 28-day rule held on the held-out
# 11/03–11/24 and on 10/13–11/03 for the two map-1 markets; it did NOT hold
# for maps 1-2, which therefore stay off (service.LIVE_MARKETS).
CALIB = {
    "kills_m1": {"a": 0.0561, "b": 0.7445},
    "hs_m1": {"a": 0.0080, "b": 0.8878},
}
# v2 (dark): the same 28-day rule, fitted on the v2 walk-forward rows of the
# last 28 days (2026-10-27 -> 11-24) at the SEASON line (the Dota 2 / Valorant
# precedent: a book's line knows the long run). The L10 / blend maps are in
# analysis/cs2_backtest/metrics.json `production_calibration` (L10: kills_m1
# 0.0882 / 0.9278, hs_m1 -0.0508 / 1.1736, kills_m12 0.0212 / 0.999, hs_m12
# 0.0565 / 0.8636). b > 1 on map 1: v2's raw map-1 chance ran slightly
# under-confident in November.
CALIB_V2: dict = {
    "kills_m1": {"a": -0.0264, "b": 1.1518},
    "hs_m1": {"a": -0.0533, "b": 1.1443},
    "kills_m12": {"a": 0.0049, "b": 1.0102},
    "hs_m12": {"a": -0.0035, "b": 0.9466},
}


def calibrated(p: float, cal: dict = None) -> float:
    p = min(0.999, max(0.001, float(p)))
    if not cal:
        return p
    x = math.log(p / (1.0 - p))
    z = float(cal.get("a", 0.0)) + float(cal.get("b", 1.0)) * x
    return 1.0 / (1.0 + math.exp(-z))


# ── the projection ───────────────────────────────────────────────────────────
def _result_kprs(kpr_eff: float, win_share: float, win_ratio: float, loss_ratio: float):
    """Split a player's average KPR into won-map and lost-map rates whose mix
    at his own historical win share returns the average."""
    w = min(0.95, max(0.05, win_share if win_share is not None else 0.5))
    denom = w * win_ratio + (1.0 - w) * loss_ratio
    if denom <= 0:
        return kpr_eff, kpr_eff
    return kpr_eff * win_ratio / denom, kpr_eff * loss_ratio / denom


def _kpr_eff(profile: dict, refs: dict, form_weight: float):
    kpr_avg = profile.get("kpr") or refs.get("kpr") or 0.67
    form = profile.get("form") or {}
    kpr_eff = kpr_avg
    if form.get("kpr") and (form.get("n") or 0) >= 5:
        kpr_eff = (1 - form_weight) * kpr_avg + form_weight * stats.shrink(form["kpr"], form["n"], kpr_avg)
    return kpr_avg, kpr_eff


def round_rates(profile: dict, refs: dict, kpr_eff: float):
    """(A, B, a, b, s_w): his kills per WON and per LOST round. His role's
    won / lost round multipliers (stats.round_refs: a, b), normalised by his
    own won-round share s_w so that at the round mix his KPR was earned at
    they return his KPR: A s_w + B (1 - s_w) = kpr_eff (the round-level form
    of _result_kprs)."""
    role = (profile.get("role") or {}).get("label") or "rifler"
    rr = refs.get("round") or {}
    ent = rr.get(role) or rr.get("_all") or stats.DEFAULT_ROUND
    a, b = float(ent.get("a") or stats.DEFAULT_ROUND["a"]), float(ent.get("b") or stats.DEFAULT_ROUND["b"])
    sw = profile.get("won_round_share")
    sw = min(0.8, max(0.2, sw if isinstance(sw, (int, float)) else 0.5))
    den = sw * a + (1.0 - sw) * b
    if den <= 0:
        return kpr_eff, kpr_eff, a, b, sw
    return kpr_eff * a / den, kpr_eff * b / den, a, b, sw


def project(profile: dict, market: str, line: float, *, team_rank=None, opp_rank=None, refs: dict,
            map_probs: dict = None, dispersion: float = None, form_weight: float = FORM_W,
            p_map: float = None, opp_factor: float = None, calib: dict = None, structure: str = None,
            sigma_series: float = None, sigma_map: float = None, frailty: float = None) -> dict:
    """Mean and line probabilities for one player-market-line. `profile` is
    stats.player_profile; `refs` is stats.league_refs.

    Strength comes either from ranks (team_rank / opp_rank, the 11/23 shape) or,
    as production and the backtest use it, directly: `p_map` (the map-win
    chance: the tau-scaled Elo in v2) and `opp_factor`.
    `calib` = {"a", "b"} recalibrates P(lean) on the logit scale (CALIB).

    structure "v1" (STRUCTURE, live): the cs2-2026.11.24-v1 model (map-level
    won / lost KPR, independent map slots). "v2" (dark): kills per won / lost
    round over the scoreline mixture with the series strength, map closeness
    and shared form draws (kill_pmfs; sigma_series / sigma_map / frailty /
    dispersion default to FIT; confidence through CALIB_V2)."""
    if market not in stats.MARKET_STAT:
        raise ValueError(f"unknown CS2 market {market!r}")
    if (structure or STRUCTURE) == "v1":
        return _project_v1(profile, market, line, team_rank=team_rank, opp_rank=opp_rank, refs=refs,
                           map_probs=map_probs, dispersion=dispersion, form_weight=form_weight, p_map=p_map,
                           opp_factor=opp_factor, calib=calib)
    stat, nums = stats.MARKET_STAT[market]
    if len(nums) > 2:
        raise ValueError(f"{market!r} is not priced by the v2 structure (maps 1 and 1-2 only)")
    kpr_avg, kpr_eff = _kpr_eff(profile, refs, form_weight)
    opp_f = opp_factor if opp_factor is not None else stats.opponent_factor(opp_rank, profile.get("ref_rank"))
    role = (profile.get("role") or {}).get("label") or "rifler"
    if p_map is None:
        p_map = stats.p_map_win(team_rank, opp_rank)
    A, B, ra, rb, sw = round_rates(profile, refs, kpr_eff * opp_f)
    by_map = profile.get("kpr_by_map") or {}
    raw = profile.get("kpr_raw") or kpr_avg
    mix = []
    for m, pm in (map_probs or {None: 1.0}).items():
        mf = 1.0
        if m is not None and m in by_map and raw:
            mf = (by_map[m].get("kpr") or raw) / raw
        mix.append((pm, mf))
    ss = FIT["sigma_series"] if sigma_series is None else sigma_series
    sm = FIT["sigma_map"] if sigma_map is None else sigma_map
    d = FIT["dispersion"] if dispersion is None else dispersion
    s2 = FIT["frailty"] if frailty is None else frailty
    pm = kill_pmfs(A, B, p_map=p_map, map_mix=mix, sigma_series=ss, sigma_map=sm, dispersion=d, frailty=s2)
    pmf = pm["m12"] if len(nums) > 1 else pm["m1"]
    hs = None
    if stat == "headshots":
        hs = profile.get("hs_pct") or refs.get("hs_pct") or 0.5
        pmf = thin(pmf, hs)
    out = _price(pmf, market, line, calib if calib is not None else CALIB_V2.get(market), version=V2_MODEL_VERSION)
    # what the mixture expects on one map: rounds, and kills on a win / a loss
    import numpy as np
    tr, orr = _scen_arrays()
    centre = pm["W"] @ pm["P"]
    f_bar = sum(p * f for p, f in mix) / (sum(p for p, _ in mix) or 1.0)
    base = (A * tr + B * orr) * f_bar
    win = tr > orr
    pw = float(centre[win].sum())
    k_win = float((centre[win] * base[win]).sum() / pw) if pw > 0 else None
    k_loss = float((centre[~win] * base[~win]).sum() / (1 - pw)) if pw < 1 else None
    out["inputs"] = {
        "kpr_avg": round(kpr_avg, 4), "kpr_eff": round(kpr_eff, 4), "opp_factor": round(opp_f, 4),
        "role": role, "kills_per_won_round": round(A, 4), "kills_per_lost_round": round(B, 4),
        "won_round_share": round(sw, 4), "round_a": round(ra, 4), "round_b": round(rb, 4),
        "kills_map_win": round(k_win, 2) if k_win is not None else None,
        "kills_map_loss": round(k_loss, 2) if k_loss is not None else None,
        "p_map": round(p_map, 4), "q_round": round(q_for_pmap(p_map), 4),
        "exp_rounds_map": round(float((centre * (tr + orr)).sum()), 2),
        "sigma_series": round(ss, 4), "sigma_map": round(sm, 4), "frailty_var": round(s2, 5),
        "team_rank": team_rank, "opp_rank": opp_rank, "ref_rank": profile.get("ref_rank"),
        "dispersion": round(d, 3), "hs_pct": hs, "maps_sample": profile.get("maps"),
        "map_probs": {k: round(v, 3) for k, v in (map_probs or {}).items()} or None,
    }
    return out


def _price(pmf, market: str, line: float, calib: dict = None, version: str = None) -> dict:
    """The interface's numbers for one pmf at one line: the fair line (the
    median), the lean from it, the settled P(over), the calibrated
    confidence (calib None -> the live CALIB; {} -> uncalibrated)."""
    pmf = [float(x) for x in pmf]                 # plain floats out of numpy, for every caller and JSON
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
            "model_version": version or MODEL_VERSION}


def v1_pmfs(profile: dict, *, refs: dict, map_probs: dict = None, dispersion: float = None,
            form_weight: float = FORM_W, p_map: float = None, opp_factor: float = None, team_rank=None,
            opp_rank=None) -> dict:
    """The v1 one-slot pmf and the maps 1-2 sum of two independent slots,
    with the inputs v1 reported (line-independent: the backtest prices every
    line rule off one call)."""
    kpr_avg, kpr_eff = _kpr_eff(profile, refs, form_weight)
    opp_f = opp_factor if opp_factor is not None else stats.opponent_factor(opp_rank, profile.get("ref_rank"))
    role = (profile.get("role") or {}).get("label") or "rifler"
    rr = ((refs.get("by_role") or {}).get(role) or {})
    win_ratio = rr.get("win_ratio") or refs.get("win_ratio") or 1.09
    loss_ratio = rr.get("loss_ratio") or refs.get("loss_ratio") or 0.91
    if p_map is None:
        p_map = stats.p_map_win(team_rank, opp_rank)
    q = q_for_pmap(p_map)
    scen = map_scorelines(q)
    d = dispersion or refs.get("dispersion") or DEFAULT_DISPERSION
    d = max(1.0, min(2.5, d))
    by_map = profile.get("kpr_by_map") or {}
    raw = profile.get("kpr_raw") or kpr_avg
    one = [0.0] * (MAX_K_MAP + 1)
    for m, pm in (map_probs or {None: 1.0}).items():
        mf = 1.0
        if m is not None and m in by_map and raw:
            mf = (by_map[m].get("kpr") or raw) / raw
        base = kpr_eff * mf * opp_f
        kw, kl = _result_kprs(base, profile.get("win_share"), win_ratio, loss_ratio)
        vec = kills_pmf_map(kw, kl, scen, d)
        for k, x in enumerate(vec):
            one[k] += pm * x
    return {"m1": one, "m12": convolve(one, one), "kpr_avg": kpr_avg, "kpr_eff": kpr_eff, "opp_f": opp_f,
            "role": role, "win_ratio": win_ratio, "loss_ratio": loss_ratio, "p_map": p_map, "q": q, "scen": scen,
            "d": d}


def _project_v1(profile: dict, market: str, line: float, *, team_rank=None, opp_rank=None, refs: dict,
                map_probs: dict = None, dispersion: float = None, form_weight: float = FORM_W,
                p_map: float = None, opp_factor: float = None, calib: dict = None) -> dict:
    """The cs2-2026.11.24-v1 projection (map-level won / lost KPR, the two
    map slots independent), unchanged; the backtest's comparison."""
    stat, nums = stats.MARKET_STAT[market]
    v = v1_pmfs(profile, refs=refs, map_probs=map_probs, dispersion=dispersion, form_weight=form_weight,
                p_map=p_map, opp_factor=opp_factor, team_rank=team_rank, opp_rank=opp_rank)
    kpr_avg, kpr_eff, opp_f, role = v["kpr_avg"], v["kpr_eff"], v["opp_f"], v["role"]
    win_ratio, loss_ratio, p_map, q, scen, d = v["win_ratio"], v["loss_ratio"], v["p_map"], v["q"], v["scen"], v["d"]
    pmf = v["m1"] if len(nums) == 1 else (v["m12"] if len(nums) == 2 else convolve(v["m12"], v["m1"]))
    hs = None
    if stat == "headshots":
        hs = profile.get("hs_pct") or refs.get("hs_pct") or 0.5
        pmf = thin(pmf, hs)
    pmf = [float(x) for x in pmf]                 # plain floats out of numpy, for every caller and JSON
    tot = sum(pmf) or 1.0
    mean = sum(k * p for k, p in enumerate(pmf)) / tot
    fair = float(fair_line(pmf))
    lp = {k: float(v) for k, v in line_probs(pmf, line).items()}
    po = lp["p_over_settled"]
    # the lean and the edge come from the fair line, so they agree by
    # construction (operator 2026-10-12); fair_line's definition makes the
    # settled probability agree with it too (tests pin both)
    lean = "OVER" if (fair > float(line) or (fair == float(line) and po >= 0.5)) else "UNDER"
    p_lean = po if lean == "OVER" else 1.0 - po
    cal = calib if calib is not None else CALIB.get(market)
    conf = calibrated(p_lean, cal)
    return {
        "market": market, "line": float(line), "mean": round(mean, 3),
        "projection": round(fair, 2), "edge": round(fair - float(line), 2),
        **{k: round(v, 4) for k, v in lp.items()},
        "lean": lean, "p_lean": round(p_lean, 4), "confidence": int(round(100 * conf)),
        "model_version": V1_MODEL_VERSION,
        "inputs": {
            "kpr_avg": round(kpr_avg, 4), "kpr_eff": round(kpr_eff, 4), "opp_factor": round(opp_f, 4),
            "role": role, "win_ratio": round(win_ratio, 4), "loss_ratio": round(loss_ratio, 4),
            "p_map": round(p_map, 4), "q_round": round(q, 4), "exp_rounds_map": round(expected_rounds(scen), 2),
            "team_rank": team_rank, "opp_rank": opp_rank, "ref_rank": profile.get("ref_rank"),
            "dispersion": round(d, 3), "hs_pct": hs, "maps_sample": profile.get("maps"),
            "map_probs": {k: round(v, 3) for k, v in (map_probs or {}).items()} or None,
        },
    }


# ── shadow ───────────────────────────────────────────────────────────────────
def _et_date(iso: str = None) -> str:
    try:
        from zoneinfo import ZoneInfo
        d = (_dt.datetime.fromisoformat(iso.replace("Z", "+00:00")) if iso
             else _dt.datetime.now(_dt.timezone.utc))
        return d.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    except Exception:  # noqa: BLE001
        return _dt.date.today().isoformat()


def shadow_row(offer: dict, proj: dict, player: dict = None, match_id=None) -> dict:
    """One cs2_shadow row from a book offer (Offer.as_dict) and its projection."""
    from src.books.schema import player_key
    return {
        "slate_date": _et_date(offer.get("start")), "book": offer.get("book"),
        "player": offer.get("player"), "player_key": offer.get("player_key") or player_key(offer.get("player")),
        "player_id": (player or {}).get("id"), "team": offer.get("team"), "opponent": offer.get("opponent"),
        "match_id": match_id, "start": offer.get("start"), "market": proj["market"], "line": proj["line"],
        "mean": proj["mean"], "p_over": proj["p_over_settled"], "p_under": round(1 - proj["p_over_settled"], 4),
        "p_push": proj["p_push"], "lean": proj["lean"], "model_version": proj["model_version"],
        "inputs": proj["inputs"],
    }


def log_shadow(rows: list) -> int:
    """Write projections to cs2_shadow. Logging only — there is no posting
    path in this package until the operator names CS2 live."""
    from . import store
    return store.log_shadow(rows)


def run_shadow(books=None, since_days: int = 180, structure: str = None) -> dict:
    """Fetch CS2 lines through the books layer, project every line with the
    SAME path the Board and the Projections tab use (esports/cs2/service.py:
    Elo strength, calibrated confidence — FREEZE_LOG 108) and log them to
    cs2_shadow, where the esports job grades them: the CS2 record, every
    market (live or not), per model version. `structure` ("v1" / "v2")
    overrides the service's live one — run_shadow_v2 builds the dark v2's
    real-line record beside v1's (rows are keyed by model version). Never
    posts, never raises."""
    from . import lines, service, store
    rep = {"offers": 0, "projected": 0, "logged": 0, "skipped": {}}
    try:
        if not store.ready() and store.init() is None:
            rep["error"] = "no store"
            return rep
        offers, fetch_rep = lines.fetch_lines(books or lines.BOOKS)
        rep["books"] = fetch_rep
        rep["offers"] = len(offers)
        out = []
        for off in offers:
            pr = service.project(off.get("player"), off.get("market"), off.get("line"),
                                 team=off.get("team"), opponent=off.get("opponent"), structure=structure)
            if not pr or pr.get("lean") is None:
                rep["skipped"]["unpriced"] = rep["skipped"].get("unpriced", 0) + 1
                continue
            rep["projected"] += 1
            from src.books.schema import player_key
            out.append({
                "slate_date": _et_date(off.get("start")), "book": off.get("book"), "player": off.get("player"),
                "player_key": off.get("player_key") or player_key(off.get("player")),
                "player_id": pr.get("player_id"), "team": off.get("team"), "opponent": off.get("opponent"),
                "match_id": None, "start": off.get("start"), "market": off.get("market"), "line": pr["line"],
                "mean": pr["projection_mean"], "p_over": pr["p_over"], "p_under": pr["p_under"],
                "p_push": pr["p_push"], "lean": pr["lean"], "model_version": pr["model_version"],
                "inputs": dict(pr.get("drivers") or {}, projection=pr["projection"],
                               confidence=pr["confidence"], edge=pr["edge"]),
            })
        rep["logged"] = log_shadow(out)
        return rep
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.exception("cs2 run_shadow failed: %s", exc)
        rep["error"] = str(exc)[:200]
        return rep


def run_shadow_v2(books=None) -> dict:
    """The dark v2 (cs2-2026.11.25-v2) projected on every book line and logged
    to cs2_shadow under its own version — shadow only, never shown. Not
    scheduled by this package (the lead wires it, e.g. beside run_shadow in
    esports/jobs.py); the existing grading reads every version's rows."""
    return run_shadow(books, structure="v2")


def run_shadow_skeleton(books=None, since_days: int = 180) -> dict:
    """The 11/23 rank-based shadow pass, kept for reference; not scheduled."""
    from . import lines, store
    rep = {"offers": 0, "joined": 0, "projected": 0, "logged": 0, "skipped": {}}
    try:
        if not store.ready() and store.init() is None:
            rep["error"] = "no store"
            return rep
        offers, fetch_rep = lines.fetch_lines(books or lines.BOOKS)
        rep["books"] = fetch_rep
        rep["offers"] = len(offers)
        since = (_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=since_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        allr = store.all_player_maps(since=since)
        if not allr:
            rep["error"] = "empty store — run the backfill first"
            return rep
        refs = stats.league_refs(allr)
        teams = store.teams()
        pool = stats.active_pool(store.rows("maps", since=since, date_col="begin_at"))
        index = lines.build_index(store.players())
        out = []
        for off in offers:
            pl = lines.resolve(off.get("player"), off.get("team"), index, teams)
            if not pl:
                rep["skipped"]["unmatched"] = rep["skipped"].get("unmatched", 0) + 1
                continue
            rep["joined"] += 1
            prow = [r for r in allr if r.get("player_id") == pl["id"]]
            if len(prow) < 3:
                rep["skipped"]["thin_sample"] = rep["skipped"].get("thin_sample", 0) + 1
                continue
            prof = stats.player_profile(prow, allr, teams, refs)
            tid = prof.get("team_id")
            opp_id = lines.team_id_for(off.get("opponent"), teams)
            pa = stats.team_map_pool(store.team_maps(tid, since=since), pool) if tid else None
            pb = stats.team_map_pool(store.team_maps(opp_id, since=since), pool) if opp_id else None
            mp = stats.likely_maps(pa, pb, pool) if (pa and pb) else None
            try:
                proj = project(prof, off["market"], off["line"],
                               team_rank=stats.rank_source(tid, teams), opp_rank=stats.rank_source(opp_id, teams),
                               refs=refs, map_probs=mp)
            except Exception as exc:  # noqa: BLE001
                rep["skipped"]["model_error"] = rep["skipped"].get("model_error", 0) + 1
                log.warning("cs2 projection failed for %s: %s", off.get("player"), exc)
                continue
            rep["projected"] += 1
            out.append(shadow_row(off, proj, pl))
        rep["logged"] = log_shadow(out)
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("cs2 run_shadow failed: %s", exc)
        rep["error"] = str(exc)[:200]
    return rep
