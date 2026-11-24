"""
What the League of Legends model needs, computed from stored per-game rows.

PURE FUNCTIONS OVER ROW DICTS (store.player_games / store.games shapes), so
every number here is testable without a database. Production (service.py)
and the walk-forward backtest (backtest.py) call the same functions.

THE SHAPE (esports/dota2/stats.py's, catered to LoL; the numbers quoted are
from the development period, 2025-01-01 -> 2026-03-31, 3,580 tier-1 games):

  POSITION                Leaguepedia records each player's role in each game
                          (Top / Jungle / Mid / Bot / Support), so the position
                          is read, not inferred (Dota 2 had to infer it from
                          farm). It is the main role term. Kills per game on a
                          win / a loss: bot 6.44 / 2.67, mid 4.72 / 2.20,
                          jungle 4.18 / 2.01, top 3.63 / 1.77, support
                          0.91 / 0.51 — and the support has the most assists
                          (14.3 / 6.1, the jungler 10.4 / 4.6). A player's
                          position is the mode of his newest 30 games' roles,
                          and his level shrinks toward his position's, never
                          toward the league's.
  by RESULT               The result swings everything: the winning side kills
                          19.9 a game, the losing side 9.2; a loser dies about
                          twice as often; assists follow the kills.
  LENGTH, NOT LINEAR      Counts grow with game length, but not in proportion
                          and differently by result: the winner's kills hardly
                          move with length (20.6 in games under 26 minutes,
                          20.9 over 38), the loser's grow from 5.2 to 14.7 — a
                          stomp is kill-dense for the winner and kill-poor for
                          the loser. So a game's expected count is
                              level x A(pos, result) x (minutes / m_ref)^beta(pos, result)
                                    x exp(kappa(pos, result) x env)
                          with A, beta and kappa fitted by Poisson regression
                          per position, stat and result (position_refs).
  LEVEL OF PLAY = THE     LoL's leagues are closed and play different games:
  KILL ENVIRONMENT        combined kills per minute ran LPL 0.93, LCK 0.91,
                          LCP 0.88, LTA 0.85-0.87, LEC 0.81, LCS 0.79 — and
                          they move with the meta (the LCK ran 0.79 in summer
                          2024) — and a team's style persists. A game rating
                          (Dota 2's level term) cannot see that — ratings
                          inside a closed league always average out — so the
                          level-of-play term here is the two teams' KILL
                          TEMPO: combined kills per minute over each team's
                          newest ENV_N games, shrunk toward its league's mean
                          (KillEnv), walk-forward. `env` = log(the two teams'
                          mean tempo / ENV_REF). It is what lets an LCK side
                          at Worlds, a transfer, or a rookie's lower-league
                          history be priced on the right scale (development
                          period: it improved kills and assists MAE and
                          Brier; deaths were indifferent).
  STRENGTH = GAME ELO     Walk-forward over games (EloBook), never anyone's
                          current ranking. Closed leagues: within a league the
                          ratings work as usual; each league also has an
                          OFFSET that only inter-league games move (First
                          Stand, MSI, EWC, Worlds), so an international game
                          knows that one league is stronger than another.
  DURATION                From the strength gap: stomps are short. log(minutes)
                          = a + b x (winner's Elo edge) + c x env + t x (both
                          teams' recent length tempo) + e3 x decider +
                          residual, the residual's quantiles as scenarios.
  SERIES                  Games of one series share a strength (best-of-threes
                          ended 2-0 in 721 of 1,215, 59%, more than independent
                          games predict) and a player's form (a shared
                          multiplicative frailty): fit_sweep_sigma /
                          fit_dispersion measure both.
  OPPONENT FACTOR         Tried (CS2 / Dota 2's gamma 0.30) and dropped — see
                          OPP_GAMMA.
  CONTEXT FACTORS         Per-context rate factors (deciders, domestic
                          best-of-fives, inter-league games; fit_context_
                          factors) were tried on the development period and
                          did not help: off (model.CTX_FACTORS is empty).
  CHAMPIONS               Unknown before the draft: not used.
"""
from __future__ import annotations

import bisect
import math
import statistics
from collections import Counter, defaultdict

STATS = ("kills", "deaths", "assists")
MARKET_STAT = {"kills_m12": ("kills", (1, 2)), "kills_m3": ("kills", (3,)), "kills_m1": ("kills", (1,)),
               "assists_m12": ("assists", (1, 2)), "deaths_m12": ("deaths", (1, 2))}
POSITIONS = (1, 2, 3, 4, 5)
POSITION_NAMES = {1: "Top", 2: "Jungle", 3: "Mid", 4: "Bot", 5: "Support"}

POS_WINDOW = 30          # newest games whose roles decide a player's position
MAX_RATE_GAMES = 400     # newest games read for a rate
K_LEVEL = 8.0            # pseudo-games at his position's rates (level shrinkage)
K_SPLIT = 12.0           # pseudo-games pulling his won/lost ratio to his level
HALF_LIFE = 20.0         # games: exponential decay of a player's history
# The opponent factor of esports/cs2 and esports/dota2 — given the result, an
# opponent stronger than the ones his rates were earned against pulls kills
# and assists down and deaths up (gamma 0.30) — was tried on the development
# period and DROPPED for LoL (gamma 0): wherever everybody meets strong
# opposition it pulled every player's kills down and deaths up at once —
# domestic best-of-fives (playoffs) came out kills x1.04 / deaths x0.98 of the
# projection, international events kills x1.12 / deaths x0.95 — and without it
# MAE improved on all five markets and Brier on four. Strength still acts
# through the result mixture (p_game, the duration model).
OPP_GAMMA = {"kills": 0.0, "assists": 0.0, "deaths": 0.0}
LOOKBACK_DAYS = 365
REF_DAYS = 120           # position reference curves: trailing window ...
REF_MIN_ROWS = 12000     # ... widened to the newest 12,000 rows when thinner (the off-season:
                         # in January the trailing 120 days hold little besides Worlds)
