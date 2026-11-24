"""
Leaguepedia Cargo client for League of Legends — read-only, paced, cached,
budgeted, never raises.

WHY LEAGUEPEDIA, NOT BO3.GG (probed 2026-11-24). bo3.gg lists LoL series
(discipline_id 3, 14,922 finished) but parses none: `filter[matches.
parsed_status][eq]=done` returns 0 for LoL against 44,030 for CS2 (so the
filter is honoured), every LoL match detail — the Worlds 2026 final included —
has `games: []`, and /games?filter[games.match_id] is empty. There is no
per-player LoL data there. Leaguepedia (lol.fandom.com, CC BY-SA 3.0) is the
community wiki every LoL stats site reads; its Cargo tables answer plain GETs
with JSON, no challenge (src.books.http.get_json raises Blocked if one ever
appears, and this client then returns nothing — no challenge is solved, ever).

THE API. https://lol.fandom.com/api.php?action=cargoquery&format=json with
`tables`, `fields` (aliased: Cargo turns underscores into spaces in the keys
it returns, so every field gets a plain alias), `where`, `join_on`,
`order_by`, `limit`, `offset`.
  - At most 500 rows per query for an anonymous client (CARGO_LIMIT): a bigger
    `limit` is refused with `ratelimited`.
  - Anonymous queries are rate-limited: a burst answers
    {"error": {"code": "ratelimited"}} (11/24: about five 500-row queries
    pass, then the IP waits a minute or more). The client paces every call
    (LOL_CARGO_PACE, 4 s, widened by half on every `ratelimited` up to 20 s
    and narrowed slowly after a run of successes), backs off 30 s / 60 s /
    120 s / 240 s on `ratelimited`, and keeps a daily budget
    (LOL_CARGO_DAILY_CAP, 1,500 queries) so no job can hammer the wiki.
  - Responses can be cached on disk (backfill.py passes a cache directory):
    a window that ended days ago never changes, so a re-run costs nothing.

TABLES USED
  ScoreboardGames (SG)    one row per GAME: GameId, MatchId (the series),
                          N_GameInMatch (game number), DateTime_UTC (game
                          start), Gamelength_Number (minutes), Team1/Team2,
                          WinTeam, Team1Kills/Team2Kills, gold, patch.
  ScoreboardPlayers (SP)  one row per player per game: Link (the player's
                          page — the stable id), Name (his handle that game),
                          Team/TeamVs, Role (Top/Jungle/Mid/Bot/Support),
                          Champion, Kills/Deaths/Assists, Gold, CS, damage,
                          vision, PlayerWin, TeamKills.
  MatchSchedule (MS)      one row per SERIES: BestOf, the score, the winner,
                          FF (forfeit).
  Tournaments (T)         League, Region, TournamentLevel (Primary /
                          Secondary / Showmatch) — joined on OverviewPage to
                          keep the leagues in SCOPE.
  Teams                   Name, Short (the codes books print: "GEN", "BLG").

SCOPE (which leagues are stored): every Primary tournament (the regional top
leagues — LCK, LPL, LEC, LCS / LTA, CBLOL, LCP — and the international events —
First Stand, MSI, EWC, Worlds — plus the preseason cups) and the tier-2 leagues
in SECONDARY_LEAGUES (Challengers / development leagues and the European
regional leagues: the ones books post now and then, and the history of every
player promoted into a top league). Showmatches are never read.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import logging
import os
import threading
import time

log = logging.getLogger("baseline.esports.lol.client")

BASE = "https://lol.fandom.com/api.php"
# A generic client name (no contact details): MediaWiki asks API clients to
# name themselves; plain requests only (never the browser impersonation).
HEADERS = {"User-Agent": "BaselineEsportsModel/1.0 (read-only Cargo client; responses cached)"}
PACE = float(os.getenv("LOL_CARGO_PACE", "4.0") or 4.0)
TIMEOUT = float(os.getenv("LOL_CARGO_TIMEOUT", "60") or 60)
DAILY_CAP = int(os.getenv("LOL_CARGO_DAILY_CAP", "1500") or 1500)
CARGO_LIMIT = 500
BACKOFF_S = (30, 60, 120, 240)

PACE_MAX = 20.0
COUNTERS = {"requests": 0, "ok": 0, "failed": 0, "ratelimited": 0, "budget_refused": 0, "cache_hits": 0}
_budget = {"day": None, "used": 0}
_lock = threading.Lock()
_pace = {"now": PACE, "streak": 0}
CACHE = {"dir": None}

# Tier-2 leagues kept besides every Primary tournament (Leaguepedia's League
# names, 2025-2026). Academy leagues and one-off cups are left out.
SECONDARY_LEAGUES = (
    "LCK Challengers League", "LoL Development League", "EMEA Masters", "Prime League 1st Division",
    "Prime League Pro Division", "La Ligue Française", "LoL Japan League", "Pacific Championship Series",
    "Vietnam Championship Series", "North American Challengers League", "Circuito Desafiante",
    "Turkish Championship League", "Northern League of Legends Championship", "LVP SuperLiga",
    "Arabian League", "Rift Legends", "Hellenic Legends League", "TransIP Road Of Legends", "LIT",
    "Esports Balkan League", "Hitpoint Masters", "Liga Portuguesa", "Asia Masters",
    "League of Legends Thailand Series", "Liga Regional Norte", "Liga Regional Sur",
)
INTERNATIONAL_REGION = "International"
ROLE_POS = {"top": 1, "jungle": 2, "mid": 3, "bot": 4, "support": 5}

SG_FIELDS = ("SG.GameId=gameid,SG.MatchId=matchid,SG.OverviewPage=page,SG.Team1=team1,SG.Team2=team2,"
             "SG.WinTeam=winteam,SG.Winner=winner,SG.DateTime_UTC=datetime,SG.Gamelength_Number=gamelen,"
             "SG.N_GameInMatch=ngame,SG.Team1Kills=tkills1,SG.Team2Kills=tkills2,SG.Team1Gold=tgold1,"
             "SG.Team2Gold=tgold2,SG.Patch=patch,T.League=league,T.TournamentLevel=level,T.Region=region")
SP_FIELDS = ("SP.Link=link,SP.Name=name,SP.Team=team,SP.TeamVs=teamvs,SP.Champion=champion,SP.Kills=kills,"
             "SP.Deaths=deaths,SP.Assists=assists,SP.Gold=gold,SP.CS=cs,SP.DamageToChampions=damage,"
             "SP.VisionScore=vision,SP.Role=role,SP.Side=side,SP.PlayerWin=win,SP.DateTime_UTC=datetime,"
             "SP.GameId=gameid,SP.MatchId=matchid,SP.OverviewPage=page,SP.TeamKills=teamkills,"
             "SP.UniqueLine=uline")
MS_FIELDS = ("MS.MatchId=matchid,MS.OverviewPage=page,MS.Team1=team1,MS.Team2=team2,MS.Winner=winner,"
             "MS.Team1Score=score1,MS.Team2Score=score2,MS.BestOf=bestof,MS.DateTime_UTC=datetime,MS.FF=ff,"
             "T.League=league,T.TournamentLevel=level,T.Region=region")
T_FIELDS = ("T.OverviewPage=page,T.Name=name,T.League=league,T.Region=region,T.Year=year,"
            "T.TournamentLevel=level,T.IsOfficial=official,T.IsQualifier=qualifier,T.IsPlayoffs=playoffs,"
            "T.DateStart=datestart,T.Date=dateend,T.EventType=eventtype")


# ── transport ────────────────────────────────────────────────────────────────
def _spend() -> bool:
    day = _dt.datetime.now(_dt.timezone.utc).date().isoformat()
    with _lock:
        if _budget["day"] != day:
            _budget.update(day=day, used=0)
        if _budget["used"] >= DAILY_CAP:
            COUNTERS["budget_refused"] += 1
            return False
        _budget["used"] += 1
        return True


def budget_left() -> int:
    day = _dt.datetime.now(_dt.timezone.utc).date().isoformat()
    with _lock:
        return DAILY_CAP if _budget["day"] != day else max(0, DAILY_CAP - _budget["used"])


def _cache_path(params: dict):
    d = CACHE.get("dir")
    if not d:
        return None
    key = hashlib.sha1(json.dumps(params, sort_keys=True).encode("utf-8")).hexdigest()
    return os.path.join(d, key[:2], key + ".json")


def _sleep(s: float):
    time.sleep(s)


def _paced(ok: bool):
    """Adaptive pacing: widen by half on a rate-limit, narrow 10% after ten
    straight successes (never below PACE)."""
    with _lock:
        if not ok:
            _pace["now"] = min(PACE_MAX, _pace["now"] * 1.5)
            _pace["streak"] = 0
        else:
            _pace["streak"] += 1
            if _pace["streak"] >= 10:
                _pace["now"] = max(PACE, _pace["now"] * 0.9)
                _pace["streak"] = 0


def pace_now() -> float:
    return _pace["now"]


def cargo(tables: str, fields: str, where: str = None, join_on: str = None, order_by: str = None,
          limit: int = CARGO_LIMIT, offset: int = 0, group_by: str = None, cache: bool = False):
    """Rows (plain dicts keyed by the field aliases) of one Cargo query, or
    None on failure (error, budget, block). Never raises (rule 2)."""
    params = {"action": "cargoquery", "format": "json", "tables": tables, "fields": fields,
              "limit": str(min(int(limit), CARGO_LIMIT)), "offset": str(int(offset))}
    for k, v in (("where", where), ("join_on", join_on), ("order_by", order_by), ("group_by", group_by)):
        if v:
            params[k] = v
    path = _cache_path(params) if cache else None
    if path and os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                COUNTERS["cache_hits"] += 1
                return json.load(fh)
        except Exception:  # noqa: BLE001 — a bad cache file is refetched
            pass
    from src.books.http import Blocked, Unavailable, get_json
    for attempt in range(len(BACKOFF_S) + 1):
        if not _spend():
            log.info("leaguepedia daily budget spent (%s)", DAILY_CAP)
            return None
        COUNTERS["requests"] += 1
        try:
            js = get_json(BASE, HEADERS, params=params, timeout=TIMEOUT, min_interval=_pace["now"],
                          impersonate=False)
        except Blocked as exc:
            COUNTERS["failed"] += 1
            log.warning("leaguepedia BLOCKED (not pursued): %s", exc)
            return None
        except Unavailable as exc:
            COUNTERS["failed"] += 1
            log.info("leaguepedia unavailable: %s", exc)
            if attempt < 1:
                _sleep(10)
                continue
            return None
        except Exception as exc:  # noqa: BLE001 — rule 2
            COUNTERS["failed"] += 1
            log.warning("leaguepedia error: %s", str(exc)[:160])
            return None
        if not isinstance(js, dict):
            COUNTERS["failed"] += 1
            return None
        err = js.get("error")
        if err:
            if (err.get("code") or "") == "ratelimited" and attempt < len(BACKOFF_S):
                COUNTERS["ratelimited"] += 1
                _paced(False)
                log.info("leaguepedia rate-limited; waiting %ss (pace now %.1fs)", BACKOFF_S[attempt], _pace["now"])
                _sleep(BACKOFF_S[attempt])
                continue
            COUNTERS["failed"] += 1
            log.info("leaguepedia API error: %s", str(err)[:200])
            return None
        rows = [r.get("title") or {} for r in js.get("cargoquery") or [] if isinstance(r, dict)]
        COUNTERS["ok"] += 1
        _paced(True)
        if path:
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(rows, fh)
            except Exception:  # noqa: BLE001
                pass
        return rows
    return None


def cargo_all(tables: str, fields: str, where: str = None, join_on: str = None, order_by: str = None,
              cache: bool = False, max_pages: int = 200):
    """Every row of a query, page by page (CARGO_LIMIT rows a page). None when
    any page fails (the caller retries the window later)."""
    out = []
    for page in range(max_pages):
        rows = cargo(tables, fields, where, join_on, order_by, CARGO_LIMIT, page * CARGO_LIMIT, cache=cache)
        if rows is None:
            return None
        out.extend(rows)
        if len(rows) < CARGO_LIMIT:
            return out
    return out


# ── parsers (pure; tested on saved payloads) ─────────────────────────────────
def _i(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _s(v):
    s = (v or "").strip() if isinstance(v, str) else (None if v is None else str(v))
    return s or None


def iso(dt_str) -> str:
    """Leaguepedia's '2026-11-21 19:56:00' (UTC) -> '2026-11-21T19:56:00Z'."""
    s = _s(dt_str)
    if not s:
        return None
    try:
        d = _dt.datetime.fromisoformat(s.replace("Z", "").replace("T", " "))
    except ValueError:
        return None
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def epoch(iso_str: str) -> int:
    return int(_dt.datetime.fromisoformat(str(iso_str).replace("Z", "+00:00")).timestamp())


