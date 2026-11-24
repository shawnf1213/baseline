"""
What the NHL model needs, computed WALK-FORWARD from stored games.

ONE STATE, TWO USERS. `State` replays finished games in date order and keeps
running accumulators; every reader answers "what was known before the next
game". Production builds it from the whole store (`state()`, cached) and the
backtest builds it date by date, reading features before each slate and
adding the slate afterwards — so the number a member would see and the
number the backtest scored come from the same code (nhl/backtest.py checks
this on a sample of held-out rows).

WHAT IS ACCUMULATED, AND WHY EACH IS SHAPED THE WAY IT IS

  Time on ice     an exponentially weighted mean over the player's games
                  (half-life in GAMES, not days — the off-season is not a
                  reason to forget a player, and a line promotion shows up
                  within a handful of games). Shrunk toward the position's
                  mean TOI only for a player with almost no games.

  Per-60 rates    exponentially weighted SUMS of counts and minutes
                  (sum w*count / sum w*toi), so a rate is per minute played
                  and the effective sample is the weighted minutes. The
                  model shrinks it by that sample toward a league rate:
                  all F or D, or — the ROLE BANDS below — players who held
                  the same ice-time role going into their games, which the
                  backtest chooses per market. Shooting % is the same
                  machinery on goals / shots.

  Opponent        each team's "allowed" totals per game — what its OPPONENTS
                  produced against it: shots on goal, goals, assists, hits
                  made on it, shots of its that were blocked — weighted by
                  recency in team games. The model turns them into a factor
                  against the league per-team-game average, regressed by the
                  number of games behind them.

  Venue           THE HOME-RINK SCORER BIAS. Hits and blocked shots are
                  credited by the home team's off-ice crew, and crews differ
                  a lot. For each arena: total hits (both teams) per game
                  there, over the same team's away games — the team is in
                  both samples, so its own style cancels and what is left is
                  the crew. Log-ratio shrunk by the harmonic game count,
                  then centred so the arenas average 1. A player's hits and
                  blocks are accumulated DIVIDED by the arena factor of the
                  night (venue-neutral), so the model can multiply tonight's
                  arena back in without counting his home crew twice.
                  Whether the model uses it is decided out of sample in the
                  backtest; the accumulators are always kept.

  Home ice        league skater rates at home over away, per stat; and home
                  goalies' shots against over away goalies'.

  Goalies         each appearance (starts flagged); save % as weighted
                  saves / shots against; the team's own goalie shots
                  against per game and its shots ON goalies per game
                  (shots-for without empty-net shots — what a goalie can
                  face). Team SOG includes empty-net shots; a goalie's
                  shotsAgainst does not (client.py), so goalie volume is
                  built on goalie shots against throughout.

Rule 2: the readers never raise; an unknown player returns None.
"""
from __future__ import annotations

import logging
import math
import threading
import time

log = logging.getLogger("baseline.nhl.stats")

RATE_STATS = ("sog", "goals", "assists", "hits", "blocks")
VENUE_STATS = ("hits", "blocks")
SKATER_COLS = ("toi", "sog", "goals", "assists", "points", "hits", "blocks")

# per-player rate sum slots: [toi, sog, goals, assists, hits, blocks, hits_n, blocks_n]
_R_TOI, _R_SOG, _R_G, _R_A, _R_H, _R_B, _R_HN, _R_BN = range(8)
_R_IDX = {"sog": _R_SOG, "goals": _R_G, "assists": _R_A, "hits": _R_H, "blocks": _R_B}
# team slots: [w, ag_sog, ag_goals, ag_assists, ag_hits, ag_blocks, ag_hits_n, ag_blocks_n, for_gsa, ag_gsa]
_T_W, _T_SOG, _T_G, _T_A, _T_H, _T_B, _T_HN, _T_BN, _T_FGSA, _T_AGSA = range(10)
_T_IDX = {"sog": _T_SOG, "goals": _T_G, "assists": _T_A, "hits": _T_H, "blocks": _T_B}

VENUE_K = 20.0          # shrinkage of an arena's log-ratio, in (harmonic) games
PTS_N = 30              # games behind a player's own points spread (the COMBO rule)
PULLED_TOI = 50.0       # a start with less ice time than this was cut short (pulled / hurt)

