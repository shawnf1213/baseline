"""FanDuel's line and prices beside our own projections (operator 2026-11-03:
"the fanduel odds for where props can be fetched need to be shown to end
users as well"; 2026-11-04: "deploy this to the website and discord as well
when using projections").

DISPLAY ONLY. Nothing here feeds a projection, a confidence, a pick or a slip:
it reads the backend's /api/fanduel/props rows (backend src/fanduel_props.py)
and says, for one of our lines, what FanDuel offers.

The row chosen for one of our lines — the same rule as the website
(frontend/src/mobile/fanduel.js) and the Matchups (matchups._fd_pick):
  * FanDuel's MAIN line when it has one, its own number even when ours
    differs (an alt rung at our number is not "FanDuel's line");
  * no main line (tennis aces, a bench player FanDuel only ladders): the rung
    nearest our line, and only within RUNG_MAX of it. Ties go to a two-sided
    rung, then to the one nearest even money;
  * a player with two games: the one against the given opponent, else the
    nearest start, else the earliest.
Names match without accents, periods or Jr./Sr./II-IV, and fall back to the
first initial + surname only when exactly one FanDuel player fits.
"""
import re
import unicodedata
from typing import Optional

RUNG_MAX = 1.0
SPORTS = ("nba", "nfl", "tennis")

# Our prop names as callers spell them -> FanDuel feed keys. Squashed (lower
# case, no spaces) — the same table as backend fanduel_props._PROP_ALIASES.
_ALIASES = {
    "nba": {
        "pts": "pts", "points": "pts",
        "reb": "reb", "rebounds": "reb", "rebs": "reb",
        "ast": "ast", "assists": "ast", "asts": "ast",
        "fg3m": "fg3m", "3-ptmade": "fg3m", "3-pointersmade": "fg3m", "3ptmade": "fg3m",
        "threepointersmade": "fg3m", "madethrees": "fg3m", "threes": "fg3m",
        "pra": "pra", "pts+rebs+asts": "pra", "pts+reb+ast": "pra",
        "points+rebounds+assists": "pra",
        "pr": "pr", "pts+rebs": "pr", "pts+reb": "pr", "points+rebounds": "pr",
        "pa": "pa", "pts+asts": "pa", "pts+ast": "pa", "points+assists": "pa",
        "ra": "ra", "rebs+asts": "ra", "reb+ast": "ra", "rebounds+assists": "ra",
    },
    "nfl": {
        "receptions": "receptions",
        "receiving_yards": "receiving_yards", "receivingyards": "receiving_yards",
        "recyds": "receiving_yards",
        "rush_yards": "rush_yards", "rushyards": "rush_yards", "rushingyards": "rush_yards",
        "pass_yards": "pass_yards", "passyards": "pass_yards", "passingyards": "pass_yards",
    },
    "tennis": {
        "totalgames": "Total Games", "gamesplayed": "Total Games",
        "aces": "Aces",
        "doublefaults": "Double Faults", "doublefault": "Double Faults",
    },
}


def canon_prop(sport: str, prop) -> Optional[str]:
    return _ALIASES.get((sport or "").lower(), {}).get(re.sub(r"\s+", "", str(prop or "").lower()))


def norm_name(s) -> str:
    t = unicodedata.normalize("NFD", str(s or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower().replace(".", "")
    t = re.sub(r"\b(jr|sr|ii|iii|iv)\b", "", t)
    return " ".join(t.split())


def _loose(name: str) -> Optional[str]:
    toks = norm_name(name).split()
    return f"{toks[0][0]}~{toks[-1]}" if len(toks) >= 2 else None


def index(sport: str, rows) -> dict:
    """{"sport", "exact": {(name, prop): [rows]}, "loose": {(initial~surname,
    prop): exact key, or None when two FanDuel players share it}}."""
    exact, loose = {}, {}
    for f in rows or []:
        if (not isinstance(f, dict) or not isinstance(f.get("line"), (int, float))
                or not f.get("player") or not f.get("prop")):
            continue
        k = (norm_name(f["player"]), f["prop"])
        exact.setdefault(k, []).append(f)
        lk = _loose(f["player"])
        if lk:
            lk = (lk, f["prop"])
            loose[lk] = k if loose.get(lk, k) == k else None
    return {"sport": (sport or "").lower(), "exact": exact, "loose": loose}


def _p_over(f: dict) -> float:
    if f.get("over_decimal"):
        return 1.0 / float(f["over_decimal"])
    if f.get("under_decimal"):
        return 1.0 - 1.0 / float(f["under_decimal"])
    return 0.5


def pick(idx: Optional[dict], player: str, prop, line=None, opponent=None,
         start_ts=None) -> Optional[dict]:
    """{line, over, under, one_sided} — FanDuel for one of our lines — or None."""
    try:
        if not idx or not player:
            return None
        p = canon_prop(idx.get("sport"), prop)
        if not p:
            return None
        rows = idx["exact"].get((norm_name(player), p))
        if not rows:
            lk = _loose(player)
            k = idx["loose"].get((lk, p)) if lk else None
            rows = idx["exact"].get(k) if k else None
        if not rows:
            return None
        if opponent:
            o, up = norm_name(opponent), str(opponent).strip().upper()
            mine = [f for f in rows if f.get("opponent") and (
                norm_name(f["opponent"]) == o or str(f["opponent"]).upper() == up)]
            rows = mine or rows
        events = {}
        for f in rows:
            events.setdefault(f.get("event_id"), f.get("start_ts") or 0)
        if len(events) > 1:
            if isinstance(start_ts, (int, float)):
                t = start_ts / 1000.0 if start_ts > 1e11 else float(start_ts)
                ev = min(events, key=lambda e: abs(events[e] - t))
            else:
                ev = min(events, key=lambda e: events[e])
            rows = [f for f in rows if f.get("event_id") == ev]
        has = isinstance(line, (int, float)) and not isinstance(line, bool)
        dist = (lambda f: abs(f["line"] - float(line))) if has else (lambda f: 0.0)
        pool = [f for f in rows if f.get("market") == "main"]
        if not pool:
            if not has:
                return None
            pool = [f for f in rows if dist(f) <= RUNG_MAX + 1e-9]
            if not pool:
                return None
        best = min(pool, key=lambda f: (dist(f), bool(f.get("one_sided")), abs(_p_over(f) - 0.5)))
        return {"line": best["line"], "over": best.get("over_american"),
                "under": None if best.get("one_sided") else best.get("under_american"),
                "one_sided": bool(best.get("one_sided"))}
    except Exception:  # noqa: BLE001 — display data: never cost the reply
        return None


def _am(v) -> str:
    return f"{int(v):+d}" if isinstance(v, (int, float)) else "—"


def text(fd: Optional[dict], side=None, bold_line: bool = True) -> str:
    """'**24.5** · O **-104** / U -128' — the price on our side in bold.
    bold_line=False (the lists and slips, under a bold play) leaves the
    number plain."""
    if not fd:
        return ""
    s = str(side or "").upper()
    o = f"**{_am(fd.get('over'))}**" if s == "OVER" else _am(fd.get("over"))
    out = (f"**{fd['line']:g}**" if bold_line else f"{fd['line']:g}") + f" · O {o}"
    if not fd.get("one_sided"):
        u = f"**{_am(fd.get('under'))}**" if s == "UNDER" else _am(fd.get("under"))
        out += f" / U {u}"
    return out
