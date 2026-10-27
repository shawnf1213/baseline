"""
NBA player usage — what a player actually does per game, and how reliably.

MINUTES ARE THE MASTER VARIABLE. Every counting stat on this board is minutes
times a per-minute rate, and the two fail in different ways: the rate is
reasonably stable for a given player, while minutes move with rotation, foul
trouble, blowouts and coaching whim. A projection that gets the rate right and
the minutes wrong is wrong. So minutes are projected explicitly, their
STABILITY is measured, and an unstable rotation is a confidence penalty rather
than a silently wider number.

This is the NBA equivalent of what expected sets does in tennis and what the
game-script volume mixture does in NFL: the one term everything else is scaled
by.

RECENCY IS WEIGHTED, NOT WINDOWED. A flat "last 10" throws away the other sixty
games and lurches when the tenth game ages out; a flat season average cannot see
a player who took over the offence in February. Both are available, and the
projection blends them — last 10 heaviest, season as the base — so a role change
shows up quickly without a two-game hot streak rewriting the number.

EVERY SERIES IS NEWEST-FIRST. stats.nba.com returns game logs in that order and
this module preserves it; a silent re-sort is how "last 10" becomes "first 10".

Rule 2 throughout: never raises, returns {} and says why.
"""

import logging
import math
import os
import statistics as _st

log = logging.getLogger("baseline.nba.usage")

# The per-game stats this module tracks. Combos are SUMS of these and are never
# modelled independently — see props.COMBO_PARTS for why.
BASE_STATS = ("pts", "reb", "ast", "fg3m", "nba_fantasy_pts")

# ── COMBO SPREAD IS MEASURED, NOT ASSUMED ────────────────────────────────────
# The combo PROJECTION is the sum of its component projections, so the card can
# never show a PRA that disagrees with the points, rebounds and assists printed
# beside it. Its SPREAD cannot be built the same way: sd(A+B) only equals
# sqrt(sd(A)^2 + sd(B)^2) when A and B are independent, and these are not —
# points and assists both rise when a player has the ball and the game is fast,
# while points and rebounds pull apart by role.
#
# Assuming independence would understate the spread of a positively-correlated
# combo, which is the dangerous direction: it inflates the edge-to-variance
# ratio and hands a compounded prop a confidence it has not earned. So the combo
# series is built PER GAME from the player's own log and its sigma measured
# directly, which carries the real correlation without having to estimate it.
COMBO_PARTS = {
    "pra": ("pts", "reb", "ast"),
    "pr":  ("pts", "reb"),
    "pa":  ("pts", "ast"),
    "ra":  ("reb", "ast"),
}

# ── RECENCY WEIGHTS ──────────────────────────────────────────────────────────
# Geometric decay over the newest games, then the season mean underneath. The
# half-life is deliberately gentle: NBA per-game output is noisy enough that an
# aggressive decay turns one 40-point night into a projection.
#
# RECENT_W is how much of the blend the weighted-recent term carries; the rest
# is the season mean. 0.65 was chosen so a player whose last 10 differ from his
# season by 4 points moves ~2.6 — visible, not whipsawed.
RECENT_N = 10
RECENT_HALFLIFE = 5.0
RECENT_W = float(os.getenv("NBA_RECENT_WEIGHT", "0.65") or 0.65)

# Sigma is measured over this many games — the spread the EVR grade reads.
SIGMA_N = 20

# ── ROTATION RISK ────────────────────────────────────────────────────────────
# Coefficient of variation of MINUTES over the recent window. Measured on the
# live 2025-26 season: a stable starter sits near 0.13 (Maxey 38.0 +/- 5.0), a
# genuine rotation player near 1.0 (Keshad Johnson 8.7 +/- 8.6). The bands below
# are set from that spread.
#
# This is a CONFIDENCE penalty, never a projection adjustment. The expected
# minutes are still the expected minutes; what rotation risk changes is how much
# the number should be trusted — the same treatment tennis gives a high-variance
# player.
ROTATION_STABLE = 0.25
ROTATION_RISKY = 0.45

# A player below this many minutes is not a prop, he is a lottery ticket. The
# board refuses rather than pricing him — same philosophy as nfl VOLUME_FLOOR:
# below the volume the model was fitted on the SHAPE is different, not merely
# noisier.
MIN_MINUTES = float(os.getenv("NBA_MIN_MINUTES", "12.0") or 12.0)

# Minimum games before a player can be priced at all.
MIN_GAMES = int(os.getenv("NBA_MIN_GAMES", "8") or 8)

# ── INACTIVITY ───────────────────────────────────────────────────────────────
# Days since last appearance. The tennis module treats a long gap as an amber
# then red warning with a confidence penalty, and the reason transfers exactly:
# a player returning from a month out is not the player the game log describes.
# In the NBA the scale is shorter because the schedule is denser — a healthy
# starter plays every 2-3 days, so 7 days is already unusual and 14 is a real
# absence.
STALE_AMBER_DAYS = 7
STALE_RED_DAYS = 14


# ── THE EARLY SEASON (operator, 2026-10-16: "i dont want to wait until early
# december to start releasing nba") ─────────────────────────────────────────
# Without this, nothing is priced before a player's 8th game of the season and
# confidence cannot reach the 60 floor before about game 25. Replayed on the
# opening weeks of 2025-26 (docs/signals/nba-minutes-study-2026-10-16.md), a
# blend of last season into the current one prices a team's first three games
# as accurately as the current-season model prices games 9-20, and beats it
# from game 4:
#
#   MINUTES  (n x current blend + 1 x last season's mean minutes) / (n + 1).
#            Last season is DROPPED for a player who changed team — his old
#            role says little about the new one (the fit preferred zero), so
#            he waits for his first game with the new team.
#   RATES    current-season per-minute rate shrunk toward last season's
#            season-long per-minute rate, last season worth PRIOR_RATE_WEIGHT
#            games (fitted per stat: points 6, rebounds 8, assists 4, threes 8).
#   SPREAD   sigma and the per-game means come from the player's last 20 games
#            across the two seasons.
#
# The prior's weight fades to zero between games EARLY_FULL and EARLY_UNTIL,
# so the switch back to the standard path is continuous. A player without a
# usable prior season (rookies; under PRIOR_MIN_GAMES last season) keeps the
# standard rule of MIN_GAMES current-season games.
EARLY_FULL = 20
EARLY_UNTIL = int(os.getenv("NBA_EARLY_UNTIL", "30") or 30)
PRIOR_MIN_GAMES = 10
PRIOR_MIN_WEIGHT = 1.0
PRIOR_RATE_WEIGHT = {"pts": 6.0, "reb": 8.0, "ast": 4.0, "fg3m": 8.0,
                     "nba_fantasy_pts": 6.0}

