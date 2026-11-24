"""
bo3.gg API client for VALORANT — read-only, paced, never raises.

PROBED 2026-11-24. Same host and manners as esports/cs2/client.py: base
https://api.bo3.gg/api/v1 with a bo3.gg Referer/Origin; plain requests get
JSON; no challenge anywhere. If one ever appears, src.books.http.get_json
raises Blocked and this client returns nothing — no challenge is solved, ever
(the backfill stops on the first one).

VALORANT IS discipline_id 2, AND ITS MAPS ARE NOT "games". The CS2 paths do
not carry Valorant maps: /matches/{slug}?with=games returns `games: []` and
/games?filter[games.match_id][eq]=ID counts 0 for a Valorant match. bo3's own
front end reads Valorant from separate `vlr_*` resources (its bundle maps
discipline 2 to gamesPropertyName "vlr_games"). What answers:

  /matches?filter[matches.discipline_id][eq]=2
          &filter[matches.status][in]=finished|upcoming|current
          &filter[matches.tier][in]=s,a,b,c       (d is empty for Valorant)
          &filter[matches.start_date][gt]=ISO     only gt / lt (the CS2 note)
          &with=teams,tournament                  team names + tournament name
          &sort=-start_date&page[limit]=50&page[offset]=0
      15,392 finished Valorant matches on 11/24; the 12 months to 11/24 hold
      S 678, A 249, B 2,260, C 57.

  /vlr/stats/matches/{match_id}/players_stats
      ONE CALL = THE WHOLE MATCH: a list of maps ("vlr games"), each with
      game_number, begin_at, vlr_map_id, map_url ("/Game/Maps/Jam/Jam"),
      winner/loser team id and score, overtime, and `vlr_game_players` — the
      ten players: kills, death, assists, head_shots / body_shots / leg_shots
      (HITS, not headshot kills), first_kills, first_death, trade_kills /
      trade_death, combat_score (sum; ACS = / rounds), damage, op_kills
      (Operator kills), plants, defuses, m2..m6 multikills, c1..c5 clutches,
      rounds_count, win, team_id, enemy_team_id, vlr_agent_id and
      vlr_agent_role_id. Also `vlr_game_rounds` (round-by-round; heavy, ~50 KB
      gzipped per two-map match — read and dropped). An unparsed match
      (parsed_status "waiting") returns its maps "in_queue" with no players.

  /vlr/stats/matches/{match_id}/lineup
      The ten players: vlr_player_id, team_id and vlr_player {id, player_id
      (the bo3 player id), nickname, game_name "EF s0pp", player {slug,
      nickname, team_id}}. The stats rows carry only vlr_player_id, so this
      is the name mapping.

AGENT ROLES COME FROM bo3 ITSELF (vlr_agent_role_id), checked against the
agents in two matches (11/24): 1 = initiator (Fade, Skye, Sova), 2 = duelist
(Raze, Neon, Yoru, Jett, Waylay), 3 = sentinel (Sage, Chamber, Cypher, Veto),
4 = controller (Harbor, Omen, Viper, Astra). Agent ids follow bo3's front-end
enum (AGENTS below); an id past it (31 appeared, a duelist) keeps its role.

COST: one match = players_stats + lineup = 2 calls (plus one list page per
50 matches). Calls are paced per host (PACE seconds, default 0.6) — the same
host as CS2, so a process running both shares the pacing.
"""
from __future__ import annotations

import logging
import os
from urllib.parse import quote

log = logging.getLogger("baseline.esports.val.client")

BASE = "https://api.bo3.gg/api/v1"
HEADERS = {"Referer": "https://bo3.gg/", "Origin": "https://bo3.gg"}
DISCIPLINE = 2                      # bo3.gg discipline id for Valorant
PACE = float(os.getenv("VAL_BO3_PACE", "0.6") or 0.6)
TIMEOUT = float(os.getenv("VAL_BO3_TIMEOUT", "30") or 30)
TIERS = ("s", "a", "b", "c")

COUNTERS = {"requests": 0, "ok": 0, "blocked": 0, "failed": 0}

ROLES = {1: "initiator", 2: "duelist", 3: "sentinel", 4: "controller"}
# bo3's front-end agent enum (11/24 bundle); display only — the role comes
# from vlr_agent_role_id on every row.
AGENTS = {1: "Gekko", 2: "Fade", 3: "Breach", 4: "Raze", 5: "Chamber", 6: "KAY/O", 7: "Skye", 8: "Cypher",
          9: "Sova", 10: "Killjoy", 11: "Harbor", 12: "Viper", 13: "Phoenix", 14: "Astra", 15: "Brimstone",
          16: "Neon", 17: "Yoru", 18: "Sage", 19: "Reyna", 20: "Omen", 21: "Jett", 22: "Deadlock", 23: "Iso",
          24: "Clove", 25: "Vyse", 26: "Tejo", 27: "Waylay", 28: "Veto"}
