"""
What the Dota 2 model needs, computed from stored per-game rows.

PURE FUNCTIONS OVER ROW DICTS (store.player_games / store.games shapes), so
every number here is testable without a database. Production (service.py)
and the walk-forward backtest (backtest.py) call the same functions.

WHY THESE INPUTS (each a Dota-specific choice; numbers from the stored pro
games of the development period, 2026-01-20 to 2026-09-28):
  by RESULT               The result swings everything: a winner's kills per
                          minute are 1.5-1.95x a loser's (by position), a
                          loser's deaths 1.5-2x a winner's, assists 1.85x.
  LENGTH, NOT LINEAR      Counts grow with game length, but NOT in proportion,
                          and differently by result: a stomp is kill-dense for
                          the winner and kill-poor for the loser, a long game
                          is close. A position 1's kills on a win grow like
                          minutes^0.45, on a loss like minutes^1.65; a
                          position 5's kills on a win barely grow at all. So
                          a game's expected count is
                              level x A(pos, result) x (minutes / m_ref)^beta(pos, result)
                          with A and beta fitted by Poisson regression per
                          position, stat and result (position_refs).
  POSITION 1-5            Farm priority decides who gets the kills: positions
                          1 and 2 take 26-28% of their team's kills, position
                          5 about 10%, who dies and assists more. The
                          position is the mode of the player's per-game
                          positions (store.game_positions: GPM order, lanes
                          when parsed); his level shrinks toward his
                          position's, never toward the league's.
  LEVEL OF PLAY           Lower-level Dota is a bloodier, shorter game:
                          best-of-three games run a median 39.4 minutes in
                          OpenDota's "professional" leagues (44.7 at TI)
                          against 30.8 in its "excluded" ones, at 1.40 kills a
                          minute (both teams) against 1.90. The curves carry
                          it continuously: every game's expected count has a
                          factor exp(kappa x mean rating), the two teams' mean
                          pre-game Elo (position_refs). Curves split by tier
                          label were tried first and dropped: players whose
                          history was mostly tier 3 came out 15-17% low in
                          tier 1-2 games (tier_refs keeps the split as an
                          option, off).
  STRENGTH = GAME ELO     Walk-forward over games (EloBook, as CS2's over
                          maps), across all tiers. Never OpenDota's or
                          anyone's CURRENT ranking: in a backtest that leaks
                          the future.
  DURATION                From the strength gap: stomps are short. log(minutes)
                          = a + b x (winner's Elo edge) + residual, the
                          residual's empirical quantiles as scenarios, fitted
                          on tier 1-2 games.
  SERIES                  Games in one series share a strength (sweeps are
                          more common than independent games predict) and a
                          player's form (a shared multiplicative frailty):
                          fit_sweep_sigma / fit_dispersion measure both.
  HEROES                  Unknown before the draft: not used.
"""
from __future__ import annotations

import bisect
import math
import statistics
from collections import Counter, defaultdict

STATS = ("kills", "deaths", "assists")
PRO_TIERS = ("premium", "professional")
TIER_GROUP = {"premium": "pro", "professional": "pro", "excluded": "t3"}


def tier_group(tier) -> str:
    return TIER_GROUP.get(tier or "", "pro")
MARKET_STAT = {"kills_m12": ("kills", (1, 2)), "kills_m3": ("kills", (3,)),
               "assists_m12": ("assists", (1, 2)), "deaths_m12": ("deaths", (1, 2))}
POSITIONS = (1, 2, 3, 4, 5)

POS_WINDOW = 30          # newest games whose positions decide a player's position
MAX_RATE_GAMES = 400     # newest games read for a rate (0.5^(400/20): older weights are nil)
K_LEVEL = 8.0            # pseudo-games at his position's rates (level shrinkage)
K_SPLIT = 12.0           # pseudo-games pulling his won/lost ratio to his position's
HALF_LIFE = 20.0         # games: exponential decay of a player's history (development period:
                         # 20 beat 40 on every market's MAE; 40 left a +4% drift in his level)