# ── LAST SEASON'S MINUTES, DISCOUNTED (2026.10.22-prior-minutes) ─────────────
# The minutes prior is last season's full-season mean, and the next autumn
# runs below it. Same-team players (>= 15 min, >= 10 games last season) played
# 0.959 x last season's minutes over their first 10 games in 2024-25 and 0.949
# in 2025-26 (n = 218 / 221; team changers 0.90, but their prior is dropped
# anyway). Per-minute RATES did not fall (points 1.02, rebounds 1.00, assists
# 1.00 on the same players), so only the minutes prior is discounted. Opening
# night ran lower again (2.1 below on the mean) — not modelled apart, because
# the prior's weight halves after one game. Measured 2026-10-22 after the
# 10/21 slate projected 2.9 minutes too many on the median priced player.
PRIOR_MINUTES_RATIO = float(os.getenv("NBA_PRIOR_MINUTES_RATIO", "0.954") or 0.954)


# ── SHOTS (2026.10.21-points-by-shot) ────────────────────────────────────────
# Two-point, three-point and free-throw ATTEMPTS per minute, with the same
# recency blend and early-season prior as every other rate, plus the makes and
# attempts behind each percentage (this season and last). nba/shots.py builds
# points from them. Prior weights in games, as PRIOR_RATE_WEIGHT: threes take
# the threes weight, twos and free throws the points weight.
SHOT_STATS = ("fg2a", "fg3a", "fta")
SHOT_PRIOR_RATE_WEIGHT = {"fg2a": 6.0, "fg3a": 8.0, "fta": 6.0}
_SHOT_TOTAL_COLS = ("fg2m", "fg2a", "fg3m", "fg3a", "ftm", "fta")


def _shot_value(r: dict, col: str):
    """One game's shot figure; twos are field goals minus threes. None when the
    row does not carry it."""
    def _f(k):
        v = r.get(k)
        if isinstance(v, (int, float)) and not (isinstance(v, float) and math.isnan(v)):
            return float(v)
        return None
    if col in ("fg2a", "fg2m"):
        a, b = _f("fga" if col == "fg2a" else "fgm"), _f("fg3a" if col == "fg2a" else "fg3m")
        return (a - b) if a is not None and b is not None else None
    return _f(col)


def _shot_series(rows: list, col: str) -> list:
    return [v for v in (_shot_value(r, col) for r in rows) if v is not None]


def _shot_totals(rows: list) -> dict:
    out = {}
    for col in _SHOT_TOTAL_COLS:
        s = _shot_series(rows, col)
        out[col] = float(sum(s)) if s else 0.0
    return out


def _shot_blend_rate(rows: list, col: str, min_mean: float):
    """The blended per-game attempts over the window's mean minutes — the same
    construction as per_min for the base stats. None when empty."""
    s = _shot_series(rows, col)
    if not s or min_mean <= 0:
        return None
    return (RECENT_W * _weighted_recent(s) + (1 - RECENT_W) * (sum(s) / len(s))) / min_mean


def _weighted_recent(series: list) -> float:
    """Geometrically-decayed mean of the newest RECENT_N values."""
    vals = [v for v in series[:RECENT_N] if isinstance(v, (int, float))]
    if not vals:
        return 0.0
    lam = math.log(2) / RECENT_HALFLIFE
    ws = [math.exp(-lam * i) for i in range(len(vals))]
    return sum(v * w for v, w in zip(vals, ws)) / sum(ws)


def _series(rows: list, col: str) -> list:
    out = []
    for r in rows:
        v = r.get(col)
        if isinstance(v, (int, float)) and not (isinstance(v, float) and math.isnan(v)):
            out.append(float(v))
    return out


def _player_rows(df, key: str, as_of=None, played_only: bool = False) -> list:
    """One player's rows from a game-log frame, newest first. [] when none."""
    import pandas as pd
    from . import client as _c
    if df is None or not len(df) or "player_name" not in df.columns:
        return []
    if "_key" in df.columns:
        d = df[df["_key"] == key]
    else:
        d = df[df["player_name"].astype(str).map(_c._norm_name) == key]
    if not len(d):
        return []
    if as_of is not None:
        d = d[d["game_date"] < pd.Timestamp(as_of)]
    d = d.sort_values("game_date", ascending=False)
    rows = d.to_dict("records")
    if played_only:
        rows = [r for r in rows if isinstance(r.get("min"), (int, float))
                and not (isinstance(r.get("min"), float) and math.isnan(r.get("min")))
                and float(r.get("min")) > 0]
    return rows


def _splits(rows: list) -> dict:
    """Home / away averages per stat and per combo from `matchup`."""
    splits = {}
    home_rows = [r for r in rows if " vs. " in str(r.get("matchup") or "")]
    away_rows = [r for r in rows if " @ " in str(r.get("matchup") or "")]
    for col in BASE_STATS:
        h = _series(home_rows, col)
        aw = _series(away_rows, col)
        if not h and not aw:
            continue
        splits[col] = {
            "home": round(sum(h) / len(h), 3) if h else None,
            "away": round(sum(aw) / len(aw), 3) if aw else None,
            "home_games": len(h), "away_games": len(aw),
        }
    for combo, parts in COMBO_PARTS.items():
        def _sum_series(rs):
            out = []
            for r in rs:
                vals = [r.get(p) for p in parts]
                if all(isinstance(v, (int, float)) and not (
                        isinstance(v, float) and math.isnan(v)) for v in vals):
                    out.append(float(sum(vals)))
            return out
        h, aw = _sum_series(home_rows), _sum_series(away_rows)
        if h or aw:
            splits[combo] = {
                "home": round(sum(h) / len(h), 3) if h else None,
                "away": round(sum(aw) / len(aw), 3) if aw else None,
                "home_games": len(h), "away_games": len(aw),
            }
    return splits


