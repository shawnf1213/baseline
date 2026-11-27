"""Prices the live tennis board on the backend, on a schedule, one row at a
time — so phones read priced rows instead of pricing them (operator ruling,
2026-10-06: per-user client pricing multiplied proxy calls and recreated the
burst pattern that exhausted the proxies).

WHAT IT DOES, per pass (every BOARD_PRICER_INTERVAL_S):
  1. read the live PrizePicks and Underdog tennis rows (src/live_board,
     already cached) and order them soonest-start first;
  2. for each row not yet priced, priced too long ago, or whose line moved:
       name -> Sofascore id        (search_players, cached in-process)
       id   -> scheduled opponent  (get_player_next_match, cached)
       the SAME projection call /api/prop/calculate answers, so the number
       the board shows and the number Project shows cannot differ, and the
       backend's own projection cache is shared;
  3. sleep BOARD_PRICER_GAP_S between rows. Strictly sequential: this is the
     throttled path the bot already uses, taken one step at a time.

NOTHING ABOUT THE MODEL CHANGES HERE. This module decides WHEN a row is
priced, never HOW; it calls the existing endpoint function and stores what
comes back. The priced table is persisted to the durable cache so a redeploy
does not empty the board.
"""
import asyncio
import logging
import os
import time
import unicodedata

logger = logging.getLogger("baseline.board_pricer")

ENABLED = (os.getenv("BOARD_PRICER_ENABLED", "1") or "1").lower() not in ("0", "false", "no", "off")
INTERVAL_S = int(os.getenv("BOARD_PRICER_INTERVAL_S", "600") or 600)
GAP_S = float(os.getenv("BOARD_PRICER_GAP_S", "2") or 2)
PRICE_TTL_S = int(os.getenv("BOARD_PRICER_TTL_S", "7200") or 7200)       # re-price after
FAIL_RETRY_S = int(os.getenv("BOARD_PRICER_FAIL_RETRY_S", "3600") or 3600)
MAX_PER_PASS = int(os.getenv("BOARD_PRICER_MAX_PER_PASS", "400") or 400)
START_DELAY_S = 25
PERSIST_KEY = "board_pricer:priced:v1"
PERSIST_TTL_S = 12 * 3600
# Saved rows priced under an older MODEL_VERSION are re-priced on restore — every
# prop since FREEZE_LOG 26 (23 did Break Points only, and the other props showed
# the old model for up to two hours after a deploy).

_priced: dict = {}      # key -> {projection, confidence, lean, edge, player_id, opponent_id,
                        #         surface, tour, line, priced_at, status: priced|failed}

# GOBLINS AND DEMONS (FREEZE_LOG 120; operator 2026-11-27: "they should always
# be priced signifying they're goblins or demons for all sports but should not
# populate boards posted in discord at this time"). After the standard pass,
# the PrizePicks goblin/demon rows (live_board.live_specials) are priced through
# the same endpoint function with priced_play=False: never recorded, never
# graded, never in the bias correction, and kept in their OWN dict so the
# standard board (`_priced`, `merge`) is untouched. The bot never reads any of
# it. BOARD_PRICER_SPECIALS=0 turns the pass off.
SPECIALS = (os.getenv("BOARD_PRICER_SPECIALS", "1") or "1").lower() not in ("0", "false", "no", "off")
MAX_SPECIALS_PER_PASS = int(os.getenv("BOARD_PRICER_MAX_SPECIALS", "150") or 150)
PERSIST_SP_KEY = "board_pricer:specials:v1"
_priced_sp: dict = {}   # special_key -> the same record shape, plus p_over and odds_type
_players: dict = {}     # norm name -> (at, {id, tour, rank} | None)
_ctx: dict = {}         # player id -> (at, {opponent_id, surface, tournament} | None)
_status = {"enabled": ENABLED, "running": False, "last_pass_started": None,
           "last_pass_finished": None, "last_pass_rows": 0, "last_pass_priced": 0,
           "last_pass_failed": 0, "priced_total": 0}
_lock = asyncio.Lock()


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "")
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower().strip()


