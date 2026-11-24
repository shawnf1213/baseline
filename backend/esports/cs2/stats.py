"""
What the CS2 model needs, computed from stored per-map rows.

PURE FUNCTIONS OVER ROW DICTS (the shape store.player_maps / store.team_maps
return), so every number here is testable without a database. `from_store`
wrappers at the bottom read the store and call them.

THE OPERATOR'S FOUR REQUIREMENTS (2026-11-09), AND WHERE EACH LIVES
  performance on each map     kpr_by_map — kills per round per map, shrunk to
                              the player's overall rate by n-maps weighting
  against specific teams      vs_team — maps, KPR and kills/map vs one team;
                              hits(..., opponent_id=) for the H2H hit rate
  opponent weight factor      opponent_factor — from team rank (bo3), relative
                              to the ranks the player has actually faced;
                              rank_source() is the hook for Valve standings
  the player's role           role_proxy — entry from first-kill share and
                              opening-duel rate, support from assists/KAST.
                              AWP IS NOT IN THE DATA (bo3 has no weapon split;
                              checked 11/23) — marked TODO, never guessed.

Rates are per ROUND, not per map: a 13-2 map and a 16-14 overtime map are not
the same opportunity, and kills scale with rounds played.
"""
from __future__ import annotations

import math
import statistics
from collections import defaultdict

K_MAPS = 6            # map-level shrinkage: w = n / (n + K_MAPS)
FORM_N = 10           # recent form window, maps
DEFAULT_RANK = 60     # a team with no bo3 rank is treated as a mid-tier side
ALPHA_OPP = 0.045     # opponent factor elasticity on log-rank
OPP_CLAMP = (0.85, 1.15)
BETA_MAP = 0.55       # map-win logistic slope on log-rank gap
MIN_POOL_SHARE = 0.03  # a map is "in the active pool" above this share of recent maps

MARKET_STAT = {"kills_m1": ("kills", (1,)), "kills_m12": ("kills", (1, 2)),
               "hs_m1": ("headshots", (1,)), "hs_m12": ("headshots", (1, 2)),
               "kills_m123": ("kills", (1, 2, 3))}


# ── basic rates ──────────────────────────────────────────────────────────────
def _num(rows, key):
    return [r for r in rows if isinstance(r.get(key), (int, float)) and isinstance(r.get("rounds"), (int, float))
            and r["rounds"] > 0]


def kpr(rows) -> float:
    """Kills per round over the rows, or None."""
    rr = _num(rows, "kills")
    rounds = sum(r["rounds"] for r in rr)
    return (sum(r["kills"] for r in rr) / rounds) if rounds else None


def per_round(rows, key) -> float:
    rr = _num(rows, key)
    rounds = sum(r["rounds"] for r in rr)
    return (sum(r[key] for r in rr) / rounds) if rounds else None


def hs_pct(rows) -> float:
    k = sum(r["kills"] for r in rows if isinstance(r.get("kills"), int) and isinstance(r.get("headshots"), int))
    h = sum(r["headshots"] for r in rows if isinstance(r.get("kills"), int) and isinstance(r.get("headshots"), int))
    return (h / k) if k else None


def shrink(raw, n: int, prior, k: float = K_MAPS):
    """n-maps weighting toward a prior: w = n / (n + k)."""
    if raw is None:
        return prior
    if prior is None:
        return raw
    w = n / (n + k) if (n + k) > 0 else 0.0
    return w * raw + (1.0 - w) * prior


def kpr_by_map(rows, k: float = K_MAPS) -> dict:
    """{map: {n, rounds, kpr_raw, kpr}} — kpr shrunk to the player's overall."""
    overall = kpr(rows)
    by = defaultdict(list)
    for r in rows:
        if r.get("map"):
            by[r["map"]].append(r)
    out = {}
    for m, rr in by.items():
        raw = kpr(rr)
        n = len(_num(rr, "kills"))
        out[m] = {"n": n, "rounds": sum(x["rounds"] for x in _num(rr, "kills")),
                  "kpr_raw": raw, "kpr": shrink(raw, n, overall, k)}
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["n"]))