def _window_rate(rows: list, col: str):
    """The production per-minute rate over a window (newest first): the
    blended stat over the mean of the newest RECENT_N minutes. None if empty."""
    s = _series(rows, col)
    mins = _series(rows, "min")
    recent = mins[:RECENT_N]
    mmean = (sum(recent) / len(recent)) if recent else 0.0
    if not s or mmean <= 0:
        return None
    b = RECENT_W * _weighted_recent(s) + (1 - RECENT_W) * (sum(s) / len(s))
    return b / mmean


def _early_usage(player: str, key: str, season: int, as_of=None,
                 team: str = None, version: str = None):
    """The early-season usage (see EARLY_UNTIL). None when the standard path
    applies (enough current-season games, or no usable prior season); a
    {"skipped": ...} dict for a team changer who has not played for his new
    team yet; otherwise the usage dict, in the standard shape plus the
    early-season fields."""
    import pandas as pd
    from . import client as _c
    from . import versions as _v
    cur_df = _c.load("player_game_logs", season)
    prev_df = _c.load("player_game_logs", season - 1)
    cur = _player_rows(cur_df, key, as_of, played_only=True)
    n = len(cur)
    if n >= EARLY_UNTIL:
        return None
    prev = _player_rows(prev_df, key, None, played_only=True)
    if len(prev) < PRIOR_MIN_GAMES:
        return None

    # WHO HE PLAYS FOR NOW: the book's team (passed by the board), else his
    # newest game this season, else this autumn's exhibitions.
    prior_team = _c.normalize_team(str(prev[0].get("team_abbreviation") or ""))
    cur_team = _c.normalize_team(team) if team else ""
    if not cur_team and cur:
        cur_team = _c.normalize_team(str(cur[0].get("team_abbreviation") or ""))
    if not cur_team:
        pre_rows = _player_rows(_c.load("player_game_logs", season, pre=True),
                                key, as_of, played_only=True)
        if pre_rows:
            cur_team = _c.normalize_team(str(pre_rows[0].get("team_abbreviation") or ""))
    moved = bool(cur_team and prior_team and cur_team != prior_team)

    fade = 1.0 if n <= EARLY_FULL else max(
        0.0, (EARLY_UNTIL - n) / float(EARLY_UNTIL - EARLY_FULL))
    k_min = 0.0 if moved else PRIOR_MIN_WEIGHT * fade
    if n == 0 and k_min <= 0:
        return {"skipped": True, "moved_wait": True,
                "player": str(prev[0].get("player_name") or player),
                "reason": (f"changed team ({prior_team} to {cur_team}) — priced "
                           f"from his first game with {cur_team}")}

    cur_min = _series(cur, "min")
    prev_min = _series(prev, "min")
    c_min = (RECENT_W * _weighted_recent(cur_min) + (1 - RECENT_W) * (
        sum(cur_min) / len(cur_min))) if cur_min else None
    # LAST SEASON'S FULL-SEASON MEAN, not its final 20 games: late-season rest,
    # tanking and injury cover distort the last 20 (a star rested in April, a
    # bench player handed 30 minutes). Measured on a team's first three games,
    # same-team players: MAE 5.78 vs 6.23 minutes (2025-26, n=690) and 4.91 vs
    # 5.48 (2024-25, n=699), bias roughly halved both years.
    p_min_raw = sum(prev_min) / len(prev_min)
    p_disc = PRIOR_MINUTES_RATIO if _v.applies("prior_minutes_discount", version) else 1.0
    p_min = p_min_raw * p_disc

    # ── THIS SEASON'S ROLE (2026.10.27-role-prior) ──────────────────────────
    # Operator 2026-10-27: "i also want all rosters, roles, and minutes for
    # every team this season found and inputted, use this seasons games only
    # as much as possible before falling back to old data". The role is read
    # off THIS season's starts through last night (nba/rotation.py, rebuilt
    # every morning). When it differs from last season's — a bench player now
    # starting, a starter now on the bench — last season's full-season mean
    # describes the other role, so the prior becomes last season's minutes IN
    # THE ROLE HE HOLDS NOW (rotation.PRIOR_ROLE_MIN_GAMES of them), and
    # without that sample it is dropped, as it is for a team changer. Same
    # role: unchanged. Replayed on 2025-26 with the real starters
    # (docs/signals/nba-rotation-study-2026-10-25.md) it fired on 5.9% of
    # player-games and cut their error 4.936 -> 4.917. Live scans only: the
    # snapshot is as of last night, so a dated re-run (as_of) does not read it.
    role_note, role_entry = None, None
    if n and k_min > 0 and as_of is None and _v.applies("rotation_role_prior", version):
        try:
            from . import rotation as _rot
            role_entry = _rot.entry(cur[0].get("player_id"), key)
            if (role_entry and role_entry.get("prior_role") and role_entry.get("role")
                    and role_entry["prior_role"] != role_entry["role"]):
                pm = role_entry.get("prior_minutes_in_role")
                if ((role_entry.get("prior_games_in_role") or 0) >= _rot.PRIOR_ROLE_MIN_GAMES
                        and isinstance(pm, (int, float)) and pm > 0):
                    p_min_raw = float(pm)
                    p_min = p_min_raw * p_disc
                    role_note = (f"{role_entry['role']} this season, {role_entry['prior_role']} last "
                                 f"season: prior = last season as a {role_entry['role']} "
                                 f"({role_entry['prior_games_in_role']} games, {pm:.1f} min)")
                else:
                    k_min = 0.0
                    role_note = (f"{role_entry['role']} this season, {role_entry['prior_role']} last "
                                 f"season, under {_rot.PRIOR_ROLE_MIN_GAMES} games in this role "
                                 f"then: prior dropped, this season only")
        except Exception as exc:  # noqa: BLE001 — Rule 2: the role is an input, never a failure
            log.warning("nba usage: role read failed for %s: %s", player, str(exc)[:120])
    minutes = (((n * c_min) if n else 0.0) + k_min * p_min) / (n + k_min)

    tot_prev = sum(prev_min)
    per_min, rate_parts = {}, {}
    for col in BASE_STATS:
        prior_rate = None
        if tot_prev > 0 and col in prev[0]:
            prior_rate = sum(float(r.get(col) or 0) for r in prev) / tot_prev
        cur_rate = _window_rate(cur, col) if n else None
        k = PRIOR_RATE_WEIGHT.get(col, 6.0) * fade
        num = den = 0.0
        if cur_rate is not None:
            num += n * cur_rate
            den += n
        if prior_rate is not None and k > 0:
            num += k * prior_rate
            den += k
        if den:
            per_min[col] = num / den
            rate_parts[col] = {"current": (round(cur_rate, 5) if cur_rate is not None else None),
                               "prior": (round(prior_rate, 5) if prior_rate is not None else None),
                               "prior_weight": round(k, 2)}

    # Shot attempts per minute, on the same prior rule as the rates above.
    shot_rate, shot_parts = {}, {}
    _cur_m10 = (sum(cur_min[:RECENT_N]) / len(cur_min[:RECENT_N])) if cur_min else 0.0
    for col in SHOT_STATS:
        prior_rate = (sum(_shot_series(prev, col)) / tot_prev) if tot_prev > 0 else None
        cur_rate = _shot_blend_rate(cur, col, _cur_m10) if n else None
        k = SHOT_PRIOR_RATE_WEIGHT[col] * fade
        num = den = 0.0
        if cur_rate is not None:
            num += n * cur_rate
            den += n
        if prior_rate is not None and k > 0:
            num += k * prior_rate
            den += k
        if den:
            shot_rate[col] = num / den
            shot_parts[col] = {"current": (round(cur_rate, 5) if cur_rate is not None else None),
                               "prior": (round(prior_rate, 5) if prior_rate is not None else None),
                               "prior_weight": round(k, 2)}

    # Spread and per-game means over his last 20 games across the two seasons.
    combined = cur + prev
    stats, sigma = {}, {}
    for col in BASE_STATS:
        s = _series(combined[:SIGMA_N], col)
        if len(s) > 1:
            sigma[col] = _st.pstdev(s)
            stats[col] = sum(s) / len(s)
    for combo, parts in COMBO_PARTS.items():
        series = []
        for r in combined[:SIGMA_N]:
            vals = [r.get(p) for p in parts]
            if all(isinstance(v, (int, float)) and not (
                    isinstance(v, float) and math.isnan(v)) for v in vals):
                series.append(float(sum(vals)))
        if len(series) > 1:
            sigma[combo] = _st.pstdev(series)
            stats[combo] = sum(series) / len(series)

    # THIS SEASON'S per-game means, kept apart (2026.10.22-recency). The
    # confidence's "recent form" read compares these with the line — not the
    # 20-game window above, which in the early season is mostly LAST season,
    # and last season's averages sit above this autumn's lines.
    stats_current = {}
    for col in BASE_STATS:
        s = _series(cur[:RECENT_N], col)
        if s:
            stats_current[col] = sum(s) / len(s)
    for combo, parts in COMBO_PARTS.items():
        series = []
        for r in cur[:RECENT_N]:
            vals = [r.get(p) for p in parts]
            if all(isinstance(v, (int, float)) and not (
                    isinstance(v, float) and math.isnan(v)) for v in vals):
                series.append(float(sum(vals)))
        if series:
            stats_current[combo] = sum(series) / len(series)

    comb_min = _series(combined[:RECENT_N], "min")
    min_sd = _st.pstdev(comb_min) if len(comb_min) > 1 else 0.0
    min_mean = (sum(comb_min) / len(comb_min)) if comb_min else 0.0
    min_cv = (min_sd / min_mean) if min_mean > 0 else 0.0
    rotation = ("stable" if min_cv <= ROTATION_STABLE
                else "variable" if min_cv <= ROTATION_RISKY else "volatile")

    # Inactivity against his TEAM's games this season: before opening night
    # nobody is stale; once his team has played, missing all of it is.
    days_since, stale, last_date = None, None, None
    try:
        ref = pd.Timestamp(as_of) if as_of is not None else None
        if n:
            last_date = cur[0].get("game_date")
            league_last = cur_df["game_date"].max()
            if ref is not None:
                league_last = min(league_last, ref)
            days_since = max(0, int((league_last - pd.Timestamp(last_date)).days))
            if days_since >= STALE_RED_DAYS:
                stale = "red"
            elif days_since >= STALE_AMBER_DAYS:
                stale = "amber"
        elif len(cur_df) and cur_team and "team_abbreviation" in cur_df.columns:
            tg = cur_df[cur_df["team_abbreviation"].astype(str).map(_c.normalize_team) == cur_team]
            if ref is not None:
                tg = tg[tg["game_date"] < ref]
            team_games = int(tg["game_id"].nunique()) if len(tg) else 0
            if team_games:
                first = tg["game_date"].min()
                league_last = cur_df["game_date"].max() if ref is None else min(cur_df["game_date"].max(), ref)
                days_since = max(0, int((league_last - first).days))
                stale = "red" if team_games >= 3 else "amber"
    except Exception:  # noqa: BLE001
        pass

    teams_cur = sorted({_c.normalize_team(str(r.get("team_abbreviation") or "")) for r in cur} - {""})
    newest = (cur or prev)[0]
    try:
        pid = int(newest.get("player_id")) if newest.get("player_id") is not None else None
    except (TypeError, ValueError):
        pid = None
    if n == 0:
        window = f"opening: last season's role ({len(prev)} games, same team)"
    else:
        window = (f"early season: {n} game{'s' if n != 1 else ''} this season"
                  f" + last season{' (new team: minutes from this season only)' if moved else ''}")
    return {
        "player": str(newest.get("player_name") or player),
        "player_id": pid,
        "team": cur_team or prior_team,
        "teams_this_season": teams_cur or [cur_team or prior_team],
        "traded": len(teams_cur) > 1,
        # The evidence behind the rates — this season plus the faded share of
        # last season. The confidence sample-size score reads it.
        "games": n + int(round(len(prev) * fade)),
        "games_current": n,
        "prior_games": len(prev),
        "prior_team": prior_team,
        "moved": moved,
        "early_season": True,
        "prior_fade": round(fade, 2),
        "window": window,
        "minutes": round(minutes, 2),
        "minutes_current": round(c_min, 2) if c_min is not None else None,
        "minutes_prior": round(p_min, 2),
        "minutes_prior_raw": round(p_min_raw, 2),
        "minutes_prior_weight": round(k_min, 2),
        # This season's role as the prior read it (2026.10.27-role-prior):
        # None when no role was read (opening night, a dated re-run, an
        # earlier version, or the snapshot does not know him).
        "minutes_role": ({"role": role_entry.get("role"), "prior_role": role_entry.get("prior_role"),
                          "since": role_entry.get("since"), "role_games": role_entry.get("role_games"),
                          "starts": role_entry.get("starts"), "as_of": role_entry.get("as_of"),
                          "used": role_note}
                         if role_entry else None),
        "minutes_sd": round(min_sd, 2),
        "minutes_cv": round(min_cv, 3),
        "minutes_series": [round(x, 1) for x in cur_min[:RECENT_N]],
        "minutes_recent_w": round(_weighted_recent(cur_min), 2) if cur_min else round(p_min, 2),
        "minutes_season": round(sum(cur_min) / len(cur_min), 2) if cur_min else round(p_min, 2),
        "minutes_last3": (round(sum(cur_min[:3]) / len(cur_min[:3]), 2) if cur_min else None),
        "rotation": rotation,
        "stats": {k: round(v, 3) for k, v in stats.items()},
        "stats_current": {k: round(v, 3) for k, v in stats_current.items()},
        "sigma": {k: round(v, 3) for k, v in sigma.items()},
        "per_min": {k: round(v, 5) for k, v in per_min.items()},
        "rate_parts": rate_parts,
        "shots": {"per_min": {k: round(v, 5) for k, v in shot_rate.items()},
                  "rate_parts": shot_parts, "cur": _shot_totals(cur),
                  "prior": _shot_totals(prev), "prior_games": len(prev)},
        "splits": _splits(combined),
        "days_since_last": days_since,
        "stale": stale,
        "last_game": (str(last_date)[:10] if last_date is not None else None),
        "preseason": False,
    }


