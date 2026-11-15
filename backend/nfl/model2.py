"""
NFL MODEL v2 — opportunity share x efficiency, with availability (2026-10-25).

WHY A SECOND MODEL (operator, 2026-10-25: "we need a massive nfl rework";
FREEZE_LOG 63/64, docs/signals/nfl-rework-phase0-2026-10-25.md). v1 priced every
player on his own past VOLUME — carries, targets, attempts per game — averaged
over two seasons with no regard to who else was playing. Right for a player
whose role has not moved; wrong for everyone whose role has. A back promoted by
an injury kept his backup volume (Ollie Gordon II 7.2 carries projected -> 25),
a backup QB his relief volume (Tyler Huntley 19.2 attempts -> 34), and the board
posted the gap as an UNDER. The misses grew through the season as injuries
piled up, and the line was closer to the result than v1 on every prop.

v2 PRICES A SHARE OF THE TEAM'S OPPORTUNITIES:

    targets  = team targets   x target share
    carries  = team carries   x carry share
    attempts = team dropbacks x dropback share x (1 - sack rate)

THE SHARE COMES FROM GAMES THAT LOOK LIKE THIS ONE. Each past game counts by
recency and, again, by how closely its line-up matches this week's: for every
key teammate (the men who usually take the most of that opportunity) whose
in-or-out differs between that game and this one, the game's weight is cut by
LAMBDA_CTX. A game the starter missed therefore counts fully toward the backup's
share in a week the starter is out, and barely in a week he is back.

THEN THE SHARES ARE NORMALISED within the team — targets across every active
pass-catcher, carries within the backs, dropbacks within the quarterbacks — so
a missing player's opportunities go to the men who are left even the first
week he is out, when no game in the history looks like this one.

RATES KEEP A LONG MEMORY and are shrunk on their EFFECTIVE sample (Kish). v1
shrank catch rate, yards per target/carry and completion % on recency-WEIGHTED
counts, 2-3x harder than its own k said, which pulled every star toward the
position mean and toward the UNDER.

TEAM VOLUME IS DE-SCRIPTED before it is re-scripted: a team's pass rate and
play count are read from its past games divided by what each game's own spread
predicted, and the target game's spread is then applied once (volume.py's
fitted multipliers). v1 applied this week's script on top of rates that already
contained the team's usual scripts.

NOTHING HERE SEES THE BOOK'S LINE. The line enters only the probability and the
board's gates, as in v1 (board.py: projection independence).

No I/O beyond nflverse loads and the cached ESPN schedule; never raises out of
the public functions.
"""

import logging
import math
import os

log = logging.getLogger("baseline.nfl.model2")

# ── NFL_V2_FIX (2026-11-02): who plays is a PROBABILITY live ────────────────
# The acceptance replay (nfl/backtest2.py) priced every week with the men who
# actually took a snap — perfect knowledge of the inactives. Production cannot
# know them: its rotation is everyone who played one of the team's last two
# games, minus the report's OUT list, plus anyone the report lists. That set
# carries men who will not play — a receiver who missed last week plays 41%
# of the time, a low-snap one who played it 83%, a questionable one 70%
# (2024 frequencies, analysis/nfl_v2_fix/fit_participation.py; 2025 the same
# to two points) — and v2 treated every one of them as certain twice:
#   1. the share normalisation split the team's targets/carries among all of
#      them, so every starter's share was diluted (board-relevant receivers'
#      targets 5.3% low on 2025 with no report, ~2.5% with a realistic one;
#      the replay itself is unbiased: 1.004);
#   2. the context weighting cut every game in which a "listed active" key
#      teammate was absent to x0.30 — so a man who will likely not play
#      decided which of the priced player's games counted.
# The fix, part 1, keeps the rotation and weights each man by his probability
# of playing (PLAY_P): each player's share is normalised CONDITIONAL ON HIM
# PLAYING (a DNP voids the line) against the others' EXPECTED shares, and a key
# teammate's in/out mismatch costs a game in proportion to how sure we are of
# it. With every probability 1 (the replay's known line-up) part 1 reduces
# exactly to the old arithmetic. Part 2 (FIX_SHARES below) changes the share
# weighting itself, replay and live alike. NFL_V2_FIX=0 restores production's
# v2 to the last digit (analysis/nfl_v2_fix/verify_fix_off.py).
FIX = os.getenv("NFL_V2_FIX", "1").strip().lower() in ("1", "true", "yes", "on")
# P(takes an offensive snap) for a skill player in production's rotation, by
# (A: played the team's last game / B: missed it, played the one before /
# C: in neither, added from the report), listed QUESTIONABLE, and his median
# snap share over his last four games (low < 0.25 <= mid < 0.60 <= high).
# SHARE-WEIGHTED — weighted by each man's trailing target ("ts") or carry
# ("cs") share — because the normalisation needs the share MASS that turns
# up, and bigger roles play more reliably: the plain frequencies (A-low 0.83,
# B-high 0.52) left the rotation's expected mass short and over-allocated
# 2.5% (analysis/nfl_v2_fix/diag_mass.py). Fitted on 2024-25 (n 12,968
# rotation-weeks, fit_participation.py); thin cells pooled across tiers.
PLAY_P = {
    "ts": {("A", False): {"high": 0.992, "mid": 0.973, "low": 0.928},
           ("A", True): {"high": 0.771, "mid": 0.771, "low": 0.771},
           ("B", False): {"high": 0.804, "mid": 0.621, "low": 0.319},
           ("B", True): {"high": 0.688, "mid": 0.688, "low": 0.688},
           ("C", False): {"high": 0.987, "mid": 0.770, "low": 0.770},
           ("C", True): {"high": 0.739, "mid": 0.739, "low": 0.739}},
    "cs": {("A", False): {"high": 0.982, "mid": 0.973, "low": 0.861},
           ("A", True): {"high": 0.739, "mid": 0.739, "low": 0.739},
           ("B", False): {"high": 0.468, "mid": 0.607, "low": 0.325},
           ("B", True): {"high": 0.484, "mid": 0.484, "low": 0.484},
           ("C", False): {"high": 0.862, "mid": 0.862, "low": 0.862},
           ("C", True): {"high": 0.644, "mid": 0.644, "low": 0.644}},
}
# Men who play but were in no rotation production could see (not in the last
# two games, not on the report) take this much of the team's targets / carries
# per team-game (2024-25: 0.0085 / 0.0093). The replay hands it to them; live
# it is held back from the rotation's total rather than spread over it.
ENTRANT = {"ts": 0.0085, "cs": 0.0093}
# THE SHARE'S GAME SELECTION ASSUMED THE SAME PERFECT KNOWLEDGE. LAMBDA_CTX
# cut a game to x0.30 for every one of up to five key teammates whose in/out
# differed from "this week" — so a share rested on one to three games, and
# live "this week" is the uncertain rotation above. Re-scored on the same
# walk-forward events under production's information (sweep.py), turning the
# selection off and giving shares the rates' memory (half-life 10 games)
# beat the shipped 0.30 / 3 on hit rate, Brier and log loss in 2025 and again,
# out of sample, in 2026 — and does so with perfect knowledge too
# (analysis/nfl_v2_fix/score_final.md; the HL search is sweep.py, plateau at
# 10-25). NFL_V2_FIX_SHARES=0 keeps 0.30 / 3 with the participation fix alone.
FIX_SHARES = FIX and os.getenv("NFL_V2_FIX_SHARES", "1").strip().lower() in (
    "1", "true", "yes", "on")
