"""
Publish the scanned NBA board to the backend, for the website to render.

WHY THE BOT PUSHES INSTEAD OF THE BACKEND PRICING — the same division nfl/
uses. The model lives in nba/, which deploys with the BOT, and a board scan
holds a season of game logs in memory plus a cached parquet. Running it inside
the web backend would put that on the service that has to cold-start fast for
the app, and keep a second copy of a cache the bot already maintains. The bot
scans on a schedule anyway, so it posts the result and the backend stores and
serves it.

WHAT GETS PUSHED IS THE WHOLE BOARD, NOT THE POSTED PICKS. Those are different
things in different tables. nba_picks is the record: the handful of plays that
were posted, kept forever, graded. nba_board is the market: every line the scan
could price, replaced wholesale each run, never graded.

THE WRITE IS TOKEN-GATED. Without NBA_BOARD_TOKEN this does nothing and says so
— an open ingest would let anyone publish invented projections under our name.
"""

import logging
import os

log = logging.getLogger("baseline.nba.publish")

def _svc_headers() -> dict:
    """X-Service-Token for every backend call — see core/service_token.py."""
    t = (os.getenv("BASELINE_SERVICE_TOKEN") or "").strip()
    return {"X-Service-Token": t} if t else {}


API_BASE = os.getenv(
    "BASELINE_API_URL", "https://backend-production-84ab.up.railway.app"
).rstrip("/")
TOKEN = os.getenv("NBA_BOARD_TOKEN", "")
TIMEOUT = 45

# Cap on rows pushed in one call. A full slate prices a few hundred lines and
# the payload is small, but an unbounded POST is how a transport limit becomes a
# silent truncation somewhere in the middle.
MAX_ROWS = 400


def _row(r: dict, slate: str, book: str) -> dict:
    return {
        "book": book, "slate_date": slate,
        "player": r.get("player"), "team": r.get("team") or "",
        "opponent": r.get("opponent") or "",
        "matchup": r.get("matchup") or "",
        "tipoff": str(r.get("tipoff") or ""),
        "prop_type": r.get("prop"), "line": r.get("line"),
        "model_projection": r.get("projection"),
        "fair_line": r.get("fair_line"),
        "lean": r.get("lean"), "confidence": r.get("confidence"),
        "edge": r.get("edge"),
        "minutes": r.get("minutes"), "rotation": r.get("rotation") or "",
        "usage_window": r.get("window") or "",
        "prior_season_only": 1 if r.get("prior_season_only") else 0,
        # The injury-report word for the card ("questionable"), and the build.
        "availability": r.get("availability") or "",
        "model_version": r.get("model_version") or "",
    }


def publish(rows: list, book: str, slate_date: str) -> int:
    """POST one slate's board. Returns rows written; 0 on any failure."""
    import requests
    if not TOKEN:
        log.warning("nba publish: NBA_BOARD_TOKEN unset — the website board is "
                    "NOT being updated (ingest is closed, not open)")
        return 0
    try:
        # PRESEASON ROWS NEVER REACH THE WEBSITE (operator, 2026-10-08: "this
        # is a Discord-only change for now"). Withheld HERE, at the one door
        # to the website table, rather than at each caller, so no scheduled
        # refresh can carry an exhibition onto the app's board. The slate is
        # still replaced — with what remains, usually nothing — so a stale
        # earlier publish cannot linger either.
        rows = list(rows or [])
        _pre = [r for r in rows if r.get("preseason")]
        if _pre:
            rows = [r for r in rows if not r.get("preseason")]
            log.info("nba publish: %d preseason row(s) withheld from the "
                     "website board (%s %s) — preseason is Discord-only",
                     len(_pre), book, slate_date)
        payload = {"book": book, "slate_date": slate_date,
                   "rows": [_row(r, slate_date, book) for r in rows[:MAX_ROWS]]}
        r = requests.post(f"{API_BASE}/api/nba/board", json=payload,
                          headers={"x-nba-board-token": TOKEN, **_svc_headers()},
                          timeout=TIMEOUT)
        r.raise_for_status()
        n = int((r.json() or {}).get("written") or 0)
        log.info("nba publish: %d row(s) -> website board (%s %s)",
                 n, book, slate_date)
        return n
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba publish failed: %s", str(exc)[:200])
        return 0


def publish_scan(book: str = "prizepicks", day=None,
                 window_days: int = None, season: int = None) -> int:
    """Scan and publish in one call — what the scheduled job runs."""
    from . import board as _b
    try:
        slate = str(day or _b.slate_date())
        rows = _b.scan_board(book=book, season=season, one_per_player=False,
                             day=slate, window_days=window_days)
        # A FAILED FETCH NEVER EMPTIES THE WEBSITE BOARD (2026-10-22). PrizePicks
        # answered 429 to the refresh a bot restart ran at 18:53 ET, the scan
        # came back empty, and publishing it replaced the slate's stored rows —
        # the website showed no PrizePicks lines until a later refresh. With no
        # lines fetched we do not know the market, so the last published board
        # stands. The same holds when the feed answered but NOTHING could be
        # priced (a scan that failed after the fetch, game logs unavailable):
        # an empty board is published only when lines were priced and none
        # qualified — the NFL refresh's rule ("an empty scan is far more often
        # a feed hiccup").
        _ls = _b.LAST_SCAN.get(book) or {}
        if not (_ls.get("lines") and _ls.get("priced")):
            log.warning("nba publish_scan (%s %s): %s — the website board keeps its last "
                        "published rows", book, slate,
                        "no lines fetched" if not _ls.get("lines") else "nothing priced")
            return 0
        # Every priced line from this scheduled refresh, for nightly grading
        # (operator, 2026-10-19) — the latest pre-tip pricing wins.
        try:
            from . import pricedlines as _pl
            _pl.record((_b.LAST_SCAN.get(book) or {}).get("all_rows") or [], book, slate)
        except Exception:  # noqa: BLE001 — Rule 2
            log.exception("nba publish_scan: priced-line record failed")
        # Every row this refresh priced, shared with the website's projections
        # and /nbaprop (projshare.py, operator 2026-10-22).
        try:
            import projshare as _ps
            _ps.put_rows("nba", (_b.LAST_SCAN.get(book) or {}).get("all_rows") or [])
        except Exception:  # noqa: BLE001 — Rule 2
            log.exception("nba publish_scan: projection share failed")
        return publish(rows, book, slate)
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba publish_scan failed: %s", exc)
        return 0
