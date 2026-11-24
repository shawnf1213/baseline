"""
What the NCAAF model needs, computed from stored box scores.

ONE STATE, TWO CALLERS. `State` holds everything known BEFORE a date: each
player's games, each team's games, the opponent-adjusted team ratings and
the population rates by role. The backtest feeds it one Eastern date at a
time and projects that date's games from what it held the night before; the
live path (model.project / price_board) feeds it the whole store once. Both
then call the same model.core(), so the function the backtest scores is the
function that ships (the nba/backtest.py rule).

FBS v FBS ONLY. An FBS team's game against an FCS opponent (Texas A&M 48,
Samford 0; spread -53.5) is a buy game: the starters leave at half-time, the
rates are inflated, the opponent has no meaningful rating and books seldom
post on it. Those games are kept in the store but are in no player's sample,
no rating, no team volume and no evaluation row (the ncaab non-D1 rule).

THE INVISIBLE ZERO. ESPN's box lists a player in a category only when he
recorded something in it, and in the box at all only when he recorded
something somewhere. A player who appears (in any category: a catch, a
carry, a kick return, a special-teams tackle) gets 0 for every category he
is absent from — he played. A receiver who played and did nothing at all is
invisible: that game is missing from his sample (his reception share is
measured over games he appears in, which flatters fringe receivers) and from
the backtest's evaluation rows. The populations the backtest scores (>= 2
receptions a game, >= 5 carries, >= 10 attempts) are regular players for
whom such a game is rare, and the play-by-play shows it is not negligible
for fringe receivers — model.py says what that means for a book line.

THE SHAPE OF A PROJECTION (model.core, the nfl/model2.py construction):

    team plays      opponent-adjusted tempo (plays = league x O_team x D_opp),
                    blended with the plays the market total implies (w_pace,
                    fitted), x the script's plays multiplier
    pass rate       the team's own DE-SCRIPTED pass rate (each past game's
                    pass rate / what its own spread predicted), re-scripted
                    with tonight's spread — the nfl/model2.py rule, so a team
                    that always leads is not scripted twice
    player volume   team pass attempts x his share of them (QB), team rushes x
                    his carry share, team completions x his reception share —
                    the share x a BLOWOUT factor (a starter's share falls when
                    the game is out of hand and a backup's rises; fitted)
    efficiency      his own completion %, yards per attempt / carry /
                    reception, TD rate: recency-weighted, shrunk on its
                    EFFECTIVE sample toward players in his role, x tonight's
                    opponent over the opponents IN HIS SAMPLE (rate only), x
                    the market's view of the team's scoring (fitted
                    elasticities)

PACE SCALES VOLUME, DEFENCE SCALES THE RATE, AND THEY ARE SEPARATELY CLAMPED
(PLAYS_CLAMP / PR_CLAMP, OPP_CLAMP, MARKET_CLAMP): applying a defensive rating
to volume as well as rate counts the opponent twice — the spread that scripts
the volume is itself a statement about how good the opponent is
(nfl/ratings.py rule 3).

Rule 2: nothing here raises into a caller; a failure returns None / {} / 1.0
with the caller saying so.
"""
from __future__ import annotations

import math
from collections import defaultdict

# ── the box stats the model reads ────────────────────────────────────────────
PSTATS = ("pass_cmp", "pass_att", "pass_yds", "pass_td", "rush_att", "rush_yds", "rec", "rec_yds")
# volume shares: kind -> (his stat, the team's stat it is a share of)
SHARES = {"ds": ("pass_att", "t_pass_att"), "cs": ("rush_att", "t_rush_att"), "rs": ("rec", "t_pass_cmp")}
# efficiency rates: name -> (numerator, denominator); the opponent metric has the same name
RATES = {"cmp": ("pass_cmp", "pass_att"), "ypa": ("pass_yds", "pass_att"), "tdr": ("pass_td", "pass_att"),
         "ypc": ("rush_yds", "rush_att"), "ypr": ("rec_yds", "rec")}
ROLES = ("QB", "RB", "WR")

# ── roles (the box has no positions) ────────────────────────────────────────
QB_MIN_ATT = 5.0              # pass attempts per game in his sample: a passer
RB_MIN_CAR = 1.5              # carries per game, and more carries than catches: a back

# ── recency (the nfl/model2.py half-lives, in games) ────────────────────────
HL_SHARE = 4.0                # opportunity shares move with the role
HL_RATE = 10.0                # efficiency is stable
HL_TEAM = 6.0                 # team pass rate and tempo
RHO_SHARE = 0.35              # a prior-season game in a share (same team)
RHO_RATE = 0.70               # a prior-season game in a rate
RHO_TEAM = 0.50               # a prior-season game in a team's pass rate
LAMBDA_TEAM_SHARE = 0.25      # a game for ANOTHER team in a share (a transfer's old role)
K_TEAM = 3.0                  # games of league prior in a team's pass rate
SIGMA_N = 20                  # games behind a player's own spread

# THE SHARE IS BARELY SHRUNK, AND THAT IS MEASURED. The NFL's fringe prior
# (nfl/model2.SHARE_PRIOR: "a man with no games here gets little", K = 0.5
# game) rests on 17-game seasons plus last season; a college player has 4-8
# games, and a fringe prior worth even one game pulled every evaluated
# player's share 7-12% below his own (2025, Oct-Jan: quarterbacks' own
# pass-attempt share 0.908 -> 0.796 after shrinkage, actual 0.911; backs' own
# carry share 0.292 -> 0.272, actual 0.290; receivers' own catch share 0.176
# -> 0.154, actual 0.166-0.173) while the team volume they multiply was
# unbiased to 1%. The players books post are selected on volume, so their
# own share is not noise around a fringe mean. The prior is now the mean
# share of players in his role (State.group_share) worth K_SHARE games — a
# touch, for the thinnest samples.
K_SHARE = 0.3
SHARE_PRIOR = {"ds": {"QB": 0.75, "RB": 0.0, "WR": 0.0},       # before a season's group means exist
               "cs": {"QB": 0.15, "RB": 0.25, "WR": 0.02},
               "rs": {"QB": 0.0, "RB": 0.07, "WR": 0.12}}
GROUP_SHARE_MIN_PLAYERS = 40

# ── rate shrinkage: K in the rate's own denominator (attempts / carries / catches)
# Start values from per-unit noise over the true spread between players
# (yards per carry: ~7 yd per carry over ~0.7 yd between backs -> ~100
# carries); fit_rate_k (method of moments) replaces them walk-forward.
K_RATE_DEFAULT = {"cmp": 150.0, "ypa": 120.0, "tdr": 400.0, "ypc": 90.0, "ypr": 25.0}
K_RATE_BOUNDS = {"cmp": (40.0, 600.0), "ypa": (30.0, 600.0), "tdr": (100.0, 2000.0),
                 "ypc": (20.0, 400.0), "ypr": (8.0, 150.0)}
RATE_PRIOR_DEFAULT = {"QB": {"cmp": 0.62, "ypa": 7.4, "tdr": 0.046, "ypc": 3.0, "ypr": 10.0},
                      "RB": {"cmp": 0.55, "ypa": 6.5, "tdr": 0.03, "ypc": 5.0, "ypr": 8.0},
                      "WR": {"cmp": 0.55, "ypa": 6.5, "tdr": 0.03, "ypc": 7.0, "ypr": 12.5}}
GROUP_MIN_DEN = {"cmp": 2000, "ypa": 2000, "tdr": 2000, "ypc": 1500, "ypr": 1000}

# ── team ratings ─────────────────────────────────────────────────────────────
# metric -> (y of one offence-v-defence observation, its weight). Every one
# is multiplicative, opponent-adjusted (the KenPom construction: y = league x
# O_off x D_def by alternating weighted means) and shrunk with a prior worth
# TEAM_K[metric] (in the weight's unit) toward last season's rating carried
# over by PRIOR_RHO (college rosters turn over; coaches' tempo less so).
METRICS = ("plays", "ppp", "cmp", "ypa", "ypr", "ypc", "tdr")
TEAM_K = {"plays": 3.0, "ppp": 250.0, "cmp": 150.0, "ypa": 150.0, "ypr": 100.0, "ypc": 150.0, "tdr": 500.0}
PRIOR_RHO = {"plays": 0.6, "ppp": 0.5, "cmp": 0.5, "ypa": 0.5, "ypr": 0.4, "ypc": 0.5, "tdr": 0.4}
SOLVE_ITERS = 25