def _same_player(a: str, b: str) -> bool:
    """Do two names plausibly name the same player? Shared surname word (not the
    first word, not a particle), the same words in any order, or the same
    normalised string (FREEZE_LOG 26)."""
    na, nb = _norm(a or ""), _norm(b or "")
    if not na or not nb:
        return False
    if na == nb:
        return True
    _p = {"van", "von", "der", "den", "de", "da", "di", "del", "la", "le", "dos", "das", "du"}
    wa, wb = na.replace("-", " ").split(), nb.replace("-", " ").split()
    # A shared surname word AND the same first initial — "Xinyu Wang" is not
    # "Aoran Wang", while "Aleksandr"/"Alexander" spellings still agree.
    if ({t for t in wa[1:] if len(t) >= 3 and t not in _p}
            & {t for t in wb[1:] if len(t) >= 3 and t not in _p}) and wa[0][:1] == wb[0][:1]:
        return True
    sa, sb = {t for t in wa if len(t) > 1}, {t for t in wb if len(t) > 1}
    short, long_ = (sa, sb) if len(sa) <= len(sb) else (sb, sa)
    return len(short) >= 2 and short <= long_


def key_of(row: dict) -> str:
    return f"{_norm(row.get('player'))}|{row.get('prop_type')}|{row.get('line')}"


def special_key(row: dict) -> str:
    """A goblin/demon row's key: the standard key plus its odds_type."""
    return f"{key_of(row)}|{(row.get('odds_type') or '').lower()}"


# ── persistence ──────────────────────────────────────────────────────────────
def restore() -> int:
    try:
        from . import database
        saved = database.cache_get(PERSIST_KEY)
        if isinstance(saved, dict):
            now = time.time()
            from .constants import resolve_court_name
            dropped = 0
            for k, v in saved.items():
                if isinstance(v, dict) and (now - float(v.get("priced_at") or 0)) < PERSIST_TTL_S:
                    # A row priced on a court the surface rule now rejects
                    # (2026-10-17, e.g. clay Mallorca read as June grass) is
                    # re-priced rather than restored.
                    c, t, s = v.get("court") or "", v.get("tour") or "", v.get("surface") or ""
                    if c and resolve_court_name(c, t, s) != resolve_court_name(c, t):
                        dropped += 1
                        continue
                    # A row priced on the ground Sofascore published for an
                    # edition the operator has corrected (2026-10-18: Lyon's
                    # October indoor-hard edition, published "Red clay") is
                    # re-priced rather than restored on clay.
                    from .constants import edition_ground_override
                    _ov = edition_ground_override(name=c)
                    if _ov and s and s != _ov["surface"]:
                        dropped += 1
                        continue
                    # A row priced under an older model for a prop that model
                    # changed is re-priced too (2026-10-17, FREEZE_LOG 23: the
                    # Break Points fixes), so the website board cannot show the
                    # old number for two hours while Discord shows the new one.
                    if v.get("model_version") != database.MODEL_VERSION:
                        dropped += 1
                        continue
                    _priced[k] = v
            if dropped:
                logger.info("board pricer: %d saved row(s) dropped for re-pricing (priced on a "
                            "wrong-surface court, on a ground the operator corrected, or under "
                            "an older Break Points model)", dropped)
        _status["priced_total"] = sum(1 for v in _priced.values() if v.get("status") == "priced")
        return len(_priced)
    except Exception as exc:  # noqa: BLE001
        logger.warning("board pricer restore failed: %s", exc)
        return 0


def persist() -> None:
    try:
        from . import database
        database.cache_set(PERSIST_KEY, _priced, ttl_seconds=PERSIST_TTL_S)
    except Exception as exc:  # noqa: BLE001
        logger.warning("board pricer persist failed: %s", exc)


def restore_specials() -> int:
    """The goblin/demon prices saved before a restart: kept while fresh and
    priced under the running MODEL_VERSION, re-priced otherwise."""
    try:
        from . import database
        saved = database.cache_get(PERSIST_SP_KEY)
        if isinstance(saved, dict):
            now = time.time()
            for k, v in saved.items():
                if (isinstance(v, dict) and (now - float(v.get("priced_at") or 0)) < PERSIST_TTL_S
                        and v.get("model_version") == database.MODEL_VERSION):
                    _priced_sp[k] = v
        _status["specials_priced_total"] = sum(1 for v in _priced_sp.values() if v.get("status") == "priced")
        return len(_priced_sp)
    except Exception as exc:  # noqa: BLE001
        logger.warning("board pricer specials restore failed: %s", exc)
        return 0


