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
    "dota2": {"module": "esports.dota2.service", "env": "DOTA2_MODEL_LIVE", "label": "Dota 2"},
    "val":   {"module": "esports.val.service", "env": "VAL_MODEL_LIVE", "label": "Valorant"},
    "lol":   {"module": "esports.lol.model", "env": "LOL_MODEL_LIVE", "label": "LoL"},
}

# The shipped state. A sport is added here, with its FREEZE_LOG entry, the day
# its backtest passes. Nothing is live by default.
#   cs2  FREEZE_LOG 108 (11/24): cs2-2026.11.24-v1, Kills Map 1 + Headshots Map 1
#   nhl  FREEZE_LOG 109 (11/24): nhl-2026.11.24-v1, Shots / Blocked Shots / Hits / Saves
#   cbb  FREEZE_LOG 109 (11/24): ncaab-2026.11.24-v1, 10 markets (blocks failed)
#   cfb  FREEZE_LOG 110 (11/24): ncaaf-2026.11.24-v1, Rush Yards + Rush+Rec Yards (the strict passes)
#   dota2 FREEZE_LOG 111 (11/24): dota2-2026.11.24-v1, Kills Maps 1-2
LIVE_DEFAULT: dict = {"cs2": True, "nhl": True, "cbb": True, "cfb": True, "dota2": True}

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
    """The package's passed markets: a LIVE_MARKETS tuple, or a live_markets()
    function (the NCAAB reads its params.json `markets_passed`)."""
    mod = module(sport)
    if mod is None:
        return ()
    lm = getattr(mod, "LIVE_MARKETS", None)
    if lm is None:
        fn = getattr(mod, "live_markets", None)
        try:
            lm = fn() if callable(fn) else ()
        except Exception:  # noqa: BLE001
            lm = ()
    return tuple(lm or ())


def price_board(sport: str, groups: list, budget_s: float = 25.0) -> dict:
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


# ── what the Projections tab shows as "What the model used" ──────────────────
# The packages report every internal input (the NHL ~17, the NCAAB ~25 with
# nested blocks). Members get a short, labelled, formatted list instead; the
# full set stays under `drivers_raw`. Server-side, so the app shows it without
# a release. CS2's inputs are few and labelled by the clients themselves.
def _f(v, nd=2, unit=""):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return f"{round(float(v), nd):g}{unit}"
    return str(v)


def _pct(v):
    return f"{round(100 * float(v), 1):g}%" if isinstance(v, (int, float)) else None


_NHL_STAT = {"shots": ("sog", "Shots"), "hits": ("hits", "Hits"), "blocked_shots": ("blocks", "Blocked shots"),
             "goals": ("goals", "Goals"), "hockey_assists": ("assists", "Assists"), "hockey_points": ("points", "Points")}


def _display_nhl(market: str, d: dict) -> dict:
    if market == "saves":
        rows = [("Shots against (expected)", _f(d.get("shots_against_team"), 1)),
                ("Save % (shrunk)", _pct(d.get("save_pct"))),
                ("Opponent shots for / game", _f(d.get("opponent_shots_for_per_game"), 1)),
                ("Team shots against / game", _f(d.get("team_shots_against_per_game"), 1)),
                ("Starts in sample", _f(d.get("starts"), 0)),
                ("Chance the start is cut short", _pct(d.get("cut_short_share"))),
                ("Home factor", _f(d.get("home_factor"), 3))]
    else:
        key, name = _NHL_STAT.get(market, (market, market))
        rows = [("Time on ice (projected)", _f(d.get("toi_projected"), 1, " min")),
                ("Time on ice (recent)", _f(d.get("toi_recent_weighted"), 1, " min")),
                (f"{name} per 60 (shrunk)", _f(d.get(f"{key}_rate60"), 2)),
                (f"{name} per 60 (his own)", _f(d.get(f"{key}_rate60_raw"), 2)),
                (f"{name} per 60 (players like him)", _f(d.get("prior_rate60"), 2)),
                ("Opponent factor", _f(d.get("opponent_factor"), 3)),
                ("Home factor", _f(d.get("home_factor"), 3)),
                ("Games in sample", _f(d.get("games"), 0)),
                ("Position", d.get("position"))]
    return {k: v for k, v in rows if v not in (None, "")}


_CBB_PARTS = {"points": ("points",), "rebounds": ("rebounds",), "assists": ("assists",), "threes": ("threes",),
              "steals": ("steals",), "blocks": ("blocks",), "turnovers": ("turnovers",),
              "pts_reb_ast": ("points", "rebounds", "assists"), "pts_reb": ("points", "rebounds"),
              "pts_ast": ("points", "assists"), "reb_ast": ("rebounds", "assists")}


def _display_cbb(market: str, d: dict) -> dict:
    rows = [("Minutes (projected)", _f(d.get("minutes"), 1)),
            ("Minutes (recent)", _f(d.get("minutes_recent_weighted"), 1)),
            ("Blowout factor (from the spread)", _f(d.get("blowout_factor"), 3)),
            ("Team spread", _f(d.get("spread_team"), 1)),
            ("Game total", _f(d.get("total"), 1)),
            ("Pace (possessions / 40)", _f(d.get("pace_expected"), 1)),
            ("Pace factor", _f(d.get("pace_factor"), 3)),
            ("Team points (expected)", _f(d.get("team_points_blend"), 1))]
    st = d.get("stats") or {}
    for part in _CBB_PARTS.get(market, ()):
        x = st.get(part) or {}
        lab = part.capitalize()
        rows += [(f"{lab} per minute", _f(x.get("per_minute"), 3)),
                 (f"{lab}: opponent factor", _f(x.get("opponent_factor"), 3))]
    rows += [("Games this season", _f(d.get("games"), 0)), ("Position", d.get("position")),
             ("Transfer", "yes" if d.get("transfer") else None)]
    return {k: v for k, v in rows if v not in (None, "")}


DISPLAY = {"nhl": _display_nhl, "cbb": _display_cbb}


def project(sport: str, player: str, market: str, line=None, **ctx) -> dict:
    if not shown(sport) or market not in live_markets(sport):
        return {}
    mod = module(sport)
    if mod is None:
        return {}
    try:
        res = mod.project(player, market, line, **ctx) or {}
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("sportmodels: %s project failed: %s", sport, str(exc)[:200])
        return {}
    fn = DISPLAY.get(sport) or getattr(mod, "display_drivers", None)    # a package may curate its own
    if res and callable(fn) and isinstance(res.get("drivers"), dict):
        try:
            res = dict(res, drivers=fn(market, res["drivers"]), drivers_raw=res["drivers"])
        except Exception as exc:  # noqa: BLE001 — the raw inputs stay
            log.warning("sportmodels: %s display failed: %s", sport, str(exc)[:160])
    return res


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
        labels = getattr(mod, "LABEL", None) or getattr(mod, "LABELS", None)
        if not isinstance(labels, dict):
            mk = getattr(mod, "MARKETS", None)
            labels = mk if isinstance(mk, dict) and all(isinstance(v, str) for v in mk.values()) else {}
        from src.books.schema import MARKETS as _BOOK_LABELS
        labels = {m: labels.get(m) if isinstance(labels.get(m), str) else _BOOK_LABELS.get(m, m)
                  for m in live_markets(sport)}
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
