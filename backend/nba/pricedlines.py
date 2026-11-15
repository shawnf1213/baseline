"""
Every priced NBA line, graded — the unselected sample.

OPERATOR, 2026-10-19: "grade every priced line nightly". Tennis moved its bias
correction and calibration onto EVERY priced play the day before (FREEZE_LOG
29, 33) because posted picks are a selection: they are chosen where the model
sits far from the line, so what they record is the selection, not the model.
The NBA side graded only posted picks (nba_picks); nba_board held every priced
line but was replaced each run and never graded.

WHAT THIS DOES. The scheduled scans (the 11:00 board, the 15:00 rescan and the
45-minute website refresh — never a research scan) hand every priced row, with
whether it cleared the bar, to the backend, which keeps the LATEST pricing
before tip-off per (slate, book, player, prop) and the FIRST pricing beside it.
After the games, the resolve loop settles each pending line against the box
score by nba.recap.settle — the posted record's own rules: W / L / PUSH on the
row's own lean, a DNP is a VOID, combos sum their parts — and posts the results
back. Read them with /api/admin/nba_priced (per model version, never pooled).

THE MODEL LIVES HERE, THE STORE IN THE BACKEND — the same division nba/publish.py
explains: the bot holds the season's box scores in memory, the backend serves.
"""

import logging
import os

log = logging.getLogger("baseline.nba.pricedlines")

API_BASE = os.getenv(
    "BASELINE_API_URL", "https://backend-production-84ab.up.railway.app").rstrip("/")
TIMEOUT = 45
MAX_ROWS = 600            # one book's slate prices a few hundred lines
ENABLED = os.getenv("NBA_PRICED_LINES", "1").strip().lower() in ("1", "true", "yes", "on")


def _headers() -> dict:
    t = (os.getenv("BASELINE_SERVICE_TOKEN") or "").strip()
    return {"X-Service-Token": t} if t else {}


def _num(v, nd=4):
    return round(float(v), nd) if isinstance(v, (int, float)) else None


def _fit(r: dict) -> dict:
    """The fitted teammate term's factors on one line; {} when it did not move it."""
    f = (r.get("absences") or {}).get("fitted") or {}
    if not f.get("applied"):
        return {}
    rf = f.get("rate_factors") or {}
    return {"m": _num(f.get("minutes_factor")),
            **{s: _num(rf.get(s)) for s in ("pts", "reb", "ast", "fg3m", "nba_fantasy_pts")},
            "mates": [f"{m.get('name')}:{m.get('state')}" for m in (f.get("mates") or [])][:6]}


def _mu(r: dict) -> dict:
    """The position term's factors and the shadow head-to-head on one line
    (2026.10.31-matchup); {} before the tag."""
    m = r.get("position_defence") or {}
    if not isinstance(m, dict) or not m:
        return {}
    f, h = m.get("factors") or {}, m.get("h2h") or {}
    return {"applied": bool(m.get("applied")), "pos": m.get("position") or "",
            **{s: _num(f.get(s)) for s in ("pts", "reb", "ast", "fg3m", "nba_fantasy_pts")},
            "h2h_n": int(h.get("n") or 0),
            "h2h": {s: _num(v, 3) for s, v in (h.get("ratio") or {}).items()},
            "h2h_shrunk": {s: _num(v) for s, v in (h.get("shrunk") or {}).items()}}