def recent_form(rows, n: int = FORM_N) -> dict:
    """KPR over the newest n maps against the player's overall KPR."""
    rr = sorted(_num(rows, "kills"), key=lambda r: r.get("date") or "", reverse=True)[:n]
    overall = kpr(rows)
    k = kpr(rr)
    return {"n": len(rr), "kpr": k, "ratio": (k / overall) if (k and overall) else None}


def vs_team(rows, opponent_id) -> dict:
    """The player's record against one team."""
    rr = [r for r in rows if r.get("opponent_id") == opponent_id and opponent_id is not None]
    kk = [r["kills"] for r in rr if isinstance(r.get("kills"), int)]
    return {"opponent_id": opponent_id, "maps": len(rr), "kpr": kpr(rr),
            "kills_per_map": (sum(kk) / len(kk)) if kk else None,
            "won": sum(1 for r in rr if r.get("won"))}


# ── teams, maps, veto ────────────────────────────────────────────────────────
def active_pool(all_map_rows, min_share: float = MIN_POOL_SHARE) -> list:
    """Maps in the current pool, read from what is being played (the pool
    changes: Cache was back by 11/2026), most played first. Each row is one
    map (store.rows('maps') or team_maps)."""
    c = defaultdict(int)
    for g in all_map_rows:
        if g.get("map"):
            c[g["map"]] += 1
    tot = sum(c.values())
    return [m for m, n in sorted(c.items(), key=lambda kv: -kv[1]) if tot and n / tot >= min_share]


def team_map_pool(team_rows, pool: list = None) -> dict:
    """{map: {played, won, win_pct, share}} from a team's maps (store.team_maps),
    plus the active-pool maps it never played (likely permanent bans)."""
    c, w = defaultdict(int), defaultdict(int)
    for g in team_rows:
        if not g.get("map"):
            continue
        c[g["map"]] += 1
        if g.get("won"):
            w[g["map"]] += 1
    tot = sum(c.values())
    maps = {m: {"played": n, "won": w[m], "win_pct": (w[m] / n) if n else None,
                "share": (n / tot) if tot else 0.0} for m, n in sorted(c.items(), key=lambda kv: -kv[1])}
    never = [m for m in (pool or []) if m not in maps]
    return {"maps": maps, "total": tot, "never_played": never}


def veto_tendency(pool_info: dict, pool: list) -> dict:
    """Share of a team's maps on each pool map against an even split: >1 =
    picks/keeps it, <1 = bans it. Inferred from maps played; bo3's veto
    field (`match_maps`) is empty even on tier-S matches (11/23)."""
    if not pool:
        return {}
    even = 1.0 / len(pool)
    maps = pool_info.get("maps") or {}
    return {m: round(((maps.get(m) or {}).get("share", 0.0)) / even, 3) for m in pool}


def likely_maps(pool_a: dict, pool_b: dict, pool: list, alpha: float = 0.05) -> dict:
    """P(map is played) for one map slot, from both teams' play shares:
    p ∝ (share_a + α)(share_b + α), over the active pool."""
    if not pool:
        return {}
    ma, mb = (pool_a or {}).get("maps") or {}, (pool_b or {}).get("maps") or {}
    raw = {m: ((ma.get(m) or {}).get("share", 0.0) + alpha) * ((mb.get(m) or {}).get("share", 0.0) + alpha)
           for m in pool}
    tot = sum(raw.values())
    return {m: v / tot for m, v in sorted(raw.items(), key=lambda kv: -kv[1])} if tot else {}


# ── strength: ranks, the opponent factor, map-win probability ───────────────
def rank_source(team_id, teams: dict, valve: dict = None):
    """A team's rank. bo3 rank today; `valve` = {team_id: rank} from the Valve
    Regional Standings is the hook (TODO: loader — official, free, GitHub)."""
    if valve and team_id in valve:
        return valve[team_id]
    t = (teams or {}).get(team_id) or {}
    return t.get("rank") or None


def _lr(rank) -> float:
    try:
        r = float(rank)
    except (TypeError, ValueError):
        r = float(DEFAULT_RANK)
    return math.log(max(1.0, r))


def p_map_win(team_rank, opp_rank, beta: float = BETA_MAP) -> float:
    """P(team wins a map) from the log-rank gap: rank 2 vs 40 ~ 0.84,
    10 vs 20 ~ 0.59, equal ranks 0.5."""
    x = beta * (_lr(opp_rank) - _lr(team_rank))
    return 1.0 / (1.0 + math.exp(-x))