REF_HL_DAYS = 45.0       # ... recency half-life
REF_TIERS = (1,)         # ... fitted on tier-1 games (the leagues books post; tier 2 is not backtested)
DUR_DAYS = 150           # duration model: trailing window
DUR_HL_DAYS = 30.0       # ... recency half-life (patches move game length)
DUR_BINS = 8             # equal-probability duration scenarios per result


def _mean(xs, default=None):
    xs = list(xs)
    return (sum(xs) / len(xs)) if xs else default


# ── time helpers ─────────────────────────────────────────────────────────────
_TS_CACHE: dict = {}


def _iso_ts(iso: str) -> float:
    t = _TS_CACHE.get(iso)
    if t is None:
        import datetime as _dt
        t = _dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
        if len(_TS_CACHE) < 500000:
            _TS_CACHE[iso] = t
    return t


def _iso_shift(iso: str, days: float) -> str:
    import datetime as _dt
    d = _dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return (d + _dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _age_weight(iso: str, hi_iso: str, hl_days: float) -> float:
    if not hl_days:
        return 1.0
    try:
        a = _iso_ts(hi_iso) - _iso_ts(iso)
    except Exception:  # noqa: BLE001
        return 1.0
    return 0.5 ** (max(0.0, a) / 86400.0 / hl_days)


# ── game rows ────────────────────────────────────────────────────────────────
def game_ok(g: dict) -> bool:
    return bool(g.get("start") and g.get("team1") and g.get("team2") and g.get("team1") != g.get("team2")
                and g.get("winner_team") in (g.get("team1"), g.get("team2")))


def team1_won(g: dict) -> bool:
    return g.get("winner_team") == g.get("team1")


def is_junk(league, page) -> bool:
    """Showmatches and all-star games filed under a Primary event are not pro
    play: never in a history, a rating or a backtest row."""
    s = f"{league or ''} {page or ''}".lower()
    return any(w in s for w in ("showmatch", "all-star", "all star", "allstar"))


HOME_N = 20              # a team's home league: the most common league of its newest 20 domestic games


class _Home:
    """Each team's home league over time: the mode of the league of its
    newest HOME_N domestic games (ties: the newer), so a short cup (KeSPA,
    Demacia) or EMEA Masters does not move it. lines[team] = [(iso, league)]
    — the home from that time on."""

    def __init__(self, n: int = HOME_N):
        self.n = n
        self.recent = defaultdict(list)
        self.now = {}
        self.lines = defaultdict(list)

    def update(self, team, league, iso):
        if not team or not league:
            return
        rc = self.recent[team]
        rc.append(league)
        if len(rc) > self.n:
            del rc[0]
        c = Counter(rc)
        top = max(c.values())
        home = next(lg for lg in reversed(rc) if c[lg] == top)
        if self.now.get(team) != home:
            self.now[team] = home
            self.lines[team].append((iso, home))

    def at(self, team, iso: str = None):
        ln = self.lines.get(team) or []
        if iso is None:
            return ln[-1][1] if ln else None
        i = bisect.bisect_left(ln, (iso,))
        return ln[i - 1][1] if i else None


# ── strength: a walk-forward game Elo with league offsets ────────────────────
# Chosen on the development period (2025-01-01 -> 2026-03-31, 3,442 tier-1
# games) by the log-loss of each game's result from the ratings before it:
# K 16-48 x K_new 32-64 x league_k 0-36. K 24 / K_new 32 / league_k 12 scored
# 0.6457 (the best over all games); without league offsets 0.6468, and on
# the 540 inter-league games 0.6811 against 0.6924 — the offsets are what
# lets an international game see that one league is stronger. The ratings
# are still over-confident (tau ~0.87), so p_game scales its logit by tau.
ELO_BASE = 1500.0
ELO_K = 24.0
ELO_K_NEW = 32.0
ELO_NEW_GAMES = 10
LEAGUE_K = 12.0          # league offsets: moved only by inter-league games


class EloBook:
    """Ratings over time from finished games. `feed(games)` replays them in
    time order; `at(team, iso)` is the team's effective rating BEFORE `iso`
    (its own rating plus its home league's offset; the base before its first
    game). A team's home league is the mode of its newest domestic games'
    leagues (_Home; international events — Region "International" — never
    count). A game between teams of two home leagues (an international, a
    KeSPA Cup tie with a Challengers side, EMEA Masters) also moves the two
    leagues' offsets by league_k. Pure Python, no store access."""

    def __init__(self, k: float = ELO_K, k_new: float = ELO_K_NEW, new_games: int = ELO_NEW_GAMES,
                 base: float = ELO_BASE, league_k: float = LEAGUE_K):
        self.k, self.k_new, self.new_games, self.base, self.league_k = k, k_new, new_games, base, league_k
        self.now = {}
        self.n = defaultdict(int)
        self.line = defaultdict(list)       # team -> [(iso, own rating after)]
        self.off = defaultdict(float)       # league -> offset now
        self.off_line = defaultdict(list)   # league -> [(iso, offset after)]
        self.homes = _Home()
        self.log = []                       # (iso, team_a, team_b, p_a_before, a_won, inter_league)

    def _home_at(self, team, iso):
        return self.homes.at(team, iso)

    def _off_at(self, league, iso):
        if league is None:
            return 0.0
        ln = self.off_line.get(league) or []
        if iso is None:
            return ln[-1][1] if ln else 0.0
        i = bisect.bisect_left(ln, (iso,))
        return ln[i - 1][1] if i else 0.0

    def feed(self, games) -> "EloBook":
        rows = [g for g in games if game_ok(g)]
        rows.sort(key=lambda g: (g["start"], g.get("id") or ""))
        for g in rows:
            a, b, t = g["team1"], g["team2"], g["start"]
            la, lb = self.homes.now.get(a), self.homes.now.get(b)      # homes BEFORE this game
            inter = bool(la and lb and la != lb)
            ra = self.now.get(a, self.base) + (self.off[la] if la else 0.0)
            rb = self.now.get(b, self.base) + (self.off[lb] if lb else 0.0)
            ea = 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))
            sa = 1.0 if team1_won(g) else 0.0
            ka = self.k_new if self.n[a] < self.new_games else self.k
            kb = self.k_new if self.n[b] < self.new_games else self.k
            self.log.append((t, a, b, ea, sa, inter))
            self.now[a] = self.now.get(a, self.base) + ka * (sa - ea)
            self.now[b] = self.now.get(b, self.base) - kb * (sa - ea)
            self.n[a] += 1
            self.n[b] += 1
            self.line[a].append((t, self.now[a]))
            self.line[b].append((t, self.now[b]))
            if inter and self.league_k:
                self.off[la] += self.league_k * (sa - ea)
                self.off[lb] -= self.league_k * (sa - ea)
                self.off_line[la].append((t, self.off[la]))
                self.off_line[lb].append((t, self.off[lb]))
            if not g.get("international") and g.get("league"):
                self.homes.update(a, g["league"], t)
                self.homes.update(b, g["league"], t)
        return self

    def own(self, team, iso: str = None) -> float:
        ln = self.line.get(team) or []
        if iso is None:
            return ln[-1][1] if ln else self.base
        lo, hi = 0, len(ln)
        while lo < hi:
            mid = (lo + hi) // 2
            if ln[mid][0] < iso:
                lo = mid + 1
            else:
                hi = mid
        return ln[lo - 1][1] if lo else self.base

    def at(self, team, iso: str = None) -> float:
        if team is None:
            return self.base
        return self.own(team, iso) + self._off_at(self._home_at(team, iso), iso)

    def league_of(self, team, iso: str = None):
        return self._home_at(team, iso)

    def games_before(self, team, iso: str = None) -> int:
        ln = self.line.get(team) or []
        if iso is None:
            return len(ln)
        return bisect.bisect_left([t for t, _ in ln], iso)