# The opponent factor, mirrored from esports/cs2 (ELO_OPP_GAMMA = 0.30): given the
# result, an opponent stronger than the ones his rates were earned against pulls
# kills and assists down and deaths up. Confirmed, not tuned, on the development
# period (deaths MAE 3.552 -> 3.485, hit 58.2% -> 59.9%).
OPP_GAMMA = {"kills": 0.30, "assists": 0.30, "deaths": -0.30}
LOOKBACK_DAYS = 365
REF_DAYS = 120           # position reference rates: trailing window
DUR_DAYS = 150           # duration model: trailing window
DUR_HL_DAYS = 30.0       # duration model: recency half-life (games grew longer through 2026)
DUR_BINS = 8             # equal-probability duration scenarios per result


# ── strength: a walk-forward game Elo ───────────────────────────────────────
# K chosen on the development period by the log-loss of the next game's
# result (K 8-56 x K_new 16-84 tried; K=16 / K_new=32 best, 0.6771 vs 0.6805
# at CS2's 32/48). Dota results are noisy: even the best Elo is over-confident
# (tau ~0.84 on the development period), so p_game scales its logit by tau.
ELO_BASE = 1500.0
ELO_K = 16.0
ELO_K_NEW = 32.0
ELO_NEW_GAMES = 12


class EloBook:
    """Ratings over time from finished games. `feed(games)` replays them in
    time order; `at(team, iso)` is the team's rating BEFORE `iso` (the base
    before its first game). Pure Python, no store access."""

    def __init__(self, k: float = ELO_K, k_new: float = ELO_K_NEW, new_games: int = ELO_NEW_GAMES,
                 base: float = ELO_BASE):
        self.k, self.k_new, self.new_games, self.base = k, k_new, new_games, base
        self.now = {}
        self.n = defaultdict(int)
        self.line = defaultdict(list)       # team -> [(iso, rating_after)]
        self.log = []                       # (iso, team_a, team_b, p_a_before, a_won)

    def feed(self, games) -> "EloBook":
        rows = [g for g in games if g.get("radiant_team_id") and g.get("dire_team_id")
                and g.get("radiant_win") is not None and g.get("start")
                and g.get("radiant_team_id") != g.get("dire_team_id")]
        rows.sort(key=lambda g: (g["start"], g.get("id") or 0))
        for g in rows:
            a, b = g["radiant_team_id"], g["dire_team_id"]
            ra, rb = self.now.get(a, self.base), self.now.get(b, self.base)
            ea = 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))
            sa = 1.0 if g["radiant_win"] else 0.0
            ka = self.k_new if self.n[a] < self.new_games else self.k
            kb = self.k_new if self.n[b] < self.new_games else self.k
            ra2, rb2 = ra + ka * (sa - ea), rb + kb * ((1.0 - sa) - (1.0 - ea))
            t = g["start"]
            self.log.append((t, a, b, ea, sa))
            self.now[a], self.now[b] = ra2, rb2
            self.n[a] += 1
            self.n[b] += 1
            self.line[a].append((t, ra2))
            self.line[b].append((t, rb2))
        return self

    def at(self, team, iso: str = None) -> float:
        if team is None:
            return self.base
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

    def games_before(self, team, iso: str = None) -> int:
        ln = self.line.get(team) or []
        if iso is None:
            return len(ln)
        return bisect.bisect_left([t for t, _ in ln], iso)


def elo_edge(r_team: float, r_opp: float) -> float:
    """The Elo edge in log10-odds units: (R_team - R_opp) / 400."""
    return (float(r_team) - float(r_opp)) / 400.0


def p_game(r_team: float, r_opp: float, tau: float = 1.0) -> float:
    """P(team wins one game): the Elo expectation, its logit scaled by tau
    (fit_tau: tau < 1 when the ratings are over-confident)."""
    x = math.log(10.0) * elo_edge(r_team, r_opp) * float(tau)
    return 1.0 / (1.0 + math.exp(-x))


