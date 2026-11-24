"""
What the NCAAB model needs, computed from stored box scores.

ONE STATE, TWO CALLERS. `State` holds everything known BEFORE a date: each
player's played games, each Division I game's pace and per-possession box,
and the position x role population sums. The backtest feeds it one Eastern
date at a time and projects that date's games from what it held the night
before; the live path (model.project / price_board) feeds it the whole store
once. Both then call the same model.core(), so the function the backtest
scores is the function that ships (the nba/backtest.py rule).

DIVISION I v DIVISION I ONLY. A D1 team's game against a non-D1 opponent
(Samford 106, Bryan 51) is an exhibition in all but name: the minutes are
garbage-time minutes, the rates are inflated, the opponent has no rating and
books do not post on it. Those games are kept in the store but are not in any
player's sample, any rating or any evaluation row.

TEAM RATINGS ARE OPPONENT-ADJUSTED, MULTIPLICATIVE AND SHRUNK — college
opponent quality varies far more than the NBA's, so a raw "points allowed per
possession" says as much about a team's schedule as about its defence. For
each metric the model is y(offence A v defence B) = league x O_A x D_B, solved
by alternating weighted means (the KenPom construction) with a prior worth
TEAM_K[metric] games pulling every team toward the league (or toward last
season's regressed rating, early in a season). Pace is the symmetric version:
pace(A v B) = league x T_A x T_B. Per-possession denominators use the GAME's
possessions (the mean of both teams' FGA - OREB + TO + 0.475 FTA), and pace
is per 40 minutes so an overtime game is not a fast one.

EVERY FACTOR IS MEASURED AGAINST THE PLAYER'S OWN SAMPLE, NOT THE LEAGUE.
A player's per-minute rate was earned at the paces and against the defences
he actually faced. The pace factor is tonight's expected pace over the pace
of the games in his sample; the opponent factor is tonight's opponent's index
over the mean index of the opponents in his sample; the blowout factor is
tonight's over the mean of his sample's. All three use the same game weights
as the rate (recency x minutes), so a November of low-majors is divided out
before a conference opponent is multiplied in. PACE SCALES VOLUME, DEFENCE
SCALES THE RATE, AND THEY ARE SEPARATELY CLAMPED (nba/ratings.py).

PURE FUNCTIONS where possible (rates, shrinkage, curves, fits) so they test
without a database; the State is plain Python + a numpy solve.

Rule 2: nothing here raises into a caller; a failure returns None / {} / 1.0
with the caller saying so.
"""
from __future__ import annotations

import math
from collections import defaultdict

# ── the stats the model projects per minute ─────────────────────────────────
BASE_STATS = ("pts", "reb", "ast", "fg3m", "stl", "blk", "tov")

# ── recency (mirrors nba/usage.py: last 10 with half-life 5, season beneath) ─
RECENT_N = 10
RECENT_HALFLIFE = 5.0
RECENT_W = 0.65
SIGMA_N = 20                      # games behind a player's own spread
ROLE_N = 10                       # games behind his start share

# ── the previous season as a rate prior (2026-27's early weeks) ─────────────
# Last season's per-minute rate (itself shrunk toward the position x role
# mean) is a prior worth PREV_RATE_K minutes of this season. These are the
# NBA's fitted prior weights (usage.PRIOR_RATE_WEIGHT, in games) x 30 minutes
# x 0.75: college players change more between seasons than NBA players do
# (development, a new role, a transfer), so last season is worth a little
# less. A TRANSFER keeps his ESPN id and his rates count at half weight — his
# old level and role say less about the new ones. There is no development
# uplift: one stored prior season cannot fit one without reading the held-out
# month, so none is assumed.
PREV_RATE_K = {"pts": 135.0, "reb": 180.0, "ast": 90.0, "fg3m": 180.0,
               "stl": 180.0, "blk": 180.0, "tov": 135.0}
TRANSFER_PRIOR_SCALE = 0.5
PREV_MIN_MINUTES = 100.0          # last-season minutes needed before it is a prior
PREV_MIN_GAMES_MINUTES = 10       # same-team games last season before his minutes are a prior

# ── shrinkage toward position x role means ──────────────────────────────────
# K (minutes) is fitted by method of moments (fit_pop_k) on the data before
# each refit; these are the start values and the clamp.
POP_K_DEFAULT = {"pts": 70.0, "reb": 110.0, "ast": 50.0, "fg3m": 60.0,
                 "stl": 150.0, "blk": 120.0, "tov": 120.0}
POP_K_BOUNDS = (30.0, 600.0)
GROUP_MIN_MINUTES = 10            # a game counts toward a group mean from 10 minutes

# ── team ratings ─────────────────────────────────────────────────────────────
# metric -> (team-box column, whose box: "off" = the offence's own count,
# "def" = the defence's count against that offence). y = count / game poss.
METRICS = {
    "ppp": ("pts", "off"),        # points scored per possession
    "reb": ("reb", "off"),        # rebounds grabbed per possession
    "ast": ("ast", "off"),
    "f3a": ("fg3a", "off"),       # three-point ATTEMPTS: what a defence controls
    "tov": ("tov", "off"),        # turnovers committed (O) / forced (D)
    "blk": ("blk", "def"),        # shots blocked by the defence: O = gets blocked
}
# Prior worth, in games, from the ratio of game-to-game noise to the spread
# of true team ratings (pace is very stable; assists and blocks are noisy).
TEAM_K = {"pace": 3.0, "ppp": 5.0, "reb": 4.0, "ast": 8.0, "f3a": 5.0, "tov": 6.0, "blk": 6.0}
# Year-to-year carry-over of a team rating into next season's prior: college
# rosters turn over, coaches (pace) mostly do not.
PRIOR_RHO = {"pace": 0.6, "ppp": 0.4, "reb": 0.4, "ast": 0.4, "f3a": 0.5, "tov": 0.4, "blk": 0.5}
SOLVE_ITERS = 25
# Which index of the OPPONENT scales which player stat ("D" = what it allows,
# "O" = what its own offence does: a careless offence feeds steals, a team
# that attacks the rim feeds blocks).
STAT_OPP = {"pts": ("ppp", "D"), "reb": ("reb", "D"), "ast": ("ast", "D"), "fg3m": ("f3a", "D"),
            "stl": ("tov", "O"), "blk": ("blk", "O"), "tov": ("tov", "D")}

