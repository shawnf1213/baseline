"""
bo3.gg API client for Counter-Strike 2 — read-only, paced, never raises.

PROBED 2026-11-23 (FREEZE_LOG 104). Base https://api.bo3.gg/api/v1, with a
bo3.gg Referer/Origin. Plain requests get JSON; no challenge anywhere. If one
ever appears, src.books.http.get_json raises Blocked and this client returns
nothing — no challenge is solved, ever.

WHAT ANSWERS (and what silently does not):

  /matches?filter[matches.status][in]=finished|upcoming|current
          &filter[matches.discipline_id][eq]=1        (1 = CS2)
          &filter[matches.tier][in]=s,a               (tiers s a b c d)
          &filter[matches.start_date][gt]=ISO         ONLY gt / lt work —
          &filter[matches.start_date][lt]=ISO         gte, gteq, ge, from are
          &sort=-start_date&page[limit]=50            IGNORED (count unchanged)
          &page[offset]=0
      An unknown filter key is ignored, not rejected: a typo returns the whole
      corpus (77,693 finished matches), so every filter here is verified.

  /matches/{slug}?scope=show-match&with=games,teams,tournament_deep
      Teams with name and RANK; the tournament (name, tier, LAN/online); and
      every map ("games") with map_name, number, the scoreline and the
      winning/losing team id (winner_team_clan.team.id). One call = the
      whole match's map results. `match_maps` (veto) came back EMPTY even on
      tier-S matches — veto tendency is inferred from maps played.

  /games/{game_id}/players_stats
      All ten players for one map: kills, death, assists, headshots,
      first_kills, first_death, trade_kills/death, kast, adr, player_rating,
      clutches, multikills, damage. THE NAME MAPPING IS EMBEDDED:
      steam_profile.player = {id, slug, nickname, team_id, is_coach} and
      team_clan.team = {id, slug, name, rank}. No separate lookup needed.
      (/steam_profiles/{id} is 404; the players list ignores a
      steam_profile filter.) There is NO weapon split (weapons_stats returns
      the same rows), so the AWP role is not in the data.

  /teams/{slug}?with=players     team, rank, acronym and the roster
  /players?filter[team_id][eq]=ID  roster by team id (players.team_id is ignored)
  /players/{slug}                player, team; `role` is null for every
                                 player checked (ZywOo, m0NESY, tier-S rosters)
  /players/{slug}/general_stats  career totals (kills, deaths, rounds, maps)

COST: one match = 1 detail call + 1 call per map played (a best of three is
3–4 calls). Calls are paced per host (PACE seconds, default 0.6).
"""
from __future__ import annotations

import logging
import os
from urllib.parse import quote

log = logging.getLogger("baseline.esports.cs2.client")

BASE = "https://api.bo3.gg/api/v1"
HEADERS = {"Referer": "https://bo3.gg/", "Origin": "https://bo3.gg"}
DISCIPLINE = 1                      # bo3.gg discipline id for CS2
PACE = float(os.getenv("CS2_BO3_PACE", "0.6") or 0.6)
TIMEOUT = float(os.getenv("CS2_BO3_TIMEOUT", "25") or 25)
TIERS = ("s", "a", "b", "c", "d")

# what this process has spent — the backfill reports it per match
COUNTERS = {"requests": 0, "ok": 0, "blocked": 0, "failed": 0}

# CS2 map pool names, bo3 "de_*" form -> display. Unknown maps pass through.
MAP_DISPLAY = {
    "dust2": "Dust2", "mirage": "Mirage", "inferno": "Inferno", "nuke": "Nuke",
    "ancient": "Ancient", "anubis": "Anubis", "train": "Train", "overpass": "Overpass",
    "vertigo": "Vertigo", "cache": "Cache", "cobblestone": "Cobblestone", "tuscan": "Tuscan",
}


