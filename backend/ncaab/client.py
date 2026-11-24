"""
ESPN's public men's college basketball API — read-only, paced, never raises.

PROBED 2026-11-24 (no auth, plain requests answer with JSON):

  SCOREBOARD   {SITE}/scoreboard?dates=YYYYMMDD&groups=50&limit=400
               groups=50 is Division I. Without it ESPN returns a curated
               handful (9 games on 2025-12-20 against 75 with it). The date is
               the US EASTERN date: the 12/15 board holds the 7 PM ET tips that
               are 00:00Z on 12/16. events[].competitions[0] carries the two
               competitors (homeAway, team{id, abbreviation, displayName,
               location, name, conferenceId, isActive}, score), neutralSite,
               conferenceCompetition, status (STATUS_FINAL / STATUS_CANCELED /
               STATUS_SCHEDULED ...) and, for some upcoming games, `odds`.
               A DIVISION I GAME CAN HAVE A NON-D1 OPPONENT (Samford v Bryan,
               2025-12-15): the non-D1 side has conferenceId None and
               isActive False — that is the d1 flag the store keeps.

  SUMMARY      {SITE}/summary?event={id}
               boxscore.teams[] — team totals as (name, displayValue) pairs:
                 fieldGoalsMade-fieldGoalsAttempted "22-68", threePoint...,
                 freeThrows..., totalRebounds, offensiveRebounds,
                 defensiveRebounds, assists, steals, blocks, turnovers,
                 totalTurnovers (team turnovers included), fouls ...
               boxscore.players[].statistics[0] — `keys` [minutes, points,
                 fieldGoalsMade-fieldGoalsAttempted, threePoint..., freeThrows...,
                 rebounds, assists, turnovers, steals, blocks, offensiveRebounds,
                 defensiveRebounds, fouls] and athletes[] {athlete{id,
                 displayName, shortName, jersey, position{abbreviation}},
                 starter, didNotPlay, ejected, stats[strings]}. A DNP has
                 stats []. Parsed BY KEY, never by position, so a reordered
                 payload cannot shift points into rebounds.
               pickcenter[] — DraftKings (provider priority 1): `spread` is the
                 HOME side's number (HOU -5.5 at ARK reads spread +5.5,
                 details "HOU -5.5"), overUnder the game total, moneylines on
                 homeTeamOdds / awayTeamOdds. Empty for most games against a
                 non-D1 opponent.
               header.competitions[0] — date (UTC), neutralSite,
                 conferenceCompetition, status, competitors with linescores
                 (2 halves + one per overtime).

POLITENESS: at most MAX_RPS requests per second to ESPN (the shared per-host
pacer in src.books.http, thread-safe), RETRIES attempts with exponential
backoff on a network error or non-200, and nothing at all on a bot challenge
(src.books.http raises Blocked; this client returns None and never retries
it). Every fetcher returns None / [] on failure and never raises (NORTH_STAR
rule 2); the parsers are pure and tested on saved, trimmed payloads.
"""
from __future__ import annotations

import datetime as _dt
import logging
import os
import time

log = logging.getLogger("baseline.ncaab.client")

SITE = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball"
D1_GROUP = "50"
MAX_RPS = float(os.getenv("NCAAB_ESPN_RPS", "3.8") or 3.8)      # the brief: <= 4 / second
PACE = 1.0 / max(0.5, min(4.0, MAX_RPS))
TIMEOUT = float(os.getenv("NCAAB_ESPN_TIMEOUT", "25") or 25)
RETRIES = 3
BACKOFF = 1.5                  # seconds, doubled per retry

# what this process has spent — the backfill reports it
COUNTERS = {"requests": 0, "ok": 0, "retried": 0, "blocked": 0, "failed": 0}