def elo_edge(r_team: float, r_opp: float) -> float:
    """The Elo edge in log10-odds units: (R_team - R_opp) / 400."""
    return (float(r_team) - float(r_opp)) / 400.0


def p_game(r_team: float, r_opp: float, tau: float = 1.0) -> float:
    """P(team wins one game): the Elo expectation, its logit scaled by tau."""
    x = math.log(10.0) * elo_edge(r_team, r_opp) * float(tau)
    return 1.0 / (1.0 + math.exp(-x))


def fit_tau(elo: EloBook, lo_iso: str, hi_iso: str, min_games: int = 200) -> float:
    """Logistic slope of game results on the Elo logit (no intercept: the side
    labelling is arbitrary) over games in [lo, hi). 1.0 when too few."""
    xs, ys = [], []
    for t, a, b, ea, sa, _inter in elo.log:
        if lo_iso <= t < hi_iso:
            ea = min(0.999, max(0.001, ea))
            xs.append(math.log(ea / (1 - ea)))
            ys.append(sa)
    if len(xs) < min_games:
        return 1.0
    tau = 1.0
    for _ in range(30):
        g = h = 0.0
        for x, y in zip(xs, ys):
            p = 1.0 / (1.0 + math.exp(-tau * x))
            g += (y - p) * x
            h += p * (1 - p) * x * x
        if h <= 1e-9:
            break
        step = g / h
        tau += step
        if abs(step) < 1e-7:
            break
    return max(0.3, min(1.5, tau))


# ── the kill environment (level of play) ─────────────────────────────────────
ENV_N = 20               # a team's newest games behind its kill tempo
ENV_K = 6.0              # pseudo-games at its league's mean
ENV_LEAGUE_DAYS = 120    # a league's mean: its games over the trailing window
ENV_LEAGUE_MIN = 30
ENV_REF = 0.85           # combined kills per minute where env = 0 (the 2024 warm-up, tier 1:
                         # LCK 0.79, LEC 0.81, LCS 0.83, LPL 0.85, CBLOL 0.87, PCS/VCS/LJL 0.95-0.97)