# ROLE BANDS — "players like him" as a shrinkage target. One F (or D) mean is
# too coarse a prior: a first-liner's assists per 60 run about double a
# fourth-liner's, so shrinking both toward the same mean drags stars down and
# depth players up (2025-26: points 8 % under for the 80-95th percentile of
# producers, 14 % over for the bottom 40 %). A player's role is his recent
# ice time (an EW mean, ROLE_HL games, read BEFORE each game); the league
# pools every game's production by the role its player held going in.
ROLE_HL = 10
ROLE_EDGES = {"F": (12.0, 14.0, 16.0, 18.0, 20.0, 22.0), "D": (16.0, 18.0, 20.0, 22.0, 24.0, 26.0)}
ROLE_MIN_GAMES = 3      # games before a player's role is read at all
ROLE_MIN_TOI = 3000.0   # minutes a band needs before its rate replaces the position's

# League priors used only until the store has games (opening night of a
# fresh store): 2025-26 per-team-game levels and F/D per-minute rates.
PRIOR_TG = {"sog": 28.5, "goals": 3.05, "assists": 5.2, "hits": 22.0, "blocks": 14.0, "gsa": 28.0}
PRIOR_POS = {"F": {"toi": 15.5, "sog": 0.125, "goals": 0.0135, "assists": 0.019, "hits": 0.055, "blocks": 0.022},
             "D": {"toi": 20.5, "sog": 0.075, "goals": 0.0035, "assists": 0.0145, "hits": 0.050, "blocks": 0.068}}
PRIOR_SV = 0.900


def decay(h) -> float:
    """Per-game decay for a half-life of h games; None / 0 = no decay."""
    if not h:
        return 1.0
    return 0.5 ** (1.0 / float(h))


def role_band(pos: str, role_toi) -> int:
    """0..5: the ice-time band a player's recent TOI puts him in."""
    edges = ROLE_EDGES.get(pos) or ROLE_EDGES["F"]
    b = 0
    for e in edges:
        if role_toi is not None and role_toi >= e:
            b += 1
    return b


class Grid:
    """Which half-lives a State tracks. Production: the chosen value of each
    (model.PARAMS); the backtest: the whole tuning grid. `season` holds the
    season-boundary discounts (see State._add_skater): rate accumulators are
    kept for every (discount, half-life) pair, flat index s * len(rate) + h."""

    def __init__(self, toi=(6,), rate=(40,), team=(40,), sv=(None,), season=(1.0,)):
        self.toi = tuple(toi)
        self.rate = tuple(rate)
        self.team = tuple(team)
        self.sv = tuple(sv)
        self.season = tuple(season)


class _Skater:
    __slots__ = ("pid", "pos", "log", "team", "team_gno", "toi_ew", "rate", "season", "role", "last_season")

    def __init__(self, pid, grid: Grid):
        self.pid = pid
        self.pos = "F"
        self.log = []                                    # oldest first, dicts
        self.team = None
        self.team_gno = 0                                # his last team's game number at his last game
        self.toi_ew = [[0.0, 0.0] for _ in grid.toi]     # [sum w*toi, sum w]
        # one 8-slot rate accumulator per (season discount, half-life)
        self.rate = [[0.0] * 8 for _ in range(len(grid.season) * len(grid.rate))]
        self.season = {}                                 # season -> {stat: sum, "n": games}
        self.role = [0.0, 0.0]                           # EW TOI at ROLE_HL: [sum w*toi, sum w]
        self.last_season = None

    def role_toi(self):
        return (self.role[0] / self.role[1]) if self.role[1] > 0 else None


class _Goalie:
    __slots__ = ("pid", "log", "team", "team_gno", "start_gno", "sv", "season", "starts")

    def __init__(self, pid, grid: Grid):
        self.pid = pid
        self.log = []
        self.team = None
        self.team_gno = 0
        self.start_gno = None
        self.sv = [[0.0, 0.0] for _ in grid.sv]          # [sum w*sa, sum w*saves]
        self.season = {}
        self.starts = 0


class _Team:
    __slots__ = ("abbrev", "gno", "ew", "venue")

    def __init__(self, abbrev, grid: Grid):
        self.abbrev = abbrev
        self.gno = 0
        self.ew = [[0.0] * 10 for _ in grid.team]
        self.venue = [0.0] * 6                           # home n, hits, blocks; away n, hits, blocks