# ── clamps (separate, per term — the NBA containment rule) ──────────────────
PACE_CLAMP = (0.85, 1.15)
OPP_CLAMP = (0.85, 1.15)
MARKET_CLAMP = (0.90, 1.10)
BLOWOUT_CLAMP = (0.45, 1.70)
MAX_MINUTES = 40.0

# ── the market term: per-stat weight on the team-points ratio (nba/market.py) ─
# A team implied total above the model's expectation lifts scoring props in
# full, assists more softly (an assist needs a made basket), rebounds not at
# all (a high total is pace and shooting; the pace term carries the first and
# a better-shooting game has FEWER rebounds), and the defensive counts not.
MARKET_STAT_WEIGHT = {"pts": 1.0, "fg3m": 1.0, "ast": 0.7, "reb": 0.0, "stl": 0.0, "blk": 0.0, "tov": 0.0}

# ── the blowout curve: start values (fit_blowout replaces them) ─────────────
# Read on the 2025-26 Nov-Jan minutes (dev window): actual minus base minutes
# is flat inside eight points of spread, then a 28+ minute player loses 1.4
# minutes at 15-25 points and 3.4 beyond 25 as the favourite (1.2 beyond 15 as
# the underdog), while a 12-20 minute player GAINS 0.7-1.4 — so the curve
# starts at BLOWOUT_FROM and the role axis is the player's MINUTES (the nba/
# minutes.py _role_mix), not his start share. The start values are the NBA's
# fitted slopes (minutes.BLOWOUT_FIT_*); the walk-forward fit replaces them
# from the first month with 500 rows.
BLOWOUT_FROM = 8.0               # points of spread before the curve starts
ROLE_BENCH_MIN = 14.0            # base minutes at or under: the bench end of the curve
ROLE_STARTER_MIN = 26.0          # at or over: the starter end; linear between
BLOWOUT_DEFAULT = {"from": BLOWOUT_FROM, "fav_starter": -0.0073, "fav_bench": 0.0094,
                   "dog_starter": -0.0073, "dog_bench": 0.0094}


def minutes_role(base_minutes) -> float:
    """0 for a bench workload, 1 for a starter's, linear between — the axis
    the blowout curve splits on (nba/minutes._role_mix, college minutes)."""
    b = num(base_minutes) or 0.0
    if b >= ROLE_STARTER_MIN:
        return 1.0
    if b <= ROLE_BENCH_MIN:
        return 0.0
    return (b - ROLE_BENCH_MIN) / (ROLE_STARTER_MIN - ROLE_BENCH_MIN)


def num(v):
    """float or None (never NaN)."""
    try:
        f = float(v)
        return None if f != f else f
    except (TypeError, ValueError):
        return None


def position_group(pos) -> str:
    """G / F / C from ESPN's listing ('PG' -> G, 'PF' -> F, 'F-C' -> F); 'X'
    when unknown (the all-positions mean is used)."""
    p = str(pos or "").strip().upper()
    if not p:
        return "X"
    if p in ("PG", "SG"):
        return "G"
    if p in ("SF", "PF"):
        return "F"
    return p[0] if p[0] in ("G", "F", "C") else "X"


def game_minutes(periods, team_minutes=None) -> float:
    """Regulation 40 + 5 per overtime, from the period count; the players'
    minutes / 5 when the periods are missing."""
    p = num(periods)
    if p and p >= 2:
        return 40.0 + 5.0 * max(0.0, p - 2.0)
    m = num(team_minutes)
    if m and m > 150:
        return max(40.0, round(m / 5.0 / 5.0) * 5.0)
    return 40.0


def game_record(g: dict, tgs: dict):
    """{id, date, season, home, away, neutral, pace, poss, spread_home, total,
    box} for one FINAL game with both team boxes and sane possessions, or
    None. `tgs` = {team id: team-game row}. Pace = the game's possessions
    (mean of both teams' estimates) per 40 minutes."""
    try:
        if not g.get("done") and g.get("status") != "STATUS_FINAL":
            return None
        h, a = g.get("home_id"), g.get("away_id")
        th, ta = (tgs or {}).get(h), (tgs or {}).get(a)
        if not th or not ta:
            return None
        ph, pa = num(th.get("poss")), num(ta.get("poss"))
        if not ph or not pa or ph < 40 or pa < 40:
            return None
        poss = (ph + pa) / 2.0
        pace = poss * 40.0 / game_minutes(g.get("periods"), th.get("minutes"))
        return {"id": g.get("id"), "date": g.get("et_date"), "season": g.get("season"), "home": h, "away": a,
                "neutral": g.get("neutral"), "pace": pace, "poss": poss,
                "spread_home": num(g.get("spread_home")), "total": num(g.get("total")),
                "box": {h: th, a: ta}}
    except Exception:  # noqa: BLE001
        return None


# ── recency weights ──────────────────────────────────────────────────────────
_W_CACHE = {}