# Riot's internal map names (map_url) -> the map; bo3's vlr_map objects list
# the same pairs as alternative_names ("lotus" / "Jam", "summit" / "Plummet").
# An unknown internal name passes through lower-cased.
MAP_URL_NAMES = {"ascent": "ascent", "duality": "bind", "triad": "haven", "bonsai": "split", "port": "icebox",
                 "foxtrot": "breeze", "canyon": "fracture", "pitt": "pearl", "jam": "lotus", "juliett": "sunset",
                 "infinity": "abyss", "rook": "corrode", "plummet": "summit"}


# ── transport ────────────────────────────────────────────────────────────────
def _qs(params: dict) -> str:
    parts = []
    for k, v in params.items():
        if v is None:
            continue
        if isinstance(v, (list, tuple)):
            v = ",".join(str(x) for x in v)
        parts.append(f"{k}={quote(str(v), safe=',:.-_')}")
    return "&".join(parts)


def _get(path: str, params: dict = None):
    """GET BASE+path -> JSON, or None. Never raises (rule 2)."""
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
    except Exception as exc:  # noqa: BLE001 — rule 2
        COUNTERS["failed"] += 1
        log.warning("bo3.gg error on %s: %s", path, str(exc)[:160])
    return None


# ── parsers (pure; tested on saved payloads) ─────────────────────────────────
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


def map_key(map_url: str = None, vlr_map: dict = None) -> str:
    """'/Game/Maps/Jam/Jam' -> 'lotus'; a vlr_map object's slug wins."""
    if isinstance(vlr_map, dict) and vlr_map.get("slug"):
        return str(vlr_map["slug"]).strip().lower()
    s = str(map_url or "").strip().rstrip("/")
    name = s.split("/")[-1].strip().lower() if s else ""
    return MAP_URL_NAMES.get(name, name)


def role_name(role_id) -> str:
    return ROLES.get(_i(role_id))


def parse_team_brief(raw: dict) -> dict:
    raw = raw or {}
    return {"id": _i(raw.get("id")), "slug": raw.get("slug"), "name": raw.get("name"),
            "rank": _i(raw.get("rank")), "acronym": raw.get("acronym")}


def parse_match(raw: dict) -> dict:
    """One match row (list payload, with=teams,tournament) -> store columns."""
    raw = raw or {}
    tour = raw.get("tournament") or {}
    return {
        "id": _i(raw.get("id")), "slug": raw.get("slug"), "status": raw.get("status"),
        "start": raw.get("start_date"), "end": raw.get("end_date"),
        "bo_type": _i(raw.get("bo_type")), "tier": raw.get("tier"), "tier_rank": _i(raw.get("tier_rank")),
        "team1_id": _i(raw.get("team1_id")), "team2_id": _i(raw.get("team2_id")),
        "team1_score": _i(raw.get("team1_score")), "team2_score": _i(raw.get("team2_score")),
        "winner_team_id": _i(raw.get("winner_team_id")), "loser_team_id": _i(raw.get("loser_team_id")),
        "tournament_id": _i(raw.get("tournament_id")), "stage_id": _i(raw.get("stage_id")),
        "parsed_status": raw.get("parsed_status"),
        "tournament": tour.get("name"), "tournament_tier": tour.get("tier"), "event_type": tour.get("event_type"),
        "teams": [parse_team_brief(raw.get(k)) for k in ("team1", "team2") if isinstance(raw.get(k), dict)],
    }


def parse_player_stat(raw: dict) -> dict:
    """One player on one map (a vlr_game_players row)."""
    raw = raw or {}
    rounds = _i(raw.get("rounds_count"))
    cs = _i(raw.get("combat_score"))
    dmg = _i(raw.get("damage"))
    return {
        "stat_id": _i(raw.get("id")), "game_id": _i(raw.get("vlr_game_id")),
        "vlr_player_id": _i(raw.get("vlr_player_id")),
        "agent_id": _i(raw.get("vlr_agent_id")), "role_id": _i(raw.get("vlr_agent_role_id")),
        "role": role_name(raw.get("vlr_agent_role_id")),
        "rounds": rounds, "won": bool(raw.get("win")),
        "team_id": _i(raw.get("team_id")), "opponent_id": _i(raw.get("enemy_team_id")),
        "kills": _i(raw.get("kills")), "deaths": _i(raw.get("death")), "assists": _i(raw.get("assists")),
        "headshots": _i(raw.get("head_shots")), "bodyshots": _i(raw.get("body_shots")),
        "legshots": _i(raw.get("leg_shots")),
        "first_kills": _i(raw.get("first_kills")), "first_deaths": _i(raw.get("first_death")),
        "trade_kills": _i(raw.get("trade_kills")), "trade_deaths": _i(raw.get("trade_death")),
        "op_kills": _i(raw.get("op_kills")), "plants": _i(raw.get("plants")), "defuses": _i(raw.get("defuses")),
        "combat_score": cs, "acs": (cs / rounds) if (cs is not None and rounds) else None,
        "damage": dmg, "adr": (dmg / rounds) if (dmg is not None and rounds) else None,
        "multi2": _i(raw.get("m2")), "multi3": _i(raw.get("m3")), "multi4": _i(raw.get("m4")),
        "multi5": _i(raw.get("m5")),
        "clutches": sum(_i(raw.get(f"c{k}")) or 0 for k in range(1, 6)),
    }


