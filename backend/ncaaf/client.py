"""
ESPN's public college football API — read-only, paced, never raises.

PROBED 2026-11-24 (no auth, plain requests answer with JSON):

  SCOREBOARD   {SITE}/scoreboard?dates=YYYYMMDD&groups=80&limit=400
               groups=80 is FBS: every game with at least one FBS team (58 on
               2025-11-22). The date is the US EASTERN date. events[] carry
               season {year, type}, week {number} and competitions[0] with the
               two competitors (homeAway, team{id, abbreviation, displayName,
               location, name, conferenceId, isActive}, score), neutralSite,
               conferenceCompetition, status, and for UPCOMING games `odds`
               (DraftKings: details "ND -24.5", spread = the HOME side's
               number, overUnder).
               CONFERENCE IDS ARE PER SEASON: North Dakota State is in the
               Missouri Valley (21) on a 2025 board and in the Mountain West
               (17) on a 2026 one; Delaware and Missouri State are C-USA (12)
               from 2025. So FBS membership is decided per GAME from the ids
               the board carries that day (FBS_CONFERENCES), never from a
               team table.

  SUMMARY      {SITE}/summary?event={id}
               boxscore.players[] — per team, one block per CATEGORY, each
                 with `keys` and athletes[{athlete{id, displayName, jersey},
                 stats[strings]}]:
                   passing    completions/passingAttempts "13/19", passingYards,
                              yardsPerPassAttempt, passingTouchdowns,
                              interceptions, adjQBR
                   rushing    rushingAttempts, rushingYards, yardsPerRushAttempt,
                              rushingTouchdowns, longRushing
                   receiving  receptions, receivingYards, yardsPerReception,
                              receivingTouchdowns, longReception
                   fumbles / defensive / interceptions / kickReturns /
                   puntReturns / kicking / punting
                 NO TARGETS, NO POSITION. A player appears in a category only
                 when he recorded something in it: a receiver who played and
                 caught nothing is absent from `receiving` (and from the whole
                 box if he did nothing else) — see stats.py on what that does
                 to samples. Parsed BY KEY, never by position.
                 NCAA SACKS ARE RUSHES: a sack is a rushing attempt for
                 negative yards (the quarterback's line and the team's), and
                 team passing yards are gross (OSU 157 + 19 = netPassingYards
                 176).
               boxscore.teams[] — (name, displayValue) pairs: firstDowns,
                 thirdDownEff "5-14", totalYards, netPassingYards,
                 completionAttempts "10/20", rushingYards, rushingAttempts,
                 turnovers, possessionTime "27:11" ...
               pickcenter[] — DraftKings (priority 1), `spread` = the HOME
                 side's number. POPULATED FOR 2026 GAMES, EMPTY FOR EVERY 2025
                 GAME probed (finished games of the archived season).
               header — season {year}, week, competitions[0] (date UTC,
                 neutralSite, conferenceCompetition, competitors with score
                 and linescores).
               drives.previous[].plays[].text — the play-by-play (kept only in
                 the optional raw archive; not parsed here).

  CORE ODDS    {CORE}/events/{id}/competitions/{id}/odds
               The 2025 lines. items[]: provider 58 "ESPN BET" (the pre-game
               line: details "OSU -28.5", spread = HOME number, overUnder) and
               provider 59 "ESPN Bet - Live Odds" — an IN-GAME number (LSU
               -13.5 / total 30.5 for a game that closed -36.5 / 49.5) that
               must never be read as the market. Fetched only for a final
               game whose summary carries no line.

POLITENESS: at most MAX_RPS requests per second to ESPN IN TOTAL — one pacer
for both ESPN hosts this client calls (site.api and sports.core.api), on top
of src.books.http's per-host pacer (which also keeps this package and the
NCAAB data job, both on site.api.espn.com, inside one budget). RETRIES
attempts with exponential backoff on a network error or non-200; nothing at
all on a bot challenge (src.books.http raises Blocked; this client returns
None and never retries it). Every fetcher returns None / [] on failure and
never raises (NORTH_STAR rule 2); the parsers are pure and tested on saved,
trimmed payloads.
"""
from __future__ import annotations

import datetime as _dt
import logging
import os
import threading
import time

log = logging.getLogger("baseline.ncaaf.client")

SITE = "https://site.api.espn.com/apis/site/v2/sports/football/college-football"
CORE = "https://sports.core.api.espn.com/v2/sports/football/leagues/college-football"
FBS_GROUP = "80"
MAX_RPS = float(os.getenv("NCAAF_ESPN_RPS", "3.8") or 3.8)      # the brief: <= 3.8 / second in total
PACE = 1.0 / max(0.5, min(3.8, MAX_RPS))
TIMEOUT = float(os.getenv("NCAAF_ESPN_TIMEOUT", "25") or 25)
RETRIES = 3
BACKOFF = 1.5                  # seconds, doubled per retry

