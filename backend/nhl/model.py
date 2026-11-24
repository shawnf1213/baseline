"""
NHL player props — the projection model (docs/models/INTERFACE.md).

    Shots on Goal · Goals · Assists · Points · Blocked Shots · Hits · Saves

EVERY SKATER PROJECTION IS TIME ON ICE x RATE, the nba/props.py shape
(minutes x per-minute rate x pace x opponent) catered to hockey:

    stat = projected TOI                     (volume: his own recent workload)
         x per-60 rate                       (his production, shrunk to players in his role)
         x opponent factor                   (what tonight's opponent allows)
         x home factor                       (league home/away ratio, where it earns its place)
         x arena factor                      (hits / blocks: the scorer bias — tested, NOT used)

  TOI           an exponentially weighted mean of his ice time, half-life 4
                games (fitted: the shortest window that does not chase single
                games). Hockey's volume driver: a line or power-play promotion
                moves TOI within days and every counting stat with it. A
                scratch or an injury is OUT OF SCOPE — the model prices only
                players with recent games (MAX_MISSED) and assumes he plays
                his usual minutes.

  Per-60 rate   weighted counts over weighted minutes, shrunk by the minutes
                behind it toward PLAYERS IN HIS ROLE:
                    rate = (count + K x role_rate) / (minutes + K)
                The role is his recent ice time (an EW mean over ~10 games,
                in 2-minute bands: a first-liner is compared with first-
                liners, not with every forward); stats.py pools the league's
                production by the role each player held going into each
                game. One F/D mean was the first design and the backtest's
                coherence check rejected it: it dragged stars down and depth
                players up (points 8 % under for the 80-95th percentile of
                producers, 14 % over for the bottom 40 %, 2025-26). The role
                target won on deviance in every market. K is in minutes and
                fitted per market: hits are the most personal stat on the
                board (K = 30, a 20-game half-life — style and role); shots
                and blocked shots K = 240; assists K = 960 — a player's own
                assist rate is noise until a great many minutes are behind
                it, and his role carries most of what is knowable.
                AT A SEASON BOUNDARY his accumulated rates are multiplied by
                0.7 (season_disc): half-lives count games, so without it last
                season's 82 games would sit at full weight beside this
                season's first 15. Fitted on the 2026-27 rows before the held-
                out month (the only earlier rows that cross a boundary); the
                gain is small — off-season role change is not a big effect.

  Opponent      the opponent's per-game allowance against the league per-
                team-game average, regressed toward 1 by its (weighted)
                games: 1 + (raw - 1) x n / (n + k). What "allowance" means
                is market-specific — shots on goal it concedes; hits its
                players absorb; its shot attempts that get blocked; goals it
                concedes (assists follow team goals); goals per shot it
                concedes (finishing, on top of the shots term).
                PACE IS NOT A SEPARATE TERM. NHL games are 60 minutes and
                ice time already carries the volume; shot volume against is
                the opponent factor itself — applying a second "pace" term
                to shots would count the opponent twice (the nba/ratings.py
                rule).

  Goals         shots x shooting %, the shooting % shrunk by 200 shots toward
                the shooting % of players in his role (forwards ~13 %,
                defence ~6 % overall in this data; depth players finish worse
                than top-liners, which a single F/D target missed: the bottom
                40 % of producers' goals ran 10 % over projection with it).
                Finishing is mostly noise until hundreds of shots.

  Points        goals + assists, computed from the components and NEVER
                modelled separately, so a card can never print points that
                disagree with the goals and assists beside it. Its SPREAD
                follows the NBA COMBO rule (nba/usage.py): measured on the
                per-game points totals, never built by assuming goals and
                assists are independent (they rise together in a big night).
                The rule's per-player part — his own variance-to-mean ratio
                over his last 30 games, shrunk toward the league's by k_disp
                games — is implemented and was FITTED TO ZERO WEIGHT: the
                league dispersion, fitted on the totals themselves, carries
                the correlation, and a 30-game ratio only adds noise (PARAMS).

  Saves         only goalies who started recently (MAX_MISSED_STARTS). Shots
                against = league goalie shots per team-game x the opponent's
                shots-on-goalies factor x his team's goalie-shots-against
                factor (both regressed by games; a log5-style product of the
                two blended rates) x a home factor. Saves = those shots
                thinned by his save %, shrunk toward the league's (~.895) by
                shots faced. The shrinkage fitted light (500 shots) but the
                profile is flat — the league save % in his place costs almost
                nothing (deviance 2.0955 vs 2.0943); the shots-against terms
                carry the market (2.094 vs 2.266 with league shots alone).
                The negative binomial is closed under binomial thinning:
                NB(mu, d) shots thinned at sv is NB(sv x mu, 1 + sv x (d - 1))
                saves, exact.
                A START CUT SHORT (pulled or hurt, < 50 min) faces a fraction
                of the shots and is the fat left tail of every saves line,
                so saves are a two-part mixture: full game / cut short, the
                share, shot fraction and save % of the short part fitted on
                the backtest's earlier starts.
                STARTER UNCERTAINTY IS OUT OF SCOPE for the projection itself:
                books post saves for the likely starter, and the number here
                assumes he starts. If the other goalie starts, the prop voids.

DISTRIBUTIONS ARE DISCRETE: a negative binomial per market (variance =
d x mean, core.odds.nb_pmf — the shared count distribution, NORTH_STAR rule
6), with d fitted per market on the backtest's earlier part. Whole-number
lines push; P(over) is priced on settled outcomes, P(over) / (1 - P(push)),
the tennis rule.

THE PUBLISHED PROJECTION IS THE FAIR LINE: THE MEDIAN, CONTINUOUS. A count's
plain median is an integer — every skater's goals median is 0, which says
nothing. The projection is the median of the count spread evenly across its
unit interval (the mid-p median: m - 0.5 + (0.5 - F(m-1)) / P(m)). It has the
property the operator asked for (2026-10-12: "a projection above the line
with an UNDER beside it is a bug"), exactly, at every line:
    x.5 line   projection > line  <=>  P(over) > 0.5
    whole line projection > line  <=>  P(over) > P(under)   (pushes aside)
so the lean and the edge come from the projection and cannot disagree with
the probabilities. The mean is projection_mean.

CONFIDENCE IS THE CALIBRATED CHANCE THE LEAN HITS, the nba/calibration.py
rule: logit(P_hit) = k x logit(P_lean), one slope per market, symmetric in
OVER and UNDER and monotone (ranking never moves, only how sure the number
claims to be), fitted on the backtest's earlier part and re-checked on the
held-out last month. confidence = round(100 x P_hit).

Every constant below is FITTED by nhl/backtest.py and written here by hand —
a deliberate manual step, the nba/distributions.refit discipline, so no job
can quietly change what the Board is priced against.

Rule 2: project() / price_board() / search() / player_log() never raise.
"""
from __future__ import annotations

