"""
What the Valorant model needs, computed from stored per-map rows.

PURE FUNCTIONS OVER ROW DICTS (the shape store.player_maps returns), so every
number here is testable without a database. Every choice is catered to how a
Valorant map is played; the WHY sits next to each piece.

KILLS ARE EARNED ROUND BY ROUND, AND A WON ROUND IS WORTH MORE THAN A LOST ONE.
A team that wins a round usually kills four or five of the other side; the
side that loses it kills two or three. So a player's kills on a map are
modelled as

    kills ~ level x ( w_role x rounds his team WON + l_role x rounds it LOST )

with w and l the kills per won / lost round of his agent ROLE (duelists open
the site and frag far more than controllers; sentinels anchor and trade
less). This is the won-map / lost-map split done at the round level: a 13-3
win and a 13-11 win are different maps for a fragger (13 won rounds either
way, but 3 vs 11 lost ones), and so are a 13-11 loss and a 3-13 one. The
scoreline itself comes from the model (model.map_scorelines).

  role_rates       w, l per role from the population (Poisson fit, no
                   intercept), refitted walk-forward. Checked on the
                   development period: the linear form holds within 2% for
                   close, middling, stomped and overtime maps, won or lost;
                   total kills per round are flat across tiers (6.88-6.95) and
                   across the two teams' mean rating, so no tier term
  level            the player's kills against what his role would score on
                   the rounds he played (each map at the role he actually
                   played there), recency-weighted, shrunk toward 1
  role_mix         the roles of his newest maps — the agent is picked after
                   the veto, so the upcoming role is a mix, not a certainty
  EloBook          strength from results, a walk-forward map Elo with a
                   logit temperature tau (young ratings are over-confident),
                   never a current ranking (bo3's rank is TODAY's rank)
  series nodes     the two maps of a series share a strength (logit-normal,
                   sd sigma_series, from best-of-three sweep rates — the Dota
                   lesson that fixed maps 1-2 calibration); each map also gets
                   its own closeness draw (sd sigma_map, from scorelines)
  fit_dispersion   NB variance inside a map and a player frailty shared by a
                   series' maps, by method of moments on walk-forward residuals

BUILT, TESTED ON THE DEVELOPMENT PERIOD AND LEFT OFF (report.md):
  opponent_factor  the CS2 per-round opponent penalty (OPP_GAMMA = 0): the
                   scoreline already prices the opponent, and it double-counted
  map_factors      his level per map (USE_MAP_FACTOR = False): no measurable gain
  level_split      his own won-round / lost-round levels (k_split): worse
"""
from __future__ import annotations

import bisect
import math
from collections import defaultdict

ROLES = ("duelist", "initiator", "controller", "sentinel")
MARKET_STAT = {"kills_m1": ("kills", (1,)), "kills_m12": ("kills", (1, 2))}

# ── round-level kill rates by role ───────────────────────────────────────────
# Starting values (first refits / tests); production and the backtest refit
# them from the store.
DEFAULT_ROLE_RATES = {"duelist": {"w": 1.05, "l": 0.56}, "initiator": {"w": 0.93, "l": 0.47},
                      "controller": {"w": 0.88, "l": 0.44}, "sentinel": {"w": 0.90, "l": 0.46}}
RATE_DAYS = 180


def _num(r, k):
    v = r.get(k)
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def usable(r) -> bool:
    """A map row the model can learn from: kills, both round counts, a role."""
    return (_num(r, "kills") and _num(r, "team_rounds") and _num(r, "opp_rounds")
            and (r["team_rounds"] + r["opp_rounds"]) > 0)


def fit_poisson2(xs, ys, iters: int = 30):
    """y ~ Poisson(a x1 + b x2), no intercept, a, b > 0 (Newton on the
    log-likelihood). xs = [(x1, x2)]."""
    s1 = sum(x1 for x1, _ in xs) or 1.0
    s2 = sum(x2 for _, x2 in xs) or 1.0
    sy = sum(ys) or 1.0
    a = b = sy / (s1 + s2)
    for _ in range(iters):
        g1 = g2 = h11 = h12 = h22 = 0.0
        for (x1, x2), y in zip(xs, ys):
            mu = a * x1 + b * x2
            if mu <= 0:
                continue
            r = y / mu
            g1 += x1 * (r - 1.0)
            g2 += x2 * (r - 1.0)
            w = y / (mu * mu)
            h11 += w * x1 * x1
            h12 += w * x1 * x2
            h22 += w * x2 * x2
        det = h11 * h22 - h12 * h12
        if det <= 1e-12:
            break
        da = (h22 * g1 - h12 * g2) / det
        db = (h11 * g2 - h12 * g1) / det
        a, b = max(1e-3, a + da), max(1e-3, b + db)
        if abs(da) + abs(db) < 1e-9:
            break
    return a, b


