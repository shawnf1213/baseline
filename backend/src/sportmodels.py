"""
The new sports' projection models, in one place (FREEZE_LOG 107).

Operator 2026-11-24: "projection logic used in tennis nfl and nba need to be
used for every sport present catered to the given sport or esport" — and
"they should be shown to members as backtests pass".

Every model package exposes the interface in docs/models/INTERFACE.md
(`project`, `price_board`, `search`, `player_log`, `MARKETS`, `MODEL_VERSION`).
This module is the only thing the Board (src/books/feed.py) and the
Projections routes (main.py /api/models/*) call, so a sport goes live in ONE
place and a failure in one sport's package can never reach another (NORTH_STAR
rule 2: every call is in its own error boundary and degrades to "no
projection", never to an error).

LIVE, PER SPORT AND PER MARKET. A sport is shown only when its model passed
its backtest and shipped (the FREEZE_LOG entry names it):
  - `LIVE_DEFAULT[sport] = True` is the shipped state, a code change made with
    the release; `<SPORT>_MODEL_LIVE=0/1` overrides it per environment (the
    rollback switch, set with --skip-deploys);
  - only the markets in the package's `LIVE_MARKETS` are shown — a market that
    failed its backtest stays off while its sport's other markets ship.
Tennis, NBA and NFL are NOT here: they have their own pipelines.
"""
from __future__ import annotations

import importlib
import logging
import os
import time

log = logging.getLogger("baseline.sportmodels")

# sport (the books layer's key) -> the package that models it
REGISTRY = {
    "cs2":   {"module": "esports.cs2.service", "env": "CS2_MODEL_LIVE", "label": "CS2"},
    "nhl":   {"module": "nhl.model", "env": "NHL_MODEL_LIVE", "label": "NHL"},
    "cbb":   {"module": "ncaab.model", "env": "NCAAB_MODEL_LIVE", "label": "NCAAB"},
    "cfb":   {"module": "ncaaf.model", "env": "NCAAF_MODEL_LIVE", "label": "NCAAF"},
    "dota2": {"module": "esports.dota2.model", "env": "DOTA2_MODEL_LIVE", "label": "Dota 2"},
    "val":   {"module": "esports.val.model", "env": "VAL_MODEL_LIVE", "label": "Valorant"},
    "lol":   {"module": "esports.lol.model", "env": "LOL_MODEL_LIVE", "label": "LoL"},
}

# The shipped state. A sport is added here, with its FREEZE_LOG entry, the day
# its backtest passes. Nothing is live by default.
#   cs2  FREEZE_LOG 108 (11/24): cs2-2026.11.24-v1, Kills Map 1 + Headshots Map 1
#   nhl  FREEZE_LOG 109 (11/24): nhl-2026.11.24-v1, Shots / Blocked Shots / Hits / Saves
LIVE_DEFAULT: dict = {"cs2": True, "nhl": True}

_mods: dict = {}
_fail: dict = {}          # sport -> (time, error) when the import failed; retried after 10 min


def _flag(name: str):
    v = os.getenv(name)
    if v is None or not str(v).strip():
        return None
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def live(sport: str) -> bool:
    reg = REGISTRY.get(sport)
    if not reg:
        return False
    env = _flag(reg["env"])
    return bool(LIVE_DEFAULT.get(sport, False)) if env is None else env


def ready(sport: str) -> bool:
    """The package's own readiness (its store holds recent games). A package
    without a ready() is always ready. Not ready = shown nowhere, never stale
    numbers (FREEZE_LOG 109)."""
    mod = module(sport)
    if mod is None:
        return False
    fn = getattr(mod, "ready", None)
    if not callable(fn):
        return True
    try:
        return bool(fn())
    except Exception:  # noqa: BLE001
        return False


def shown(sport: str) -> bool:
    return live(sport) and ready(sport)


def module(sport: str):
    """The sport's model module, or None when it is missing or fails to import."""
    reg = REGISTRY.get(sport)
    if not reg:
        return None
    if sport in _mods:
        return _mods[sport]
    f = _fail.get(sport)
    if f and time.time() - f[0] < 600:
        return None
    try:
        mod = importlib.import_module(reg["module"])
    except Exception as exc:  # noqa: BLE001 — a missing package is "no model yet"
        _fail[sport] = (time.time(), str(exc)[:200])
        return None
    _mods[sport] = mod
    return mod


def live_markets(sport: str) -> tuple:
    mod = module(sport)
    if mod is None:
        return ()
    return tuple(getattr(mod, "LIVE_MARKETS", ()) or ())


def price_board(sport: str, groups: list, budget_s: float = 20.0) -> dict:
    """{(player_key, market): ours} for the Board — live sports and markets only."""
    if not shown(sport):
        return {}
    mod = module(sport)
    keep = set(live_markets(sport))
    if mod is None or not keep:
        return {}
    rows = [g for g in groups or [] if g.get("market") in keep]
    try:
        out = mod.price_board(rows, budget_s=budget_s) or {}
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("sportmodels: %s price_board failed: %s", sport, str(exc)[:200])
        return {}
    return {k: v for k, v in out.items() if k[1] in keep}


def project(sport: str, player: str, market: str, line=None, **ctx) -> dict:
    if not shown(sport) or market not in live_markets(sport):
        return {}
    mod = module(sport)
    if mod is None:
        return {}
    try:
        return mod.project(player, market, line, **ctx) or {}
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("sportmodels: %s project failed: %s", sport, str(exc)[:200])
        return {}


def search(sport: str, query: str, limit: int = 20) -> list:
    if not shown(sport):
        return []
    mod = module(sport)
    try:
        return (mod.search(query, limit) or []) if mod is not None else []
    except Exception as exc:  # noqa: BLE001
        log.warning("sportmodels: %s search failed: %s", sport, str(exc)[:200])
        return []


def player_log(sport: str, player: str, n: int = 20) -> list:
    if not shown(sport):
        return []
    mod = module(sport)
    try:
        return (mod.player_log(player, n) or []) if mod is not None else []
    except Exception as exc:  # noqa: BLE001
        log.warning("sportmodels: %s player_log failed: %s", sport, str(exc)[:200])
        return []


def catalog() -> list:
    """What the Projections tab offers: every live sport with its live markets.
    The app and the website read this, so a sport that ships lights up
    without an app release."""
    out = []
    for sport, reg in REGISTRY.items():
        if not shown(sport):
            continue
        mod = module(sport)
        if mod is None:
            continue
        labels = getattr(mod, "LABEL", None) or getattr(mod, "MARKETS", None) or {}
        if not isinstance(labels, dict):                 # a package listing bare keys (the NHL)
            from src.books.schema import MARKETS as _BOOK_LABELS
            labels = {m: _BOOK_LABELS.get(m, m) for m in labels}
        mk = [{"key": m, "label": labels.get(m, m)} for m in live_markets(sport)]
        if mk:
            out.append({"sport": sport, "label": reg["label"], "markets": mk,
                        "model_version": getattr(mod, "MODEL_VERSION", None)})
    return out


def status() -> dict:
    out = {s: {"live": live(s), "ready": ready(s) if live(s) else None, "loaded": s in _mods, "markets": list(live_markets(s)) if s in _mods else None,
               "import_error": (_fail.get(s) or (None, None))[1]} for s in REGISTRY}
    try:
        from src import model_jobs
        out["_jobs"] = model_jobs.status()
    except Exception:  # noqa: BLE001
        pass
    return out