# player box keys (ESPN `keys`) -> store columns. Made-attempted pairs split in two.
_PLAYER_KEYS = {
    "minutes": ("minutes",),
    "points": ("pts",),
    "fieldGoalsMade-fieldGoalsAttempted": ("fgm", "fga"),
    "threePointFieldGoalsMade-threePointFieldGoalsAttempted": ("fg3m", "fg3a"),
    "freeThrowsMade-freeThrowsAttempted": ("ftm", "fta"),
    "rebounds": ("reb",),
    "assists": ("ast",),
    "turnovers": ("tov",),
    "steals": ("stl",),
    "blocks": ("blk",),
    "offensiveRebounds": ("oreb",),
    "defensiveRebounds": ("dreb",),
    "fouls": ("pf",),
}
# team totals (boxscore.teams[].statistics[].name) -> store columns
_TEAM_KEYS = {
    "fieldGoalsMade-fieldGoalsAttempted": ("fgm", "fga"),
    "threePointFieldGoalsMade-threePointFieldGoalsAttempted": ("fg3m", "fg3a"),
    "freeThrowsMade-freeThrowsAttempted": ("ftm", "fta"),
    "totalRebounds": ("reb",),
    "offensiveRebounds": ("oreb",),
    "defensiveRebounds": ("dreb",),
    "assists": ("ast",),
    "steals": ("stl",),
    "blocks": ("blk",),
    "totalTurnovers": ("tov",),
    "fouls": ("pf",),
}
PLAYER_STATS = ("minutes", "pts", "fgm", "fga", "fg3m", "fg3a", "ftm", "fta", "reb", "ast",
                "tov", "stl", "blk", "oreb", "dreb", "pf")


# ── transport ────────────────────────────────────────────────────────────────
def _get(path: str, params: dict = None):
    """GET SITE+path -> JSON, or None. Paced, retried with backoff, never raises."""
    try:
        from src.books.http import Blocked, Unavailable, get_json
    except Exception as exc:  # noqa: BLE001 — no transport, no data
        log.warning("ncaab client: transport unavailable: %s", exc)
        return None
    url = SITE + path
    wait = BACKOFF
    for attempt in range(RETRIES):
        COUNTERS["requests"] += 1
        try:
            js = get_json(url, params=params, timeout=TIMEOUT, min_interval=PACE, impersonate=False)
            COUNTERS["ok"] += 1
            return js
        except Blocked as exc:
            COUNTERS["blocked"] += 1
            log.warning("ESPN BLOCKED (not pursued): %s", exc)
            return None
        except Unavailable as exc:
            last = str(exc)
        except Exception as exc:  # noqa: BLE001 — Rule 2
            last = f"{type(exc).__name__}: {str(exc)[:120]}"
        if attempt < RETRIES - 1:
            COUNTERS["retried"] += 1
            time.sleep(wait)
            wait *= 2.0
    COUNTERS["failed"] += 1
    log.info("ESPN unavailable after %d tries: %s %s (%s)", RETRIES, path, params, last)
    return None


def scoreboard_raw(date) -> dict:
    """The D1 scoreboard for one Eastern date (date, 'YYYY-MM-DD' or
    'YYYYMMDD'), raw, or None on failure."""
    d = str(date).replace("-", "")[:8]
    return _get("/scoreboard", {"dates": d, "groups": D1_GROUP, "limit": "400"})


def scoreboard(date):
    """[parsed event] for one Eastern date; [] when the date has no games and
    None when ESPN could not be read (the backfill retries a None, not a [])."""
    js = scoreboard_raw(date)
    if js is None:
        return None
    return [e for e in (parse_event(x) for x in (js.get("events") or [])) if e and e.get("id")]


def summary(event_id) -> dict:
    """The raw game summary (box score + odds) for one event id, or None."""
    if event_id in (None, ""):
        return None
    return _get("/summary", {"event": str(event_id)})


# ── parsers (pure; tested on saved payloads) ─────────────────────────────────
def _i(v):
    try:
        if v is None or v == "" or v == "--":
            return None
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _f(v):
    try:
        if v is None or v == "" or v == "--":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _pair(v):
    """'5-9' -> (5, 9); anything else -> (None, None)."""
    try:
        a, b = str(v).split("-", 1)
        return int(a), int(b)
    except (TypeError, ValueError):
        return None, None


