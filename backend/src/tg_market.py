"""
Total Games against the sharp books — a FORWARD TEST, logged only (FREEZE_LOG
118; operator 2026-11-24: "find a different fix for step 3 that keeps total
games on the board").

WHY. On the 953 graded Total Games lines of `2026.11.03-bp-elastic` every
reading of our projection hits 49-51%: the mean-v-line lean, the lean without
the bias correction, a median-aware probability from the model's own error
distribution (overall, per tour, per Challenger-v-Challenger), even its most
confident 313 lines (50.8%); and the players' recent match lengths, three-set
shares and tiebreak rates add nothing either. PrizePicks' Total Games line
already carries everything public we have. The one information left is the
MARKET: when PrizePicks' line sits off the sharp books' total, the sharp side
should win. There is no history to test that on (book line history starts
11/23, one PrizePicks/sharp overlap), so it is logged from now on and graded
like any priced play.

WHAT. Every EVERY_S seconds: the tennis game lines (books.jobs.games_board —
Pinnacle double-weighted, DraftKings, FanDuel, BetRivers no-vig at their
consensus total), then for every PENDING Total Games priced play starting in
the next 36 h, the sharp read moved to PrizePicks' line on a normal law around
the sharp total (sd SIGMA games): stored under `tgsharp:{event}:{player}`,
never on the priced-play row (no write race with its pricing). Shown nowhere;
nothing posted moves. TG_SHARP_LOG=0 turns it off.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from statistics import NormalDist

logger = logging.getLogger("baseline.tg_market")

PREFIX = "tgsharp:"
ON = (os.getenv("TG_SHARP_LOG", "1") or "1").strip().lower() not in ("0", "false", "no", "off")
EVERY_S = float(os.getenv("TG_SHARP_EVERY_S", "1200") or 1200)
SIGMA = 4.5                    # games: the spread of a best-of-three total around its centre
HORIZON_S = 36 * 3600
TTL_S = 45 * 86400
_N = NormalDist()
_state = {"started": False, "runs": 0, "logged": 0, "last": None, "last_error": None, "games": 0}


def _keys(name: str) -> str:
    from .books.schema import team_key
    return team_key(name or "", "tennis")


def sharp_read(player: str, opponent: str, pp_line, games: list) -> dict | None:
    """The sharp books' total for this match and their no-vig chance of the
    OVER at PrizePicks' line, or None when no book prices the match."""
    if pp_line is None:
        return None
    want = {_keys(player), _keys(opponent)}
    for g in games or []:
        if {_keys(g.get("home")), _keys(g.get("away"))} != want:
            continue
        tot = (g.get("markets") or {}).get("total") or {}
        line = tot.get("line")
        fair = tot.get("fair") or {}
        p = fair.get("over")
        out = {"sharp_line": line, "books": sorted((tot.get("books") or {}).keys()),
               "fair_from": fair.get("from"), "p_over_sharp_line": p, "p_over_pp_line": None}
        if isinstance(p, (int, float)) and isinstance(line, (int, float)) and 0.0 < p < 1.0:
            mu = float(line) + SIGMA * _N.inv_cdf(float(p))          # the centre that gives p at the sharp line
            out["p_over_pp_line"] = round(1.0 - _N.cdf((float(pp_line) - mu) / SIGMA), 4)
            out["sharp_centre"] = round(mu, 2)
        return out
    return None


def run_once() -> dict:
    from . import database as db
    from .books import jobs as bj
    from .priced_plays import PREFIX as PP
    rep = {"pending": 0, "matched": 0, "logged": 0}
    games = (bj.games_board("tennis") or {}).get("games") or []
    _state["games"] = len(games)
    now = time.time()
    for r in db.cache_values_with_prefix(PP, limit=60000):
        if r.get("prop_type") != "Total Games" or r.get("status") != "pending":
            continue
        st = r.get("start_ts")
        if not isinstance(st, (int, float)) or st <= now or st > now + HORIZON_S:
            continue
        rep["pending"] += 1
        rd = sharp_read(r.get("player"), r.get("opponent"), r.get("line"), games)
        if not rd:
            continue
        rep["matched"] += 1
        row = dict(rd, at=now, pp_line=r.get("line"), model_raw=r.get("raw"), model_final=r.get("final"),
                   model_version=r.get("model_version"), event_id=r.get("event_id"), player_id=r.get("player_id"),
                   player=r.get("player"), opponent=r.get("opponent"), start_ts=st, tour=r.get("tour"))
        if db.cache_set(f"{PREFIX}{r.get('event_id')}:{r.get('player_id')}", row, ttl_seconds=TTL_S):
            rep["logged"] += 1
    _state["logged"] += rep["logged"]
    return rep


def status() -> dict:
    return dict(_state, on=ON, every_s=EVERY_S)


def start() -> bool:
    if not ON or _state["started"]:
        return False
    _state["started"] = True

    def loop():
        time.sleep(240)                          # after the boot builds have begun
        while True:
            try:
                _state["last"] = dict(run_once(), at=time.time())
                _state["runs"] += 1
                _state["last_error"] = None
            except Exception as exc:  # noqa: BLE001 — a logger never costs the backend
                _state["last_error"] = str(exc)[:200]
                logger.warning("tg_market: run failed: %s", str(exc)[:200])
            time.sleep(EVERY_S)

    threading.Thread(target=loop, name="tg-market", daemon=True).start()
    logger.info("tg_market: Total Games sharp-book forward test logging every %.0fs", EVERY_S)
    return True
