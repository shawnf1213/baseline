"""
The books board per sport: an in-process cache, a single-flight refresh, and
the optional poller (FREEZE_LOG 104).

board(sport)    the grouped board, refreshed when older than BOOKS_TTL (240 s).
                Concurrent callers wait for ONE refresh (one set of requests per
                book), the way core/prizepicks.py shares its board.
start_poller()  BOOKS_POLL=1 only (default OFF — dark): refresh each sport in
                BOOKS_POLL_SPORTS every BOOKS_POLL_S seconds, recording line
                moves; prune old moves daily. Each sport in its own boundary.

Display data. Nothing here posts, picks or touches a record.
"""
from __future__ import annotations

import logging
import os
import threading
import time

from . import aggregate, store

log = logging.getLogger("baseline.books.jobs")

TTL = float(os.getenv("BOOKS_TTL", "240") or 240)
POLL_ON = (os.getenv("BOOKS_POLL", "0") or "0").strip().lower() in ("1", "true", "yes", "on")
POLL_S = float(os.getenv("BOOKS_POLL_S", "300") or 300)
POLL_SPORTS = tuple(s.strip() for s in (os.getenv("BOOKS_POLL_SPORTS", "nba,nfl,nhl,cs2") or "").split(",")
                    if s.strip())

_boards: dict = {}            # sport -> {"groups", "status", "at", "n_offers"}
_locks: dict = {}
_locks_guard = threading.Lock()
_poller = {"started": False, "runs": 0, "last": None, "errors": 0}


def _lock_for(sport: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(sport, threading.Lock())


def refresh(sport: str, books: list = None) -> dict:
    """Fetch every book now, group, record moves, cache. Never raises."""
    t0 = time.time()
    res = aggregate.collect(sport, books=books)
    groups = aggregate.group(res["offers"])
    moved = store.record_moves(sport, groups, at=res["at"])
    b = {"sport": sport, "groups": groups, "status": res["status"], "at": res["at"],
         "n_offers": len(res["offers"]), "moves_written": moved,
         "took_ms": int((time.time() - t0) * 1000)}
    if groups:
        _boards[sport] = b
        store.save_board(sport, {k: v for k, v in b.items()})
    elif sport not in _boards:
        _boards[sport] = b
    return _boards[sport]


STALE_SERVE_S = float(os.getenv("BOOKS_STALE_SERVE_S", "1800") or 1800)


def _refresh_in_background(sport: str) -> None:
    """One background refresh per sport at a time (single-flight)."""
    lk = _lock_for(sport)
    if not lk.acquire(blocking=False):
        return                                   # one is already running

    def run():
        try:
            refresh(sport)
        except Exception as exc:  # noqa: BLE001
            log.warning("books: background refresh %s failed: %s", sport, str(exc)[:160])
        finally:
            lk.release()
    threading.Thread(target=run, name=f"books-refresh-{sport}", daemon=True).start()


def board(sport: str, max_age: float = None) -> dict:
    """The cached board. STALE-WHILE-REVALIDATE (11/23: a reader who arrived
    just after the 4-minute cache ran out waited ~15 s for every book): a board
    younger than BOOKS_STALE_SERVE_S is answered at once and refreshed in the
    background; only a cold start (no board at all) waits for the books."""
    ttl = TTL if max_age is None else float(max_age)
    cur = _boards.get(sport)
    if cur and time.time() - cur["at"] < ttl:
        return cur
    if cur and time.time() - cur["at"] < STALE_SERVE_S:
        _refresh_in_background(sport)
        return cur
    if cur is None:
        saved = store.load_board(sport)
        if saved and saved.get("groups"):
            _boards[sport] = cur = saved
            if time.time() - saved.get("at", 0) < ttl:
                return saved
    lk = _lock_for(sport)
    if not lk.acquire(timeout=1.0 if cur else 120.0):
        return cur or {"sport": sport, "groups": [], "status": {}, "at": 0, "n_offers": 0}
    try:
        cur = _boards.get(sport)
        if cur and time.time() - cur["at"] < ttl:
            return cur
        return refresh(sport)
    finally:
        lk.release()


def status() -> dict:
    return {"poll_on": POLL_ON, "poll_s": POLL_S, "poll_sports": POLL_SPORTS, "ttl": TTL,
            "poller": dict(_poller),
            "boards": {s: {"at": b.get("at"), "groups": len(b.get("groups") or []),
                           "offers": b.get("n_offers"), "status": b.get("status"),
                           "took_ms": b.get("took_ms")} for s, b in _boards.items()}}


def start_poller(enabled: bool = None) -> bool:
    on = POLL_ON if enabled is None else bool(enabled)
    if not on or _poller["started"]:
        return False
    _poller["started"] = True

    def loop():
        time.sleep(30)
        last_prune = 0.0
        while True:
            for sport in POLL_SPORTS:
                lk = _lock_for(sport)
                if not lk.acquire(timeout=5):
                    continue
                try:
                    refresh(sport)
                except Exception as exc:  # noqa: BLE001 — one sport never stops the next
                    _poller["errors"] += 1
                    log.warning("books poller: %s failed: %s", sport, str(exc)[:160])
                finally:
                    lk.release()
            _poller["runs"] += 1
            _poller["last"] = time.time()
            if time.time() - last_prune > 86400:
                store.prune()
                last_prune = time.time()
            time.sleep(POLL_S)

    threading.Thread(target=loop, name="books-poller", daemon=True).start()
    log.info("books poller on: %s every %.0fs", ",".join(POLL_SPORTS), POLL_S)
    return True


# ── games (moneyline / spread / total) ───────────────────────────────────────
_games: dict = {}


def games_board(sport: str, max_age: float = None) -> dict:
    """{games, status, at}: every book's game lines grouped per game, cached
    BOOKS_TTL. Single-flight per sport, like board()."""
    ttl = TTL if max_age is None else float(max_age)
    cur = _games.get(sport)
    if cur and time.time() - cur["at"] < ttl:
        return cur
    if cur and time.time() - cur["at"] < STALE_SERVE_S:
        glk = _lock_for(f"games:{sport}")
        if glk.acquire(blocking=False):
            def run():
                try:
                    res = aggregate.collect_games(sport)
                    games = aggregate.group_games(res["lines"])
                    if games:
                        _games[sport] = {"sport": sport, "games": games, "status": res["status"],
                                         "at": res["at"], "n_lines": len(res["lines"])}
                except Exception as exc:  # noqa: BLE001
                    log.warning("books: background games %s failed: %s", sport, str(exc)[:160])
                finally:
                    glk.release()
            threading.Thread(target=run, name=f"games-refresh-{sport}", daemon=True).start()
        return cur
    lk = _lock_for(f"games:{sport}")
    if not lk.acquire(timeout=1.0 if cur else 120.0):
        return cur or {"sport": sport, "games": [], "status": {}, "at": 0}
    try:
        cur = _games.get(sport)
        if cur and time.time() - cur["at"] < ttl:
            return cur
        res = aggregate.collect_games(sport)
        b = {"sport": sport, "games": aggregate.group_games(res["lines"]), "status": res["status"],
             "at": res["at"], "n_lines": len(res["lines"])}
        if b["games"] or sport not in _games:
            _games[sport] = b
        return _games[sport]
    finally:
        lk.release()
