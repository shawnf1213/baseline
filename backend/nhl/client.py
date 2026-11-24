"""
NHL public API client — read-only, paced, retried, never raises.

PROBED 2026-11-24. No key, no challenge, plain JSON:

  api-web.nhle.com/v1/schedule/{YYYY-MM-DD}
      The week starting that day: gameWeek[7] = {date, games[]}, each game
      {id, season, gameType, gameState, startTimeUTC, neutralSite, venue,
      homeTeam/awayTeam {id, abbrev, commonName, placeName, score}}, plus
      nextStartDate / previousStartDate and the season's
      regularSeasonStartDate / regularSeasonEndDate. ONE call covers seven
      days, so the backfill enumerates games with it (60 calls for two
      seasons instead of 420 daily ones).

  api-web.nhle.com/v1/score/{YYYY-MM-DD}
      One day's games with gameDate and gameState — the per-day fallback
      when a schedule week fails.

  api-web.nhle.com/v1/gamecenter/{gameId}/boxscore
      playerByGameStats.{homeTeam,awayTeam}.{forwards,defense,goalies}.
      Skaters: playerId, name ("J. Staal" — ABBREVIATED), position (C/L/R/D),
      goals, assists, points, sog, hits, blockedShots, toi "MM:SS", shifts,
      pim, plusMinus, powerPlayGoals, giveaways, takeaways.
      Goalies: shotsAgainst, saves, goalsAgainst, savePctg, starter,
      decision, toi, and "18/18"-style splits by strength. A dressed backup
      who never played is listed with toi "00:00" — not an appearance.
      gameOutcome.lastPeriodType = REG / OT / SO.
      TEAM SOG INCLUDES EMPTY-NET SHOTS; A GOALIE'S shotsAgainst DOES NOT
      (11/22 CAR-NYR: CAR 41 SOG, the NYR goalie faced 40 after being
      pulled). Goalie volume is therefore modelled on goalie shots against.

  api.nhle.com/stats/rest/en/skater/summary  and  .../goalie/summary
      ?cayenneExp=gameTypeId=2 and seasonId=20252026&start=N&limit=100
      Full names (skaterFullName / goalieFullName), positionCode and
      teamAbbrevs per player-season. Skater pages cap at 100 rows whatever
      `limit` says, so they are paged; goalies fit in one.

  api-web.nhle.com/v1/player/{id}/landing
      firstName / lastName / position / currentTeamAbbrev — the fallback for
      any id the summaries missed.

PACING: one host at most every PACE seconds (default 0.4 s, i.e. 2.5
requests a second — under the 3/s ceiling the brief sets), through the
books layer's shared GET helper (src.books.http.get_json), which also
refuses to pursue a bot challenge. Transient failures are retried RETRIES
times with growing back-off; a 404 is an answer, not a failure.
"""
from __future__ import annotations

import logging
import os
import time

log = logging.getLogger("baseline.nhl.client")

WEB = "https://api-web.nhle.com/v1"
STATS = "https://api.nhle.com/stats/rest/en"
PACE = float(os.getenv("NHL_API_PACE", "0.4") or 0.4)
TIMEOUT = float(os.getenv("NHL_API_TIMEOUT", "25") or 25)
RETRIES = 3
BACKOFF = (1.5, 4.0, 10.0)          # seconds before retry 1, 2, 3
SUMMARY_PAGE = 100                  # the stats API's real page cap for skaters
DONE_STATES = ("OFF", "FINAL")      # a game whose boxscore is final

# what this process has spent — the backfill reports it
COUNTERS = {"requests": 0, "ok": 0, "retries": 0, "blocked": 0, "failed": 0, "not_found": 0}


# ── transport ────────────────────────────────────────────────────────────────
def _get(url: str, params: dict = None):
    """GET -> JSON, or None. Paced, retried with back-off, never raises."""
    try:
        from src.books.http import Blocked, Unavailable, get_json
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nhl client: books http helper unavailable: %s", exc)
        return None
    for attempt in range(RETRIES + 1):
        COUNTERS["requests"] += 1
        try:
            js = get_json(url, params=params, timeout=TIMEOUT, min_interval=PACE, impersonate=False)
            COUNTERS["ok"] += 1
            return js
        except Blocked as exc:
            COUNTERS["blocked"] += 1
            log.warning("NHL API BLOCKED (not pursued): %s", exc)
            return None
        except Unavailable as exc:
            if "HTTP 404" in str(exc):
                COUNTERS["not_found"] += 1
                return None
            err = str(exc)
        except Exception as exc:  # noqa: BLE001 — Rule 2
            err = f"{type(exc).__name__}: {str(exc)[:120]}"
        if attempt < RETRIES:
            COUNTERS["retries"] += 1
            time.sleep(BACKOFF[min(attempt, len(BACKOFF) - 1)])
            continue
        COUNTERS["failed"] += 1
        log.warning("NHL API failed after %d tries on %s: %s", RETRIES + 1, url, err[:160])
    return None