def persist_specials() -> None:
    try:
        from . import database
        database.cache_set(PERSIST_SP_KEY, _priced_sp, ttl_seconds=PERSIST_TTL_S)
    except Exception as exc:  # noqa: BLE001
        logger.warning("board pricer specials persist failed: %s", exc)


# ── lookups (cached, sequential) ─────────────────────────────────────────────
async def _resolve(name: str, tour_hint: str, tours=None) -> dict | None:
    """name -> {id, tour, rank}. Exact normalised match preferred; the hinted
    tour searched first; a WTA name never locks onto a fuzzy ATP match."""
    nk = _norm(name)
    hit = _players.get(nk)
    # A FAILED lookup is retried after 6h, not held for a week (FREEZE_LOG 27):
    # a transient search miss used to price nothing for that player for 7 days.
    if hit and (time.time() - hit[0]) < (7 * 24 * 3600 if hit[1] else 6 * 3600):
        return hit[1]
    from .api.sofascore_client import search_players
    loop = asyncio.get_event_loop()
    order = list(tours) if tours else (["WTA", "ATP"] if tour_hint == "WTA" else ["ATP", "WTA"])
    found = None
    all_rows: list = []
    parts = nk.split()
    queries = [name.strip()]
    if parts and len(parts[-1]) >= 3 and parts[-1] != name.strip().lower():
        queries.append(parts[-1])
    for q in queries:
        for t in order:
            try:
                res = await loop.run_in_executor(None, search_players, q, t, False)
            except Exception:  # noqa: BLE001
                res = []
            if isinstance(res, list):
                all_rows.extend({**r, "_tour": t} for r in res if isinstance(r, dict))
            if any(_norm(r.get("name")) == nk for r in all_rows):
                break
        if any(_norm(r.get("name")) == nk for r in all_rows):
            break
    # The exact name, or a search hit that is plausibly the SAME PLAYER — never
    # just the first result (FREEZE_LOG 27: "Zhang Zhizhen" took an unrelated
    # WTA id from all_rows[0]).
    m = (next((r for r in all_rows if _norm(r.get("name")) == nk), None)
         or next((r for r in all_rows if _same_player(name, r.get("name"))), None))
    if m and m.get("id"):
        g = (m.get("gender") or "").upper()
        tour = "WTA" if g == "F" else "ATP" if g == "M" else m.get("_tour") or tour_hint or "ATP"
        found = {"id": str(m["id"]), "tour": tour, "rank": m.get("currentRank")}
    _players[nk] = (time.time(), found)
    return found


async def _context(pid: str, tour: str) -> dict | None:
    hit = _ctx.get(pid)
    if hit and (time.time() - hit[0]) < 2 * 3600:
        return hit[1]
    from .api.sofascore_client import get_player_next_match
    loop = asyncio.get_event_loop()
    ctx = None
    try:
        nm = await loop.run_in_executor(None, get_player_next_match, pid, tour)
        if isinstance(nm, dict) and nm.get("opponent_id"):
            ctx = {"opponent_id": str(nm["opponent_id"]), "surface": nm.get("surface") or "",
                   "tournament": nm.get("tournament") or "",
                   # FREEZE_LOG 26: kept so price_row can check the scheduled
                   # opponent is the row's, and send Sofascore's indoor flag.
                   "opponent_name": nm.get("opponent_name") or "",
                   "indoor": nm.get("indoor"),
                   # FREEZE_LOG 29: the match's start and id, so the pricing is
                   # recorded as a priced play and graded after the match.
                   "start_timestamp": nm.get("start_timestamp"),
                   "event_id": nm.get("event_id")}
    except Exception:  # noqa: BLE001
        ctx = None
    _ctx[pid] = (time.time(), ctx)
    return ctx


def _internal_request():
    """A bare HTTP scope for calling the projection endpoint function in-process.

    prop_calculate took a second argument, the web request, on 2026-10-22
    (slow mode reads its headers), and this module kept calling it with the
    PropRequest alone: every row raised TypeError, was filed as a transient
    failure and retried forever, and from 10/22 to 10/27 the board priced
    nothing — the app showed no tennis projections and the website priced each
    row itself, slowly. An empty request carries no X-Proj-Manual header, so
    slow mode lets it straight through, exactly as before 10/22."""
    from starlette.requests import Request
    return Request({"type": "http", "method": "POST", "path": "/internal/board-pricer",
                    "headers": [], "query_string": b""})


