"""
NBA team games — the projected margin and win probability behind /nbaspread and
/nbamoneyline (operator, 2026-10-22: "/spread the way tennis is setup needs to
be available" and "a /moneyline needs to be present for NBA").

THE MODEL, IN FOUR LINES. Each side's points per 100 possessions, scored and
allowed, crossed with the other side's, at the pace the two of them play:

    pace       = pace_A x pace_B / league pace                  possessions
    points_A   = pace x ORtg_A x DRtg_B / league rating / 100
    points_B   = pace x ORtg_B x DRtg_A / league rating / 100
    margin_A   = SHRINK x (points_A - points_B) + HCA x venue   venue +1 / 0 / -1

PER 100 POSSESSIONS, NOT PER GAME — the reason ratings.py ranks defences per
possession: a fast team's points per game would count its pace a second time
once the game's own pace is applied.

SHRINK, HCA AND SD ARE FITTED, NOT CHOSEN: a walk-forward over 2025-26 in which
every game is priced from the games before it, last season blended in exactly
as below (analysis/nba_team_games/walkforward.py, which runs THIS module). SHRINK
is how much of a measured rating difference survives into the next game.

THE EARLY SEASON LEANS ON LAST SEASON, as ratings.py's defence table does and
with its constants: below BLEND_UNTIL_TEAM_GAMES games each figure is
(n x this season + PRIOR_TEAM_GAMES x last season) / (n + PRIOR_TEAM_GAMES),
so opening night is last season's team and a team yet to play is n = 0.

THE DISTRIBUTION. The margin is Normal(margin, SD) over WHOLE points (a
continuity correction): a half-point spread cannot push, a whole-number spread
pushes on exactly that margin, and a game cannot end level — the mass the Normal
puts on a tie is overtime, split evenly between the two sides — so the win
probability has no tie in it.

WHAT IT DOES NOT SEE: tonight's injury report, rest, and a trade since the last
game. It is a team-strength number, and the cards say so.

NO NETWORK. Team logs come through client.load, which the board's scans keep
warm; the venue default reads the schedule the last scan already fetched
(client.upcoming_cached) and never fetches one.

Rule 2: never raises.
"""

import logging
import math
import os
import time

log = logging.getLogger("baseline.nba.games")

# ── FITTED ON THE 2025-26 WALK-FORWARD (analysis/nba_team_games) ─────────────
# 1,225 games, each priced from the games before it. Out of fold (constants
# fitted on alternate weeks): margin MAE 11.46, Brier 0.2064 on the win
# against 0.2489 for home court alone, cover rates within 2.2 points of the
# stated probability at lines 3 and 6 either side of the margin, pushes 2.7 %
# predicted / 2.7 % observed. One set for the whole season: constants split
# before / after 30 games did no better out of fold (Brier 0.2136 vs 0.2141 on
# the early-season games), and neither did opponent-adjusted ratings.
#
# SD IS WIDER THAN A MARKET LINE'S (~12): a team-strength number that cannot
# see the injury report misses by more, and the probabilities say so.
HCA = float(os.getenv("NBA_GAME_HCA", "1.75") or 1.75)        # points, to the home side
SHRINK = float(os.getenv("NBA_GAME_SHRINK", "0.914") or 0.914)  # of the rating difference
SD = float(os.getenv("NBA_GAME_SD", "14.58") or 14.58)        # final margin, points

# The early-season blend — the SAME constants as the defence table, read from
# ratings.py so the two can never disagree about how much last season counts.
from .ratings import BLEND_UNTIL_TEAM_GAMES, PRIOR_TEAM_GAMES  # noqa: E402

# A tie after 48 minutes is overtime; the margin's tie mass goes half to each
# side, one point either way.
_MARGIN_RANGE = 80

TTL = 1800
_cache = {}
_cache_at = {}