def _row(r: dict) -> dict:
    """What a graded line needs to be read later, and nothing it does not."""
    from . import versions as _v
    lean = str(r.get("lean") or "").upper()
    po, pu = r.get("p_over"), r.get("p_under")
    if not isinstance(pu, (int, float)) and isinstance(po, (int, float)):
        pu = 1.0 - po
    p_side = po if lean == "OVER" else pu if lean == "UNDER" else None
    return {
        "player": r.get("player"), "team": r.get("team") or "",
        "opponent": r.get("opponent") or "", "prop": r.get("prop"),
        "line": _num(r.get("line"), 2), "lean": lean,
        "projection": _num(r.get("projection"), 3),
        "projection_mean": _num(r.get("projection_mean"), 3),
        "fair_line": _num(r.get("fair_line"), 3),
        "p_over": _num(r.get("p_over")), "p_side": _num(p_side),
        "edge": _num(r.get("edge"), 3), "edge_sd": _num(r.get("edge_sd"), 3),
        "confidence": _num(r.get("confidence"), 1),
        # WHAT THE BOARD RANKS BY, AND HOW THE SHOWN NUMBER WAS MADE (operator
        # 2026-11-04). Since 2026.11.03-calibrated `confidence` is the
        # calibrated chance; the board still qualifies and ranks by the
        # framework's number (board._rank_key: confidence_framework, then
        # edge_sd). Without it a graded line cannot be re-ranked the way the
        # board ranked it — the 11/04 calibrated-ranking backtest could not
        # rebuild the live arm on 11.03 rows. p_under / p_push and the slope
        # (conf_k) with its unrounded result (p_hit) make the shown % exactly
        # reproducible: calibrated_p(p_side, p_push, k). Logged only — nothing
        # here is read by the board.
        "confidence_framework": _num(r.get("confidence_framework"), 1),
        "p_under": _num(pu), "p_push": _num(r.get("p_push")),
        "conf_k": _num((r.get("conf_shadow") or {}).get("k")),
        "p_hit": _num((r.get("conf_shadow") or {}).get("p_hit")),
        "minutes": _num(r.get("minutes"), 2), "rotation": r.get("rotation") or "",
        # The minutes derivation, so every graded line can be read for the
        # minutes error with and without each term (2026.10.27): the usage
        # blend, what the minutes model made of it, the teammate-absence
        # factor applied on top, and this season's role.
        "minutes_base": _num(r.get("minutes_base"), 2),
        "minutes_components": r.get("minutes_components") or {},
        "minutes_absence_factor": _num((r.get("absences") or {}).get("minutes_factor")
                                       if (r.get("absences") or {}).get("applied") else 1.0),
        "minutes_role": ((r.get("minutes_role") or {}).get("role") or ""),
        "minutes_prev": _num(r.get("minutes_prev"), 2),
        # The opponent's absences at his position (2026.10.27-opponent-absences).
        "opp_absent_delta": _num((r.get("opponent_absences") or {}).get("delta"), 3),
        "opp_absent_out": list((r.get("opponent_absences") or {}).get("out") or [])[:6],
        # The league-wide teammate term (2026.10.28-absence-fit): its minutes
        # and per-minute factors on this line, so the pre-registered read can
        # take the error with and without it on the same graded lines.
        "absence_fit": _fit(r),
        # Position defence and the shadow H2H (2026.10.31-matchup): the read
        # divides the factors back out, and tests H2H on live lines.
        "position_defence": _mu(r),
        # Role flux tonight (2026.11.15-role-flux): "promotion" / "demotion" / "".
        "role_flux": ((r.get("role_flux") or {}).get("kind") or "") if isinstance(r.get("role_flux"), dict) else "",
        "qualified": bool(r.get("qualified")),
        "early_season": bool(r.get("early_season")),
        "games_current": r.get("games_current"),
        "prior_season_only": bool(r.get("prior_season_only")),
        "availability": r.get("availability") or "",
        "tipoff": str(r.get("tipoff") or ""),
        "model_version": r.get("model_version") or _v.MODEL_VERSION,
    }


def record(rows: list, book: str, slate: str) -> int:
    """Send one scan's priced lines to the backend. Returns rows written;
    0 on any failure — a recording failure never costs a board."""
    if not ENABLED:
        return 0
    import requests
    try:
        rows = [r for r in (rows or []) if not r.get("preseason") and r.get("player")
                and r.get("prop") and isinstance(r.get("line"), (int, float))]
        if not rows:
            return 0
        payload = {"book": book, "slate_date": str(slate),
                   "rows": [_row(r) for r in rows[:MAX_ROWS]]}
        resp = requests.post(f"{API_BASE}/api/nba/priced", json=payload,
                             headers=_headers(), timeout=TIMEOUT)
        resp.raise_for_status()
        n = int((resp.json() or {}).get("written") or 0)
        log.info("nba priced lines: %d of %d recorded (%s %s)", n, len(rows), book, slate)
        return n
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba priced lines: record failed (%s %s): %s", book, slate,
                    str(exc)[:200])
        return 0


def grade(season: int = None, commit: bool = True) -> dict:
    """Settle every pending priced line whose game is published. Never raises."""
    out = {"pending": 0, "graded": 0, "void": 0, "waiting": 0}
    if not ENABLED:
        return out
    import requests
    from . import recap as _recap
    try:
        resp = requests.get(f"{API_BASE}/api/nba/priced/pending",
                            headers=_headers(), timeout=TIMEOUT)
        resp.raise_for_status()
        rows = (resp.json() or {}).get("rows") or []
        out["pending"] = len(rows)
        if not rows:
            return out
        df, _season = _recap.load_frame(season)
        if not len(df):
            out["waiting"] = len(rows)
            return out
        today = _recap.et_today()
        results = []
        for p in rows:
            res, actual, mins = _recap.settle(p, df, today)
            if res is None:
                out["waiting"] += 1
                continue
            results.append({"key": p.get("key"), "result": res, "actual": actual,
                            "minutes_actual": mins})
            out["void" if res == "VOID" else "graded"] += 1
        if commit and results:
            for i in range(0, len(results), 500):
                requests.post(f"{API_BASE}/api/nba/priced/grade",
                              json={"results": results[i:i + 500]},
                              headers=_headers(), timeout=TIMEOUT).raise_for_status()
        if results:
            log.warning("nba priced lines: graded %d, void %d, still waiting %d",
                        out["graded"], out["void"], out["waiting"])
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba priced lines: grading failed: %s", str(exc)[:200])
        out["error"] = str(exc)[:200]
        return out