import datetime as _dt
import logging
import math
import threading
import time

from . import stats

log = logging.getLogger("baseline.nhl.model")

SPORT = "nhl"
MODEL_VERSION = "nhl-2026.11.24-v1"

# The books layer's keys (src/books/schema.py MARKETS) -> the box-score stat.
MARKETS = ("shots", "goals", "hockey_assists", "hockey_points", "blocked_shots", "hits", "saves")
STAT = {"shots": "sog", "goals": "goals", "hockey_assists": "assists", "hockey_points": "points",
        "blocked_shots": "blocks", "hits": "hits", "saves": "saves"}
LABEL = {"shots": "Shots on Goal", "goals": "Goals", "hockey_assists": "Assists",
         "hockey_points": "Points", "blocked_shots": "Blocked Shots", "hits": "Hits", "saves": "Saves"}

# What members see (FREEZE_LOG 109; src/sportmodels.py reads this). All seven
# markets passed the backtest's bar, but three are held:
#   goals          the lean is "UNDER" for nearly every skater at 0.5 and hits
#                  exactly what always-UNDER hits (85.0% vs 85.0%) — no skill
#                  in the lean to show;
#   hockey_assists / hockey_points
#                  elite playmakers run ~8% above projection (no power-play
#                  time in the data: MacKinnon projects 1.17 points against a
#                  1.5 average) — the stars' props, the most played, would
#                  carry the visible errors. Back on once PP time is modelled.
LIVE_MARKETS = ("shots", "blocked_shots", "hits", "saves")

# READY (FREEZE_LOG 109): production's first backfill walks the seasons oldest
# first (~1,700 games, ~15 min). Until it reaches this week, a player's
# "recent" games would be months old and every number wrong, so nothing is
# shown until the store's newest finished game is at most READY_MAX_AGE_D old.
# The same check hides the sport if the refresh job stops.
READY_MAX_AGE_D = 10
_ready_memo = {"at": 0.0, "ok": False}


def ready() -> bool:
    now = time.time()
    if now - _ready_memo["at"] < 300:
        return _ready_memo["ok"]
    ok = False
    try:
        from . import store
        if not store.ready():
            store.init()
        n, newest = store.stamp()
        if n and newest:
            ok = (_dt.date.today() - _dt.date.fromisoformat(str(newest)[:10])).days <= READY_MAX_AGE_D
    except Exception:  # noqa: BLE001 — not ready is the safe answer
        ok = False
    _ready_memo.update(at=now, ok=ok)
    return ok
SKATER_MARKETS = MARKETS[:-1]

# ── WHO IS PRICED ────────────────────────────────────────────────────────────
# The tested population (nhl/backtest.py): ten prior games — the L10 baseline
# needs ten — and not absent for MAX_MISSED of his team's games (a returning
# player's log no longer describes him; his first game back is not priced).
MIN_GAMES = 10
MAX_MISSED = 10
MIN_APPEARANCES = 10        # goalies: appearances behind his save %
MAX_MISSED_STARTS = 10      # goalies: started within his team's last 10 games
TOI_K = 1.0                 # games of position-average TOI blended into a thin TOI sample

