"""
NCAAF player props — the projection (docs/models/INTERFACE.md).

    Pass Yards · Rush Yards · Receiving Yards · Receptions
    Rush + Rec Yards · Pass + Rush Yards · Pass Attempts · Completions
    Rush Attempts · (Pass TDs — priced, shown only if it passes on its own)

EVERY PROJECTION IS VOLUME x SHARE x EFFICIENCY, the NFL model's shape
(nfl/props.py, nfl/model2.py) catered to college football:

    pass attempts  = team plays x pass rate x his share of the passes
    completions    = pass attempts x his completion %   x opp x market
    pass yards     = pass attempts x his yards / attempt x opp x market
    pass TDs       = pass attempts x his TD rate        x opp x market
    rush attempts  = team plays x (1 - pass rate) x his carry share
    rush yards     = rush attempts x his yards / carry  x opp x market
    receptions     = team completions x his reception share
    receiving yds  = receptions x his yards / reception x opp x market

  TEAM PLAYS      opponent-adjusted tempo (plays = league x O_team x D_opp:
                  FBS offences run 55 to 85 plays), blended with the plays the
                  market total implies by a weight fitted walk-forward, x the
                  script's plays multiplier (stats.game_expectation).
  PASS RATE       the team's own DE-SCRIPTED pass rate re-scripted with
                  tonight's spread: the nfl/volume.py scenario mixture (win
                  big / win close / lose close / lose big, the final margin ~
                  Normal(-spread, sigma)) with the multipliers and sigma FITTED
                  walk-forward on college games. A big favourite runs more
                  late; a big underdog passes more.
  SHARE           recency-weighted (half-life 4 games), last season and a
                  transfer's old team discounted, barely shrunk (the role's
                  mean share worth 0.3 game: the players books post are
                  selected on volume), blended toward his last three games
                  and the role mean by weights fitted per share kind and role,
                  x the BLOWOUT factor: a starter's share of his team's volume
                  falls when the game is out of hand (the backup plays the
                  fourth quarter) and a reserve's rises — four slopes per
                  share kind, fitted walk-forward (stats.fit_blowout),
                  measured against the blowouts already inside his sample so a
                  team that is always a big favourite is not docked twice.
                  There are NO TARGETS in ESPN's college box: a receiver's
                  volume is his share of the team's COMPLETIONS.
  RECENT FORM     the ratings are slow (a new starting quarterback, an injured
                  receiver corps): team attempts, rushes and completions are
                  blended toward the team's last three games by fitted weights
                  (stats.fit_team_recent).
  OWN HISTORY     each component is finally blended toward the player's own
                  recent and season averages by weights fitted walk-forward
                  per market and role group (stats.fit_own_blend): zero where
                  the structure already uses everything (a back's rushing),
                  real weight where it does not (a receiver's catches).
  EFFICIENCY      recency-weighted (half-life 10 games), shrunk on its
                  EFFECTIVE count (Kish) toward players in his role (QB / RB /
                  WR, read from what he does — the box has no positions) with
                  K fitted by method of moments; x tonight's defence over the
                  defences IN HIS SAMPLE (opponent-adjusted, regressed team
                  ratings); x the market's view of the team's scoring
                  (implied team total / the ratings' points) through a fitted
                  elasticity — the market knows the quarterback news and the
                  weather.

PACE (volume) AND DEFENCE (rate) ARE SEPARATELY CLAMPED (stats.PLAYS_CLAMP /
PR_CLAMP, OPP_CLAMP, MARKET_CLAMP): the opponent never touches volume except
through the spread, which already says how good he is (nfl/ratings.py rule 3).

COMBOS ARE SUMS OF THE COMPONENT PROJECTIONS (Rush + Rec, Pass + Rush), never
modelled separately, so a card cannot print a combo that disagrees with the
parts beside it. Their SPREAD comes from the player's own per-game sums
(stats.own_spread), which carries the real correlation of the parts, shrunk
toward the market's fitted variance function.

THE DISTRIBUTION has the projected mean and a variance = the market's fitted
function (a.mu + b.mu^2 + c.mu^2/n, n = his games; stats.fit_variance) times
his own dispersion ratio shrunk with OWN_VAR_GAMES games. Its SHAPE: the
MEASURED shape (stats.fit_shape — the walk-forward empirical distribution of
standardised residuals by band of the projected mean) for the yardage and
volume markets, because yardage is right-skewed for a receiver, close to
symmetric for a quarterback, and a quarterback's rushing yards go negative
(sacks are rushes in college); a negative binomial for receptions and pass
TDs (small counts) and as every market's fallback before its shape is
fitted. Discrete, pushes handled on whole lines, negative mass counted as
"under" any line.

THE PUBLISHED PROJECTION IS THE FAIR LINE: THE MEDIAN of the
continuity-corrected distribution, which has the operator's property exactly
(2026-10-12: a projection above the line with an UNDER beside it is a bug):
for every line, projection > line iff the settled P(over) > 0.5.

ROLE GROUPS. A quarterback's rushing (sacks are rushes) and a back's, a
back's catches and a receiver's, share a market key and nothing else: each
group has its own fitted variance, shape, level (bias) and calibration
(GROUP_MARKETS / fit_key).

CONFIDENCE is the calibrated chance the lean hits, x 100: logit(P_hit) = k x
logit(P_side), one k per lean side, fitted per market and role group on the
backtest's earlier rows and re-checked on held-out weeks (calibration_k).

OUT OF SCOPE, SAID PLAINLY: quarterback injuries and depth-chart changes.
Books post only active players; the model prices a player on his own recent
share, so a backup promoted this week is priced on his backup share until
games as the starter enter his sample (the nfl v1 failure mode the NFL's v2
fixed with an availability model this package does not have). A receiver
who played and caught nothing is invisible in ESPN's box (stats.py): his
share is measured over games he appears in, which flatters fringe
receivers; a book settles that game at 0.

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

log = logging.getLogger("baseline.ncaaf.model")

SPORT = "ncaaf"
MODEL_VERSION = "ncaaf-2026.11.24-v1"

# market key (src/books/schema.py MARKETS) -> the projected components it sums
MARKETS = {
    "pass_yds": ("pass_yds",), "rush_yds": ("rush_yds",), "rec_yds": ("rec_yds",), "receptions": ("rec",),
    "rush_rec_yds": ("rush_yds", "rec_yds"), "pass_rush_yds": ("pass_yds", "rush_yds"),
    "pass_att": ("pass_att",), "pass_cmp": ("pass_cmp",), "rush_att": ("rush_att",),
    "pass_tds": ("pass_td",),
}
CORE_MARKETS = ("pass_yds", "rush_yds", "rec_yds", "receptions", "rush_rec_yds", "pass_rush_yds",
                "pass_att", "pass_cmp", "rush_att")
LABEL = {"pass_yds": "Pass Yards", "rush_yds": "Rush Yards", "rec_yds": "Receiving Yards",
         "receptions": "Receptions", "rush_rec_yds": "Rush + Rec Yards", "pass_rush_yds": "Pass + Rush Yards",
         "pass_att": "Pass Attempts", "pass_cmp": "Completions", "rush_att": "Rush Attempts",
         "pass_tds": "Pass TDs"}
LABELS = LABEL
COMP_LABEL = {"pass_yds": "pass yards", "rush_yds": "rush yards", "rec_yds": "receiving yards",
              "rec": "receptions", "pass_att": "pass attempts", "pass_cmp": "completions",
              "rush_att": "rush attempts", "pass_td": "pass TDs"}

# ── WHO IS PRICED: the tested population (ncaaf/backtest.py), nothing else ──
# A player with fewer than MIN_GAMES current-season FBS games, or under his
# market's volume floor, is outside what the backtest scored: an unanswerable
# question, not a low-confidence play (nfl/props.py VOLUME_FLOOR).
MIN_GAMES = 4
# market -> (the per-game stat over his current-season games, the floor)
VOLUME_FLOOR = {
    "pass_yds": ("pass_att", 10.0), "pass_att": ("pass_att", 10.0), "pass_cmp": ("pass_att", 10.0),
    "pass_tds": ("pass_att", 10.0), "pass_rush_yds": ("pass_att", 10.0),
    "rush_yds": ("rush_att", 5.0), "rush_att": ("rush_att", 5.0), "rush_rec_yds": ("rush_att", 5.0),
    "rec_yds": ("rec", 2.0), "receptions": ("rec", 2.0),
}
# Rush + Rec is the backs' combo (books post Pass + Rush for quarterbacks)
NON_QB_MARKETS = ("rush_rec_yds",)

# Games of "average spread" his own dispersion ratio is shrunk with (the
# ncaab value: a sample variance from n skewed games has relative noise ~3/n).
OWN_VAR_GAMES = 30.0
OWN_RATIO_CLAMP = (0.4, 2.5)
# a.mu + b.mu^2 + c.mu^2/n before a fit exists (rough college dispersions)
DEFAULT_VARIANCE = {
    "pass_yds": (3.0, 0.08, 0.3), "rush_yds": (6.0, 0.25, 0.3), "rec_yds": (10.0, 0.3, 0.3),
    "receptions": (1.0, 0.08, 0.3), "rush_rec_yds": (8.0, 0.15, 0.3), "pass_rush_yds": (3.0, 0.07, 0.3),
    "pass_att": (1.0, 0.04, 0.3), "pass_cmp": (1.0, 0.05, 0.3), "rush_att": (1.2, 0.08, 0.3),
    "pass_tds": (0.9, 0.02, 0.3),
}
# priced on the measured shape once it is fitted; pass TDs stay negative
# binomial. RECEPTIONS ARE ON THE MEASURED SHAPE BECAUSE OF THE INVISIBLE
# ZERO: a receiver who caught nothing is usually absent from ESPN's box, so
# among the receivers' rows the box shows a 0 for 6% of those projected for
# 2-3 catches where a negative binomial expects 14% (2025, the development
# window); the backs' zeros are visible (they appear through their carries)
# and their 0s matched the NB (13.7% v 16.2%). The model is calibrated to
# what the box records; see the module docstring for what that means for a
# book line, which settles a played 0-catch game as a loss for the OVER.
SHAPE_MARKETS = ("pass_yds", "rush_yds", "rec_yds", "rush_rec_yds", "pass_rush_yds", "pass_att", "pass_cmp",
                 "rush_att", "receptions")

# ── ONE MARKET, TWO PROPS: the role groups fitted on their own ──────────────
# A quarterback's rushing (scrambles, designed runs and every sack, which
# NCAA scoring makes a rush) and a back's rushing share a market key and
# nothing else: on 2025 (the development window) the pooled fit left the
# quarterbacks' rushing-yards calibration slope at 0.13 against the backs'
# 0.92. A back's catches (checkdowns, ~2.5 a game) and a receiver's likewise:
# the backs ran 15% under the pooled level. Each group gets its own variance
# function, shape, level (bias) and calibration — params keyed
# "<market>|qb" / "<market>|rb" — falling back to the market's pooled fit
# while the group is thin. The projection's mean is the same model for all.
GROUP_MARKETS = {"rush_yds": ("QB", "qb"), "rush_att": ("QB", "qb"),
                 "rec_yds": ("RB", "rb"), "receptions": ("RB", "rb")}


def fit_key(market: str, role: str) -> str:
    g = GROUP_MARKETS.get(market)
    return f"{market}|{g[1]}" if (g and role == g[0]) else market


# each projected component and the single market that is it (the own-history
# blend is fitted on that market's rows; combos sum the blended components)
COMP_MARKET = {"pass_yds": "pass_yds", "rush_yds": "rush_yds", "rec_yds": "rec_yds", "rec": "receptions",
               "pass_att": "pass_att", "pass_cmp": "pass_cmp", "rush_att": "rush_att", "pass_td": "pass_tds"}


def own_blend(params: dict, market: str, role: str) -> dict:
    """{"r", "s"}: the fitted own-history weights of a component market for
    the player's role group (else the market's; zeros before any fit)."""
    try:
        w = _pget(params, "own_blend", market, fit_key(market, role)) or {}
        return {"r": float(w.get("r") or 0.0), "s": float(w.get("s") or 0.0)}
    except Exception:  # noqa: BLE001
        return {"r": 0.0, "s": 0.0}


def _pget(params: dict, field: str, market: str, key: str = None):
    """A fitted parameter for the role group's key, else the market's."""
    d = (params or {}).get(field) or {}
    if key and key in d:
        return d[key]
    return d.get(market)
PARAMS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "params.json")
SHOW_FAILED = (os.getenv("NCAAF_SHOW_FAILED", "0") or "0").strip().lower() in ("1", "true", "yes", "on")


# ── parameters ───────────────────────────────────────────────────────────────
def default_params() -> dict:
    return {"model_version": MODEL_VERSION, "rate_k": dict(S.K_RATE_DEFAULT),
            "blowout": {k: dict(S.BLOW_DEFAULT) for k in S.SHARES},
            "script": json.loads(json.dumps(S.SCRIPT_DEFAULT)),
            "team_recent": dict(S.TEAM_RECENT_DEFAULT),
            "share_blend": json.loads(json.dumps(S.SHARE_BLEND_DEFAULT)),
            "market": {"w_pace": 0.0, "w_score": 0.0, "elastic": {s: 0.0 for s in S.MKT_STATS}},
            "own_blend": {},
            "variance": {m: list(v) for m, v in DEFAULT_VARIANCE.items()},
            "shape": {}, "calibration": {m: {"all": 1.0} for m in MARKETS}, "bias": {m: 1.0 for m in MARKETS},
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
        log.warning("ncaaf params unreadable, defaults used: %s", str(exc)[:120])
    _params_cache.update(p=p, at=time.time())
    return p


# What members see (src/sportmodels.py reads live_markets() / LABEL /
# display_drivers): only markets whose backtest passed (params.json
# `markets_passed`), and nothing at all until the store holds a final at
# most READY_MAX_AGE_D old (a first backfill, the off-season, a stopped job).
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
        newest = store.newest_final_date()
        if newest:
            ok = (_today_et() - _dt.date.fromisoformat(str(newest)[:10])).days <= READY_MAX_AGE_D
    except Exception:  # noqa: BLE001 — not ready is the safe answer
        ok = False
    _ready_memo.update(at=now, ok=ok)
    return ok


def shown(market: str, params: dict = None) -> bool:
    """A market is shown to members only once it passed its backtest."""
    if SHOW_FAILED:
        return market in MARKETS
    return market in set((params or load_params()).get("markets_passed") or [])


# ── distributions ────────────────────────────────────────────────────────────
def pmf(mu: float, var: float, tail: float = 1e-10) -> list:
    """Negative binomial pmf with this mean and variance (Poisson when the
    variance is at or below the mean), by the recurrence."""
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


class Dist:
    """A projected count / yardage on the integers through its cdf, P(X <=
    k), so a 300-yard quarterback never needs a 1,000-entry array: the
    measured shape (mass of k = the standardised residual's mass between
    k - 0.5 and k + 0.5, negative k included) or the negative binomial
    (0, 1, 2 ...). The same fair_line / line_probs serve both.

    NEGATIVE YARDS ARE NOT LUMPED AT 0. The first build put every negative
    outcome at 0, which made P(over -1.5) exactly 1 for a pocket passer whose
    recent rushing average was negative — certainty the outcome (-8 on four
    sacks) then contradicted; those rows alone flattened the quarterbacks'
    rushing calibration (development window)."""
    __slots__ = ("mu", "var", "sd", "zq", "cum", "basis")

    def __init__(self, mu: float, var: float, market: str = None, params: dict = None, key: str = None):
        self.mu = max(1e-6, float(mu))
        self.var = max(float(var), 1e-9)
        self.sd = math.sqrt(self.var)
        self.zq, self.cum = None, None
        sh = _pget(params, "shape", market, key) if market in SHAPE_MARKETS else None
        if sh:
            self.zq = S.shape_band(sh, self.mu)
        if self.zq:
            self.basis = "measured shape"
        else:
            pm = pmf(self.mu, self.var)
            tot = sum(pm) or 1.0
            c, acc = [], 0.0
            for p in pm:
                acc += p / tot
                c.append(acc)
            self.cum = c
            self.basis = "negative binomial"

    def cdf(self, k: int) -> float:
        """P(X <= k) for an integer k. The measured shape carries NEGATIVE
        values (a quarterback's rushing yards: every sack is a rush); the
        negative binomial is a count and starts at 0."""
        if self.zq:
            return S.shape_cdf((k + 0.5 - self.mu) / self.sd, self.zq)
        if k < 0:
            return 0.0
        return self.cum[k] if k < len(self.cum) else 1.0

    def mass(self, k: int) -> float:
        return max(0.0, self.cdf(k) - self.cdf(k - 1))


def fair_line(d: Dist) -> float:
    """The median of the continuity-corrected distribution (each integer's
    mass spread over [k - 0.5, k + 0.5]): the coin-flip point the lean, the
    edge and the number shown all come from."""
    if d.zq:
        k = int(math.floor(d.mu + d.sd * S.shape_band_median(d.zq)))
    else:
        k = max(0, int(math.floor(d.mu)))
    for _ in range(100000):
        if (k > 0 or d.zq) and d.cdf(k - 1) >= 0.5:
            k -= 1
        elif d.cdf(k) < 0.5:
            k += 1
        else:
            break
    below, q = d.cdf(k - 1), d.mass(k)
    return (k - 0.5) + ((0.5 - below) / q if q > 0 else 0.5)


def line_probs(d: Dist, line: float) -> dict:
    """P(over) / P(under) / P(push) at a line and the settled P(over) =
    P(over) / (1 - P(push)), the tennis rule."""
    L = float(line)
    j = math.floor(L)
    if abs(L - j) < 1e-9:
        p_push, p_under = d.mass(j), d.cdf(j - 1)
    else:
        p_push, p_under = 0.0, d.cdf(j)
    p_over = max(0.0, 1.0 - p_under - p_push)
    settled = p_over / (1.0 - p_push) if p_push < 1.0 else 0.5
    return {"p_over": p_over, "p_under": p_under, "p_push": p_push, "p_over_settled": settled}


def calibrated(p_side: float, k: float) -> float:
    """logit(P_hit) = k x logit(P_side)."""
    return S.sigmoid(float(k) * S.logit(p_side))


def calibration_k(params: dict, market: str, n=None, key: str = None, side: str = None) -> float:
    """The calibration slope of the market's role group (else the market's)
    for the lean's side ("over" / "under"; else the pooled "all"). A bare
    number is used as is.

    ONE SLOPE PER LEAN SIDE. The nfl/dist2.py finding, here too: a single
    slope left the receivers' OVER leans claiming ~55% and hitting 48-51%
    while their UNDER leans claimed 59% and hit 60% (2025, the development
    window). The NFL fixed it with an intercept, which can put the lean on
    the other side of the projection; one slope per side keeps
    logit(P_hit) = k x logit(P_side) — continuous at 50%, monotone on each
    side — so the projection, the lean and the edge never move, only how sure
    each side's number claims to be."""
    try:
        v = _pget(params, "calibration", market, key)
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, dict):
            k = v.get(side) if side else None
            if not isinstance(k, (int, float)):
                k = v.get("all")
            return float(k) if isinstance(k, (int, float)) else 1.0
        return 1.0
    except Exception:  # noqa: BLE001
        return 1.0