class State:
    """Walk-forward accumulators over finished games (see the module docstring)."""

    def __init__(self, grid: Grid = None):
        self.grid = grid or Grid()
        self._dt = [decay(h) for h in self.grid.toi]
        self._dr = [decay(h) for h in self.grid.rate]
        self._dteam = [decay(h) for h in self.grid.team]
        self._dsv = [decay(h) for h in self.grid.sv]
        self.skaters = {}
        self.goalies = {}
        self.teams = {}
        self.games = 0
        self.last_date = None
        self.version = 0
        self._venue_cache = (-1, {})
        # league: position sums, team-game sums, home/away skater sums, goalie sums
        self.pos = {"F": dict.fromkeys(("n", "toi") + RATE_STATS, 0.0),
                    "D": dict.fromkeys(("n", "toi") + RATE_STATS, 0.0)}
        self.tg = dict.fromkeys(("n", "sog", "goals", "assists", "hits", "blocks", "hits_n", "blocks_n", "gsa"), 0.0)
        self.ha = {"home": dict.fromkeys(("toi",) + RATE_STATS, 0.0),
                   "away": dict.fromkeys(("toi",) + RATE_STATS, 0.0)}
        self.gk = dict.fromkeys(("starts", "sa", "saves", "pulled", "home_gsa", "home_n", "away_gsa", "away_n"), 0.0)
        self.role = {pos: [dict.fromkeys(("toi",) + RATE_STATS, 0.0) for _ in range(len(ROLE_EDGES[pos]) + 1)]
                     for pos in ("F", "D")}
        self._drole = decay(ROLE_HL)

    # ── updates ──────────────────────────────────────────────────────────────
    def _team(self, abbrev) -> _Team:
        t = self.teams.get(abbrev)
        if t is None:
            t = self.teams[abbrev] = _Team(abbrev, self.grid)
        return t

    def add_game(self, game: dict, skaters: list, goalies: list) -> None:
        """Add one finished game (a nhl_games row and its appearance rows)."""
        home, away = game.get("home"), game.get("away")
        if not home or not away:
            return
        neutral = bool(game.get("neutral_site"))
        vf = {} if neutral else (self.venue_factors().get(home) or {})
        v_h, v_b = float(vf.get("hits", 1.0)), float(vf.get("blocks", 1.0))
        th, ta = self._team(home), self._team(away)
        tot = {home: dict.fromkeys(RATE_STATS, 0.0), away: dict.fromkeys(RATE_STATS, 0.0)}
        gsa = {home: 0.0, away: 0.0}
        for r in skaters:
            t = r.get("team")
            if t not in tot:
                continue
            for s in RATE_STATS:
                tot[t][s] += float(r.get(s) or 0)
            self._add_skater(r, v_h, v_b, self.teams[t].gno + 1)
        for r in goalies:
            t = r.get("team")
            if t not in gsa:
                continue
            gsa[t] += float(r.get("shots_against") or 0)
            self._add_goalie(r, self.teams[t].gno + 1)
        for t, o in ((home, away), (away, home)):
            T = self.teams[t]
            ag = tot[o]
            vec = (1.0, ag["sog"], ag["goals"], ag["assists"], ag["hits"], ag["blocks"],
                   ag["hits"] / v_h, ag["blocks"] / v_b, gsa[o], gsa[t])
            for i, d in enumerate(self._dteam):
                acc = T.ew[i]
                for j, x in enumerate(vec):
                    acc[j] = acc[j] * d + x
            T.gno += 1
        if not neutral:
            hits_tot = tot[home]["hits"] + tot[away]["hits"]
            blocks_tot = tot[home]["blocks"] + tot[away]["blocks"]
            th.venue[0] += 1
            th.venue[1] += hits_tot
            th.venue[2] += blocks_tot
            ta.venue[3] += 1
            ta.venue[4] += hits_tot
            ta.venue[5] += blocks_tot
        for t in (home, away):
            self.tg["n"] += 1
            for s in RATE_STATS:
                self.tg[s] += tot[t][s]
            self.tg["hits_n"] += tot[t]["hits"] / v_h
            self.tg["blocks_n"] += tot[t]["blocks"] / v_b
            self.tg["gsa"] += gsa[t]
        self.gk["home_gsa"] += gsa[home]
        self.gk["home_n"] += 1
        self.gk["away_gsa"] += gsa[away]
        self.gk["away_n"] += 1
        self.games += 1
        self.last_date = game.get("date") or self.last_date
        self.version += 1

    def _add_skater(self, r: dict, v_h: float, v_b: float, gno: int) -> None:
        pid = r.get("player_id")
        if pid is None:
            return
        p = self.skaters.get(pid)
        if p is None:
            p = self.skaters[pid] = _Skater(pid, self.grid)
        toi = float(r.get("toi") or 0.0)
        vals = {s: float(r.get(s) or 0) for s in SKATER_COLS if s != "toi"}
        grp = r.get("pos_group") or "F"
        grp = grp if grp in ("F", "D") else "F"
        # the league's role pools, by the role he held GOING IN to this game
        if len(p.log) >= ROLE_MIN_GAMES:
            band = self.role[grp][role_band(grp, p.role_toi())]
            band["toi"] += toi
            for s in RATE_STATS:
                band[s] += vals[s]
        p.role[0] = p.role[0] * self._drole + toi
        p.role[1] = p.role[1] * self._drole + 1.0
        p.log.append({"date": r.get("date"), "season": r.get("season"), "game_id": r.get("game_id"),
                      "team": r.get("team"), "opponent": r.get("opponent"), "home": r.get("home"),
                      "toi": toi, **vals})
        for i, d in enumerate(self._dt):
            a = p.toi_ew[i]
            a[0] = a[0] * d + toi
            a[1] = a[1] * d + 1.0
        x = (toi, vals["sog"], vals["goals"], vals["assists"], vals["hits"], vals["blocks"],
             vals["hits"] / v_h, vals["blocks"] / v_b)
        # THE SEASON BOUNDARY. Half-lives count games, so without this last
        # season's 82 games would sit at full weight beside this season's
        # first 15 — and an off-season role change (a new line, a new team,
        # PP1) would take months to show. At a player's first game of a new
        # season every rate sum is multiplied by the discount (the NBA
        # early-season prior, nba/usage.py, in hockey form).
        season = r.get("season")
        nh = len(self._dr)
        if p.last_season is not None and season is not None and season != p.last_season:
            for s, lam in enumerate(self.grid.season):
                if lam == 1.0:
                    continue
                for h in range(nh):
                    a = p.rate[s * nh + h]
                    for j in range(8):
                        a[j] *= lam
        p.last_season = season if season is not None else p.last_season
        for i, a in enumerate(p.rate):
            d = self._dr[i % nh]
            for j in range(8):
                a[j] = a[j] * d + x[j]
        ss = p.season.setdefault(r.get("season"), dict.fromkeys(("n",) + SKATER_COLS, 0.0))
        ss["n"] += 1
        ss["toi"] += toi
        for s, v in vals.items():
            ss[s] += v
        p.pos = grp
        p.team, p.team_gno = r.get("team"), gno
        lp = self.pos[p.pos]
        lp["n"] += 1
        lp["toi"] += toi
        for s in RATE_STATS:
            lp[s] += vals[s]
        side = self.ha["home" if int(r.get("home") or 0) == 1 else "away"]
        side["toi"] += toi
        for s in RATE_STATS:
            side[s] += vals[s]

    def _add_goalie(self, r: dict, gno: int) -> None:
        pid = r.get("player_id")
        if pid is None:
            return
        g = self.goalies.get(pid)
        if g is None:
            g = self.goalies[pid] = _Goalie(pid, self.grid)
        sa = float(r.get("shots_against") or 0)
        sv = float(r.get("saves") or 0)
        toi = float(r.get("toi") or 0.0)
        starter = 1 if r.get("starter") else 0
        g.log.append({"date": r.get("date"), "season": r.get("season"), "game_id": r.get("game_id"),
                      "team": r.get("team"), "opponent": r.get("opponent"), "home": r.get("home"),
                      "toi": toi, "starter": starter, "shots_against": sa, "saves": sv,
                      "goals_against": float(r.get("goals_against") or 0)})
        for i, d in enumerate(self._dsv):
            a = g.sv[i]
            a[0] = a[0] * d + sa
            a[1] = a[1] * d + sv
        ss = g.season.setdefault(r.get("season"), {"n": 0.0, "saves": 0.0})
        ss["n"] += 1
        ss["saves"] += sv
        g.team, g.team_gno = r.get("team"), gno
        if starter:
            g.start_gno = gno
            g.starts += 1
            self.gk["starts"] += 1
            self.gk["sa"] += sa
            self.gk["saves"] += sv
            if toi < PULLED_TOI:
                self.gk["pulled"] += 1

    # ── league readers ───────────────────────────────────────────────────────
    def lg_tg(self, stat: str) -> float:
        """League average per team-game (neutral copies for hits/blocks: *_n)."""
        n = self.tg["n"]
        if n < 10:
            base = stat[:-2] if stat.endswith("_n") else stat
            return PRIOR_TG.get(base, 1.0)
        return self.tg[stat] / n

    def lg_sh(self) -> float:
        s = self.tg["sog"]
        return (self.tg["goals"] / s) if s > 100 else PRIOR_TG["goals"] / PRIOR_TG["sog"]

    def pos_rate(self, pos: str, stat: str) -> float:
        """League per-minute rate for F or D (stat 'toi' = mean TOI per game)."""
        lp = self.pos.get(pos) or self.pos["F"]
        if lp["n"] < 200:
            return PRIOR_POS[pos if pos in PRIOR_POS else "F"][stat]
        if stat == "toi":
            return lp["toi"] / lp["n"]
        return lp[stat] / lp["toi"] if lp["toi"] > 0 else PRIOR_POS[pos][stat]

    def role_rate(self, pos: str, band: int, stat: str) -> float:
        """League per-minute rate of players in this role band going in; the
        position's rate until the band has ROLE_MIN_TOI minutes."""
        bands = self.role.get(pos) or self.role["F"]
        b = bands[min(max(int(band), 0), len(bands) - 1)]
        if b["toi"] < ROLE_MIN_TOI:
            return self.pos_rate(pos, stat)
        return b[stat] / b["toi"]

    def role_sh(self, pos: str, band: int) -> float:
        """Shooting % of players in this role band going in (goals / shots);
        the position's until the band has ROLE_MIN_TOI minutes."""
        bands = self.role.get(pos) or self.role["F"]
        b = bands[min(max(int(band), 0), len(bands) - 1)]
        if b["toi"] < ROLE_MIN_TOI or b["sog"] <= 0:
            return self.pos_sh(pos)
        return b["goals"] / b["sog"]

    def pos_sh(self, pos: str) -> float:
        lp = self.pos.get(pos) or self.pos["F"]
        if lp["sog"] < 200:
            pr = PRIOR_POS[pos if pos in PRIOR_POS else "F"]
            return pr["goals"] / pr["sog"]
        return lp["goals"] / lp["sog"]

    def home_ratio(self, stat: str) -> float:
        """League per-minute rate at home over away for one skater stat."""
        h, a = self.ha["home"], self.ha["away"]
        if h["toi"] < 3000 or a["toi"] < 3000 or a[stat] <= 0 or h[stat] <= 0:
            return 1.0
        return (h[stat] / h["toi"]) / (a[stat] / a["toi"])

    def lg_sv(self) -> float:
        return (self.gk["saves"] / self.gk["sa"]) if self.gk["sa"] > 500 else PRIOR_SV

    def gsa_home_ratio(self) -> float:
        """Shots faced by home goalies per game over away goalies'."""
        g = self.gk
        if g["home_n"] < 20 or g["away_n"] < 20 or g["away_gsa"] <= 0:
            return 1.0
        return (g["home_gsa"] / g["home_n"]) / (g["away_gsa"] / g["away_n"])

    def pull_share(self) -> float:
        return (self.gk["pulled"] / self.gk["starts"]) if self.gk["starts"] > 50 else 0.07

    def venue_factors(self) -> dict:
        """{home abbrev: {"hits": v, "blocks": v}} — the arena (scorer) factor,
        centred on 1 across arenas. Cached until the next game is added."""
        if self._venue_cache[0] == self.version:
            return self._venue_cache[1]
        raw = {}
        for ab, t in self.teams.items():
            hn, hh, hb, an, ah, abk = t.venue
            if hn < 1 or an < 1:
                continue
            neff = 1.0 / (1.0 / hn + 1.0 / an)
            w = neff / (neff + VENUE_K)
            e = {}
            for s, (x_home, x_away) in (("hits", (hh, ah)), ("blocks", (hb, abk))):
                if x_home > 0 and x_away > 0:
                    e[s] = w * math.log((x_home / hn) / (x_away / an))
            if e:
                raw[ab] = e
        out = {}
        for s in VENUE_STATS:
            vals = [e[s] for e in raw.values() if s in e]
            mu = (sum(vals) / len(vals)) if len(vals) >= 8 else 0.0
            for ab, e in raw.items():
                if s in e:
                    out.setdefault(ab, {})[s] = math.exp(e[s] - mu)
        self._venue_cache = (self.version, out)
        return out

    def venue(self, home_abbrev, neutral: bool = False) -> dict:
        if neutral or not home_abbrev:
            return {"hits": 1.0, "blocks": 1.0}
        v = self.venue_factors().get(home_abbrev) or {}
        return {"hits": float(v.get("hits", 1.0)), "blocks": float(v.get("blocks", 1.0))}

    # ── player readers ───────────────────────────────────────────────────────
    def missed(self, rec) -> int:
        """Games his last team has played since his last appearance."""
        t = self.teams.get(rec.team)
        return (t.gno - rec.team_gno) if t is not None else 0

    def missed_starts(self, g: _Goalie) -> int:
        t = self.teams.get(g.team)
        if t is None or g.start_gno is None:
            return 10 ** 6
        return t.gno - g.start_gno

    def values(self, pid, stat: str, n: int = None, goalie: bool = False) -> list:
        """His last n values of one stat, newest first."""
        rec = (self.goalies if goalie else self.skaters).get(pid)
        if rec is None:
            return []
        lg = rec.log[-n:] if n else rec.log
        return [float(x.get(stat) or 0) for x in reversed(lg)]

    def season_avg(self, pid, stat: str, season, goalie: bool = False):
        """Mean of the season's games so far; the previous season's mean
        when he has none yet this season (opening night); None otherwise."""
        rec = (self.goalies if goalie else self.skaters).get(pid)
        if rec is None:
            return None
        ss = rec.season.get(season)
        if ss and ss["n"] > 0:
            return ss[stat] / ss["n"]
        prev = [s for s in rec.season if s is not None and season is not None and s < season]
        if prev:
            pp = rec.season[max(prev)]
            return pp[stat] / pp["n"] if pp["n"] else None
        return None

    # ── features: every grid value (raw), then one selection (flatten_*) ─────
    def _opp_block(self, abbrev) -> list:
        """Per team half-life: the team's per-game allowances (league values
        and weight 0 when the team is unknown or has no games)."""
        T = self.teams.get(abbrev) if abbrev else None
        lg = {s: self.lg_tg(s) for s in RATE_STATS}
        out = []
        for i in range(len(self.grid.team)):
            e = T.ew[i] if T is not None else None
            if e is None or e[_T_W] <= 0:
                out.append({"w": 0.0, **lg, "hits_n": self.lg_tg("hits_n"), "blocks_n": self.lg_tg("blocks_n"),
                            "sh": self.lg_sh(), "gsa_for": self.lg_tg("gsa"), "gsa_ag": self.lg_tg("gsa")})
                continue
            w = e[_T_W]
            d = {"w": w, **{s: e[_T_IDX[s]] / w for s in RATE_STATS},
                 "hits_n": e[_T_HN] / w, "blocks_n": e[_T_BN] / w,
                 "sh": (e[_T_G] / e[_T_SOG]) if e[_T_SOG] > 0 else self.lg_sh(),
                 "gsa_for": e[_T_FGSA] / w, "gsa_ag": e[_T_AGSA] / w}
            out.append(d)
        return out

    def skater_raw(self, pid, opp=None, home=None, neutral: bool = False, team=None) -> dict:
        """Everything known about one skater before his next game, with the
        half-life-dependent values as lists over the State's grid. `team` is
        the side he plays for tonight (his last team when None — it differs
        only for a trade the store has not seen a game of). None when the
        player is unknown."""
        p = self.skaters.get(pid)
        if p is None:
            return None
        team = team or p.team
        raw = {"pid": pid, "n_games": len(p.log), "missed": self.missed(p), "pos": p.pos, "team": team,
               "opp": opp, "home": home, "pos_toi": self.pos_rate(p.pos, "toi"),
               "toi_ew": [(a[0] / a[1]) if a[1] > 0 else 0.0 for a in p.toi_ew],
               "rate": [list(a) for a in p.rate], "opp_block": self._opp_block(opp),
               "pos_sh": self.pos_sh(p.pos), "lg_sh": self.lg_sh(),
               "lg_hits_n": self.lg_tg("hits_n"), "lg_blocks_n": self.lg_tg("blocks_n")}
        rt = p.role_toi() if len(p.log) >= ROLE_MIN_GAMES else None
        band = role_band(p.pos, rt) if rt is not None else None
        raw["role_toi"] = rt if rt is not None else 0.0
        raw["role_band"] = band if band is not None else -1
        raw["prr_sh"] = self.role_sh(p.pos, band) if band is not None else raw["pos_sh"]
        for s in RATE_STATS:
            raw[f"pr_{s}"] = self.pos_rate(p.pos, s)
            raw[f"prr_{s}"] = self.role_rate(p.pos, band, s) if band is not None else raw[f"pr_{s}"]
            raw[f"lg_{s}"] = self.lg_tg(s)
            raw[f"hr_{s}"] = self.home_ratio(s)
        arena = None
        if home is not None:
            arena = team if int(home) == 1 else opp
        v = self.venue(arena, neutral)
        raw["v_hits"], raw["v_blocks"] = v["hits"], v["blocks"]
        pts = [float(x.get("points") or 0) for x in p.log[-PTS_N:]]
        n = len(pts)
        m = (sum(pts) / n) if n else 0.0
        raw["pts_n"], raw["pts_mean"] = n, m
        raw["pts_var"] = (sum((x - m) ** 2 for x in pts) / n) if n else 0.0
        return raw

    def skater_features(self, pid, opp=None, home=None, neutral: bool = False, P: dict = None,
                        team=None) -> dict:
        """The flat feature dict model.skater_means reads, for the half-lives
        `P` names (model.PARAMS). None when the player is unknown."""
        raw = self.skater_raw(pid, opp, home, neutral, team)
        return flatten_skater(raw, skater_index(self.grid, P or {})) if raw else None

    def goalie_raw(self, pid, team=None, opp=None, home=None) -> dict:
        g = self.goalies.get(pid)
        if g is None:
            return None
        team = team or g.team
        return {"pid": pid, "n_app": len(g.log), "n_starts": g.starts, "missed_start": self.missed_starts(g),
                "team": team, "opp": opp, "home": home, "lg_gsa": self.lg_tg("gsa"), "lg_sv": self.lg_sv(),
                "hr_gsa": self.gsa_home_ratio(), "pull_share": self.pull_share(),
                "team_block": self._opp_block(team), "opp_block": self._opp_block(opp),
                "sv": [list(a) for a in g.sv]}

    def goalie_features(self, pid, team=None, opp=None, home=None, P: dict = None) -> dict:
        """The flat feature dict model.goalie_mean reads. None when unknown."""
        raw = self.goalie_raw(pid, team, opp, home)
        return flatten_goalie(raw, goalie_index(self.grid, P or {})) if raw else None