# ── STRUCTURAL CONSTANTS ─────────────────────────────────────────────────────
# Grid-searched by nhl/backtest.py on the 2025-26 evaluation rows (35,047
# skater-games, 1,803 starts; Poisson deviance of the mean, TOI on its own
# MAE) and frozen; 2026-27 is out of sample for every one of them — except
# season_disc, which 2025-26 cannot inform (no previous season in the store)
# and was fitted on the 5,561 2026-27 skater rows before the held-out month.
#   toi_hl    TOI half-life, games                     (4: MAE 1.845 min vs 1.987 undecayed)
#   team_hl   opponent / team allowance half-life, team games
#   season_disc  rate sums x this at a player's first game of a new season
#             (0.7: summed relative deviance gain 0.2 %; 0.3 lost 1 %)
#   rate_hl   per-60 rate half-life, games (None = no decay within a season);
#             k = shrinkage, minutes; prior = the target: "role" (players in
#             his recent-TOI band, stats.ROLE_EDGES) or "position" (all F/D).
#             Role won every market (assists deviance 0.7865 vs 0.7920).
#   k_opp     opponent regression, team games (None = no opponent term)
#   home      league home/away factor used — small: home skaters shoot 4 %
#             and hit 3 % more per minute, block 3 % less; home goalies face
#             4 % fewer shots. Kept where it lowered the deviance at all.
#   venue     arena (scorer) factor — TESTED AND NOT USED. The brief expected
#             a home-rink scorer bias on hits and blocked shots; in 2025-26 it
#             is not there: arena factors from Oct-Dec vs Jan-Apr correlate
#             -0.08 (hits) and -0.03 (blocks) across the 32 arenas, their
#             spread equals pure noise, and turning the walk-forward factor on
#             raised the deviance. The machinery stays (stats.State) for a
#             re-test; the switch is off because the data says so.
#   sh_hl / k_sh / prior   shooting % half-life (games), shrinkage (shots)
#             and target (his role band's shooting %, or F/D)
#   k_disp    games of his own points spread vs the league's (the COMBO rule).
#             None: every finite weight LOWERED the likelihood (-29,712 at
#             None vs -29,716 at 160 games and -29,786 at 5). The league
#             dispersion is fitted on the points totals themselves, so it
#             already carries the goals-assists correlation the COMBO rule
#             exists to protect; a 30-game var/mean ratio adds only noise.
#   saves: team_hl (None = the season so far, undecayed), k_team (team
#          games), sv_hl (appearances), k_sv (shots behind his save %)
PARAMS = {
    "toi_hl": 4,
    "team_hl": 20,
    "season_disc": 0.7,
    "shots": {"rate_hl": None, "k": 240.0, "k_opp": 5.0, "home": True, "prior": "role"},
    "hits": {"rate_hl": 20, "k": 30.0, "k_opp": 10.0, "home": True, "venue": False, "prior": "role"},
    "blocked_shots": {"rate_hl": 40, "k": 240.0, "k_opp": 10.0, "home": False, "venue": False, "prior": "role"},
    "hockey_assists": {"rate_hl": None, "k": 960.0, "k_opp": 20.0, "home": True, "prior": "role"},
    "goals": {"sh_hl": None, "k_sh": 200.0, "k_opp": 80.0, "prior": "role"},
    "hockey_points": {"k_disp": None},
    "saves": {"team_hl": None, "k_team": 10.0, "sv_hl": 40, "k_sv": 500.0, "home": True},
}

# ── WALK-FORWARD CONSTANTS ───────────────────────────────────────────────────
# Refitted by the backtest at every block boundary on earlier rows only; these
# are the values the HELD-OUT month (2026-10-24 on) was scored with — fitted on
# every evaluated row before 2026-10-24 — so the model that ships is the model
# that was tested.
# negative-binomial variance / mean, per market
DISPERSION = {"shots": 1.112, "goals": 1.009, "hockey_assists": 1.008, "hockey_points": 1.014,
              "blocked_shots": 1.081, "hits": 1.165, "saves": 1.529}

# the cut-short start mixture (saves): 5.5 % of starts end before 50 minutes;
# they face 52 % of the team's projected shots and save 74.4 % of them; full
# starts face 99 % of the projection
PULL = {"p": 0.055, "phi_full": 0.9902, "phi_pull": 0.5205, "sv_pull": 0.7444}

# calibration slope per market: logit(P_hit) = k x logit(P_lean). All near 1:
# the NB probabilities were already close to calibrated.
CALIBRATION_K = {"shots": 0.978, "goals": 0.995, "hockey_assists": 1.003, "hockey_points": 1.002,
                 "blocked_shots": 1.021, "hits": 0.974, "saves": 1.015}

FIT_NOTE = ("nhl/backtest.py 2026-11-24: structural on 2025-26, walk-forward constants on rows before "
            "2026-10-24; analysis/nhl_backtest/report.md")

KMAX_CAP = 160


# ── the arithmetic (scalars or numpy arrays: the backtest tunes on arrays) ────
def _shrink(count, minutes, prior_rate, k):
    """(count + k x prior) / (minutes + k): a per-minute rate shrunk toward
    the prior by the minutes behind it."""
    return (count + k * prior_rate) / (minutes + k)


def _regress(raw, n, k):
    """1 + (raw - 1) x n / (n + k); k None = the term is off (1.0)."""
    if k is None:
        return 1.0
    return 1.0 + (raw - 1.0) * n / (n + k)


def _home_factor(ratio, home):
    """sqrt(ratio) at home, 1/sqrt(ratio) away, 1 when the venue is unknown —
    a player's own rate already averages his home and away games."""
    import numpy as np
    r = np.sqrt(np.maximum(ratio, 1e-6))
    h = np.asarray(np.nan if home is None else home, dtype=float)
    return np.where(h == 1, r, np.where(h == 0, 1.0 / r, 1.0))