def role_rates(rows, min_rows: int = 200) -> dict:
    """{role: {w, l, n}}: kills per won round and per lost round of each agent
    role, over the rows given (each at the role played on that map). Roles with
    too few rows keep the defaults."""
    by = defaultdict(list)
    for r in rows:
        if usable(r) and r.get("role") in ROLES:
            by[r["role"]].append(r)
    out = {}
    for role in ROLES:
        rr = by.get(role) or []
        if len(rr) < min_rows:
            out[role] = dict(DEFAULT_ROLE_RATES[role], n=len(rr))
            continue
        a, b = fit_poisson2([(r["team_rounds"], r["opp_rounds"]) for r in rr], [r["kills"] for r in rr])
        out[role] = {"w": round(a, 5), "l": round(b, 5), "n": len(rr)}
    return out


def mix_rates(mix: dict, rates: dict):
    """(w, l) of a role mix."""
    w = sum(p * rates[r]["w"] for r, p in mix.items() if r in rates)
    l = sum(p * rates[r]["l"] for r, p in mix.items() if r in rates)
    return w, l


def expected_kills(r, rates: dict, mix: dict = None) -> float:
    """Kills his role would score on this map's rounds (level 1, factor 1):
    at the role he played there, or at `mix` when the row has no role."""
    if not usable(r):
        return None
    if r.get("role") in rates:
        w, l = rates[r["role"]]["w"], rates[r["role"]]["l"]
    else:
        w, l = mix_rates(mix or {"initiator": 1.0}, rates)
    return w * r["team_rounds"] + l * r["opp_rounds"]


# ── the player's level, role mix, map factors ────────────────────────────────
HALF_LIFE = 20.0      # maps: his newest maps count most
# pseudo-maps of an average player of his role. 12, not 6: on the development
# period a player read at 0.9 beat his projection and one at 1.2 fell short
# with 6; 12 had the lower log-loss and MAE (analysis/val_backtest/report.md)
K_LEVEL = 12.0
K_MAP = 10.0          # pseudo-maps at his own level, per map
# The per-map factor is built and tested but OFF: on the development period it
# moved MAE and log-loss by nothing measurable (report.md), so production does
# not need team map pools.
USE_MAP_FACTOR = False
MAX_RATE_MAPS = 80
ROLE_N = 20           # his newest maps behind the role mix
ROLE_HL = 10.0


def _rw(i: int, hl: float) -> float:
    return 0.5 ** (i / hl) if hl else 1.0


def level(rows, rates: dict, half_life: float = HALF_LIFE, k_level: float = K_LEVEL,
          opp_adj=None, mix: dict = None) -> dict:
    """His level: kills / what his role would score on the same rounds, newest
    first (`rows` newest first), recency-weighted, shrunk toward 1 with
    k_level pseudo-maps. `opp_adj(row)` (optional) is the opponent factor that
    map was played at, so the level is measured against an average side; a row
    without a role is read at his role `mix`."""
    num = den = 0.0
    n = 0
    es = []
    for i, r in enumerate(rows[:MAX_RATE_MAPS]):
        e = expected_kills(r, rates, mix)
        if not e:
            continue
        if opp_adj is not None:
            e *= opp_adj(r)
        wt = _rw(i, half_life)
        num += wt * r["kills"]
        den += wt * e
        es.append(e)
        n += 1
    if not n:
        return {"level": 1.0, "raw": None, "n": 0, "e_bar": None}
    e_bar = sum(es) / len(es)
    lam = (num + k_level * e_bar) / (den + k_level * e_bar)
    return {"level": lam, "raw": (num / den) if den else None, "n": n, "e_bar": e_bar}