# ESPN conference (group) ids of the FBS conferences, read off the 2025 and
# 2026 boards: ACC 1, Big 12 4, Big Ten 5, SEC 8, Pac-12 9, C-USA 12, MAC 15,
# Mountain West 17, FBS Independents 18, Sun Belt 37, American 151. Every
# other id on an FBS board is an FCS conference (SoCon 29, Big Sky 20,
# Southland 30, SWAC 31, CAA 48, MVFC 21, UAC 177, Big South-OVC 179 ...).
FBS_CONFERENCES = frozenset({1, 4, 5, 8, 9, 12, 15, 17, 18, 37, 151})
# pre-game providers only: an in-play feed is never the market
LIVE_PROVIDER_IDS = frozenset({"59"})

# what this process has spent — the backfill reports it
COUNTERS = {"requests": 0, "ok": 0, "retried": 0, "blocked": 0, "failed": 0}

# box categories -> {ESPN key: store column}; "a/b" pairs split in two
_CATS = {
    "passing": {"completions/passingAttempts": ("pass_cmp", "pass_att"), "passingYards": ("pass_yds",),
                "passingTouchdowns": ("pass_td",), "interceptions": ("pass_int",)},
    "rushing": {"rushingAttempts": ("rush_att",), "rushingYards": ("rush_yds",),
                "rushingTouchdowns": ("rush_td",), "longRushing": ("rush_long",)},
    "receiving": {"receptions": ("rec",), "receivingYards": ("rec_yds",), "receivingTouchdowns": ("rec_td",),
                  "longReception": ("rec_long",)},
    "fumbles": {"fumblesLost": ("fum_lost",)},
}
# a short code per category the player appeared in (stored, for diagnostics)
_CAT_CODE = {"passing": "P", "rushing": "R", "receiving": "C", "fumbles": "F", "defensive": "D",
             "interceptions": "I", "kickReturns": "K", "puntReturns": "U", "kicking": "X", "punting": "Y"}
PLAYER_STATS = ("pass_cmp", "pass_att", "pass_yds", "pass_td", "pass_int", "rush_att", "rush_yds", "rush_td",
                "rush_long", "rec", "rec_yds", "rec_td", "rec_long", "fum_lost")
TEAM_STATS = ("first_downs", "total_yds", "pass_yds", "pass_cmp", "pass_att", "rush_yds", "rush_att", "turnovers",
              "third_conv", "third_att", "pen", "pen_yds", "top_sec")


# ── transport ────────────────────────────────────────────────────────────────
_pace_lock = threading.Lock()
_pace_next = {"t": 0.0}


def _espn_pace():
    """One slot every PACE seconds for every ESPN host this package calls."""
    with _pace_lock:
        now = time.time()
        wait = _pace_next["t"] - now
        _pace_next["t"] = max(now, _pace_next["t"]) + PACE
    if wait > 0:
        time.sleep(wait)


def _get(url: str, params: dict = None):
    """GET url -> JSON, or None. Paced, retried with backoff, never raises."""
    try:
        from src.books.http import Blocked, Unavailable, get_json
    except Exception as exc:  # noqa: BLE001 — no transport, no data
        log.warning("ncaaf client: transport unavailable: %s", exc)
        return None
    wait = BACKOFF
    last = None
    for attempt in range(RETRIES):
        COUNTERS["requests"] += 1
        _espn_pace()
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
    log.info("ESPN unavailable after %d tries: %s %s (%s)", RETRIES, url, params, last)
    return None


def scoreboard_raw(date) -> dict:
    """The FBS scoreboard for one Eastern date ('YYYY-MM-DD' or 'YYYYMMDD'), raw, or None."""
    d = str(date).replace("-", "")[:8]
    return _get(SITE + "/scoreboard", {"dates": d, "groups": FBS_GROUP, "limit": "400"})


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
    return _get(SITE + "/summary", {"event": str(event_id)})


def core_odds(event_id) -> dict:
    """The core API's odds list for one event (the 2025 lines), raw, or None."""
    if event_id in (None, ""):
        return None
    e = str(event_id)
    return _get(f"{CORE}/events/{e}/competitions/{e}/odds")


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


def _pair(v, sep="/"):
    """'13/19' -> (13, 19); '5-14' with sep='-'; anything else -> (None, None)."""
    try:
        a, b = str(v).split(sep, 1)
        return int(a), int(b)
    except (TypeError, ValueError):
        return None, None