def skater_means(f: dict, P: dict = None) -> dict:
    """Projected means for every skater stat, with the factors behind them.
    `f` is stats.State.skater_features (scalars) or the backtest's columns
    (arrays). Points = goals + assists, never separately."""
    P = P or PARAMS
    n = f["n_games"]
    toi = (n * f["toi_ew"] + TOI_K * f["pos_toi"]) / (n + TOI_K)
    out = {"toi": toi}

    def opp_raw(stat, neutral):
        if neutral:
            return f[f"opp_{stat}_n"] / f[f"lg_{stat}_n"]
        return f[f"opp_{stat}"] / f[f"lg_{stat}"]

    for market, stat in (("shots", "sog"), ("hits", "hits"), ("blocked_shots", "blocks"),
                         ("hockey_assists", "assists")):
        pm = P[market]
        neutral = bool(pm.get("venue")) and stat in ("hits", "blocks")
        cnt = f[f"c_{stat}_n"] if neutral else f[f"c_{stat}"]
        # the shrinkage target: players in his role (recent-TOI band), or all F / D
        prior = f[f"prr_{stat}"] if pm.get("prior") == "role" else f[f"pr_{stat}"]
        rate = _shrink(cnt, f[f"t_{stat}"], prior, pm["k"])
        out[f"{stat}_prior60"] = prior * 60.0
        raw_opp = opp_raw("goals" if stat == "assists" else stat, neutral)
        opp = _regress(raw_opp, f["opp_w"], pm.get("k_opp"))
        hf = _home_factor(f[f"hr_{stat}"], f["home"]) if pm.get("home") else 1.0
        ven = f[f"v_{stat}"] if neutral else 1.0
        out[stat] = toi * rate * opp * hf * ven
        out[f"{stat}_rate60"] = rate * 60.0
        out[f"{stat}_opp"] = opp
        out[f"{stat}_home"] = hf
        out[f"{stat}_venue"] = ven
    pg = P["goals"]
    sh_prior = f["prr_sh"] if pg.get("prior") == "role" else f["pos_sh"]
    sh = (f["sh_goals"] + pg["k_sh"] * sh_prior) / (f["sh_sog"] + pg["k_sh"])
    out["sh_prior"] = sh_prior
    fin = _regress(f["opp_sh"] / f["lg_sh"], f["opp_w"], pg.get("k_opp"))
    out["goals"] = out["sog"] * sh * fin
    out["sh_pct"] = sh
    out["goals_opp"] = fin
    out["points"] = out["goals"] + out["assists"]
    return out


def points_dispersion(f: dict, d_league: float, k_disp) -> float:
    """The COMBO rule: his own points variance / mean over his last PTS_N
    games, shrunk toward the league's by k_disp games; at least 1 (Poisson)."""
    import numpy as np
    m = f["pts_mean"]
    own = np.where(m > 0, f["pts_var"] / np.maximum(m, 1e-9), d_league)
    own = np.clip(own, 0.5, 4.0)
    if k_disp is None:
        w = 0.0
    else:
        w = f["pts_n"] / (f["pts_n"] + k_disp)
    return np.maximum(1.0, w * own + (1.0 - w) * d_league)


def goalie_mean(f: dict, P: dict = None) -> dict:
    """Shots the team's goalies face tonight (full game) and his save %."""
    ps = (P or PARAMS)["saves"]
    L = f["lg_gsa"]
    f_opp = _regress(f["opp_gsa_for"] / L, f["opp_w"], ps.get("k_team"))
    f_team = _regress(f["team_gsa"] / L, f["team_w"], ps.get("k_team"))
    hf = _home_factor(f["hr_gsa"], f["home"]) if ps.get("home") else 1.0
    sv = (f["sv_saves"] + ps["k_sv"] * f["lg_sv"]) / (f["sv_sa"] + ps["k_sv"])
    return {"sa_team": L * f_opp * f_team * hf, "sv": sv, "f_opp": f_opp, "f_team": f_team, "home": hf}


def saves_mean(sa_team, sv, pull: dict = None):
    pu = pull or PULL
    return ((1.0 - pu["p"]) * sa_team * pu["phi_full"] * sv
            + pu["p"] * sa_team * pu["phi_pull"] * pu["sv_pull"])


# ── distributions ─────────────────────────────────────────────────────────────
def nb_vec(mu: float, d: float, kmax: int = None) -> list:
    """P(K = k), k = 0..kmax, from core.odds.nb_pmf; the residual tail mass is
    put on the last cell so the vector sums to 1."""
    from core.odds import nb_pmf
    mu = max(float(mu), 1e-9)
    d = max(float(d), 1.0)
    if kmax is None:
        kmax = int(min(KMAX_CAP, mu + 12.0 * math.sqrt(d * mu) + 12))
    out = [nb_pmf(k, mu, d) for k in range(kmax + 1)]
    tail = 1.0 - sum(out)
    if tail > 0:
        out[-1] += tail
    return out