# ── the core projection (shared by the backtest and the live path) ──────────
def core(state, pid, season: int, ctx: dict, params: dict, min_games: int = MIN_GAMES) -> dict:
    """Every component's projected mean and the drivers behind it, for one
    player and the game in front of him; nothing about any line.

    ctx: {team, opp, spread_team, total}. `team` defaults to his newest team;
    without `opp` the matchup terms are 1.000 and say so. {} when the player
    has fewer than `min_games` current-season FBS games. Never raises."""
    try:
        p = state.players.get(pid)
        if p is None:
            return {}
        rt = state.ratings(season) or {}
        smp = S.sample_stats(p, season, state, rt, params)
        if not smp or smp["n"] < min_games:
            return {}
        team = ctx.get("team") or smp["team"]
        opp = ctx.get("opp")
        spread_t, total = S.num(ctx.get("spread_team")), S.num(ctx.get("total"))
        gkey = (team, opp, season, spread_t, total, params.get("fitted_through"), id(params))
        ge = state.ge_cache.get(gkey)
        if ge is None:
            ge = S.game_expectation(state, rt, team, opp, season, spread_t, total, params)
            if len(state.ge_cache) > 5000:
                state.ge_cache.clear()
            state.ge_cache[gkey] = ge
        if not ge:
            return {}

        # ── shares x the blowout factor ─────────────────────────────────────
        shares, blow = {}, {}
        for kind in S.SHARES:
            bp = (params.get("blowout") or {}).get(kind) or S.BLOW_DEFAULT
            f_t = S.blow_factor(spread_t, smp["mix"][kind], bp)
            ratio = f_t / (smp["fbar"][kind] or 1.0)
            blow[kind] = ratio
            shares[kind] = smp["shares"][kind] * ratio
        pass_att = ge["pass_att"] * shares["ds"]
        rush_att = ge["rush_att"] * shares["cs"]
        f_m = ge["f_mkt"]

        # ── efficiency x opponent (vs his sample) x market ──────────────────
        f_opp, idx_t = {}, {}
        for nm in S.RATES:
            f, it = 1.0, None
            if opp and rt:
                it = S.index_of(rt, nm, "D", opp)
                base = smp["opp_sample"].get(nm)
                if it is not None and base:
                    f = max(S.OPP_CLAMP[0], min(S.OPP_CLAMP[1], it / base))
            f_opp[nm], idx_t[nm] = f, it
        r = smp["rates"]
        cmp_rate = min(0.9, r["cmp"] * f_opp["cmp"] * f_m["cmp"])
        completions = ge["completions"] * f_m["cmp"]
        rec = completions * shares["rs"]
        struct = {
            "pass_att": pass_att,
            "pass_cmp": pass_att * cmp_rate,
            "pass_yds": pass_att * r["ypa"] * f_opp["ypa"] * f_m["ypa"],
            "pass_td": pass_att * r["tdr"] * f_opp["tdr"] * f_m["tdr"],
            "rush_att": rush_att,
            "rush_yds": rush_att * r["ypc"] * f_opp["ypc"] * f_m["ypc"],
            "rec": rec,
            "rec_yds": rec * r["ypr"] * f_opp["ypr"] * f_m["ypr"],
        }
        # ── his own production, fitted in (stats.fit_own_blend) ─────────────
        means, own_w = {}, {}
        for s, v in struct.items():
            w = own_blend(params, COMP_MARKET[s], smp["role"])
            ra, sa = smp["recent_avg"][s], smp["per_game"][s]
            means[s] = max(0.01, v + w["r"] * (ra - v) + w["s"] * (sa - v))
            struct[s] = max(0.01, v)
            own_w[s] = w

        def rnd(v, nd=4):
            return None if v is None else round(float(v), nd)
        drivers = {
            "role": smp["role"], "games": smp["n"], "games_last_season": smp["n_prev"],
            "transfer": smp["transfer"], "spread_team": spread_t, "total": total,
            "team_plays": rnd(ge["plays"], 2), "team_plays_ratings": rnd(ge["plays_ratings"], 2),
            "team_plays_market": rnd(ge["plays_market"], 2), "team_plays_own_mean": rnd(ge["plays_own"], 2),
            "plays_script_factor": rnd(ge["plays_script"]),
            "pass_rate": rnd(ge["pass_rate"]), "pass_rate_base": rnd(ge["pass_rate_base"]),
            "pass_rate_script_factor": rnd(ge["pass_rate_script"]),
            "team_pass_att": rnd(ge["pass_att"], 2), "team_rush_att": rnd(ge["rush_att"], 2),
            "team_completions": rnd(completions, 2), "team_cmp_rate": rnd(ge["cmp_rate"]),
            "team_points_model": rnd(ge["pts_model"], 2), "team_points_implied": rnd(ge["pts_implied"], 2),
            "team_points_blend": rnd(ge["pts_blend"], 2), "market_ratio": rnd(ge["mkt_ratio"]),
            "market_factor": {k: rnd(v) for k, v in f_m.items()},
            "pass_share": rnd(shares["ds"]), "pass_share_base": rnd(smp["shares"]["ds"]),
            "carry_share": rnd(shares["cs"]), "carry_share_base": rnd(smp["shares"]["cs"]),
            "reception_share": rnd(shares["rs"]), "reception_share_base": rnd(smp["shares"]["rs"]),
            "blowout_factor": {k: rnd(v) for k, v in blow.items()},
            "completion_pct": rnd(r["cmp"]), "yards_per_attempt": rnd(r["ypa"]), "td_rate": rnd(r["tdr"]),
            "yards_per_carry": rnd(r["ypc"]), "yards_per_reception": rnd(r["ypr"]),
            "opponent_factor": {k: rnd(v) for k, v in f_opp.items()},
            "opponent_index": {k: rnd(v) for k, v in idx_t.items()},
            "sample_opponent_index": {k: rnd(v) for k, v in smp["opp_sample"].items()},
            "rate_parts": smp["rate_parts"], "share_parts": smp["share_parts"],
            "matchup_applied": bool(opp and rt),
            "means": {COMP_LABEL[k]: round(v, 2) for k, v in means.items()},
            "means_structural": {COMP_LABEL[k]: round(v, 2) for k, v in struct.items()},
            "recent_average": {COMP_LABEL[k]: round(v, 2) for k, v in smp["recent_avg"].items()},
            "season_average": {COMP_LABEL[k]: round(v, 2) for k, v in smp["per_game"].items()},
            "own_blend": {COMP_LABEL[k]: {kk: round(vv, 3) for kk, vv in w.items()} for k, w in own_w.items()},
        }
        return {"player_id": pid, "name": p.name, "team": team, "opp": opp, "season": season,
                "n": smp["n"], "role": smp["role"], "per_game": smp["per_game"], "means": means,
                "struct": struct, "smp": smp, "ge": ge,
                "factors": {"opp": f_opp, "mkt": f_m, "blow": blow, "pr_script": ge["pass_rate_script"],
                            "plays_script": ge["plays_script"]},
                "drivers": drivers}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaaf core failed for %s: %s", pid, str(exc)[:160])
        return {}