def recency_weights(n: int) -> list:
    """Weights over n games, NEWEST FIRST, summing to 1: RECENT_W spread over
    the newest RECENT_N with half-life RECENT_HALFLIFE, the rest flat over the
    season — the nba/usage.py blend expressed as one weight per game."""
    if n <= 0:
        return []
    w = _W_CACHE.get(n)
    if w is not None:
        return w
    k = min(n, RECENT_N)
    dec = [0.5 ** (i / RECENT_HALFLIFE) for i in range(k)]
    sd = sum(dec)
    w = [(RECENT_W * dec[i] / sd if i < k else 0.0) + (1.0 - RECENT_W) / n for i in range(n)]
    _W_CACHE[n] = w
    return w


# ── one played game of one player ────────────────────────────────────────────
class PG:
    """One played game (minutes > 0) of one player, D1 v D1 only."""
    __slots__ = ("date", "season", "game_id", "team", "opp", "min", "starter",
                 "pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pace", "spread", "total", "home")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    def stat(self, s):
        return getattr(self, s)


class PlayerHist:
    __slots__ = ("pid", "name", "position", "team", "games", "by_season")

    def __init__(self, pid):
        self.pid = pid
        self.name = None
        self.position = None
        self.team = None
        self.games = []                       # chronological, oldest first
        self.by_season = defaultdict(list)

    def season_games(self, season) -> list:
        return self.by_season.get(season) or []


# ── the state ────────────────────────────────────────────────────────────────
class State:
    """Everything known before a date. ingest() one date at a time (the
    backtest) or everything at once (the live path)."""

    def __init__(self, teams: dict = None):
        self.teams = dict(teams or {})
        self.d1 = {tid for tid, t in self.teams.items() if (t or {}).get("d1")}
        self.players = {}
        self.games = []                       # game records for the ratings solve
        self.games_by_season = defaultdict(list)
        self.group = defaultdict(lambda: defaultdict(float))   # (season, pos, started) -> sums
        self.last_date = None
        self._ratings = {}
        self.final_ratings = {}               # season -> ratings at its last ingested date

    # ---- ingest ----------------------------------------------------------
    def is_d1_game(self, home_id, away_id) -> bool:
        return home_id in self.d1 and away_id in self.d1

    def record(self, g: dict, tgs: dict):
        """The game record the ratings and factors read, or None when the game
        is not a final D1 v D1 game with both team boxes (see game_record)."""
        if not self.is_d1_game(g.get("home_id"), g.get("away_id")):
            return None
        return game_record(g, tgs)

    def ingest(self, games: list, team_games: list, player_games: list):
        """Add box scores (any number of dates, in date order). Only final
        D1 v D1 games with both team boxes are used."""
        tg_by = defaultdict(dict)
        for r in team_games or []:
            tg_by[r.get("game_id")][r.get("team_id")] = r
        pg_by = defaultdict(list)
        for r in player_games or []:
            pg_by[r.get("game_id")].append(r)
        for g in sorted(games or [], key=lambda x: (x.get("et_date") or "", x.get("date") or "")):
            rec = self.record(g, tg_by.get(g.get("id")) or {})
            if rec is None:
                continue
            h, a, season, pace = rec["home"], rec["away"], rec["season"], rec["pace"]
            self.games.append(rec)
            self.games_by_season[season].append(rec)
            sh = rec["spread_home"]
            for r in pg_by.get(g.get("id")) or []:
                mins = num(r.get("minutes"))
                if r.get("dnp") or not mins or mins <= 0:
                    continue
                tid = r.get("team_id")
                if tid not in (h, a):
                    continue
                pid = r.get("athlete_id")
                p = self.players.get(pid)
                if p is None:
                    p = self.players[pid] = PlayerHist(pid)
                p.name = r.get("name") or p.name
                p.position = position_group(r.get("position")) if r.get("position") else (p.position or "X")
                p.team = tid
                st = {s: (num(r.get(s)) or 0.0) for s in BASE_STATS}
                e = PG(date=g.get("et_date"), season=season, game_id=g.get("id"), team=tid,
                       opp=(a if tid == h else h), min=mins, starter=1 if r.get("starter") else 0,
                       pace=pace, spread=(None if sh is None else (sh if tid == h else -sh)),
                       total=rec["total"], home=1 if (tid == h and not g.get("neutral")) else 0, **st)
                p.games.append(e)
                p.by_season[season].append(e)
                if mins >= GROUP_MIN_MINUTES:
                    gs = self.group[(season, p.position, e.starter)]
                    gs["min"] += mins
                    gs["n"] += 1
                    for s in BASE_STATS:
                        gs[s] += st[s]
            d = g.get("et_date")
            if d and (self.last_date is None or d > self.last_date):
                self.last_date = d
        self._ratings = {}

    # ---- population means ------------------------------------------------
    def group_rate(self, season, pos: str, started: int, stat: str):
        """Per-minute population rate of (position, started) this season,
        falling back to last season, then to all positions. None when nothing."""
        for ss in (season, season - 1):
            gs = self.group.get((ss, pos, started))
            if gs and gs.get("min", 0) >= 600:
                return gs[stat] / gs["min"]
        for ss in (season, season - 1):
            tot_m = tot_s = 0.0
            for (s2, _p, st2), gs in self.group.items():
                if s2 == ss and st2 == started:
                    tot_m += gs.get("min", 0.0)
                    tot_s += gs.get(stat, 0.0)
            if tot_m >= 600:
                return tot_s / tot_m
        return None

    # ---- ratings ---------------------------------------------------------
    def ratings(self, season):
        """The opponent-adjusted team ratings of `season` from every ingested
        game of it (cached until the next ingest)."""
        r = self._ratings.get(season)
        if r is not None:
            return r
        prior = self.final_ratings.get(season - 1)
        if prior is None and self.games_by_season.get(season - 1):
            prior = solve_ratings(self.games_by_season[season - 1], None)
            self.final_ratings[season - 1] = prior
        r = solve_ratings(self.games_by_season.get(season) or [], prior)
        self._ratings[season] = r
        return r