def parse_game(raw: dict, match: dict = None) -> dict:
    """One map (a vlr game) with its players; the scoreline put on team1/team2
    when the parent match is given."""
    raw = raw or {}
    ws, ls = _i(raw.get("winner_score")), _i(raw.get("loser_score"))
    wid, lid = _i(raw.get("winner_team_id")), _i(raw.get("loser_team_id"))
    players = [parse_player_stat(p) for p in (raw.get("vlr_game_players") or []) if isinstance(p, dict)]
    rounds = (ws + ls) if (ws is not None and ls is not None) else None
    if rounds is None:
        rr = [p["rounds"] for p in players if p.get("rounds")]
        rounds = max(rr) if rr else None
    out = {
        "id": _i(raw.get("id")), "match_id": _i(raw.get("match_id")), "number": _i(raw.get("game_number")),
        "map": map_key(raw.get("map_url"), raw.get("vlr_map")), "map_url": raw.get("map_url"),
        "vlr_map_id": _i(raw.get("vlr_map_id")),
        "status": raw.get("status"), "state": raw.get("state"), "begin_at": raw.get("begin_at"),
        "overtime": _i(raw.get("overtime")), "rounds": rounds,
        "winner_score": ws, "loser_score": ls, "winner_team_id": wid, "loser_team_id": lid,
        "team1_id": None, "team2_id": None, "team1_rounds": None, "team2_rounds": None,
        "players": players,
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


def parse_match_stats(raw, match: dict = None) -> list:
    """/vlr/stats/matches/{id}/players_stats -> [parsed map], by map number."""
    if not isinstance(raw, list):
        return []
    maps = [parse_game(g, match) for g in raw if isinstance(g, dict)]
    maps.sort(key=lambda g: (g["number"] is None, g["number"] or 0))
    return maps


def parse_lineup(raw) -> dict:
    """/vlr/stats/matches/{id}/lineup -> {vlr_player_id: {player_id, nickname,
    slug, game_name, team_id}}. player_id is the bo3 player id (None when bo3
    has not linked the Riot account to a player)."""
    out = {}
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict):
            continue
        vp = x.get("vlr_player") or {}
        pl = vp.get("player") or {}
        vid = _i(x.get("vlr_player_id")) or _i(vp.get("id"))
        if vid is None:
            continue
        out[vid] = {"vlr_player_id": vid, "player_id": _i(vp.get("player_id")) or _i(pl.get("id")),
                    "nickname": pl.get("nickname") or vp.get("nickname"), "slug": pl.get("slug"),
                    "game_name": vp.get("game_name"), "team_id": _i(x.get("team_id")) or _i(pl.get("team_id"))}
    return out


# ── fetches ──────────────────────────────────────────────────────────────────
def matches_page(status: str = "finished", tiers=TIERS, after: str = None, before: str = None,
                 limit: int = 50, offset: int = 0, sort: str = "-start_date"):
    """(parsed matches, total count) for one page; `after`/`before` exclusive."""
    params = {
        "page[offset]": int(offset), "page[limit]": int(limit), "sort": sort,
        "filter[matches.status][in]": status,
        "filter[matches.discipline_id][eq]": DISCIPLINE,
        "with": "teams,tournament",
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


def iter_matches(status: str = "finished", tiers=TIERS, after: str = None, before: str = None,
                 page_size: int = 50, max_pages: int = 400):
    offset = 0
    for _ in range(max_pages):
        rows, total = matches_page(status, tiers, after, before, page_size, offset)
        if not rows:
            return
        yield from rows
        offset += len(rows)
        if offset >= total:
            return


def match_stats(match_id, match: dict = None) -> list:
    """Every map of a match with its player rows ([] on failure)."""
    js = _get(f"/vlr/stats/matches/{int(match_id)}/players_stats")
    return parse_match_stats(js, match)


def lineup(match_id) -> dict:
    js = _get(f"/vlr/stats/matches/{int(match_id)}/lineup")
    return parse_lineup(js)


def upcoming(tiers=("s", "a", "b", "c"), limit: int = 50) -> list:
    rows, _ = matches_page("upcoming", tiers, limit=limit, sort="start_date")
    return rows