def fit_tau(elo: EloBook, lo_iso: str, hi_iso: str, min_games: int = 200) -> float:
    """Logistic slope of game results on the Elo logit (no intercept: the
    radiant/dire labelling is arbitrary) over games in [lo, hi). 1.0 when
    there are too few."""
    xs, ys = [], []
    for t, a, b, ea, sa in elo.log:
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


# ── series strength correlation (sweeps) ─────────────────────────────────────
GH5 = [(-2.0201828704560856, 0.019953242059045913), (-0.9585724646138185, 0.39361932315223950),
       (0.0, 0.94530872048294190), (0.9585724646138185, 0.39361932315223950),
       (2.0201828704560856, 0.019953242059045913)]
_SQRT_PI = math.sqrt(math.pi)


def logitnormal_nodes(p_marg: float, sigma: float):
    """[(p_j, w_j)]: a series-level game-win chance drawn logit-normally with
    sd `sigma`, its centre chosen so the MARGINAL single-game chance stays
    p_marg (Gauss-Hermite, 5 nodes). sigma = 0 -> [(p_marg, 1)]."""
    p_marg = min(0.995, max(0.005, float(p_marg)))
    if not sigma or sigma <= 1e-6:
        return [(p_marg, 1.0)]
    zs = _ZS
    lp = math.log(p_marg / (1.0 - p_marg))
    m = lp * math.sqrt(1.0 + 0.346 * sigma * sigma)      # the probit-logit approximation, then Newton
    for _ in range(8):
        f = d = 0.0
        for z, w in zs:
            p = 1.0 / (1.0 + math.exp(-(m + sigma * z)))
            f += w * p
            d += w * p * (1.0 - p)
        if d <= 1e-12:
            break
        step = (f - p_marg) / d
        m -= step
        if abs(step) < 1e-10:
            break
    return [(1.0 / (1.0 + math.exp(-(m + sigma * z))), w) for z, w in zs]


_ZS = [(math.sqrt(2.0) * x, w / math.sqrt(math.pi)) for x, w in GH5]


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
TEMPO_N = 15             # a team's newest games behind its tempo
TEMPO_MIN = 3


def duration_x(game: dict, elo: EloBook):
    """(winner's Elo edge, the two teams' mean rating in units of 400 above
    the base, log minutes) for a finished game, ratings BEFORE it; None
    without both teams or a length."""
    t = game.get("start")
    a, b = game.get("radiant_team_id"), game.get("dire_team_id")
    if not t or not a or not b or not game.get("duration") or game.get("radiant_win") is None:
        return None
    ra, rb = elo.at(a, t), elo.at(b, t)
    xw = elo_edge(ra, rb) if game["radiant_win"] else elo_edge(rb, ra)
    me = (0.5 * (ra + rb) - ELO_BASE) / 400.0
    return xw, me, math.log(max(10.0, game["duration"] / 60.0))


def _ols(X, y, w=None):
    """(Weighted) least squares by the normal equations (k <= 5: plain
    Gaussian elimination)."""
    k = len(X[0])
    w = w or [1.0] * len(X)
    A = [[sum(ww * r[i] * r[j] for r, ww in zip(X, w)) for j in range(k)] for i in range(k)]
    v = [sum(ww * r[i] * yy for r, yy, ww in zip(X, y, w)) for i in range(k)]
    for i in range(k):                                   # elimination with partial pivoting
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
    return (game.get("series_type") == 1 and game.get("game_number") == 3) or \
        (game.get("series_type") == 2 and game.get("game_number") == 5)


def _age_weight(iso: str, hi_iso: str, hl_days: float) -> float:
    if not hl_days:
        return 1.0
    try:
        a = _iso_ts(hi_iso) - _iso_ts(iso)
    except Exception:  # noqa: BLE001
        return 1.0
    return 0.5 ** (max(0.0, a) / 86400.0 / hl_days)


_TS_CACHE: dict = {}