def fit_poisson2w(xs, ys, ws, iters: int = 25, start=(1.0, 1.0)):
    """Weighted y ~ Poisson(a x1 + b x2), no intercept, a, b > 0."""
    a, b = start
    for _ in range(iters):
        g1 = g2 = h11 = h12 = h22 = 0.0
        for (x1, x2), y, wt in zip(xs, ys, ws):
            mu = a * x1 + b * x2
            if mu <= 0:
                continue
            r = y / mu
            g1 += wt * x1 * (r - 1.0)
            g2 += wt * x2 * (r - 1.0)
            w = wt * y / (mu * mu)
            h11 += w * x1 * x1
            h12 += w * x1 * x2
            h22 += w * x2 * x2
        det = h11 * h22 - h12 * h12
        if det <= 1e-12:
            break
        da = (h22 * g1 - h12 * g2) / det
        db = (h11 * g2 - h12 * g1) / det
        a, b = max(0.2, min(3.0, a + da)), max(0.2, min(3.0, b + db))
        if abs(da) + abs(db) < 1e-7:
            break
    return a, b


def level_split(rows, rates: dict, lam: float, k_split: float, half_life: float = HALF_LIFE, opp_adj=None,
                mix: dict = None) -> tuple:
    """His own won-round and lost-round levels (a, b): kills ~ a x w_role x TR
    + b x l_role x OR over his maps, recency-weighted, each shrunk toward his
    overall level with k_split pseudo-maps — an entry duelist who dies first
    in lost rounds keeps a lower lost-round level than his role's."""
    xs, ys, ws = [], [], []
    ew = el = 0.0
    n = 0
    for i, r in enumerate(rows[:MAX_RATE_MAPS]):
        if not usable(r):
            continue
        if r.get("role") in rates:
            w, l = rates[r["role"]]["w"], rates[r["role"]]["l"]
        else:
            w, l = mix_rates(mix or {"initiator": 1.0}, rates)
        adj = opp_adj(r) if opp_adj is not None else 1.0
        xw, xl = w * r["team_rounds"] * adj, l * r["opp_rounds"] * adj
        xs.append((xw, xl))
        ys.append(r["kills"])
        ws.append(_rw(i, half_life))
        ew += xw
        el += xl
        n += 1
    if not n:
        return lam, lam
    ew, el = ew / n, el / n
    xs += [(k_split * ew, 0.0), (0.0, k_split * el)]       # the pseudo-maps at his overall level
    ys += [k_split * ew * lam, k_split * el * lam]
    ws += [1.0, 1.0]
    return fit_poisson2w(xs, ys, ws, start=(lam, lam))


def role_mix(rows, n: int = ROLE_N, half_life: float = ROLE_HL) -> dict:
    """{role: share} over his newest n maps, recency-weighted."""
    c = defaultdict(float)
    tot = 0.0
    j = 0
    for r in rows:
        if r.get("role") not in ROLES:
            continue
        wt = _rw(j, half_life)
        c[r["role"]] += wt
        tot += wt
        j += 1
        if j >= n:
            break
    if not tot:
        return {"initiator": 0.25, "duelist": 0.25, "controller": 0.25, "sentinel": 0.25}
    return {k: v / tot for k, v in sorted(c.items(), key=lambda kv: -kv[1])}


def main_role(mix: dict) -> str:
    return max(mix.items(), key=lambda kv: kv[1])[0] if mix else None


def map_factors(rows, rates: dict, lam: float, k_map: float = K_MAP, max_maps: int = MAX_RATE_MAPS,
                mix: dict = None) -> dict:
    """{map: {n, factor}}: his kills on each map against his own rate over the
    same maps, shrunk toward 1 with k_map pseudo-maps (agents and roles shift
    by map). Relative to his unadjusted rate on these rows, so the factors
    average ~1 and never double-count the level or the opponent term. `lam`
    is kept for the call signature; the factors do not depend on it."""
    by = defaultdict(lambda: [0.0, 0.0, 0])
    ys = es = 0.0
    n_all = 0
    for r in rows[:max_maps]:
        e = expected_kills(r, rates, mix)
        if not e or not r.get("map"):
            continue
        b = by[r["map"]]
        b[0] += r["kills"]
        b[1] += e
        b[2] += 1
        ys += r["kills"]
        es += e
        n_all += 1
    if not n_all or es <= 0 or ys <= 0:
        return {}
    overall = ys / es
    e_bar = es / n_all
    return {m: {"n": n, "factor": (y + k_map * overall * e_bar) / (overall * ex + k_map * overall * e_bar)}
            for m, (y, ex, n) in by.items()}


# ── map pools (which maps a series is likely to be played on) ────────────────
MIN_POOL_SHARE = 0.03


def active_pool(map_rows, min_share: float = MIN_POOL_SHARE) -> list:
    """Maps in the current pool, read from what is being played (Riot rotates
    the seven-map pool each act), most played first."""
    c = defaultdict(int)
    for g in map_rows:
        if g.get("map"):
            c[g["map"]] += 1
    tot = sum(c.values())
    return [m for m, n in sorted(c.items(), key=lambda kv: -kv[1]) if tot and n / tot >= min_share]