def player_usage(player: str, season: int = None, as_of=None,
                 preseason: bool = False, team: str = None,
                 version: str = None) -> dict:
    """Per-game usage for one player. {} when there is not enough to price.

    Returns the blended per-game mean for every base stat, the sigma the EVR
    grade reads, projected minutes, rotation risk, rest state and the window the
    numbers came from.

    `as_of` (a date) restricts the log to games BEFORE it — used by the backtest
    and by the reproducibility check, so a trace can be re-run against the same
    information the live scan had.

    `preseason` says the game being priced is an EXHIBITION (operator,
    2026-10-08: "a better estimate on playing minutes"). Then:

        MINUTES  come from the player's OWN preseason appearances this autumn
                 (the same recency blend, over that series), because an
                 exhibition's minutes have nothing to do with last April's —
                 starters play 15-25, the final game is a dress rehearsal,
                 and a rested veteran plays none.
        RATES    (per-minute production, sigma, home/away splits) still come
                 from the standard window — the prior regular season until the
                 current one has rows — because three exhibition box scores
                 cannot measure a rate.

    So the projection is preseason minutes x regular-season rate, labelled as
    such on the row. A player with fewer than PRE_MIN_GAMES preseason
    appearances (minutes > 0) is NOT priced: one game is a data point, not a
    role. The regular-season path is untouched by this argument.

    `team` is the team the board row says he plays for tonight (the early-
    season path uses it to tell a team changer from a returning player).
    `version` prices as an earlier model version (nba/versions.py); before
    2026.10.16-early-season the early-season path does not exist.
    """
    from . import client as _c
    from . import versions as _v
    try:
        season = season or _c.current_season()
        if not preseason and _v.applies("early_season", version):
            _early = _early_usage(player, _c._norm_name(player), season,
                                  as_of, team, version=version)
            if _early is not None:
                if _early.get("skipped"):
                    log.info("nba usage: %s — %s", player, _early.get("reason"))
                return _early
        df = _c.load("player_game_logs", season)
        window = "current season"
        # ── THE PRIOR-SEASON FALLBACK, LABELLED ─────────────────────────────
        # Before opening night the current season has no rows at all. NFL hit
        # exactly this in week 1 and the answer there is the answer here: price
        # on last season if asked, but SAY SO on the row, and let board.py
        # decide whether a labelled row is allowed to post. A projection built
        # on a player's role from eight months ago is not wrong, it is
        # uninformed, and the two must be distinguishable.
        if not len(df):
            df = _c.load("player_game_logs", season - 1)
            window = "prior season only"
        if not len(df) or "player_name" not in df.columns:
            return {}
        key = _c._norm_name(player)
        d = (df[df["_key"] == key] if "_key" in df.columns
             else df[df["player_name"].astype(str).map(_c._norm_name) == key])
        if not len(d):
            return {}
        d = d.sort_values("game_date", ascending=False)
        if as_of is not None:
            import pandas as pd
            d = d[d["game_date"] < pd.Timestamp(as_of)]
            if not len(d):
                return {}
        rows = d.to_dict("records")
        if len(rows) < MIN_GAMES:
            log.info("nba usage: %s has %d game(s) (< %d) — not priced",
                     player, len(rows), MIN_GAMES)
            return {}

        mins = _series(rows, "min")
        if not mins:
            return {}
        proj_min = RECENT_W * _weighted_recent(mins) + (1 - RECENT_W) * (
            sum(mins) / len(mins))
        recent_min = mins[:RECENT_N]
        # The minutes series the minutes model reads (newest first), with
        # its two blend terms — overwritten by the preseason series below
        # when an exhibition is being priced.
        min_series = list(mins[:RECENT_N])
        min_recent_w, min_season = _weighted_recent(mins), sum(mins) / len(mins)
        min_sd = _st.pstdev(recent_min) if len(recent_min) > 1 else 0.0
        # THE RATE BASIS: the per-minute rates below divide the blended stat by
        # THIS mean, so it must stay the minutes of the same window the stats
        # came from — never the preseason minutes, which would turn a
        # per-minute rate into a per-exhibition-minute one.
        min_mean = sum(recent_min) / len(recent_min)
        min_cv = (min_sd / min_mean) if min_mean > 0 else 0.0
        rotation = ("stable" if min_cv <= ROTATION_STABLE
                    else "variable" if min_cv <= ROTATION_RISKY else "volatile")

        # ── PRESEASON MINUTES ────────────────────────────────────────────────
        # See the docstring. The rate window above stands; only the minutes,
        # their stability, the player's current team and the inactivity
        # reference are taken from this autumn's exhibitions.
        pre_rows, pre_all, pre_df = [], [], None
        if preseason:
            from . import PRE_MIN_GAMES
            pre_df = _c.load("player_game_logs", season, pre=True)
            if len(pre_df) and "player_name" in pre_df.columns:
                pdf = (pre_df[pre_df["_key"] == key] if "_key" in pre_df.columns
                       else pre_df[pre_df["player_name"].astype(str)
                                   .map(_c._norm_name) == key])
                pdf = pdf.sort_values("game_date", ascending=False)
                if as_of is not None:
                    import pandas as pd
                    pdf = pdf[pdf["game_date"] < pd.Timestamp(as_of)]
                pre_all = pdf.to_dict("records")
                pre_rows = [r for r in pre_all
                            if isinstance(r.get("min"), (int, float))
                            and float(r.get("min")) > 0]
            if len(pre_rows) < PRE_MIN_GAMES:
                log.info("nba usage: %s has %d preseason appearance(s) "
                         "(< %d) - not priced for an exhibition", player,
                         len(pre_rows), PRE_MIN_GAMES)
                # A SKIP, NOT AN ABSENCE: the board counts these apart from
                # players with no usable log at all, so a log line can say
                # how much of a slate was held for thin exhibition evidence.
                return {"skipped": True, "pre_thin": True,
                        "player": player,
                        "reason": (f"{len(pre_rows)} preseason appearance(s) "
                                   f"- needs {PRE_MIN_GAMES}")}
            pre_mins = _series(pre_rows, "min")
            proj_min = RECENT_W * _weighted_recent(pre_mins) + (
                1 - RECENT_W) * (sum(pre_mins) / len(pre_mins))
            recent_pre = pre_mins[:RECENT_N]
            min_series = list(recent_pre)
            min_recent_w = _weighted_recent(pre_mins)
            min_season = sum(pre_mins) / len(pre_mins)
            _pre_mean = sum(recent_pre) / len(recent_pre)
            if len(recent_pre) > 1:
                min_sd = _st.pstdev(recent_pre)
                min_cv = (min_sd / _pre_mean) if _pre_mean > 0 else 0.0
                rotation = ("stable" if min_cv <= ROTATION_STABLE
                            else "variable" if min_cv <= ROTATION_RISKY
                            else "volatile")
            else:
                # One appearance: its spread is unknowable, so it is neither
                # a stable rotation (no bonus) nor a volatile one (no
                # penalty). confidence.py labels it as a single game.
                min_sd, min_cv, rotation = 0.0, 0.0, "variable"

        stats, sigma, per_min = {}, {}, {}
        for col in BASE_STATS:
            s = _series(rows, col)
            if not s:
                continue
            blended = RECENT_W * _weighted_recent(s) + (1 - RECENT_W) * (
                sum(s) / len(s))
            stats[col] = blended
            win = s[:SIGMA_N]
            sigma[col] = _st.pstdev(win) if len(win) > 1 else 0.0
            # Per-minute rate, for scaling to projected minutes. Computed from
            # the same blended figure over the same blended minutes so the two
            # cannot describe different windows.
            per_min[col] = (blended / min_mean) if min_mean > 0 else 0.0

        # Shot attempts per minute over the same window and minutes basis,
        # and the makes behind each percentage: this season's window plus
        # last season (none when the window IS last season).
        shot_rate = {}
        for col in SHOT_STATS:
            _r = _shot_blend_rate(rows, col, min_mean)
            if _r is not None:
                shot_rate[col] = _r
        shot_prior_rows = ([] if window == "prior season only" else
                           _player_rows(_c.load("player_game_logs", season - 1),
                                        key, None, played_only=True))

        # Combo sigma from the per-game SUM, carrying the real correlation —
        # see COMBO_PARTS. The combo MEAN is not taken from here: props.py sums
        # the component projections so the card cannot contradict itself.
        for combo, parts in COMBO_PARTS.items():
            series = []
            for r in rows[:SIGMA_N]:
                vals = [r.get(p) for p in parts]
                if all(isinstance(v, (int, float)) and not (
                        isinstance(v, float) and math.isnan(v)) for v in vals):
                    series.append(float(sum(vals)))
            if len(series) > 1:
                sigma[combo] = _st.pstdev(series)
                stats[combo] = sum(series) / len(series)

        # ── HOME / AWAY SPLITS ───────────────────────────────────────────────
        # stats.nba.com encodes the venue in `matchup`: "PHI vs. BOS" is home,
        # "PHI @ BOS" is away. Computed per stat so the projection can use the
        # player's OWN split rather than a league constant, and surfaced whole
        # (both averages and both counts) so the card can show the number the
        # adjustment is made of instead of applying it silently.
        splits = _splits(rows)

        # ── INACTIVITY IS MEASURED AGAINST THE LEAGUE, NOT THE CALENDAR ──────
        # This compared the player's last game to TODAY, and that is only a
        # signal while the league is playing. In the off-season every player is
        # equally "inactive" — measured 2026-10-04, all 37 board rows came back
        # 175 days stale and took the -22 penalty, which capped the entire board
        # at 53 against a floor of 60 and posted nothing.
        #
        # It would have done the same on OPENING NIGHT: on 21 October every
        # player's last game is the previous April, so the whole league would
        # have been flagged inactive and the first board of the season would
        # have been empty with no error anywhere.
        #
        # The real question is "has he missed games his team played", so the
        # reference is the most recent game ANYONE has played in the data. When
        # the league is idle that is his own last game and nobody is stale; once
        # the season is running it is last night, and a player who has not
        # played in two weeks is correctly flagged.
        # In preseason mode the reference is this autumn's exhibitions: his
        # last appearance against the league's last game played, so a player
        # rested for a week of exhibitions is flagged and one who played last
        # night is not — and April's log is not consulted for "when did he last
        # play", because it would say the same thing about everyone.
        ref_rows, ref_df = (pre_rows, pre_df) if pre_rows else (rows, df)
        last_date = ref_rows[0].get("game_date")
        days_since = None
        try:
            import pandas as pd
            league_last = ref_df["game_date"].max()
            ref = pd.Timestamp(as_of) if as_of is not None else None
            # During the season the league's last game is ~yesterday, so this is
            # the same number as before. Out of season it collapses to zero.
            if ref is not None:
                league_last = min(league_last, ref)
            days_since = max(0, int((league_last - pd.Timestamp(last_date)).days))
        except Exception:  # noqa: BLE001
            pass
        stale = None
        if isinstance(days_since, int):
            if days_since >= STALE_RED_DAYS:
                stale = "red"
            elif days_since >= STALE_AMBER_DAYS:
                stale = "amber"

        # The CURRENT team is the newest row of the newest evidence: this
        # autumn's exhibitions when pricing one (an offseason mover's April
        # team is not where he plays tonight), the window itself otherwise.
        team = str(ref_rows[0].get("team_abbreviation") or "")
        # A player who changed team mid-season carries two roles in one log.
        # Flagged rather than corrected: the recency weighting already favours
        # the current one, and a hard cut to post-trade games only would leave
        # a freshly traded player with three games of sample.
        teams = {str(r.get("team_abbreviation") or "") for r in ref_rows}

        out = {
            "player": str(rows[0].get("player_name") or player),
            "player_id": rows[0].get("player_id"),
            "team": _c.normalize_team(team),
            "teams_this_season": sorted(_c.normalize_team(t) for t in teams if t),
            "traded": len(teams) > 1,
            "games": len(rows),
            "window": window,
            "minutes": round(proj_min, 2),
            "minutes_sd": round(min_sd, 2),
            "minutes_cv": round(min_cv, 3),
            # What the minutes model reads: the series (newest first), the
            # two blend terms and the last three games' mean.
            "minutes_series": [round(x, 1) for x in min_series],
            "minutes_recent_w": round(min_recent_w, 2),
            "minutes_season": round(min_season, 2),
            "minutes_last3": (round(sum(min_series[:3]) / len(min_series[:3]), 2)
                              if min_series else None),
            "rotation": rotation,
            "stats": {k: round(v, 3) for k, v in stats.items()},
            "sigma": {k: round(v, 3) for k, v in sigma.items()},
            "per_min": {k: round(v, 5) for k, v in per_min.items()},
            "shots": {"per_min": {k: round(v, 5) for k, v in shot_rate.items()},
                      "rate_parts": {}, "cur": _shot_totals(rows),
                      "prior": _shot_totals(shot_prior_rows),
                      "prior_games": len(shot_prior_rows)},
            "splits": splits,
            "days_since_last": days_since,
            "stale": stale,
            "last_game": (str(last_date)[:10] if last_date is not None else None),
            "preseason": False,
        }
        if pre_rows:
            out.update({
                "preseason": True,
                "pre_games": len(pre_rows),
                # Dressed and did not play — a coach's decision the next
                # exhibition may repeat. Reported, not projected from.
                "pre_dnp": len(pre_all) - len(pre_rows),
                "pre_minutes": [round(float(r.get("min")), 1) for r in pre_rows],
                "rates_window": window,
                "window": (f"preseason minutes ({len(pre_rows)} games) · "
                           f"{window} rates"),
            })
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba usage failed for %s: %s", player, exc)
        return {}