# ── transport ────────────────────────────────────────────────────────────────
def _qs(params: dict) -> str:
    """Query string with bo3's bracketed keys left literal."""
    parts = []
    for k, v in params.items():
        if v is None:
            continue
        if isinstance(v, (list, tuple)):
            v = ",".join(str(x) for x in v)
        parts.append(f"{k}={quote(str(v), safe=',:.-_')}")
    return "&".join(parts)


def _get(path: str, params: dict = None):
    """GET BASE+path -> JSON, or None. Never raises (Rule 2)."""
    from src.books.http import Blocked, Unavailable, get_json
    url = BASE + path
    if params:
        url += ("&" if "?" in url else "?") + _qs(params)
    COUNTERS["requests"] += 1
    try:
        js = get_json(url, HEADERS, timeout=TIMEOUT, min_interval=PACE)
        COUNTERS["ok"] += 1
        return js
    except Blocked as exc:
        COUNTERS["blocked"] += 1
        log.warning("bo3.gg BLOCKED (not pursued): %s", exc)
    except Unavailable as exc:
        COUNTERS["failed"] += 1
        log.info("bo3.gg unavailable: %s", exc)
    except Exception as exc:  # noqa: BLE001 — Rule 2
        COUNTERS["failed"] += 1
        log.warning("bo3.gg error on %s: %s", path, str(exc)[:160])
    return None


# ── parsers (pure; tested on saved payloads) ─────────────────────────────────
def map_key(name) -> str:
    """'de_dust2' / 'Dust2' / 'DE_DUST2' -> 'dust2'."""
    s = str(name or "").strip().lower()
    return s[3:] if s.startswith("de_") else s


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


def parse_match(raw: dict) -> dict:
    """One match row (list or detail payload) -> the columns the store keeps."""
    raw = raw or {}
    return {
        "id": _i(raw.get("id")), "slug": raw.get("slug"), "status": raw.get("status"),
        "start": raw.get("start_date"), "end": raw.get("end_date"),
        "bo_type": _i(raw.get("bo_type")), "tier": raw.get("tier"), "tier_rank": _i(raw.get("tier_rank")),
        "team1_id": _i(raw.get("team1_id")), "team2_id": _i(raw.get("team2_id")),
        "team1_score": _i(raw.get("team1_score")), "team2_score": _i(raw.get("team2_score")),
        "winner_team_id": _i(raw.get("winner_team_id")), "loser_team_id": _i(raw.get("loser_team_id")),
        "tournament_id": _i(raw.get("tournament_id")), "stage_id": _i(raw.get("stage_id")),
        "parsed_status": raw.get("parsed_status"),
    }


def parse_team_brief(raw: dict) -> dict:
    raw = raw or {}
    return {"id": _i(raw.get("id")), "slug": raw.get("slug"), "name": raw.get("name"),
            "rank": _i(raw.get("rank")), "acronym": raw.get("acronym")}


def parse_game(raw: dict, match: dict = None) -> dict:
    """One map. With the parent match, the scoreline is put on team1/team2."""
    raw = raw or {}
    ws, ls = _i(raw.get("winner_clan_score")), _i(raw.get("loser_clan_score"))
    wid = _i(((raw.get("winner_team_clan") or {}).get("team") or {}).get("id"))
    lid = _i(((raw.get("loser_team_clan") or {}).get("team") or {}).get("id"))
    rounds = _i(raw.get("rounds_count"))
    if rounds is None and ws is not None and ls is not None:
        rounds = ws + ls
    out = {
        "id": _i(raw.get("id")), "match_id": _i(raw.get("match_id")), "number": _i(raw.get("number")),
        "map": map_key(raw.get("map_name")), "status": raw.get("status"), "state": raw.get("state"),
        "begin_at": raw.get("begin_at"), "rounds": rounds,
        "winner_score": ws, "loser_score": ls, "winner_team_id": wid, "loser_team_id": lid,
        "winner_clan": raw.get("winner_clan_name"), "loser_clan": raw.get("loser_clan_name"),
        "team1_id": None, "team2_id": None, "team1_rounds": None, "team2_rounds": None,
    }
    if match:
        t1, t2 = match.get("team1_id"), match.get("team2_id")
        out["team1_id"], out["team2_id"] = t1, t2
        if out["match_id"] is None:
            out["match_id"] = match.get("id")
        if wid is not None and ws is not None and ls is not None:
            if wid == t1:
                out["team1_rounds"], out["team2_rounds"] = ws, ls
            elif wid == t2:
                out["team1_rounds"], out["team2_rounds"] = ls, ws
    return out