def in_population(c: dict, market: str) -> bool:
    """The backtest's tested population for a market: MIN_GAMES current-season
    FBS games and the market's volume floor (VOLUME_FLOOR); Rush + Rec for
    non-quarterbacks only."""
    try:
        if not c or c.get("n", 0) < MIN_GAMES:
            return False
        stat, floor = VOLUME_FLOOR[market]
        if (c.get("per_game") or {}).get(stat, 0.0) < floor:
            return False
        if market in NON_QB_MARKETS and c.get("role") == "QB":
            return False
        return True
    except Exception:  # noqa: BLE001
        return False


def market_distribution(c: dict, market: str, state, params: dict) -> tuple:
    """(mean, variance, basis) of one market from a core() result: the sum of
    the components x the walk-forward bias; the variance = the market's
    fitted function x HIS OWN dispersion ratio (his per-game sums' variance
    rescaled to the projection, over the population's at that mean) shrunk
    toward 1 with OWN_VAR_GAMES games — for a combo those sums carry the real
    correlation of the parts. None when absent."""
    try:
        parts = MARKETS.get(market)
        if not parts or not c:
            return None
        mu = sum(c["means"][s] for s in parts)
        if mu <= 0:
            return None
        key = fit_key(market, c.get("role"))
        vp = list(_pget(params, "variance", market, key) or DEFAULT_VARIANCE[market])
        a, b = float(vp[0]), float(vp[1])
        cc = float(vp[2]) if len(vp) > 2 else DEFAULT_VARIANCE[market][2]
        dd = float(vp[3]) if len(vp) > 3 else 0.0
        n = max(1.0, float(c.get("n") or 1))
        v_out = a * mu + b * mu * mu + dd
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
        if key != market:
            basis += f", {key.split('|')[1].upper()} group"
        bias = float(_pget(params, "bias", market, key) or 1.0)
        return mu * bias, max(v_fit * ratio, 1e-6), basis
    except Exception:  # noqa: BLE001
        return None