def ref_rank(rows, teams: dict, valve: dict = None):
    """Geometric mean rank of the opponents in a player's sample — what his
    KPR was earned against."""
    lrs = [_lr(rank_source(r.get("opponent_id"), teams, valve)) for r in rows if r.get("opponent_id")]
    return math.exp(sum(lrs) / len(lrs)) if lrs else float(DEFAULT_RANK)


def opponent_factor(opp_rank, reference_rank, alpha: float = ALPHA_OPP, clamp=OPP_CLAMP) -> float:
    """The opponent weight factor on KPR: a stronger opponent than the player
    usually faces (lower rank number) pulls it down. rank 5 vs a usual 30:
    exp(0.045 × (ln5 − ln30)) = 0.92."""
    f = math.exp(alpha * (_lr(opp_rank) - _lr(reference_rank)))
    return max(clamp[0], min(clamp[1], f))


# ── strength from results: a walk-forward map Elo (FREEZE_LOG 107) ──────────
# bo3's rank is TODAY's rank: in a backtest it leaks the future into every past
# match (a team that rose to #5 in November is "#5" in September). The model
# must be judged on what it could have known, so strength comes from results
# up to the match — an Elo over MAPS (each map is a result; a 2-1 series is
# three), the same idea as tennis's Elo. Production computes it the same way
# from the stored maps, so what is shown is what was backtested.
ELO_BASE = 1500.0
ELO_K = 24.0            # per map, an established team
ELO_K_NEW = 40.0        # a team's first ELO_NEW_MAPS maps: learn fast
ELO_NEW_MAPS = 10
ELO_OPP_GAMMA = 0.30    # opponent factor elasticity: f = exp(-γ · (R_opp − R_ref) / 400)


class EloBook:
    """Ratings over time. `feed(maps)` replays finished maps in time order;
    `at(team, iso)` is the team's rating BEFORE `iso` (the base before its first
    map). Pure Python, no store access."""

    def __init__(self, k: float = ELO_K, k_new: float = ELO_K_NEW, new_maps: int = ELO_NEW_MAPS):
        self.k, self.k_new, self.new_maps = k, k_new, new_maps
        self.now = {}                 # team -> rating after its latest map
        self.n = defaultdict(int)     # team -> maps played
        self.line = defaultdict(list)  # team -> [(iso, rating_after)] in time order

    def feed(self, maps) -> "EloBook":
        rows = [g for g in maps if g.get("winner_team_id") and g.get("team1_id") and g.get("team2_id")
                and (g.get("begin_at") or g.get("date"))]
        rows.sort(key=lambda g: g.get("begin_at") or g.get("date"))
        for g in rows:
            a, b = g["team1_id"], g["team2_id"]
            ra, rb = self.now.get(a, ELO_BASE), self.now.get(b, ELO_BASE)
            ea = 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))
            sa = 1.0 if g["winner_team_id"] == a else 0.0
            ka = self.k_new if self.n[a] < self.new_maps else self.k
            kb = self.k_new if self.n[b] < self.new_maps else self.k
            ra2, rb2 = ra + ka * (sa - ea), rb + kb * ((1.0 - sa) - (1.0 - ea))
            t = g.get("begin_at") or g.get("date")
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
        while lo < hi:                                  # last entry strictly before iso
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
        return sum(1 for t, _ in ln if t < iso)


def p_map_elo(r_team: float, r_opp: float) -> float:
    """P(team wins a map) from the two ratings."""
    return 1.0 / (1.0 + 10 ** ((r_opp - r_team) / 400.0))


def opponent_factor_elo(r_opp: float, r_ref: float, gamma: float = ELO_OPP_GAMMA, clamp=OPP_CLAMP) -> float:
    """The opponent weight factor on KPR from ratings: an opponent stronger than
    the ones the player's rate was earned against pulls it down. 200 Elo above
    his usual opponents: exp(-0.30 × 0.5) = 0.86 (clamped at 0.85)."""
    f = math.exp(-gamma * (float(r_opp) - float(r_ref)) / 400.0)
    return max(clamp[0], min(clamp[1], f))