# ── the ratings solve ────────────────────────────────────────────────────────
def solve_ratings(recs: list, prior: dict = None) -> dict:
    """{"league": {metric: mean}, "pace": {team: T}, "<metric>": {"O": {team: x},
    "D": {team: x}}, "games": {team: n}}. Indices average 1.0 over the games
    played. `prior` = last season's ratings: each team's prior is
    1 + PRIOR_RHO x (last - 1) instead of 1. {} on failure / no games."""
    try:
        import numpy as np
        if not recs:
            return {}
        teams = sorted({r["home"] for r in recs} | {r["away"] for r in recs})
        ix = {t: i for i, t in enumerate(teams)}
        T = len(teams)
        hi = np.array([ix[r["home"]] for r in recs], dtype=np.int64)
        ai = np.array([ix[r["away"]] for r in recs], dtype=np.int64)
        pace = np.array([r["pace"] for r in recs], dtype=float)
        poss = np.array([r["poss"] for r in recs], dtype=float)
        n_games = np.bincount(np.concatenate([hi, ai]), minlength=T).astype(float)
        out = {"league": {}, "games": {t: int(n_games[i]) for t, i in ix.items()}, "n_games": len(recs)}

        def prior_vec(metric, side):
            v = np.ones(T)
            if prior:
                src = (prior.get("pace") if metric == "pace" else (prior.get(metric) or {}).get(side)) or {}
                rho = PRIOR_RHO.get(metric, 0.4)
                for t, i in ix.items():
                    x = src.get(t)
                    if isinstance(x, (int, float)):
                        v[i] = 1.0 + rho * (float(x) - 1.0)
            return v

        # pace: symmetric, pace = lg x T_h x T_a
        K = TEAM_K["pace"]
        lg = float(pace.mean())
        Tv = np.ones(T)
        pv = prior_vec("pace", None)
        for _ in range(SOLVE_ITERS):
            num_ = (np.bincount(hi, weights=pace / (lg * Tv[ai]), minlength=T)
                    + np.bincount(ai, weights=pace / (lg * Tv[hi]), minlength=T) + K * pv)
            Tv = num_ / (n_games + K)
            m = float(np.concatenate([Tv[hi], Tv[ai]]).mean())
            Tv = Tv / m
        out["league"]["pace"] = lg
        out["pace"] = {t: float(Tv[i]) for t, i in ix.items()}

        for metric, (col, whose) in METRICS.items():
            K = TEAM_K[metric]
            # two observations per game: home offence v away defence and the reverse
            offs, defs, ys = [], [], []
            for r, h, a in zip(recs, hi, ai):
                bh, ba = r["box"][r["home"]], r["box"][r["away"]]
                for o_i, d_i, ob, db in ((h, a, bh, ba), (a, h, ba, bh)):
                    src = ob if whose == "off" else db
                    v = num(src.get(col))
                    if v is None:
                        continue
                    offs.append(o_i)
                    defs.append(d_i)
                    ys.append(v / r["poss"])
            if not ys:
                continue
            o = np.array(offs, dtype=np.int64)
            d = np.array(defs, dtype=np.int64)
            y = np.array(ys, dtype=float)
            lg = float(y.mean())
            if lg <= 0:
                continue
            no = np.bincount(o, minlength=T).astype(float)
            nd = np.bincount(d, minlength=T).astype(float)
            O = np.ones(T)
            D = np.ones(T)
            po, pd = prior_vec(metric, "O"), prior_vec(metric, "D")
            for _ in range(SOLVE_ITERS):
                O = (np.bincount(o, weights=y / (lg * D[d]), minlength=T) + K * po) / (no + K)
                O = O / float(O[o].mean())
                D = (np.bincount(d, weights=y / (lg * O[o]), minlength=T) + K * pd) / (nd + K)
                D = D / float(D[d].mean())
            out["league"][metric] = lg
            out[metric] = {"O": {t: float(O[i]) for t, i in ix.items()},
                           "D": {t: float(D[i]) for t, i in ix.items()}}
        return out
    except Exception:  # noqa: BLE001 — Rule 2: no ratings, the factors read 1.0
        return {}


def index_of(rt: dict, metric: str, side: str, team) -> float:
    """One team's index (1.0 = league average); None when unrated."""
    try:
        if metric == "pace":
            v = (rt.get("pace") or {}).get(team)
        else:
            v = ((rt.get(metric) or {}).get(side) or {}).get(team)
        return float(v) if isinstance(v, (int, float)) else None
    except Exception:  # noqa: BLE001
        return None


def expected_pace(rt: dict, a, b):
    """Ratings pace (possessions per 40) for a game of a v b, or None."""
    ta, tb = index_of(rt, "pace", None, a), index_of(rt, "pace", None, b)
    lg = (rt.get("league") or {}).get("pace")
    if ta is None or tb is None or not lg:
        return None
    return lg * ta * tb


def expected_ppp(rt: dict, off, de):
    """Ratings points per possession for offence `off` against defence `de`."""
    o, d = index_of(rt, "ppp", "O", off), index_of(rt, "ppp", "D", de)
    lg = (rt.get("league") or {}).get("ppp")
    if o is None or d is None or not lg:
        return None
    return lg * o * d