def price(mu: float, var: float, line, k=1.0, market: str = None, params: dict = None,
          key: str = None) -> dict:
    """The fair line (median), and — given a line — the probabilities, the
    lean, the edge and the calibrated confidence. `k` is a slope or
    {"over": k, "under": k} (calibration_k per side)."""
    d = Dist(mu, var, market, params, key)
    med = fair_line(d)
    out = {"projection": round(med, 2), "projection_mean": round(mu, 2), "sd": round(math.sqrt(var), 3),
           "dist_basis": d.basis}
    if line is None:
        return out
    lp = line_probs(d, float(line))
    po = lp["p_over_settled"]
    lean = "OVER" if po >= 0.5 else "UNDER"
    p_side = po if lean == "OVER" else 1.0 - po
    k_side = float(k.get("over" if lean == "OVER" else "under", 1.0)) if isinstance(k, dict) else float(k)
    p_hit = calibrated(p_side, k_side)
    out.update({"line": float(line), "p_over": round(lp["p_over"], 4), "p_under": round(lp["p_under"], 4),
                "p_push": round(lp["p_push"], 4), "p_over_settled": round(po, 4), "lean": lean,
                "edge": round(med - float(line), 2), "p_side": round(p_side, 4),
                "p_hit": round(p_hit, 4), "confidence": int(round(100.0 * p_hit))})
    return out