def _phi(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _possessions(r: dict) -> float:
    try:
        return (float(r.get("fga") or 0) + 0.44 * float(r.get("fta") or 0)
                - float(r.get("oreb") or 0) + float(r.get("tov") or 0))
    except (TypeError, ValueError):
        return 0.0


def team_games(df) -> list:
    """One row per team-game, both sides joined on game_id:
    {game_id, date, team, opp, home, pts, opp_pts, poss}. `home` is True / False
    from the matchup string ("BOS vs. NYK" is home, "BOS @ NYK" away). The
    game's possessions are the mean of the two sides' estimates — pace belongs
    to the game, not to one team. A game without both sides is skipped."""
    from . import client as _c
    out = []
    try:
        if df is None or not len(df) or "game_id" not in df.columns:
            return []
        by_game = {}
        for r in df.to_dict("records"):
            by_game.setdefault(r.get("game_id"), []).append(r)
        for gid, pair in by_game.items():
            if len(pair) != 2:
                continue
            poss = (_possessions(pair[0]) + _possessions(pair[1])) / 2.0
            if poss <= 0:
                continue
            for me, op in ((pair[0], pair[1]), (pair[1], pair[0])):
                tm = _c.normalize_team(str(me.get("team_abbreviation") or ""))
                ot = _c.normalize_team(str(op.get("team_abbreviation") or ""))
                if not tm or not ot:
                    continue
                m = str(me.get("matchup") or "")
                out.append({"game_id": gid, "date": me.get("game_date"),
                            "team": tm, "opp": ot,
                            "home": (True if " vs. " in m else False if " @ " in m else None),
                            "pts": float(me.get("pts") or 0),
                            "opp_pts": float(op.get("pts") or 0), "poss": poss})
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba team_games failed: %s", exc)
        return []


def aggregate(rows: list) -> dict:
    """{team: {games, ortg, drtg, pace}} — points scored and allowed per 100
    possessions and possessions per game, over the given team-games."""
    acc = {}
    for r in rows or []:
        a = acc.setdefault(r["team"], {"n": 0, "pf": 0.0, "pa": 0.0, "poss": 0.0})
        a["n"] += 1
        a["pf"] += r["pts"]
        a["pa"] += r["opp_pts"]
        a["poss"] += r["poss"]
    return {tm: {"games": a["n"], "ortg": 100.0 * a["pf"] / a["poss"],
                 "drtg": 100.0 * a["pa"] / a["poss"], "pace": a["poss"] / a["n"]}
            for tm, a in acc.items() if a["n"] and a["poss"] > 0}


def ratings(cur_rows: list, prior_rows: list = None) -> dict:
    """The blended table: {team: {games, ortg, drtg, pace, prior_weight, ranks},
    "_league": {ortg, pace}}. A team with no game this season is last season's
    team (n = 0); {} when neither season has rows."""
    cur = aggregate(cur_rows)
    prior = aggregate(prior_rows) if prior_rows else {}
    table = {}
    for tm in set(cur) | set(prior):
        c, p = cur.get(tm), prior.get(tm)
        n = int((c or {}).get("games") or 0)
        if c and (not p or n >= BLEND_UNTIL_TEAM_GAMES):
            v = dict(c, prior_weight=0.0)
        elif p:
            w = PRIOR_TEAM_GAMES
            v = {k: ((n * c[k] if c else 0.0) + w * p[k]) / (n + w)
                 for k in ("ortg", "drtg", "pace")}
            v.update(games=n, prior_weight=w)
        else:
            continue
        table[tm] = v
    if not table:
        return {}
    lg_r = sum((v["ortg"] + v["drtg"]) / 2.0 for v in table.values()) / len(table)
    lg_p = sum(v["pace"] for v in table.values()) / len(table)
    # Ranks among the thirty: offence 1st = scores the most per 100, defence
    # 1st = allows the least (ratings.py's convention), pace 1st = fastest.
    for key, rev in (("ortg", True), ("drtg", False), ("pace", True)):
        for i, tm in enumerate(sorted(table, key=lambda t: table[t][key], reverse=rev), 1):
            table[tm][f"{key}_rank"] = i
    table["_league"] = {"rating": lg_r, "pace": lg_p}
    return table


def neutral_margin(table: dict, team: str, opp: str) -> dict:
    """Points each side scores at a neutral site, before SHRINK and HCA."""
    a, b, lg = table[team], table[opp], table["_league"]
    pace = a["pace"] * b["pace"] / lg["pace"]
    pa = pace * a["ortg"] * b["drtg"] / lg["rating"] / 100.0
    pb = pace * b["ortg"] * a["drtg"] / lg["rating"] / 100.0
    return {"pace": pace, "pts_team": pa, "pts_opp": pb, "raw": pa - pb}


def margin_pmf(margin: float, sd: float = None) -> dict:
    """{k: P(final margin == k)} over whole points, no zero (overtime)."""
    sd = float(sd or SD)
    pmf = {}
    for k in range(-_MARGIN_RANGE, _MARGIN_RANGE + 1):
        pmf[k] = _phi((k + 0.5 - margin) / sd) - _phi((k - 0.5 - margin) / sd)
    tie = pmf.pop(0)
    pmf[1] += tie / 2.0
    pmf[-1] += tie / 2.0
    # The tails beyond +/-80 belong to the last bucket on each side.
    pmf[_MARGIN_RANGE] += 1.0 - _phi((_MARGIN_RANGE + 0.5 - margin) / sd)
    pmf[-_MARGIN_RANGE] += _phi((-_MARGIN_RANGE - 0.5 - margin) / sd)
    return pmf


def p_win(margin: float, sd: float = None) -> float:
    return sum(p for k, p in margin_pmf(margin, sd).items() if k > 0)


def cover(margin: float, spread: float, sd: float = None) -> dict:
    """{p_cover, p_push, p_other} for a team laying (spread < 0) or receiving
    (spread > 0) `spread` points: it covers when margin + spread > 0."""
    t = -float(spread)
    pmf = margin_pmf(margin, sd)
    pc = sum(p for k, p in pmf.items() if k > t)
    pp = pmf.get(int(t), 0.0) if float(t).is_integer() else 0.0
    return {"p_cover": pc, "p_push": pp, "p_other": max(0.0, 1.0 - pc - pp)}


def fair_american(p):
    """The price that breaks even at probability p, American style."""
    if not isinstance(p, (int, float)):
        return None
    p = min(0.995, max(0.005, float(p)))
    return (-round(100.0 * p / (1.0 - p)) if p >= 0.5
            else round(100.0 * (1.0 - p) / p))


def implied(odds):
    """The probability an American price implies, vig included. None when the
    number is not a price (|odds| under 100)."""
    try:
        o = float(odds)
    except (TypeError, ValueError):
        return None
    if o <= -100:
        return -o / (-o + 100.0)
    if o >= 100:
        return 100.0 / (o + 100.0)
    return None


def table(season: int = None) -> dict:
    """The live table: this season's team log blended with last season's,
    through client.load (no fetch while the board keeps it warm). Cached for
    TTL seconds. {} on failure."""
    from . import client as _c
    try:
        season = season or _c.current_season()
        if season in _cache and time.time() - _cache_at.get(season, 0) < TTL:
            return _cache[season]
        cur = team_games(_c.load("team_game_logs", season))
        prior = team_games(_c.load("team_game_logs", season - 1))
        t = ratings(cur, prior)
        if t:
            t["_season"] = season
            _cache[season], _cache_at[season] = t, time.time()
        return t
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba games table failed: %s", exc)
        return {}


def meeting(team: str, opp: str, games: list):
    """The scheduled game between the two clubs in `games`, or None."""
    from . import client as _c
    t, o = _c.normalize_team(team), _c.normalize_team(opp)
    for g in games or []:
        h, a = _c.normalize_team(g.get("home_abbr") or ""), _c.normalize_team(g.get("away_abbr") or "")
        if {h, a} == {t, o}:
            return g
    return None


def project(team: str, opp: str, venue: str = None, games: list = None,
            season: int = None, tbl: dict = None) -> dict:
    """Everything the two cards print, from `team`'s side.

    venue: "home" / "away" / "neutral" when the member chose one; otherwise the
    meeting in `games` (a schedule already in memory) decides it, else neutral.
    Returns {} with "error" when either club is unknown or the logs are empty.
    """
    from . import client as _c
    try:
        tm, op = _c.normalize_team(team or ""), _c.normalize_team(opp or "")
        t = tbl if tbl is not None else table(season)
        if not t:
            return {"error": "no team game logs available"}
        for x in (tm, op):
            if x not in t:
                return {"error": f"{x or '?'} has no team log"}
        g, src = None, "chosen"
        v = (venue or "").strip().lower()
        if v not in ("home", "away", "neutral"):
            g = meeting(tm, op, games)
            if g:
                v = "home" if _c.normalize_team(g.get("home_abbr") or "") == tm else "away"
                src = "schedule"
            else:
                v, src = "neutral", "default"
        nm = neutral_margin(t, tm, op)
        sign = {"home": 1.0, "away": -1.0}.get(v, 0.0)
        margin = SHRINK * nm["raw"] + HCA * sign
        total = nm["pts_team"] + nm["pts_opp"]
        a, b = t[tm], t[op]
        return {
            "team": tm, "opponent": op, "venue": v, "venue_source": src,
            "tipoff": (g or {}).get("tipoff"),
            "margin": round(margin, 2), "sd": SD,
            "p_win": p_win(margin), "hca": HCA * sign,
            "pts_team": total / 2.0 + margin / 2.0,
            "pts_opp": total / 2.0 - margin / 2.0,
            "total": total, "pace": nm["pace"],
            "team_ratings": {k: a.get(k) for k in ("ortg", "drtg", "pace", "ortg_rank",
                                                   "drtg_rank", "pace_rank", "games",
                                                   "prior_weight")},
            "opp_ratings": {k: b.get(k) for k in ("ortg", "drtg", "pace", "ortg_rank",
                                                  "drtg_rank", "pace_rank", "games",
                                                  "prior_weight")},
            "season": t.get("_season"),
        }
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba game projection failed (%s vs %s): %s", team, opp, exc)
        return {"error": "projection failed"}
