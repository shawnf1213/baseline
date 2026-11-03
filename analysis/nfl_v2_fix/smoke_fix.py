"""Edge cases for NFL_V2_FIX=1: week 1 (no current-season games), week 2,
weeks after a bye, every team — project_team must return the same players
with and without the fix (the fix may move numbers, never drop a team), and
project() must price. project_team swallows exceptions and returns {}, so an
empty result here is the failure to look for."""
import logging

import _env
from nfl import model2 as m2

logging.disable(logging.NOTSET)
logging.getLogger().setLevel(logging.ERROR)


def main():
    bad = n = 0
    for season, weeks in ((2026, (1, 2, 3, 6, 9)), (2025, (1, 2, 10, 18))):
        cur = m2.prep(season)
        m2.prep(season - 1)
        sched = _env.games_rows(season)
        for week in weeks:
            for team in sorted(cur["teams"]):
                g = sched.get((week, team))
                if not g:
                    continue          # bye
                act = m2.active_set(team, season, week, set())
                kw = dict(opponent=g["opp"], spread=g["spread"], total=g["total"])
                a = m2.project_team(team, season, week, active=act, shares=False, **kw)
                av = m2.participation(team, season, week, act, set())
                b = m2.project_team(team, season, week, active=act, avail=av, shares=True, **kw)
                n += 1
                if set(a) != set(b) or (a and not b):
                    bad += 1
                    print("DROP", season, week, team, len(a), len(b))
    print(f"project_team: {n} team-weeks, {bad} with players dropped by the fix")
    game = {"player_team": "SEA", "opponent_team": "LA", "player_spread": -3.0, "total": 47.5}
    for wk in (1, 2, 9):
        o = m2.project("Jaxon Smith-Njigba", "receiving_yards", line=90.5, game=game,
                       season=2026, week=wk, inj={})
        print("project() week", wk, "->", o.get("projection_mean"), o.get("lean"),
              (o.get("availability") or {}).get("fix"))


if __name__ == "__main__":
    main()