def parse_match_detail(raw: dict) -> dict:
    """{match, teams, maps} from a show-match payload."""
    raw = raw or {}
    m = parse_match(raw)
    tour = raw.get("tournament") or {}
    m.update({"tournament": tour.get("name"), "tournament_tier": tour.get("tier"),
              "event_type": tour.get("event_type"),
              "round_name": (raw.get("round") or {}).get("name")})
    teams = [parse_team_brief(raw.get(k)) for k in ("team1", "team2") if raw.get(k)]
    maps = [parse_game(g, m) for g in (raw.get("games") or [])]
    maps.sort(key=lambda g: (g["number"] is None, g["number"] or 0))
    return {"match": m, "teams": teams, "maps": maps}


def parse_player_stat(raw: dict) -> dict:
    """One player on one map. The bo3 player and team ride inside the row."""
    raw = raw or {}
    sp = raw.get("steam_profile") or {}
    pl = sp.get("player") or {}
    tc = raw.get("team_clan") or {}
    tm = tc.get("team") or {}
    mk = raw.get("multikills") or {}
    return {
        "stat_id": _i(raw.get("id")), "game_id": _i(raw.get("game_id")),
        "steam_profile_id": _i(raw.get("steam_profile_id")),
        "player_id": _i(pl.get("id")) or _i(sp.get("player_id")),
        "nickname": pl.get("nickname") or sp.get("nickname"), "slug": pl.get("slug"),
        "is_coach": bool(pl.get("is_coach")),
        "team_id": _i(tm.get("id")) or _i(tc.get("team_id")), "team_name": tm.get("name"),
        "team_slug": tm.get("slug"), "team_rank": _i(tm.get("rank")),
        "clan": raw.get("clan_name"), "enemy_clan": raw.get("enemy_clan_name"),
        "won": bool(raw.get("win")),
        "kills": _i(raw.get("kills")), "deaths": _i(raw.get("death")), "assists": _i(raw.get("assists")),
        "headshots": _i(raw.get("headshots")), "first_kills": _i(raw.get("first_kills")),
        "first_deaths": _i(raw.get("first_death")), "trade_kills": _i(raw.get("trade_kills")),
        "trade_deaths": _i(raw.get("trade_death")), "kast": _f(raw.get("kast")), "adr": _f(raw.get("adr")),
        "rating": _f(raw.get("player_rating")), "clutches": _i(raw.get("clutches")),
        "damage": _i(raw.get("damage")),
        "multi2": _i(mk.get("2")), "multi3": _i(mk.get("3")), "multi4": _i(mk.get("4")), "multi5": _i(mk.get("5")),
    }


def parse_team(raw: dict) -> dict:
    """Team detail (?with=players) -> team + roster (coaches flagged)."""
    raw = raw or {}
    t = parse_team_brief(raw)
    t["players"] = [{"id": _i(p.get("id")), "slug": p.get("slug"), "nickname": p.get("nickname"),
                     "team_id": _i(p.get("team_id")), "is_coach": bool(p.get("is_coach"))}
                    for p in (raw.get("players") or [])]
    return t