class KillEnv:
    """Each team's kill tempo — combined kills per minute (both sides) of its
    newest ENV_N games, shrunk toward its home league's recent mean with ENV_K
    pseudo-games — and a game's environment env = log(mean of the two tempos /
    ENV_REF). Every value is as of BEFORE a time (strictly earlier games
    only). Pure Python."""

    def __init__(self, n: int = ENV_N, k: float = ENV_K, ref: float = ENV_REF):
        self.n, self.k, self.ref = n, k, ref
        self.team = defaultdict(list)       # team -> [(iso, kpm)]
        self.lg_t = defaultdict(list)       # league -> [iso]
        self.lg_cum = defaultdict(lambda: [0.0])   # league -> prefix sums of kpm
        self.all_t, self.all_cum = [], [0.0]
        self.homes = _Home()
        self.by_game = {}

    def feed(self, games) -> "KillEnv":
        rows = [g for g in games if game_ok(g)]
        rows.sort(key=lambda g: (g["start"], g.get("id") or ""))
        for g in rows:
            if not g.get("duration_min") or g.get("team1_kills") is None or g.get("team2_kills") is None:
                continue                      # no kills recorded: an environment of its own, no tempo
            t = g["start"]
            kpm = (g["team1_kills"] + g["team2_kills"]) / max(10.0, float(g["duration_min"]))
            for tm in (g["team1"], g["team2"]):
                self.team[tm].append((t, kpm))
                if not g.get("international") and g.get("league"):
                    self.homes.update(tm, g["league"], t)
            if not g.get("international") and g.get("league"):
                self.lg_t[g["league"]].append(t)
                c = self.lg_cum[g["league"]]
                c.append(c[-1] + kpm)
            self.all_t.append(t)
            self.all_cum.append(self.all_cum[-1] + kpm)
        for g in rows:
            self.by_game[g.get("id")] = self.env(g["team1"], g["team2"], g["start"])
        return self

    def _window_mean(self, ts, cum, iso, days=ENV_LEAGUE_DAYS, min_n=ENV_LEAGUE_MIN):
        hi = len(ts) if iso is None else bisect.bisect_left(ts, iso)
        lo_iso = _iso_shift(iso if iso is not None else (ts[-1] if ts else "2000-01-01T00:00:00Z"), -days)
        lo = bisect.bisect_left(ts, lo_iso, 0, hi)
        n = hi - lo
        return ((cum[hi] - cum[lo]) / n) if n >= min_n else None

    def league_mean(self, league, iso: str = None) -> float:
        glob = self._window_mean(self.all_t, self.all_cum, iso) or self.ref
        if not league:
            return glob
        m = self._window_mean(self.lg_t.get(league) or [], self.lg_cum.get(league) or [0.0], iso)
        return m if m is not None else glob

    def home_at(self, team, iso: str = None):
        return self.homes.at(team, iso)

    def tempo(self, team, iso: str = None) -> float:
        ln = self.team.get(team) or []
        hi = len(ln) if iso is None else bisect.bisect_left(ln, (iso,))
        xs = [v for _, v in ln[max(0, hi - self.n):hi]]
        prior = self.league_mean(self.home_at(team, iso), iso)
        return (sum(xs) + self.k * prior) / (len(xs) + self.k)

    def env(self, team_a, team_b, iso: str = None) -> float:
        ta = self.tempo(team_a, iso) if team_a else self.league_mean(None, iso)
        tb = self.tempo(team_b, iso) if team_b else self.league_mean(None, iso)
        return math.log(max(0.05, 0.5 * (ta + tb)) / self.ref)


# ── series strength correlation (sweeps) ─────────────────────────────────────
GH5 = [(-2.0201828704560856, 0.019953242059045913), (-0.9585724646138185, 0.39361932315223950),
       (0.0, 0.94530872048294190), (0.9585724646138185, 0.39361932315223950),
       (2.0201828704560856, 0.019953242059045913)]
_ZS = [(math.sqrt(2.0) * x, w / math.sqrt(math.pi)) for x, w in GH5]


def logitnormal_nodes(p_marg: float, sigma: float):
    """[(p_j, w_j)]: a series-level game-win chance drawn logit-normally with
    sd `sigma`, its centre chosen so the MARGINAL single-game chance stays
    p_marg (Gauss-Hermite, 5 nodes). sigma = 0 -> [(p_marg, 1)]."""
    p_marg = min(0.995, max(0.005, float(p_marg)))
    if not sigma or sigma <= 1e-6:
        return [(p_marg, 1.0)]
    lp = math.log(p_marg / (1.0 - p_marg))
    m = lp * math.sqrt(1.0 + 0.346 * sigma * sigma)
    for _ in range(8):
        f = d = 0.0
        for z, w in _ZS:
            p = 1.0 / (1.0 + math.exp(-(m + sigma * z)))
            f += w * p
            d += w * p * (1.0 - p)
        if d <= 1e-12:
            break
        step = (f - p_marg) / d
        m -= step
        if abs(step) < 1e-10:
            break
    return [(1.0 / (1.0 + math.exp(-(m + sigma * z))), w) for z, w in _ZS]


def sweep_prob(p_marg: float, sigma: float) -> float:
    return sum(w * (p * p + (1 - p) * (1 - p)) for p, w in logitnormal_nodes(p_marg, sigma))


def fit_sweep_sigma(pairs, min_series: int = 150) -> float:
    """pairs = [(p_marg, swept)] for complete best-of-threes. The sd of the
    series-level strength that makes the predicted sweep rate match the
    observed one; 0 when sweeps are no more common than independent games
    predict (or there are too few series)."""
    pairs = [(p, s) for p, s in pairs if p is not None]
    if len(pairs) < min_series:
        return 0.0
    obs = sum(1.0 for _, s in pairs if s) / len(pairs)

    def pred(sig):
        return sum(sweep_prob(p, sig) for p, _ in pairs) / len(pairs)
    if pred(0.0) >= obs:
        return 0.0
    lo, hi = 0.0, 3.0
    if pred(hi) < obs:
        return hi
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if pred(mid) < obs:
            lo = mid
        else:
            hi = mid
    return round(0.5 * (lo + hi), 4)


# ── duration ─────────────────────────────────────────────────────────────────
TEMPO_N = 15             # a team's newest games behind its length tempo
TEMPO_MIN = 3


def duration_x(game: dict, elo: EloBook, kenv: KillEnv = None):
    """(winner's Elo edge, env, log minutes) for a finished game, all BEFORE
    it; None without both teams or a length."""
    t = game.get("start")
    if not game_ok(game) or not game.get("duration_min"):
        return None
    a, b = game["team1"], game["team2"]
    ra, rb = elo.at(a, t), elo.at(b, t)
    xw = elo_edge(ra, rb) if team1_won(game) else elo_edge(rb, ra)
    env = 0.0
    if kenv is not None:
        env = kenv.by_game.get(game.get("id"))
        if env is None:
            env = kenv.env(a, b, t)
    return xw, env, math.log(max(10.0, float(game["duration_min"])))