# ── clamps (separate, per term — the NBA / NFL containment rule) ────────────
PLAYS_CLAMP = (0.80, 1.20)    # tonight's plays over the team's own mean
PR_CLAMP = (0.75, 1.25)       # tonight's pass rate over the team's de-scripted base
PR_BOUNDS = (0.20, 0.80)
OPP_CLAMP = (0.85, 1.15)
MARKET_CLAMP = (0.88, 1.12)
SHARE_BLOW_CLAMP = (0.40, 1.80)

# ── the game script: the nfl/volume.py scenario mixture, college bands ─────
# A team winning by three scores runs the ball and its starters sit; a team
# losing by three scores throws. College margins are wider than the NFL's
# (sigma fitted, ~15-17 points against the NFL's 13.2) and the play-calling
# change starts later, so the blowout band is 17 points, not 14.
SCENARIOS = ("win_big", "win_close", "lose_close", "lose_big")
BLOWOUT = 17.0
SCRIPT_DEFAULT = {"sigma": 16.0, "pr": {"win_big": 0.86, "win_close": 0.96, "lose_close": 1.04, "lose_big": 1.12},
                  "plays": {"win_big": 1.0, "win_close": 1.0, "lose_close": 1.0, "lose_big": 0.97}}

# ── the share blowout curve (ncaab/stats.py fit_blowout, shares not minutes) ─
# Beyond BLOW_FROM points of spread a starter's share of his team's volume
# falls (the backup takes the fourth quarter) and a reserve's rises. The role
# axis is his base share between ROLE_LO (a reserve) and ROLE_HI (the
# starter's share) of that volume; the four slopes (favourite / underdog x
# starter / reserve) are FITTED walk-forward per share kind.
BLOW_FROM = 10.0
ROLE_LO = {"ds": 0.30, "cs": 0.12, "rs": 0.06}
ROLE_HI = {"ds": 0.85, "cs": 0.45, "rs": 0.20}
BLOW_DEFAULT = {"from": BLOW_FROM, "fav_starter": -0.006, "fav_bench": 0.01, "dog_starter": -0.002, "dog_bench": 0.0}

# ── the market term (NORTH_STAR rule 6) ─────────────────────────────────────
# The team's implied points (total / 2 - spread / 2) against the ratings'
# own expected points: the market knows the injuries, the quarterback news and
# the weather the box scores do not. The ratio scales each efficiency by a
# FITTED elasticity (fit_market) — a term the data does not support fits to 0.
MKT_STATS = ("cmp", "ypa", "tdr", "ypc", "ypr")


def num(v):
    """float or None (never NaN)."""
    try:
        f = float(v)
        return None if f != f else f
    except (TypeError, ValueError):
        return None


def _nz(v) -> float:
    f = num(v)
    return f if f is not None else 0.0