# ── selection: one set of half-lives out of the grid (scalars or arrays) ─────
SKATER_SCALARS = ("pid", "n_games", "missed", "pos", "team", "opp", "home", "pos_toi", "pos_sh", "lg_sh",
                  "lg_hits_n", "lg_blocks_n", "v_hits", "v_blocks", "pts_n", "pts_mean", "pts_var",
                  "role_toi", "role_band", "prr_sh") + tuple(f"{p}_{s}" for p in ("pr", "prr", "lg", "hr")
                                                             for s in RATE_STATS)
GOALIE_SCALARS = ("pid", "n_app", "n_starts", "missed_start", "team", "opp", "home", "lg_gsa", "lg_sv",
                  "hr_gsa", "pull_share")


def _gi(tup, val) -> int:
    try:
        return tup.index(val)
    except ValueError:
        return 0


def skater_index(grid: Grid, P: dict) -> dict:
    """Grid positions of the half-lives (and the season discount) in a
    PARAMS-shaped dict; rate positions are flat (discount, half-life) indices."""
    base = _gi(grid.season, P.get("season_disc", 1.0)) * len(grid.rate)
    return {"toi": _gi(grid.toi, P.get("toi_hl")), "team": _gi(grid.team, P.get("team_hl")),
            "sog": base + _gi(grid.rate, (P.get("shots") or {}).get("rate_hl")),
            "hits": base + _gi(grid.rate, (P.get("hits") or {}).get("rate_hl")),
            "blocks": base + _gi(grid.rate, (P.get("blocked_shots") or {}).get("rate_hl")),
            "assists": base + _gi(grid.rate, (P.get("hockey_assists") or {}).get("rate_hl")),
            "sh": base + _gi(grid.rate, (P.get("goals") or {}).get("sh_hl"))}