def game_expectation(rt: dict, team, opp, spread_team=None, total=None, w_pace: float = 0.0,
                     w_score: float = 0.0) -> dict:
    """The game in front of a team: ratings pace, the pace the market's total
    implies, the blend, and the team's points (model, market-implied, blend).
    Every field None when the ratings cannot say."""
    out = {"pace_ratings": None, "pace_market": None, "pace": None, "pts_model": None,
           "pts_implied": None, "pts_blend": None, "ppp_team": None, "ppp_opp": None}
    try:
        pr = expected_pace(rt, team, opp)
        p_t, p_o = expected_ppp(rt, team, opp), expected_ppp(rt, opp, team)
        out.update(pace_ratings=pr, ppp_team=p_t, ppp_opp=p_o)
        if pr is None:
            return out
        pace = pr
        tot = num(total)
        if tot and p_t and p_o:
            pm = tot / (p_t + p_o)
            out["pace_market"] = pm
            pace = w_pace * pm + (1.0 - w_pace) * pr
        out["pace"] = pace
        if p_t:
            out["pts_model"] = pace * p_t
        sp = num(spread_team)
        if tot is not None and sp is not None:
            out["pts_implied"] = tot / 2.0 - sp / 2.0
        if out["pts_model"] is not None:
            out["pts_blend"] = (w_score * out["pts_implied"] + (1.0 - w_score) * out["pts_model"]
                                if out["pts_implied"] is not None else out["pts_model"])
        return out
    except Exception:  # noqa: BLE001
        return out


# ── the blowout curve ────────────────────────────────────────────────────────
def blowout_features(spread_team, role: float, frm: float = BLOWOUT_FROM) -> tuple:
    """(fav x starter, fav x bench, dog x starter, dog x bench): points of
    spread beyond `frm`, as a favourite (fav) or an underdog (dog), split by
    the player's role mix (minutes_role of his base minutes, 0..1). Zeros
    without a spread."""
    s = num(spread_team)
    if s is None:
        return (0.0, 0.0, 0.0, 0.0)
    role = min(1.0, max(0.0, float(role or 0.0)))
    fav = max(0.0, -s - frm)
    dog = max(0.0, s - frm)
    return (fav * role, fav * (1.0 - role), dog * role, dog * (1.0 - role))


def blowout_factor(spread_team, role: float, bp: dict = None) -> float:
    """Expected minutes multiplier from the market spread. A starter on a
    big favourite sits out the end of the game; a bench player gains those
    minutes; big underdogs empty their bench less. Fitted (fit_blowout)."""
    bp = bp or BLOWOUT_DEFAULT
    x = blowout_features(spread_team, role, bp.get("from", BLOWOUT_FROM))
    f = (1.0 + bp.get("fav_starter", 0.0) * x[0] + bp.get("fav_bench", 0.0) * x[1]
         + bp.get("dog_starter", 0.0) * x[2] + bp.get("dog_bench", 0.0) * x[3])
    return max(BLOWOUT_CLAMP[0], min(BLOWOUT_CLAMP[1], f))


def fit_blowout(rows: list, frm: float = BLOWOUT_FROM, ridge: float = 1.0, iters: int = 8) -> dict:
    """The four blowout slopes, on rows {ratio, x, xbar, w}: ratio = actual
    minutes / base minutes, x = tonight's blowout_features, xbar = the same
    features averaged over the base's sample games, w = the base minutes.

    The model is ratio = (1 + b.x) / (1 + b.xbar), fitted by Gauss-Newton
    (weighted by base minutes, so the curve is fitted where the lines are).
    NOT by the tempting linearisation ratio - 1 = b.(x - ratio.xbar): that
    puts the noisy ratio on both sides, and on bench players (3 to 21 minutes
    on an 11-minute base) the induced correlation flipped the bench slopes'
    sign in the 2025-26 dev window although every binned cell said bench
    players gain minutes in blowouts. Ratios winsorised to [0.25, 1.75] (an
    injury exit is not a blowout); a small ridge keeps an unidentified slope
    at zero. The defaults with n when there is too little data."""
    try:
        import numpy as np
        X, XB, R, W = [], [], [], []
        for r in rows:
            ratio = num(r.get("ratio"))
            x, xb = r.get("x"), r.get("xbar")
            if ratio is None or not x or not xb:
                continue
            X.append(list(x))
            XB.append(list(xb))
            R.append(min(1.75, max(0.25, ratio)))
            W.append(max(1.0, num(r.get("w")) or 1.0))
        if len(R) < 500:
            return {**BLOWOUT_DEFAULT, "from": frm, "n": len(R)}
        X, XB, R, W = np.array(X), np.array(XB), np.array(R), np.array(W)
        W = W / W.mean()
        b = np.zeros(4)
        for _ in range(iters):
            nu, de = 1.0 + X @ b, 1.0 + XB @ b
            de = np.maximum(de, 0.2)
            f = nu / de
            J = (X * de[:, None] - XB * nu[:, None]) / (de ** 2)[:, None]
            e = R - f
            H = J.T @ (J * W[:, None]) + ridge * np.eye(4)
            g = J.T @ (W * e) - ridge * b
            step = np.linalg.solve(H, g)
            b = b + step
            if float(np.max(np.abs(step))) < 1e-8:
                break
        return {"from": frm, "fav_starter": float(b[0]), "fav_bench": float(b[1]),
                "dog_starter": float(b[2]), "dog_bench": float(b[3]), "n": len(R)}
    except Exception:  # noqa: BLE001
        return {**BLOWOUT_DEFAULT, "from": frm, "n": 0}