def phi(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def logit(p: float) -> float:
    p = min(max(float(p), 1e-6), 1.0 - 1e-6)
    return math.log(p / (1.0 - p))


def sigmoid(z: float) -> float:
    if z >= 0:
        e = math.exp(-z)
        return 1.0 / (1.0 + e)
    e = math.exp(z)
    return e / (1.0 + e)


# ── one played game of one player ────────────────────────────────────────────
class PG:
    """One FBS v FBS game a player appeared in (any box category)."""
    __slots__ = ("date", "season", "game_id", "team", "opp", "home", "spread", "total",
                 "pass_cmp", "pass_att", "pass_yds", "pass_td", "rush_att", "rush_yds", "rec", "rec_yds",
                 "t_plays", "t_pass_att", "t_rush_att", "t_pass_cmp")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    def stat(self, s):
        return getattr(self, s)

    def share(self, kind):
        a, b = SHARES[kind]
        den = getattr(self, b) or 0.0
        return (getattr(self, a) or 0.0) / den if den > 0 else None


class PlayerHist:
    __slots__ = ("pid", "name", "team", "games", "by_season")

    def __init__(self, pid):
        self.pid = pid
        self.name = None
        self.team = None
        self.games = []                       # chronological, oldest first
        self.by_season = defaultdict(list)

    def season_games(self, season) -> list:
        return self.by_season.get(season) or []


class TG:
    """One FBS v FBS team-game: the team's volume and the game's line."""
    __slots__ = ("date", "season", "game_id", "team", "opp", "home", "neutral", "spread", "total", "margin",
                 "plays", "pass_att", "pass_cmp", "pass_yds", "pass_td", "rush_att", "rush_yds", "pts", "opp_pts")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    @property
    def pass_rate(self):
        return (self.pass_att / self.plays) if self.plays else None


def game_record(g: dict, tgs: dict):
    """{id, date, season, home, away, neutral, spread_home, total, box} for one
    FINAL FBS v FBS game with both team boxes and sane volume, or None."""
    try:
        if not g.get("fbs_game"):
            return None
        if not g.get("done") and g.get("status") != "STATUS_FINAL":
            return None
        h, a = g.get("home_id"), g.get("away_id")
        th, ta = (tgs or {}).get(h), (tgs or {}).get(a)
        if not th or not ta:
            return None
        for t in (th, ta):
            if not num(t.get("plays")) or num(t.get("plays")) < 25 or num(t.get("pass_att")) is None \
                    or num(t.get("rush_att")) is None:
                return None
        return {"id": g.get("id"), "date": g.get("et_date"), "season": g.get("season"), "home": h, "away": a,
                "neutral": g.get("neutral"), "spread_home": num(g.get("spread_home")), "total": num(g.get("total")),
                "box": {h: th, a: ta}}
    except Exception:  # noqa: BLE001
        return None


# ── recency weights ──────────────────────────────────────────────────────────
def decay(age: int, hl: float) -> float:
    return 0.5 ** (age / hl)


def role_of(games: list) -> str:
    """QB / RB / WR from a player's own games (newest season first): the box
    carries no positions, so the role is what he does."""
    if not games:
        return "WR"
    n = len(games)
    att = sum(_nz(g.pass_att) for g in games) / n
    car = sum(_nz(g.rush_att) for g in games) / n
    rec = sum(_nz(g.rec) for g in games) / n
    if att >= QB_MIN_ATT:
        return "QB"
    if car >= RB_MIN_CAR and car >= rec:
        return "RB"
    return "WR"


# ── the state ────────────────────────────────────────────────────────────────
class State:
    """Everything known before a date. ingest() one date at a time (the
    backtest) or everything at once (the live path)."""

    def __init__(self, teams: dict = None):
        self.teams = dict(teams or {})
        self.players = {}
        self.team_games = defaultdict(list)            # team -> [TG], chronological
        self.games = []
        self.games_by_season = defaultdict(list)
        self.group = defaultdict(lambda: defaultdict(float))   # (season, role) -> rate sums
        self.last_date = None
        self._ratings = {}
        self.final_ratings = {}
        self.ge_cache = {}                             # team-level expectations, until the next ingest

    def ingest(self, games: list, team_games: list, player_games: list):
        """Add box scores (any number of dates, in date order). Only final
        FBS v FBS games with both team boxes are used."""
        tg_by = defaultdict(dict)
        for r in team_games or []:
            tg_by[r.get("game_id")][r.get("team_id")] = r
        pg_by = defaultdict(list)
        for r in player_games or []:
            pg_by[r.get("game_id")].append(r)
        for g in sorted(games or [], key=lambda x: (x.get("et_date") or "", x.get("date") or "")):
            rec = game_record(g, tg_by.get(g.get("id")) or {})
            if rec is None:
                continue
            h, a, season = rec["home"], rec["away"], rec["season"]
            sh = rec["spread_home"]
            prows = pg_by.get(g.get("id")) or []
            ptd = defaultdict(float)
            for r in prows:
                ptd[r.get("team_id")] += _nz(r.get("pass_td"))
            for tid in (h, a):
                rec["box"][tid] = dict(rec["box"][tid], pass_td=ptd.get(tid, 0.0))
            self.games.append(rec)
            self.games_by_season[season].append(rec)
            tgo = {}
            for tid, opp in ((h, a), (a, h)):
                b, bo = rec["box"][tid], rec["box"][opp]
                spread_t = None if sh is None else (sh if tid == h else -sh)
                pts, opp_pts = num(b.get("pts")), num(bo.get("pts"))
                t = TG(date=g.get("et_date"), season=season, game_id=g.get("id"), team=tid, opp=opp,
                       home=1 if (tid == h and not g.get("neutral")) else 0, neutral=g.get("neutral"),
                       spread=spread_t, total=rec["total"],
                       margin=(pts - opp_pts) if (pts is not None and opp_pts is not None) else None,
                       plays=_nz(b.get("plays")), pass_att=_nz(b.get("pass_att")), pass_cmp=_nz(b.get("pass_cmp")),
                       pass_yds=_nz(b.get("pass_yds")), pass_td=_nz(b.get("pass_td")),
                       rush_att=_nz(b.get("rush_att")), rush_yds=_nz(b.get("rush_yds")), pts=pts, opp_pts=opp_pts)
                self.team_games[tid].append(t)
                tgo[tid] = t
            for r in prows:
                tid = r.get("team_id")
                if tid not in (h, a):
                    continue
                pid = r.get("athlete_id")
                if pid is None:
                    continue
                p = self.players.get(pid)
                if p is None:
                    p = self.players[pid] = PlayerHist(pid)
                p.name = r.get("name") or p.name
                p.team = tid
                t = tgo[tid]
                st = {s: _nz(r.get(s)) for s in PSTATS}
                e = PG(date=g.get("et_date"), season=season, game_id=g.get("id"), team=tid, opp=t.opp,
                       home=t.home, spread=t.spread, total=t.total, t_plays=t.plays, t_pass_att=t.pass_att,
                       t_rush_att=t.rush_att, t_pass_cmp=t.pass_cmp, **st)
                p.games.append(e)
                p.by_season[season].append(e)
            d = g.get("et_date")
            if d and (self.last_date is None or d > self.last_date):
                self.last_date = d
        self._ratings = {}
        self.ge_cache = {}

    # ---- population rates by role ----------------------------------------
    def build_groups(self, season):
        """(season, role) -> rate numerator / denominator sums over every
        player-game of that season, the role read from the player's season.
        Recomputed on demand (cached until the next ingest)."""
        key = ("_g", season)
        if key in self._ratings:
            return self._ratings[key]
        sums = defaultdict(lambda: defaultdict(float))
        for p in self.players.values():
            gl = p.season_games(season)
            if not gl:
                continue
            role = role_of(gl)
            sm = sums[role]
            for gg in gl:
                for nm, (a, b) in RATES.items():
                    sm[nm + "_n"] += _nz(gg.stat(a))
                    sm[nm + "_d"] += _nz(gg.stat(b))
            if len(gl) >= 2:
                for kind in SHARES:
                    vals = [x for x in (gg.share(kind) for gg in gl) if x is not None]
                    if vals:
                        sm[kind + "_sum"] += sum(vals) / len(vals)
                        sm[kind + "_np"] += 1
        self._ratings[key] = sums
        return sums

    def group_share(self, season, role: str, kind: str) -> float:
        """The mean share (players weighted equally) of `kind` among players in
        `role` with two or more games, this season, else last, else the
        default."""
        for ss in (season, season - 1):
            sm = self.build_groups(ss).get(role)
            if sm and sm.get(kind + "_np", 0) >= GROUP_SHARE_MIN_PLAYERS:
                return sm[kind + "_sum"] / sm[kind + "_np"]
        return SHARE_PRIOR[kind][role]

    def group_rate(self, season, role: str, rate: str) -> float:
        """Population rate of `rate` for players in `role`, this season, else
        last season, else the default."""
        for ss in (season, season - 1):
            sm = self.build_groups(ss).get(role)
            if sm and sm.get(rate + "_d", 0.0) >= GROUP_MIN_DEN[rate]:
                return sm[rate + "_n"] / sm[rate + "_d"]
        return RATE_PRIOR_DEFAULT[role][rate]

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
def _obs(metric: str, b: dict):
    """(y, weight) of one offence's box for a metric, or None."""
    plays, att, cmp_ = num(b.get("plays")), num(b.get("pass_att")), num(b.get("pass_cmp"))
    if metric == "plays":
        return (plays, 1.0) if plays else None
    if metric == "ppp":
        pts = num(b.get("pts"))
        return (pts / plays, plays) if (plays and pts is not None) else None
    if metric in ("cmp", "ypa", "tdr"):
        if not att:
            return None
        v = {"cmp": cmp_, "ypa": num(b.get("pass_yds")), "tdr": num(b.get("pass_td"))}[metric]
        return (v / att, att) if v is not None else None
    if metric == "ypr":
        yds = num(b.get("pass_yds"))
        return (yds / cmp_, cmp_) if (cmp_ and yds is not None) else None
    if metric == "ypc":
        ra, ry = num(b.get("rush_att")), num(b.get("rush_yds"))
        return (ry / ra, ra) if (ra and ry is not None) else None
    return None


def solve_ratings(recs: list, prior: dict = None) -> dict:
    """{"league": {metric: mean}, "<metric>": {"O": {team: x}, "D": {team: x}},
    "games": {team: n}}. Indices average 1.0 over the observations (weighted).
    `prior` = last season's ratings: each team's prior is 1 + PRIOR_RHO x
    (last - 1) instead of 1. YARDS PER CARRY can be ~0 for a team (sacks are
    rushes): the multiplicative solve is run on max(y, 0.3) so an index can
    never go negative. {} on failure / no games."""
    try:
        import numpy as np
        if not recs:
            return {}
        teams = sorted({r["home"] for r in recs} | {r["away"] for r in recs})
        ix = {t: i for i, t in enumerate(teams)}
        T = len(teams)
        n_games = np.zeros(T)
        for r in recs:
            n_games[ix[r["home"]]] += 1
            n_games[ix[r["away"]]] += 1
        out = {"league": {}, "games": {t: int(n_games[i]) for t, i in ix.items()}, "n_games": len(recs)}
        for metric in METRICS:
            offs, defs, ys, ws = [], [], [], []
            for r in recs:
                h, a = r["home"], r["away"]
                for o, d in ((h, a), (a, h)):
                    ob = _obs(metric, r["box"][o])
                    if ob is None or ob[1] <= 0:
                        continue
                    offs.append(ix[o])
                    defs.append(ix[d])
                    ys.append(max(ob[0], 0.3) if metric == "ypc" else ob[0])
                    ws.append(ob[1])
            if not ys:
                continue
            o = np.array(offs, dtype=np.int64)
            d = np.array(defs, dtype=np.int64)
            y = np.array(ys, dtype=float)
            w = np.array(ws, dtype=float)
            lg = float((w * y).sum() / w.sum())
            if lg <= 0:
                continue
            K = TEAM_K[metric]
            wo = np.bincount(o, weights=w, minlength=T)
            wd = np.bincount(d, weights=w, minlength=T)
            po, pd = np.ones(T), np.ones(T)
            if prior:
                src = prior.get(metric) or {}
                rho = PRIOR_RHO.get(metric, 0.4)
                for t, i in ix.items():
                    xo = (src.get("O") or {}).get(t)
                    xd = (src.get("D") or {}).get(t)
                    if isinstance(xo, (int, float)):
                        po[i] = 1.0 + rho * (float(xo) - 1.0)
                    if isinstance(xd, (int, float)):
                        pd[i] = 1.0 + rho * (float(xd) - 1.0)
            O = np.ones(T)
            D = np.ones(T)
            for _ in range(SOLVE_ITERS):
                O = (np.bincount(o, weights=w * y / (lg * D[d]), minlength=T) + K * po) / (wo + K)
                O = O / float((w * O[o]).sum() / w.sum())
                D = (np.bincount(d, weights=w * y / (lg * O[o]), minlength=T) + K * pd) / (wd + K)
                D = D / float((w * D[d]).sum() / w.sum())
            out["league"][metric] = lg
            out[metric] = {"O": {t: float(O[i]) for t, i in ix.items()},
                           "D": {t: float(D[i]) for t, i in ix.items()}}
        return out
    except Exception:  # noqa: BLE001 — Rule 2: no ratings, the factors read 1.0
        return {}


def index_of(rt: dict, metric: str, side: str, team):
    """One team's index (1.0 = league average); None when unrated."""
    try:
        v = ((rt.get(metric) or {}).get(side) or {}).get(team)
        return float(v) if isinstance(v, (int, float)) else None
    except Exception:  # noqa: BLE001
        return None


def expected(rt: dict, metric: str, off, de):
    """Ratings expectation of a metric for offence `off` against defence `de`."""
    o, d = index_of(rt, metric, "O", off), index_of(rt, metric, "D", de)
    lg = (rt.get("league") or {}).get(metric)
    if o is None or d is None or not lg:
        return None
    return lg * o * d


# ── the game script ──────────────────────────────────────────────────────────
def scenario_weights(spread, sigma: float = 16.0) -> dict:
    """P(each script) for a team from its spread (negative = favoured): the
    final margin ~ Normal(-spread, sigma) (nfl/volume.scenario_weights). An
    unknown spread gives a symmetric split rather than a guess."""
    s = num(spread)
    if s is None:
        return {"win_big": 0.22, "win_close": 0.28, "lose_close": 0.28, "lose_big": 0.22}
    mu = -s
    sg = max(5.0, float(sigma or 16.0))
    p_wb = 1.0 - phi((BLOWOUT - mu) / sg)
    p_lb = phi((-BLOWOUT - mu) / sg)
    p_w0 = phi((BLOWOUT - mu) / sg) - phi((0.0 - mu) / sg)
    p_l0 = phi((0.0 - mu) / sg) - phi((-BLOWOUT - mu) / sg)
    w = {"win_big": p_wb, "win_close": p_w0, "lose_close": p_l0, "lose_big": p_lb}
    t = sum(w.values()) or 1.0
    return {k: v / t for k, v in w.items()}


def script_mult(spread, sp: dict, kind: str) -> float:
    """The expected multiplier on a team's pass rate (kind 'pr') or plays
    ('plays') for a spread: the scenario mixture of the fitted multipliers."""
    sp = sp or SCRIPT_DEFAULT
    w = scenario_weights(spread, sp.get("sigma", 16.0))
    m = sp.get(kind) or SCRIPT_DEFAULT[kind]
    return sum(w[s] * float(m.get(s, 1.0)) for s in SCENARIOS)


def scenario_of(margin) -> str:
    m = num(margin)
    if m is None:
        return None
    if m >= BLOWOUT:
        return "win_big"
    if m > 0:
        return "win_close"
    if m > -BLOWOUT:
        return "lose_close"
    return "lose_big"


def fit_scenarios(rows: list, min_rows: int = 300) -> dict:
    """The script multipliers on {spread, margin, pr, plays, pr_mean,
    plays_mean} team-game rows (pr_mean / plays_mean = the team's season
    means): per scenario of the FINAL margin, the mean of the game's pass
    rate over the team's own (nfl/volume.fit_scenarios: relative, so a
    run-first offence stays run-first in every script), the same for plays;
    sigma = the sd of the margin about the spread. SCRIPT_DEFAULT with n when
    thin."""
    try:
        rows = [r for r in rows or [] if r and r.get("margin") is not None and r.get("pr_mean")]
        if len(rows) < min_rows:
            return {**SCRIPT_DEFAULT, "n": len(rows)}
        acc = {s: [0.0, 0.0, 0] for s in SCENARIOS}
        res = []
        for r in rows:
            s = scenario_of(r["margin"])
            a = acc[s]
            a[0] += r["pr"] / r["pr_mean"]
            a[1] += r["plays"] / r["plays_mean"]
            a[2] += 1
            if r.get("spread") is not None:
                res.append(r["margin"] + r["spread"])
        out = {"pr": {}, "plays": {}, "n": len(rows)}
        for s in SCENARIOS:
            a = acc[s]
            out["pr"][s] = (a[0] / a[2]) if a[2] >= 30 else SCRIPT_DEFAULT["pr"][s]
            out["plays"][s] = (a[1] / a[2]) if a[2] >= 30 else SCRIPT_DEFAULT["plays"][s]
        if len(res) >= 100:
            m = sum(res) / len(res)
            out["sigma"] = math.sqrt(sum((x - m) ** 2 for x in res) / (len(res) - 1))
        else:
            out["sigma"] = SCRIPT_DEFAULT["sigma"]
        return out
    except Exception:  # noqa: BLE001
        return {**SCRIPT_DEFAULT, "n": 0}


# ── the share blowout curve ──────────────────────────────────────────────────
def share_mix(kind: str, base_share) -> float:
    """0 for a reserve's share, 1 for a starter's, linear between."""
    b = num(base_share) or 0.0
    lo, hi = ROLE_LO[kind], ROLE_HI[kind]
    if b >= hi:
        return 1.0
    if b <= lo:
        return 0.0
    return (b - lo) / (hi - lo)


def blow_features(spread_team, mix: float, frm: float = BLOW_FROM) -> tuple:
    """(fav x starter, fav x reserve, dog x starter, dog x reserve): points of
    spread beyond `frm` as a favourite / an underdog, split by the role mix.
    Zeros without a spread."""
    s = num(spread_team)
    if s is None:
        return (0.0, 0.0, 0.0, 0.0)
    mix = min(1.0, max(0.0, float(mix or 0.0)))
    fav = max(0.0, -s - frm)
    dog = max(0.0, s - frm)
    return (fav * mix, fav * (1.0 - mix), dog * mix, dog * (1.0 - mix))


def blow_factor(spread_team, mix: float, bp: dict = None) -> float:
    bp = bp or BLOW_DEFAULT
    x = blow_features(spread_team, mix, bp.get("from", BLOW_FROM))
    f = (1.0 + bp.get("fav_starter", 0.0) * x[0] + bp.get("fav_bench", 0.0) * x[1]
         + bp.get("dog_starter", 0.0) * x[2] + bp.get("dog_bench", 0.0) * x[3])
    return max(SHARE_BLOW_CLAMP[0], min(SHARE_BLOW_CLAMP[1], f))


def fit_blowout(rows: list, frm: float = BLOW_FROM, ridge: float = 1.0, iters: int = 8, min_rows: int = 400) -> dict:
    """The four share-blowout slopes on rows {ratio, x, xbar, w}: ratio =
    actual share / base share, x = tonight's blow_features, xbar = the same
    averaged over the base's sample games, w = the expected volume.
    ratio = (1 + b.x) / (1 + b.xbar), Gauss-Newton weighted by w — never the
    linearisation that puts the noisy ratio on both sides (ncaab/stats.py:
    it flipped the bench slopes' sign). Ratios winsorised to [0.2, 2.0] (an
    injury exit is not a blowout); a small ridge keeps an unidentified slope
    at zero. The defaults with n when thin."""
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
            R.append(min(2.0, max(0.2, ratio)))
            W.append(max(0.1, num(r.get("w")) or 1.0))
        if len(R) < min_rows:
            return {**BLOW_DEFAULT, "from": frm, "n": len(R)}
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
        return {**BLOW_DEFAULT, "from": frm, "n": 0}


# ── rate shrinkage by method of moments ──────────────────────────────────────
def rate_k_of(rate_k: dict, nm: str, role: str) -> float:
    """The shrinkage K of a rate for a role (fit_rate_k), or the pooled one."""
    v = (rate_k or {}).get(nm, K_RATE_DEFAULT[nm])
    if isinstance(v, dict):
        v = v.get(role, v.get("all", K_RATE_DEFAULT[nm]))
    return float(v)


def fit_rate_k(state: State, season: int) -> dict:
    """{rate: {role: K, "all": K}}: how much of the role mean a player's own
    rate is shrunk with (in the rate's denominator), by method of moments on
    `season` (falling back to last season): K = phi / tau^2 per role, phi =
    the per-unit dispersion of each game about the player's own rate, tau^2
    = the spread of true rates between players (observed less sampling).
    Clamped to K_RATE_BOUNDS.

    PER ROLE, NEVER POOLED: quarterbacks' yards per carry run from a statue's
    -1 (every sack is a rush) to a scrambler's 7 — a far wider true spread
    than the backs' — so one K pooled over roles (2025: ~109 carries, set by
    the backs) dragged every scrambler toward the quarterback mean and every
    pocket passer up, and the quarterbacks' rushing-yards calibration slope
    read 0.13 (the development window)."""
    out = {nm: {"all": K_RATE_DEFAULT[nm]} for nm in RATES}
    try:
        for nm, (a, b) in RATES.items():
            ks = []
            for ss in (season, season - 1):
                by_role = defaultdict(list)
                for p in state.players.values():
                    gl = p.season_games(ss)
                    if len(gl) < 3:
                        continue
                    den = sum(_nz(g.stat(b)) for g in gl)
                    if den < {"cmp": 60, "ypa": 60, "tdr": 60, "ypc": 25, "ypr": 10}[nm]:
                        continue
                    by_role[role_of(gl)].append((den, sum(_nz(g.stat(a)) for g in gl), gl))
                for role, lst in by_role.items():
                    if len(lst) < 25:
                        continue
                    M = sum(d for d, _, _ in lst)
                    C = sum(c for _, c, _ in lst)
                    rbar = C / M if M else 0.0
                    if rbar <= 0:
                        continue
                    pn = pd_ = 0.0
                    for d, c, gl in lst:
                        r = c / d
                        for g in gl:
                            v = _nz(g.stat(b))
                            if v <= 0:
                                continue
                            pn += (_nz(g.stat(a)) - r * v) ** 2
                            pd_ += v
                    phi_ = pn / pd_ if pd_ > 0 else 0.0              # per-unit variance
                    sw = sum(d * (c / d - rbar) ** 2 for d, c, _ in lst)
                    denom = M - sum(d * d for d, _, _ in lst) / M
                    tau2 = (sw - (len(lst) - 1) * phi_) / denom if denom > 0 else 0.0
                    lo, hi = K_RATE_BOUNDS[nm]
                    k = hi if tau2 <= 0 else phi_ / tau2
                    k = min(hi, max(lo, k))
                    ks.append((len(lst), k))
                    out[nm][role] = k
                if ks:
                    break
            if ks:
                out[nm]["all"] = sum(n * k for n, k in ks) / sum(n for n, _ in ks)
        return out
    except Exception:  # noqa: BLE001
        return out


# ── the variance function, the shape, calibration ───────────────────────────
def fit_variance(rows: list, min_rows: int = 300) -> tuple:
    """(a, b, c, d) in E[(y - mu)^2] = a mu + b mu^2 + c mu^2 / n + d on {mu,
    y, n} rows (n = his current-season games before the game): a mu + b mu^2
    is the game's own noise, c mu^2 / n the projection's error, shrinking as
    his sample grows (ncaab/stats.fit_variance), and d a floor of noise that
    does not shrink with the mean — a pocket passer projected for 5 rushing
    yards still swings from -25 (sacks are rushes) to +20 (development window:
    without d the quarterbacks' rushing calibration could not be fixed). Least
    squares, squared errors winsorised at the 99.5th percentile, terms kept
    non-negative. None when thin."""
    try:
        import numpy as np
        pts = [(float(r["mu"]), float(r["y"]), float(r.get("n") or 6.0)) for r in rows
               if isinstance(r.get("mu"), (int, float)) and isinstance(r.get("y"), (int, float)) and r["mu"] > 0]
        if len(pts) < min_rows:
            return None
        mu = np.array([p[0] for p in pts])
        y = np.array([p[1] for p in pts])
        n = np.maximum(1.0, np.array([p[2] for p in pts]))
        e2 = (y - mu) ** 2
        e2 = np.minimum(e2, np.quantile(e2, 0.995))
        X = np.column_stack([mu, mu * mu, mu * mu / n, np.ones_like(mu)])
        active = [0, 1, 2, 3]
        coef = np.zeros(4)
        for _ in range(4):
            sol = np.linalg.lstsq(X[:, active], e2, rcond=None)[0]
            if (sol >= 0).all() or len(active) == 1:
                coef = np.zeros(4)
                coef[active] = np.maximum(sol, 0.0)
                break
            active = [a for a, s in zip(active, sol) if s >= 0] or [0]
        a, b, c, d = (float(x) for x in coef)
        return (max(a, 0.05), max(b, 0.0), max(c, 0.0), max(d, 0.0))
    except Exception:  # noqa: BLE001
        return None


# The measured shape (ncaab/stats.py fit_shape, the nba/distributions.py
# RATIO_TABLE idea): the percentiles of the standardised residual (y - mu) /
# sd in bands of the projected mean. Yardage is right-skewed for a receiver,
# nearly symmetric for a quarterback, and a quarterback's rushing yards can
# be negative (sacks are rushes) — one family cannot serve all of them, the
# data's own shape can. The model's mean and variance set location and scale.
SHAPE_PCTS = [0.0, 0.5] + [float(x) for x in range(1, 100)] + [99.5, 100.0]
SHAPE_MIN_ROWS = 600
# One band per 500 rows (at most four): a quarterback's rushing shape at a
# 10-yard mean (sacks against scrambles) is nothing like a scrambler's at 60
# (a right tail), and one band over both put the scramblers' median 24% under
# their mean (development window).
SHAPE_ROWS_PER_BAND = 500


def fit_shape(rows: list, min_rows: int = SHAPE_MIN_ROWS, max_bands: int = 4):
    """{"edges": [mu band edges], "bands": [{"n", "z": percentiles at
    SHAPE_PCTS}]} from {mu, var, y} rows, or None when thin. One band per
    SHAPE_ROWS_PER_BAND rows (at most max_bands)."""
    try:
        import numpy as np
        pts = [(float(r["mu"]), (float(r["y"]) - float(r["mu"])) / math.sqrt(float(r["var"])))
               for r in rows if isinstance(r.get("mu"), (int, float)) and isinstance(r.get("var"), (int, float))
               and r["var"] > 0 and isinstance(r.get("y"), (int, float))]
        if len(pts) < min_rows:
            return None
        n_bands = max(1, min(max_bands, len(pts) // SHAPE_ROWS_PER_BAND))
        mu = np.array([p[0] for p in pts])
        z = np.array([p[1] for p in pts])
        edges = [float(x) for x in np.quantile(mu, [i / n_bands for i in range(1, n_bands)])]
        idx = np.searchsorted(np.array(edges), mu, side="right") if edges else np.zeros(len(mu), dtype=int)
        bands = []
        for b in range(n_bands):
            zb = z[idx == b]
            if len(zb) < 250:
                zb = z
            bands.append({"n": int((idx == b).sum()), "z": [float(v) for v in np.percentile(zb, SHAPE_PCTS)]})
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
    b = sum(1 for e in edges if e <= mu)
    bands = shape.get("bands") or []
    return (bands[min(b, len(bands) - 1)] or {}).get("z") if bands else None


_MED_IX = SHAPE_PCTS.index(50.0)


def shape_band_median(zq: list) -> float:
    """The standardised residual's median in a band (where the search for
    the fair line starts)."""
    try:
        return float(zq[_MED_IX])
    except Exception:  # noqa: BLE001
        return 0.0


def fit_calibration(rows: list, prior_k: float = 1.0, prior_sd: float = 0.5, min_rows: int = 200):
    """logit(P_hit) = k x logit(P_side) on {p, y} rows (p = the model's
    settled P(over), y = 1 when the result went over) — the nba/calibration.py
    form, MAP with a N(prior_k, prior_sd) prior, by Newton. Symmetric and
    monotone: the lean and the ranking never move, only how sure the number
    claims to be. (k, n); (prior_k, n) when thin."""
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


# ── recent form (fitted blends) ──────────────────────────────────────────────
# THE RATINGS ARE SLOW AND THE ROLE IS NOT. A team's volume from season-long,
# opponent-adjusted ratings misses what its last few games show — a new
# starting quarterback, an injured receiver corps, a scheme change — and a
# player's recency-weighted share lags a role change. Measured on 2025
# (Oct-Jan, the development window): when the model put a team's completions
# well above its last three games (18.3 against 15.6), the team completed
# 16.8; regressed on both, actual completions = 0.69 x model + 0.30 x the
# last three; for a receiver's catch share, 0.54 x his recency-weighted share
# + 0.28 x his last five, the rest toward the role mean. So each volume and
# each share is blended toward its recent value by a weight FITTED walk-
# forward (least squares on earlier games, clamped to [0, 1]) — the market
# weights' rule: a blend the data does not support fits to 0.
RECENT_N = 3
TEAM_RECENT_Q = ("pass_att", "rush_att", "completions")
TEAM_RECENT_DEFAULT = {q: 0.0 for q in TEAM_RECENT_Q}
# Per share kind AND role (a back's catch share regresses toward the backs'
# mean far more than a receiver's does: the backs books post on are selected
# on a few lucky catches), with the kind's pooled fit ("all") as the fallback.
SHARE_BLEND_DEFAULT = {k: {"all": {"g": 0.0, "l": 0.0}} for k in SHARES}


def share_blend_of(blend: dict, kind: str, role: str) -> dict:
    v = (blend or {}).get(kind) or {}
    if "g" in v or "l" in v:                      # an older, pooled entry
        return v
    return v.get(role) or v.get("all") or {}


# THE PLAYER'S OWN PRODUCTION, FITTED IN. Regressed on the structural
# projection AND the player's own averages (2025, the development window),
# the outcome put nothing on the averages for a back's rushing yards (0.99 x
# the projection) but real weight on them for a receiver's catches (0.32 x
# projection + 0.31 x his recent average + 0.19 x his season average) and a
# quarterback's completions (0.53 / 0.31): what the structure misses there —
# the quarterback's preferences, the route tree, the invisible zero — is in
# his own record. So each COMPONENT's mean is blended toward his recent and
# season averages by weights fitted walk-forward per market and role group
# (model.own_blend, backtest.refit); a combo stays the sum of its blended
# components. The recent window is the last 10 games (this season and last)
# when he has ten, else the last 5 — the same window the L10 baseline reads.
OWN_RECENT_LONG = 10
OWN_RECENT_SHORT = 5
OWN_BLEND_CLAMP = (0.0, 0.7)


def fit_own_blend(rows: list, min_rows: int = 300) -> dict:
    """{"r": w_recent, "s": w_season} in y - mu = w_r (recent - mu) + w_s
    (season - mu), least squares on {y, mu, r, s} rows (mu = the structural
    mean), each clamped to OWN_BLEND_CLAMP and their sum to <= 0.8. {} when
    thin."""
    try:
        import numpy as np
        rows = [r for r in rows or [] if r]
        if len(rows) < min_rows:
            return {}
        y = np.array([r["y"] for r in rows])
        mu = np.array([r["mu"] for r in rows])
        X = np.column_stack([np.array([r["r"] for r in rows]) - mu, np.array([r["s"] for r in rows]) - mu])
        sol = np.linalg.lstsq(X, y - mu, rcond=None)[0]
        wr = float(min(OWN_BLEND_CLAMP[1], max(OWN_BLEND_CLAMP[0], sol[0])))
        ws = float(min(OWN_BLEND_CLAMP[1], max(OWN_BLEND_CLAMP[0], sol[1])))
        if wr + ws > 0.8:
            f = 0.8 / (wr + ws)
            wr, ws = wr * f, ws * f
        return {"r": wr, "s": ws, "n": len(rows)}
    except Exception:  # noqa: BLE001
        return {}


def team_recent(state: State, team, season: int, n: int = RECENT_N):
    """{pass_att, rush_att, completions, plays} per game over the team's last
    n FBS games this season; None with fewer than 2."""
    gl = [t for t in state.team_games.get(team) or [] if t.season == season][-n:]
    if len(gl) < 2:
        return None
    k = float(len(gl))
    return {"pass_att": sum(t.pass_att for t in gl) / k, "rush_att": sum(t.rush_att for t in gl) / k,
            "completions": sum(t.pass_cmp for t in gl) / k, "plays": sum(t.plays for t in gl) / k}


def fit_team_recent(rows: list, min_rows: int = 300) -> dict:
    """{q: beta} in actual - model = beta x (recent - model), per team volume
    q, on team-game rows {q_a, q_m, q_r} logged before each game. {} when thin."""
    try:
        rows = [r for r in rows or [] if r]
        if len(rows) < min_rows:
            return {}
        out = {"n": len(rows)}
        for q in TEAM_RECENT_Q:
            nn = dd = 0.0
            for r in rows:
                a, m, rr = r.get(q + "_a"), r.get(q + "_m"), r.get(q + "_r")
                if a is None or m is None or rr is None:
                    continue
                nn += (a - m) * (rr - m)
                dd += (rr - m) ** 2
            out[q] = max(0.0, min(1.0, nn / dd)) if dd > 0 else 0.0
        return out
    except Exception:  # noqa: BLE001
        return {}


def fit_share_blend(rows: list, min_rows: int = 400) -> dict:
    """{"g": gamma, "l": lambda} in actual - base = gamma x (recent - base) +
    lambda x (role mean - base), weighted by the expected volume, on rows
    {a, b, r, gm, w} of one share kind. Each clamped to [0, 1]. {} when thin."""
    try:
        import numpy as np
        rows = [r for r in rows or [] if r and r.get("r") is not None]
        if len(rows) < min_rows:
            return {}
        a = np.array([r["a"] for r in rows])
        b = np.array([r["b"] for r in rows])
        X = np.column_stack([np.array([r["r"] for r in rows]) - b, np.array([r["gm"] for r in rows]) - b])
        w = np.maximum(1e-3, np.array([r.get("w") or 1.0 for r in rows]))
        y = a - b
        sw = np.sqrt(w)
        sol = np.linalg.lstsq(X * sw[:, None], y * sw, rcond=None)[0]
        g, lam = float(min(1.0, max(0.0, sol[0]))), float(min(1.0, max(0.0, sol[1])))
        return {"g": g, "l": lam, "n": len(rows)}
    except Exception:  # noqa: BLE001
        return {}


# ── the market term ──────────────────────────────────────────────────────────
def fit_market(rows: list, min_rows: int = 300) -> dict:
    """Walk-forward market weights on team-game rows recorded BEFORE each
    game (the ratings of the night before): w_pace in plays = w x (the plays
    the total implies) + (1 - w) x the ratings' plays, against actual plays;
    w_score in team points = w x (the implied team total) + (1 - w) x the
    ratings' points; then each efficiency's elasticity e in actual / expected
    = 1 + e x (points ratio - 1). Weights clamped to [0, 1], elasticities to
    [0, 1.5]: a market that adds nothing fits to 0 and the term switches
    itself off. {} when too few rows."""
    try:
        rows = [r for r in rows or [] if r]
        if len(rows) < min_rows:
            return {}
        num_p = sum((r["plays"] - r["plays_r"]) * (r["plays_m"] - r["plays_r"]) for r in rows)
        den_p = sum((r["plays_m"] - r["plays_r"]) ** 2 for r in rows)
        w_p = max(0.0, min(1.0, num_p / den_p)) if den_p > 0 else 0.0
        num_s = sum((r["pts"] - r["pts_r"]) * (r["pts_i"] - r["pts_r"]) for r in rows)
        den_s = sum((r["pts_i"] - r["pts_r"]) ** 2 for r in rows)
        w_s = max(0.0, min(1.0, num_s / den_s)) if den_s > 0 else 0.0
        el = {}
        for s in MKT_STATS:
            nn = dd = 0.0
            for r in rows:
                act, exp_, wt = r.get(s), r.get(s + "_x"), r.get(s + "_w") or 0.0
                if act is None or not exp_ or wt <= 0:
                    continue
                ratio = (w_s * r["pts_i"] + (1.0 - w_s) * r["pts_r"]) / r["pts_r"] if r["pts_r"] > 0 else 1.0
                x = ratio - 1.0
                nn += wt * x * (act / exp_ - 1.0)
                dd += wt * x * x
            el[s] = max(0.0, min(1.5, nn / dd)) if dd > 0 else 0.0
        return {"w_pace": w_p, "w_score": w_s, "elastic": el, "n_rows": len(rows)}
    except Exception:  # noqa: BLE001
        return {}


# ── a team's volume going into a game ────────────────────────────────────────
def team_base(state: State, team, season: int, sp: dict) -> dict:
    """The team's DE-SCRIPTED pass rate and its plays, from its own FBS games
    before the game (this season, last season at RHO_TEAM, recency HL_TEAM):
    each game's pass rate over the script its own spread predicted, shrunk
    toward the league with K_TEAM games; plays likewise over the plays
    multiplier. {} with no games at all."""
    try:
        cur = [t for t in state.team_games.get(team) or [] if t.season == season]
        prev = [t for t in state.team_games.get(team) or [] if t.season == season - 1]
        gl = cur[::-1] + prev[::-1]
        if not gl:
            return {}
        lg_pr = league_pass_rate(state, season)
        n_pr = d_pr = n_pl = d_pl = 0.0
        smean_pr = smean_pl = 0.0
        for age, t in enumerate(gl):
            w = decay(age, HL_TEAM) * (1.0 if t.season == season else RHO_TEAM)
            m_pr, m_pl = script_mult(t.spread, sp, "pr"), script_mult(t.spread, sp, "plays")
            pr = t.pass_rate
            if pr is None:
                continue
            n_pr += w * pr / m_pr
            n_pl += w * t.plays / m_pl
            smean_pr += w * m_pr
            smean_pl += w * m_pl
            d_pr += w
        if d_pr <= 0:
            return {}
        base_pr = (n_pr + K_TEAM * lg_pr) / (d_pr + K_TEAM)
        plays = n_pl / d_pr
        return {"pr": base_pr, "plays": plays, "n": len(cur), "n_prev": len(prev),
                "script_mean_pr": smean_pr / d_pr, "script_mean_plays": smean_pl / d_pr}
    except Exception:  # noqa: BLE001
        return {}


_LG_PR = {}


def league_pass_rate(state: State, season: int) -> float:
    key = (id(state), season, len(state.games_by_season.get(season) or []))
    v = _LG_PR.get(key)
    if v is not None:
        return v
    att = plays = 0.0
    for ss in (season, season - 1):
        for r in state.games_by_season.get(ss) or []:
            for b in r["box"].values():
                att += _nz(b.get("pass_att"))
                plays += _nz(b.get("plays"))
        if plays > 5000:
            break
    v = att / plays if plays > 0 else 0.47
    if len(_LG_PR) > 2000:
        _LG_PR.clear()
    _LG_PR[key] = v
    return v


def game_expectation(state: State, rt: dict, team, opp, season: int, spread_team, total, params: dict) -> dict:
    """Tonight's team volume and the market's view of its scoring:
    {plays, pass_rate, pass_att, rush_att, cmp_rate, completions, pts_model,
    pts_implied, pts_blend, mkt_ratio, ...}. Every factor names its parts.
    {} when the team has no games."""
    out = {}
    try:
        sp = params.get("script") or SCRIPT_DEFAULT
        mk = params.get("market") or {}
        tb = team_base(state, team, season, sp)
        if not tb:
            return {}
        # ── plays: opponent-adjusted tempo, the market total, the script ─────
        plays_r = expected(rt, "plays", team, opp) if opp else None
        plays_ratings = plays_r if plays_r else tb["plays"] * tb["script_mean_plays"]
        ppp_t = expected(rt, "ppp", team, opp) if opp else None
        ppp_o = expected(rt, "ppp", opp, team) if opp else None
        plays_o = expected(rt, "plays", opp, team) if opp else None
        tot, s_t = num(total), num(spread_team)
        plays_m = None
        if tot and ppp_t and ppp_o and plays_r and plays_o:
            model_total = plays_r * ppp_t + plays_o * ppp_o
            if model_total > 0:
                plays_m = plays_r * tot / model_total
        w_p = float(mk.get("w_pace") or 0.0)
        plays0 = (w_p * plays_m + (1.0 - w_p) * plays_ratings) if plays_m else plays_ratings
        m_pl = script_mult(s_t, sp, "plays") / (tb["script_mean_plays"] or 1.0)
        own_mean = tb["plays"] * tb["script_mean_plays"]
        plays = plays0 * m_pl
        plays = max(PLAYS_CLAMP[0] * own_mean, min(PLAYS_CLAMP[1] * own_mean, plays))
        # ── pass rate: the de-scripted base, re-scripted with tonight's spread
        m_pr = script_mult(s_t, sp, "pr")
        f_pr = max(PR_CLAMP[0], min(PR_CLAMP[1], m_pr))
        pr = max(PR_BOUNDS[0], min(PR_BOUNDS[1], tb["pr"] * f_pr))
        pass_att, rush_att = plays * pr, plays * (1.0 - pr)
        # ── completions for the receivers ───────────────────────────────────
        cmp_r = expected(rt, "cmp", team, opp) if opp else None
        cmp_rate = cmp_r if cmp_r else (rt.get("league") or {}).get("cmp", 0.6)
        # ── recent form: each volume blended toward its last three games ────
        model_v = {"pass_att": pass_att, "rush_att": rush_att, "completions": pass_att * cmp_rate}
        rec3 = team_recent(state, team, season)
        tr = params.get("team_recent") or TEAM_RECENT_DEFAULT
        final_v = dict(model_v)
        if rec3:
            for q in TEAM_RECENT_Q:
                final_v[q] = model_v[q] + float(tr.get(q) or 0.0) * (rec3[q] - model_v[q])
        pass_att, rush_att = final_v["pass_att"], final_v["rush_att"]
        # ── the market's view of the team's scoring ─────────────────────────
        pts_model = (plays_r * ppp_t) if (plays_r and ppp_t) else None
        pts_implied = (tot / 2.0 - s_t / 2.0) if (tot is not None and s_t is not None) else None
        w_s = float(mk.get("w_score") or 0.0)
        pts_blend = None
        mkt_ratio = 1.0
        if pts_model and pts_implied is not None and pts_model > 0:
            pts_blend = w_s * pts_implied + (1.0 - w_s) * pts_model
            mkt_ratio = pts_blend / pts_model
        f_mkt = {}
        el = mk.get("elastic") or {}
        for s in MKT_STATS:
            e = float(el.get(s) or 0.0)
            f_mkt[s] = max(MARKET_CLAMP[0], min(MARKET_CLAMP[1], 1.0 + e * (mkt_ratio - 1.0)))
        out = {"plays": plays, "plays_ratings": plays_ratings, "plays_market": plays_m, "plays_own": own_mean,
               "plays_script": m_pl, "pass_rate": pr, "pass_rate_base": tb["pr"], "pass_rate_script": f_pr,
               "pass_att": pass_att, "rush_att": rush_att, "cmp_rate": cmp_rate,
               "completions": final_v["completions"], "volume_model": model_v, "volume_recent": rec3,
               "volume_blend": {q: float(tr.get(q) or 0.0) for q in TEAM_RECENT_Q},
               "pts_model": pts_model, "pts_implied": pts_implied,
               "pts_blend": pts_blend, "mkt_ratio": mkt_ratio, "f_mkt": f_mkt, "team_games": tb["n"],
               "ppp_team": ppp_t, "ppp_opp": ppp_o, "plays_opp": plays_o}
        return out
    except Exception:  # noqa: BLE001
        return out


def market_row(state: State, rt: dict, rec: dict, params: dict):
    """What one game's two sides looked like BEFORE kick-off beside what
    happened — the rows fit_market learns from (recorded by the backtest when
    the game is priced, so the ratings are the night before's). [] without a
    line or ratings."""
    out = []
    try:
        tot, sh = rec.get("total"), rec.get("spread_home")
        if tot is None or sh is None or not rt:
            return out
        h, a = rec["home"], rec["away"]
        for tid, opp, sp_t in ((h, a, sh), (a, h, -sh)):
            b = rec["box"][tid]
            plays_r, plays_o = expected(rt, "plays", tid, opp), expected(rt, "plays", opp, tid)
            ppp_t, ppp_o = expected(rt, "ppp", tid, opp), expected(rt, "ppp", opp, tid)
            if not (plays_r and plays_o and ppp_t and ppp_o):
                continue
            model_total = plays_r * ppp_t + plays_o * ppp_o
            row = {"plays": _nz(b.get("plays")), "plays_r": plays_r, "plays_m": plays_r * tot / model_total,
                   "pts": _nz(b.get("pts")), "pts_r": plays_r * ppp_t, "pts_i": tot / 2.0 - sp_t / 2.0}
            for s in MKT_STATS:
                ob = _obs(s, b)
                ex = expected(rt, s, tid, opp)
                if ob is not None and ex:
                    row[s], row[s + "_x"], row[s + "_w"] = ob[0], ex, ob[1]
            out.append(row)
        return out
    except Exception:  # noqa: BLE001
        return out


# ── one player's sample ──────────────────────────────────────────────────────
def _rt_for(state: State, season: int, g_season: int, rt_cur: dict) -> dict:
    if g_season == season:
        return rt_cur
    return state.final_ratings.get(g_season) or {}


def sample_stats(p: PlayerHist, season: int, state: State, rt: dict, params: dict) -> dict:
    """Everything about a player's own sample that the projection needs,
    before the game in front of him: his role, his three volume shares
    (recency-weighted, last season and another team's games discounted,
    shrunk to a fringe prior), the blowout features of the games behind each
    share, his five efficiency rates (shrunk on the EFFECTIVE count toward
    players in his role, last season at RHO_RATE) and the mean opponent index
    behind each rate. {} with no current-season games."""
    try:
        cur = p.season_games(season)
        n = len(cur)
        if n == 0:
            return {}
        prev = p.season_games(season - 1)
        team = cur[-1].team
        hist = cur[::-1] + prev[::-1]                   # newest first
        role = role_of(cur if n >= 2 or not prev else prev)
        bp_all = params.get("blowout") or {}
        rate_k = params.get("rate_k") or K_RATE_DEFAULT
        transfer = bool(prev) and prev[-1].team != team

        shares, share_parts, mixes, xbars, fbars = {}, {}, {}, {}, {}
        raw_base, recent_sh, group_sh = {}, {}, {}
        blend = params.get("share_blend") or SHARE_BLEND_DEFAULT
        for kind in SHARES:
            num_ = den = 0.0
            for age, g in enumerate(hist):
                sh = g.share(kind)
                if sh is None:
                    continue
                w = decay(age, HL_SHARE)
                if g.season != season:
                    w *= RHO_SHARE * (1.0 if g.team == team else LAMBDA_TEAM_SHARE)
                num_ += w * sh
                den += w
            prior = state.group_share(season, role, kind)
            base0 = (num_ + K_SHARE * prior) / (den + K_SHARE)
            rv = [x for x in (g.share(kind) for g in cur[-RECENT_N:]) if x is not None]
            r3 = (sum(rv) / len(rv)) if len(rv) >= 2 else None
            bl = share_blend_of(blend, kind, role)
            base = base0 + float(bl.get("l") or 0.0) * (prior - base0)
            if r3 is not None:
                base += float(bl.get("g") or 0.0) * (r3 - base0)
            base = max(0.0, base)
            raw_base[kind], recent_sh[kind], group_sh[kind] = base0, r3, prior
            shares[kind] = base
            share_parts[kind] = {"own": round(num_ / den, 4) if den else None, "games_weight": round(den, 2),
                                 "prior": round(prior, 4), "recent": None if r3 is None else round(r3, 4),
                                 "before_blend": round(base0, 4)}
            mix = share_mix(kind, base)
            bp = bp_all.get(kind) or BLOW_DEFAULT
            xb = [0.0, 0.0, 0.0, 0.0]
            fb = 0.0
            sw = 0.0
            for age, g in enumerate(cur[::-1]):
                w = decay(age, HL_SHARE)
                x = blow_features(g.spread, mix, bp.get("from", BLOW_FROM))
                for i in range(4):
                    xb[i] += w * x[i]
                fb += w * blow_factor(g.spread, mix, bp)
                sw += w
            mixes[kind] = mix
            xbars[kind] = [v / sw for v in xb] if sw else xb
            fbars[kind] = fb / sw if sw else 1.0

        rates, rate_parts, opp_sample = {}, {}, {}
        for nm, (a, b) in RATES.items():
            sw_n = sw_d = sw2 = 0.0
            acc_i = tot_i = 0.0
            for age, g in enumerate(hist):
                d = _nz(g.stat(b))
                if d <= 0:
                    continue
                w = decay(age, HL_RATE) * (1.0 if g.season == season else RHO_RATE)
                sw_n += w * _nz(g.stat(a))
                sw_d += w * d
                sw2 += w * w * d
                v = index_of(_rt_for(state, season, g.season, rt), nm, "D", g.opp)
                if v is not None:
                    acc_i += w * d * v
                    tot_i += w * d
            prior = state.group_rate(season, role, nm)
            k = rate_k_of(rate_k, nm, role)
            if sw_d > 0:
                obs = sw_n / sw_d
                n_eff = (sw_d * sw_d) / sw2 if sw2 > 0 else 0.0
                rate = (obs * n_eff + prior * k) / (n_eff + k)
            else:
                obs, n_eff, rate = None, 0.0, prior
            rates[nm] = rate
            rate_parts[nm] = {"own": None if obs is None else round(obs, 4), "n_eff": round(n_eff, 1),
                              "prior": round(prior, 4), "k": round(k, 1)}
            opp_sample[nm] = (acc_i / tot_i) if tot_i > 0 else None

        per_game = {s: sum(_nz(g.stat(s)) for g in cur) / n for s in PSTATS}
        allg = prev + cur
        win = allg[-OWN_RECENT_LONG:] if len(allg) >= OWN_RECENT_LONG else allg[-OWN_RECENT_SHORT:]
        recent_avg = {s: sum(_nz(g.stat(s)) for g in win) / len(win) for s in PSTATS}
        return {"n": n, "n_prev": len(prev), "role": role, "team": team, "transfer": transfer,
                "per_game": per_game, "recent_avg": recent_avg, "recent_n": len(win),
                "shares": shares, "share_parts": share_parts, "share_raw": raw_base, "share_recent": recent_sh,
                "share_group": group_sh, "mix": mixes, "xbar": xbars, "fbar": fbars,
                "rates": rates, "rate_parts": rate_parts, "opp_sample": opp_sample,
                "last_date": cur[-1].date}
    except Exception:  # noqa: BLE001 — Rule 2
        return {}


def own_spread(p: PlayerHist, season: int, stats: tuple, n: int = SIGMA_N):
    """(mean, variance, games) of the per-game SUM of `stats` over his newest
    n games (this season, then last) — a combo's spread from his own sums, so
    the real correlation between the parts is carried (nba/usage.py). None
    when fewer than 3 games."""
    gl = (p.season_games(season - 1) + p.season_games(season))[-n:]
    if len(gl) < 3:
        return None
    vals = [sum(_nz(g.stat(s)) for s in stats) for g in gl]
    m = sum(vals) / len(vals)
    v = sum((x - m) ** 2 for x in vals) / (len(vals) - 1)
    return m, v, len(vals)