def ref_elo(rows, elo: "EloBook") -> float:
    """Mean rating of the opponents in a player's sample, each at the time of
    that map — what his KPR was earned against."""
    rs = [elo.at(r.get("opponent_id"), r.get("date")) for r in rows if r.get("opponent_id")]
    return (sum(rs) / len(rs)) if rs else ELO_BASE


# ── role ─────────────────────────────────────────────────────────────────────
def team_game_totals(all_rows) -> dict:
    """{(game_id, team_id): {first_kills, kills, assists}} — the denominator
    for a player's share of his team's opening kills."""
    out = defaultdict(lambda: {"first_kills": 0, "kills": 0, "assists": 0, "players": 0})
    for r in all_rows:
        k = (r.get("game_id"), r.get("team_id"))
        if None in k:
            continue
        t = out[k]
        t["first_kills"] += r.get("first_kills") or 0
        t["kills"] += r.get("kills") or 0
        t["assists"] += r.get("assists") or 0
        t["players"] += 1
    return dict(out)


def role_proxy(rows, totals: dict = None, league: dict = None) -> dict:
    """Role from the stats bo3 has. AWP is TODO (no weapon data)."""
    fk = sum(r.get("first_kills") or 0 for r in rows)
    fd = sum(r.get("first_deaths") or 0 for r in rows)
    rounds = sum(r.get("rounds") or 0 for r in rows if r.get("rounds"))
    team_fk = sum((totals or {}).get((r.get("game_id"), r.get("team_id")), {}).get("first_kills", 0) for r in rows)
    kasts = [r["kast"] for r in rows if isinstance(r.get("kast"), (int, float))]
    feat = {
        "maps": len(rows),
        "fk_share": (fk / team_fk) if team_fk else None,          # 0.20 = an even fifth
        "opening_rate": ((fk + fd) / rounds) if rounds else None,  # opening duels per round
        "opening_win": (fk / (fk + fd)) if (fk + fd) else None,
        "apr": per_round(rows, "assists"),
        "kpr": kpr(rows),
        "kast": (sum(kasts) / len(kasts)) if kasts else None,
    }
    lg = league or {}

    def ratio(key):
        a, b = feat.get(key), lg.get(key)
        return (a / b) if (a is not None and b) else None
    r_open, r_apr, r_kpr = ratio("opening_rate"), ratio("apr"), ratio("kpr")
    label = "rifler"
    if (feat["fk_share"] is not None and feat["fk_share"] >= 0.26) or (r_open is not None and r_open >= 1.2):
        label = "entry"
    elif r_apr is not None and r_apr >= 1.15 and (r_kpr is None or r_kpr < 1.0):
        label = "support"
    elif r_kpr is not None and r_kpr >= 1.15:
        label = "star"
    return {**feat, "opening_ratio": r_open, "apr_ratio": r_apr, "kpr_ratio": r_kpr,
            "label": label, "awp": None,
            "awp_note": "TODO: bo3 has no weapon split (11/23); AWP role not in the data"}


# ── league reference ─────────────────────────────────────────────────────────
def league_refs(all_rows, min_maps_disp: int = 5) -> dict:
    """Population rates every player is measured against, from the store."""
    rr = _num(all_rows, "kills")
    won = [r for r in rr if r.get("won")]
    lost = [r for r in rr if not r.get("won")]
    lk, lw, ll = kpr(rr), kpr(won), kpr(lost)
    rounds_by_game = {}
    for r in rr:
        rounds_by_game[r.get("game_id")] = r["rounds"]
    out = {
        "maps_rows": len(rr), "kpr": lk, "kpr_win": lw, "kpr_loss": ll,
        "win_ratio": (lw / lk) if (lw and lk) else 1.17,
        "loss_ratio": (ll / lk) if (ll and lk) else 0.83,
        "hs_pct": hs_pct(rr), "apr": per_round(rr, "assists"),
        "opening_rate": (sum((r.get("first_kills") or 0) + (r.get("first_deaths") or 0) for r in rr)
                         / sum(r["rounds"] for r in rr)) if rr else None,
        "rounds_per_map": (statistics.fmean(rounds_by_game.values()) if rounds_by_game else None),
    }
    # dispersion of kills about rounds × the player's own KPR (var/mean)
    by_p = defaultdict(list)
    for r in rr:
        by_p[r.get("player_id")].append(r)
    num = den = 0.0
    for prs in by_p.values():
        if len(prs) < min_maps_disp:
            continue
        pk = kpr(prs)
        for r in prs:
            mu = r["rounds"] * pk
            num += (r["kills"] - mu) ** 2
            den += mu
    out["dispersion"] = (num / den) if den else 1.25
    out["by_role"] = role_refs(rr, out)
    return out