def _iso_ts(iso: str) -> float:
    t = _TS_CACHE.get(iso)
    if t is None:
        import datetime as _dt
        t = _dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
        if len(_TS_CACHE) < 500000:
            _TS_CACHE[iso] = t
    return t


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


def fit_duration(games, elo: EloBook, lo_iso: str, hi_iso: str, bins: int = DUR_BINS,
                 min_games: int = 150, tiers=PRO_TIERS, hl_days: float = None, decider: bool = True) -> dict:
    """The length of a tier 1-2 game, fitted on the games in [lo, hi):

        log(minutes) = a + b * x_w + c * mean_rating + t * (tempo_1 + tempo_2)
                       + e3 * decider + e

      x_w          the winner's Elo edge: a favourite's win is a stomp, an
                   upset a long game (b < 0);
      mean_rating  the two teams' mean rating, units of 400 above 1500:
                   stronger teams play longer games (development period:
                   +0.23 per unit, ~10% longer at the top);
      tempo        each team's mean residual over its newest TEMPO_N games
                   (from the model without tempo — a1, b1, c1): some teams
                   play long games (development: t ~ 0.27 on the sum);
      decider      game 3 of a BO3 (5 of a BO5) runs long (development: +9%
                   over the model against +2-4% for games 1-2);
      e            its `bins` equal-probability quantiles are the scenarios.
    With hl_days, each game is weighted 0.5^(age / hl_days): pro games grew
    ~0.6 minutes a month through 2026, and an unweighted 150-day window
    predicted games 2-5% too short. Ratings are each team's BEFORE that game."""
    rows = []
    for g in sorted((g for g in games if g.get("start") and lo_iso <= g["start"] < hi_iso), key=lambda g: g["start"]):
        if tiers and g.get("tier") not in tiers:
            continue
        x = duration_x(g, elo)
        if x is not None:
            rows.append((g, x, _age_weight(g["start"], hi_iso, hl_days)))
    if len(rows) < min_games:
        return dict(DEFAULT_DURATION)
    W = [w for _, _, w in rows]
    a1, b1, c1 = _ols([[1.0, x[0], x[1]] for _, x, _ in rows], [x[2] for _, x, _ in rows], W)
    hist = defaultdict(list)
    X, y = [], []
    for g, (xw, me, ld), _ in rows:
        ta, tb = g["radiant_team_id"], g["dire_team_id"]
        tempo = _tempo_of(hist[ta]) + _tempo_of(hist[tb])
        X.append([1.0, xw, me, tempo, 1.0 if (decider and is_decider(g)) else 0.0])
        y.append(ld)
        r1 = ld - (a1 + b1 * xw + c1 * me)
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


def team_tempo(dur: dict, team_games: list, elo: EloBook) -> float:
    """A team's tempo for the duration model: the mean residual (without
    tempo) of its newest TEMPO_N tier 1-2 games before the cut. team_games:
    its finished games, newest first."""
    rs = []
    for g in team_games:
        if len(rs) >= TEMPO_N:
            break
        x = duration_x(g, elo)
        if x is None:
            continue
        rs.append(x[2] - (float(dur.get("a1", dur.get("a", 3.66))) + float(dur.get("b1", dur.get("b", 0.0))) * x[0]
                          + float(dur.get("c1", dur.get("c", 0.0))) * x[1]))
    return (sum(rs) / len(rs)) if len(rs) >= TEMPO_MIN else 0.0


# tier 1-2, development period (2026-01-20 -> 09-28), the fit without tempo:
# a 39.6-minute median (BO2/BO3/BO5), a favourite's win shorter, stronger
# teams longer (replaced by the walk-forward fit)
DEFAULT_DURATION = {"a": 3.634, "b": -0.196, "c": 0.231, "t": 0.0,
                    "resid_q": [-0.45, -0.24, -0.12, -0.03, 0.06, 0.14, 0.24, 0.46], "n": 0, "median_min": 39.6}