def saves_vec(sa_team: float, sv: float, d_sa: float, pull: dict = None) -> list:
    """The two-part saves distribution: full game / cut short, each a thinned NB."""
    pu = pull or PULL
    sv = min(max(float(sv), 0.5), 0.99)
    svp = min(max(float(pu["sv_pull"]), 0.3), 0.99)
    mu_f = float(sa_team) * pu["phi_full"] * sv
    mu_p = float(sa_team) * pu["phi_pull"] * svp
    d_f = 1.0 + sv * (max(d_sa, 1.0) - 1.0)
    d_p = 1.0 + svp * (max(d_sa, 1.0) - 1.0)
    kmax = int(min(KMAX_CAP, mu_f + 12.0 * math.sqrt(d_f * mu_f) + 12))
    a, b = nb_vec(mu_f, d_f, kmax), nb_vec(mu_p, d_p, kmax)
    p = float(pu["p"])
    return [(1.0 - p) * x + p * y for x, y in zip(a, b)]


def summarize(pmf: list) -> dict:
    """{mean, median}: the median is the mid-p (continuous) median — see the
    module docstring for why the fair line is this number."""
    tot = sum(pmf) or 1.0
    mean = sum(k * p for k, p in enumerate(pmf)) / tot
    half = 0.5 * tot
    cum = 0.0
    med = float(len(pmf) - 1)
    for k, p in enumerate(pmf):
        if p > 0 and cum + p >= half:
            med = k - 0.5 + (half - cum) / p
            break
        cum += p
    return {"mean": mean, "median": med}


def line_probs(pmf: list, line: float) -> dict:
    """Raw P(over/under/push) at a line and the settled sides."""
    tot = sum(pmf) or 1.0
    over = sum(p for k, p in enumerate(pmf) if k > line) / tot
    is_whole = abs(float(line) - round(float(line))) < 1e-9
    push = (pmf[int(round(line))] / tot) if (is_whole and 0 <= int(round(line)) < len(pmf)) else 0.0
    under = max(0.0, 1.0 - over - push)
    settled = (1.0 - push) if push < 1.0 else 1.0
    return {"over": over, "under": under, "push": push,
            "p_over": over / settled, "p_under": under / settled}


def _logit(p: float) -> float:
    p = min(max(float(p), 1e-6), 1 - 1e-6)
    return math.log(p / (1.0 - p))


def calibrated(p_lean: float, k: float) -> float:
    """logit(P_hit) = k x logit(P_lean)."""
    z = float(k) * _logit(p_lean)
    return 1.0 / (1.0 + math.exp(-z)) if z >= 0 else math.exp(z) / (1.0 + math.exp(z))


def market_pmf(market: str, f: dict, P: dict = None, disp: dict = None, pull: dict = None):
    """(pmf, means dict) for one market from a feature dict (scalars)."""
    P = P or PARAMS
    disp = disp or DISPERSION
    if market == "saves":
        gm = goalie_mean(f, P)
        sa, sv = float(gm["sa_team"]), float(gm["sv"])
        return saves_vec(sa, sv, disp["saves"], pull), gm
    mm = skater_means(f, P)
    stat = STAT[market]
    mu = float(mm[stat])
    if market == "hockey_points":
        d = float(points_dispersion(f, disp["hockey_points"], (P.get("hockey_points") or {}).get("k_disp")))
    else:
        d = float(disp[market])
    mm["dispersion"] = d
    return nb_vec(mu, d), mm


# ── names and teams (store-backed, cached) ───────────────────────────────────
TEAM_ALIASES = {"LA": "LAK", "NJ": "NJD", "SJ": "SJS", "TB": "TBL", "WAS": "WSH", "MON": "MTL",
                "CLB": "CBJ", "CLS": "CBJ", "NAS": "NSH", "UTAH": "UTA", "VEG": "VGK", "LV": "VGK",
                "CAL": "CGY", "WIN": "WPG", "ARI": "UTA", "PHX": "UTA", "NYIS": "NYI", "MTRL": "MTL"}
_idx_lock = threading.Lock()
_idx = {"stamp": None, "at": 0.0, "players": {}, "by_key": {}, "by_last": {}, "teams": {}}
IDX_TTL = 600.0


def _pkey(name: str) -> str:
    from src.books.schema import player_key
    return player_key(name)


def _index() -> dict:
    """Player and team lookup tables from the store, cached per store stamp."""
    from . import store
    try:
        if not store.ready():
            store.init()
        stamp = store.stamp()
    except Exception:  # noqa: BLE001
        stamp = None
    now = time.time()
    with _idx_lock:
        if _idx["stamp"] == stamp and now - _idx["at"] < IDX_TTL and _idx["players"]:
            return _idx
    players, by_key, by_last = {}, {}, {}
    for p in store.players():
        players[p["id"]] = p
        k = p.get("player_key") or _pkey(p.get("name") or "")
        by_key.setdefault(k, []).append(p["id"])
        last = _pkey(p.get("last_name") or (p.get("name") or "").split(" ")[-1])
        first = (_pkey(p.get("first_name") or (p.get("name") or "")) or " ")[:1]
        by_last.setdefault((last, first), []).append(p["id"])
    teams = {}
    for ab, t in store.teams().items():
        teams[ab.upper()] = ab
        cn, pn = _pkey(t.get("common_name") or ""), _pkey(t.get("place_name") or "")
        if cn:
            teams[cn] = ab
            teams[cn.split(" ")[-1]] = ab
            if pn:
                teams[f"{pn} {cn}"] = ab
    places = {}
    for ab, t in store.teams().items():
        pn = _pkey(t.get("place_name") or "")
        if pn:
            places.setdefault(pn, set()).add(ab)
    for pn, abs_ in places.items():
        if len(abs_) == 1 and pn not in teams:
            teams[pn] = next(iter(abs_))
    with _idx_lock:
        _idx.update(stamp=stamp, at=now, players=players, by_key=by_key, by_last=by_last, teams=teams)
    return _idx


