"""
NBA pick persistence — a thin client over the backend's durable results API.

STORED IN A SEPARATE TABLE, THE SAME WAY NFL AND MLB ARE. Tennis writes picks
through /api/results/*; this is the same arrangement against /api/nba/results/*,
which reads and writes `nba_picks` in the SAME database.

NOT a `sport` column on the tennis table, and this is deliberate — nfl/store.py
puts it plainly: "one shared table is how a filter gets forgotten and an NFL row
lands in the public tennis record." MLB drew the line in the same place with
mlb_picks, NFL with nfl_picks, and NBA does not get to be the exception. The
record is the product; a cross-sport leak into it is not a display bug.

DEGRADES, NEVER RAISES. With the backend unreachable every function here returns
an empty result and the board still scans and still posts. A missing record must
cost the recap, never the board.
"""

import json as _json
import logging
import os

log = logging.getLogger("baseline.nba.store")

API_BASE = os.getenv(
    "BASELINE_API_URL", "https://backend-production-84ab.up.railway.app"
).rstrip("/")

LOG_TIMEOUT = 20
READ_TIMEOUT = 25


def _svc_headers() -> dict:
    """X-Service-Token for every backend call — see core/service_token.py."""
    t = (os.getenv("BASELINE_SERVICE_TOKEN") or "").strip()
    return {"X-Service-Token": t} if t else {}


def _post(path: str, payload: dict, timeout: int = LOG_TIMEOUT):
    import requests
    try:
        r = requests.post(f"{API_BASE}{path}", json=payload, timeout=timeout,
                          headers=_svc_headers())
        r.raise_for_status()
        return r.json() or {}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba store POST %s failed: %s", path, str(exc)[:160])
        return {}


def _get(path: str, params: dict = None, timeout: int = READ_TIMEOUT):
    import requests
    try:
        r = requests.get(f"{API_BASE}{path}", params=params or None,
                         timeout=timeout, headers=_svc_headers())
        r.raise_for_status()
        return r.json() or {}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba store GET %s failed: %s", path, str(exc)[:160])
        return {}


def available() -> bool:
    """Is the durable store reachable AND connected to its database?"""
    d = _get("/api/nba/results/record", {"since_days": 1})
    return bool(d.get("ready"))


# THE DRIVERS DOCUMENT IS NEVER CUT MID-DOCUMENT (2026-11-07, FREEZE_LOG 89).
# It was sliced at 4,000 characters, and once the absences block joined it
# (10/29) nearly every posted pick's drivers were unparseable JSON: the recap
# could not read the list's "single" tag and showed the whole list as slips
# (operator: "nba recaps posting slips that did not post"). The column is
# unbounded; the cap only keeps a runaway row small. Over it, the bulkiest
# blocks go first (named in "_shed"), then everything but the scalars —
# nfl/store._drivers_json made the same fix.
DRIVERS_MAX = 16000
_DRIVERS_SHED = ("absences", "projection_by_version", "per_stat")


def _drivers_json(d: dict) -> str:
    """`d` as JSON no longer than DRIVERS_MAX that always parses."""
    s = _json.dumps(d, default=str)
    shed = []
    for k in _DRIVERS_SHED:
        if len(s) <= DRIVERS_MAX:
            break
        if k in d:
            d = {kk: vv for kk, vv in d.items() if kk != k}
            shed.append(k)
            s = _json.dumps({**d, "_shed": shed}, default=str)
    if len(s) > DRIVERS_MAX:
        s = _json.dumps({"_truncated": True, **{k: v for k, v in d.items()
                                                if v is None or isinstance(v, (bool, int, float, str))}},
                        default=str)
    return s