def et_date(iso: str):
    """ISO-8601 UTC ('2025-12-16T00:00Z') -> the US Eastern date 'YYYY-MM-DD'
    (the date a member calls the game by). None when unparseable."""
    if not iso:
        return None
    try:
        d = _dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=_dt.timezone.utc)
        try:
            from zoneinfo import ZoneInfo
            return d.astimezone(ZoneInfo("America/New_York")).date().isoformat()
        except Exception:  # noqa: BLE001 — no tz database: a fixed -5 h is right all winter
            return (d - _dt.timedelta(hours=5)).date().isoformat()
    except (TypeError, ValueError):
        return None


def parse_team(t: dict) -> dict:
    """ESPN team object -> the ncaab_teams columns. d1 = has a conference."""
    t = t or {}
    conf = t.get("conferenceId")
    return {
        "id": _i(t.get("id")), "abbreviation": t.get("abbreviation"),
        "display_name": t.get("displayName"), "short_name": t.get("shortDisplayName"),
        "location": t.get("location"), "nickname": t.get("name") or t.get("nickname"),
        "conference_id": _i(conf),
        "d1": 1 if (conf not in (None, "") and t.get("isActive", True) is not False) else 0,
    }


def parse_odds_block(items, home_id=None) -> dict:
    """{spread_home, total, provider, home_ml, away_ml} from a pickcenter /
    odds list. The highest-priority provider (DraftKings is 1) wins. The home
    spread is cross-checked against the favourite flags: a provider whose
    `spread` sign disagrees with which side it marks favourite is corrected
    from the flags rather than trusted."""
    out = {"spread_home": None, "total": None, "provider": None, "home_ml": None, "away_ml": None}
    try:
        rows = [x for x in (items or []) if isinstance(x, dict)]
        if not rows:
            return out
        rows.sort(key=lambda x: _i((x.get("provider") or {}).get("priority")) or 99)
        for p in rows:
            sp, tot = _f(p.get("spread")), _f(p.get("overUnder"))
            if sp is None and tot is None:
                continue
            ho, ao = p.get("homeTeamOdds") or {}, p.get("awayTeamOdds") or {}
            if sp is not None and sp != 0:
                if ho.get("favorite") is True and sp > 0:
                    sp = -sp
                elif ao.get("favorite") is True and sp < 0:
                    sp = -sp
            out.update(spread_home=sp, total=tot,
                       provider=(p.get("provider") or {}).get("name"),
                       home_ml=_i(ho.get("moneyLine")), away_ml=_i(ao.get("moneyLine")))
            return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaab parse_odds_block failed: %s", str(exc)[:120])
    return out


def parse_event(ev: dict) -> dict:
    """One scoreboard event -> {game row, teams: [team rows]}. The game row
    is keyed like ncaab_games."""
    try:
        ev = ev or {}
        comp = (ev.get("competitions") or [{}])[0]
        st = ((comp.get("status") or ev.get("status") or {}).get("type") or {})
        home = away = None
        for c in comp.get("competitors") or []:
            if c.get("homeAway") == "home":
                home = c
            elif c.get("homeAway") == "away":
                away = c
        if not home or not away:
            return {}
        date = comp.get("date") or ev.get("date")
        season = ev.get("season") or {}
        period = _i((comp.get("status") or ev.get("status") or {}).get("period"))
        odds = parse_odds_block(comp.get("odds"))
        return {
            "id": _i(ev.get("id")), "date": date, "et_date": et_date(date),
            "season": _i(season.get("year")), "season_type": _i(season.get("type")),
            "status": st.get("name"), "completed": 1 if st.get("completed") else 0,
            "neutral": 1 if comp.get("neutralSite") else 0,
            "conference_game": 1 if comp.get("conferenceCompetition") else 0,
            "home_id": _i((home.get("team") or {}).get("id")),
            "away_id": _i((away.get("team") or {}).get("id")),
            "home_score": _i(home.get("score")), "away_score": _i(away.get("score")),
            "periods": period,
            "spread_home": odds["spread_home"], "total": odds["total"],
            "odds_provider": odds["provider"], "home_ml": odds["home_ml"], "away_ml": odds["away_ml"],
            "teams": [parse_team(home.get("team")), parse_team(away.get("team"))],
        }
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaab parse_event failed: %s", str(exc)[:160])
        return {}