def _clock(v):
    """'27:11' -> 1631 seconds; None when unparseable."""
    try:
        m, s = str(v).split(":", 1)
        return int(m) * 60 + int(s)
    except (TypeError, ValueError):
        return None


def et_date(iso: str):
    """ISO-8601 UTC ('2025-11-23T00:30Z') -> the US Eastern date 'YYYY-MM-DD'.
    None when unparseable."""
    if not iso:
        return None
    try:
        d = _dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=_dt.timezone.utc)
        try:
            from zoneinfo import ZoneInfo
            return d.astimezone(ZoneInfo("America/New_York")).date().isoformat()
        except Exception:  # noqa: BLE001 — no tz database: a fixed -5 h
            return (d - _dt.timedelta(hours=5)).date().isoformat()
    except (TypeError, ValueError):
        return None


def is_fbs_conf(conf_id) -> bool:
    c = _i(conf_id)
    return c is not None and c in FBS_CONFERENCES


def parse_team(t: dict) -> dict:
    """ESPN team object -> the ncaaf_teams columns (conference as of this
    payload: the scoreboard's conferenceId, or a summary's groups.id)."""
    t = t or {}
    conf = t.get("conferenceId")
    if conf in (None, "") and isinstance(t.get("groups"), dict):
        conf = None                    # a summary's groups.id can be a division: never trusted as the conference
    return {
        "id": _i(t.get("id")), "abbreviation": t.get("abbreviation"),
        "display_name": t.get("displayName"), "short_name": t.get("shortDisplayName"),
        "location": t.get("location"), "nickname": t.get("name") or t.get("nickname"),
        "conference_id": _i(conf),
    }


def _fav_fix(sp, ho: dict, ao: dict):
    """A home spread whose sign disagrees with the favourite flags is
    corrected from the flags rather than trusted."""
    if sp is not None and sp != 0:
        if (ho or {}).get("favorite") is True and sp > 0:
            return -sp
        if (ao or {}).get("favorite") is True and sp < 0:
            return -sp
    return sp


def parse_odds_block(items) -> dict:
    """{spread_home, total, provider, home_ml, away_ml} from a site
    pickcenter / odds list (DraftKings priority 1 wins)."""
    out = {"spread_home": None, "total": None, "provider": None, "home_ml": None, "away_ml": None}
    try:
        rows = [x for x in (items or []) if isinstance(x, dict)]
        rows = [x for x in rows if str((x.get("provider") or {}).get("id")) not in LIVE_PROVIDER_IDS
                and "live" not in str((x.get("provider") or {}).get("name") or "").lower()]
        rows.sort(key=lambda x: _i((x.get("provider") or {}).get("priority")) if _i(
            (x.get("provider") or {}).get("priority")) is not None else 99)
        for p in rows:
            sp, tot = _f(p.get("spread")), _f(p.get("overUnder"))
            if sp is None and tot is None:
                continue
            ho, ao = p.get("homeTeamOdds") or {}, p.get("awayTeamOdds") or {}
            out.update(spread_home=_fav_fix(sp, ho, ao), total=tot,
                       provider=(p.get("provider") or {}).get("name"),
                       home_ml=_i(ho.get("moneyLine")), away_ml=_i(ao.get("moneyLine")))
            return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaaf parse_odds_block failed: %s", str(exc)[:120])
    return out


def parse_core_odds(js: dict) -> dict:
    """The pre-game line from a core-API odds list: live providers dropped
    (LIVE_PROVIDER_IDS, or 'live' in the name), DraftKings preferred, then
    ESPN BET, then any other. Same shape as parse_odds_block."""
    out = {"spread_home": None, "total": None, "provider": None, "home_ml": None, "away_ml": None}
    try:
        items = [x for x in ((js or {}).get("items") or []) if isinstance(x, dict)]
        keep = []
        for x in items:
            pv = x.get("provider") or {}
            pid, name = str(pv.get("id") or ""), str(pv.get("name") or "")
            if pid in LIVE_PROVIDER_IDS or "live" in name.lower():
                continue
            rank = 0 if "draftkings" in name.lower() else 1 if pid == "58" else 2
            keep.append((rank, x))
        keep.sort(key=lambda r: r[0])
        for _, p in keep:
            sp, tot = _f(p.get("spread")), _f(p.get("overUnder"))
            if sp is None and tot is None:
                continue
            ho, ao = p.get("homeTeamOdds") or {}, p.get("awayTeamOdds") or {}
            out.update(spread_home=_fav_fix(sp, ho, ao), total=tot,
                       provider=(p.get("provider") or {}).get("name"),
                       home_ml=_i(ho.get("moneyLine")), away_ml=_i(ao.get("moneyLine")))
            return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaaf parse_core_odds failed: %s", str(exc)[:120])
    return out