FIX_HL_SHARE = 10.0
FIX_LAMBDA_CTX = 1.0

# ── v4 (2026-11-15): THE NORMALISATION MOVES A SHARE ONLY PART OF THE WAY ───
# v3 scales every man's raw share by the factor that makes the rotation's
# shares add up to the team total — all of it. When a starter is out, his
# backup's share is multiplied by up to 3x (Devin Singletary 4.5 trailing
# carries -> 17.2 projected; Tyler Allgeier 10 -> 19.7); when a starter comes
# back, everyone else is scaled down by the same proportion. On the 2023-26
# walk-forward under production's information only ~0.60 of the carry boost
# and ~0.51 of the target boost materialise (a = 0.57 / 0.57 / 0.61 / 0.73 by
# season for carries), and the men scaled DOWN take 6-9% more than projected:
# the vacated (or returning) share does not go to the men already in the
# rotation in proportion to their raw shares — part goes to players outside
# it (call-ups, signings, a fullback, the quarterback), part is a returning
# man's ramp. A man keeps NORM_PARTIAL of his factor:
#     share = raw x (1 + NORM_PARTIAL x (f - 1)).
# Least squares on 2023-24 gives 0.55 (carries) and 0.50 (targets); the same
# on 2023-25 gives 0.55 / 0.50; projection error falls in every season
# 2023-2026 for rushing yards, receiving yards and receptions
# (analysis/nfl_v3_rushpass/partial.py). Quarterback dropbacks keep v3's
# starter rule. Applies only when pricing as 2026.11.15-nfl-v4 or later.
NORM_PARTIAL = {"cs": 0.55, "ts": 0.50}

# ── fitted / chosen on the walk-forward backtest (nfl/backtest2.py) ─────────
HL_SHARE = 3.0        # games; opportunity shares move with the role
HL_RATE = 10.0        # games; efficiency is stable
RHO_SHARE = 0.35      # weight of a prior-season game in a share
RHO_RATE = 0.70       # weight of a prior-season game in a rate
LAMBDA_CTX = 0.30     # per key teammate whose in/out differs from this week
LAMBDA_TEAM = 0.35    # a game played for ANOTHER team
K_SHARE = 0.5         # games of prior in a share
N_KEY = {"ts": 5, "cs": 3, "ds": 2}
HL_TEAM = 6.0
RHO_TEAM = 0.50
K_TEAM = 4.0
PACE_E = 0.0          # elasticity of plays to the market total (0 = off)
# Share of team targets the modelled players (2+ games) take — measured 2024-26
# per team-game: mean 0.990, median 1.000. Backs take 0.807 of team carries
# (median 0.823; _rb_carry_share's 0.80 prior), quarterbacks 0.979 of dropbacks.
TOT_TARGETS = 0.99
QB1_SHARE = 0.972
PARTIAL_W = 0.25      # weight of a game at under half his usual snap share
RB_POS = ("RB", "FB", "HB")

# Rate priors and their k (in the rate's own unit) — v1's priors, v1's k, but
# applied to the effective count rather than the recency-weighted one.
RATE_PRIOR = {
    "WR": {"cr": 0.640, "ypt": 8.10, "ypc": 6.20},
    "TE": {"cr": 0.700, "ypt": 7.40, "ypc": 3.50},
    "RB": {"cr": 0.760, "ypt": 6.20, "ypc": 4.30},
    "QB": {"cr": 0.0, "ypt": 0.0, "ypc": 4.60},
}
K_RATE = {"cr": 25.0, "ypt": 25.0, "ypc": 40.0, "cmp": 120.0, "ypcmp": 80.0,
          "sack": 150.0}
QB_PRIOR = {"cmp": 0.650, "ypcmp": 10.85, "sack": 0.065}
# A FRINGE PLAYER'S share, not a starter's. The first cut used starter-level
# priors (WR 0.14, RB 0.30) and they inflated every WR5 and RB3 with two games,
# which the normalisation then took back from the starters: board-relevant
# receivers and backs came out 17% low while the team totals were right. The
# role comes from the history and the normalisation; the prior only has to say
# "a man with no games here gets little".
SHARE_PRIOR = {
    "ts": {"WR": 0.04, "TE": 0.03, "RB": 0.03, "QB": 0.0},
    "cs": {"RB": 0.06, "QB": 0.04, "WR": 0.005, "TE": 0.002},
    "ds": {"QB": 0.02},
}
MIN_GAMES = 2          # a player needs this many games (either season)