def role_refs(rows, league: dict, min_maps: int = 5, min_rows: int = 40) -> dict:
    """Won-map / lost-map KPR ratios per role label, where a role has enough
    rows — the way role enters the kills model beyond the player's own rate
    (an entry player's output may swing with the result differently from a
    support's). Roles with fewer than `min_rows` rows are left out and the
    model falls back to the league ratios."""
    totals = team_game_totals(rows)
    by_p = defaultdict(list)
    for r in rows:
        by_p[r.get("player_id")].append(r)
    lab_rows = defaultdict(list)
    for prs in by_p.values():
        if len(prs) < min_maps:
            continue
        lab = role_proxy(prs, totals, league)["label"]
        lab_rows[lab].extend(prs)
    out = {}
    lk = league.get("kpr")
    for lab, rr in lab_rows.items():
        if len(rr) < min_rows or not lk:
            continue
        w = kpr([r for r in rr if r.get("won")])
        lo = kpr([r for r in rr if not r.get("won")])
        avg = kpr(rr)
        if w and lo and avg:
            out[lab] = {"rows": len(rr), "kpr": avg, "win_ratio": w / avg, "loss_ratio": lo / avg}
    return out


# ── hit rates ────────────────────────────────────────────────────────────────
def match_values(rows, market: str) -> list:
    """Per match, the market's value from the first map (m1) or the first two
    maps (m12) — matches missing a needed map are left out. Newest first."""
    stat, nums = MARKET_STAT[market]
    by = defaultdict(dict)
    meta = {}
    for r in rows:
        mid, num = r.get("match_id"), r.get("number")
        if mid is None or num not in nums or not isinstance(r.get(stat), int):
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
    """Over/under/push counts at a line over the last n matches (all when
    None), optionally only against one opponent (H2H)."""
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
    """L5 / L10 / L20 / all (and H2H when an opponent is given)."""
    out = {f"L{w}": hits(rows, market, line, w) for w in windows}
    out["ALL"] = hits(rows, market, line)
    if opponent_id is not None:
        out["H2H"] = hits(rows, market, line, opponent_id=opponent_id)
    return out


# ── everything about one player, in one dict ─────────────────────────────────
def player_profile(rows, all_rows=None, teams: dict = None, league: dict = None, valve: dict = None,
                   totals: dict = None, elo: "EloBook" = None) -> dict:
    """The model's player inputs from his per-map rows. `totals` (team-game
    first-kill totals) may be passed precomputed; `elo` adds `ref_elo`, the
    mean strength of the opponents his rates were earned against."""
    all_rows = all_rows if all_rows is not None else rows
    league = league or league_refs(all_rows)
    totals = totals if totals is not None else team_game_totals(all_rows)
    overall = kpr(rows)
    n = len(_num(rows, "kills"))
    return {
        "maps": n,
        "win_share": (sum(1 for r in rows if r.get("won")) / len(rows)) if rows else None,
        "kpr_raw": overall,
        "kpr": shrink(overall, n, league.get("kpr")),       # toward the league for thin samples
        "kpr_by_map": kpr_by_map(rows),
        "hs_pct": shrink(hs_pct(rows), n, league.get("hs_pct")),
        "form": recent_form(rows),
        "role": role_proxy(rows, totals, league),
        "ref_rank": ref_rank(rows, teams or {}, valve),
        "ref_elo": ref_elo(rows, elo) if elo is not None else None,
        "team_id": next((r.get("team_id") for r in sorted(rows, key=lambda r: r.get("date") or "",
                                                          reverse=True) if r.get("team_id")), None),
    }


# ── store wrappers ───────────────────────────────────────────────────────────
def from_store(player_id: int, since: str = None) -> dict:
    """player_profile for one bo3 player id, read from the store."""
    from . import store
    rows = store.player_maps(player_id=player_id, since=since)
    allr = store.all_player_maps(since=since)
    return player_profile(rows, allr, store.teams(), league_refs(allr))