def rest_state(team: str, game_date=None, season: int = None,
               preseason: bool = False, version: str = None) -> dict:
    """Rest context for a team on a given date.

    {days_rest, back_to_back, games_in_7, game_date}

    BACK-TO-BACK IS A SMALL NEGATIVE AND A VISIBLE FLAG, nothing more. The
    measured effect on counting stats is real but modest, and the honest version
    of that is a few per cent plus a label on the card — not a dramatic
    adjustment that would imply we know more than we do. Same treatment the
    tennis HOME flag gets: shown, not fed into the number, until the ledger
    justifies more.

    `preseason` reads the exhibition schedule too, so an exhibition on the
    second night of one is seen; a regular-season date never looks at it.

    THE GAME'S DATE IS ITS ET DATE (operator, 2026-10-16, model version
    2026.10.16-fixes). `game_date` arrives as ESPN's UTC tip-off, and a 7:30
    PM ET tip is already tomorrow in UTC, so the old `.date()` read put every
    evening game on the wrong night and a back-to-back looked like a rest
    day. The team log's dates are local game dates, so the two now agree.
    `version` re-creates the old read for the previous-version projection.
    """
    from . import client as _c
    from . import versions as _v
    out = {"days_rest": None, "back_to_back": False, "games_in_7": None,
           "game_date": None}
    try:
        import datetime as _dt
        import pandas as pd
        dates = _c.last_game_dates(season, include_pre=preseason).get(
            _c.normalize_team(team) or "")
        if not dates:
            return out
        if game_date is None:
            ref = _c.et_date(_dt.datetime.now(_dt.timezone.utc),
                             default=_dt.date.today())
        elif _v.applies("b2b_local_date", version):
            ref = _c.et_date(game_date, default=None)
            if ref is None:
                ref = pd.Timestamp(game_date).date()
        else:
            ref = pd.Timestamp(game_date).date()
        out["game_date"] = ref.isoformat()
        prior = [d for d in dates if d < ref]
        if not prior:
            return out
        last = max(prior)
        gap = (ref - last).days
        out["days_rest"] = gap
        out["back_to_back"] = gap == 1
        out["games_in_7"] = sum(1 for d in prior if (ref - d).days <= 7)
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba rest_state failed for %s: %s", team, str(exc)[:160])
        return out