def season_of_date(d) -> int:
    """College football season of an Eastern date: August-December are that
    year's season, January bowls the previous year's (ESPN's convention:
    the 2025 season runs Aug 2025 - Jan 2026)."""
    if isinstance(d, str):
        d = _dt.date.fromisoformat(d[:10])
    return d.year if d.month >= 7 else d.year - 1


def parse_event(ev: dict) -> dict:
    """One scoreboard event -> {game row, teams: [team rows]}. The game row
    carries both conference ids and fbs_game (both sides FBS that season)."""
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
        th, ta = parse_team(home.get("team")), parse_team(away.get("team"))
        odds = parse_odds_block(comp.get("odds"))
        ed = et_date(date)
        return {
            "id": _i(ev.get("id")), "date": date, "et_date": ed,
            "season": _i(season.get("year")) or (season_of_date(ed) if ed else None),
            "season_type": _i(season.get("type")), "week": _i((ev.get("week") or {}).get("number")),
            "status": st.get("name"), "completed": 1 if st.get("completed") else 0,
            "neutral": 1 if comp.get("neutralSite") else 0,
            "conference_game": 1 if comp.get("conferenceCompetition") else 0,
            "home_id": th["id"], "away_id": ta["id"],
            "home_conf": th["conference_id"], "away_conf": ta["conference_id"],
            "fbs_game": 1 if (is_fbs_conf(th["conference_id"]) and is_fbs_conf(ta["conference_id"])) else 0,
            "home_score": _i(home.get("score")), "away_score": _i(away.get("score")),
            "spread_home": odds["spread_home"], "total": odds["total"],
            "odds_provider": odds["provider"], "home_ml": odds["home_ml"], "away_ml": odds["away_ml"],
            "teams": [th, ta],
        }
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaaf parse_event failed: %s", str(exc)[:160])
        return {}


def _athlete_rows(bs: dict) -> dict:
    """{(team id, athlete id): merged player row} over every box category."""
    out = {}
    for pb in (bs or {}).get("players") or []:
        tid = _i((pb.get("team") or {}).get("id"))
        for cat in pb.get("statistics") or []:
            name = cat.get("name")
            keys = cat.get("keys") or []
            cols = _CATS.get(name) or {}
            code = _CAT_CODE.get(name, "?")
            for a in cat.get("athletes") or []:
                ath = a.get("athlete") or {}
                aid = _i(ath.get("id"))
                if aid is None:
                    continue
                r = out.get((tid, aid))
                if r is None:
                    r = out[(tid, aid)] = {"athlete_id": aid, "team_id": tid, "name": ath.get("displayName"),
                                           "jersey": ath.get("jersey"), "cats": ""}
                    for c in PLAYER_STATS:
                        r[c] = None
                if code not in r["cats"]:
                    r["cats"] += code
                for k, v in zip(keys, a.get("stats") or []):
                    cc = cols.get(k)
                    if not cc:
                        continue
                    if len(cc) == 2:
                        r[cc[0]], r[cc[1]] = _pair(v)
                    else:
                        r[cc[0]] = _i(v)
    return out


def _team_row(tb: dict) -> dict:
    row = {}
    for s in (tb or {}).get("statistics") or []:
        n, v = s.get("name"), s.get("displayValue")
        if n == "firstDowns":
            row["first_downs"] = _i(v)
        elif n == "totalYards":
            row["total_yds"] = _i(v)
        elif n == "netPassingYards":
            row["pass_yds"] = _i(v)
        elif n == "completionAttempts":
            row["pass_cmp"], row["pass_att"] = _pair(v, "/")
            if row["pass_cmp"] is None:
                row["pass_cmp"], row["pass_att"] = _pair(v, "-")
        elif n == "rushingYards":
            row["rush_yds"] = _i(v)
        elif n == "rushingAttempts":
            row["rush_att"] = _i(v)
        elif n == "turnovers":
            row["turnovers"] = _i(v)
        elif n == "thirdDownEff":
            row["third_conv"], row["third_att"] = _pair(v, "-")
        elif n == "totalPenaltiesYards":
            row["pen"], row["pen_yds"] = _pair(v, "-")
        elif n == "possessionTime":
            row["top_sec"] = _clock(v)
    return row