def team_map_pool(team_rows, pool: list = None) -> dict:
    c = defaultdict(int)
    for g in team_rows:
        if g.get("map"):
            c[g["map"]] += 1
    tot = sum(c.values())
    return {"maps": {m: {"played": n, "share": (n / tot) if tot else 0.0} for m, n in c.items()}, "total": tot,
            "never_played": [m for m in (pool or []) if m not in c]}


def likely_maps(pool_a: dict, pool_b: dict, pool: list, alpha: float = 0.05) -> dict:
    """P(map is played) for one map slot: p ∝ (share_a + α)(share_b + α)."""
    if not pool:
        return {}
    ma, mb = (pool_a or {}).get("maps") or {}, (pool_b or {}).get("maps") or {}
    raw = {m: ((ma.get(m) or {}).get("share", 0.0) + alpha) * ((mb.get(m) or {}).get("share", 0.0) + alpha)
           for m in pool}
    tot = sum(raw.values())
    return {m: v / tot for m, v in sorted(raw.items(), key=lambda kv: -kv[1])} if tot else {}


def expected_map_factor(factors: dict, probs: dict) -> float:
    if not factors or not probs:
        return 1.0
    return sum(p * ((factors.get(m) or {}).get("factor") or 1.0) for m, p in probs.items())


# ── strength: a walk-forward map Elo ─────────────────────────────────────────
ELO_BASE = 1500.0
# K 40 (60 for a team's first 10 maps): the lowest next-map log-loss on the
# development period with the walk-forward temperature (16/32 … 40/60 tried;
# the spread was 0.002). The temperature tau shrinks the noisier ratings.
ELO_K = 40.0
ELO_K_NEW = 60.0
ELO_NEW_MAPS = 10
# The CS2 opponent factor (gamma 0.30) is OFF for Valorant. Kills here are
# earned per round, and the scoreline mixture already gives an underdog fewer
# won rounds; a per-round penalty on top double-counted the opponent. On the
# development period gamma 0 lifted the maps 1-2 calibration slope from 0.54
# to 0.87 and improved MAE, hit rate and log-loss on both markets (0.15 sat in
# between). The function stays for a future test.
OPP_GAMMA = 0.0
OPP_CLAMP = (0.85, 1.15)


class EloBook:
    """Ratings over time from finished maps (each map is a result). `feed`
    replays them in time order; `at(team, iso)` is the rating BEFORE `iso`."""

    def __init__(self, k: float = ELO_K, k_new: float = ELO_K_NEW, new_maps: int = ELO_NEW_MAPS):
        self.k, self.k_new, self.new_maps = k, k_new, new_maps
        self.now = {}
        self.n = defaultdict(int)
        self.line = defaultdict(list)          # team -> [(iso, rating_after)]
        self.log = []                          # (iso, team1, team2, p_team1_before, team1_won)

    def feed(self, maps) -> "EloBook":
        rows = [g for g in maps if g.get("winner_team_id") and g.get("team1_id") and g.get("team2_id")
                and g.get("team1_id") != g.get("team2_id") and (g.get("begin_at") or g.get("date"))]
        rows.sort(key=lambda g: (g.get("begin_at") or g.get("date"), g.get("id") or 0))
        for g in rows:
            a, b = g["team1_id"], g["team2_id"]
            ra, rb = self.now.get(a, ELO_BASE), self.now.get(b, ELO_BASE)
            ea = 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))
            sa = 1.0 if g["winner_team_id"] == a else 0.0
            ka = self.k_new if self.n[a] < self.new_maps else self.k
            kb = self.k_new if self.n[b] < self.new_maps else self.k
            ra2, rb2 = ra + ka * (sa - ea), rb + kb * ((1.0 - sa) - (1.0 - ea))
            t = g.get("begin_at") or g.get("date")
            self.log.append((t, a, b, ea, sa))
            self.now[a], self.now[b] = ra2, rb2
            self.n[a] += 1
            self.n[b] += 1
            self.line[a].append((t, ra2))
            self.line[b].append((t, rb2))
        return self

    def at(self, team, iso: str = None) -> float:
        if team is None:
            return ELO_BASE
        ln = self.line.get(team) or []
        if iso is None:
            return ln[-1][1] if ln else ELO_BASE
        lo, hi = 0, len(ln)
        while lo < hi:
            mid = (lo + hi) // 2
            if ln[mid][0] < iso:
                lo = mid + 1
            else:
                hi = mid
        return ln[lo - 1][1] if lo else ELO_BASE

    def maps_before(self, team, iso: str = None) -> int:
        ln = self.line.get(team) or []
        if iso is None:
            return len(ln)
        return bisect.bisect_left([t for t, _ in ln], iso)