_PREP = {}
_DEF = {}
_GAMES = {"df": None, "at": 0.0}


def _f(v) -> float:
    try:
        x = float(v)
        return 0.0 if x != x else x
    except (TypeError, ValueError):
        return 0.0


def _pos(p) -> str:
    p = (p if isinstance(p, str) else "").upper()
    if p in RB_POS:
        return "RB"
    return p if p in ("WR", "TE", "QB") else (p or "WR")


# ── schedule with closing spreads/totals (nflverse games.csv) ───────────────
def _games_frame():
    """games.csv as a frame, cached in-process and on disk for 6 hours."""
    import os
    import time
    import pandas as pd
    from . import client
    if _GAMES["df"] is not None and time.time() - _GAMES["at"] < 6 * 3600:
        return _GAMES["df"]
    path = os.path.join(client.CACHE_DIR, "games.csv")
    try:
        fresh = os.path.exists(path) and time.time() - os.path.getmtime(path) < 6 * 3600
        if not fresh:
            client._download(client.GAMES_CSV, path)
        df = pd.read_csv(path, low_memory=False)
    except Exception as exc:  # noqa: BLE001
        log.warning("nfl model2: games.csv unavailable: %s", str(exc)[:120])
        df = pd.DataFrame()
    _GAMES.update(df=df, at=time.time())
    return df


def _spreads(season: int) -> dict:
    """{(week, team): (team spread, total)} — negative spread = favoured."""
    from .client import normalize_team
    df = _games_frame()
    out = {}
    if not len(df):
        return out
    d = df[(df["season"] == season) & (df["game_type"] == "REG")]
    for r in d.itertuples(index=False):
        sl = getattr(r, "spread_line", None)
        tot = getattr(r, "total_line", None)
        sl = None if sl is None or sl != sl else float(sl)
        tot = None if tot is None or tot != tot else float(tot)
        h, a = normalize_team(r.home_team), normalize_team(r.away_team)
        # nflverse spread_line is POSITIVE when the home side is favoured.
        out[(int(r.week), h)] = (-sl if sl is not None else None, tot)
        out[(int(r.week), a)] = (sl, tot)
    return out


# ── one season, prepared once ───────────────────────────────────────────────
def prep(season: int) -> dict:
    """Team-games, player-games (with shares) and who played, for one season."""
    if season in _PREP:
        return _PREP[season]
    from . import client
    from .client import normalize_team
    from .usage import _norm_player
    out = {"teams": {}, "players": {}, "played": {}, "pos": {}, "names": {},
           "league": {}, "pg": {}}
    try:
        pw = client.load("stats_player_week", season)
        tw = client.load("stats_team_week", season)
        sc = client.load("snap_counts", season, ext="csv")
        if len(pw):
            pw = pw[pw["season_type"] == "REG"]
        if len(tw):
            tw = tw[tw["season_type"] == "REG"]
        if len(sc):
            sc = sc[sc["game_type"] == "REG"]
        sp = _spreads(season)
        pl_all, pr_all, tpd_all = [], [], []
        for r in tw.itertuples(index=False):
            t, w = normalize_team(r.team), int(r.week)
            att, sk, car = _f(r.attempts), _f(r.sacks_suffered), _f(r.carries)
            drop = att + sk
            plays = drop + car
            if plays <= 0:
                continue
            s, tot = sp.get((w, t), (None, None))
            out["teams"].setdefault(t, {})[w] = {
                "season": season, "week": w, "opp": normalize_team(r.opponent_team),
                "targets": _f(r.targets), "carries": car, "dropbacks": drop,
                "attempts": att, "sacks": sk, "plays": plays,
                "spread": s, "total": tot}
            pl_all.append(plays)
            pr_all.append(drop / plays)
            if drop:
                tpd_all.append(_f(r.targets) / drop)
        if pl_all:
            out["league"] = {"plays": sum(pl_all) / len(pl_all),
                             "pass_rate": sum(pr_all) / len(pr_all),
                             "tpd": sum(tpd_all) / max(1, len(tpd_all))}
        played, snap = {}, {}
        for r in (sc.itertuples(index=False) if len(sc) else []):
            if _f(r.offense_snaps) <= 0:
                continue
            t, w, k = normalize_team(r.team), int(r.week), _norm_player(r.player)
            played.setdefault((t, w), set()).add(k)
            snap[(t, w, k)] = _f(r.offense_pct)
            out["pos"].setdefault(k, r.position)
        stats = {}
        for r in pw.itertuples(index=False):
            t, w = normalize_team(r.team), int(r.week)
            k = _norm_player(r.player_display_name)
            stats[(t, w, k)] = r
            played.setdefault((t, w), set()).add(k)
            out["names"][k] = r.player_display_name
            if r.position:
                out["pos"][k] = r.position
        for (t, w), ks in played.items():
            tg = out["teams"].get(t, {}).get(w)
            if not tg:
                continue
            for k in ks:
                r = stats.get((t, w, k))
                g = {"season": season, "team": t, "week": w, "opp": tg["opp"],
                     "tgt": _f(getattr(r, "targets", 0)),
                     "rec": _f(getattr(r, "receptions", 0)),
                     "rec_yds": _f(getattr(r, "receiving_yards", 0)),
                     "car": _f(getattr(r, "carries", 0)),
                     "rush_yds": _f(getattr(r, "rushing_yards", 0)),
                     "att": _f(getattr(r, "attempts", 0)),
                     "cmp": _f(getattr(r, "completions", 0)),
                     "pass_yds": _f(getattr(r, "passing_yards", 0)),
                     "sk": _f(getattr(r, "sacks_suffered", 0))}
                g["drop"] = g["att"] + g["sk"]
                g["snap"] = snap.get((t, w, k))
                g["ts"] = g["tgt"] / tg["targets"] if tg["targets"] else 0.0
                g["cs"] = g["car"] / tg["carries"] if tg["carries"] else 0.0
                g["ds"] = g["drop"] / tg["dropbacks"] if tg["dropbacks"] else 0.0
                out["players"].setdefault(k, []).append(g)
                out["pg"][(t, w, k)] = g
        for k in out["players"]:
            out["players"][k].sort(key=lambda x: x["week"])
        out["played"] = played
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nfl model2: prep %s failed: %s", season, exc)
    _PREP[season] = out
    return out


