"""
Every priced NFL line, graded — the unselected sample.

THE NBA'S RECORD, FOR THE NFL (FREEZE_LOG 35; the Phase 0 plan,
docs/signals/nfl-rework-phase0-2026-10-25.md, "Phase 1 — Measurement first").
Since 2026-09-21 only POSTED plays reach nfl_picks, and posted plays are chosen
where the model sits far from the line, so what they record is the selection,
not the model — the Phase 0 record had nothing else to read, and the rebuild
needs a selection-free record per model version to be judged on.

WHAT THIS DOES. The scheduled scans (the 45-minute website refresh in
nfl/publish.py, and the Discord boards in bot.py when they run — never a
research scan) hand every priced row, with whether it cleared the board's
gates, to the backend. The backend (src/nfl_priced.py) keeps the LATEST pricing
before kickoff per (slate, book, player, prop) and the FIRST pricing beside it,
and refuses a game that has kicked off. After the games, the resolve pass
settles each pending line against nflverse's weekly stats by settle() — the
posted record's own rules from nfl/recap.py: W / L / PUSH on the row's own
lean, a DNP is a VOID, an unpublished game waits — and posts the results back.
Read them with /api/admin/nfl_priced (per model version, never pooled).

EVERY ROW, OR NONE. The rows come from nfl/board.py's LAST_SCAN (all_rows()),
the handoff nba/board.py makes. While the board does not expose them nothing is
recorded: the rows scan_board returns are only the ones that cleared the
gates, and recording those alone would make this a selection again.

THE MODEL LIVES HERE, THE STORE IN THE BACKEND — the same division nfl/publish.py
explains: the bot holds the season's frames in memory, the backend serves.
"""

import logging
import os

log = logging.getLogger("baseline.nfl.pricedlines")

API_BASE = os.getenv(
    "BASELINE_API_URL", "https://backend-production-84ab.up.railway.app").rstrip("/")
TIMEOUT = 45
# Rows per POST. A full Sunday prices a few hundred lines per book; chunked
# rather than cut, because a truncated record is a selected one.
CHUNK = 400
ENABLED = os.getenv("NFL_PRICED_LINES", "1").strip().lower() in ("1", "true", "yes", "on")
# GRADING ASKS FOR WEEKLY STATS AT MOST THIS OLD (seconds) — the NBA grader's
# rule (FREEZE_LOG 37), passed only once nfl/client.load accepts it; see _fresh.
GRADE_MAX_AGE = int(os.getenv("NFL_GRADE_MAX_AGE", "600") or 600)

_WARNED: set = set()      # books already warned about a board without all_rows


def _headers() -> dict:
    t = (os.getenv("BASELINE_SERVICE_TOKEN") or "").strip()
    return {"X-Service-Token": t} if t else {}


def _num(v, nd=4):
    return round(float(v), nd) if isinstance(v, (int, float)) else None


def _kickoff_utc(kickoff) -> str:
    """The kickoff as an ISO timestamp WITH its zone, in UTC. A zoneless
    kickoff (nflverse's games.csv, the schedule fallback) is Eastern time —
    nfl/board._et_date's rule — so the backend's has-it-started test can
    never read a 1 PM game as 9 AM."""
    import datetime as _dt
    if not kickoff:
        return ""
    txt = str(kickoff).strip()
    try:
        t = _dt.datetime.fromisoformat(txt.replace("Z", "+00:00"))
    except ValueError:
        return txt
    if t.tzinfo is None:
        try:
            from zoneinfo import ZoneInfo
            t = t.replace(tzinfo=ZoneInfo("America/New_York"))
        except Exception:  # noqa: BLE001
            t = t.replace(tzinfo=_dt.timezone(_dt.timedelta(hours=-4)))
    return t.astimezone(_dt.timezone.utc).isoformat()