# ── the live context: the store, read once and cached ───────────────────────
LIVE_TTL = float(os.getenv("NCAAF_LIVE_TTL", "1800") or 1800)
_live = {"ctx": None, "at": 0.0}
_live_lock = threading.Lock()


def _today_et() -> _dt.date:
    try:
        from zoneinfo import ZoneInfo
        return _dt.datetime.now(ZoneInfo("America/New_York")).date()
    except Exception:  # noqa: BLE001
        return (_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(hours=5)).date()


def season_of(d: _dt.date) -> int:
    """August-December belong to that year's season, January bowls to the
    previous year's (ESPN's convention)."""
    return d.year if d.month >= 7 else d.year - 1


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
            out.add(team_key(v, "cfb"))
            out.add(_pkey(v).replace(" ", ""))
    if t.get("location") and t.get("nickname"):
        out.add(_pkey(f"{t['location']} {t['nickname']}"))
    out.discard("")
    return out


def live_context(force: bool = False) -> dict:
    """{state, params, players_by_key, team_alias, teams, ...} from the store
    (this season and last), cached for LIVE_TTL. {} when the store is empty
    or unreachable. Never raises."""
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
            log.warning("ncaaf live_context failed: %s", str(exc)[:200])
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
    """{opp, spread_team, total, home, fbs_game} for the team's game on the
    start's Eastern date (else its next stored game within a week), from the
    store (backfill --upcoming keeps the coming boards with their lines).
    Falls back to the opponent the row names."""
    out = {"opp": None, "spread_team": None, "total": None, "home": None, "fbs_game": None}
    try:
        from . import store
        days = []
        if start:
            from .client import et_date
            d0 = et_date(start)
            if d0:
                days = [d0]
        if not days:
            t0 = _dt.date.fromisoformat(lc.get("today"))
            days = [(t0 + _dt.timedelta(days=i)).isoformat() for i in range(8)]
        opp_ids = _resolve_team(lc, opp_hint) if opp_hint else set()
        for d in days:
            for g in store.games_on(d):
                if team_id not in (g.get("home_id"), g.get("away_id")):
                    continue
                home = g.get("home_id") == team_id
                o = g.get("away_id") if home else g.get("home_id")
                if opp_ids and o not in opp_ids:
                    continue
                sh = S.num(g.get("spread_home"))
                out.update(opp=o, total=S.num(g.get("total")), home=home, fbs_game=g.get("fbs_game"),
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
    parts = MARKETS.get(market) or ("pass_yds",)
    out = []
    for g in reversed(p.games[-n:]):
        t = lc["teams"].get(g.opp) or {}
        out.append({"date": g.date, "opponent": t.get("abbreviation") or str(g.opp),
                    "value": sum((g.stat(s) or 0) for s in parts)})
    return out


def project(player, market, line=None, *, team=None, opponent=None, start=None, home=None, **ctx) -> dict:
    """One NCAAF player prop (INTERFACE.md). {} when it cannot price: an
    unknown player or market, outside the tested population (fewer than
    MIN_GAMES current-season FBS games, under the market's volume floor), a
    game against an FCS opponent (the model was not fitted on those), a
    market not yet passed — unless include_failed=True — or any failure.
    Never raises.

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
        if tn.get("fbs_game") == 0:
            return {}
        opp_id = tn["opp"]
        spread_t = ctx.get("spread_team", tn["spread_team"])
        total = ctx.get("total", tn["total"])
        season = lc.get("season") or season_of(_dt.date.fromisoformat(lc["today"]))
        c = core(st, pid, season, {"team": team_id, "opp": opp_id, "spread_team": spread_t, "total": total},
                 params)
        if not c or not in_population(c, market):
            return {}
        md = market_distribution(c, market, st, params)
        if not md:
            return {}
        mu, var, vbasis = md
        key = fit_key(market, c.get("role"))
        k = {s: calibration_k(params, market, c.get("n"), key, s) for s in ("over", "under")}
        pr = price(mu, var, line, k, market, params, key)
        teams = lc["teams"]
        out = {
            "sport": SPORT, "player": ph.name, "player_id": pid,
            "team": (teams.get(team_id) or {}).get("abbreviation"),
            "opponent": (teams.get(opp_id) or {}).get("abbreviation") if opp_id else (opponent or None),
            "market": market, "label": LABEL.get(market, market), "line": None if line is None else float(line),
            "projection": pr["projection"], "projection_mean": pr["projection_mean"],
            "model_version": MODEL_VERSION,
            "games": _games_list(lc, pid, market),
        }
        drivers = dict(c["drivers"])
        drivers.update(variance_basis=vbasis, sd=pr["sd"], distribution=pr["dist_basis"], calibration_k=k,
                       fit_group=key,
                       components=({COMP_LABEL[s]: round(c["means"][s], 2) for s in MARKETS[market]}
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
        log.warning("ncaaf project failed (%s %s): %s", player, market, str(exc)[:200])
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
                log.info("ncaaf price_board: time budget reached after %d rows", len(out))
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
                        "prop": LABEL.get(m, m), "tipoff": r.get("start"), "book": None}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaaf price_board failed: %s", str(exc)[:200])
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
    """[{date, opponent, home, pass_cmp, pass_att, pass_yds, pass_tds,
    rush_att, rush_yds, receptions, rec_yds, rush_rec_yds, pass_rush_yds}]
    newest first, from the player's stored FBS v FBS games (what the
    projection reads). [] when unknown."""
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
            row = {"date": g.date, "opponent": t.get("abbreviation") or str(g.opp), "home": bool(g.home),
                   "pass_cmp": g.pass_cmp, "pass_att": g.pass_att, "pass_yds": g.pass_yds, "pass_tds": g.pass_td,
                   "rush_att": g.rush_att, "rush_yds": g.rush_yds, "receptions": g.rec, "rec_yds": g.rec_yds}
            row["rush_rec_yds"] = (g.rush_yds or 0) + (g.rec_yds or 0)
            row["pass_rush_yds"] = (g.pass_yds or 0) + (g.rush_yds or 0)
            out.append(row)
        return out
    except Exception:  # noqa: BLE001
        return []


# ── what members see as "What the model used" (src/sportmodels.py calls it) ─
def _fmt(v, nd=2, unit=""):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return f"{round(float(v), nd):g}{unit}"
    return str(v)


def _pct(v):
    return f"{round(100 * float(v), 1):g}%" if isinstance(v, (int, float)) else None


def display_drivers(market: str, d: dict) -> dict:
    """{label: formatted value}: a short, labelled list of the inputs behind
    one market (the full set stays in drivers_raw). Never raises."""
    try:
        d = d or {}
        opp = d.get("opponent_factor") or {}
        mkt = d.get("market_factor") or {}
        blow = d.get("blowout_factor") or {}
        parts = MARKETS.get(market) or ()
        rows = [("Team plays (projected)", _fmt(d.get("team_plays"), 1)),
                ("Team spread", _fmt(d.get("spread_team"), 1)), ("Game total", _fmt(d.get("total"), 1))]
        if any(p in parts for p in ("pass_yds", "pass_att", "pass_cmp", "pass_td")):
            rows += [("Pass rate (projected)", _pct(d.get("pass_rate"))),
                     ("Team pass attempts (projected)", _fmt(d.get("team_pass_att"), 1)),
                     ("His share of the passes", _pct(d.get("pass_share"))),
                     ("Blowout factor (passes)", _fmt(blow.get("ds"), 3))]
            if "pass_cmp" in parts:
                rows += [("Completion % (shrunk)", _pct(d.get("completion_pct"))),
                         ("Opponent factor (completion %)", _fmt(opp.get("cmp"), 3))]
            if "pass_yds" in parts:
                rows += [("Yards per attempt (shrunk)", _fmt(d.get("yards_per_attempt"), 2)),
                         ("Opponent factor (yards per attempt)", _fmt(opp.get("ypa"), 3)),
                         ("Market factor (yards per attempt)", _fmt(mkt.get("ypa"), 3))]
            if "pass_td" in parts:
                rows += [("TD rate (shrunk)", _pct(d.get("td_rate"))),
                         ("Opponent factor (TD rate)", _fmt(opp.get("tdr"), 3))]
        if any(p in parts for p in ("rush_yds", "rush_att")):
            rows += [("Team rushes (projected)", _fmt(d.get("team_rush_att"), 1)),
                     ("His share of the carries", _pct(d.get("carry_share"))),
                     ("Blowout factor (carries)", _fmt(blow.get("cs"), 3))]
            if "rush_yds" in parts:
                rows += [("Yards per carry (shrunk)", _fmt(d.get("yards_per_carry"), 2)),
                         ("Opponent factor (yards per carry)", _fmt(opp.get("ypc"), 3)),
                         ("Market factor (yards per carry)", _fmt(mkt.get("ypc"), 3))]
        if any(p in parts for p in ("rec", "rec_yds")):
            rows += [("Team completions (projected)", _fmt(d.get("team_completions"), 1)),
                     ("His share of the catches", _pct(d.get("reception_share"))),
                     ("Blowout factor (catches)", _fmt(blow.get("rs"), 3))]
            if "rec_yds" in parts:
                rows += [("Yards per reception (shrunk)", _fmt(d.get("yards_per_reception"), 2)),
                         ("Opponent factor (yards per catch)", _fmt(opp.get("ypr"), 3))]
        comps = d.get("components") or {}
        for k, v in comps.items():
            rows.append((f"{k.capitalize()} (projected)", _fmt(v, 1)))
        rows += [("Games this season", _fmt(d.get("games"), 0)), ("Role", d.get("role")),
                 ("Transfer", "yes" if d.get("transfer") else None)]
        return {k: v for k, v in rows if v not in (None, "")}
    except Exception:  # noqa: BLE001
        return {}