def goalie_index(grid: Grid, P: dict) -> dict:
    ps = P.get("saves") or {}
    return {"team": _gi(grid.team, ps.get("team_hl")), "sv": _gi(grid.sv, ps.get("sv_hl"))}


def flatten_skater(raw: dict, ix: dict) -> dict:
    """raw (skater_raw, or the backtest's columns with an array per grid
    value) -> the flat dict model.skater_means reads. The same function for
    production scalars and backtest arrays, so the two cannot drift."""
    f = {k: raw[k] for k in SKATER_SCALARS if k in raw}
    f["toi_ew"] = raw["toi_ew"][ix["toi"]]
    for m in ("sog", "hits", "blocks", "assists"):
        a = raw["rate"][ix[m]]
        f[f"t_{m}"] = a[_R_TOI]
        f[f"c_{m}"] = a[_R_IDX[m]]
    f["c_hits_n"] = raw["rate"][ix["hits"]][_R_HN]
    f["c_blocks_n"] = raw["rate"][ix["blocks"]][_R_BN]
    a = raw["rate"][ix["sh"]]
    f["sh_goals"], f["sh_sog"] = a[_R_G], a[_R_SOG]
    o = raw["opp_block"][ix["team"]]
    f["opp_w"] = o["w"]
    for s in RATE_STATS:
        f[f"opp_{s}"] = o[s]
    f["opp_hits_n"], f["opp_blocks_n"], f["opp_sh"] = o["hits_n"], o["blocks_n"], o["sh"]
    return f