def _ols(X, y, w=None):
    """(Weighted) least squares by the normal equations (k <= 5)."""
    k = len(X[0])
    w = w or [1.0] * len(X)
    A = [[sum(ww * r[i] * r[j] for r, ww in zip(X, w)) for j in range(k)] for i in range(k)]
    v = [sum(ww * r[i] * yy for r, yy, ww in zip(X, y, w)) for i in range(k)]
    for i in range(k):
        piv = max(range(i, k), key=lambda r: abs(A[r][i]))
        A[i], A[piv], v[i], v[piv] = A[piv], A[i], v[piv], v[i]
        if abs(A[i][i]) < 1e-12:
            return [0.0] * k
        for r in range(i + 1, k):
            f = A[r][i] / A[i][i]
            for c in range(i, k):
                A[r][c] -= f * A[i][c]
            v[r] -= f * v[i]
    x = [0.0] * k
    for i in range(k - 1, -1, -1):
        x[i] = (v[i] - sum(A[i][c] * x[c] for c in range(i + 1, k))) / A[i][i]
    return x


def is_decider(game: dict) -> bool:
    """Game 3 of a best-of-three, game 5 of a best-of-five."""
    return (game.get("best_of") == 3 and game.get("game_number") == 3) or \
        (game.get("best_of") == 5 and game.get("game_number") == 5)


def _wquantiles(vals_w: list, bins: int) -> list:
    """Equal-probability bin midpoints of a weighted sample."""
    vals_w = sorted(vals_w)
    tot = sum(w for _, w in vals_w)
    out, acc, k = [], 0.0, 0
    targets = [(j + 0.5) / bins * tot for j in range(bins)]
    for v, w in vals_w:
        acc += w
        while k < bins and acc >= targets[k]:
            out.append(v)
            k += 1
    while len(out) < bins:
        out.append(vals_w[-1][0])
    return out


# the development period, tier 1-2, the fit without tempo — replaced by the
# walk-forward fit as soon as there are games
DEFAULT_DURATION = {"a": 3.47, "b": -0.15, "c": -0.10, "t": 0.0,
                    "resid_q": [-0.30, -0.17, -0.09, -0.03, 0.03, 0.09, 0.17, 0.30], "n": 0, "median_min": 32.0}


def fit_duration(games, elo: EloBook, lo_iso: str, hi_iso: str, kenv: KillEnv = None, bins: int = DUR_BINS,
                 min_games: int = 150, tiers=(1, 2), hl_days: float = None, decider: bool = True) -> dict:
    """The length of a game, fitted on the games in [lo, hi):

        log(minutes) = a + b * x_w + c * env + t * (tempo_1 + tempo_2) + e3 * decider + e

      x_w     the winner's Elo edge: a favourite's win is a stomp (b < 0);
      env     the kill environment (KillEnv): bloodier games end sooner;
      tempo   each team's mean residual over its newest TEMPO_N games (from
              the model without tempo): some teams play long games;
      decider game 3 of a BO3 / 5 of a BO5;
      e       its `bins` equal-probability quantiles are the scenarios.
    With hl_days each game is weighted 0.5^(age / hl_days): patches move game
    length. Ratings and env are each game's BEFORE it."""
    rows = []
    for g in sorted((g for g in games if g.get("start") and lo_iso <= g["start"] < hi_iso), key=lambda g: g["start"]):
        if tiers and g.get("tier") not in tiers:
            continue
        x = duration_x(g, elo, kenv)
        if x is not None:
            rows.append((g, x, _age_weight(g["start"], hi_iso, hl_days)))
    if len(rows) < min_games:
        return dict(DEFAULT_DURATION)
    W = [w for _, _, w in rows]
    a1, b1, c1 = _ols([[1.0, x[0], x[1]] for _, x, _ in rows], [x[2] for _, x, _ in rows], W)
    hist = defaultdict(list)
    X, y = [], []
    for g, (xw, env, ld), _ in rows:
        ta, tb = g["team1"], g["team2"]
        tempo = _tempo_of(hist[ta]) + _tempo_of(hist[tb])
        X.append([1.0, xw, env, tempo, 1.0 if (decider and is_decider(g)) else 0.0])
        y.append(ld)
        r1 = ld - (a1 + b1 * xw + c1 * env)
        hist[ta].append(r1)
        hist[tb].append(r1)
    if not any(r[4] for r in X):
        X = [r[:4] for r in X]
    coef = _ols(X, y, W)
    a, b, c, t = coef[:4]
    e3 = coef[4] if len(coef) > 4 else 0.0
    res = [(yy - sum(ci * xi for ci, xi in zip(coef, r)), w) for r, yy, w in zip(X, y, W)]
    q = _wquantiles(res, bins)
    return {"a": round(a, 5), "b": round(b, 5), "c": round(c, 5), "t": round(t, 5), "e3": round(e3, 5),
            "a1": round(a1, 5), "b1": round(b1, 5), "c1": round(c1, 5),
            "resid_q": [round(v, 5) for v in q], "n": len(rows), "hl_days": hl_days,
            "median_min": round(math.exp(statistics.median(yy for yy in y)), 2)}


def _tempo_of(resids: list) -> float:
    rr = resids[-TEMPO_N:]
    return (sum(rr) / len(rr)) if len(rr) >= TEMPO_MIN else 0.0


def team_tempo(dur: dict, team_games: list, elo: EloBook, kenv: KillEnv = None) -> float:
    """A team's length tempo: the mean residual (without tempo) of its newest
    TEMPO_N games before the cut. team_games: its finished games, newest
    first."""
    rs = []
    for g in team_games:
        if len(rs) >= TEMPO_N:
            break
        x = duration_x(g, elo, kenv)
        if x is None:
            continue
        rs.append(x[2] - (float(dur.get("a1", dur.get("a", 3.47))) + float(dur.get("b1", dur.get("b", 0.0))) * x[0]
                          + float(dur.get("c1", dur.get("c", 0.0))) * x[1]))
    return (sum(rs) / len(rs)) if len(rs) >= TEMPO_MIN else 0.0


