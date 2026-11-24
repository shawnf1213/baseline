"""
NCAAB player props — the projection (docs/models/INTERFACE.md).

    Points · Rebounds · Assists · 3-Pointers Made
    Pts+Reb+Ast · Pts+Reb · Pts+Ast · Reb+Ast
    (Steals · Blocks · Turnovers — priced, shown only if they pass on their own)

EVERY PROJECTION IS MINUTES x RATE, the nba/props.py shape, catered to college:

    stat = projected_minutes                       (recency-weighted, x the blowout curve)
         x per_minute_rate                         (shrunk to position x role; last season early)
         x pace_factor          VOLUME             (tonight's pace / the pace of his sample)
         x opponent_factor      RATE               (tonight's defence / the defences in his sample)
         x market_factor        RATE, scoring only (the team's implied total / the model's)

PACE SCALES VOLUME, DEFENCE SCALES THE RATE, AND THEY ARE SEPARATELY CLAMPED
(stats.PACE_CLAMP, stats.OPP_CLAMP, stats.MARKET_CLAMP) — the NBA rule:
applying a defensive rating to volume as well as rate counts the opponent
twice.

MINUTES AND THE BLOWOUT. College spreads run to 30-40 points, and a starter on
a big favourite sits the last ten minutes. Projected minutes = the player's
recency-weighted minutes x blowout(tonight's spread, his role) / the mean
blowout factor over the games behind those minutes (so a team that is always
a big favourite is not docked twice). The curve's four slopes (favourite /
underdog x starter / bench, beyond a few points of spread) are FITTED,
walk-forward, on the backtest's earlier games (stats.fit_blowout).

THE MARKET IS THE ANCHOR WHERE IT EXISTS (NORTH_STAR rule 6). The game's
DraftKings total and spread (ESPN pickcenter) give the pace the total implies
and the team's implied total; both are blended with the ratings' own numbers
by weights fitted walk-forward on games before (stats.fit_market_weights). A
weight the data does not support is fitted to zero, which is how "use it if
it improves the backtest" is decided — by the walk-forward fit, not by hand.

COMBOS ARE SUMS OF THE COMPONENT PROJECTIONS, NEVER MODELLED SEPARATELY, so
the card cannot print a PRA that disagrees with the three numbers beside it.
Their SPREAD comes from the player's own per-game sums (stats.own_spread),
which carries the real correlation between the parts, shrunk toward the
market's fitted variance function.

THE DISTRIBUTION has the projected mean and a variance = the market's fitted
function (a.mu + b.mu^2 + c.mu^2/n, n = his games; stats.fit_variance) times
his own dispersion ratio shrunk with OWN_VAR_GAMES games (market_
distribution). Its SHAPE is right-skewed and discrete, pushes handled on
whole-number lines: a negative binomial for the count markets (rebounds,
assists, threes, Reb+Ast, steals, blocks, turnovers — their measured skew
matched it), and for points and the points combos the MEASURED shape — the
walk-forward empirical distribution of standardised residuals by band of the
projected mean (stats.fit_shape), because a negative binomial is about twice
as skewed as points are (they arrive in 2s and 3s) and its median sat low
(backtest v3; the nba/distributions.py RATIO_TABLE idea).

THE PUBLISHED PROJECTION IS THE FAIR LINE: THE MEDIAN. Specifically the
median of the continuity-corrected distribution (each integer's mass spread
over [k - 0.5, k + 0.5]), which has the exact property the operator's rule
needs (2026-10-12: a projection above the line with an UNDER beside it is a
bug): for every line, whole or half, projection > line if and only if the
settled P(over) = P(over) / (1 - P(push)) > 0.5. The lean, the edge and the
number shown therefore agree by construction. The mean is projection_mean.

CONFIDENCE is the calibrated chance the lean hits, x 100: logit(P_hit) =
k x logit(P_side) (nba/calibration.py's form), k fitted per market AND per
experience bucket (fewer than 10 / 10-19 / 20+ current-season games — see
CAL_BUCKETS for why one pooled slope fails) on the backtest's earlier part
and re-checked on the held-out last month.

Rule 2: project() returns {} when it cannot price and never raises.
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import math
import os
import threading
import time

from . import stats as S

log = logging.getLogger("baseline.ncaab.model")

SPORT = "ncaab"
MODEL_VERSION = "ncaab-2026.11.24-v1"

# market key (src/books/schema.py MARKETS) -> the per-minute stats it sums
MARKETS = {
    "points": ("pts",), "rebounds": ("reb",), "assists": ("ast",), "threes": ("fg3m",),
    "pts_reb_ast": ("pts", "reb", "ast"), "pts_reb": ("pts", "reb"), "pts_ast": ("pts", "ast"),
    "reb_ast": ("reb", "ast"),
    "steals": ("stl",), "blocks": ("blk",), "turnovers": ("tov",),
}
CORE_MARKETS = ("points", "rebounds", "assists", "threes", "pts_reb_ast", "pts_reb", "pts_ast", "reb_ast")
LABELS = {"points": "Points", "rebounds": "Rebounds", "assists": "Assists", "threes": "3-Pointers Made",
          "pts_reb_ast": "Pts + Reb + Ast", "pts_reb": "Pts + Reb", "pts_ast": "Pts + Ast",
          "reb_ast": "Reb + Ast", "steals": "Steals", "blocks": "Blocks", "turnovers": "Turnovers"}
STAT_LABEL = {"pts": "points", "reb": "rebounds", "ast": "assists", "fg3m": "threes",
              "stl": "steals", "blk": "blocks", "tov": "turnovers"}

MIN_GAMES = 3                 # current-season D1 games before a player is priced at all
MIN_MINUTES = 8.0             # projected minutes below this: not a prop, a lottery ticket
# Games of "average spread" his own dispersion ratio is shrunk with. A sample
# variance from n skewed games has relative noise ~3/n, against a modest real
# spread of dispersion between players, which puts the optimum near 30-40
# games. Checked on the 2025-26 dev window (Dec-Jan): 10 games made points and
# every points combo LESS calibrated than no own term at all (Brier 0.2440 v
# 0.2438, raw slope 0.86 v 0.90); 30 matched "off" on those and beat it on
# threes, steals, blocks and turnovers.
OWN_VAR_GAMES = 30.0
OWN_RATIO_CLAMP = (0.4, 2.5)
DEFAULT_VARIANCE = {          # a.mu + b.mu^2 + c.mu^2/n before a fit exists (rough college dispersions)
    "points": (2.2, 0.02, 0.2), "rebounds": (1.4, 0.03, 0.2), "assists": (1.3, 0.04, 0.2),
    "threes": (1.1, 0.05, 0.2), "pts_reb_ast": (2.4, 0.02, 0.2), "pts_reb": (2.3, 0.02, 0.2),
    "pts_ast": (2.3, 0.02, 0.2), "reb_ast": (1.6, 0.03, 0.2), "steals": (1.05, 0.05, 0.2),
    "blocks": (1.1, 0.15, 0.2), "turnovers": (1.1, 0.04, 0.2),
}
PARAMS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "params.json")
SHOW_FAILED = (os.getenv("NCAAB_SHOW_FAILED", "0") or "0").strip().lower() in ("1", "true", "yes", "on")


# ── parameters ───────────────────────────────────────────────────────────────
def default_params() -> dict:
    return {"model_version": MODEL_VERSION, "pop_k": dict(S.POP_K_DEFAULT),
            "blowout": dict(S.BLOWOUT_DEFAULT), "market": {"w_pace": 0.0, "w_score": 0.0},
            "variance": {m: list(v) for m, v in DEFAULT_VARIANCE.items()},
            "calibration": {m: 1.0 for m in MARKETS}, "bias": {m: 1.0 for m in MARKETS},
            "markets_passed": [], "fitted_through": None}


_params_cache = {"p": None, "at": 0.0}


def load_params() -> dict:
    """params.json (written by `backtest --write-params`, a deliberate manual
    step — a scheduled job never changes what the board prices against),
    over the defaults. Never raises."""
    if _params_cache["p"] is not None and time.time() - _params_cache["at"] < 600:
        return _params_cache["p"]
    p = default_params()
    try:
        if os.path.exists(PARAMS_FILE):
            with open(PARAMS_FILE, encoding="utf-8") as fh:
                d = json.load(fh) or {}
            for k, v in d.items():
                if isinstance(v, dict) and isinstance(p.get(k), dict):
                    p[k] = {**p[k], **v}
                else:
                    p[k] = v
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaab params unreadable, defaults used: %s", str(exc)[:120])
    _params_cache.update(p=p, at=time.time())
    return p


# What members see (FREEZE_LOG 109; src/sportmodels.py reads these): the
# markets whose backtest passed (params.json `markets_passed` — blocks failed
# calibration), and readiness: production's first backfill walks two seasons
# (~7,500 games, ~35 min); until the store's newest final is at most
# READY_MAX_AGE_D old, every number would be built on stale games, so nothing
# is shown. The same check hides the sport out of season or if the job stops.
READY_MAX_AGE_D = 10
_ready_memo = {"at": 0.0, "ok": False}


def live_markets() -> tuple:
    return tuple(m for m in MARKETS if shown(m))


def ready() -> bool:
    now = time.time()
    if now - _ready_memo["at"] < 300:
        return _ready_memo["ok"]
    ok = False
    try:
        from . import store
        if not store.ready():
            store.init()
        newest = store.newest_final_date() if hasattr(store, "newest_final_date") else None
        if newest:
            ok = (_today_et() - _dt.date.fromisoformat(str(newest)[:10])).days <= READY_MAX_AGE_D
    except Exception:  # noqa: BLE001 — not ready is the safe answer
        ok = False
    _ready_memo.update(at=now, ok=ok)
    return ok


def shown(market: str, params: dict = None) -> bool:
    """A market is shown to members only once it passed its backtest
    (INTERFACE.md: a market that fails is simply not shown)."""
    if SHOW_FAILED:
        return market in MARKETS
    return market in set((params or load_params()).get("markets_passed") or [])


# ── distributions ────────────────────────────────────────────────────────────
def pmf(mu: float, var: float, tail: float = 1e-10) -> list:
    """Negative binomial pmf with this mean and variance (Poisson when the
    variance is at or below the mean: an NB cannot be under-dispersed), by
    the recurrence, out to where the tail is negligible."""
    mu = max(1e-6, float(mu))
    var = float(var) if var and var > 0 else mu
    kmax = int(mu + 12.0 * math.sqrt(max(var, mu)) + 12)
    out = []
    if var <= mu * 1.0001:
        p = math.exp(-mu)
        cum = p
        out.append(p)
        k = 0
        while k < kmax and cum < 1.0 - tail:
            p = p * mu / (k + 1)
            out.append(p)
            cum += p
            k += 1
        return out
    r = mu * mu / (var - mu)
    q = mu / (r + mu)
    p = math.exp(r * math.log(r / (r + mu)))
    cum = p
    out.append(p)
    k = 0
    while k < kmax and cum < 1.0 - tail:
        p = p * (k + r) / (k + 1) * q
        out.append(p)
        cum += p
        k += 1
    return out


# Markets priced on the measured shape (stats.fit_shape) once it is fitted;
# the count markets keep the negative binomial, which matched their shape.
SHAPE_MARKETS = ("points", "pts_reb_ast", "pts_reb", "pts_ast")


def shape_pmf(mu: float, var: float, shape: dict) -> list:
    """The measured shape as a pmf on 0, 1, 2 ...: the model's mean and sd
    locate and scale the empirical standardised-residual distribution of
    the mean's band, and each integer takes the mass between its half-points
    (everything below 0.5 is a 0). The same fair_line / line_probs then
    apply, so the projection-lean agreement stays exact. None without a
    table."""
    try:
        zq = S.shape_band(shape, mu)
        if not zq:
            return None
        sd = math.sqrt(max(var, 1e-9))
        kmax = int(mu + max(zq[-1], 6.0) * sd + 10)
        out, prev = [], 0.0
        for j in range(kmax + 1):
            c = 1.0 if j == kmax else S.shape_cdf((j + 0.5 - mu) / sd, zq)
            out.append(max(0.0, c - prev))
            prev = max(prev, c)
        return out
    except Exception:  # noqa: BLE001
        return None


def dist_pmf(mu: float, var: float, market: str, params: dict) -> list:
    """The distribution a market is priced on: the measured shape for the
    points-type markets when params carry one, else the negative binomial."""
    if market in SHAPE_MARKETS:
        sh = (params.get("shape") or {}).get(market)
        if sh:
            pm = shape_pmf(mu, var, sh)
            if pm:
                return pm
    return pmf(mu, var)


def fair_line(pm: list) -> float:
    """The median of the continuity-corrected distribution (see the module
    docstring): the coin-flip point the lean, the edge and the number shown
    all come from."""
    tot = sum(pm) or 1.0
    cum = 0.0
    for k, p in enumerate(pm):
        q = p / tot
        if cum + q >= 0.5:
            return (k - 0.5) + ((0.5 - cum) / q if q > 0 else 0.5)
        cum += q
    return float(len(pm) - 1)


def line_probs(pm: list, line: float) -> dict:
    """P(over) / P(under) / P(push) at a line and the settled P(over) —
    P(over) / (1 - P(push)), the tennis rule."""
    tot = sum(pm) or 1.0
    L = float(line)
    j = math.floor(L)
    whole = abs(L - j) < 1e-9
    below = sum(pm[:max(0, min(len(pm), j))]) / tot           # P(X <= j - 1)
    at = (pm[j] / tot) if 0 <= j < len(pm) else 0.0
    if whole:
        p_push, p_under = at, below
    else:
        p_push, p_under = 0.0, below + at                      # P(X <= j)
    p_over = max(0.0, 1.0 - p_under - p_push)
    settled = p_over / (1.0 - p_push) if p_push < 1.0 else 0.5
    return {"p_over": p_over, "p_under": p_under, "p_push": p_push, "p_over_settled": settled}


def calibrated(p_side: float, k: float) -> float:
    """logit(P_hit) = k x logit(P_side)."""
    return S.sigmoid(float(k) * S.logit(p_side))


# ── calibration by experience (backtest v2, 2026-11-24) ─────────────────────
# ONE SLOPE PER EXPERIENCE BUCKET, NEVER POOLED. The raw model's calibration
# depends on how many games the player has this season: on 2025-26 points
# rows the raw slope was 0.83 at 5-9 games and 1.04 at 10+, and the held-out
# 2026-27 month (5-7 games) read 0.84. A single slope fitted on all earlier
# rows is right for neither group — v1 of the backtest shrank the 10+ rows
# to a calibrated slope of 1.41 while under-shrinking the early ones. Each
# bucket's k is fitted on earlier rows OF THAT BUCKET; a bucket with too few
# rows uses the pooled k ("all"). Monotone in P(side) within a bucket, so the
# lean, the edge and the projection never move — only the confidence.
CAL_BUCKETS = (("lt10", 0, 10), ("10-19", 10, 20), ("20+", 20, 10 ** 6))


def cal_bucket(n) -> str:
    n = int(n or 0)
    for lab, lo, hi in CAL_BUCKETS:
        if lo <= n < hi:
            return lab
    return CAL_BUCKETS[-1][0]


def calibration_k(params: dict, market: str, n) -> float:
    """The calibration slope for a market at n current-season games: the
    bucket's own fit, else the pooled fit, else 1. A bare number (an older
    params file) is used as is."""
    try:
        v = (params.get("calibration") or {}).get(market)
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, dict):
            k = v.get(cal_bucket(n))
            if not isinstance(k, (int, float)):
                k = v.get("all")
            return float(k) if isinstance(k, (int, float)) else 1.0
        return 1.0
    except Exception:  # noqa: BLE001
        return 1.0


# ── the core projection (shared by the backtest and the live path) ──────────
def core(state, pid, season: int, ctx: dict, params: dict) -> dict:
    """Every per-stat projected mean and the drivers behind it, for one
    player and the game in front of him; nothing about any line.

    ctx: {team, opp, spread_team, total, date}. `team` defaults to his newest
    team; without `opp` the matchup terms are 1.000 and say so. {} when the
    player has fewer than MIN_GAMES current-season D1 games or projects under
    MIN_MINUTES. Never raises."""
    try:
        p = state.players.get(pid)
        if p is None:
            return {}
        rt = state.ratings(season) or {}
        smp = S.sample_stats(p, season, state, rt, params.get("blowout"), params.get("pop_k"))
        if not smp or smp["n"] < MIN_GAMES:
            return {}
        team = ctx.get("team") or smp["team"]
        opp = ctx.get("opp")
        spread_t, total = S.num(ctx.get("spread_team")), S.num(ctx.get("total"))
        mk = params.get("market") or {}

        # ── minutes ─────────────────────────────────────────────────────────
        bp = params.get("blowout") or S.BLOWOUT_DEFAULT
        b_tonight = S.blowout_factor(spread_t, smp["mix"], bp)
        b_ratio = b_tonight / (smp["fbar"] or 1.0)
        minutes = max(0.0, min(S.MAX_MINUTES, smp["base"] * b_ratio))
        if minutes < MIN_MINUTES:
            return {}

        # ── the game: pace (volume) and the market's team total ────────────
        ge = S.game_expectation(rt, team, opp, spread_t, total,
                                float(mk.get("w_pace") or 0.0), float(mk.get("w_score") or 0.0)) if opp else {}
        pace_exp = ge.get("pace")
        if pace_exp and smp["pace_sample"]:
            f_pace = max(S.PACE_CLAMP[0], min(S.PACE_CLAMP[1], pace_exp / smp["pace_sample"]))
        else:
            f_pace = 1.0
        mkt_ratio = None
        if ge.get("pts_model") and ge.get("pts_blend") is not None and ge.get("pts_implied") is not None:
            mkt_ratio = ge["pts_blend"] / ge["pts_model"]

        means, drivers, f_opps, f_mkts = {}, {}, {}, {}
        for s in S.BASE_STATS:
            rate = smp["rates"][s]
            metric, side = S.STAT_OPP[s]
            f_opp, idx_t = 1.0, None
            if opp:
                idx_t = S.index_of(rt, metric, side, opp)
                base_idx = smp["opp_sample"].get(s)
                if idx_t is not None and base_idx:
                    f_opp = max(S.OPP_CLAMP[0], min(S.OPP_CLAMP[1], idx_t / base_idx))
            f_mkt = 1.0
            if mkt_ratio is not None:
                f_mkt = 1.0 + S.MARKET_STAT_WEIGHT.get(s, 0.0) * (mkt_ratio - 1.0)
                f_mkt = max(S.MARKET_CLAMP[0], min(S.MARKET_CLAMP[1], f_mkt))
            v = minutes * rate * f_pace * f_opp * f_mkt
            means[s] = v
            f_opps[s], f_mkts[s] = f_opp, f_mkt
            drivers[STAT_LABEL[s]] = {
                "per_minute": round(rate, 5), "opponent_factor": round(f_opp, 4),
                "opponent_index": None if idx_t is None else round(idx_t, 4),
                "sample_opponent_index": (None if smp["opp_sample"].get(s) is None
                                          else round(smp["opp_sample"][s], 4)),
                "market_factor": round(f_mkt, 4), "mean": round(v, 3),
                "rate_parts": smp["rate_parts"][s],
            }
        return {
            "player_id": pid, "name": p.name, "team": team, "opp": opp, "season": season,
            "n": smp["n"], "means": means, "minutes": minutes, "smp": smp,
            "factors": {"blowout": b_ratio, "pace": f_pace, "opp": f_opps, "market": f_mkts},
            "drivers": {
                "minutes": round(minutes, 2), "minutes_base": round(smp["base"], 2),
                "minutes_recent_weighted": round(smp["base_raw"], 2),
                "blowout_factor": round(b_tonight, 4), "blowout_sample_mean": round(smp["fbar"], 4),
                "spread_team": spread_t, "total": total, "role_start_share": round(smp["role"], 3),
                "role_minutes_mix": round(smp["mix"], 3),
                "position": smp["position"], "games": smp["n"], "transfer": smp["transfer"],
                "pace_expected": None if not pace_exp else round(pace_exp, 2),
                "pace_ratings": None if not ge.get("pace_ratings") else round(ge["pace_ratings"], 2),
                "pace_market": None if not ge.get("pace_market") else round(ge["pace_market"], 2),
                "pace_sample": round(smp["pace_sample"], 2), "pace_factor": round(f_pace, 4),
                "team_points_model": None if not ge.get("pts_model") else round(ge["pts_model"], 2),
                "team_points_implied": ge.get("pts_implied"),
                "team_points_blend": None if ge.get("pts_blend") is None else round(ge["pts_blend"], 2),
                "market_weights": {"pace": mk.get("w_pace"), "score": mk.get("w_score")},
                "matchup_applied": bool(opp and rt),
                "stats": drivers,
            },
        }
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaab core failed for %s: %s", pid, str(exc)[:160])
        return {}


def market_distribution(c: dict, market: str, state, params: dict) -> tuple:
    """(mean, variance, basis) of one market from a core() result.

    The mean is the sum of the components. The variance is the market's
    fitted function (stats.fit_variance: a.mu + b.mu^2 for the game's own
    noise + c.mu^2/n for the projection's error, n = his games) times HIS OWN
    dispersion ratio — his per-game sums' variance, rescaled to the
    projection, over the population's a.mu + b.mu^2 at that mean — shrunk
    toward 1 with OWN_VAR_GAMES games. For a combo those per-game sums carry
    the real correlation between the parts (nba/usage.COMBO_PARTS). None when
    absent."""
    try:
        parts = MARKETS.get(market)
        if not parts or not c:
            return None
        mu = sum(c["means"][s] for s in parts)
        if mu <= 0:
            return None
        vp = list((params.get("variance") or {}).get(market) or DEFAULT_VARIANCE[market])
        a, b = float(vp[0]), float(vp[1])
        cc = float(vp[2]) if len(vp) > 2 else DEFAULT_VARIANCE[market][2]
        n = max(1.0, float(c.get("n") or 1))
        v_out = a * mu + b * mu * mu
        v_fit = v_out + cc * mu * mu / n
        p = state.players.get(c["player_id"])
        own = S.own_spread(p, c["season"], parts) if p else None
        ratio = 1.0
        if own and own[0] > 0 and v_out > 0:
            m_own, v_own, n_own = own
            r = v_own * (mu / m_own) ** 2 / v_out
            r = max(OWN_RATIO_CLAMP[0], min(OWN_RATIO_CLAMP[1], r))
            ratio = (n_own * r + OWN_VAR_GAMES) / (n_own + OWN_VAR_GAMES)
            basis = (f"market curve (n={n:.0f}) x own dispersion {ratio:.2f} "
                     f"({n_own} games shrunk with {OWN_VAR_GAMES:g})")
        else:
            basis = f"market curve (n={n:.0f})"
        bias = float(((params.get("bias") or {}).get(market)) or 1.0)
        return mu * bias, max(v_fit * ratio, 1e-6), basis
    except Exception:  # noqa: BLE001
        return None


def price(mu: float, var: float, line, k: float = 1.0, pm: list = None) -> dict:
    """The fair line (median), and — given a line — the probabilities, the
    lean, the edge and the calibrated confidence. `pm` = the distribution to
    price on (dist_pmf); the negative binomial when omitted."""
    pm = pm or pmf(mu, var)
    med = fair_line(pm)
    out = {"projection": round(med, 2), "projection_mean": round(mu, 2), "sd": round(math.sqrt(var), 3)}
    if line is None:
        return out
    lp = line_probs(pm, float(line))
    po = lp["p_over_settled"]
    lean = "OVER" if po >= 0.5 else "UNDER"
    p_side = po if lean == "OVER" else 1.0 - po
    p_hit = calibrated(p_side, k)
    out.update({"line": float(line), "p_over": round(lp["p_over"], 4), "p_under": round(lp["p_under"], 4),
                "p_push": round(lp["p_push"], 4), "p_over_settled": round(po, 4), "lean": lean,
                "edge": round(med - float(line), 2), "p_side": round(p_side, 4),
                "p_hit": round(p_hit, 4), "confidence": int(round(100.0 * p_hit))})
    return out


# ── the live context: the store, read once and cached ───────────────────────
LIVE_TTL = float(os.getenv("NCAAB_LIVE_TTL", "1800") or 1800)
_live = {"ctx": None, "at": 0.0}
_live_lock = threading.Lock()


def _today_et() -> _dt.date:
    try:
        from zoneinfo import ZoneInfo
        return _dt.datetime.now(ZoneInfo("America/New_York")).date()
    except Exception:  # noqa: BLE001
        return (_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(hours=5)).date()


def season_of(d: _dt.date) -> int:
    return d.year + 1 if d.month >= 7 else d.year


def _pkey(name) -> str:
    try:
        from src.books.schema import player_key
        return player_key(name)
    except Exception:  # noqa: BLE001
        return " ".join(str(name or "").lower().replace(".", "").split())


def _team_aliases(t: dict) -> set:
    """Every key a book might print for an ESPN team."""
    out = set()
    try:
        from src.books.schema import team_key
    except Exception:  # noqa: BLE001
        def team_key(x, sport=None):
            return _pkey(x)
    for f in ("abbreviation", "display_name", "short_name", "location"):
        v = t.get(f)
        if v:
            out.add(_pkey(v))
            out.add(team_key(v, "cbb"))
            out.add(_pkey(v).replace(" ", ""))
    if t.get("location") and t.get("nickname"):
        out.add(_pkey(f"{t['location']} {t['nickname']}"))
    out.discard("")
    return out


def live_context(force: bool = False) -> dict:
    """{state, params, players_by_key, team_alias, teams, built_at} from the
    store (both stored seasons), cached for LIVE_TTL. {} when the store is
    empty or unreachable. Never raises."""
    with _live_lock:
        if not force and _live["ctx"] and time.time() - _live["at"] < LIVE_TTL:
            return _live["ctx"]
        try:
            from . import store
            if not store.ready() and store.init() is None:
                return {}
            today = _today_et()
            season = season_of(today)
            corp = store.load_corpus(seasons=[season, season - 1], before=today.isoformat())
            if not corp["player_games"]:
                return {}
            teams = {t["id"]: t for t in corp["teams"]}
            st = S.State(teams)
            st.ingest(corp["games"], corp["team_games"], corp["player_games"])
            by_key = {}
            for pid, ph in st.players.items():
                by_key.setdefault(_pkey(ph.name), []).append(pid)
            alias = {}
            for tid, t in teams.items():
                for a in _team_aliases(t):
                    alias.setdefault(a, set()).add(tid)
            ctx = {"state": st, "params": load_params(), "players_by_key": by_key, "team_alias": alias,
                   "teams": teams, "season": season, "built_at": time.time(), "today": today.isoformat()}
            _live.update(ctx=ctx, at=time.time())
            return ctx
        except Exception as exc:  # noqa: BLE001 — Rule 2
            log.warning("ncaab live_context failed: %s", str(exc)[:200])
            return {}


def _resolve_team(lc: dict, s) -> set:
    if s in (None, ""):
        return set()
    if isinstance(s, int) or (isinstance(s, str) and s.isdigit() and int(s) in lc["teams"]):
        return {int(s)}
    k = _pkey(s)
    return set(lc["team_alias"].get(k) or lc["team_alias"].get(k.replace(" ", "")) or set())


def _resolve_player(lc: dict, player, team=None, player_id=None):
    """The ESPN athlete id for a board name: schema.player_key, the team
    breaking a tie between two players with one name; the most recent player
    when the team cannot. None when unknown."""
    st = lc["state"]
    if player_id is not None:
        try:
            pid = int(player_id)
            if pid in st.players:
                return pid
        except (TypeError, ValueError):
            pass
    cands = list(lc["players_by_key"].get(_pkey(player)) or [])
    if not cands:
        return None
    if len(cands) > 1 and team:
        tids = _resolve_team(lc, team)
        on = [c for c in cands if st.players[c].team in tids]
        if on:
            cands = on
    cands.sort(key=lambda c: (st.players[c].games[-1].date if st.players[c].games else ""), reverse=True)
    return cands[0]


def _tonight(lc: dict, team_id, opp_hint=None, start=None) -> dict:
    """{opp, spread_team, total, home} for the team's game on the start's
    Eastern date, from the store (backfill --upcoming keeps today's boards
    with their odds). Falls back to the opponent the row names."""
    out = {"opp": None, "spread_team": None, "total": None, "home": None}
    try:
        from . import store
        d = None
        if start:
            from .client import et_date
            d = et_date(start)
        d = d or lc.get("today")
        opp_ids = _resolve_team(lc, opp_hint) if opp_hint else set()
        for g in store.games_on(d):
            if team_id not in (g.get("home_id"), g.get("away_id")):
                continue
            home = g.get("home_id") == team_id
            o = g.get("away_id") if home else g.get("home_id")
            if opp_ids and o not in opp_ids:
                continue
            sh = S.num(g.get("spread_home"))
            out.update(opp=o, total=S.num(g.get("total")), home=home,
                       spread_team=(None if sh is None else (sh if home else -sh)))
            return out
        if len(opp_ids) == 1:
            out["opp"] = next(iter(opp_ids))
    except Exception:  # noqa: BLE001
        pass
    return out


def _games_list(lc: dict, pid, market, n: int = 20) -> list:
    st = lc["state"]
    p = st.players.get(pid)
    if not p:
        return []
    parts = MARKETS.get(market) or ("pts",)
    out = []
    for g in reversed(p.games[-n:]):
        t = lc["teams"].get(g.opp) or {}
        out.append({"date": g.date, "opponent": t.get("abbreviation") or str(g.opp),
                    "value": sum(g.stat(s) for s in parts)})
    return out


def project(player, market, line=None, *, team=None, opponent=None, start=None, home=None, **ctx) -> dict:
    """One NCAAB player prop (INTERFACE.md). {} when it cannot price (unknown
    player or market, fewer than MIN_GAMES current-season games, a market not
    yet passed — unless include_failed=True — or any failure). Never raises.

    ctx may carry player_id (ESPN athlete id), spread_team / total (the game
    line, when the caller has it), and include_failed."""
    try:
        if market not in MARKETS:
            return {}
        lc = ctx.pop("_lc", None) or live_context()
        if not lc:
            return {}
        params = lc["params"]
        if not ctx.get("include_failed") and not shown(market, params):
            return {}
        st = lc["state"]
        pid = _resolve_player(lc, player, team, ctx.get("player_id"))
        if pid is None:
            return {}
        ph = st.players[pid]
        team_ids = _resolve_team(lc, team) if team else set()
        team_id = ph.team if (not team_ids or ph.team in team_ids) else next(iter(team_ids))
        tn = _tonight(lc, team_id, opponent, start)
        opp_id = tn["opp"]
        spread_t = ctx.get("spread_team", tn["spread_team"])
        total = ctx.get("total", tn["total"])
        season = season_of(_dt.date.fromisoformat(lc["today"]))
        c = core(st, pid, season, {"team": team_id, "opp": opp_id, "spread_team": spread_t, "total": total},
                 params)
        if not c:
            return {}
        md = market_distribution(c, market, st, params)
        if not md:
            return {}
        mu, var, vbasis = md
        k = calibration_k(params, market, c.get("n"))
        pr = price(mu, var, line, k, pm=dist_pmf(mu, var, market, params))
        teams = lc["teams"]
        out = {
            "sport": SPORT, "player": ph.name, "player_id": pid,
            "team": (teams.get(team_id) or {}).get("abbreviation"),
            "opponent": (teams.get(opp_id) or {}).get("abbreviation") if opp_id else (opponent or None),
            "market": market, "label": LABELS.get(market, market), "line": None if line is None else float(line),
            "projection": pr["projection"], "projection_mean": pr["projection_mean"],
            "model_version": MODEL_VERSION,
            "games": _games_list(lc, pid, market),
        }
        drivers = dict(c["drivers"])
        drivers.update(variance_basis=vbasis, sd=pr["sd"], calibration_k=k,
                       components=({STAT_LABEL[s]: round(c["means"][s], 2) for s in MARKETS[market]}
                                   if len(MARKETS[market]) > 1 else None))
        out["drivers"] = drivers
        if line is not None:
            out.update({kk: pr[kk] for kk in ("p_over", "p_under", "p_push", "lean", "edge", "confidence")})
            out["p_over"] = pr["p_over_settled"]          # the side priced on settled outcomes
            out["p_under"] = round(1.0 - pr["p_over_settled"], 4)
            out["p_over_raw"] = pr["p_over"]
            out["p_under_raw"] = pr["p_under"]
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaab project failed (%s %s): %s", player, market, str(exc)[:200])
        return {}


def price_board(rows, budget_s: float = 25.0, include_failed: bool = False) -> dict:
    """{(player_key, market): ours} for the Board's groups. Reads the store
    only (one cached build, no network per row), stops at the time budget,
    never raises. Markets that have not passed the backtest are skipped
    unless include_failed."""
    out = {}
    try:
        t0 = time.time()
        lc = live_context()
        if not lc:
            return {}
        for r in rows or []:
            if time.time() - t0 > budget_s:
                log.info("ncaab price_board: time budget reached after %d rows", len(out))
                break
            m = (r or {}).get("market")
            if m not in MARKETS or r.get("line") is None:
                continue
            res = project(r.get("player"), m, r.get("line"), team=r.get("team"), opponent=r.get("opponent"),
                          start=r.get("start"), home=r.get("home"), _lc=lc, include_failed=include_failed)
            if not res:
                continue
            key = (r.get("player_key") or _pkey(r.get("player")), m)
            out[key] = {"projection": res["projection"], "line": res["line"], "lean": res.get("lean"),
                        "confidence": res.get("confidence"), "edge": res.get("edge"),
                        "p_over": res.get("p_over"), "model_version": MODEL_VERSION,
                        "opponent": res.get("opponent"), "team": res.get("team"),
                        "prop": LABELS.get(m, m), "tipoff": r.get("start"), "book": None}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaab price_board failed: %s", str(exc)[:200])
    return out


def search(query, limit: int = 20) -> list:
    """[{name, team, id}] for the Projections tab's player picker: every
    stored player whose key holds all the query's words, most recent first."""
    try:
        lc = live_context()
        if not lc:
            return []
        words = _pkey(query).split()
        if not words:
            return []
        st = lc["state"]
        hits = []
        for key, pids in lc["players_by_key"].items():
            if all(w in key for w in words):
                for pid in pids:
                    ph = st.players[pid]
                    hits.append((ph.games[-1].date if ph.games else "", pid, ph))
        hits.sort(key=lambda x: x[0], reverse=True)
        return [{"name": ph.name, "team": (lc["teams"].get(ph.team) or {}).get("abbreviation"), "id": pid}
                for _, pid, ph in hits[:max(1, int(limit))]]
    except Exception:  # noqa: BLE001
        return []


def player_log(name, n: int = 20) -> list:
    """[{date, opponent, minutes, points, rebounds, assists, threes, steals,
    blocks, turnovers, pts_reb_ast, pts_reb, pts_ast, reb_ast}] newest first,
    from the player's stored D1 games (what the projection reads). [] when
    unknown."""
    try:
        lc = live_context()
        if not lc:
            return []
        pid = name if isinstance(name, int) else _resolve_player(lc, name)
        p = lc["state"].players.get(pid) if pid is not None else None
        if not p:
            return []
        out = []
        for g in reversed(p.games[-max(1, int(n)):]):
            t = lc["teams"].get(g.opp) or {}
            row = {"date": g.date, "opponent": t.get("abbreviation") or str(g.opp), "minutes": g.min,
                   "home": bool(g.home), "started": bool(g.starter)}
            for s in S.BASE_STATS:
                row[STAT_LABEL[s]] = g.stat(s)
            for m in ("pts_reb_ast", "pts_reb", "pts_ast", "reb_ast"):
                row[m] = sum(g.stat(s) for s in MARKETS[m])
            out.append(row)
        return out
    except Exception:  # noqa: BLE001
        return []
