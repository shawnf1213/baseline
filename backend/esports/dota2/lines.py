"""
Dota 2 lines from the books layer, joined to OpenDota players. Read-only.

NOTHING HERE FETCHES A BOOK ITSELF. PrizePicks ("Dota2", league 174),
Underdog ("DOTA") and Sleeper ("dota") are read through their src/books/
adapters inside an error boundary (rule 2). The adapters return `Offer`s
(src/books/schema.py); this module keeps the modelled markets:

    kills_m12    Kills Maps 1-2         kills_m3     Kills Map 3
    assists_m12  Assists Maps 1-2       deaths_m12   Deaths Maps 1-2

THE NAME JOIN. Book names are pro handles ("Yatoro", "Satanic"); OpenDota's
notable_players carries the same handles — but also dozens of copycat
accounts ("Yatoro" x5 on 11/24, four of them nobody). So the index holds only
accounts with games in the store (a real pro plays pro games), and:
    1. schema.player_key(name), through ALIASES        exact key
    2. the same key with leetspeak folded (0->o, 1->i…) loose key
    3. ambiguity -> the team decides (book team vs the account's newest
       stored team, by name or tag); still ambiguous -> the account with the
       most stored games when it has at least twice the next one's; else no
       match. A wrong join prices one player on another's history, so an
       unresolved name is left unpriced, never guessed.
"""
from __future__ import annotations

import importlib
import logging

log = logging.getLogger("baseline.esports.dota2.lines")

SPORT = "dota2"
MARKETS = ("kills_m12", "kills_m3", "assists_m12", "deaths_m12")
BOOKS = ("prizepicks", "underdog", "sleeper")

# book handle key -> OpenDota name key (schema.player_key form); add a pair
# only after seeing a real miss in a join report.
ALIASES: dict = {}

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "$": "s", "@": "a"})
_TEAM_FILLER = {"team", "esports", "esport", "gaming", "club", "gg", "the", "dota", "dota2", "e", "sports"}


def _key(name: str) -> str:
    from src.books.schema import player_key
    return player_key(name)


def _loose(key: str) -> str:
    return (key or "").translate(_LEET).replace(" ", "")


# ── lines ────────────────────────────────────────────────────────────────────
def fetch_lines(books=BOOKS) -> tuple:
    """(offers as dicts, per-book report). Dota 2 markets only. Never raises."""
    offers, report = [], {}
    for b in books:
        try:
            mod = importlib.import_module(f"src.books.{b}")
        except Exception as exc:  # noqa: BLE001
            report[b] = {"error": f"no adapter: {type(exc).__name__}"}
            continue
        if SPORT not in getattr(mod, "SPORTS", ()):
            report[b] = {"error": "adapter does not cover dota2"}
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
        report[b] = {"offers": len(got), "dota2_kept": kept}
    return offers, report


# ── the name join ────────────────────────────────────────────────────────────
def build_index(players: list, games_by_account: dict = None, team_by_account: dict = None) -> dict:
    """{exact: {key: [player]}, loose: {key: [player]}} from store.players().
    With `games_by_account` ({account_id: stored games}) only accounts that
    played are kept, and each carries its game count and newest team."""
    exact, loose = {}, {}
    for p in players or []:
        pid = p.get("id")
        if not pid or not p.get("name"):
            continue
        if games_by_account is not None and not games_by_account.get(pid):
            continue
        ent = {"id": pid, "name": p.get("name"),
               "team_id": (team_by_account or {}).get(pid) or p.get("team_id"),
               "team_name": p.get("team_name"), "team_tag": p.get("team_tag"),
               "games": (games_by_account or {}).get(pid, 0), "is_pro": p.get("is_pro")}
        k = _key(p["name"])
        if not k:
            continue
        exact.setdefault(k, []).append(ent)
        loose.setdefault(_loose(k), []).append(ent)
    return {"exact": exact, "loose": loose}


def team_norm(name: str) -> str:
    words = [w for w in _key(name or "").split() if w not in _TEAM_FILLER]
    return _loose(" ".join(words))


def team_match(team_name: str, team_id, teams: dict, player: dict = None) -> bool:
    """Does a book's team string name this team (by name or tag)?"""
    want = team_norm(team_name)
    if not want:
        return False
    cands = []
    t = (teams or {}).get(team_id) or {}
    cands += [t.get("name"), t.get("tag")]
    if player:
        cands += [player.get("team_name"), player.get("team_tag")]
    for cand in cands:
        c = team_norm(cand or "")
        if c and (c == want or (len(want) >= 3 and (c.startswith(want) or want.startswith(c)))):
            return True
    return False


def resolve(name: str, team: str = None, index: dict = None, teams: dict = None) -> dict:
    """The OpenDota player for a book name, or None (never a guess)."""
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
                by_team = [c for c in cands if team_match(team, c.get("team_id"), teams, c)]
                if len(by_team) == 1:
                    return by_team[0]
                if by_team:
                    cands = by_team
            ranked = sorted(cands, key=lambda c: -(c.get("games") or 0))
            if (ranked[0].get("games") or 0) >= 2 * max(1, ranked[1].get("games") or 0):
                return ranked[0]
            return None
    return None


def team_id_for(team_name: str, teams: dict, active: set = None):
    """OpenDota team id for a book's team string, or None when unknown or
    ambiguous. `active` (team ids with recent games) breaks ties between a
    current team and an old one of the same name."""
    if not team_name:
        return None
    hits = [tid for tid in (teams or {}) if team_match(team_name, tid, teams)]
    if len(hits) > 1 and active:
        hits = [h for h in hits if h in active] or hits
    if len(hits) > 1:
        exact = [h for h in hits if team_norm((teams[h] or {}).get("name") or "") == team_norm(team_name)
                 or team_norm((teams[h] or {}).get("tag") or "") == team_norm(team_name)]
        hits = exact if len(exact) == 1 else hits
    return hits[0] if len(hits) == 1 else None