# ── one row ──────────────────────────────────────────────────────────────────
async def price_row(row: dict, record: bool = True, into: dict = None, key: str = None) -> dict:
    """Price one board row through the existing projection endpoint function.
    Returns the record stored in _priced (status priced|failed).

    The goblin/demon pass (FREEZE_LOG 120) calls it with record=False, its own
    dict and key: the same projection call, never a priced play, never in
    _priced. The defaults are the standard path, exactly as before."""
    _store = _priced if into is None else into
    key = key_of(row) if key is None else key
    rec = {"line": row.get("line"), "priced_at": time.time(), "status": "failed"}
    try:
        p = await _resolve(row.get("player", ""), row.get("tour") or "")
        if not p:
            rec["reason"] = "player not found"
            _store[key] = rec
            return rec
        ctx = await _context(p["id"], p["tour"])
        # THE SCHEDULED MATCH MUST BE THE ROW'S MATCH (FREEZE_LOG 26). The
        # context is cached 2h and was never checked against the row, so right
        # after a match the next round was priced against the opponent just
        # beaten. When the names do not share a surname word, the row's own
        # opponent is resolved instead, and the slate's court is used.
        if ctx and row.get("opponent") and not _same_player(ctx.get("opponent_name"), row.get("opponent")):
            ctx = None
        opponent_id = ctx.get("opponent_id") if ctx else None
        surface = (ctx or {}).get("surface") or row.get("surface") or "Hard"
        # The scheduled match's own tournament first: the slate join behind
        # row["tournament"] can fall back to a last-name match and hand a
        # player a namesake's event (FREEZE_LOG 26). The bot uses the same order.
        court = (ctx or {}).get("tournament") or row.get("tournament") or ""
        _indoor = True if (ctx or {}).get("indoor") is True else None
        if not opponent_id:
            o = await _resolve(row.get("opponent", ""), p["tour"], tours=[p["tour"]])
            opponent_id = o["id"] if o else None
        if not opponent_id:
            rec["reason"] = "opponent not found"
            _store[key] = rec
            return rec
        # The endpoint function itself — same cache, same model, same answer.
        from main import prop_calculate, PropRequest
        req = PropRequest(player_id=p["id"], opponent_id=str(opponent_id),
                          player_name=row.get("player", ""), opponent_name=row.get("opponent", ""),
                          tour=p["tour"], surface=surface, court=court,
                          qualifying=("qualif" in court.lower()),
                          prop_type=row.get("prop_type", ""), prop_line=float(row.get("line") or 0),
                          # Sofascore's indoor flag, as the bot sends it — the website
                          # priced Brest, Bergamo, Helsinki, Metz... outdoors.
                          indoor=_indoor,
                          # Every board pricing is a priced play (FREEZE_LOG 29):
                          # recorded and graded for the bias correction. A
                          # goblin/demon pricing is not (record=False, FREEZE_LOG 120).
                          priced_play=bool(record),
                          start_timestamp=((ctx or {}).get("start_timestamp") or None))
        data = await prop_calculate(req, _internal_request())
        if not isinstance(data, dict) or data.get("data_unavailable"):
            rec["reason"] = "data unavailable"
            rec["transient"] = True
            _store[key] = rec
            return rec
        proj = data.get("model_projection")
        if not isinstance(proj, (int, float)):
            rec["reason"] = "no projection"
            _store[key] = rec
            return rec
        line = float(row.get("line") or 0)
        edge = round(float(proj) - line, 1)
        lean = str(data.get("lean") or "").upper()
        if lean not in ("OVER", "UNDER"):
            lean = "OVER" if edge > 0 else "UNDER" if edge < 0 else ""
        if not record:
            # the model's own P(over) at this line, for the over-only display
            _po = next((data.get(k) for k in ("bp_p_over", "fs_p_over", "ptgw_p_over", "p_over")
                        if isinstance(data.get(k), (int, float))), None)
            rec["p_over"] = round(float(_po), 4) if _po is not None else None
            rec["odds_type"] = row.get("odds_type")
        rec.update({
            "status": "priced",
            "projection": round(float(proj), 2),
            "confidence": data.get("confidence") if isinstance(data.get("confidence"), (int, float)) else None,
            "lean": lean, "edge": edge,
            "player_id": p["id"], "opponent_id": str(opponent_id),
            "surface": surface, "tour": p["tour"], "court": court,
        })
        try:
            from . import database as _db
            rec["model_version"] = _db.MODEL_VERSION
        except Exception:  # noqa: BLE001
            pass
        rec.pop("reason", None)
        _store[key] = rec
        return rec
    except Exception as exc:  # noqa: BLE001 — one row must never stop the pass
        # SAID OUT LOUD: a failure that only lived in rec["reason"] hid the
        # 10/22 TypeError for five days. Logged and kept on the status the
        # live board returns (pricer.last_error).
        rec["reason"] = str(exc)[:120]
        rec["transient"] = True
        _store[key] = rec
        _status["last_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
        logger.warning("board pricer: %s %s failed: %s: %s", row.get("player"), row.get("prop_type"),
                       type(exc).__name__, str(exc)[:160])
        return rec


def _due(row: dict, now: float) -> bool:
    rec = _priced.get(key_of(row))
    if not rec:
        return True
    age = now - float(rec.get("priced_at") or 0)
    if rec.get("status") == "priced":
        return age > PRICE_TTL_S
    return age > (600 if rec.get("transient") else FAIL_RETRY_S)


# ── a pass over both books ───────────────────────────────────────────────────
async def run_pass() -> dict:
    if _lock.locked():
        return {"skipped": "pass already running"}
    async with _lock:
        from . import live_board
        loop = asyncio.get_event_loop()
        _status["running"] = True
        _status["last_pass_started"] = time.time()
        rows: list = []
        seen = set()
        for book in ("prizepicks", "underdog"):
            try:
                b = await loop.run_in_executor(None, live_board.live_board, book)
            except Exception as exc:  # noqa: BLE001
                logger.warning("board pricer: %s board unavailable: %s", book, exc)
                continue
            for r in b.get("rows") or []:
                k = key_of(r)
                if k in seen:
                    continue
                seen.add(k)
                rows.append(r)
        now = time.time()
        # Soonest first; a match already under way keeps whatever price it has.
        rows.sort(key=lambda r: (r.get("start_timestamp") or 1e12))
        todo = [r for r in rows if _due(r, now)
                and not ((r.get("start_timestamp") or 0) and (r["start_timestamp"] + 600) < now)]
        todo = todo[:MAX_PER_PASS]
        _status["last_pass_rows"] = len(rows)
        priced = failed = 0
        logger.info("board pricer: pass start — %d rows on the board, %d to price", len(rows), len(todo))
        for i, r in enumerate(todo):
            rec = await price_row(r)
            if rec.get("status") == "priced":
                priced += 1
            else:
                failed += 1
            # Persist often: a redeploy mid-pass must not throw away an hour
            # of priced rows (the first deploy lost its first three).
            if i % 5 == 4:
                persist()
            await asyncio.sleep(GAP_S)
        persist()
        # The goblins and demons, after every standard row (FREEZE_LOG 120).
        if SPECIALS:
            try:
                await _specials_pass(loop)
            except Exception as exc:  # noqa: BLE001 — never costs the standard board
                logger.warning("board pricer: goblin/demon pass failed: %s", str(exc)[:160])
        _status.update({"running": False, "last_pass_finished": time.time(),
                        "last_pass_priced": priced, "last_pass_failed": failed,
                        "priced_total": sum(1 for v in _priced.values() if v.get("status") == "priced")})
        logger.info("board pricer: pass done — priced %d, failed %d, total priced %d",
                    priced, failed, _status["priced_total"])
        return dict(_status)


def _due_special(row: dict, now: float) -> bool:
    rec = _priced_sp.get(special_key(row))
    if not rec:
        return True
    age = now - float(rec.get("priced_at") or 0)
    if rec.get("status") == "priced":
        return age > PRICE_TTL_S
    return age > (600 if rec.get("transient") else FAIL_RETRY_S)


async def _specials_pass(loop) -> dict:
    """Price the PrizePicks goblin/demon rows not priced yet (or priced too
    long ago), soonest start first, through the same endpoint function as the
    standard rows but with priced_play=False (price_row(record=False))."""
    from . import live_board
    b = await loop.run_in_executor(None, live_board.live_specials, "prizepicks")
    rows = list(b.get("rows") or [])
    now = time.time()
    rows.sort(key=lambda r: (r.get("start_timestamp") or 1e12))
    todo = [r for r in rows if _due_special(r, now)
            and not ((r.get("start_timestamp") or 0) and (r["start_timestamp"] + 600) < now)]
    todo = todo[:MAX_SPECIALS_PER_PASS]
    priced = failed = 0
    logger.info("board pricer: goblin/demon pass — %d rows, %d to price", len(rows), len(todo))
    for i, r in enumerate(todo):
        rec = await price_row(r, record=False, into=_priced_sp, key=special_key(r))
        if rec.get("status") == "priced":
            priced += 1
        else:
            failed += 1
        if i % 5 == 4:
            persist_specials()
        await asyncio.sleep(GAP_S)
    if todo:
        persist_specials()
    # forget rows the board no longer lists once they are a day old
    live = {special_key(r) for r in rows}
    for k in [k for k, v in _priced_sp.items()
              if k not in live and now - float(v.get("priced_at") or 0) > 86400]:
        _priced_sp.pop(k, None)
    _status.update({"specials_rows": len(rows), "last_pass_specials_priced": priced,
                    "last_pass_specials_failed": failed,
                    "specials_priced_total": sum(1 for v in _priced_sp.values() if v.get("status") == "priced")})
    return {"rows": len(rows), "priced": priced, "failed": failed}


async def loop_forever() -> None:
    await asyncio.sleep(START_DELAY_S)
    restored = restore()
    if SPECIALS:
        restore_specials()
    logger.info("board pricer: started (interval %ss, gap %ss, restored %d)", INTERVAL_S, GAP_S, restored)
    while True:
        try:
            await run_pass()
        except Exception as exc:  # noqa: BLE001
            logger.exception("board pricer: pass crashed: %s", exc)
            _status["running"] = False
        await asyncio.sleep(INTERVAL_S)


def start() -> None:
    if not ENABLED:
        logger.info("board pricer: disabled (BOARD_PRICER_ENABLED=0)")
        return
    try:
        asyncio.get_event_loop().create_task(loop_forever())
    except Exception as exc:  # noqa: BLE001
        logger.warning("board pricer: could not start: %s", exc)


# ── what the app reads ───────────────────────────────────────────────────────
def merge(rows: list) -> list:
    """Attach the stored price to each live row. `pricing` is one of
    priced | pending | failed | started (match under way, never priced)."""
    now = time.time()
    for r in rows:
        rec = _priced.get(key_of(r))
        started = bool(r.get("start_timestamp")) and (r["start_timestamp"] + 600) < now
        if rec and rec.get("status") == "priced":
            r.update({"projection": rec.get("projection"), "confidence": rec.get("confidence"),
                      "lean": rec.get("lean"), "edge": rec.get("edge"),
                      "player_id": rec.get("player_id"), "opponent_id": rec.get("opponent_id"),
                      "surface_used": rec.get("surface"), "tour": r.get("tour") or rec.get("tour"),
                      "priced_at": rec.get("priced_at"), "pricing": "priced"})
        else:
            r.update({"projection": None, "confidence": None, "lean": "", "edge": None,
                      "player_id": None, "opponent_id": None, "surface_used": None, "priced_at": None,
                      "pricing": "failed" if (rec and not rec.get("transient")) else ("started" if started else "pending")})
    return rows


def merge_specials(rows: list) -> list:
    """The goblin/demon rows with their stored price (FREEZE_LOG 120): the
    same fields as merge(), plus p_over and odds_type."""
    now = time.time()
    for r in rows:
        rec = _priced_sp.get(special_key(r))
        started = bool(r.get("start_timestamp")) and (r["start_timestamp"] + 600) < now
        if rec and rec.get("status") == "priced":
            r.update({"projection": rec.get("projection"), "confidence": rec.get("confidence"),
                      "lean": rec.get("lean"), "edge": rec.get("edge"), "p_over": rec.get("p_over"),
                      "player_id": rec.get("player_id"), "opponent_id": rec.get("opponent_id"),
                      "surface_used": rec.get("surface"), "tour": r.get("tour") or rec.get("tour"),
                      "priced_at": rec.get("priced_at"), "pricing": "priced"})
        else:
            r.update({"projection": None, "confidence": None, "lean": "", "edge": None, "p_over": None,
                      "player_id": None, "opponent_id": None, "surface_used": None, "priced_at": None,
                      "pricing": "failed" if (rec and not rec.get("transient")) else ("started" if started else "pending")})
    return rows


def status() -> dict:
    return dict(_status)