def usage_vacuum(team: str, player: str, season: int = None,
                 inj: dict = None) -> dict:
    """How much team usage is OUT tonight, and what that is worth to this player.

    A high-usage teammate missing is the single largest knowable swing in an NBA
    prop — bigger than any opponent adjustment — because the possessions do not
    vanish, they are redistributed. This measures the absent share and hands
    back a bounded multiplier.

    BOUNDED HARD, for the same reason nfl MATCHUP_MIN/MAX is: this is built from
    an injury report that is often provisional and a redistribution assumption
    that is league-average rather than team-specific. It is a correction, not a
    driver.
    """
    from . import client as _c
    out = {"factor": 1.0, "out": [], "basis": "no injury data"}
    try:
        inj = _c.injuries() if inj is None else inj
        if not inj:
            return out
        df = _c.load("player_game_logs", season or _c.current_season())
        if not len(df):
            df = _c.load("player_game_logs",
                         (season or _c.current_season()) - 1)
        if not len(df) or "team_abbreviation" not in df.columns:
            return out
        tm = _c.normalize_team(team)
        d = df[df["team_abbreviation"].astype(str).map(_c.normalize_team) == tm]
        if not len(d):
            return out
        # Share of team minutes each player carries, as the redistribution base.
        tot = d.groupby("player_name")["min"].sum()
        grand = float(tot.sum()) or 1.0
        me = _c._norm_name(player)
        absent, absent_share = [], 0.0
        for nm, m in tot.items():
            k = _c._norm_name(str(nm))
            if k == me:
                continue
            st = (inj.get(k) or {}).get("status", "")
            if st and st.strip().lower() in ("out", "injured",
                                             "suspension", "suspended"):
                absent.append(str(nm))
                absent_share += float(m) / grand
        if not absent:
            out["basis"] = "no listed absences"
            return out
        # Redistribution: the player picks up a share of the vacated usage
        # proportional to his own share of the REMAINING minutes, damped. The
        # damping is because minutes are capped by stamina and rotation, so a
        # team missing 20% of its usage does not hand any one player 20% more.
        my_share = float(tot.get(
            next((n for n in tot.index if _c._norm_name(str(n)) == me), ""), 0.0)
        ) / grand
        remaining = max(1e-6, 1.0 - absent_share)
        gain = absent_share * (my_share / remaining) * VACUUM_DAMP
        factor = max(VACUUM_MIN, min(VACUUM_MAX, 1.0 + gain))
        out.update({"factor": round(factor, 4), "out": absent,
                    "absent_share": round(absent_share, 4),
                    "basis": f"{len(absent)} listed OUT "
                             f"({absent_share * 100:.0f}% of team minutes)"})
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba usage_vacuum failed for %s: %s", player, str(exc)[:160])
        return out