def log_board(rows: list, book: str, slate_date: str, star_player=None,
              shadow: bool = True, season=None, preseason: bool = False) -> int:
    """Persist a posted board. Returns rows written; 0 when unavailable.

    The backend dedupes on (book, slate_date, player, prop_type), so a retry or
    a second post of the same board cannot double-count a play into the record
    — and a 3pm rescan that re-posts an 11am play keeps the 11am line.

    `preseason` (or a row's own preseason flag) stores the pick with
    preseason=1: graded like any other, recapped in the NBA channels, and
    hidden from the website and the app, which ask for the record without it
    (operator, 2026-10-08: Discord-only, for stat tracking).
    """
    if not rows:
        return 0
    try:
        from . import client as _c
        season = season or _c.current_season()
        payload = [{
            "book": book, "slate_date": slate_date,
            "player": r.get("player"), "team": r.get("team") or "",
            "opponent": r.get("opponent") or "",
            "prop_type": r.get("prop"), "line": r.get("line"),
            "model_projection": r.get("projection"), "lean": r.get("lean"),
            "confidence": r.get("confidence"), "edge": r.get("edge"),
            "is_star": 1 if r.get("player") == star_player else 0,
            "usage_window": r.get("window") or "",
            "prior_season_only": 1 if r.get("prior_season_only") else 0,
            "shadow": 1 if shadow else 0,
            "preseason": 1 if (preseason or r.get("preseason")) else 0,
            "season": season,
            # ── THE REBUILD'S COLUMNS (operator, 2026-10-16) ────────────────
            # Which build priced it, what the build before would have said,
            # the NBA.com id, the injury-report word and the minutes the
            # number was built on (graded against actual minutes later).
            "player_id": r.get("player_id"),
            "model_version": r.get("model_version"),
            "prev_model_version": r.get("prev_model_version"),
            "projection_prev": r.get("projection_prev"),
            "availability": r.get("availability") or None,
            "minutes_proj": r.get("minutes"),
            # THE MODEL'S INPUTS, KEPT — the same decision nfl/store.py made
            # after measuring that rush_yards over-projected while receptions
            # under-projected, and only the drivers could say whether the volume
            # term or the rate term was at fault. Here the equivalent question
            # is minutes versus per-minute rate, and it will be asked.
            "drivers": _drivers_json({
                # Slip or single (FREEZE_LOG 82) — the recap reads it. First,
                # so it leads the document whatever follows.
                "post_kind": r.get("post_kind"),
                # model_projection is the fair line since 2026-10-12; the
                # expected value rides here for any mean-based analysis.
                "projection_mean": r.get("projection_mean"),
                "minutes": r.get("minutes"),
                "minutes_cv": r.get("minutes_cv"),
                "rotation": r.get("rotation"),
                "preseason": bool(r.get("preseason")),
                "pre_games": r.get("pre_games"),
                "pre_minutes": r.get("pre_minutes"),
                "rates_window": r.get("rates_window"),
                "pace_factor": r.get("pace_factor"),
                "usage_vacuum": r.get("usage_vacuum"),
                "back_to_back": r.get("back_to_back"),
                "components": r.get("components"),
                "per_stat": r.get("drivers"),
                "evr": r.get("evr"), "cap_tag": r.get("cap_tag"),
                # The calibration's inputs (item 8): the fit reads these.
                "evr_scaled": r.get("evr_scaled"),
                "confidence_raw_total": r.get("confidence_raw_total"),
                "confidence_raw": r.get("confidence_raw"),
                # FREEZE_LOG 82: `confidence` is the calibrated chance shown;
                # the framework's number that chose the play rides here.
                "confidence_framework": r.get("confidence_framework"),
                "calibration": r.get("calibration"),
                # The calibrated chance of hitting, in shadow (2026.10.22).
                "conf_shadow": r.get("conf_shadow"),
                "win_prob": r.get("win_prob"),
                "availability_detail": r.get("availability_detail"),
                "lean_prev": r.get("lean_prev"),
                "confidence_prev": r.get("confidence_prev"),
                "minutes_prev": r.get("minutes_prev"),
                "projection_by_version": r.get("projection_by_version"),
                "rest": r.get("rest"),
                # The minutes derivation and the market term (items 3, 5).
                "minutes_base": r.get("minutes_base"),
                "minutes_basis": r.get("minutes_basis"),
                "minutes_components": r.get("minutes_components"),
                "market_factor": r.get("market_factor"),
                "market_basis": r.get("market_basis"),
                "spread_home": r.get("spread_home"), "total": r.get("total"),
                # The early-season blend (2026.10.16-early-season).
                "early_season": r.get("early_season"),
                "games_current": r.get("games_current"),
                "prior_games": r.get("prior_games"),
                "moved": r.get("moved"),
                "minutes_current": r.get("minutes_current"),
                "minutes_prior": r.get("minutes_prior"),
                "absences": r.get("absences"),
            }),
        } for r in rows if r.get("player")]
        d = _post("/api/nba/results/log", {"picks": payload})
        n = int(d.get("written") or 0)
        log.info("nba store: logged %d of %d pick(s) for %s %s",
                 n, len(payload), book, slate_date)
        return n
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba store log_board failed: %s", exc)
        return 0


def pending(book: str = None, slate_date: str = None) -> list:
    rows = _get("/api/nba/results/pending").get("pending") or []
    if book:
        rows = [r for r in rows if r.get("book") == book]
    if slate_date:
        rows = [r for r in rows if r.get("slate_date") == slate_date]
    return rows


def update_result(pick_id, result: str, value=None, minutes=None) -> bool:
    """Grade one pick. `minutes` is the minutes he actually played, stored
    beside the minutes the projection assumed (operator, 2026-10-16: "track
    projected versus actual minutes for every game")."""
    payload = {"pick_id": pick_id, "result": result, "value": value}
    if isinstance(minutes, (int, float)):
        payload["minutes_actual"] = float(minutes)
    d = _post("/api/nba/results/update", payload)
    return bool(d.get("ok"))


def picks_for(slate_date: str = None, book: str = None,
              since_days: int = None, preseason=None) -> list:
    """The record. `preseason`: None -> regular-season picks only (what the
    website and the app read), "1" -> preseason picks only, "all" -> both."""
    params = {}
    if slate_date:
        params["slate_date"] = slate_date
    if book:
        params["book"] = book
    if since_days:
        params["since_days"] = since_days
    if preseason is not None:
        params["preseason"] = str(preseason)
    return _get("/api/nba/results/record", params).get("picks") or []


def summary() -> dict:
    d = _get("/api/nba/results/record")
    picks = d.get("picks") or []
    out = {"available": bool(d.get("ready")), "api": API_BASE,
           "total": len(picks)}
    for res in ("PENDING", "W", "L", "PUSH", "VOID"):
        out[res] = sum(1 for p in picks if (p.get("result") or "PENDING") == res)
    return out