def duration_scenarios(dur: dict, edge_winner: float, env: float = 0.0, tempo: float = 0.0,
                       decider: bool = False) -> list:
    """[(minutes, prob)] for a game whose winner has this Elo edge, in this
    kill environment and tempo sum; a decider adds the fitted e3."""
    q = dur.get("resid_q") or DEFAULT_DURATION["resid_q"]
    mu = (float(dur.get("a", DEFAULT_DURATION["a"])) + float(dur.get("b", 0.0)) * float(edge_winner)
          + float(dur.get("c", 0.0)) * float(env) + float(dur.get("t", 0.0)) * float(tempo)
          + (float(dur.get("e3", 0.0)) if decider else 0.0))
    w = 1.0 / len(q)
    return [(math.exp(mu + e), w) for e in q]


# ── positions ────────────────────────────────────────────────────────────────
def position(rows, n: int = POS_WINDOW) -> dict:
    """The player's position: the most common role over his newest n games
    (ties: the newer one). rows newest first."""
    ps = [r.get("pos") for r in rows[:n] if r.get("pos") in POSITIONS]
    if not ps:
        return {"pos": None, "share": None, "n": 0}
    c = Counter(ps)
    top = max(c.values())
    best = next(p for p in ps if c[p] == top)
    return {"pos": best, "share": round(top / len(ps), 3), "n": len(ps)}


def minutes(r) -> float:
    d = r.get("duration_min")
    return float(d) if isinstance(d, (int, float)) and d > 0 else None


M_REF = 32.0             # the reference game length (development-period tier-1 mean ~32 minutes)
LV_BIN = 0.02            # env bucket width for the curve fits


def fit_count_curve(buckets: dict, m_ref: float = M_REF) -> dict:
    """Poisson regression y ~ exp(a + beta * log(m / m_ref) + kappa * env) from
    weighted buckets {(minute, env): [sum_w_y, sum_w]} (Newton). Returns
    {"A" = exp(a): the expected count of an m_ref-minute game at env 0,
    "beta", "kappa", "n"}."""
    import numpy as np
    items = [((m, lv), yn) for (m, lv), yn in buckets.items() if m > 0 and yn[1] > 0]
    if not items:
        return {"A": None, "beta": 1.0, "kappa": 0.0, "n": 0}
    x1 = np.array([math.log(m / m_ref) for (m, _), _ in items])
    x2 = np.array([lv for (_, lv), _ in items], dtype=float)
    y = np.array([yn[0] for _, yn in items])
    n = np.array([yn[1] for _, yn in items])
    N, Y = float(n.sum()), float(y.sum())
    if N < 30 or Y <= 0:
        return {"A": (Y / N) if N else None, "beta": 1.0, "kappa": 0.0, "n": N}
    X = np.column_stack([np.ones_like(x1), x1, x2])
    k = 3 if float(np.ptp(x2)) > 1e-9 else 2
    X = X[:, :k]
    th = np.zeros(k)
    th[0], th[1] = math.log(Y / N), 1.0
    for _ in range(50):
        mu = n * np.exp(np.clip(X @ th, -30, 30))
        g = X.T @ (y - mu)
        H = (X * mu[:, None]).T @ X
        try:
            step = np.linalg.solve(H, g)
        except np.linalg.LinAlgError:
            break
        th = th + step
        if float(np.abs(step).sum()) < 1e-9:
            break
    kappa = float(th[2]) if k == 3 else 0.0
    return {"A": math.exp(float(th[0])), "beta": max(-0.5, min(2.5, float(th[1]))),
            "kappa": max(-3.0, min(3.0, kappa)), "n": N}


def position_refs(rows, stats=STATS, m_ref: float = M_REF, hi_iso: str = None, hl_days: float = None,
                  use_lv: bool = True) -> dict:
    """What a position produces, by stat and result, over the rows (each row
    at its own game's role):
        {pos: {stat: {"W": {"A", "beta", "kappa", "n", "rate"}, "L": {...}, "n"}}}
    Rows carry "lv", their game's kill environment. With hl_days each row is
    weighted 0.5^(age / hl_days) before hi_iso. Plus "_all" (every position)
    and "minutes" (mean game length)."""
    acc = defaultdict(lambda: defaultdict(lambda: {"W": defaultdict(lambda: [0.0, 0.0]),
                                                   "L": defaultdict(lambda: [0.0, 0.0])}))
    tot = defaultdict(lambda: defaultdict(lambda: {"W": [0.0, 0.0], "L": [0.0, 0.0]}))
    mins = []
    for r in rows:
        m = minutes(r)
        if m is None or r.get("won") is None:
            continue
        lv = r.get("lv") if use_lv else 0.0
        if lv is None:
            continue
        w = _age_weight(r["date"], hi_iso, hl_days) if (hl_days and hi_iso and r.get("date")) else 1.0
        mins.append(m)
        side = "W" if r["won"] else "L"
        key_b = (max(10, min(70, int(round(m)))), round(lv / LV_BIN) * LV_BIN if use_lv else 0.0)
        for key in (r.get("pos"), "_all"):
            if key is None:
                continue
            for s in stats:
                v = r.get(s)
                if not isinstance(v, (int, float)):
                    continue
                b = acc[key][s][side][key_b]
                b[0] += w * v
                b[1] += w
                t = tot[key][s][side]
                t[0] += w * v
                t[1] += w * m
    out = {}
    for key, d in acc.items():
        out[key] = {}
        for s, sides in d.items():
            ent = {"n": 0}
            for side in ("W", "L"):
                fit = fit_count_curve(sides[side], m_ref)
                y, mm = tot[key][s][side]
                fit["rate"] = (y / mm) if mm else None
                ent[side] = fit
                ent["n"] += fit["n"]
            out[key][s] = ent
    out["minutes"] = statistics.fmean(mins) if mins else M_REF
    out["m_ref"] = m_ref
    return out


