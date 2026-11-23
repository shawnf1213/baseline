"""
CS2 lines from the books layer, joined to bo3 players. Read-only.

NOTHING HERE FETCHES A BOOK ITSELF. PrizePicks, Underdog and Sleeper are read
through their src/books/ adapters (one shared fetch per book — PrizePicks'
board is the same payload tennis/NBA/NFL already read, core/prizepicks.py).
The adapters return `Offer`s (src/books/schema.py); this module keeps the
CS2 markets:

    kills_m1   Kills Map 1          hs_m1    Headshots Map 1
    kills_m12  Kills Maps 1-2       hs_m12   Headshots Maps 1-2

The adapters are imported lazily, per book, inside an error boundary: a
missing or failing adapter costs that book's lines and nothing else (rule 2).

THE NAME JOIN. Book names are handles ("ZywOo", "m0NESY"); bo3 nicknames are
the same handles. Matching goes:
    1. schema.player_key(name), through ALIASES        exact key
    2. the same key with leetspeak folded (0->o, 1->i…) loose key
    3. ambiguity -> the team decides (book team vs bo3 team name/acronym);
       still ambiguous -> no match. A wrong join prices one player on
       another's history, so an unresolved name is left unpriced, never
       guessed.
    4. optionally (`live=True`) bo3's own player lookup by slug / exact
       nickname (client.find_player), for players not in the store yet.
"""
from __future__ import annotations

import importlib
import logging
import re

log = logging.getLogger("baseline.esports.cs2.lines")

SPORT = "cs2"
MARKETS = ("kills_m1", "kills_m12", "hs_m1", "hs_m12")
BOOKS = ("prizepicks", "underdog", "sleeper")

# book handle key -> bo3 nickname key, both in schema.player_key form. Seeded
# small on purpose; add a pair only after seeing a real miss in the join report.
ALIASES = {
    "zywoo": "zywoo",
}

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "$": "s", "@": "a"})
_SLUG_SUFFIX = re.compile(r"-\d+$")


def _key(name: str) -> str:
    from src.books.schema import player_key
    return player_key(name)


def _loose(key: str) -> str:
    return (key or "").translate(_LEET).replace(" ", "")


# ── lines ────────────────────────────────────────────────────────────────────
def fetch_lines(books=BOOKS) -> tuple:
    """(offers as dicts, per-book report). CS2 markets only. Never raises."""
    offers, report = [], {}
    for b in books:
        try:
            mod = importlib.import_module(f"src.books.{b}")
        except Exception as exc:  # noqa: BLE001 — adapter not landed / broken
            report[b] = {"error": f"no adapter: {type(exc).__name__}"}
            continue
        if SPORT not in getattr(mod, "SPORTS", ()):
            report[b] = {"error": "adapter does not cover cs2"}
            continue
        try:
            got = mod.fetch(SPORT) or []
        except Exception as exc:  # noqa: BLE001 — Blocked / Unavailable / bug
            report[b] = {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
            continue
        kept = 0
        for o in got:
            d = o.as_dict() if hasattr(o, "as_dict") else dict(o)
            if d.get("sport") == SPORT and d.get("market") in MARKETS and d.get("line") is not None:
                offers.append(d)
                kept += 1
        report[b] = {"offers": len(got), "cs2_kept": kept}
    return offers, report


# ── the name join ────────────────────────────────────────────────────────────
def build_index(players: list) -> dict:
    """{exact: {key: [player]}, loose: {key: [player]}} from store.players()
    (or any list of {id, nickname, slug, team_id})."""
    exact, loose = {}, {}
    for p in players or []:
        if p.get("is_coach"):
            continue
        keys = set()
        if p.get("nickname"):
            keys.add(_key(p["nickname"]))
        if p.get("slug"):
            keys.add(_key(_SLUG_SUFFIX.sub("", p["slug"]).replace("-", " ")))
        for k in keys:
            if not k:
                continue
            exact.setdefault(k, [])
            if p not in exact[k]:
                exact[k].append(p)
            lk = _loose(k)
            loose.setdefault(lk, [])
            if p not in loose[lk]:
                loose[lk].append(p)
    return {"exact": exact, "loose": loose}


# filler words books and bo3 add or drop around the same team ("Team Vitality"
# vs "Vitality", "Inner Circle Esports" vs "Inner Circle", bo3 slugs "-cs-go")
_TEAM_FILLER = {"team", "esports", "esport", "gaming", "club", "gg", "cs", "go", "csgo", "cs2", "the"}


def _team_norm(name: str) -> str:
    words = [w for w in _key(name or "").split() if w not in _TEAM_FILLER]
    return _loose(" ".join(words))


def _team_match(team_name: str, team_id, teams: dict) -> bool:
    if not team_name or team_id is None:
        return False
    t = (teams or {}).get(team_id) or {}
    want = _team_norm(team_name)
    if not want:
        return False
    for cand in (t.get("name"), t.get("acronym"), (t.get("slug") or "").replace("-", " ")):
        c = _team_norm(cand or "")
        if c and (c == want or c.startswith(want) or want.startswith(c)):
            return True
    return False


def is_combo(name: str) -> bool:
    """PrizePicks two-player combos ("stavn + adamb") are not one player's
    history; they are never joined or priced by the single-player model."""
    return "+" in str(name or "")


def resolve(name: str, team: str = None, index: dict = None, teams: dict = None,
            live: bool = False) -> dict:
    """The bo3 player for a book name, or None (never a guess)."""
    if is_combo(name):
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
            by_team = [c for c in cands if _team_match(team, c.get("team_id"), teams)]
            if len(by_team) == 1:
                return by_team[0]
            return None                       # ambiguous: leave it unpriced
    if live:
        from . import client
        p = client.find_player(name)
        if p and not p.get("is_coach"):
            return p
    return None


def team_id_for(team_name: str, teams: dict):
    """bo3 team id for a book's team string, or None when unknown/ambiguous."""
    if not team_name:
        return None
    hits = [tid for tid in (teams or {}) if _team_match(team_name, tid, teams)]
    return hits[0] if len(hits) == 1 else None


def join(offers: list, index: dict, teams: dict = None, live: bool = False) -> dict:
    """Attach bo3 player ids to offers; report what did not join."""
    matched, unmatched, combos = [], [], []
    for o in offers:
        if is_combo(o.get("player")):
            combos.append(o.get("player"))
            continue
        p = resolve(o.get("player"), o.get("team"), index, teams, live=live)
        if p:
            matched.append({**o, "bo3_player_id": p.get("id"), "bo3_nickname": p.get("nickname"),
                            "bo3_team_id": p.get("team_id")})
        else:
            unmatched.append(o.get("player"))
    return {"matched": matched, "unmatched": sorted(set(n for n in unmatched if n)),
            "combos": sorted(set(n for n in combos if n))}