def p_map_elo(r_team: float, r_opp: float, tau: float = 1.0) -> float:
    """P(team wins a map): the Elo expectation, its logit scaled by tau."""
    x = math.log(10.0) * (float(r_team) - float(r_opp)) / 400.0 * float(tau)
    return 1.0 / (1.0 + math.exp(-x))


def fit_tau(elo: EloBook, lo_iso: str, hi_iso: str, min_maps: int = 200) -> float:
    """Logistic slope (no intercept) of map results on the Elo logit over maps
    in [lo, hi); 1.0 with too few."""
    xs, ys = [], []
    for t, a, b, ea, sa in elo.log:
        if lo_iso <= t < hi_iso:
            ea = min(0.999, max(0.001, ea))
            xs.append(math.log(ea / (1 - ea)))
            ys.append(sa)
    if len(xs) < min_maps:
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


def opponent_factor_elo(r_opp: float, r_ref: float = ELO_BASE, gamma: float = OPP_GAMMA, clamp=OPP_CLAMP) -> float:
    """exp(-γ (R_opp − R_ref) / 400), clamped: a side 200 points stronger than
    the reference takes ~14% off his kills per round."""
    f = math.exp(-gamma * (float(r_opp) - float(r_ref)) / 400.0)
    return max(clamp[0], min(clamp[1], f))


def ref_elo(rows, elo: EloBook, n: int = 60) -> float:
    """Mean rating of the opponents in his newest n maps, each at that time."""
    rs = [elo.at(r.get("opponent_id"), r.get("date")) for r in rows[:n] if r.get("opponent_id")]
    return (sum(rs) / len(rs)) if rs else ELO_BASE


# ── series strength and map closeness ────────────────────────────────────────
GH5 = [(-2.0201828704560856, 0.019953242059045913), (-0.9585724646138185, 0.39361932315223950),
       (0.0, 0.94530872048294190), (0.9585724646138185, 0.39361932315223950),
       (2.0201828704560856, 0.019953242059045913)]
_ZS = [(math.sqrt(2.0) * x, w / math.sqrt(math.pi)) for x, w in GH5]


def logitnormal_nodes(p_marg: float, sigma: float):
    """[(p_j, w_j)]: a win chance drawn logit-normally with sd `sigma`, centred
    so the MARGINAL chance stays p_marg (Gauss-Hermite, 5 nodes); sigma 0 ->
    [(p_marg, 1)]. The Dota 2 construction (esports/dota2/stats.py)."""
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
    """pairs = [(p_map, swept)] for complete best-of-threes: the sd of the
    series strength that makes the predicted 2-0 rate match the observed one;
    0 when sweeps are no more common than independent maps predict."""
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


def fit_sigma_map(maps_p, sigma_series: float, scoreline_lp=None, grid=None, min_maps: int = 300,
                  loglik=None) -> float:
    """The sd of each map's own closeness draw: the value on a grid that
    maximises the likelihood of the observed scorelines given each map's Elo
    chance (and the series draw). maps_p = [(p_map, team_rounds, opp_rounds)];
    scoreline_lp(p, sigma_series, sigma_map, tr, or) -> log P for one map, or
    loglik(maps_p, sigma_series, sigma_map) -> the sample's log-likelihood
    (model.scoreline_loglik, vectorised)."""
    maps_p = [x for x in maps_p if x[0] is not None]
    if len(maps_p) < min_maps:
        return 0.0
    grid = grid or [0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 3.0]
    best, best_ll = 0.0, -1e300
    for s in grid:
        if loglik is not None:
            ll = loglik(maps_p, sigma_series, s)
        else:
            ll = sum(scoreline_lp(p, sigma_series, s, tr, orr) for p, tr, orr in maps_p)
        if ll > best_ll:
            best, best_ll = s, ll
    return best


# ── dispersion and the shared series frailty ─────────────────────────────────
DEFAULT_DISPERSION = 1.25
DEFAULT_FRAILTY = 0.02