_FALLBACK_A = {"kills": 2.5, "deaths": 2.5, "assists": 5.5}


def ref_curve(refs: dict, pos, stat: str, side: str) -> tuple:
    """(A, beta, kappa) for a position, stat and result; the all-positions
    curve when the position has none."""
    refs = refs or {}
    for key in (pos, "_all"):
        c = ((refs.get(key) or {}).get(stat) or {}).get(side) or {}
        if c.get("A"):
            return float(c["A"]), float(c.get("beta", 1.0)), float(c.get("kappa", 0.0))
    return _FALLBACK_A.get(stat, 2.5), 1.0, 0.0


def expected_count(curve: tuple, m: float, m_ref: float = M_REF, lv: float = 0.0) -> float:
    A, beta, kappa = curve
    return A * (max(1.0, m) / m_ref) ** beta * math.exp(kappa * (lv or 0.0))


# ── a player's rates ─────────────────────────────────────────────────────────
def rate_profile(rows, stat: str, refs: dict, pos=None, half_life: float = HALF_LIFE,
                 k_level: float = K_LEVEL, k_split: float = K_SPLIT) -> dict:
    """His expected `stat` count on a won and on a lost game.

    rows: his prior games, newest first. Each game is weighted 0.5^(i / H)
    (i = games ago). Against what his position would produce in the same
    games — e_i = A(pos, result_i) x (minutes_i / m_ref)^beta(...) x
    exp(kappa x env_i), each game in its own kill environment:
        level   l  = (O + k_level * e) / (E + k_level * e)
                     — his output over his position's, shrunk to 1 by k_level
                       pseudo-games (e = the expected count of one game);
        split   fW = (O_W + k_split * eW * l) / (E_W + k_split * eW)
                     — his won-game ratio shrunk to his level, same for lost.
    Returns A_W = fW x A(pos, W), A_L = fL x A(pos, L) (his expected count in
    an m_ref-minute win / loss at env 0) and the position's elasticities. A
    dominant team's player with few losses keeps his own level in a loss
    instead of the league's."""
    pos = pos if pos is not None else position(rows)["pos"]
    m_ref = refs.get("m_ref") or M_REF
    cW, cL = ref_curve(refs, pos, stat, "W"), ref_curve(refs, pos, stat, "L")
    O = E = OW = EW = OL = EL = wsum = 0.0
    n = nW = nL = 0
    for r in rows:
        m = minutes(r)
        v = r.get(stat)
        if m is None or r.get("won") is None or not isinstance(v, (int, float)):
            continue
        w = 0.5 ** (n / half_life) if half_life else 1.0
        n += 1
        e = expected_count(cW if r["won"] else cL, m, m_ref, r.get("lv") or 0.0)
        O += w * v
        E += w * e
        wsum += w
        if r["won"]:
            OW += w * v
            EW += w * e
            nW += 1
        else:
            OL += w * v
            EL += w * e
            nL += 1
    eW, eL = cW[0], cL[0]
    e1 = (E / wsum) if wsum else 0.5 * (eW + eL)
    level = (O + k_level * e1) / (E + k_level * e1) if (E + k_level * e1) > 0 else 1.0
    fW = (OW + k_split * eW * level) / (EW + k_split * eW) if (EW + k_split * eW) > 0 else level
    fL = (OL + k_split * eL * level) / (EL + k_split * eL) if (EL + k_split * eL) > 0 else level
    return {"stat": stat, "pos": pos, "A_W": cW[0] * fW, "A_L": cL[0] * fL, "beta_W": cW[1], "beta_L": cL[1],
            "kappa_W": cW[2], "kappa_L": cL[2], "m_ref": m_ref, "level": level, "f_W": fW, "f_L": fL,
            "ref_A_W": cW[0], "ref_A_L": cL[0], "n": n, "n_W": nW, "n_L": nL}


def game_mean(prof: dict, won: bool, m: float, factor: float = 1.0, lv: float = 0.0) -> float:
    """His expected count on one game with a known result, length and kill
    environment."""
    s = "W" if won else "L"
    return (prof["A_" + s] * (max(1.0, m) / prof["m_ref"]) ** prof["beta_" + s]
            * math.exp(prof.get("kappa_" + s, 0.0) * (lv or 0.0)) * factor)


def opponent_factor_elo(r_opp: float, r_ref: float, gamma: float, clamp=(0.8, 1.25)) -> float:
    """f = exp(-gamma * (R_opp - R_ref) / 400), clamped."""
    if not gamma:
        return 1.0
    f = math.exp(-float(gamma) * (float(r_opp) - float(r_ref)) / 400.0)
    return max(clamp[0], min(clamp[1], f))


def ref_elo(rows, elo: EloBook, n: int = 60) -> float:
    """Mean effective rating of the opponents in his newest n games, each at
    the time of that game — what his rates were earned against."""
    rs = [elo.at(r.get("opponent"), r.get("date")) for r in rows[:n] if r.get("opponent")]
    return (sum(rs) / len(rs)) if rs else ELO_BASE


# ── context factors (fitted on residuals of known games) ─────────────────────
CTX_K = 300.0            # pseudo-mass (expected events) shrinking a context factor to 1
CONTEXTS = ("base", "dec3", "bo5", "inter")