def _row(r: dict, slate: str) -> dict:
    """What a graded line needs to be read later: the nfl_picks fields, the
    probabilities, the gates, the game and the same drivers JSON a posted pick
    stores (store._drivers_json)."""
    from . import versions as _v
    from .store import _drivers_json, game_season_week
    lean = str(r.get("lean") or "").upper()
    po, pu = r.get("p_over"), r.get("p_under")
    if not isinstance(pu, (int, float)) and isinstance(po, (int, float)):
        pu = 1.0 - po
    p_side = po if lean == "OVER" else pu if lean == "UNDER" else None
    # THE GAME'S WEEK, NOT THE CLOCK'S — the store.py fix, applied here too.
    season, week = game_season_week(r, slate)
    return {
        "player": r.get("player"), "team": r.get("team") or "",
        "opponent": r.get("opponent") or "",
        "position": r.get("position") or r.get("board_position") or "",
        "prop_type": r.get("prop"), "line": _num(r.get("line"), 2), "lean": lean,
        # The published number (the fair line since 2026-10-12) and the mean.
        "model_projection": _num(r.get("projection"), 3),
        "projection_mean": _num(r.get("projection_mean"), 3),
        "fair_line": _num(r.get("fair_line"), 3),
        "p_over": _num(po), "p_under": _num(pu), "p_side": _num(p_side),
        # The board's win_prob — what nfl_picks.confidence stores.
        "confidence": _num(r.get("win_prob")),
        "edge": _num(r.get("edge"), 3), "edge_sd": _num(r.get("edge_sd"), 3),
        "qualified": bool(r.get("qualified")),
        "usage_window": r.get("window") or "",
        "prior_season_only": bool(r.get("prior_season_only")),
        "script_applied": bool(r.get("script_applied")),
        "kickoff": _kickoff_utc(r.get("kickoff")),
        "game_id": str(r.get("game_id") or ""),
        "season": season, "week": week,
        "model_version": r.get("model_version") or _v.MODEL_VERSION,
        # v2 (FREEZE_LOG 64): the uncalibrated P(over), the market-anchored
        # confidence, v1's projection on the same line, and why a row was held
        # — what the paired v1/v2 and confidence reads are built from.
        "p_over_raw": _num(r.get("p_over_raw")),
        "conf_market": _num(r.get("conf_market")),
        "projection_prev": _num(r.get("projection_prev"), 3),
        "hold": (r.get("hold") or "")[:120],
        "injury_status": r.get("injury_status") or "",
        "drivers": _drivers_json(r),
    }


def all_rows(book: str):
    """Every row the last scan of `book` priced, before any filter, each
    flagged `qualified` — nfl/board.py's LAST_SCAN[book]["all_rows"], the
    handoff nba/board.py makes for nba.pricedlines. None while the board does
    not expose it."""
    try:
        from . import board as _b
    except Exception:  # noqa: BLE001 — Rule 2
        return None
    ls = getattr(_b, "LAST_SCAN", None)
    if not isinstance(ls, dict):
        return None
    got = (ls.get(book) or {}).get("all_rows")
    return list(got) if isinstance(got, list) else None


def record(rows, book: str, slate) -> int:
    """Send one scan's priced lines to the backend, each filed under its own
    game day (the ET date it is played — publish._slate_of; `slate` for a row
    with no kickoff). Returns rows written; 0 on any failure — a recording
    failure never costs a board or the website refresh.

    rows=None means the board did not hand over its pre-filter rows (see
    all_rows): nothing is recorded, and that is said once per book."""
    if not ENABLED:
        return 0
    if rows is None:
        if book not in _WARNED:
            _WARNED.add(book)
            log.warning("nfl priced lines (%s): nfl/board.py exposes no LAST_SCAN "
                        "all_rows, so nothing is recorded — the rows a scan returns "
                        "are only the ones that cleared the gates, and recording "
                        "those alone would make the every-line record a selection "
                        "again", book)
        return 0
    import requests
    from .publish import _slate_of
    rows = [r for r in rows if r.get("player") and r.get("prop") and not r.get("skipped")
            and isinstance(r.get("line"), (int, float))]
    if not rows:
        return 0
    by: dict = {}
    for r in rows:
        by.setdefault(_slate_of(r, slate), []).append(r)
    n = 0
    for sd in sorted(by):
        # ONE GAME DAY'S FAILURE NEVER COSTS ANOTHER'S.
        try:
            recs = [_row(r, sd) for r in by[sd]]
            for i in range(0, len(recs), CHUNK):
                resp = requests.post(f"{API_BASE}/api/nfl/priced",
                                     json={"book": book, "slate_date": sd,
                                           "rows": recs[i:i + CHUNK]},
                                     headers=_headers(), timeout=TIMEOUT)
                resp.raise_for_status()
                n += int((resp.json() or {}).get("written") or 0)
        except Exception as exc:  # noqa: BLE001 — Rule 2
            log.warning("nfl priced lines: record failed (%s %s): %s", book, sd,
                        str(exc)[:200])
    log.info("nfl priced lines: %d of %d recorded (%s %s)", n, len(rows), book,
             ", ".join(sorted(by)))
    return n