# Damping and bounds on the usage-vacuum term — see usage_vacuum.
VACUUM_DAMP = 0.60
VACUUM_MIN, VACUUM_MAX = 1.0, 1.18


# ── HOME / AWAY AS A CALCULATED INPUT (operator, 2026-10-03) ─────────────────
# Promoted from display flag to a term in the projection. Two layers:
#
#   LEAGUE BASELINE   a small, uniform home edge on scoring props, inverted on
#                     the road. Real and well established, but small.
#   PLAYER SPLIT      his OWN home and away averages for that stat, which can
#                     be much larger than the baseline in either direction.
#
# THE SPLIT IS ONLY TRUSTED WITH SAMPLE BEHIND IT. Under HOME_SPLIT_MIN_GAMES on
# either side the player split is discarded entirely and the baseline carries
# the whole adjustment — a 6-game home average is a number about six games, and
# blending it in at 60% would let a hot fortnight masquerade as a venue effect.
# When it does qualify it is blended 60/40 with the baseline rather than used
# raw, because even 10 games is thin for a per-venue split.
#
# Capped at +/-6% total, separately from the defensive and pace clamps.
HOME_BASELINE = float(os.getenv("NBA_HOME_BASELINE", "0.015") or 0.015)
HOME_SPLIT_MIN_GAMES = int(os.getenv("NBA_HOME_MIN_GAMES", "10") or 10)
HOME_SPLIT_WEIGHT = 0.60
HOME_CLAMP = float(os.getenv("NBA_HOME_CLAMP", "0.06") or 0.06)