def game_context(best_of, game_number, inter_league: bool) -> str:
    """The context a game is played in, for the per-minute rates (exclusive):
    'inter' — the two teams' home leagues differ (an international event);
    'dec3'  — game 3 of a domestic best-of-three (the decider);
    'bo5'   — any game of a domestic best-of-five (playoffs);
    'base'  — everything else (best-of-one, games 1-2 of a best-of-three)."""
    if inter_league:
        return "inter"
    if best_of == 3 and game_number == 3:
        return "dec3"
    if best_of == 5:
        return "bo5"
    return "base"


def fit_context_factors(resid: dict, lo_iso: str, hi_iso: str, k: float = CTX_K) -> dict:
    """{stat: {context: factor}} from residuals [(key, y, mu, date, context)]
    in [lo, hi): each context's actual / expected (mu = the model given the
    game's real result and length, no context factor) relative to the base
    context's, shrunk to 1 by k expected events. The base context is 1 by
    construction, so the main population's level is never moved."""
    out = {}
    for stat, rows in resid.items():
        acc = defaultdict(lambda: [0.0, 0.0])
        for row in rows:
            if len(row) < 5 or not (lo_iso <= row[3] < hi_iso) or not row[2]:
                continue
            a = acc[row[4]]
            a[0] += row[1]
            a[1] += row[2]
        yb, mb = acc.get("base", [0.0, 0.0])
        rb = (yb / mb) if mb > 0 else 1.0
        f = {"base": 1.0}
        for c in CONTEXTS[1:]:
            y, m = acc.get(c, [0.0, 0.0])
            f[c] = round((y / rb + k) / (m + k), 4) if rb > 0 else 1.0
        out[stat] = f
    return out


# ── dispersion and the shared series frailty ────────────────────────────────
DEFAULT_DISPERSION = {"kills": 1.25, "deaths": 1.05, "assists": 1.30}
DEFAULT_FRAILTY = {"kills": 0.03, "deaths": 0.02, "assists": 0.02}


def fit_dispersion(resid: list, min_pairs: int = 300) -> dict:
    """Method of moments on per-game residuals of known games (Dota 2's):
    resid = [(series_key, y, mu)];
        Cov(y1, y2) = s2 * mu1 * mu2          (two games of one series)
        Var(y)      = d * mu + s2 * mu^2."""
    by = defaultdict(list)
    for key, y, mu in resid:
        if mu and mu > 0:
            by[key].append((y, mu))
    num = den = 0.0
    npairs = 0
    for gs in by.values():
        for i in range(len(gs)):
            for j in range(i + 1, len(gs)):
                (y1, m1), (y2, m2) = gs[i], gs[j]
                num += (y1 - m1) * (y2 - m2)
                den += m1 * m2
                npairs += 1
    s2 = max(0.0, num / den) if (den > 0 and npairs >= min_pairs) else None
    sq = sm = smm = 0.0
    n = 0
    for gs in by.values():
        for y, mu in gs:
            sq += (y - mu) ** 2
            sm += mu
            smm += mu * mu
            n += 1
    if not n or sm <= 0:
        return {"d": None, "s2": s2, "n": n, "pairs": npairs}
    d = (sq - (s2 or 0.0) * smm) / sm
    return {"d": round(max(1.0, d), 4), "s2": None if s2 is None else round(s2, 5), "n": n, "pairs": npairs,
            "d_nofrailty": round(max(1.0, sq / sm), 4),
            "bias": round(sum(y for gs in by.values() for y, _ in gs) / sm, 4)}


# ── series values (hit rates, the L10 baseline) ──────────────────────────────
def series_values(rows, market: str) -> list:
    """Per series, the market's value: maps 1-2 summed, map 3, or map 1.
    Series missing a needed game are left out. Newest first:
    [{series_id, date, opponent, value}]."""
    stat, nums = MARKET_STAT[market]
    by = defaultdict(dict)
    meta = {}
    for r in rows:
        sid, num = r.get("series_id"), r.get("game_number")
        if not sid or num not in nums or not isinstance(r.get(stat), (int, float)):
            continue
        by[sid][num] = r[stat]
        d = meta.setdefault(sid, {"date": r.get("date") or "", "opponent": r.get("opponent")})
        if (r.get("date") or "") < d["date"]:
            d["date"] = r.get("date")
    out = []
    for sid, vals in by.items():
        if all(n in vals for n in nums):
            out.append({"series_id": sid, "date": meta[sid]["date"], "opponent": meta[sid]["opponent"],
                        "value": sum(vals[n] for n in nums)})
    out.sort(key=lambda x: x["date"], reverse=True)
    return out


def game_values(rows, stat: str) -> list:
    """Per game, newest first (the single-game baseline for maps 1 and 3)."""
    return [{"series_id": r.get("series_id"), "date": r.get("date") or "", "opponent": r.get("opponent"),
             "value": r[stat]} for r in rows if isinstance(r.get(stat), (int, float))]


def baseline_values(rows, market: str) -> list:
    """What a member's L10 reads for this market: maps-1-2 sums per series;
    for a single map (map 1, map 3), the player's single games (a map-3
    history is a decider history — too thin for an L10)."""
    if market in ("kills_m3", "kills_m1"):
        return game_values(rows, "kills")
    return series_values(rows, market)


def hits(rows, market: str, line: float, n: int = None, opponent=None) -> dict:
    vals = baseline_values(rows, market)
    if opponent is not None:
        vals = [v for v in vals if v["opponent"] == opponent]
    if n:
        vals = vals[:int(n)]
    over = sum(1 for v in vals if v["value"] > line)
    push = sum(1 for v in vals if v["value"] == line)
    under = len(vals) - over - push
    settled = len(vals) - push
    return {"market": market, "line": line, "n": len(vals), "over": over, "under": under, "push": push,
            "rate": (over / settled) if settled else None, "values": [v["value"] for v in vals]}