def _fresh(load) -> dict:
    """{"max_age": GRADE_MAX_AGE} when client.load accepts one, else {}.

    THE NBA GRADER READS FRESH BOX SCORES (FREEZE_LOG 37): its cache lasted as
    long as the grading interval, so each pass read its own last pass's copy.
    nfl/client.load has no max_age yet, so until it does this grader reads
    the copy the scans keep (NFL_CACHE_TTL, 6 hours) — the same copy
    recap.resolve reads. A stale copy delays a grade and cannot misgrade one:
    the team test keeps a game that is not in the copy pending."""
    try:
        import inspect
        return {"max_age": GRADE_MAX_AGE} if "max_age" in inspect.signature(load).parameters else {}
    except (TypeError, ValueError):
        return {}


def load_frame(season: int = None):
    """The season's weekly stats for settle(): (frame, season). The posted
    grader's own source — client.load("stats_player_week", season)."""
    from . import client as _c
    season = season or _c.current_season()
    return _c.load("stats_player_week", season, **_fresh(_c.load)), season


def _volume(row):
    """The volume he actually had — targets, carries, pass attempts: the
    priced record's minutes_actual, because the rebuild's central error is
    volume (Phase 0 §1)."""
    out = {}
    for c in ("targets", "carries", "attempts"):
        try:
            v = row.get(c)
            if v is not None and v == v:
                out[c] = float(v)
        except (TypeError, ValueError):
            continue
    return out or None


def _season_of(df):
    """The season a weekly-stats frame is for (its own column), else the current."""
    try:
        if "season" in df.columns and len(df):
            return int(df["season"].iloc[0])
    except Exception:  # noqa: BLE001
        pass
    from . import client as _c
    return _c.current_season()


def settle(p: dict, df, wk: int = None):
    """One priced line against the weekly stats, by recap.resolve()'s rules
    exactly: (result, actual, volume) with result W / L / PUSH / VOID, or
    (None, None, None) while the game is not published.

    REUSED, NOT REWRITTEN. recap.RESULT_COL picks the stat, recap._played is
    the involvement test (a DNP is a VOID, never a zero) and recap.grade
    settles W / L / PUSH. The inactive-vs-unpublished TEAM test is inline in
    resolve() rather than a function, so it is carried here line for line,
    and tests/test_nfl_priced.py runs resolve() and this on the same rows and
    fails the moment the two disagree. p carries player, prop_type, line,
    lean, team and week; wk is resolve()'s fallback for a row with no week.
    """
    from . import recap as _recap
    from .client import normalize_team as _nt
    col = ("player_display_name" if "player_display_name" in df.columns
           else "player_name")
    _TEAM_COL = next((x for x in ("team", "recent_team", "team_abbr")
                      if x in df.columns), None)
    stat = _recap.RESULT_COL.get(p.get("prop_type"))
    if not stat or stat not in df.columns:
        return None, None, None
    _wk = p.get("week") or wk
    m = df[(df[col].astype(str) == p.get("player")) & (df["week"] == _wk)]
    if not len(m):
        # No row: inactive, or his game is not published yet. HIS TEAM IS THE
        # TEST (recap.resolve — Cade Stover, Puka Nacua): team rows that week
        # and none for him is a VOID; no team rows is still pending.
        _team = _nt(str(p.get("team") or "").strip())
        if not _team and _TEAM_COL and _TEAM_COL in df.columns:
            _prior = df[df[col].astype(str) == p.get("player")]
            _team = _nt(str(_prior.iloc[-1][_TEAM_COL])) if len(_prior) else ""
        _published = False
        if _team and _TEAM_COL and _TEAM_COL in df.columns:
            _wkrows = df[df["week"] == _wk]
            _published = bool(len(
                _wkrows[_wkrows[_TEAM_COL].astype(str).map(_nt) == _team]))
        if not _published:
            return None, None, None
        # Took a snap and recorded nothing (FREEZE_LOG 82): a zero, not a void.
        if _recap.snap_participation(p.get("player"), _team, _wk, p.get("season")
                                     or _season_of(df)):
            res = _recap.grade(p.get("lean"), p.get("line"), 0.0)
            return res, 0.0, None
        return "VOID", None, None
    r = m.iloc[0]
    if not _recap._played(r):
        _rt = p.get("team") or (r.get(_TEAM_COL) if _TEAM_COL else None)
        if _recap.snap_participation(p.get("player"), _rt, _wk, p.get("season")
                                     or _season_of(df)):
            actual = float(r[stat]) if r[stat] == r[stat] else 0.0
            return _recap.grade(p.get("lean"), p.get("line"), actual), actual, _volume(r)
        return "VOID", None, None
    actual = float(r[stat]) if r[stat] == r[stat] else None
    res = _recap.grade(p.get("lean"), p.get("line"), actual)
    if res == "PENDING":
        return None, None, None
    return res, actual, _volume(r)