def _player_row(keys: list, a: dict) -> dict:
    ath = a.get("athlete") or {}
    row = {"athlete_id": _i(ath.get("id")), "name": ath.get("displayName"),
           "short_name": ath.get("shortName"), "jersey": ath.get("jersey"),
           "position": ((ath.get("position") or {}).get("abbreviation") or None),
           "starter": 1 if a.get("starter") else 0,
           "dnp": 1 if a.get("didNotPlay") else 0,
           "ejected": 1 if a.get("ejected") else 0}
    for c in PLAYER_STATS:
        row[c] = None
    stats = a.get("stats") or []
    if not stats:                       # ESPN's DNP line carries no stats at all
        row["dnp"] = 1
        return row
    for k, v in zip(keys or [], stats):
        cols = _PLAYER_KEYS.get(k)
        if not cols:
            continue
        if len(cols) == 2:
            row[cols[0]], row[cols[1]] = _pair(v)
        else:
            row[cols[0]] = _i(v)
    # A box line with no minutes and no stat at all is a DNP in all but name.
    if row["minutes"] is None and all(row[c] in (None, 0) for c in ("pts", "reb", "ast", "fga", "fta")):
        row["dnp"] = 1
    return row


def possessions(fga, oreb, tov, fta) -> float:
    """The college possession estimate: FGA - OREB + TO + 0.475 x FTA
    (0.475, not the NBA's 0.44: college has no three-shot fouls on twos
    beyond the and-one, more one-and-ones, and the 0.475 coefficient is the
    one KenPom-style tempo uses for the college game). None when a term is
    missing."""
    if None in (fga, oreb, tov, fta):
        return None
    return float(fga) - float(oreb) + float(tov) + 0.475 * float(fta)