def duration_scenarios(dur: dict, edge_winner: float, mean_rating: float = 0.0, tempo: float = 0.0,
                       decider: bool = False) -> list:
    """[(minutes, prob)] for a game whose winner has this Elo edge, between
    teams of this mean rating (units of 400 above 1500) and tempo sum; a
    decider (game 3 of a BO3) adds the fitted e3."""
    q = dur.get("resid_q") or DEFAULT_DURATION["resid_q"]
    mu = (float(dur.get("a", 3.634)) + float(dur.get("b", 0.0)) * float(edge_winner)
          + float(dur.get("c", 0.0)) * float(mean_rating) + float(dur.get("t", 0.0)) * float(tempo)
          + (float(dur.get("e3", 0.0)) if decider else 0.0))
    w = 1.0 / len(q)
    return [(math.exp(mu + e), w) for e in q]


# ── positions ────────────────────────────────────────────────────────────────
def position(rows, n: int = POS_WINDOW) -> dict:
    """The player's position: the most common per-game position over his
    newest n games (ties: the lower number). rows newest first."""
    ps = [r.get("pos_game") for r in rows[:n] if r.get("pos_game") in POSITIONS]
    if not ps:
        return {"pos": None, "share": None, "n": 0}
    c = Counter(ps)
    best = sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[0]
    return {"pos": best[0], "share": round(best[1] / len(ps), 3), "n": len(ps)}


def minutes(r) -> float:
    d = r.get("duration")
    return (d / 60.0) if isinstance(d, (int, float)) and d > 0 else None


M_REF = 34.0             # the reference game length (development-period mean 34.4 min)
MR_BIN = 0.05            # mean-rating bucket width (units of 400 Elo) for the curve fits
REF_HL_DAYS = 45.0       # recency half-life of the reference curves


def fit_count_curve(buckets: dict, m_ref: float = M_REF) -> dict:
    """Poisson regression y ~ exp(a + beta * log(m / m_ref) + kappa * mr) from
    weighted buckets {(minute, mr): [sum_w_y, sum_w]} (Newton). Returns
    {"A" = exp(a): the expected count of an m_ref-minute game between teams of
    mean rating 1500, "beta", "kappa", "n"}."""
    import numpy as np
    items = [((m, mr), yn) for (m, mr), yn in buckets.items() if m > 0 and yn[1] > 0]
    if not items:
        return {"A": None, "beta": 1.0, "kappa": 0.0, "n": 0}
    x1 = np.array([math.log(m / m_ref) for (m, _), _ in items])
    x2 = np.array([mr for (_, mr), _ in items], dtype=float)
    y = np.array([yn[0] for _, yn in items])
    n = np.array([yn[1] for _, yn in items])
    N, Y = float(n.sum()), float(y.sum())
    if N < 30 or Y <= 0:
        return {"A": (Y / N) if N else None, "beta": 1.0, "kappa": 0.0, "n": N}
    X = np.column_stack([np.ones_like(x1), x1, x2])
    k = 3 if float(np.ptp(x2)) > 1e-9 else 2                 # no spread in mr: fit (a, beta) only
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
                  use_mr: bool = True) -> dict:
    """What a position produces, by stat and result, over the rows (each row
    at its own game's position):
        {pos: {stat: {"W": {"A", "beta", "kappa", "n", "rate"}, "L": {...}, "n"}}}
    A = the expected count of an m_ref-minute game between teams of mean
    rating 1500, beta = its length elasticity, kappa = its mean-rating
    elasticity (fit_count_curve: lower-level Dota is bloodier — rows carry
    "mr", the two teams' mean rating in units of 400 above 1500), rate = the
    plain per-minute rate (shown). With hl_days each row is weighted
    0.5^(age / hl_days) before hi_iso. Plus "_all" (every position) and
    "minutes" (mean game length)."""
    acc = defaultdict(lambda: defaultdict(lambda: {"W": defaultdict(lambda: [0.0, 0.0]),
                                                   "L": defaultdict(lambda: [0.0, 0.0])}))
    tot = defaultdict(lambda: defaultdict(lambda: {"W": [0.0, 0.0], "L": [0.0, 0.0]}))
    mins = []
    for r in rows:
        m = minutes(r)
        if m is None or r.get("won") is None:
            continue
        mr = r.get("mr") if use_mr else 0.0
        if mr is None:
            continue
        w = _age_weight(r["date"], hi_iso, hl_days) if (hl_days and hi_iso and r.get("date")) else 1.0
        mins.append(m)
        side = "W" if r["won"] else "L"
        key_b = (max(10, min(80, int(round(m)))), round(mr / MR_BIN) * MR_BIN if use_mr else 0.0)
        for key in (r.get("pos_game"), "_all"):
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