# Which stats the league baseline applies to. Scoring props carry a real home
# edge; rebounds and assists are far weaker and are left to the player's own
# split alone rather than given a constant they have not earned.
_BASELINE_STATS = ("pts", "fg3m", "nba_fantasy_pts", "pra", "pr", "pa")


def home_factor(usage: dict, stat: str, is_home) -> dict:
    """The home/away multiplier for one stat. {factor, basis, ...}.

    `is_home` None means the venue is unknown — the factor is 1.000 and says so,
    rather than quietly assuming a neutral court that does not exist.
    """
    out = {"factor": 1.0, "basis": "venue unknown", "home": None, "away": None,
           "home_games": 0, "away_games": 0, "used": "none"}
    try:
        if is_home is None:
            return out
        sp = ((usage or {}).get("splits") or {}).get(stat) or {}
        out.update({"home": sp.get("home"), "away": sp.get("away"),
                    "home_games": sp.get("home_games") or 0,
                    "away_games": sp.get("away_games") or 0})

        base = HOME_BASELINE if stat in _BASELINE_STATS else 0.0
        baseline_adj = base if is_home else -base

        h, aw = sp.get("home"), sp.get("away")
        enough = (out["home_games"] >= HOME_SPLIT_MIN_GAMES
                  and out["away_games"] >= HOME_SPLIT_MIN_GAMES)
        if enough and isinstance(h, (int, float)) and isinstance(aw, (int, float)) \
                and h > 0 and aw > 0:
            mean = (h + aw) / 2.0
            # His own effect, expressed as a multiplier on his overall average.
            own = ((h if is_home else aw) / mean) - 1.0
            adj = HOME_SPLIT_WEIGHT * own + (1 - HOME_SPLIT_WEIGHT) * baseline_adj
            out["used"] = "player split 60/40 with baseline"
            out["basis"] = (f"{h:.1f} home / {aw:.1f} away over "
                            f"{out['home_games']}/{out['away_games']} games, "
                            f"60/40 blend")
        else:
            adj = baseline_adj
            why = ("no league baseline for this stat" if base == 0.0 else
                   "league baseline")
            if not enough:
                out["used"] = "league baseline (split too thin)"
                out["basis"] = (f"{why} — needs {HOME_SPLIT_MIN_GAMES}+ games "
                                f"each side, has {out['home_games']}/"
                                f"{out['away_games']}")
            else:
                out["used"] = "league baseline"
                out["basis"] = why
        adj = max(-HOME_CLAMP, min(HOME_CLAMP, adj))
        out["factor"] = round(1.0 + adj, 4)
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba home_factor failed (%s): %s", stat, str(exc)[:160])
        return out