def reset() -> None:
    """Drop the prepared seasons (call after a data refresh)."""
    _PREP.clear()
    _DEF.clear()


def _def_factors(season: int, week: int) -> dict:
    """{team: defence dict} from the blended ratings through week-1."""
    key = (season, week)
    if key not in _DEF:
        from . import ratings as _rat
        try:
            r = _rat.team_ratings_blended(season=season, through_week=max(0, week - 1))
            _DEF[key] = {t: (v or {}).get("defense") or {} for t, v in (r or {}).items()}
        except Exception:  # noqa: BLE001
            log.exception("nfl model2: ratings failed for %s w%s", season, week)
            _DEF[key] = {}
    return _DEF[key]


def _script_mult(spread) -> tuple:
    """(expected pass-rate multiplier, expected plays multiplier) for a spread."""
    from . import volume as _v
    w = _v.scenario_weights(spread)
    return (sum(w[s] * _v.PASS_RATE_MULT[s] for s in _v.SCENARIOS),
            sum(w[s] * _v.PLAYS_MULT[s] for s in _v.SCENARIOS))


# ── team volume ─────────────────────────────────────────────────────────────
def team_volume(team: str, season: int, week: int, spread=None, total=None) -> dict:
    """Team dropbacks, carries and targets for its game in (season, week)."""
    from . import volume as _v
    cur, pri = prep(season), prep(season - 1)
    lg = cur.get("league") or pri.get("league") or {
        "plays": 62.0, "pass_rate": 0.60, "tpd": _v.TARGETS_PER_DROPBACK}
    games = ([g for w, g in sorted(cur["teams"].get(team, {}).items(), reverse=True)
              if w < week]
             + [g for w, g in sorted(pri["teams"].get(team, {}).items(), reverse=True)])
    num_pr = num_pl = num_tpd = den = 0.0
    for age, g in enumerate(games):
        w = 0.5 ** (age / HL_TEAM) * (1.0 if g["season"] == season else RHO_TEAM)
        m_pr, m_pl = _script_mult(g.get("spread"))
        num_pr += w * (g["dropbacks"] / g["plays"]) / m_pr
        num_pl += w * g["plays"] / m_pl
        num_tpd += w * (g["targets"] / g["dropbacks"] if g["dropbacks"] else lg["tpd"])
        den += w
    pr = (num_pr + K_TEAM * lg["pass_rate"]) / (den + K_TEAM)
    pl = (num_pl + K_TEAM * lg["plays"]) / (den + K_TEAM)
    tpd = (num_tpd + K_TEAM * lg["tpd"]) / (den + K_TEAM)
    if PACE_E and isinstance(total, (int, float)):
        pl *= 1.0 + PACE_E * (float(total) / 44.5 - 1.0)
    v = _v.team_volume(spread, total, own_pass_rate=pr, own_plays=pl)
    return {"dropbacks": v["pass_att"], "carries": v["rush_att"],
            "targets": v["pass_att"] * tpd, "plays": pl, "pass_rate": pr,
            "tpd": tpd, "weights": v["weights"], "market_known": v["market_known"],
            "games": len(games)}


# ── who is active ───────────────────────────────────────────────────────────
def active_set(team: str, season: int, week: int, out_keys: set = None) -> set:
    """Players expected to play for `team` in (season, week), live.

    Everyone who played for the team in either of its last two games, minus the
    injury report's OUT list. A man who missed both and is not on the report is
    not in the rotation (released, practice squad, healthy scratch).
    """
    cur = prep(season)
    wks = sorted(w for w in cur["teams"].get(team, {}) if w < week)
    keys = set()
    for w in wks[-2:]:
        keys |= cur["played"].get((team, w), set())
    if not wks:  # week 1: last season's last two games
        pri = prep(season - 1)
        pw = sorted(pri["teams"].get(team, {}))
        for w in pw[-2:]:
            keys |= pri["played"].get((team, w), set())
    return keys - set(out_keys or ())


