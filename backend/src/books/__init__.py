"""
The books layer (docs/revamp/PLAN.md, FREEZE_LOG 104): every reachable book's
player-prop lines and prices in one shape.

Each adapter module defines:

    NAME   = "draftkings"           # registry key, also Offer.book
    LABEL  = "DraftKings"           # display name
    KIND   = "sportsbook" | "dfs" | "exchange"
    SPORTS = ("nba", "nfl", ...)    # sports it can fetch
    def fetch(sport: str) -> list[Offer]   # may raise http.Blocked / http.Unavailable

and nothing else is required. The aggregator calls every adapter in its own
error boundary (NORTH_STAR rule 2): one book's exception is logged and counted
and can never reach another book or another sport.

Dark: nothing here runs unless `BOOKS_POLL` is on or a member route is called.
"""
from __future__ import annotations

import importlib

# registry key -> module path. Order is display order (sharp books first).
ADAPTERS = {
    "pinnacle": "src.books.pinnacle",
    "draftkings": "src.books.draftkings",
    "fanduel": "src.books.fanduel",
    "betrivers": "src.books.betrivers",
    "bovada": "src.books.bovada",
    "kalshi": "src.books.kalshi",
    "prizepicks": "src.books.prizepicks",
    "underdog": "src.books.underdog",
    "sleeper": "src.books.sleeper",
}

# books whose two-way prices set the no-vig fair line, in order of trust
SHARP = ("pinnacle", "draftkings", "fanduel", "betrivers")

# What each book is. Arbitrage and middles use SPORTSBOOKS only: a pick'em
# leg cannot be bet on its own, and an exchange's ask is thin and pays a fee —
# on 11/23 nearly every "arb" the full set found paired one of those.
KINDS = {"pinnacle": "sportsbook", "draftkings": "sportsbook", "fanduel": "sportsbook",
         "betrivers": "sportsbook", "bovada": "sportsbook", "kalshi": "exchange",
         "prizepicks": "dfs", "underdog": "dfs", "sleeper": "dfs"}
SPORTSBOOKS = tuple(b for b, k in KINDS.items() if k == "sportsbook")


def adapter(name: str):
    """The adapter module, or None when it is missing or fails to import."""
    path = ADAPTERS.get(name)
    if not path:
        return None
    try:
        return importlib.import_module(path)
    except Exception:  # noqa: BLE001
        return None


def available(sport: str = None) -> list:
    """[(name, module)] for every adapter that imports (and covers `sport`)."""
    out = []
    for name in ADAPTERS:
        mod = adapter(name)
        if mod is None:
            continue
        if sport and sport not in getattr(mod, "SPORTS", ()):
            continue
        out.append((name, mod))
    return out