def cargo_dt(iso_str: str) -> str:
    """'2026-11-21T19:56:00Z' -> '2026-11-21 19:56:00' (a Cargo where value)."""
    return str(iso_str).replace("T", " ").replace("Z", "")[:19]


def tier_of(level, league) -> int:
    """1 = a Primary tournament (top leagues, internationals, preseason cups);
    2 = a SECONDARY_LEAGUES league; None = out of scope."""
    if (level or "") == "Primary":
        return 1
    if (league or "") in SECONDARY_LEAGUES:
        return 2
    return None


def parse_game(raw: dict) -> dict:
    """One ScoreboardGames row -> the columns the store keeps."""
    raw = raw or {}
    return {
        "id": _s(raw.get("gameid")), "series_id": _s(raw.get("matchid")), "overview_page": _s(raw.get("page")),
        "team1": _s(raw.get("team1")), "team2": _s(raw.get("team2")), "winner_team": _s(raw.get("winteam")),
        "winner": _i(raw.get("winner")), "start": iso(raw.get("datetime")), "duration_min": _f(raw.get("gamelen")),
        "game_number": _i(raw.get("ngame")), "team1_kills": _i(raw.get("tkills1")),
        "team2_kills": _i(raw.get("tkills2")), "team1_gold": _i(raw.get("tgold1")),
        "team2_gold": _i(raw.get("tgold2")), "patch": _s(raw.get("patch")), "league": _s(raw.get("league")),
        "level": _s(raw.get("level")), "region": _s(raw.get("region")),
        "tier": tier_of(raw.get("level"), raw.get("league")),
        "international": 1 if _s(raw.get("region")) == INTERNATIONAL_REGION else 0,
    }