# ── fetches ──────────────────────────────────────────────────────────────────
def matches_page(status: str = "finished", tiers=("s", "a"), after: str = None, before: str = None,
                 limit: int = 50, offset: int = 0, sort: str = "-start_date"):
    """(parsed matches, total count) for one page. `after`/`before` are ISO
    datetimes, exclusive (bo3 honours only gt/lt)."""
    params = {
        "page[offset]": int(offset), "page[limit]": int(limit), "sort": sort,
        "filter[matches.status][in]": status,
        "filter[matches.discipline_id][eq]": DISCIPLINE,
    }
    if tiers:
        params["filter[matches.tier][in]"] = list(tiers)
    if after:
        params["filter[matches.start_date][gt]"] = after
    if before:
        params["filter[matches.start_date][lt]"] = before
    js = _get("/matches", params)
    if not isinstance(js, dict):
        return [], 0
    rows = [parse_match(r) for r in js.get("results") or []]
    total = _i((js.get("total") or {}).get("count")) or 0
    return rows, total


def iter_matches(status: str = "finished", tiers=("s", "a"), after: str = None, before: str = None,
                 page_size: int = 50, max_pages: int = 100):
    """Every match in the window, newest first, page by page."""
    offset = 0
    for _ in range(max_pages):
        rows, total = matches_page(status, tiers, after, before, page_size, offset)
        if not rows:
            return
        yield from rows
        offset += len(rows)
        if offset >= total:
            return


def match_detail(slug_or_id) -> dict:
    """{match, teams, maps} or None."""
    js = _get(f"/matches/{slug_or_id}", {"scope": "show-match", "with": "games,teams,tournament_deep"})
    return parse_match_detail(js) if isinstance(js, dict) and js.get("id") else None


def game_stats(game_id) -> list:
    """Parsed per-player rows for one map; [] when not parsed yet or on failure."""
    js = _get(f"/games/{int(game_id)}/players_stats")
    if not isinstance(js, list):
        return []
    return [parse_player_stat(r) for r in js if isinstance(r, dict)]


def team(slug_or_id) -> dict:
    js = _get(f"/teams/{slug_or_id}", {"with": "players"})
    return parse_team(js) if isinstance(js, dict) and js.get("id") else None


def team_players(team_id: int) -> list:
    js = _get("/players", {"filter[team_id][eq]": int(team_id), "page[limit]": 20})
    if not isinstance(js, dict):
        return []
    return [{"id": _i(p.get("id")), "slug": p.get("slug"), "nickname": p.get("nickname"),
             "team_id": _i(p.get("team_id")), "is_coach": bool(p.get("is_coach"))}
            for p in js.get("results") or []]


def find_player(name: str) -> dict:
    """bo3 player by slug, then by exact nickname, or None. bo3 IGNORES a
    filter it does not support and returns the whole corpus, so any answer
    with more than a handful of rows is treated as "no match" — never as the
    first row of 20,775 (`filter[nickname][in]`, `[ilike]` and `search` are
    all silently ignored; `slug][eq]` and `nickname][eq]` work, 11/23)."""
    s = str(name or "").strip()
    if not s:
        return None
    bare = s.strip("-_.' ")                   # "slaxz-" -> "slaxz"
    tries, seen = [], set()
    for slug in ("-".join(s.lower().split()), "-".join(bare.lower().split())):
        if slug and slug not in seen:
            seen.add(slug)
            tries.append({"filter[slug][eq]": slug})
    for nick in (s, bare):
        if nick and ("n", nick) not in seen:
            seen.add(("n", nick))
            tries.append({"filter[nickname][eq]": nick})
    for params in tries:
        js = _get("/players", {**params, "page[limit]": 5})
        if not isinstance(js, dict):
            continue
        total = _i((js.get("total") or {}).get("count")) or 0
        res = js.get("results") or []
        if 0 < total <= 3 and res:
            p = res[0]
            return {"id": _i(p.get("id")), "slug": p.get("slug"), "nickname": p.get("nickname"),
                    "team_id": _i(p.get("team_id")), "is_coach": bool(p.get("is_coach"))}
    return None


def upcoming(tiers=("s", "a", "b"), limit: int = 50) -> list:
    rows, _ = matches_page("upcoming", tiers, limit=limit, sort="start_date")
    return rows


def live(tiers=None, limit: int = 20) -> list:
    rows, _ = matches_page("current", tiers, limit=limit, sort="start_date")
    return rows