def regrade_voids(days: int = 70, commit: bool = True) -> dict:
    """The snap-count regrade (FREEZE_LOG 82) for priced lines: every voided
    line re-settled by settle()'s current rules; a line whose player took a
    snap is posted back W / L / PUSH through /api/nfl/priced/regrade."""
    out = {"checked": 0, "regraded": 0, "still_void": 0}
    if not ENABLED:
        return out
    import requests
    from . import client as _c
    try:
        resp = requests.get(f"{API_BASE}/api/nfl/priced/voids", params={"days": days},
                            headers=_headers(), timeout=TIMEOUT)
        resp.raise_for_status()
        rows = (resp.json() or {}).get("rows") or []
        out["checked"] = len(rows)
        frames, results = {}, []
        wk = _c.current_week()
        for p in rows:
            s = int(p.get("season") or _c.current_season())
            if s not in frames:
                frames[s] = load_frame(s)[0]
            df = frames[s]
            if not len(df):
                continue
            res, actual, vol = settle(p, df, wk)
            if res in ("W", "L", "PUSH"):
                results.append({"key": p.get("key"), "result": res, "result_value": actual,
                                "volume_actual": vol})
            else:
                out["still_void"] += 1
        out["regraded"] = len(results)
        if commit and results:
            for i in range(0, len(results), 500):
                requests.post(f"{API_BASE}/api/nfl/priced/regrade",
                              json={"results": results[i:i + 500]},
                              headers=_headers(), timeout=TIMEOUT).raise_for_status()
        log.warning("nfl priced lines: void regrade %s", out)
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nfl priced lines: void regrade failed: %s", str(exc)[:200])
        out["error"] = str(exc)[:200]
        return out


def grade(season: int = None, commit: bool = True) -> dict:
    """Settle every pending priced line whose game is published. Never raises."""
    out = {"pending": 0, "graded": 0, "void": 0, "waiting": 0}
    if not ENABLED:
        return out
    import requests
    from . import client as _c
    try:
        resp = requests.get(f"{API_BASE}/api/nfl/priced/pending",
                            headers=_headers(), timeout=TIMEOUT)
        resp.raise_for_status()
        rows = (resp.json() or {}).get("rows") or []
        out["pending"] = len(rows)
        if not rows:
            return out
        wk = _c.current_week()            # resolve()'s fallback for a row with no week
        frames: dict = {}
        results = []
        for p in rows:
            s = int(season or p.get("season") or _c.current_season())
            if s not in frames:
                frames[s] = load_frame(s)[0]
            df = frames[s]
            if not len(df):
                out["waiting"] += 1
                continue
            res, actual, vol = settle(p, df, wk)
            if res is None:
                out["waiting"] += 1
                continue
            results.append({"key": p.get("key"), "result": res, "result_value": actual,
                            "volume_actual": vol})
            out["void" if res == "VOID" else "graded"] += 1
        if commit and results:
            for i in range(0, len(results), 500):
                requests.post(f"{API_BASE}/api/nfl/priced/grade",
                              json={"results": results[i:i + 500]},
                              headers=_headers(), timeout=TIMEOUT).raise_for_status()
        if results:
            log.warning("nfl priced lines: graded %d, void %d, still waiting %d",
                        out["graded"], out["void"], out["waiting"])
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nfl priced lines: grading failed: %s", str(exc)[:200])
        out["error"] = str(exc)[:200]
        return out
