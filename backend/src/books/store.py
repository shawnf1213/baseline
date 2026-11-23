"""
Line movement + the last good board per sport (FREEZE_LOG 104).

TWO THINGS ARE KEPT, NOTHING ELSE:
- `book_line_moves`: append-only. One row each time a book's MAIN line or a
  main price changes for a (sport, book, market, player). Alternates and
  ladders are not tracked — their volume is ten times the main lines' and no
  chart reads them. Kept BOOKS_MOVES_DAYS (14) days.
- the latest grouped board per sport, in the shared cache table
  (`books:board:{sport}`), so a restart serves the last board instead of an
  empty page while the first poll runs.

Own metadata on the results database's engine: database.py is not edited
and its tables are never touched. Every function degrades to a no-op/empty
answer when the database is not ready (rule 2: storage never costs the feed).
"""
from __future__ import annotations

import logging
import os
import threading
import time

log = logging.getLogger("baseline.books.store")

MOVES_DAYS = float(os.getenv("BOOKS_MOVES_DAYS", "14") or 14)

_lock = threading.Lock()
_tables = {"ready": False, "engine": None, "moves": None}
# (sport, book, market, player_key) -> (line, over, under): the last row written,
# so an unchanged poll writes nothing. Primed from the table on first use.
_last: dict = {}
_primed: set = set()


def _engine():
    if _tables["engine"] is not None:
        return _tables["engine"]
    try:
        from src import database
        return getattr(database, "_engine", None)
    except Exception:  # noqa: BLE001
        return None


def bind(engine) -> None:
    """Tests: use this engine instead of the results database's."""
    with _lock:
        _tables.update(engine=engine, ready=False, moves=None)
        _last.clear()
        _primed.clear()


def _ensure():
    if _tables["ready"]:
        return _tables["moves"]
    eng = _engine()
    if eng is None:
        return None
    with _lock:
        if _tables["ready"]:
            return _tables["moves"]
        from sqlalchemy import (Column, Float, Index, Integer, MetaData, String, Table)
        md = MetaData()
        moves = Table(
            "book_line_moves", md,
            Column("id", Integer, primary_key=True, autoincrement=True),
            Column("ts", Float, nullable=False),
            Column("sport", String(16), nullable=False),
            Column("book", String(24), nullable=False),
            Column("market", String(32), nullable=False),
            Column("player_key", String(96), nullable=False),
            Column("player", String(128)),
            Column("line", Float),
            Column("over", Integer),
            Column("under", Integer),
            Column("start", String(32)),
            Index("ix_blm_prop", "sport", "player_key", "market", "ts"),
            Index("ix_blm_ts", "ts"),
        )
        try:
            md.create_all(eng)
        except Exception as exc:  # noqa: BLE001
            log.warning("books store: create failed: %s", str(exc)[:160])
            return None
        _tables.update(ready=True, moves=moves)
        return moves


def _prime(sport: str, moves, conn) -> None:
    """Load the newest row per key for a sport once, so the first poll after a
    restart does not re-write every line as a 'move'."""
    if sport in _primed:
        return
    from sqlalchemy import select
    since = time.time() - 3 * 86400
    rows = conn.execute(select(moves.c.book, moves.c.market, moves.c.player_key, moves.c.line,
                               moves.c.over, moves.c.under, moves.c.ts)
                        .where(moves.c.sport == sport, moves.c.ts >= since)
                        .order_by(moves.c.ts)).fetchall()
    for r in rows:
        _last[(sport, r.book, r.market, r.player_key)] = (r.line, r.over, r.under)
    _primed.add(sport)


def record_moves(sport: str, groups: list, at: float = None) -> int:
    """Append a row for every main line/price that changed since the last one
    recorded. Returns rows written; 0 when the database is not ready."""
    moves = _ensure()
    if moves is None:
        return 0
    at = at or time.time()
    batch = []
    try:
        eng = _engine()
        with eng.begin() as conn:
            _prime(sport, moves, conn)
            for g in groups or []:
                for book, e in (g.get("books") or {}).items():
                    if e.get("line") is None:
                        continue
                    key = (sport, book, g["market"], g["player_key"])
                    val = (float(e["line"]), e.get("over"), e.get("under"))
                    if _last.get(key) == val:
                        continue
                    _last[key] = val
                    batch.append({"ts": at, "sport": sport, "book": book, "market": g["market"],
                                  "player_key": g["player_key"], "player": g.get("player"),
                                  "line": val[0], "over": val[1], "under": val[2],
                                  "start": g.get("start")})
            if batch:
                conn.execute(moves.insert(), batch)
    except Exception as exc:  # noqa: BLE001
        log.warning("books store: record_moves(%s) failed: %s", sport, str(exc)[:160])
        return 0
    return len(batch)


def history(sport: str, player_key: str, market: str, since_hours: float = 72.0) -> dict:
    """{book: [{ts, line, over, under}, ...]} oldest first, for one prop."""
    moves = _ensure()
    if moves is None:
        return {}
    from sqlalchemy import select
    since = time.time() - since_hours * 3600.0
    out = {}
    try:
        with _engine().connect() as conn:
            rows = conn.execute(select(moves.c.book, moves.c.ts, moves.c.line, moves.c.over, moves.c.under)
                                .where(moves.c.sport == sport, moves.c.player_key == player_key,
                                       moves.c.market == market, moves.c.ts >= since)
                                .order_by(moves.c.ts)).fetchall()
        for r in rows:
            out.setdefault(r.book, []).append({"ts": r.ts, "line": r.line, "over": r.over, "under": r.under})
    except Exception as exc:  # noqa: BLE001
        log.warning("books store: history failed: %s", str(exc)[:160])
    return out


def opening(sport: str, keys: list, since_hours: float = 48.0) -> dict:
    """{(player_key, market): {book: first line seen}} — the 'opened at' column."""
    moves = _ensure()
    if moves is None or not keys:
        return {}
    from sqlalchemy import select
    since = time.time() - since_hours * 3600.0
    want = {(k[0], k[1]) for k in keys}
    out = {}
    try:
        with _engine().connect() as conn:
            rows = conn.execute(select(moves.c.player_key, moves.c.market, moves.c.book, moves.c.line)
                                .where(moves.c.sport == sport, moves.c.ts >= since)
                                .order_by(moves.c.ts)).fetchall()
        for r in rows:
            k = (r.player_key, r.market)
            if k in want:
                out.setdefault(k, {}).setdefault(r.book, r.line)
    except Exception as exc:  # noqa: BLE001
        log.warning("books store: opening failed: %s", str(exc)[:160])
    return out


def prune(days: float = MOVES_DAYS) -> int:
    moves = _ensure()
    if moves is None:
        return 0
    try:
        with _engine().begin() as conn:
            res = conn.execute(moves.delete().where(moves.c.ts < time.time() - days * 86400.0))
            return int(res.rowcount or 0)
    except Exception as exc:  # noqa: BLE001
        log.warning("books store: prune failed: %s", str(exc)[:160])
        return 0


# ── the last board, for restarts ─────────────────────────────────────────────
def save_board(sport: str, board: dict) -> bool:
    try:
        from src import database
        return bool(database.cache_set(f"books:board:{sport}", board, ttl_seconds=6 * 3600))
    except Exception:  # noqa: BLE001
        return False


def load_board(sport: str):
    try:
        from src import database
        v = database.cache_get(f"books:board:{sport}")
        return v if isinstance(v, dict) else None
    except Exception:  # noqa: BLE001
        return None
