"""
NFL walk-forward backtest — model v2 against v1, PRODUCTION-EXACT (2026-10-25).

Why a second harness (docs/signals/nfl-rework-phase0-2026-10-25.md §2.7): the
first one scored a different model than production ran. It used whole-season
team rates (future weeks included), prior-season-only ratings while production
blended, the coverage layer production never has in season, and it scored the
mean only — no probabilities, no lines, no role-change subsets.

THIS ONE REPLAYS EACH WEEK AS IT STOOD:
- every input is cut strictly before the week being priced (team volume,
  shares, rates, the blended defence ratings through week-1);
- the ACTIVE SET is who actually took an offensive snap that week — the
  equivalent of knowing the inactives. The live board does NOT know them (no
  game-day rescan since 2026-10-26): it holds questionable players and prices
  their teammates as if they play;
- v1 is rebuilt the way production built it on that date: usage with
  before_week, team tendency from the weeks before (no leak), the same blended
  ratings, matchup layer 1.0 (production has no in-season coverage file).

Each row also carries a PROXY LINE per prop — the player's mean over his last
four games, put on the half point — so both models' probabilities can be scored
on one shared event set. It is not the book's line (we have none before 2026),
and the 2026 rows are additionally scored on the lines we actually logged.

Never raises; returns a pandas DataFrame (empty on failure).
"""

import logging
import math

log = logging.getLogger("baseline.nfl.backtest2")

PROPS = ("receptions", "receiving_yards", "rush_yards", "pass_yards")
ACT = {"receptions": "rec", "receiving_yards": "rec_yds",
       "rush_yards": "rush_yds", "pass_yards": "pass_yds"}
VOLKEY = {"receptions": "tgt", "receiving_yards": "tgt",
          "rush_yards": "car", "pass_yards": "att"}
METRIC = {"receptions": "ts", "receiving_yards": "ts", "rush_yards": "cs",
          "pass_yards": "ds"}


def _proxy_line(hist: list, col: str):
    """Half-point line from the last four games' mean, or None."""
    xs = [g[col] for g in hist[:4]]
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.floor(m) + 0.5


def _v1_tend(team, season, week):
    """v1's team_tendency as production saw it on that date — no future weeks."""
    from . import model2 as m2
    for yr in (season, season - 1):
        tg = [g for w, g in m2.prep(yr)["teams"].get(team, {}).items()
              if yr != season or w < week]
        if not tg:
            continue
        plays = sum(g["plays"] for g in tg)
        drop = sum(g["dropbacks"] for g in tg)
        if plays > 0:
            return {"plays_per_game": plays / len(tg), "pass_rate": drop / plays}
    return {}


def _v1_mu(name, prop, season, week, game, tend, of_map):
    """v1's mean and volume driver for one player-prop, production-replayed."""
    from . import usage as _usage, volume as _vol, props as _props
    u = _usage.player_usage(name, season=season, before_week=week)
    if not u or u.get("window") == "prior season only":
        return None
    v = _vol.team_volume(game.get("spread"), game.get("total"),
                         own_pass_rate=tend.get("pass_rate"),
                         own_plays=tend.get("plays_per_game"))
    of = of_map.get({"receiving_yards": "pass_yds_per_att",
                     "receptions": "completion_pct",
                     "rush_yards": "rush_yds_per_att",
                     "pass_yards": "pass_yds_per_att"}[prop], 1.0)
    mu, drv = _props.projection_mean(u, prop, v, tend, float(of or 1.0))
    vd = drv.get("pass_attempts") or drv.get("targets") or drv.get("carries")
    return {"mu": mu, "vol": vd, "u": u}


def run(seasons=(2024, 2025, 2026), first_week: int = 2, last_week: int = 18,
        with_v1: bool = True, v1_seasons=(2025, 2026)):
    import pandas as pd
    from . import model2 as m2
    out = []
    try:
        for season in seasons:
            cur = m2.prep(season)
            m2.prep(season - 1)
            weeks = sorted({w for t in cur["teams"].values() for w in t})
            for week in weeks:
                if week < first_week or week > last_week:
                    continue
                dfac = m2._def_factors(season, week)
                for team, tw in cur["teams"].items():
                    g = tw.get(week)
                    if not g:
                        continue
                    active = cur["played"].get((team, week), set())
                    rows = m2.project_team(team, season, week, active=active,
                                           opponent=g["opp"], spread=g["spread"],
                                           total=g["total"])
                    prev_w = max((w for w in tw if w < week), default=None)
                    prev_set = cur["played"].get((team, prev_w), set()) if prev_w else None
                    keys = {mm: m2._key_teammates(team, season, week, mm) for mm in m2.N_KEY}
                    tend = _v1_tend(team, season, week) if with_v1 else {}
                    of_map = dfac.get(g["opp"], {}) if dfac else {}
                    for k, r in rows.items():
                        a = cur["pg"].get((team, week, k))
                        if a is None:
                            continue
                        hist = m2._history(k, season, week)
                        base = {"season": season, "week": week, "team": team,
                                "opp": g["opp"], "key": k, "name": r["name"],
                                "pos": r["position"], "games": r["games"],
                                "games_current": r["games_current"],
                                "spread": g["spread"], "total": g["total"]}
                        for prop in PROPS:
                            if prop == "pass_yards" and r["position"] != "QB":
                                continue
                            if prop != "pass_yards" and r["position"] == "QB" and prop != "rush_yards":
                                continue
                            mm = METRIC[prop]
                            changed = None
                            if prev_set is not None:
                                changed = any(((x in active) != (x in prev_set))
                                              for x in keys[mm] if x != k)
                            row = dict(base)
                            row.update({
                                "prop": prop, "actual": a[ACT[prop]],
                                "vol_actual": a[VOLKEY[prop]],
                                "v2_mu": r["mu"].get(prop),
                                "v2_vol": (r.get("pass_attempts") if prop == "pass_yards"
                                           else r["targets"] if mm == "ts" else r["carries"]),
                                "share": r[mm], "share_n": r[mm + "_n"],
                                "norm": r["norm"][mm],
                                "ctx_changed": changed,
                                "proxy_line": _proxy_line(hist, ACT[prop]),
                                "trail_vol": (sum(h[VOLKEY[prop]] for h in hist[:4])
                                              / max(1, len(hist[:4]))),
                            })
                            if with_v1 and season in v1_seasons:
                                try:
                                    v1 = _v1_mu(r["name"], prop, season, week,
                                                g, tend, of_map)
                                except Exception:  # noqa: BLE001
                                    v1 = None
                                if v1:
                                    row["v1_mu"] = v1["mu"]
                                    row["v1_vol"] = v1["vol"]
                            out.append(row)
                log.info("nfl backtest2: %s week %s done (%d rows so far)",
                         season, week, len(out))
        return pd.DataFrame(out)
    except Exception as exc:  # noqa: BLE001
        log.exception("nfl backtest2 failed: %s", exc)
        return pd.DataFrame(out)