# ── shrinkage by method of moments ───────────────────────────────────────────
def fit_pop_k(state: State, season: int) -> dict:
    """{stat: K minutes}: how many minutes of the position x role mean a
    player's own per-minute rate is shrunk with, by method of moments on
    `season` (falling back to last season when thin): K = phi x mean /
    tau^2, where phi is the game-level dispersion of counts about each
    player's own rate and tau^2 the spread of TRUE rates between players
    (the observed spread less the sampling part). Clamped to POP_K_BOUNDS."""
    out = dict(POP_K_DEFAULT)
    try:
        for ss in (season, season - 1):
            players = [p for p in state.players.values() if sum(g.min for g in p.season_games(ss)) >= 100]
            if len(players) >= 300:
                break
        else:
            return out
        for s in BASE_STATS:
            by_grp = defaultdict(list)
            for p in players:
                gl = p.season_games(ss)
                m = sum(g.min for g in gl)
                c = sum(g.stat(s) for g in gl)
                st = sum(g.starter for g in gl) / len(gl)
                by_grp[(p.position or "X", 1 if st >= 0.5 else 0)].append((m, c, gl))
            ks = []
            for grp, lst in by_grp.items():
                if len(lst) < 40:
                    continue
                M = sum(m for m, _, _ in lst)
                C = sum(c for _, c, _ in lst)
                rbar = C / M if M else 0.0
                if rbar <= 0:
                    continue
                pn = pd_ = 0.0
                for m, c, gl in lst:
                    r = c / m
                    for g in gl:
                        mu = r * g.min
                        pn += (g.stat(s) - mu) ** 2
                        pd_ += mu
                phi = max(1.0, pn / pd_) if pd_ > 0 else 1.0
                sw = sum(m * (c / m - rbar) ** 2 for m, c, _ in lst)
                denom = M - sum(m * m for m, _, _ in lst) / M
                tau2 = (sw - (len(lst) - 1) * phi * rbar) / denom if denom > 0 else 0.0
                if tau2 <= 0:
                    k = POP_K_BOUNDS[1]
                else:
                    k = phi * rbar / tau2
                ks.append((len(lst), min(POP_K_BOUNDS[1], max(POP_K_BOUNDS[0], k))))
            if ks:
                out[s] = sum(n * k for n, k in ks) / sum(n for n, _ in ks)
        return out
    except Exception:  # noqa: BLE001
        return out


# ── the variance function and calibration ────────────────────────────────────
def fit_variance(rows: list, min_rows: int = 400) -> tuple:
    """(a, b, c) in E[(y - mu)^2] = a mu + b mu^2 + c mu^2 / n, fitted on
    {mu, y, n} rows (n = his current-season games before the game).

    THE THIRD TERM IS THE PROJECTION'S OWN ERROR. a mu + b mu^2 is how much a
    player's game moves about his true mean; c mu^2 / n is how far the
    projected mean itself can be from that true mean, which shrinks as his
    sample grows. Without it a sixth-game projection and a twenty-sixth-game
    projection get the same spread, the first over-confident and the second
    under-confident — and one calibration slope cannot fix both (the
    2025-26 dev window: raw slope 0.85 in December-January against a slope
    fitted on November's thinner samples).

    Least squares on the rows (squared errors winsorised at the 99.9th
    percentile: one 40-point night is not a variance), terms kept
    non-negative by dropping any that fit below zero. None when thin."""
    try:
        import numpy as np
        pts = [(float(r["mu"]), float(r["y"]), float(r.get("n") or 10.0)) for r in rows
               if isinstance(r.get("mu"), (int, float)) and isinstance(r.get("y"), (int, float)) and r["mu"] > 0]
        if len(pts) < min_rows:
            return None
        mu = np.array([p[0] for p in pts])
        y = np.array([p[1] for p in pts])
        n = np.maximum(1.0, np.array([p[2] for p in pts]))
        e2 = (y - mu) ** 2
        e2 = np.minimum(e2, np.quantile(e2, 0.999))
        X = np.column_stack([mu, mu * mu, mu * mu / n])
        active = [0, 1, 2]
        coef = np.zeros(3)
        for _ in range(3):
            sol = np.linalg.lstsq(X[:, active], e2, rcond=None)[0]
            if (sol >= 0).all() or len(active) == 1:
                coef = np.zeros(3)
                coef[active] = np.maximum(sol, 0.0)
                break
            active = [a for a, s in zip(active, sol) if s >= 0] or [0]
        a, b, c = (float(x) for x in coef)
        return (max(a, 0.3), max(b, 0.0), max(c, 0.0))
    except Exception:  # noqa: BLE001
        return None


# ── the empirical shape (backtest v3) ────────────────────────────────────────
# Points arrive in 2s and 3s: their variance is large for their mean because of
# the chunk size, not because of a long right tail, and a negative binomial —
# whose skew is tied to variance / mean — makes them about twice as skewed as
# they are. Standardised residuals (y - mu) / sd on 2025-26: points skew 0.37
# at mu 11-29 against the NB's 0.81, Pts+Reb+Ast 0.21 against 0.64; the NB's
# median then sits low, and v2 leaned UNDER on 83% of points rows that went
# over 46% of the time. Rebounds, assists and threes matched the NB (0.58 v
# 0.68, 0.81 v 0.83, 0.97 v 1.01). So the points-type markets read the
# MEASURED shape — the nba/distributions.py RATIO_TABLE idea — fitted
# walk-forward: the percentiles of the standardised residual in bands of the
# projected mean. The model's own mean and variance still set location and
# scale; only the shape is the data's.
SHAPE_PCTS = [0.0, 0.5] + [float(x) for x in range(1, 100)] + [99.5, 100.0]
SHAPE_BANDS = 4
SHAPE_MIN_ROWS = 3000