def team_abbrev(s, idx: dict = None):
    """'TOR' / 'Toronto Maple Leafs' / 'Maple Leafs' / 'Leafs' / 'LA' -> the
    NHL abbreviation, or None."""
    if not s:
        return None
    try:
        idx = idx or _index()
        raw = str(s).strip()
        up = raw.upper()
        up = TEAM_ALIASES.get(up, up)
        teams = idx.get("teams") or {}
        if up in teams:
            return teams[up]
        k = _pkey(raw)
        if k in teams:
            return teams[k]
        last = k.split(" ")[-1] if k else ""
        return teams.get(last)
    except Exception:  # noqa: BLE001
        return None


def _resolve(player, team_ab, st, goalie: bool):
    """(player id, store row) or (None, None). Ambiguity is resolved by team
    or left unpriced — never the first of two Sebastian Ahos."""
    idx = _index()
    pool = st.goalies if goalie else st.skaters
    if isinstance(player, int) or (isinstance(player, str) and player.strip().isdigit()):
        pid = int(player)
        return (pid, idx["players"].get(pid)) if pid in pool else (None, None)
    k = _pkey(player)
    if not k:
        return None, None
    cands = [i for i in idx["by_key"].get(k, []) if i in pool]
    if not cands:
        parts = k.split(" ")
        if len(parts) >= 2:
            cands = [i for i in idx["by_last"].get((parts[-1], parts[0][:1]), []) if i in pool]
    if len(cands) > 1 and team_ab:
        cands = [i for i in cands if pool[i].team == team_ab] or cands
    if len(cands) != 1:
        return None, None
    return cands[0], idx["players"].get(cands[0])


# ── dates ─────────────────────────────────────────────────────────────────────
def _et_date(start=None) -> str:
    """The game's US-Eastern date from an ISO UTC start (today when None)."""
    try:
        d = (_dt.datetime.fromisoformat(str(start).replace("Z", "+00:00")) if start
             else _dt.datetime.now(_dt.timezone.utc))
        if d.tzinfo is None:
            d = d.replace(tzinfo=_dt.timezone.utc)
        try:
            from zoneinfo import ZoneInfo
            return d.astimezone(ZoneInfo("America/New_York")).date().isoformat()
        except Exception:  # noqa: BLE001 — no tz database: UTC-5 is right for every NHL start time
            return (d.astimezone(_dt.timezone.utc) - _dt.timedelta(hours=5)).date().isoformat()
    except Exception:  # noqa: BLE001
        return _dt.date.today().isoformat()


def _is_home(home, team_ab, idx):
    if isinstance(home, bool):
        return 1 if home else 0
    if isinstance(home, (int, float)) and home in (0, 1):
        return int(home)
    if isinstance(home, str) and home.strip():
        h = team_abbrev(home, idx)
        if h and team_ab:
            return 1 if h == team_ab else 0
    return None


def _r(x, nd=3):
    try:
        return round(float(x), nd)
    except (TypeError, ValueError):
        return None


# ── the projection ────────────────────────────────────────────────────────────
def project(player, market, line=None, *, team=None, opponent=None, start=None, home=None, **ctx) -> dict:
    """Project one NHL player prop (docs/models/INTERFACE.md). {} when it
    cannot price; never raises.

    `home`: True/False, or the home team's name/abbreviation. `start`: ISO
    UTC — the projection uses only games before that date. ctx: state=<a
    stats.State> to reuse one across a board."""
    try:
        if market not in MARKETS:
            return {}
        st = ctx.get("state") or stats.state(as_of=_et_date(start), grid=_grid())
        idx = _index()
        team_ab = team_abbrev(team, idx)
        goalie = market == "saves"
        pid, prow = _resolve(player, team_ab, st, goalie)
        if pid is None:
            return {}
        rec = (st.goalies if goalie else st.skaters)[pid]
        team_ab = team_ab or rec.team
        opp_ab = team_abbrev(opponent, idx)
        is_home = _is_home(home, team_ab, idx)
        name = (prow or {}).get("name") or str(player)
        if goalie:
            f = st.goalie_features(pid, team=team_ab, opp=opp_ab, home=is_home, P=PARAMS)
            if (not f or f["n_app"] < MIN_APPEARANCES or f["missed_start"] >= MAX_MISSED_STARTS):
                return {}
        else:
            neutral = bool(ctx.get("neutral_site"))
            f = st.skater_features(pid, opp=opp_ab, home=is_home, neutral=neutral, P=PARAMS, team=team_ab)
            if not f or f["n_games"] < MIN_GAMES or f["missed"] >= MAX_MISSED:
                return {}
        pmf, mm = market_pmf(market, f, PARAMS, DISPERSION, PULL)
        sm = summarize(pmf)
        out = {
            "sport": SPORT, "player": name, "player_id": int(pid), "team": team_ab, "opponent": opp_ab,
            "market": market, "label": LABEL[market], "line": (float(line) if isinstance(line, (int, float)) else None),
            "projection": round(sm["median"], 2), "projection_mean": round(sm["mean"], 3),
            "model_version": MODEL_VERSION, "home": is_home,
            "drivers": _drivers(market, f, mm),
            "games": _games(rec, market),
        }
        if isinstance(line, (int, float)):
            lp = line_probs(pmf, float(line))
            med = sm["median"]
            if med > line:
                lean = "OVER"
            elif med < line:
                lean = "UNDER"
            else:
                lean = "OVER" if lp["p_over"] >= lp["p_under"] else "UNDER"
            p_lean = lp["p_over"] if lean == "OVER" else lp["p_under"]
            p_hit = calibrated(p_lean, CALIBRATION_K.get(market, 1.0))
            out.update({
                "p_over": round(lp["p_over"], 4), "p_under": round(lp["p_under"], 4), "p_push": round(lp["push"], 4),
                "lean": lean, "edge": round(med - float(line), 2),
                "confidence": int(round(100.0 * p_hit)),
                "p_lean_raw": round(p_lean, 4), "p_hit": round(p_hit, 4),
            })
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nhl projection failed (%s %s): %s", player, market, str(exc)[:200])
        return {}