def tier_refs(rows, m_ref: float = M_REF, min_rows: int = 2000, hi_iso: str = None,
              hl_days: float = REF_HL_DAYS, use_mr: bool = True, tiered: bool = False) -> dict:
    """position_refs per tier group: {"pro": ..., "t3": ..., "_pool": ...}; a
    group with fewer than min_rows rows falls back to the pooled curves
    (tiered=False: every group is the pooled curves)."""
    kw = {"m_ref": m_ref, "hi_iso": hi_iso, "hl_days": hl_days, "use_mr": use_mr}
    out = {"_pool": position_refs(rows, **kw), "m_ref": m_ref, "tiered": True}
    groups = defaultdict(list)
    for r in rows:
        groups[tier_group(r.get("tier"))].append(r)
    for g in ("pro", "t3"):
        rr = groups.get(g) or []
        out[g] = position_refs(rr, **kw) if (tiered and len(rr) >= min_rows) else out["_pool"]
        out[g + "_rows"] = len(rr)
    return out


_FALLBACK_A = {"kills": 4.0, "deaths": 4.0, "assists": 9.0}


def ref_curve(refs: dict, pos, stat: str, side: str) -> tuple:
    """(A, beta, kappa) for a position, stat and result; the all-positions
    curve when the position has none."""
    refs = refs or {}
    for key in (pos, "_all"):
        c = ((refs.get(key) or {}).get(stat) or {}).get(side) or {}
        if c.get("A"):
            return float(c["A"]), float(c.get("beta", 1.0)), float(c.get("kappa", 0.0))
    return _FALLBACK_A.get(stat, 4.0), 1.0, 0.0


def expected_count(curve: tuple, m: float, m_ref: float = M_REF, mr: float = 0.0) -> float:
    A, beta, kappa = curve
    return A * (max(1.0, m) / m_ref) ** beta * math.exp(kappa * (mr or 0.0))


# ── a player's rates ─────────────────────────────────────────────────────────
def rate_profile(rows, stat: str, refs: dict, pos=None, half_life: float = HALF_LIFE,
                 k_level: float = K_LEVEL, k_split: float = K_SPLIT, target: str = "pro") -> dict:
    """His expected `stat` count on a won and on a lost game.

    rows: his prior games, newest first. Each game is weighted 0.5^(i / H)
    (i = games ago). Against what his position would produce in the same
    games — e_i = A(tier_i, pos, result_i) x (minutes_i / m_ref)^beta(...),
    with the curves of that game's own tier group (refs from tier_refs; a
    plain position_refs dict is one group):
        level   l  = (O + k_level * e) / (E + k_level * e)
                     — his output over his position's, shrunk to 1 by k_level
                       pseudo-games (e = the expected count of one game);
        split   fW = (O_W + k_split * eW * l) / (E_W + k_split * eW)
                     — his won-game ratio shrunk to his level, same for lost.
    Returns A_W = fW x A(target, pos, W), A_L = fL x A(target, pos, L) (his
    expected count in an m_ref-minute win / loss in the target tier) and the
    position's length elasticities. A dominant team's player with few losses
    keeps his own level in a loss instead of the league's."""
    pos = pos if pos is not None else position(rows)["pos"]
    m_ref = refs.get("m_ref") or M_REF
    tiered = bool(refs.get("tiered"))
    curves = {}

    def curve(group, side):
        k = (group, side)
        if k not in curves:
            curves[k] = ref_curve(refs.get(group) if tiered else refs, pos, stat, side)
        return curves[k]
    cW, cL = curve(target, "W"), curve(target, "L")
    O = E = OW = EW = OL = EL = wsum = 0.0
    n = nW = nL = 0
    for r in rows:
        m = minutes(r)
        v = r.get(stat)
        if m is None or r.get("won") is None or not isinstance(v, (int, float)):
            continue
        w = 0.5 ** (n / half_life) if half_life else 1.0
        n += 1
        g = tier_group(r.get("tier")) if tiered else target
        e = expected_count(curve(g, "W" if r["won"] else "L"), m, m_ref, r.get("mr") or 0.0)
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