def _snap_tier(hist: list) -> str:
    """low / mid / high: median offensive snap share over his last four games."""
    s = sorted(g["snap"] for g in hist[:4] if g.get("snap") is not None)
    if not s:
        return "low"
    m = s[len(s) // 2]
    return "low" if m < 0.25 else "mid" if m < 0.60 else "high"


def participation(team: str, season: int, week: int, active: set,
                  questionable: set = None) -> dict:
    """{"ts": {key: p}, "cs": {key: p}}: each man in production's rotation's
    share-weighted probability of playing (PLAY_P), for the target and the
    carry normalisation.

    `questionable` is the report's QUESTIONABLE names for this team. The priced
    player's own share is normalised conditional on him playing whatever his
    entry here says (project_team)."""
    cur = prep(season)
    src = cur
    wks = sorted(w for w in cur["teams"].get(team, {}) if w < week)
    if not wks:  # week 1: last season's last two games, as active_set
        src = prep(season - 1)
        wks = sorted(src["teams"].get(team, {}))
    last = src["played"].get((team, wks[-1]), set()) if wks else set()
    prev = src["played"].get((team, wks[-2]), set()) if len(wks) > 1 else set()
    q = set(questionable or ())
    out = {"ts": {}, "cs": {}}
    for k in active or ():
        cat = "A" if k in last else "B" if k in prev else "C"
        tier = _snap_tier(_history(k, season, week))
        for m in out:
            out[m][k] = PLAY_P[m][(cat, k in q)][tier]
    return out


# ── the projection ──────────────────────────────────────────────────────────
def _history(key: str, season: int, week: int) -> list:
    cur, pri = prep(season), prep(season - 1)
    h = [g for g in cur["players"].get(key, []) if g["week"] < week]
    h += pri["players"].get(key, [])
    return sorted(h, key=lambda g: (g["season"], g["week"]), reverse=True)


def _key_teammates(team: str, season: int, week: int, metric: str) -> list:
    """The men who usually take the most of this opportunity for `team`."""
    cur, pri = prep(season), prep(season - 1)
    wks = [w for w in cur["teams"].get(team, {}) if w < week]
    src = cur
    if not wks:
        src, wks = pri, list(pri["teams"].get(team, {}))
    agg = {}
    for w in wks:
        for k in src["played"].get((team, w), ()):
            g = src["pg"].get((team, w, k))
            if g is None:
                continue
            a = agg.setdefault(k, [0.0, 0])
            a[0] += g[metric]
            a[1] += 1
    ranked = sorted(agg.items(), key=lambda kv: -(kv[1][0] / max(1, kv[1][1])))
    return [k for k, _ in ranked[:N_KEY[metric]]]


def _ctx_weight(g: dict, team: str, key_status: list, played: dict,
                lam: float = None) -> float:
    if g["team"] != team:
        return LAMBDA_TEAM
    lam = LAMBDA_CTX if lam is None else lam
    if lam == 1.0:
        return 1.0
    pl = played.get(g["season"], {}).get((team, g["week"]), set())
    w = 1.0
    for k, act in key_status:
        if (k in pl) != act:
            w *= lam
    return w


def _ctx_weight_p(g: dict, team: str, key_p: list, played: dict,
                  lam: float = None) -> float:
    """_ctx_weight with each key teammate's P(plays this week) in place of a
    certain in/out: the game's expected weight. p in {0, 1} gives the same
    factors as _ctx_weight."""
    if g["team"] != team:
        return LAMBDA_TEAM
    lam = LAMBDA_CTX if lam is None else lam
    if lam == 1.0:
        return 1.0
    pl = played.get(g["season"], {}).get((team, g["week"]), set())
    w = 1.0
    for k, p in key_p:
        agree = p if k in pl else 1.0 - p
        w *= lam + (1.0 - lam) * agree
    return w


def _rate(hist, season, num_key, den_key, prior, k):
    """Recency-weighted rate, shrunk on its EFFECTIVE count (Kish)."""
    sw_num = sw_den = sw2 = 0.0
    for age, g in enumerate(hist):
        w = 0.5 ** (age / HL_RATE) * (1.0 if g["season"] == season else RHO_RATE)
        d = g[den_key]
        if d <= 0:
            continue
        sw_num += w * g[num_key]
        sw_den += w * d
        sw2 += w * w * d
    if sw_den <= 0:
        return prior, 0.0
    obs = sw_num / sw_den
    n_eff = (sw_den * sw_den) / sw2 if sw2 else 0.0
    return (obs * n_eff + prior * k) / (n_eff + k), n_eff


def project_team(team: str, season: int, week: int, active: set = None,
                 opponent: str = None, spread=None, total=None,
                 out_keys: set = None, avail: dict = None,
                 shares: bool = None, partial: bool = False) -> dict:
    """Every active player's opportunities, rates and means for one team-game.

    `active` is who plays (the backtest passes who actually did; live leaves
    it None and active_set() reads the last two games minus `out_keys`).
    `avail` (participation(): {"ts": {key: p}, "cs": {key: p}}, NFL_V2_FIX)
    makes that uncertain: None is the original arithmetic exactly.
    `shares` (default FIX_SHARES) prices the share with FIX_HL_SHARE and
    FIX_LAMBDA_CTX instead of HL_SHARE and LAMBDA_CTX.
    `partial` (v4) applies the target and carry normalisation part-way
    (NORM_PARTIAL); False is v3's arithmetic exactly.
    Returns {key: projection}. Never raises.
    """
    try:
        cur, pri = prep(season), prep(season - 1)
        shares = FIX_SHARES if shares is None else bool(shares)
        hl_share = FIX_HL_SHARE if shares else HL_SHARE
        lam = FIX_LAMBDA_CTX if shares else LAMBDA_CTX
        if active is None:
            active = active_set(team, season, week, out_keys)
        active = set(active or ())
        if avail is not None:
            avail = {m: {k: min(1.0, max(0.0, float((avail.get(m) or {}).get(k, 1.0))))
                         for k in active} for m in ("ts", "cs")}
            avail["ds"] = avail["ts"]
        played = {season: cur["played"], season - 1: pri["played"]}
        tv = team_volume(team, season, week, spread, total)
        keys = {m: _key_teammates(team, season, week, m) for m in N_KEY}
        rows = {}
        for k in active:
            hist = _history(k, season, week)
            if len(hist) < MIN_GAMES:
                continue
            pos = _pos(cur["pos"].get(k) or pri["pos"].get(k))
            r = {"key": k, "position": pos, "games": len(hist),
                 "games_current": sum(1 for g in hist if g["season"] == season),
                 "name": cur["names"].get(k) or pri["names"].get(k) or k}
            # A GAME HE LEFT EARLY IS NOT HIS ROLE. Saquon Barkley's week-4
            # 2026 game (7% of the carries, then out) was his most recent and so
            # weighed most, which priced him as a change-of-pace back the week he
            # came back. A game at under half his usual snap share counts
            # PARTIAL_W of a game.
            snaps = sorted(g["snap"] for g in hist if g.get("snap"))
            med_snap = snaps[len(snaps) // 2] if snaps else None
            for m in N_KEY:
                if avail is None:
                    ks = [(x, x in active) for x in keys[m] if x != k]
                    cw = _ctx_weight
                else:
                    ks = [(x, avail[m][x] if x in active else 0.0) for x in keys[m] if x != k]
                    cw = _ctx_weight_p
                num = den = 0.0
                for age, g in enumerate(hist):
                    w = (0.5 ** (age / hl_share)
                         * (1.0 if g["season"] == season else RHO_SHARE)
                         * cw(g, team, ks, played, lam))
                    if med_snap and g.get("snap") is not None and g["snap"] < 0.5 * med_snap:
                        w *= PARTIAL_W
                    num += w * g[m]
                    den += w
                prior = SHARE_PRIOR[m].get(pos, 0.0)
                r[m] = (num + K_SHARE * prior) / (den + K_SHARE) if den else prior
                r[m + "_n"] = round(den, 2)
            rp = RATE_PRIOR.get(pos, RATE_PRIOR["WR"])
            r["cr"], r["cr_n"] = _rate(hist, season, "rec", "tgt", rp["cr"], K_RATE["cr"])
            r["ypt"], r["ypt_n"] = _rate(hist, season, "rec_yds", "tgt", rp["ypt"], K_RATE["ypt"])
            r["ypc"], r["ypc_n"] = _rate(hist, season, "rush_yds", "car", rp["ypc"], K_RATE["ypc"])
            if pos == "QB":
                r["cmp"], _ = _rate(hist, season, "cmp", "att", QB_PRIOR["cmp"], K_RATE["cmp"])
                r["ypcmp"], _ = _rate(hist, season, "pass_yds", "cmp", QB_PRIOR["ypcmp"], K_RATE["ypcmp"])
                r["sack"], _ = _rate(hist, season, "sk", "drop", QB_PRIOR["sack"], K_RATE["sack"])
            rows[k] = r

        # ── normalise shares within the team ──────────────────────────────
        def _part(metric, f):
            """v4: the part of the normalisation factor a man keeps."""
            a = NORM_PARTIAL.get(metric) if partial else None
            return f if a is None else 1.0 + a * (f - 1.0)

        def _norm(metric, members, total):
            s = sum(rows[k][metric] for k in members)
            if s <= 0 or not members:
                return 1.0
            f = _part(metric, total / s)
            for k in members:
                rows[k][metric] *= f
            return f

        per_f = {}

        def _norm_p(metric, members, total):
            """Each man's share CONDITIONAL ON HIM PLAYING: his own raw share
            against the others' expected ones (their raw x P(plays)), with the
            entrants' share held back from the total (ENTRANT)."""
            if not members:
                return 1.0
            pm = avail[metric]
            total = max(0.0, total - ENTRANT.get(metric, 0.0))
            raw = {k: rows[k][metric] for k in members}
            sp = sum(pm[k] * raw[k] for k in members)
            fs = {}
            for k in members:
                s = sp - pm[k] * raw[k] + raw[k]
                fs[k] = _part(metric, total / s) if s > 0 else 1.0
            for k in members:
                rows[k][metric] = raw[k] * fs[k]
                per_f.setdefault(k, {})[metric] = fs[k]
            # the team-level figure reported beside each row: the rotation's
            # mean factor (each row carries its own in per_f)
            return sum(fs.values()) / len(fs)
        nf = _norm if avail is None else _norm_p
        recv = [k for k, r in rows.items() if r["position"] in ("WR", "TE", "RB")]
        f_ts = nf("ts", recv, TOT_TARGETS)
        backs = [k for k, r in rows.items() if r["position"] == "RB"]
        rb_tot = _rb_carry_share(team, season, week)
        f_cs = nf("cs", backs, rb_tot)
        # ONE QUARTERBACK STARTS. Proportional normalisation split Philadelphia's
        # dropbacks 86/14 between Tanner McKee and a backup whose share was
        # earned starting elsewhere a season ago. The starter (the highest share
        # among the active quarterbacks) takes QB1_SHARE — measured 0.972 per
        # team-game 2024-26, median 1.000 — and the rest split what is left.
        qbs = [k for k, r in rows.items() if r["position"] == "QB"]
        f_ds = 1.0
        if qbs:
            s0 = _qb_starter(qbs, rows, team, season, week)
            raw0 = rows[s0]["ds"]
            rest = [q for q in qbs if q != s0]
            rs = sum(rows[q]["ds"] for q in rest)
            f_ds = QB1_SHARE / raw0 if raw0 > 0 else 1.0
            rows[s0]["ds"] = QB1_SHARE
            for q in rest:
                rows[q]["ds"] = ((1.0 - QB1_SHARE) * rows[q]["ds"] / rs) if rs > 0 else 0.0

        dfac = _def_factors(season, week).get(opponent or "", {}) if opponent else {}
        of_ypa = float(dfac.get("pass_yds_per_att") or 1.0)
        of_cmp = float(dfac.get("completion_pct") or 1.0)
        of_ypc = float(dfac.get("rush_yds_per_att") or 1.0)
        for k, r in rows.items():
            r["targets"] = tv["targets"] * r["ts"]
            r["carries"] = tv["carries"] * r["cs"]
            r["dropbacks"] = tv["dropbacks"] * r["ds"]
            mu = {"receptions": r["targets"] * r["cr"] * of_cmp,
                  "receiving_yards": r["targets"] * r["ypt"] * of_ypa,
                  "rush_yards": r["carries"] * r["ypc"] * of_ypc}
            if r["position"] == "QB":
                r["pass_attempts"] = r["dropbacks"] * (1.0 - r["sack"])
                mu["pass_yards"] = (r["pass_attempts"] * r["cmp"] * of_ypa * r["ypcmp"])
            r["mu"] = mu
            pf = per_f.get(k, {})
            r["norm"] = {"ts": round(pf.get("ts", f_ts), 3), "cs": round(pf.get("cs", f_cs), 3),
                         "ds": round(f_ds, 3)}
            if avail is not None:
                r["p_play"] = {m: round(avail[m].get(k, 1.0), 3) for m in ("ts", "cs")}
            r["opp_factor"] = {"ypa": of_ypa, "cmp": of_cmp, "ypc": of_ypc}
            r["team_volume"] = {kk: (round(vv, 3) if isinstance(vv, float) else vv)
                                for kk, vv in tv.items() if kk != "weights"}
        return rows
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nfl model2: project_team %s %s w%s failed: %s",
                      team, season, week, exc)
        return {}


# ── production entry: one player-prop, v1's output shape ─────────────────────
_TEAM_CACHE = {}
_INJ = {"at": 0.0, "data": {}}
TEAM_CACHE_TTL = 600
INJ_TTL = 300
VOLUME_FLOOR = {"receiving_yards": ("targets", 3.0), "receptions": ("targets", 3.0),
                "rush_yards": ("carries", 6.0), "pass_yards": ("pass_attempts", 15.0)}


def injuries(max_age: float = INJ_TTL) -> dict:
    """The ESPN report, at most `max_age` seconds old (the rescan passes 0)."""
    import time
    from . import availability as _av
    if max_age <= 0 or time.time() - _INJ["at"] > max_age or not _INJ["data"]:
        d = _av.injuries()
        if d:
            _INJ.update(at=time.time(), data=d)
    return _INJ["data"]


def team_outs(team: str, inj: dict = None) -> set:
    from . import availability as _av
    return _av.out_keys(team, inj if inj is not None else injuries())


def _game_week(game: dict, season: int):
    from . import client
    from .board import _et_date
    d = _et_date((game or {}).get("kickoff"))
    return client.current_week(today=d) if d else client.current_week()


def project(player: str, prop: str, line: float = None, game: dict = None,
            season: int = None, week: int = None, inj: dict = None,
            fix: bool = None, v4: bool = None) -> dict:
    """v2 projection for one player-prop, in nfl.props.project()'s shape.

    {} when the player is out, not in the rotation, or has too little history;
    {"skipped": True, ...} below the volume floor, exactly as v1.

    `fix` is the version's say (props.project passes
    versions.applies("v2_fix", version), so pricing AS 2026.10.26-nfl-v2 is
    production's v2 to the digit); None leaves it to the NFL_V2_FIX switches.
    The env switches can only turn the fix off, never on for v2.
    `v4` likewise (versions.applies("v4_share", version)): the part-way
    normalisation and v4's probability table. None asks the live pin.
    """
    use_fix = FIX if fix is None else (FIX and bool(fix))
    use_shares = FIX_SHARES if fix is None else (FIX_SHARES and bool(fix))
    if v4 is None:
        from . import versions as _ver
        v4 = _ver.applies("v4_share")
    # v4 is built on the fixed v2: without the fix there is no v4.
    use_v4 = bool(v4) and use_fix and use_shares
    import time
    from . import client, props as _p, dist2 as _d
    from .usage import _norm_player
    try:
        if prop not in _p.SUPPORTED:
            return {}
        season = season or client.current_season()
        team = (game or {}).get("player_team")
        if not team:
            return {}
        week = week or _game_week(game, season)
        inj = injuries() if inj is None else inj
        outs = team_outs(team, inj)
        key = _norm_player(player)
        if key in outs:
            return {}
        act = active_set(team, season, week, outs)
        # Back off the report, or listed by the book for this team: in.
        for k, v in (inj or {}).items():
            if v.get("team") == team and k not in outs and k not in act and _history(k, season, week):
                act.add(k)
        if key not in act and _history(key, season, week):
            act.add(key)
        # NFL_V2_FIX: the rotation is uncertain — weight each man by his
        # probability of playing (see FIX at the top of this module).
        avail = None
        if use_fix:
            from . import availability as _av
            qs = {k for k, v in (inj or {}).items()
                  if v.get("team") == team and _av.is_questionable(v.get("status"))}
            avail = participation(team, season, week, act, qs)
        sig = (team, season, week, tuple(sorted(act)), (game or {}).get("player_spread"),
               (game or {}).get("total"), (game or {}).get("opponent_team"),
               tuple((m, tuple(sorted(avail[m].items()))) for m in sorted(avail))
               if avail else None, use_shares, use_v4)
        hit = _TEAM_CACHE.get(sig)
        if not hit or time.time() - hit[0] > TEAM_CACHE_TTL:
            rows = project_team(team, season, week, active=act,
                                opponent=(game or {}).get("opponent_team"),
                                spread=(game or {}).get("player_spread"),
                                total=(game or {}).get("total"), avail=avail,
                                shares=use_shares, partial=use_v4)
            _TEAM_CACHE[sig] = (time.time(), rows)
            if len(_TEAM_CACHE) > 400:
                for k in sorted(_TEAM_CACHE, key=lambda s: _TEAM_CACHE[s][0])[:200]:
                    _TEAM_CACHE.pop(k, None)
        else:
            rows = hit[1]
        r = rows.get(key)
        if not r or prop not in r["mu"]:
            return {}
        mu = r["mu"][prop]
        vol = (r.get("pass_attempts") if prop == "pass_yards"
               else r["carries"] if prop == "rush_yards" else r["targets"])
        fname, floor = VOLUME_FLOOR[prop]
        if vol is None or vol < floor:
            return {"skipped": True, "player": r["name"], "prop": prop,
                    "reason": f"{(vol or 0):.1f} {fname} is below the {floor:.0f} "
                              f"the model was fitted on"}
        cv = _p.cv_for(prop, vol)
        drivers = {"targets": round(r["targets"], 1), "target_share": round(r["ts"], 4),
                   "catch_rate": round(r["cr"], 4), "yards_per_target": round(r["ypt"], 3)}
        if prop == "rush_yards":
            drivers = {"carries": round(r["carries"], 1), "carry_share": round(r["cs"], 4),
                       "yards_per_carry": round(r["ypc"], 3)}
        elif prop == "pass_yards":
            drivers = {"pass_attempts": round(r["pass_attempts"], 1),
                       "dropback_share": round(r["ds"], 4),
                       "completion_pct": round(r["cmp"], 4),
                       "yards_per_completion": round(r["ypcmp"], 3),
                       "yards_per_attempt": round(r["cmp"] * r["opp_factor"]["ypa"]
                                                  * r["ypcmp"], 3)}
        elif prop == "receptions":
            drivers.pop("yards_per_target", None)
        tv = r["team_volume"]
        out = {
            "sport": "nfl", "prop": prop, "player": r["name"], "position": r["position"],
            "model_version": "v2",
            "projection": round(mu, 2), "projection_mean": round(mu, 2),
            "sd": round(mu * cv, 2), "cv": round(cv, 4), "cv_volume": round(vol, 2),
            "games_in_window": r["games"],
            "window": ("current season" if r["games_current"] == r["games"]
                       else "current + prior season" if r["games_current"]
                       else "prior season only"),
            "drivers": drivers,
            "volume": {"pass_att": tv.get("dropbacks"), "rush_att": tv.get("carries"),
                       "targets": tv.get("targets"), "weights": None,
                       "market_known": tv.get("market_known"),
                       "pass_att_sd": None, "rush_att_sd": None},
            "market": {"spread": (game or {}).get("player_spread"),
                       "total": (game or {}).get("total")},
            "opponent": (game or {}).get("opponent_team"),
            "opponent_factor": round(r["opp_factor"]["ypc" if prop == "rush_yards"
                                                      else "cmp" if prop == "receptions"
                                                      else "ypa"], 4),
            "opponent_basis": "def blended through last week",
            "opponent_rank": _p._opp_rank((game or {}).get("opponent_team"), prop),
            "script_applied": bool(tv.get("market_known")),
            "role_change": None,
            "availability": {"out": sorted(outs)[:20],
                             "norm": r["norm"]["ts" if prop in ("receptions", "receiving_yards")
                                               else "cs" if prop == "rush_yards" else "ds"],
                             "fix": use_fix, "fix_shares": use_shares},
        }
        if use_v4:
            out["availability"]["v4"] = True
        if isinstance(line, (int, float)):
            e = _d.p_over(prop, mu, float(line), vol, v4=use_v4)
            if e:
                mr = e.get("median_ratio")
                fair = round(mu * float(mr), 2) if isinstance(mr, (int, float)) and mr > 0 else None
                # The anchor sits on the CALIBRATED side — K_MARKET was refitted
                # on it (best 0.25, bootstrap median 0.30).
                side_p = e["p_over"] if e["lean"] == "OVER" else e["p_under"]
                out.update({"line": line, "p_over": e["p_over"], "p_under": e["p_under"],
                            "p_over_raw": e["p_over_raw"], "lean": e["lean"],
                            "median_ratio": mr, "fair_line": fair, "dist_basis": e["basis"],
                            "conf_market": round(_d.anchored(side_p), 4)})
                if isinstance(fair, (int, float)):
                    out["projection"] = fair
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nfl model2 project failed (%s %s): %s", player, prop, exc)
        return {}


def _qb_starter(qbs: list, rows: dict, team: str, season: int, week: int) -> str:
    """Which active quarterback starts.

    THE DEPTH CHART FIRST (dated, 2025+ schema), then each man's plain
    recency-weighted dropback share for this team — NOT the context-weighted
    one, which scores a returning starter and the backup who started while he
    was out nearly alike and leaves the pick to file order.
    """
    try:
        from .usage import depth_rank
        ranked = []
        for q in qbs:
            pos, rk = depth_rank(rows[q]["name"], season=season, before_week=week)
            if pos == "QB" and isinstance(rk, int):
                ranked.append((rk, q))
        if ranked:
            return min(ranked)[1]
    except Exception:  # noqa: BLE001 — fall through to the shares
        pass
    best, best_s = qbs[0], -1.0
    for q in qbs:
        num = den = 0.0
        for age, g in enumerate(_history(q, season, week)):
            if g["team"] != team:
                continue
            w = 0.5 ** (age / 6.0) * (1.0 if g["season"] == season else RHO_SHARE)
            num += w * g["ds"]
            den += w
        s = num / den if den else 0.0
        if s > best_s:
            best, best_s = q, s
    return best


def _rb_carry_share(team: str, season: int, week: int) -> float:
    """The backs' share of team carries, recency-weighted, shrunk to 0.80."""
    cur, pri = prep(season), prep(season - 1)
    num = den = 0.0
    age = 0
    for src, yr in ((cur, season), (pri, season - 1)):
        wks = sorted((w for w in src["teams"].get(team, {})
                      if (yr != season or w < week)), reverse=True)
        for w in wks:
            tg = src["teams"][team][w]
            rb = sum(g["car"] for k in src["played"].get((team, w), ())
                     for g in [src["pg"].get((team, w, k))]
                     if g is not None and _pos(src["pos"].get(k)) == "RB")
            ww = 0.5 ** (age / HL_TEAM) * (1.0 if yr == season else RHO_TEAM)
            age += 1
            if tg["carries"]:
                num += ww * rb / tg["carries"]
                den += ww
    return (num + 4.0 * 0.80) / (den + 4.0)