def _grid():
    """The production State tracks exactly the fitted half-lives (None = no
    decay, sorted last)."""
    def order(vals):
        return tuple(sorted(set(vals), key=lambda h: (h is None, h or 0)))
    return stats.Grid(toi=(PARAMS["toi_hl"],),
                      rate=order([PARAMS[m]["rate_hl"] for m in ("shots", "hits", "blocked_shots", "hockey_assists")]
                                 + [PARAMS["goals"]["sh_hl"]]),
                      team=order([PARAMS["team_hl"], PARAMS["saves"]["team_hl"]]),
                      sv=(PARAMS["saves"]["sv_hl"],), season=(PARAMS.get("season_disc", 1.0),))


def _drivers(market: str, f: dict, mm: dict) -> dict:
    if market == "saves":
        return {
            "shots_against_team": _r(mm["sa_team"], 2), "save_pct": _r(mm["sv"], 4),
            "league_shots_per_team_game": _r(f["lg_gsa"], 2), "league_save_pct": _r(f["lg_sv"], 4),
            "opponent_shots_for_per_game": _r(f["opp_gsa_for"], 2), "opponent_factor": _r(mm["f_opp"], 4),
            "team_shots_against_per_game": _r(f["team_gsa"], 2), "team_factor": _r(mm["f_team"], 4),
            "home_factor": _r(mm["home"], 4), "appearances": f["n_app"], "starts": f["n_starts"],
            "shots_faced_weighted": _r(f["sv_sa"], 1),
            "cut_short_share": _r(PULL["p"], 4), "cut_short_shot_fraction": _r(PULL["phi_pull"], 4),
            "full_game_shot_fraction": _r(PULL["phi_full"], 4), "cut_short_save_pct": _r(PULL["sv_pull"], 4),
            "saves_mean": _r(saves_mean(mm["sa_team"], mm["sv"]), 3),
            "dispersion_shots": DISPERSION["saves"],
            "starter_assumed": True,
        }
    stat = STAT[market]
    d = {"toi_projected": _r(mm["toi"], 2), "toi_recent_weighted": _r(f["toi_ew"], 2),
         "games": f["n_games"], "position": f["pos"], "dispersion": _r(mm.get("dispersion"), 3)}
    if stat in ("goals", "points"):
        d.update({"shots_rate60": _r(mm["sog_rate60"], 3), "shots_opponent_factor": _r(mm["sog_opp"], 4),
                  "shots_mean": _r(mm["sog"], 3), "shooting_pct": _r(mm["sh_pct"], 4),
                  "position_shooting_pct": _r(f["pos_sh"], 4), "shooting_pct_prior": _r(mm["sh_prior"], 4),
                  "finishing_opponent_factor": _r(mm["goals_opp"], 4),
                  "goals_mean": _r(mm["goals"], 3)})
    if stat in ("assists", "points"):
        d.update({"assists_rate60": _r(mm["assists_rate60"], 3), "assists_opponent_factor": _r(mm["assists_opp"], 4),
                  "assists_mean": _r(mm["assists"], 3), "assists_prior_rate60": _r(mm["assists_prior60"], 3),
                  "assists_prior": (PARAMS.get("hockey_assists") or {}).get("prior", "position")})
    if f.get("role_band", -1) is not None and f.get("role_band", -1) >= 0:
        d["role_toi"] = _r(f.get("role_toi"), 2)
        d["role_band"] = int(f["role_band"])
    if stat == "points":
        d.update({"points_own_var_to_mean": _r((f["pts_var"] / f["pts_mean"]) if f["pts_mean"] else None, 3),
                  "points_games_for_spread": f["pts_n"]})
    if stat in ("sog", "hits", "blocks"):
        key = stat
        d.update({f"{key}_rate60": _r(mm[f"{key}_rate60"], 3),
                  f"{key}_rate60_raw": _r(60.0 * (f[f"c_{key}"] / f[f"t_{key}"]) if f[f"t_{key}"] else None, 3),
                  "position_rate60": _r(60.0 * f[f"pr_{key}"], 3), "prior_rate60": _r(mm[f"{key}_prior60"], 3),
                  "prior": (PARAMS.get(market) or {}).get("prior", "position"),
                  "sample_minutes_weighted": _r(f[f"t_{key}"], 1),
                  "opponent_factor": _r(mm[f"{key}_opp"], 4), "home_factor": _r(mm[f"{key}_home"], 4)})
        if key in ("hits", "blocks"):
            d["arena_factor"] = _r(mm[f"{key}_venue"], 4)
    d["home_factor_used"] = bool((PARAMS.get(market) or {}).get("home", False))
    return d