def parse_summary(js: dict, event: dict = None) -> dict:
    """The summary -> {game, teams, team_games, player_games}. `event` (the
    scoreboard row, when the caller has it) fills what the summary lacks.
    {} on a payload without a usable box score."""
    try:
        js = js or {}
        hdr_c = ((js.get("header") or {}).get("competitions") or [{}])[0]
        season = (js.get("header") or {}).get("season") or {}
        comps = {c.get("homeAway"): c for c in hdr_c.get("competitors") or []}
        home_c, away_c = comps.get("home") or {}, comps.get("away") or {}
        home_id = _i(home_c.get("id") or (home_c.get("team") or {}).get("id"))
        away_id = _i(away_c.get("id") or (away_c.get("team") or {}).get("id"))
        ev = event or {}
        date = hdr_c.get("date") or ev.get("date")
        st = ((hdr_c.get("status") or {}).get("type") or {})
        periods = max(len(home_c.get("linescores") or []), len(away_c.get("linescores") or [])) or ev.get("periods")
        odds = parse_odds_block(js.get("pickcenter"))
        if odds["spread_home"] is None and odds["total"] is None:
            odds = parse_odds_block(js.get("odds"))
        if odds["spread_home"] is None and odds["total"] is None and ev:
            odds = {"spread_home": ev.get("spread_home"), "total": ev.get("total"),
                    "provider": ev.get("odds_provider"), "home_ml": ev.get("home_ml"),
                    "away_ml": ev.get("away_ml")}
        gid = _i((js.get("header") or {}).get("id")) or ev.get("id")
        game = {
            "id": gid, "date": date, "et_date": et_date(date),
            "season": _i(season.get("year")) or ev.get("season"),
            "season_type": _i(season.get("type")) or ev.get("season_type"),
            "status": st.get("name") or ev.get("status"),
            "completed": 1 if (st.get("completed") or ev.get("completed")) else 0,
            "neutral": 1 if (hdr_c.get("neutralSite") if "neutralSite" in hdr_c else ev.get("neutral")) else 0,
            "conference_game": 1 if (hdr_c.get("conferenceCompetition")
                                     if "conferenceCompetition" in hdr_c else ev.get("conference_game")) else 0,
            "home_id": home_id or ev.get("home_id"), "away_id": away_id or ev.get("away_id"),
            "home_score": _i(home_c.get("score")) if home_c else ev.get("home_score"),
            "away_score": _i(away_c.get("score")) if away_c else ev.get("away_score"),
            "periods": _i(periods),
            "spread_home": odds["spread_home"], "total": odds["total"],
            "odds_provider": odds["provider"], "home_ml": odds["home_ml"], "away_ml": odds["away_ml"],
        }
        bs = js.get("boxscore") or {}
        side_of = {home_id: "home", away_id: "away"}
        teams_meta = []
        for c in (home_c, away_c):
            if c.get("team"):
                tm = parse_team(c["team"])
                tm["id"] = tm["id"] or _i(c.get("id"))
                teams_meta.append(tm)

        team_games = {}
        for tb in bs.get("teams") or []:
            tid = _i((tb.get("team") or {}).get("id"))
            if tid is None:
                continue
            row = {"game_id": gid, "team_id": tid}
            for s in tb.get("statistics") or []:
                cols = _TEAM_KEYS.get(s.get("name"))
                if not cols:
                    continue
                v = s.get("displayValue")
                if len(cols) == 2:
                    row[cols[0]], row[cols[1]] = _pair(v)
                else:
                    row[cols[0]] = _i(v)
            team_games[tid] = row

        player_games = []
        minutes_by_team = {}
        for pb in bs.get("players") or []:
            tid = _i((pb.get("team") or {}).get("id"))
            st0 = (pb.get("statistics") or [{}])[0]
            keys = st0.get("keys") or []
            for a in st0.get("athletes") or []:
                r = _player_row(keys, a)
                if r.get("athlete_id") is None:
                    continue
                r.update(game_id=gid, team_id=tid)
                player_games.append(r)
                if r.get("minutes") is not None:
                    minutes_by_team[tid] = minutes_by_team.get(tid, 0) + r["minutes"]

        if not team_games and not player_games:
            return {}
        pts = {home_id: game["home_score"], away_id: game["away_score"]}
        ids = [t for t in (home_id, away_id) if t is not None]
        for tid in ids:
            opp = away_id if tid == home_id else home_id
            row = team_games.setdefault(tid, {"game_id": gid, "team_id": tid})
            row.update(opponent_id=opp, home=1 if side_of.get(tid) == "home" else 0,
                       neutral=game["neutral"], season=game["season"], et_date=game["et_date"],
                       pts=pts.get(tid), minutes=minutes_by_team.get(tid),
                       won=(1 if (pts.get(tid) is not None and pts.get(opp) is not None
                                  and pts[tid] > pts[opp]) else 0))
            row["poss"] = possessions(row.get("fga"), row.get("oreb"), row.get("tov"), row.get("fta"))
        for r in player_games:
            tid = r.get("team_id")
            r.update(opponent_id=(away_id if tid == home_id else home_id if tid == away_id else None),
                     home=1 if side_of.get(tid) == "home" else 0,
                     season=game["season"], et_date=game["et_date"], date=game["date"])
        return {"game": game, "teams": teams_meta,
                "team_games": [team_games[t] for t in ids if t in team_games],
                "player_games": player_games}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaab parse_summary failed: %s", str(exc)[:200])
        return {}
