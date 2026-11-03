"""Shared set-up for the nfl_v2_fix analysis scripts (2026-11-02).

Puts this worktree's backend/ first on sys.path, points the nflverse cache at
NFL_CACHE_DIR (default: the scratch copy refreshed through week 8), silences
logging, and offers the helpers every script needs: the schedule rows from
games.csv, the production game dict, and the active-set rules being compared.

Read-only: nothing here writes outside the cache directory it is given.
"""
import logging
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
BACKEND = os.path.join(ROOT, "backend")
DEFAULT_CACHE = (r"D:\claude-tmp\claude\E--claude-tennis-app"
                 r"\e8d667b1-a1a0-4c03-a151-233c281e0f94\scratchpad\nflfix\cache")
os.environ.setdefault("NFL_CACHE_DIR", DEFAULT_CACHE)
os.environ.setdefault("NFL_CACHE_TTL", str(30 * 24 * 3600))   # never re-download mid-run
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass
logging.disable(logging.CRITICAL)

PROD_DIR = (r"D:\claude-tmp\claude\E--claude-tennis-app"
            r"\e8d667b1-a1a0-4c03-a151-233c281e0f94\scratchpad\nflfix")


def games_rows(season: int):
    """{(week, team): {opp, spread (team side, negative = favoured), total,
    gameday, home}} from nflverse games.csv, regular season."""
    import pandas as pd
    from nfl import client
    df = pd.read_csv(os.path.join(client.CACHE_DIR, "games.csv"), low_memory=False)
    d = df[(df["season"] == season) & (df["game_type"] == "REG")]
    out = {}
    for r in d.itertuples(index=False):
        sl = None if r.spread_line != r.spread_line else float(r.spread_line)
        tot = None if r.total_line != r.total_line else float(r.total_line)
        h, a = client.normalize_team(r.home_team), client.normalize_team(r.away_team)
        out[(int(r.week), h)] = {"opp": a, "spread": (-sl if sl is not None else None),
                                 "total": tot, "gameday": r.gameday, "home": True}
        out[(int(r.week), a)] = {"opp": h, "spread": sl, "total": tot,
                                 "gameday": r.gameday, "home": False}
    return out


_REPORT = {}


def report(season: int) -> dict:
    """{(team, week): {player key: status}} — a stand-in for the ESPN feed
    production read before each game, rebuilt from nflverse's official weekly
    injury report and weekly rosters:

      OUT        report status Out / Doubtful, or on a reserve list (RES) that
                 week — ESPN lists "Injured Reserve" too
      LISTED     report status Questionable, or on the report with no game
                 status (ESPN shows these as "Active") — production ADDS such a
                 player when he has history

    Not on it, exactly as on ESPN: practice-squad call-ups going back (DEV),
    releases (CUT) and healthy scratches — production keeps those in the
    rotation when they played one of the last two games."""
    if season in _REPORT:
        return _REPORT[season]
    from nfl import client
    from nfl.usage import _norm_player
    out = {}
    inj = client.load("injuries", season)
    if len(inj):
        inj = inj[inj["season_type"] == "REG"] if "season_type" in inj.columns else inj
        for r in inj.itertuples(index=False):
            st = r.report_status if isinstance(r.report_status, str) else "Listed"
            st = ("OUT" if st in ("Out", "Doubtful") else "Q" if st == "Questionable"
                  else "LISTED")
            d = out.setdefault((client.normalize_team(r.team), int(r.week)), {})
            k = _norm_player(r.full_name)
            if d.get(k) != "OUT":
                d[k] = st
    ro = client.load("roster_weekly", season)
    if len(ro):
        ro = ro[ro["game_type"] == "REG"] if "game_type" in ro.columns else ro
        for r in ro[ro["status"] == "RES"].itertuples(index=False):
            out.setdefault((client.normalize_team(r.team), int(r.week)), {})[
                _norm_player(r.full_name)] = "OUT"
    _REPORT[season] = out
    return out


_ACTIVATED = {}


def activated(season: int) -> dict:
    """{(team, week): {key}} — men back on the active roster (ACT) in `week`
    who were on a reserve list (RES: IR, PUP, NFI) the team's previous week.
    ESPN keeps such a man on its feed as "Active" after the move; the official
    weekly report does not list him."""
    if season in _ACTIVATED:
        return _ACTIVATED[season]
    from nfl import client
    from nfl.usage import _norm_player
    out = {}
    ro = client.load("roster_weekly", season)
    if len(ro):
        ro = ro[ro["game_type"] == "REG"] if "game_type" in ro.columns else ro
        st = {}
        for r in ro.itertuples(index=False):
            st[(client.normalize_team(r.team), int(r.week), _norm_player(r.full_name))] = r.status
        weeks_by_team = {}
        for (t, w, _k) in st:
            weeks_by_team.setdefault(t, set()).add(w)
        for (t, w, k), s in st.items():
            if s != "ACT":
                continue
            prev = [x for x in weeks_by_team.get(t, ()) if x < w]
            if not prev:
                continue
            if st.get((t, max(prev), k)) == "RES":
                out.setdefault((t, w), set()).add(k)
    _ACTIVATED[season] = out
    return out


def prod_espn_active(team, season, week, key=None):
    """Production's rule fed an ESPN-like report: the official report as in
    prod_report_active, plus men activated off a reserve list this week (ESPN
    lists them "Active"; production adds any such man with history)."""
    rep = report(season).get((team, week), {})
    outs = {k for k, s in rep.items() if s == "OUT"}
    listed = [k for k, s in rep.items() if s in ("LISTED", "Q")]
    listed += sorted(activated(season).get((team, week), set()) - outs)
    return prod_active(team, season, week, key, outs=frozenset(outs), questionable=listed)


def prod_report_active(team, season, week, key=None):
    """Production's rule fed the reconstructed report (see report())."""
    rep = report(season).get((team, week), {})
    outs = {k for k, s in rep.items() if s == "OUT"}
    listed = [k for k, s in rep.items() if s in ("LISTED", "Q")]
    return prod_active(team, season, week, key, outs=frozenset(outs), questionable=listed)


def report_q(team, season, week) -> set:
    """The reconstructed report's QUESTIONABLE names for one team-week."""
    return {k for k, s in report(season).get((team, week), {}).items() if s == "Q"}


def prod_active(team, season, week, key=None, outs=frozenset(), questionable=()):
    """Production's rule (model2.project): who played in the team's last two
    games, minus the report's OUT list, plus questionable / listed players with
    history, plus the player being priced."""
    from nfl import model2 as m2
    act = m2.active_set(team, season, week, set(outs))
    for k in questionable:
        if k not in outs and k not in act and m2._history(k, season, week):
            act.add(k)
    if key is not None and key not in act and m2._history(key, season, week):
        act.add(key)
    return act