def _games(rec, market: str) -> list:
    stat = STAT[market]
    out = []
    for g in reversed(rec.log[-20:]):
        out.append({"date": g.get("date"), "opponent": g.get("opponent"), "home": g.get("home"),
                    "value": int(g.get(stat) or 0)})
    return out


# ── the Board ─────────────────────────────────────────────────────────────────
def price_board(rows, budget_s: float = 20.0) -> dict:
    """{(player_key, market): ours} for the Board's NHL groups. Reads the store
    only (one cached State per slate date), stops at the time budget, never
    raises."""
    out = {}
    try:
        from src.books.schema import player_key
        t_end = time.time() + float(budget_s)
        states = {}
        idx = _index()
        for r in rows or []:
            if time.time() > t_end:
                break
            try:
                market = r.get("market")
                if market not in MARKETS or not r.get("player"):
                    continue
                day = _et_date(r.get("start"))
                st = states.get(day)
                if st is None:
                    st = states[day] = stats.state(as_of=day, grid=_grid())
                team = r.get("team")
                opp = r.get("opponent")
                home_s, away_s = r.get("home"), r.get("away")
                team_ab = team_abbrev(team, idx)
                if not team_ab and (home_s or away_s):
                    # no team on the row: his last team, then the other side is the opponent
                    pid, _ = _resolve(r["player"], None, st, market == "saves")
                    rec = ((st.goalies if market == "saves" else st.skaters).get(pid) if pid else None)
                    team_ab = rec.team if rec else None
                h_ab, a_ab = team_abbrev(home_s, idx), team_abbrev(away_s, idx)
                if not opp and team_ab and h_ab and a_ab:
                    opp = a_ab if team_ab == h_ab else (h_ab if team_ab == a_ab else None)
                home = (1 if team_ab == h_ab else 0) if (team_ab and h_ab) else None
                res = project(r["player"], market, r.get("line"), team=team_ab or team, opponent=opp,
                              start=r.get("start"), home=home, state=st)
                if not res or res.get("projection") is None:
                    continue
                key = (r.get("player_key") or player_key(r["player"]), market)
                out[key] = {"projection": res["projection"], "line": res.get("line"), "lean": res.get("lean"),
                            "confidence": res.get("confidence"), "edge": res.get("edge"),
                            "p_over": res.get("p_over"), "model_version": MODEL_VERSION,
                            "opponent": res.get("opponent"), "team": res.get("team"), "prop": LABEL[market],
                            "tipoff": r.get("start"), "book": None}
            except Exception as exc:  # noqa: BLE001 — one row never costs the board
                log.warning("nhl price_board row failed (%s): %s", r.get("player"), str(exc)[:160])
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nhl price_board failed: %s", str(exc)[:200])
    return out


# ── the Projections tab ───────────────────────────────────────────────────────
def search(query, limit: int = 20) -> list:
    """[{name, team, id}] for players whose name contains the query, players
    with stored games first. Never raises."""
    try:
        q = _pkey(query or "")
        if not q:
            return []
        idx = _index()
        st = stats.state(grid=_grid())
        hits = []
        for pid, p in idx["players"].items():
            k = p.get("player_key") or ""
            if q not in k:
                continue
            rec = st.skaters.get(pid) or st.goalies.get(pid)
            last = (rec.log[-1].get("date") if rec and rec.log else "") or ""
            try:
                recency = -int(last.replace("-", "")) if last else 0
            except ValueError:
                recency = 0
            # players with games first, then name-prefix matches, newest game first
            hits.append(((0 if rec else 1, 0 if k.startswith(q) else 1, recency, p.get("name") or ""),
                         {"name": p.get("name"), "team": (rec.team if rec else None) or p.get("team"), "id": pid}))
        hits.sort(key=lambda h: h[0])
        return [h[1] for h in hits[:int(limit)]]
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nhl search failed: %s", str(exc)[:160])
        return []


def player_log(name, n: int = 20) -> list:
    """[{date, opponent, home, ...stats}] newest first: skaters TOI, shots,
    goals, assists, points, hits, blocked shots; goalies TOI, starter,
    shots against, saves, goals against. Never raises."""
    try:
        st = stats.state(grid=_grid())
        pid, _ = _resolve(name, None, st, goalie=False)
        goalie = False
        if pid is None:
            pid, _ = _resolve(name, None, st, goalie=True)
            goalie = pid is not None
        if pid is None:
            return []
        rec = (st.goalies if goalie else st.skaters)[pid]
        cols = (("toi", "starter", "shots_against", "saves", "goals_against") if goalie
                else ("toi", "sog", "goals", "assists", "points", "hits", "blocks"))
        out = []
        for g in reversed(rec.log[-int(n):]):
            row = {"date": g.get("date"), "opponent": g.get("opponent"), "home": g.get("home")}
            for c in cols:
                v = g.get(c)
                row["shots" if c == "sog" else ("blocked_shots" if c == "blocks" else c)] = (
                    round(float(v), 2) if c == "toi" else int(v or 0))
            out.append(row)
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nhl player_log failed: %s", str(exc)[:160])
        return []