def fit_shape(rows: list, n_bands: int = SHAPE_BANDS, min_rows: int = SHAPE_MIN_ROWS):
    """{"edges": [mu band edges], "bands": [{"n", "z": percentiles at
    SHAPE_PCTS}]} from {mu, var, y} rows, or None when thin."""
    try:
        import numpy as np
        pts = [(float(r["mu"]), (float(r["y"]) - float(r["mu"])) / math.sqrt(float(r["var"])))
               for r in rows if isinstance(r.get("mu"), (int, float)) and isinstance(r.get("var"), (int, float))
               and r["var"] > 0 and isinstance(r.get("y"), (int, float))]
        if len(pts) < min_rows:
            return None
        mu = np.array([p[0] for p in pts])
        z = np.array([p[1] for p in pts])
        edges = [float(x) for x in np.quantile(mu, [i / n_bands for i in range(1, n_bands)])]
        idx = np.searchsorted(np.array(edges), mu, side="right")
        bands = []
        for b in range(n_bands):
            zb = z[idx == b]
            if len(zb) < 200:
                zb = z                                        # a thin band reads the whole table
            bands.append({"n": int((idx == b).sum()),
                          "z": [float(v) for v in np.percentile(zb, SHAPE_PCTS)]})
        return {"edges": edges, "bands": bands}
    except Exception:  # noqa: BLE001
        return None


def shape_cdf(x: float, zq: list) -> float:
    """P(z <= x) for a percentile list at SHAPE_PCTS, linear between them."""
    if x <= zq[0]:
        return 0.0
    if x >= zq[-1]:
        return 1.0
    lo, hi = 0, len(zq) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if zq[mid] <= x:
            lo = mid
        else:
            hi = mid
    span = zq[hi] - zq[lo]
    t = (x - zq[lo]) / span if span > 0 else 0.5
    return (SHAPE_PCTS[lo] + t * (SHAPE_PCTS[hi] - SHAPE_PCTS[lo])) / 100.0


def shape_band(shape: dict, mu: float) -> list:
    edges = shape.get("edges") or []
    b = sum(1 for e in edges if e <= mu)            # the band fit_shape put this mean in
    bands = shape.get("bands") or []
    return (bands[min(b, len(bands) - 1)] or {}).get("z") if bands else None


def logit(p: float) -> float:
    p = min(max(float(p), 1e-6), 1.0 - 1e-6)
    return math.log(p / (1.0 - p))


def sigmoid(z: float) -> float:
    if z >= 0:
        e = math.exp(-z)
        return 1.0 / (1.0 + e)
    e = math.exp(z)
    return e / (1.0 + e)


def fit_calibration(rows: list, prior_k: float = 1.0, prior_sd: float = 0.5, min_rows: int = 300):
    """The one-parameter calibration of nba/calibration.py fitted per market:
    logit(P_hit) = k x logit(P_side), on {p, y} rows (p = the model's settled
    P(over), y = 1 when the result went over; pushes excluded). Maximum a
    posteriori with a N(prior_k, prior_sd) prior, by Newton. Symmetric and
    monotone, so the lean and the ranking of plays never move — only how
    sure the number claims to be. Returns (k, n); (prior_k, n) when thin."""
    try:
        pts = [(logit(r["p"]), int(r["y"])) for r in rows
               if isinstance(r.get("p"), (int, float)) and r.get("y") in (0, 1)]
        if len(pts) < min_rows:
            return prior_k, len(pts)
        k = prior_k
        for _ in range(30):
            g = -(k - prior_k) / prior_sd ** 2
            h = -1.0 / prior_sd ** 2
            for z, y in pts:
                p = sigmoid(k * z)
                g += (y - p) * z
                h -= p * (1.0 - p) * z * z
            step = g / h
            k -= step
            if abs(step) < 1e-7:
                break
        return max(0.05, min(3.0, k)), len(pts)
    except Exception:  # noqa: BLE001
        return prior_k, 0


def game_row(rec: dict, rt: dict):
    """What one game said BEFORE it was played, beside what happened — the
    row fit_market_weights learns from. Recorded by the backtest when the
    game is priced (so the ratings are the ones of the night before). None
    without a market line or ratings."""
    try:
        tot, sh = rec.get("total"), rec.get("spread_home")
        if tot is None or sh is None or not rt:
            return None
        h, a = rec["home"], rec["away"]
        pr = expected_pace(rt, h, a)
        p_h, p_a = expected_ppp(rt, h, a), expected_ppp(rt, a, h)
        if pr is None or not p_h or not p_a:
            return None
        sides = []
        for tid, ppp, spread_t in ((h, p_h, sh), (a, p_a, -sh)):
            act = num((rec["box"].get(tid) or {}).get("pts"))
            if act is not None:
                sides.append((act, ppp, tot / 2.0 - spread_t / 2.0))
        return {"date": rec.get("date"), "pace": rec["pace"], "pace_ratings": pr,
                "pace_market": tot / (p_h + p_a), "sides": sides}
    except Exception:  # noqa: BLE001
        return None


def fit_market_weights(rows: list, min_games: int = 300) -> dict:
    """Walk-forward weights of the market in the game expectation, by least
    squares on games before the refit (rows from game_row): first w_pace in
    pace = w x (the pace the total implies) + (1 - w) x the ratings pace,
    against each game's actual pace; then, with that pace, w_score in team
    points = w x (the implied team total) + (1 - w) x the model's points,
    against actual points. Both clamped to [0, 1]: a market that adds nothing
    fits to 0 and the term switches itself off. {} when too few games."""
    try:
        rows = [r for r in rows or [] if r]
        if len(rows) < min_games:
            return {}
        num_p = sum((r["pace"] - r["pace_ratings"]) * (r["pace_market"] - r["pace_ratings"]) for r in rows)
        den_p = sum((r["pace_market"] - r["pace_ratings"]) ** 2 for r in rows)
        w_p = max(0.0, min(1.0, num_p / den_p)) if den_p > 0 else 0.0
        num_s = den_s = 0.0
        for r in rows:
            pace = w_p * r["pace_market"] + (1.0 - w_p) * r["pace_ratings"]
            for act, ppp, imp in r["sides"]:
                model = pace * ppp
                num_s += (act - model) * (imp - model)
                den_s += (imp - model) ** 2
        w_s = max(0.0, min(1.0, num_s / den_s)) if den_s > 0 else 0.0
        return {"w_pace": w_p, "w_score": w_s, "n_games": len(rows)}
    except Exception:  # noqa: BLE001
        return {}