def flatten_goalie(raw: dict, ix: dict) -> dict:
    f = {k: raw[k] for k in GOALIE_SCALARS if k in raw}
    t = raw["team_block"][ix["team"]]
    o = raw["opp_block"][ix["team"]]
    f["team_w"], f["team_gsa"] = t["w"], t["gsa_ag"]
    f["opp_w"], f["opp_gsa_for"] = o["w"], o["gsa_for"]
    a = raw["sv"][ix["sv"]]
    f["sv_sa"], f["sv_saves"] = a[0], a[1]
    return f


# ── building the State from the store (production) ───────────────────────────
_cache_lock = threading.Lock()
_cache = {}                 # (as_of, stamp, grid key) -> (built_at, State)
CACHE_TTL = 600.0
CACHE_KEEP = 3


def replay(games: list, skater_rows: list, goalie_rows: list, grid: Grid = None, on_date=None) -> State:
    """Build a State from game rows (oldest first) and their appearance rows.
    `on_date(state, date, games_that_day)` is called BEFORE each date's games
    are added — the backtest's hook for reading features walk-forward."""
    st = State(grid)
    by_s, by_g = {}, {}
    for r in skater_rows:
        by_s.setdefault(r.get("game_id"), []).append(r)
    for r in goalie_rows:
        by_g.setdefault(r.get("game_id"), []).append(r)
    day, todays = None, []
    for g in games:
        d = g.get("date")
        if d != day and todays:
            if on_date:
                on_date(st, day, todays)
            for gg in todays:
                st.add_game(gg, by_s.get(gg["id"], []), by_g.get(gg["id"], []))
            todays = []
        day = d
        todays.append(g)
    if todays:
        if on_date:
            on_date(st, day, todays)
        for gg in todays:
            st.add_game(gg, by_s.get(gg["id"], []), by_g.get(gg["id"], []))
    return st