def game_mean(prof: dict, won: bool, m: float, factor: float = 1.0, mr: float = 0.0) -> float:
    """His expected count on one game with a known result, length and the
    two teams' mean rating (units of 400 above 1500)."""
    s = "W" if won else "L"
    return (prof["A_" + s] * (max(1.0, m) / prof["m_ref"]) ** prof["beta_" + s]
            * math.exp(prof.get("kappa_" + s, 0.0) * (mr or 0.0)) * factor)


def opponent_factor_elo(r_opp: float, r_ref: float, gamma: float, clamp=(0.8, 1.25)) -> float:
    """An opponent stronger than the ones his rates were earned against pulls
    a kill / assist rate down (gamma > 0) and a death rate up (gamma < 0):
    f = exp(-gamma * (R_opp - R_ref) / 400)."""
    if not gamma:
        return 1.0
    f = math.exp(-float(gamma) * (float(r_opp) - float(r_ref)) / 400.0)
    return max(clamp[0], min(clamp[1], f))


def ref_elo(rows, elo: EloBook, n: int = 60) -> float:
    """Mean rating of the opponents in his newest n games, each at the time
    of that game — what his rates were earned against."""
    rs = [elo.at(r.get("opponent_id"), r.get("date")) for r in rows[:n] if r.get("opponent_id")]
    return (sum(rs) / len(rs)) if rs else ELO_BASE


# ── dispersion and the shared series frailty ────────────────────────────────
# Starting values for the backtest's first refits, before enough residuals
# exist (production reads model.DISPERSION / FRAILTY, fitted).
DEFAULT_DISPERSION = {"kills": 1.35, "deaths": 1.10, "assists": 1.45}
DEFAULT_FRAILTY = {"kills": 0.03, "deaths": 0.02, "assists": 0.02}


def fit_dispersion(resid: list, min_pairs: int = 300) -> dict:
    """Method of moments on per-game residuals of known games.

    resid = [(series_key, y, mu)], mu = his rate on that result x that
    game's real length x factors (what the model would have said had it known
    the result and the length). With a shared multiplicative frailty u
    (mean 1, variance s2) across a series' games and NB1 noise (variance =
    d x mean) inside a game:
        Cov(y1, y2) = s2 * mu1 * mu2          (two games of one series)
        Var(y)      = d * mu + s2 * mu^2
    so s2 = sum (y1-mu1)(y2-mu2) / sum mu1 mu2 over within-series pairs, and
    d = (sum (y-mu)^2 - s2 * sum mu^2) / sum mu."""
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


# ── the league level correction (meta shifts) ────────────────────────────────
# The position curves are recency-weighted (REF_HL_DAYS 45) and so lag a
# league-wide shift: a patch that makes games bloodier or calmer moves every
# player's output for weeks before the curves catch up (early October 2026 ran
# ~5% under on assists, report.md). The correction is the league's recent
# output over what the model expected given the real results and lengths (the
# walk-forward residuals), shrunk on the log scale:
#     m(stat) = (sum y / sum mu over [t - window, t - settle)) ** alpha(stat)
# Chosen on the development period only (analysis/dota2_backtest/report.md):
# the trailing bias does NOT predict the next week's for kills (alpha 0 beat
# every alpha > 0 at every window), modestly for assists (28 days, alpha 0.5:
# the next week's squared log bias 19.4 -> 17.7 e-4) and deaths (alpha 0.25).
LEVEL_MIN_GAMES = 500