def parse_player(raw: dict) -> dict:
    """One ScoreboardPlayers row. The player's id is his page (Link); his
    handle that game is `name`."""
    raw = raw or {}
    role = (_s(raw.get("role")) or "").lower()
    win = (_s(raw.get("win")) or "").lower()
    link = _s(raw.get("link")) or _s(raw.get("name"))
    return {
        "game_id": _s(raw.get("gameid")), "player": link, "name": _s(raw.get("name")) or link,
        "series_id": _s(raw.get("matchid")), "overview_page": _s(raw.get("page")), "date": iso(raw.get("datetime")),
        "team": _s(raw.get("team")), "opponent": _s(raw.get("teamvs")), "champion": _s(raw.get("champion")),
        "role": role if role in ROLE_POS else None, "pos": ROLE_POS.get(role),
        "side": _i(raw.get("side")), "won": 1 if win == "yes" else (0 if win == "no" else None),
        "kills": _i(raw.get("kills")), "deaths": _i(raw.get("deaths")), "assists": _i(raw.get("assists")),
        "gold": _i(raw.get("gold")), "cs": _i(raw.get("cs")), "damage": _i(raw.get("damage")),
        "vision": _f(raw.get("vision")), "team_kills": _i(raw.get("teamkills")), "uline": _s(raw.get("uline")),
    }