# ── small parsers (pure; tested on saved payloads) ───────────────────────────
def _i(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _name(v) -> str:
    """{"default": "J. Staal", "fi": ...} or a plain string -> the default."""
    if isinstance(v, dict):
        return str(v.get("default") or "")
    return str(v or "")


def toi_minutes(s) -> float:
    """'14:38' -> 14.633…; '00:00' / garbage -> 0.0."""
    try:
        mm, ss = str(s).split(":")
        return int(mm) + int(ss) / 60.0
    except (TypeError, ValueError):
        return 0.0


def _denominator(s):
    """'25/27' -> 27 (the shots in a strength split); None when unparseable."""
    try:
        return int(str(s).split("/")[1])
    except (TypeError, ValueError, IndexError):
        return None


def pos_group(code) -> str:
    """C / L / R -> 'F'; D -> 'D'; G -> 'G'."""
    c = str(code or "").upper()[:1]
    return "D" if c == "D" else ("G" if c == "G" else "F")


def _team_stub(t: dict) -> dict:
    t = t or {}
    return {"team_id": _i(t.get("id")), "abbrev": t.get("abbrev"),
            "common_name": _name(t.get("commonName") or t.get("name")),
            "place_name": _name(t.get("placeName")), "score": _i(t.get("score")), "sog": _i(t.get("sog"))}


def _game_stub(g: dict, date: str = None) -> dict:
    g = g or {}
    home, away = _team_stub(g.get("homeTeam")), _team_stub(g.get("awayTeam"))
    return {
        "id": _i(g.get("id")), "season": _i(g.get("season")), "game_type": _i(g.get("gameType")),
        "date": g.get("gameDate") or date, "start_utc": g.get("startTimeUTC"), "state": g.get("gameState"),
        "home": home["abbrev"], "away": away["abbrev"], "home_team": home, "away_team": away,
        "neutral_site": 1 if g.get("neutralSite") else 0, "venue": _name(g.get("venue")),
    }


def parse_schedule_week(js: dict) -> dict:
    """{games: [stub], next: date|None, season_start, season_end}."""
    js = js or {}
    games = []
    for day in js.get("gameWeek") or []:
        for g in day.get("games") or []:
            st = _game_stub(g, day.get("date"))
            if st["id"]:
                games.append(st)
    return {"games": games, "next": js.get("nextStartDate"),
            "season_start": js.get("regularSeasonStartDate"), "season_end": js.get("regularSeasonEndDate")}


def parse_score_day(js: dict) -> list:
    js = js or {}
    out = []
    for g in js.get("games") or []:
        st = _game_stub(g, js.get("currentDate"))
        if st["id"]:
            out.append(st)
    return out


def _skater_row(p: dict, team: str, opp: str, home: int, game: dict) -> dict:
    return {
        "game_id": game["id"], "player_id": _i(p.get("playerId")), "date": game["date"],
        "season": game["season"], "team": team, "opponent": opp, "home": home,
        "position": p.get("position"), "pos_group": pos_group(p.get("position")),
        "name_short": _name(p.get("name")), "toi": round(toi_minutes(p.get("toi")), 4),
        "shifts": _i(p.get("shifts")), "sog": _i(p.get("sog")), "goals": _i(p.get("goals")),
        "assists": _i(p.get("assists")), "points": _i(p.get("points")), "hits": _i(p.get("hits")),
        "blocks": _i(p.get("blockedShots")), "pim": _i(p.get("pim")), "plus_minus": _i(p.get("plusMinus")),
        "pp_goals": _i(p.get("powerPlayGoals")), "giveaways": _i(p.get("giveaways")),
        "takeaways": _i(p.get("takeaways")), "faceoff_pct": _f(p.get("faceoffWinningPctg")),
    }


def _goalie_row(p: dict, team: str, opp: str, home: int, game: dict) -> dict:
    return {
        "game_id": game["id"], "player_id": _i(p.get("playerId")), "date": game["date"],
        "season": game["season"], "team": team, "opponent": opp, "home": home,
        "name_short": _name(p.get("name")), "toi": round(toi_minutes(p.get("toi")), 4),
        "starter": 1 if p.get("starter") else 0, "decision": p.get("decision"),
        "shots_against": _i(p.get("shotsAgainst")), "saves": _i(p.get("saves")),
        "goals_against": _i(p.get("goalsAgainst")), "ev_sa": _denominator(p.get("evenStrengthShotsAgainst")),
        "pp_sa": _denominator(p.get("powerPlayShotsAgainst")), "sh_sa": _denominator(p.get("shorthandedShotsAgainst")),
        "save_pct": _f(p.get("savePctg")),
    }


def parse_boxscore(js: dict) -> dict:
    """{game, teams, skaters, goalies} from one boxscore payload, or None.

    Skaters with no ice time and goalies who never entered (toi 00:00) are
    dropped: a book voids a player who does not play, so neither is an
    outcome, and neither belongs in a rate."""
    if not isinstance(js, dict) or not _i(js.get("id")):
        return None
    home, away = _team_stub(js.get("homeTeam")), _team_stub(js.get("awayTeam"))
    pd = js.get("periodDescriptor") or {}
    game = {
        "id": _i(js.get("id")), "season": _i(js.get("season")), "game_type": _i(js.get("gameType")),
        "date": js.get("gameDate"), "start_utc": js.get("startTimeUTC"), "state": js.get("gameState"),
        "home": home["abbrev"], "away": away["abbrev"], "home_score": home["score"], "away_score": away["score"],
        "home_sog": home["sog"], "away_sog": away["sog"],
        "last_period": (js.get("gameOutcome") or {}).get("lastPeriodType") or pd.get("periodType"),
        "periods": _i(pd.get("number")), "venue": _name(js.get("venue")),
    }
    skaters, goalies = [], []
    pbg = js.get("playerByGameStats") or {}
    for side, team, opp, is_home in (("homeTeam", home["abbrev"], away["abbrev"], 1),
                                     ("awayTeam", away["abbrev"], home["abbrev"], 0)):
        block = pbg.get(side) or {}
        for grp in ("forwards", "defense"):
            for p in block.get(grp) or []:
                r = _skater_row(p, team, opp, is_home, game)
                if r["player_id"] and r["toi"] > 0:
                    skaters.append(r)
        for p in block.get("goalies") or []:
            r = _goalie_row(p, team, opp, is_home, game)
            if r["player_id"] and r["toi"] > 0:
                goalies.append(r)
    return {"game": game, "teams": [home, away], "skaters": skaters, "goalies": goalies}


def parse_skater_summary(js: dict) -> list:
    """[{id, name, position, teams}] from one stats-API skater page."""
    out = []
    for r in (js or {}).get("data") or []:
        pid = _i(r.get("playerId"))
        if pid:
            out.append({"id": pid, "name": r.get("skaterFullName") or "", "last_name": r.get("lastName"),
                        "position": r.get("positionCode"), "teams": r.get("teamAbbrevs")})
    return out


def parse_goalie_summary(js: dict) -> list:
    out = []
    for r in (js or {}).get("data") or []:
        pid = _i(r.get("playerId"))
        if pid:
            out.append({"id": pid, "name": r.get("goalieFullName") or "", "last_name": r.get("lastName"),
                        "position": "G", "teams": r.get("teamAbbrevs")})
    return out


def parse_landing(js: dict) -> dict:
    if not isinstance(js, dict) or not _i(js.get("playerId")):
        return None
    first, last = _name(js.get("firstName")), _name(js.get("lastName"))
    return {"id": _i(js.get("playerId")), "name": f"{first} {last}".strip(), "first_name": first,
            "last_name": last, "position": js.get("position"), "team": js.get("currentTeamAbbrev")}


# ── fetches ──────────────────────────────────────────────────────────────────
def schedule_week(date: str) -> dict:
    """parse_schedule_week for the week starting `date`, or None."""
    js = _get(f"{WEB}/schedule/{date}")
    return parse_schedule_week(js) if isinstance(js, dict) else None


def score_day(date: str) -> list:
    js = _get(f"{WEB}/score/{date}")
    return parse_score_day(js) if isinstance(js, dict) else None


def boxscore(game_id) -> dict:
    js = _get(f"{WEB}/gamecenter/{int(game_id)}/boxscore")
    return parse_boxscore(js)


def _summary(kind: str, season: int) -> list:
    out, start = [], 0
    for _ in range(40):                                   # 4,000 rows: far above any season
        js = _get(f"{STATS}/{kind}/summary",
                  {"isAggregate": "false", "isGame": "false", "start": start, "limit": SUMMARY_PAGE,
                   "cayenneExp": f"gameTypeId=2 and seasonId={int(season)}"})
        if not isinstance(js, dict):
            break
        rows = parse_skater_summary(js) if kind == "skater" else parse_goalie_summary(js)
        out.extend(rows)
        total = _i(js.get("total")) or 0
        start += len(js.get("data") or [])
        if not rows or start >= total:
            break
    return out


def skater_names(season: int) -> list:
    return _summary("skater", season)


def goalie_names(season: int) -> list:
    return _summary("goalie", season)


def player_landing(player_id) -> dict:
    js = _get(f"{WEB}/player/{int(player_id)}/landing")
    return parse_landing(js)