def fit_dispersion(resid: list, min_pairs: int = 300) -> dict:
    """Method of moments on per-map residuals given the real scoreline:
    resid = [(series_key, y, mu)]. With a shared multiplicative frailty u (mean
    1, variance s2) across a series' maps and NB1 noise (variance d x mean):
        Cov(y1, y2) = s2 mu1 mu2,    Var(y) = d mu + s2 mu^2."""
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
    sq = sm = smm = sy = 0.0
    n = 0
    for gs in by.values():
        for y, mu in gs:
            sq += (y - mu) ** 2
            sm += mu
            smm += mu * mu
            sy += y
            n += 1
    if not n or sm <= 0:
        return {"d": None, "s2": s2, "n": n, "pairs": npairs}
    d = (sq - (s2 or 0.0) * smm) / sm
    return {"d": round(max(1.0, d), 4), "s2": None if s2 is None else round(s2, 5), "n": n, "pairs": npairs,
            "d_nofrailty": round(max(1.0, sq / sm), 4), "bias": round(sy / sm, 4)}


# ── match values (hit rates, the L10 baseline) ───────────────────────────────
def match_values(rows, market: str) -> list:
    """Per match, the market's value: map 1 (m1) or maps 1 + 2 (m12); a match
    missing a needed map is left out. Newest first."""
    stat, nums = MARKET_STAT[market]
    by = defaultdict(dict)
    meta = {}
    for r in rows:
        mid, num = r.get("match_id"), r.get("number")
        if mid is None or num not in nums or not _num(r, stat):
            continue
        by[mid][num] = r[stat]
        d = meta.setdefault(mid, {"date": r.get("date") or "", "opponent_id": r.get("opponent_id")})
        if (r.get("date") or "") < d["date"]:
            d["date"] = r.get("date")
    out = []
    for mid, vals in by.items():
        if all(n in vals for n in nums):
            out.append({"match_id": mid, "date": meta[mid]["date"], "opponent_id": meta[mid]["opponent_id"],
                        "value": sum(vals[n] for n in nums)})
    out.sort(key=lambda x: x["date"], reverse=True)
    return out


def hits(rows, market: str, line: float, n: int = None, opponent_id=None) -> dict:
    vals = match_values(rows, market)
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


def hit_windows(rows, market: str, line: float, windows=(5, 10, 20), opponent_id=None) -> dict:
    out = {f"L{w}": hits(rows, market, line, w) for w in windows}
    out["ALL"] = hits(rows, market, line)
    if opponent_id is not None:
        out["H2H"] = hits(rows, market, line, opponent_id=opponent_id)
    return out


# ── everything about one player, in one dict ─────────────────────────────────
def profile(rows, rates: dict, elo: EloBook = None, gamma: float = OPP_GAMMA, half_life: float = HALF_LIFE,
            k_level: float = K_LEVEL, k_map: float = K_MAP, k_split: float = None) -> dict:
    """The model's player inputs from his rows (newest first, all before the
    match). With an Elo book, each map's expected kills is scaled by the
    opponent factor it was played at, so his level is against an average side
    (R = ELO_BASE) and the upcoming opponent's factor is relative to that."""
    adj = None
    if elo is not None and gamma:
        def adj(r):
            return opponent_factor_elo(elo.at(r.get("opponent_id"), r.get("date")), ELO_BASE, gamma) \
                if r.get("opponent_id") else 1.0
    mix = role_mix(rows)
    lv = level(rows, rates, half_life, k_level, adj, mix)
    lw = ll = lv["level"]
    if k_split:
        lw, ll = level_split(rows, rates, lv["level"], k_split, half_life, adj, mix)
    return {"level": lv["level"], "level_raw": lv["raw"], "level_w": lw, "level_l": ll, "maps": lv["n"],
            "e_bar": lv["e_bar"], "role_mix": mix, "role": main_role(mix),
            "map_factors": map_factors(rows, rates, lv["level"], k_map, mix=mix),
            "team_id": next((r.get("team_id") for r in rows if r.get("team_id")), None),
            "acs": _mean([r.get("acs") for r in rows[:20]]), "kpr": _kpr(rows[:20]),
            "op_share": _share(rows[:40], "op_kills", "kills")}


def _mean(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return (sum(xs) / len(xs)) if xs else None


def _kpr(rows):
    k = sum(r["kills"] for r in rows if usable(r))
    n = sum(r["team_rounds"] + r["opp_rounds"] for r in rows if usable(r))
    return (k / n) if n else None


def _share(rows, a, b):
    x = sum(r.get(a) or 0 for r in rows)
    y = sum(r.get(b) or 0 for r in rows)
    return (x / y) if y else None