def parse_series(raw: dict) -> dict:
    """One MatchSchedule row (a series)."""
    raw = raw or {}
    return {
        "id": _s(raw.get("matchid")), "overview_page": _s(raw.get("page")), "team1": _s(raw.get("team1")),
        "team2": _s(raw.get("team2")), "winner": _i(raw.get("winner")), "team1_score": _i(raw.get("score1")),
        "team2_score": _i(raw.get("score2")), "best_of": _i(raw.get("bestof")),
        "sched_start": iso(raw.get("datetime")), "ff": _s(raw.get("ff")), "league": _s(raw.get("league")),
        "level": _s(raw.get("level")), "region": _s(raw.get("region")),
        "tier": tier_of(raw.get("level"), raw.get("league")),
        "international": 1 if _s(raw.get("region")) == INTERNATIONAL_REGION else 0,
    }


def parse_tournament(raw: dict) -> dict:
    raw = raw or {}
    return {
        "overview_page": _s(raw.get("page")), "name": _s(raw.get("name")), "league": _s(raw.get("league")),
        "region": _s(raw.get("region")), "year": _s(raw.get("year")), "level": _s(raw.get("level")),
        "is_official": _i(raw.get("official")), "is_qualifier": _i(raw.get("qualifier")),
        "is_playoffs": _i(raw.get("playoffs")), "date_start": _s(raw.get("datestart")),
        "date_end": _s(raw.get("dateend")), "event_type": _s(raw.get("eventtype")),
        "tier": tier_of(raw.get("level"), raw.get("league")),
        "international": 1 if _s(raw.get("region")) == INTERNATIONAL_REGION else 0,
    }


