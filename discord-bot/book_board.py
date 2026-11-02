"""FanDuel tennis plays: which sides post, and how a play reads (FREEZE_LOG 81).

Operator, 2026-11-02: "i want to start posting moneylines too, since fanduel
can be fetched can we limit it to tennis covering to win a set and spreads".

THE BAR (operator's choice the same day): EV of +5% or better at FanDuel's own
price, after its margin, and only prices from -250 to +250. Among the three
markets the backend prices — Moneyline, To Win A Set (the Yes side) and the
match Game Spread — a match posts at most ONE side, its best by EV; the post
carries the strongest FANDUEL_MAX_PLAYS of those, strongest first. A match the
moneyline does not anchor (no market win probability) or that cannot be graded
(no Sofascore event) never posts.
"""
from __future__ import annotations

import os
import time

BAR_EV = float(os.getenv("FANDUEL_MIN_EV", "0.05") or "0.05")
AM_LO = int(os.getenv("FANDUEL_MIN_AMERICAN", "-250") or "-250")
AM_HI = int(os.getenv("FANDUEL_MAX_AMERICAN", "250") or "250")
MAX_PLAYS = int(os.getenv("FANDUEL_MAX_PLAYS", "3") or "3")
ALL_MARKETS = ("Moneyline", "To Win A Set", "Game Spread")
# Which of the three may POST (comma list); the backend prices and logs all
# three either way, so a market held back here is still graded in shadow.
MARKETS = tuple(m for m in ALL_MARKETS if m in {
    x.strip() for x in os.getenv("FANDUEL_MARKETS", ",".join(ALL_MARKETS)).split(",")})


def qualifies(s: dict) -> bool:
    am = s.get("american")
    return (s.get("market") in MARKETS and isinstance(am, (int, float)) and AM_LO <= am <= AM_HI
            and isinstance(s.get("ev"), (int, float)) and s["ev"] >= BAR_EV)


def candidates(rows: list, now: float = None) -> list:
    """The best qualifying side of every priced match, strongest first."""
    now = time.time() if now is None else now
    out, seen = [], set()
    for r in rows or []:
        bm = (r.get("data") or {}).get("book_markets") or {}
        if not bm.get("found") or not bm.get("anchored") or not bm.get("gradeable"):
            continue
        start = bm.get("start_ts") or r.get("start_timestamp")
        if isinstance(start, (int, float)) and start and start <= now:
            continue
        if bm.get("event_id") in seen:
            continue
        best = None
        for s in bm.get("sides") or []:
            if qualifies(s) and (best is None or s["ev"] > best["ev"]):
                best = s
        if best is None:
            continue
        seen.add(bm.get("event_id"))
        other = r.get("opponent") if best.get("side") == "player" else r.get("player")
        out.append(dict(best, event_id=bm.get("event_id"), start_ts=start,
                        opponent_name=other, tournament=r.get("tournament"),
                        tour=r.get("tour"), win_prob=bm.get("win_prob"),
                        fd_event_name=bm.get("fd_event_name"),
                        model_version=bm.get("model_version")))
    out.sort(key=lambda p: -p["ev"])
    return out


def select(rows: list, now: float = None) -> list:
    return candidates(rows, now)[:MAX_PLAYS]


def _am(v) -> str:
    try:
        v = int(v)
    except (TypeError, ValueError):
        return "?"
    return f"+{v}" if v > 0 else str(v)


def play_text(p: dict) -> str:
    """'-2.5 GAMES' / 'MONEYLINE' / 'TO WIN A SET'."""
    if p.get("market") == "Game Spread":
        h = p.get("handicap")
        return f"{h:+g} GAMES" if isinstance(h, (int, float)) else "GAME SPREAD"
    return (p.get("market") or "").upper()


def leg(p: dict) -> str:
    """One play, one line: the player, the bet, FanDuel's price, our chance."""
    pr = p.get("p")
    tail = f" · {pr * 100:.0f}%" if isinstance(pr, (int, float)) else ""
    ev = p.get("ev")
    tail += f" · EV {ev * 100:+.0f}%" if isinstance(ev, (int, float)) else ""
    return f"💵 **{p.get('side_name')}** — {play_text(p)} ({_am(p.get('american'))}){tail}"


def mark_payload(plays: list) -> list:
    """What the backend's /mark needs to find each row and freeze its price."""
    return [{k: p.get(k) for k in ("event_id", "market", "side_id", "decimal", "american",
                                   "p", "ev", "handicap")} for p in plays]