def build_state(as_of: str = None, grid: Grid = None) -> State:
    """A State from every finished regular-season game in the store dated
    before `as_of` (all of them when None). Never raises (empty State)."""
    try:
        from . import store
        if not store.ready() and store.init() is None:
            return State(grid)
        gs = store.games(until=as_of)
        ids = {g["id"] for g in gs}
        sk = [r for r in store.all_player_games(until=as_of) if r.get("game_id") in ids]
        gk = [r for r in store.all_goalie_games(until=as_of) if r.get("game_id") in ids]
        return replay(gs, sk, gk, grid)
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nhl build_state failed: %s", exc)
        return State(grid)


def state(as_of: str = None, grid: Grid = None) -> State:
    """The cached State for `as_of`, rebuilt when the store gains a game or
    the entry is older than CACHE_TTL. Never raises."""
    try:
        from . import store
        if not store.ready():
            store.init()
        stamp = store.stamp()
    except Exception:  # noqa: BLE001
        stamp = (0, None)
    g = grid or Grid()
    key = (as_of, stamp, g.toi, g.rate, g.team, g.sv, g.season)
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_TTL:
            return hit[1]
    st = build_state(as_of, g)
    with _cache_lock:
        _cache[key] = (now, st)
        if len(_cache) > CACHE_KEEP:
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:-CACHE_KEEP]:
                _cache.pop(k, None)
    return st


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()