def level_multipliers(resid: dict, at_iso: str, window_days: float, alpha: dict, settle_days: float = 0.25,
                      min_games: int = LEVEL_MIN_GAMES) -> dict:
    """{stat: m} from resid = {stat: [(key, y, mu, game_iso)]} (appended in
    roughly time order: series by start, their games a few hours apart). 1.0
    for a stat with alpha 0, without a window, or with fewer than min_games
    residuals in the window."""
    out = {s: 1.0 for s in STATS}
    if not window_days or not resid:
        return out
    import datetime as _dt
    at = _dt.datetime.fromisoformat(at_iso.replace("Z", "+00:00"))
    hi = (at - _dt.timedelta(days=settle_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    lo = (at - _dt.timedelta(days=window_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    stop = (at - _dt.timedelta(days=window_days + 2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for s in STATS:
        a = float((alpha or {}).get(s) or 0.0)
        if not a:
            continue
        sy = sm = 0.0
        n = 0
        for _key, y, mu, d in reversed(resid.get(s) or []):
            if d < stop:
                break
            if lo <= d < hi and mu and mu > 0:
                sy += y
                sm += mu
                n += 1
        if n >= min_games and sm > 0 and sy > 0:
            out[s] = (sy / sm) ** a
    return out


# ── series values (hit rates, the L10 baseline) ──────────────────────────────
def series_values(rows, market: str) -> list:
    """Per series, the market's value: maps 1-2 summed (kills_m12 / assists_m12
    / deaths_m12), or map 3 (kills_m3). Series missing a needed game are
    left out. Newest first: [{series_id, date, opponent_id, value}]."""
    stat, nums = MARKET_STAT[market]
    by = defaultdict(dict)
    meta = {}
    for r in rows:
        sid, num = r.get("series_id"), r.get("game_number")
        if not sid or num not in nums or not isinstance(r.get(stat), (int, float)):
            continue
        by[sid][num] = r[stat]
        d = meta.setdefault(sid, {"date": r.get("date") or "", "opponent_id": r.get("opponent_id")})
        if (r.get("date") or "") < d["date"]:
            d["date"] = r.get("date")
    out = []
    for sid, vals in by.items():
        if all(n in vals for n in nums):
            out.append({"series_id": sid, "date": meta[sid]["date"], "opponent_id": meta[sid]["opponent_id"],
                        "value": sum(vals[n] for n in nums)})
    out.sort(key=lambda x: x["date"], reverse=True)
    return out


def game_values(rows, stat: str) -> list:
    """Per game, newest first (the single-game baseline for map 3)."""
    return [{"series_id": r.get("series_id"), "date": r.get("date") or "", "opponent_id": r.get("opponent_id"),
             "value": r[stat]} for r in rows if isinstance(r.get(stat), (int, float))]


def baseline_values(rows, market: str) -> list:
    """What a member's L10 reads for this market: maps-1-2 sums per series;
    for map 3, the player's single games (a map-3 history is a decider
    history — a third of his series — too thin for an L10)."""
    if market == "kills_m3":
        return game_values(rows, "kills")
    return series_values(rows, market)


def hits(rows, market: str, line: float, n: int = None, opponent_id=None) -> dict:
    vals = baseline_values(rows, market)
    if opponent_id is not None:
        vals = [v for v in vals if v["opponent_id"] == opponent_id]
    if n:
        vals = vals[:int(n)]
    over = sum(1 for v in vals if v["value"] > line)
    push = sum(1 for v in vals if v["value"] == line)
    under = len(vals) - over - push
    settled = len(vals) - push
    return {"market": market, "line": line, "n": len(vals), "over": over, "under": under, "push": push,
            "rate": (over / settled) if settled else None, "values": [v["value"] for v in vals]}