def parse_team(raw: dict) -> dict:
    raw = raw or {}
    return {"name": _s(raw.get("name")), "short": _s(raw.get("short")), "region": _s(raw.get("region")),
            "overview_page": _s(raw.get("page"))}


# ── fetches ──────────────────────────────────────────────────────────────────
def _quote(s: str) -> str:
    return "'" + str(s).replace("\\", "").replace("'", "\\'") + "'"


SCOPES = ("all", "primary", "secondary")


def scope_where(alias: str = "T", scope: str = "all") -> str:
    """The SCOPE as a Cargo condition on the joined Tournaments table:
    "all" (Primary or a SECONDARY_LEAGUES league), "primary" or "secondary"
    (the backfill reads the top leagues first, then the tier-2 ones)."""
    names = ",".join(_quote(n) for n in SECONDARY_LEAGUES)
    if scope == "primary":
        return f"{alias}.TournamentLevel = 'Primary'"
    if scope == "secondary":
        return f"({alias}.TournamentLevel = 'Secondary' AND {alias}.League IN ({names}))"
    return f"({alias}.TournamentLevel = 'Primary' OR {alias}.League IN ({names}))"


def _window(col: str, t0_iso: str, t1_iso: str) -> str:
    return f"{col} >= '{cargo_dt(t0_iso)}' AND {col} < '{cargo_dt(t1_iso)}'"


def games_between(t0_iso: str, t1_iso: str, cache: bool = False, scope: str = "all"):
    """Every in-scope game started in [t0, t1) (ISO UTC). None on failure."""
    rows = cargo_all("ScoreboardGames=SG,Tournaments=T", SG_FIELDS,
                     where=_window("SG.DateTime_UTC", t0_iso, t1_iso) + " AND " + scope_where("T", scope),
                     join_on="SG.OverviewPage=T.OverviewPage", order_by="SG.DateTime_UTC,SG.GameId", cache=cache)
    return None if rows is None else [g for g in (parse_game(r) for r in rows) if g["id"]]


def players_between(t0_iso: str, t1_iso: str, cache: bool = False, scope: str = "all"):
    """Every in-scope player row of games started in [t0, t1). None on failure."""
    rows = cargo_all("ScoreboardPlayers=SP,Tournaments=T", SP_FIELDS,
                     where=_window("SP.DateTime_UTC", t0_iso, t1_iso) + " AND " + scope_where("T", scope),
                     join_on="SP.OverviewPage=T.OverviewPage", order_by="SP.DateTime_UTC,SP.UniqueLine", cache=cache)
    return None if rows is None else [p for p in (parse_player(r) for r in rows) if p["game_id"] and p["player"]]


def series_between(t0_iso: str, t1_iso: str, cache: bool = False, scope: str = "all"):
    """Every in-scope series scheduled in [t0, t1). None on failure."""
    rows = cargo_all("MatchSchedule=MS,Tournaments=T", MS_FIELDS,
                     where=_window("MS.DateTime_UTC", t0_iso, t1_iso) + " AND " + scope_where("T", scope),
                     join_on="MS.OverviewPage=T.OverviewPage", order_by="MS.DateTime_UTC,MS.MatchId", cache=cache)
    return None if rows is None else [s for s in (parse_series(r) for r in rows) if s["id"]]


def tournaments_between(d0: str, d1: str, cache: bool = False):
    """In-scope tournaments starting in [d0, d1) (dates). None on failure."""
    rows = cargo_all("Tournaments=T", T_FIELDS,
                     where=f"T.DateStart >= '{d0[:10]}' AND T.DateStart < '{d1[:10]}' AND " + scope_where(),
                     order_by="T.DateStart,T.OverviewPage", cache=cache)
    return None if rows is None else [t for t in (parse_tournament(r) for r in rows) if t["overview_page"]]


def teams_named(names, cache: bool = False) -> list:
    """Teams rows (name, short code, region) for these team names; chunked."""
    names = sorted({n for n in names if n and "'" not in n and '"' not in n})
    out = []
    for i in range(0, len(names), 40):
        chunk = names[i:i + 40]
        lst = ",".join(_quote(n) for n in chunk)
        rows = cargo("Teams", "Teams.Name=name,Teams.Short=short,Teams.Region=region,Teams.OverviewPage=page",
                     where=f"Teams.Name IN ({lst}) OR Teams.OverviewPage IN ({lst})", limit=CARGO_LIMIT, cache=cache)
        if rows:
            out.extend(t for t in (parse_team(r) for r in rows) if t["name"])
    return out