# ── one player's sample: rates, minutes, the sample's paces and opponents ───
def sample_stats(p: PlayerHist, season: int, state: State, rt: dict, bp: dict, pop_k: dict) -> dict:
    """Everything about a player's own sample this season that the
    projection needs, before the game in front of him: recency-weighted
    minutes, shrunk per-minute rates (with last season as a prior), his role
    and position, and the weighted means of the paces, opponent indices and
    blowout factors his rates were earned under. {} with no current games."""
    try:
        cur = p.season_games(season)
        n = len(cur)
        if n == 0:
            return {}
        newest = cur[::-1]
        w = recency_weights(n)
        mins = [g.min for g in newest]
        base_raw = sum(wi * m for wi, m in zip(w, mins))
        role_games = newest[:ROLE_N]
        role = sum(g.starter for g in role_games) / len(role_games)
        started = 1 if role >= 0.5 else 0
        pos = p.position or "X"
        prev = p.season_games(season - 1)
        prev_min = sum(g.min for g in prev)
        transfer = bool(prev) and prev[-1].team != cur[-1].team

        # minutes: the early-season prior is last season's mean, same team only (nba/usage.py)
        base = base_raw
        prev_same = [g for g in prev if g.team == cur[-1].team]
        if len(prev_same) >= PREV_MIN_GAMES_MINUTES and not transfer:
            pm = sum(g.min for g in prev_same) / len(prev_same)
            base = (n * base_raw + 1.0 * pm) / (n + 1.0)

        # the weights a rate gives each game: recency x minutes
        wm = [wi * m for wi, m in zip(w, mins)]
        swm = sum(wm) or 1.0
        pace_sample = sum(x * g.pace for x, g in zip(wm, newest)) / swm
        opp_sample = {}
        for s, (metric, side) in STAT_OPP.items():
            acc = tot = 0.0
            for x, g in zip(wm, newest):
                v = index_of(rt, metric, side, g.opp)
                if v is not None:
                    acc += x * v
                    tot += x
            opp_sample[s] = (acc / tot) if tot > 0 else None
        # blowout features averaged over the sample (recency weights: minutes
        # base), at his minutes role tonight
        mix = minutes_role(base)
        xbar = [0.0, 0.0, 0.0, 0.0]
        fbar = 0.0
        for wi, g in zip(w, newest):
            x = blowout_features(g.spread, mix, (bp or BLOWOUT_DEFAULT).get("from", BLOWOUT_FROM))
            for i in range(4):
                xbar[i] += wi * x[i]
            fbar += wi * blowout_factor(g.spread, mix, bp)

        m_cur = sum(mins)
        rates, rate_parts = {}, {}
        for s in BASE_STATS:
            r_cur = sum(wi * g.stat(s) for wi, g in zip(w, newest)) / (base_raw or 1.0)
            r_grp = state.group_rate(season, pos, started, s)
            if r_grp is None:
                r_grp = r_cur
            kp = float((pop_k or POP_K_DEFAULT).get(s, POP_K_DEFAULT[s]))
            mu0, k0, src = r_grp, kp, "position x role"
            if prev_min >= PREV_MIN_MINUTES:
                r_prev = sum(g.stat(s) for g in prev) / prev_min
                r_prev_s = (prev_min * r_prev + kp * r_grp) / (prev_min + kp)
                mu0 = r_prev_s
                k0 = PREV_RATE_K[s] * (TRANSFER_PRIOR_SCALE if transfer else 1.0)
                src = "last season" + (" (transfer, half weight)" if transfer else "")
            rate = (m_cur * r_cur + k0 * mu0) / (m_cur + k0)
            rates[s] = rate
            rate_parts[s] = {"own": round(r_cur, 5), "prior": round(mu0, 5), "prior_minutes": round(k0, 1),
                             "own_minutes": round(m_cur, 1), "prior_source": src}
        return {"n": n, "base_raw": base_raw, "base": base, "role": role, "mix": mix, "started": started,
                "position": pos, "transfer": transfer, "prev_minutes": prev_min, "rates": rates,
                "rate_parts": rate_parts, "pace_sample": pace_sample, "opp_sample": opp_sample,
                "xbar": xbar, "fbar": fbar, "team": cur[-1].team, "last_date": cur[-1].date}
    except Exception:  # noqa: BLE001 — Rule 2
        return {}


def own_spread(p: PlayerHist, season: int, stats: tuple, n: int = SIGMA_N):
    """(mean, variance, games) of the per-game SUM of `stats` over his newest
    n games this season — the combo's spread measured from his own sums, so
    the real correlation between points and rebounds is carried (nba/usage.py).
    None when fewer than 3 games."""
    gl = p.season_games(season)[-n:]
    if len(gl) < 3:
        return None
    vals = [sum(g.stat(s) for s in stats) for g in gl]
    m = sum(vals) / len(vals)
    v = sum((x - m) ** 2 for x in vals) / (len(vals) - 1)
    return m, v, len(vals)
