"""
League of Legends lines from the books layer, joined to Leaguepedia players.
Read-only.

NOTHING HERE FETCHES A BOOK ITSELF. PrizePicks ("LoL", league 121),
Underdog ("LOL") and Sleeper ("lol") are read through their src/books/
adapters inside an error boundary (rule 2). The adapters return `Offer`s
(src/books/schema.py); this module keeps the modelled markets:

    kills_m12    Kills Maps 1-2         assists_m12  Assists Maps 1-2
    deaths_m12   Deaths Maps 1-2        kills_m3     Kills Map 3
    kills_m1     Kills Map 1

THE NAME JOIN. Book names are handles ("Faker", "Chovy", "Ruler"). A
Leaguepedia player is his page (the Link, e.g. "Faker", or "Zeus (Choi
Woo-je)" when the handle is shared) with a handle per game. The index holds
each stored page under its newest handle and under the page name without the
bracketed real name:
    1. schema.player_key(name), through ALIASES        exact key
    2. the same key with leetspeak folded (0->o, 1->i…) loose key
    3. ambiguity -> the team decides (book team vs the player's newest team,
       by name or short code); still ambiguous -> the page with the most
       stored games when it has at least twice the next one's; else no match.
       A wrong join prices one player on another's history, so an unresolved
       name is left unpriced, never guessed.
"""
from __future__ import annotations

import importlib
import logging
import re

log = logging.getLogger("baseline.esports.lol.lines")

SPORT = "lol"
MARKETS = ("kills_m12", "assists_m12", "deaths_m12", "kills_m3", "kills_m1")
BOOKS = ("prizepicks", "underdog", "sleeper")

# book handle key -> Leaguepedia handle key (schema.player_key form); add a pair
# only after seeing a real miss in a join report.
ALIASES: dict = {}

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "$": "s", "@": "a"})
_TEAM_FILLER = {"team", "esports", "esport", "gaming", "club", "gg", "the", "lol", "e", "sports", "league",
                "of", "legends"}
_BRACKET = re.compile(r"\s*\([^)]*\)\s*$")


def _key(name: str) -> str:
    from src.books.schema import player_key
    return player_key(name)


def _loose(key: str) -> str:
    return (key or "").translate(_LEET).replace(" ", "")


def page_handle(page: str) -> str:
    """'Zeus (Choi Woo-je)' -> 'Zeus'."""
    return _BRACKET.sub("", page or "").strip()


# ── lines ────────────────────────────────────────────────────────────────────
def fetch_lines(books=BOOKS) -> tuple:
    """(offers as dicts, per-book report). LoL markets only. Never raises."""
    offers, report = [], {}
    for b in books:
        try:
            mod = importlib.import_module(f"src.books.{b}")
        except Exception as exc:  # noqa: BLE001
            report[b] = {"error": f"no adapter: {type(exc).__name__}"}
            continue
        if SPORT not in getattr(mod, "SPORTS", ()):
            report[b] = {"error": "adapter does not cover lol"}
            continue
        try:
            got = mod.fetch(SPORT) or []
        except Exception as exc:  # noqa: BLE001
            report[b] = {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
            continue
        kept = 0
        for o in got:
            d = o.as_dict() if hasattr(o, "as_dict") else dict(o)
            if d.get("sport") == SPORT and d.get("market") in MARKETS and d.get("line") is not None:
                offers.append(d)
                kept += 1
        report[b] = {"offers": len(got), "lol_kept": kept}
    return offers, report


# ── the name join ────────────────────────────────────────────────────────────
def build_index(players: list, games_by_player: dict = None, team_by_player: dict = None) -> dict:
    """{exact: {key: [player]}, loose: {key: [player]}} from store.players()
    (id = page, name = newest handle). With `games_by_player` only pages that
    played are kept, each carrying its game count and newest team."""
    exact, loose = {}, {}
    for p in players or []:
        pid = p.get("id")
        if not pid:
            continue
        if games_by_player is not None and not games_by_player.get(pid):
            continue
        ent = {"id": pid, "name": p.get("name") or page_handle(pid),
               "team": (team_by_player or {}).get(pid) or p.get("team"),
               "games": (games_by_player or {}).get(pid, p.get("games") or 0), "role": p.get("role")}
        keys = {_key(ent["name"]), _key(page_handle(pid))}
        for k in keys:
            if not k:
                continue
            exact.setdefault(k, [])
            if all(e["id"] != pid for e in exact[k]):
                exact[k].append(ent)
            lk = _loose(k)
            loose.setdefault(lk, [])
            if all(e["id"] != pid for e in loose[lk]):
                loose[lk].append(ent)
    return {"exact": exact, "loose": loose}


def team_norm(name: str) -> str:
    words = [w for w in _key(name or "").split() if w not in _TEAM_FILLER]
    return _loose(" ".join(words))


def team_match(book_team: str, team_name: str, teams: dict) -> bool:
    """Does a book's team string name this Leaguepedia team (by name or
    short code)?"""
    want = team_norm(book_team)
    if not want or not team_name:
        return False
    t = (teams or {}).get(team_name) or {}
    for cand in (team_name, t.get("short"), t.get("overview_page")):
        c = team_norm(cand or "")
        if c and (c == want or (len(want) >= 3 and len(c) >= 3 and (c.startswith(want) or want.startswith(c)))):
            return True
    return False


def resolve(name: str, team: str = None, index: dict = None, teams: dict = None) -> dict:
    """The Leaguepedia player for a book name, or None (never a guess)."""
    if not name or "+" in str(name):                      # PrizePicks combos are not one player
        return None
    k = _key(name)
    if not k:
        return None
    k = ALIASES.get(k, k)
    idx = index or {"exact": {}, "loose": {}}
    for table, key in (("exact", k), ("loose", _loose(k))):
        cands = idx.get(table, {}).get(key) or []
        if len(cands) == 1:
            return cands[0]
        if len(cands) > 1:
            if team:
                by_team = [c for c in cands if team_match(team, c.get("team"), teams)]
                if len(by_team) == 1:
                    return by_team[0]
                if by_team:
                    cands = by_team
            ranked = sorted(cands, key=lambda c: -(c.get("games") or 0))
            if (ranked[0].get("games") or 0) >= 2 * max(1, ranked[1].get("games") or 0):
                return ranked[0]
            return None
    return None


def team_for(book_team: str, teams: dict, active: set = None):
    """The Leaguepedia team name for a book's team string, or None when
    unknown or ambiguous. `active` (teams with recent games) breaks ties
    between a current team and an old one of the same name."""
    if not book_team:
        return None
    hits = [n for n in (teams or {}) if team_match(book_team, n, teams)]
    if len(hits) > 1 and active:
        hits = [h for h in hits if h in active] or hits
    if len(hits) > 1:
        want = team_norm(book_team)
        exact = [h for h in hits if team_norm(h) == want or team_norm((teams[h] or {}).get("short") or "") == want]
        hits = exact if len(exact) == 1 else hits
    return hits[0] if len(hits) == 1 else None