def parse_summary(js: dict, event: dict = None) -> dict:
    """The summary -> {game, teams, team_games, player_games}. `event` (the
    scoreboard row, when the caller has it) fills what the summary lacks —
    the conference ids and the FBS flag come only from the scoreboard and are
    never written from here. {} on a payload without a usable box score."""
    try:
        js = js or {}
        hdr = js.get("header") or {}
        hdr_c = (hdr.get("competitions") or [{}])[0]
        season = hdr.get("season") or {}
        comps = {c.get("homeAway"): c for c in hdr_c.get("competitors") or []}
        home_c, away_c = comps.get("home") or {}, comps.get("away") or {}
        ev = event or {}
        home_id = _i(home_c.get("id") or (home_c.get("team") or {}).get("id")) or ev.get("home_id")
        away_id = _i(away_c.get("id") or (away_c.get("team") or {}).get("id")) or ev.get("away_id")
        date = hdr_c.get("date") or ev.get("date")
        st = ((hdr_c.get("status") or {}).get("type") or {})
        odds = parse_odds_block(js.get("pickcenter"))
        if odds["spread_home"] is None and odds["total"] is None:
            odds = parse_odds_block(js.get("odds"))
        if odds["spread_home"] is None and odds["total"] is None and ev.get("total") is not None:
            odds = {"spread_home": ev.get("spread_home"), "total": ev.get("total"),
                    "provider": ev.get("odds_provider"), "home_ml": ev.get("home_ml"),
                    "away_ml": ev.get("away_ml")}
        gid = _i(hdr.get("id")) or ev.get("id")
        ed = et_date(date)
        periods = max(len(home_c.get("linescores") or []), len(away_c.get("linescores") or [])) or None
        game = {
            "id": gid, "date": date, "et_date": ed,
            "season": _i(season.get("year")) or ev.get("season") or (season_of_date(ed) if ed else None),
            "season_type": _i(season.get("type")) or ev.get("season_type"),
            "week": _i((hdr.get("week") if isinstance(hdr.get("week"), (int, str)) else None)) or ev.get("week"),
            "status": st.get("name") or ev.get("status"),
            "completed": 1 if (st.get("completed") or ev.get("completed")) else 0,
            "neutral": 1 if (hdr_c.get("neutralSite") if "neutralSite" in hdr_c else ev.get("neutral")) else 0,
            "conference_game": 1 if (hdr_c.get("conferenceCompetition")
                                     if "conferenceCompetition" in hdr_c else ev.get("conference_game")) else 0,
            "home_id": home_id, "away_id": away_id,
            "home_score": _i(home_c.get("score")) if home_c else ev.get("home_score"),
            "away_score": _i(away_c.get("score")) if away_c else ev.get("away_score"),
            "periods": periods,
            "spread_home": odds["spread_home"], "total": odds["total"],
            "odds_provider": odds["provider"], "home_ml": odds["home_ml"], "away_ml": odds["away_ml"],
        }
        if game["home_score"] is None and ev:
            game["home_score"], game["away_score"] = ev.get("home_score"), ev.get("away_score")
        bs = js.get("boxscore") or {}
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
            row.update(_team_row(tb))
            team_games[tid] = row

        players = _athlete_rows(bs)
        if not team_games and not players:
            return {}
        pts = {home_id: game["home_score"], away_id: game["away_score"]}
        ids = [t for t in (home_id, away_id) if t is not None]
        for tid in ids:
            opp = away_id if tid == home_id else home_id
            row = team_games.setdefault(tid, {"game_id": gid, "team_id": tid})
            pa, ra = row.get("pass_att"), row.get("rush_att")
            row.update(opponent_id=opp, home=1 if tid == home_id else 0, neutral=game["neutral"],
                       season=game["season"], et_date=ed, pts=pts.get(tid), opp_pts=pts.get(opp),
                       plays=(pa + ra) if (pa is not None and ra is not None) else None,
                       won=(1 if (pts.get(tid) is not None and pts.get(opp) is not None
                                  and pts[tid] > pts[opp]) else 0))
        player_games = []
        for (tid, aid), r in players.items():
            r.update(game_id=gid, opponent_id=(away_id if tid == home_id else home_id if tid == away_id else None),
                     home=1 if tid == home_id else 0, season=game["season"], et_date=ed, date=date)
            player_games.append(r)
        return {"game": game, "teams": teams_meta,
                "team_games": [team_games[t] for t in ids if t in team_games],
                "player_games": player_games}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaaf parse_summary failed: %s", str(exc)[:200])
        return {}


def trim_summary(js: dict) -> dict:
    """The parts of a summary worth archiving locally (box score, header,
    lines, drives with play text) — the optional raw archive, never needed by
    the model."""
    js = js or {}
    return {k: js.get(k) for k in ("header", "boxscore", "pickcenter", "odds", "drives", "gameInfo")}
