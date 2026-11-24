"""
Valorant lines from the books layer, joined to bo3 players. Read-only.

NOTHING HERE FETCHES A BOOK ITSELF: PrizePicks, Underdog and Sleeper are read
through their src/books/ adapters (sport key "val"), inside an error boundary
per book (rule 2). The model's markets are the books layer's keys:

    kills_m1   Kills Map 1          kills_m12  Kills Maps 1-2

(Underdog posts "Kills on Maps 1+2" for Valorant — 74 lines on 11/24 — and
nothing else; PrizePicks' "MAPS 1-2 Headshots" is not modelled: bo3's
head_shots field counts head HITS, and the book's headshot definition could
not be confirmed to be the same quantity.)

THE NAME JOIN mirrors esports/cs2/lines.py: schema.player_key, then the
leet-folded loose key (src.books.schema.group_key's fold), then the team
decides an ambiguity; still ambiguous -> the one candidate with a map in the
last ACTIVE_DAYS; still ambiguous -> no match. A wrong join prices one player
on another's history, so an unresolved name is left unpriced, never guessed.
bo3's in-game name ("505 JAVIIERH") adds its handle as a key when it differs
from the bo3 nickname.
"""
from __future__ import annotations

import datetime as _dt
import importlib
import logging
import re

log = logging.getLogger("baseline.esports.val.lines")

SPORT = "val"
MARKETS = ("kills_m1", "kills_m12")
BOOKS = ("prizepicks", "underdog", "sleeper")
ACTIVE_DAYS = 90

# book handle key -> bo3 nickname key (schema.player_key form). Add a pair only
# after seeing a real miss in the join report.
ALIASES: dict = {}

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "$": "s", "@": "a"})
_SLUG_SUFFIX = re.compile(r"-\d+$")


def _key(name: str) -> str:
    from src.books.schema import player_key
    return player_key(name)


def _loose(key: str) -> str:
    return (key or "").translate(_LEET).replace(" ", "")


def fetch_lines(books=BOOKS) -> tuple:
    """(offers as dicts, per-book report). Valorant model markets only."""
    offers, report = [], {}
    for b in books:
        try:
            mod = importlib.import_module(f"src.books.{b}")
        except Exception as exc:  # noqa: BLE001
            report[b] = {"error": f"no adapter: {type(exc).__name__}"}
            continue
        if SPORT not in getattr(mod, "SPORTS", ()):
            report[b] = {"error": "adapter does not cover val"}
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
        report[b] = {"offers": len(got), "val_kept": kept}
    return offers, report


def _handle(game_name: str) -> str:
    """'505 JAVIIERH' -> 'JAVIIERH' (the in-game name's last word)."""
    parts = str(game_name or "").split()
    return parts[-1] if parts else ""


def build_index(players: list, last_seen: dict = None) -> dict:
    """{exact, loose, last_seen} from store.players(); `last_seen` = {player
    id: ISO date of his newest stored map}."""
    exact, loose = {}, {}
    for p in players or []:
        keys = set()
        if p.get("nickname"):
            keys.add(_key(p["nickname"]))
        if p.get("slug"):
            keys.add(_key(_SLUG_SUFFIX.sub("", p["slug"]).replace("-", " ")))
        h = _handle(p.get("game_name"))
        if h:
            keys.add(_key(h))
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
    return {"exact": exact, "loose": loose, "last_seen": dict(last_seen or {})}


_TEAM_FILLER = {"team", "esports", "esport", "gaming", "club", "gg", "the", "val", "valorant", "vlr"}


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
        if c and (c == want or (len(c) >= 3 and len(want) >= 3 and (c.startswith(want) or want.startswith(c)))):
            return True
    return False


def is_combo(name: str) -> bool:
    return "+" in str(name or "")


def _active(cands: list, last_seen: dict, now_iso: str = None) -> list:
    if not last_seen:
        return []
    now = _dt.datetime.fromisoformat(now_iso.replace("Z", "+00:00")) if now_iso else _dt.datetime.now(_dt.timezone.utc)
    lo = (now - _dt.timedelta(days=ACTIVE_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    return [c for c in cands if (last_seen.get(c.get("id")) or "") >= lo]


def resolve(name: str, team: str = None, index: dict = None, teams: dict = None, now_iso: str = None) -> dict:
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
            act = _active(by_team or cands, idx.get("last_seen"), now_iso)
            if len(act) == 1:
                return act[0]
            return None                               # ambiguous: left unpriced
    return None


def team_id_for(team_name: str, teams: dict, active: set = None):
    """bo3 team id for a book's team string, or None when unknown/ambiguous
    (an exact normalised name beats a prefix; an active team beats a dead one)."""
    if not team_name:
        return None
    want = _team_norm(team_name)
    hits = [tid for tid in (teams or {}) if _team_match(team_name, tid, teams)]
    if len(hits) > 1:
        exact = [tid for tid in hits if _team_norm((teams[tid] or {}).get("name") or "") == want]
        hits = exact or hits
    if len(hits) > 1 and active:
        hits = [t for t in hits if t in active] or hits
    return hits[0] if len(hits) == 1 else None


def join(offers: list, index: dict, teams: dict = None) -> dict:
    matched, unmatched, combos = [], [], []
    for o in offers:
        if is_combo(o.get("player")):
            combos.append(o.get("player"))
            continue
        p = resolve(o.get("player"), o.get("team"), index, teams)
        if p:
            matched.append({**o, "bo3_player_id": p.get("id"), "bo3_nickname": p.get("nickname"),
                            "bo3_team_id": p.get("team_id")})
        else:
            unmatched.append(o.get("player"))
    return {"matched": matched, "unmatched": sorted(set(n for n in unmatched if n)),
            "combos": sorted(set(n for n in combos if n))}
