"""
NBA market context — what the game's spread and total say about tonight.

OPERATOR, 2026-10-16 (priority 5 of the NBA rebuild): "Team implied totals
from game spreads and totals. Check Pinnacle's terms before using it;
otherwise use the ESPN spread and total already collected."

THE LINE IS ESPN'S, read by client.get_schedule() with the schedule (spread
for the home side and the game total, where ESPN carries them). Pinnacle was
checked the same day (2026-10-16): its API documentation says access "has
been closed for the general public since July 23rd, 2025", is granted by
application to api@pinnacle.com with a funded account, and is rate-limited
to one odds request per two minutes per endpoint; the website's terms page
could not be fetched (502). Without an agreement it is not read. The ESPN
numbers are already in every schedule row and cost no extra request.

WHAT IS MEASURED. A team's implied total is half the game total minus half
its spread (a 6-point favourite in a 230 game is implied 118, the other side
112). Against the team's own scoring average that is a statement about
tonight's environment — the opponent, the pace the market expects, who is
out — made by people with money on it, and it is the single market input the
projection had been ignoring.

WHAT IT MOVES, AND BY HOW MUCH. Scoring props follow the team's implied
total; assists follow it more softly (an assist needs a made basket);
rebounds do not follow it at all (a high total is pace and shooting, which
the pace factor and the defence factor already carry — adding it here would
count pace a third time). The ratio is shrunk by half and clamped at ±6 %,
the same containment every other multiplier on this board gets: it is a
correction, not a driver, and it must be able to say what it did.

Rule 2 throughout: no line, no adjustment, and the basis says so.
"""

import logging
import os

log = logging.getLogger("baseline.nba.market")

# How much of the implied-vs-average ratio is applied, and the hard clamp.
SHRINK = float(os.getenv("NBA_MARKET_SHRINK", "0.5") or 0.5)
CLAMP = float(os.getenv("NBA_MARKET_CLAMP", "0.06") or 0.06)

# Per-stat weight on the (shrunk) team-total ratio. 0 means the stat does
# not read the market at all.
STAT_WEIGHT = {
    "pts": 1.0,
    "fg3m": 1.0,
    "nba_fantasy_pts": 0.8,
    "ast": 0.7,
    "reb": 0.0,
}


def implied_totals(game: dict, team: str) -> dict:
    """{total, spread_team, implied_team, implied_opp, side} for one team.

    `spread_home` is ESPN's home-side spread (negative = home favoured). A
    missing spread or total returns Nones; nothing is invented.
    """
    from . import client as _c
    out = {"total": None, "spread_team": None, "implied_team": None,
           "implied_opp": None, "side": None}
    try:
        g = game or {}
        total, sh = g.get("total"), g.get("spread_home")
        tm = _c.normalize_team(team or "")
        home, away = _c.normalize_team(g.get("home_abbr") or ""), _c.normalize_team(
            g.get("away_abbr") or "")
        if tm and tm == home:
            out["side"] = "home"
        elif tm and tm == away:
            out["side"] = "away"
        if not isinstance(total, (int, float)) or not isinstance(sh, (int, float)) \
                or out["side"] is None:
            out["total"] = total if isinstance(total, (int, float)) else None
            return out
        spread_team = float(sh) if out["side"] == "home" else -float(sh)
        out.update({
            "total": float(total), "spread_team": spread_team,
            "implied_team": round(float(total) / 2.0 - spread_team / 2.0, 2),
            "implied_opp": round(float(total) / 2.0 + spread_team / 2.0, 2),
        })
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba market implied_totals failed: %s", str(exc)[:120])
        return out


def team_scoring(team: str, season: int = None, version: str = None):
    """The team's own points per game from the defence table's season
    (ratings.defense_table carries pts_for; blended with last season early
    in a season from 2026.10.16-early-season). None when unknown."""
    from . import ratings as _rat, client as _c, versions as _v
    try:
        t = _rat.defense_table(season, blend_prior=_v.applies("early_season", version)) or {}
        r = t.get(_c.normalize_team(team or "")) or {}
        v = r.get("pts_for")
        return float(v) if isinstance(v, (int, float)) and v > 0 else None
    except Exception:  # noqa: BLE001
        return None


def factor(game: dict, team: str, stat: str, season: int = None,
           version: str = None) -> dict:
    """The market multiplier for one stat. {factor, basis, implied, team_avg,
    total, spread_team, ratio}. 1.000 with a stated basis when there is no
    line, no baseline, or the stat does not read the market.

    `version` re-creates the pre-market projection for projection_prev.
    """
    from . import versions as _v
    out = {"factor": 1.0, "basis": "no market line", "implied": None,
           "team_avg": None, "total": None, "spread_team": None, "ratio": None}
    try:
        if not _v.applies("market_context", version):
            out["basis"] = "market context not in this model version"
            return out
        w = STAT_WEIGHT.get(stat, 0.0)
        it = implied_totals(game, team)
        out.update({"implied": it.get("implied_team"), "total": it.get("total"),
                    "spread_team": it.get("spread_team")})
        if it.get("implied_team") is None:
            return out
        avg = team_scoring(team, season, version=version)
        out["team_avg"] = round(avg, 2) if avg else None
        if not avg:
            out["basis"] = "no team scoring baseline"
            return out
        ratio = it["implied_team"] / avg
        out["ratio"] = round(ratio, 4)
        if w <= 0:
            out["basis"] = (f"implied {it['implied_team']:.1f} vs {avg:.1f} avg — "
                            f"{stat} does not read the market")
            return out
        adj = (ratio - 1.0) * SHRINK * w
        adj = max(-CLAMP, min(CLAMP, adj))
        out["factor"] = round(1.0 + adj, 4)
        out["basis"] = (f"team implied {it['implied_team']:.1f} ({it['side']}, "
                        f"spread {it['spread_team']:+.1f}, total {it['total']:.1f}) "
                        f"vs {avg:.1f} season avg → ×{out['factor']:.3f}"
                        + (f" (weight {w:g})" if w != 1.0 else ""))
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba market factor failed (%s %s): %s", team, stat,
                    str(exc)[:120])
        return {"factor": 1.0, "basis": "error", "implied": None,
                "team_avg": None, "total": None, "spread_team": None, "ratio": None}
