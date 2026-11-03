"""Every priced NFL line, stored and graded — the backend half of
nfl/pricedlines.py, built the way src/nba_priced.py is (FREEZE_LOG 35).

WHY. Since 2026-09-21 only POSTED plays reach nfl_picks, so the NFL had no
selection-free record for the rebuild to be measured on (FREEZE_LOG 63, the
Phase 0 record: "there is no selection-free record a fix can be measured
on"). Posted picks are chosen where the model sits far from the line, so what
they record is the selection, not the model.

Rows live in the durable cache under "nflpp:{slate}:{book}:{player}:{prop}"
(120 days), one per line: the LATEST pricing before kickoff, with the FIRST
pricing's line, projection and lean kept beside it. A game that has kicked
off is refused, so the row holds the last pre-kickoff price. A settled line is
never reopened. The bot settles pending lines with the posted record's own
rules (nfl/recap.py) and posts the results back. Read per model version,
never pooled (operator, 2026-10-15).
"""
from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.nfl_priced")

PREFIX = "nflpp:"
TTL_S = 120 * 86400


def _et():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001
        return timezone(timedelta(hours=-4))


def _norm(s) -> str:
    import unicodedata as _ud
    return " ".join("".join(c for c in _ud.normalize("NFKD", str(s or "")) if not _ud.combining(c))
                    .lower().replace(".", "").replace("-", " ").split())


def _key(slate, book, player, prop) -> str:
    return f"{PREFIX}{slate}:{book}:{_norm(player)}:{prop}"


def _kick_ts(kickoff) -> float | None:
    """Kickoff as a UTC timestamp. A kickoff with NO ZONE is ET — nflverse's
    games.csv states local Eastern time (the convention nfl/board._et_date
    documents) — so it is never read as UTC, which would refuse the last four
    hours of pre-kickoff pricing on a 1 PM game."""
    if not kickoff:
        return None
    try:
        t = datetime.fromisoformat(str(kickoff).strip().replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=_et())
        return t.timestamp()
    except Exception:  # noqa: BLE001
        return None


def _today_et() -> str:
    return datetime.now(_et()).strftime("%Y-%m-%d")


def record(book: str, slate: str, rows: list) -> int:
    """Upsert the latest pre-kickoff pricing of each line; keep the first beside it."""
    from . import database as db
    now = time.time()
    today = _today_et()
    n = 0
    for r in rows or []:
        try:
            if not r.get("player") or not r.get("prop_type") or r.get("line") is None:
                continue
            kick = _kick_ts(r.get("kickoff"))
            if kick and now >= kick:
                continue                  # kicked off: keep the last pre-kickoff price
            if not kick and str(slate) < today:
                continue                  # no kickoff given, and the game day has passed
            key = _key(slate, book, r["player"], r["prop_type"])
            row = dict(r, book=book, slate_date=str(slate), priced_at=now, status="pending")
            prev = db.cache_get(key)
            if isinstance(prev, dict) and prev.get("first_priced_at"):
                if prev.get("status") not in (None, "pending"):
                    continue              # already settled — never reopen a graded line
                for k in ("first_priced_at", "first_line", "first_projection", "first_lean"):
                    row[k] = prev.get(k)
            else:
                row.update(first_priced_at=now, first_line=r.get("line"),
                           first_projection=r.get("model_projection"), first_lean=r.get("lean"))
            if db.cache_set(key, row, ttl_seconds=TTL_S):
                n += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("nfl priced record failed: %s", str(exc)[:160])
    return n


def pending(limit: int = 4000) -> list:
    """Pending lines whose game day has arrived (ET), each with its key —
    without the drivers document, which grading never reads (apply_grades
    re-reads the stored row)."""
    from . import database as db
    today = _today_et()
    out = []
    for r in db.cache_values_with_prefix(PREFIX, limit=60000):
        if r.get("status") != "pending" or str(r.get("slate_date") or "9999") > today:
            continue
        out.append(dict({k: v for k, v in r.items() if k != "drivers"},
                        key=_key(r.get("slate_date"), r.get("book"), r.get("player"),
                                 r.get("prop_type"))))
        if len(out) >= limit:
            break
    return out


def voids(days: int = 70, limit: int = 4000) -> list:
    """Voided lines of the last `days` (by slate), with their keys — what the
    snap-count regrade re-reads (FREEZE_LOG 82)."""
    from . import database as db
    cut = (datetime.now(_et()) - timedelta(days=days)).strftime("%Y-%m-%d")
    out = []
    for r in db.cache_values_with_prefix(PREFIX, limit=60000):
        if r.get("status") != "void" or str(r.get("slate_date") or "") < cut:
            continue
        out.append(dict({k: v for k, v in r.items() if k != "drivers"},
                        key=_key(r.get("slate_date"), r.get("book"), r.get("player"),
                                 r.get("prop_type"))))
        if len(out) >= limit:
            break
    return out


def apply_grades(results: list, reopen_voids: bool = False) -> int:
    """Settle pending lines. With `reopen_voids` (the snap-count regrade only,
    FREEZE_LOG 82) a VOID line may be settled W / L / PUSH — a player the old
    rule voided who in fact took the field. Nothing else is ever reopened."""
    from . import database as db
    n = 0
    now = time.time()
    for g in results or []:
        try:
            key = str(g.get("key") or "")
            if not key.startswith(PREFIX):
                continue
            row = db.cache_get(key)
            if not isinstance(row, dict):
                continue
            res = str(g.get("result") or "").upper()
            if row.get("status") != "pending":
                if not (reopen_voids and row.get("status") == "void"
                        and res in ("W", "L", "PUSH")):
                    continue
                row["regraded_from"] = "void"
            if res not in ("W", "L", "PUSH", "VOID"):
                continue
            # result / result_value: the nfl_picks names, so a priced line and
            # a posted pick read the same way.
            row.update(status=("void" if res == "VOID" else "graded"), result=res,
                       result_value=g.get("result_value"),
                       volume_actual=g.get("volume_actual"), graded_at=now)
            if db.cache_set(key, row, ttl_seconds=TTL_S):
                n += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("nfl priced grade failed: %s", str(exc)[:160])
    return n


def _band(c) -> str:
    """NFL confidence is the model's P(side) on a 0-1 scale (the board's
    win_prob), banded in five points the way the Phase 0 calibration table
    reads it."""
    if not isinstance(c, (int, float)):
        return "?"
    c = float(c) * 100
    return ("<55" if c < 55 else "55-59" if c < 60 else "60-64" if c < 65
            else "65-69" if c < 70 else "70-74" if c < 75 else "75+")


def summary(version: str = None) -> dict:
    """Per model version (never pooled) and prop: counts, the projection's bias
    and error on every graded line, the lean's hit rate by confidence band and
    by lean, for lines that cleared the board's gates and lines that did not,
    and P(side) against the hit rate with its Brier score and log loss — the
    selection-free numbers the rebuild's acceptance is judged on (Phase 0 §4).
    Posted picks are matched from the record and shown apart."""
    from . import database as db
    rows = db.cache_values_with_prefix(PREFIX, limit=60000)
    posted = set()
    try:
        for p in db.nfl_picks() or []:
            posted.add((str(p.get("slate_date")), str(p.get("book") or ""), _norm(p.get("player")),
                        p.get("prop_type")))
    except Exception:  # noqa: BLE001
        pass
    by: dict = {}
    for r in rows:
        ver = str(r.get("model_version") or "?")
        if version and ver != version:
            continue
        g = by.setdefault(ver, {"counts": {}, "props": {}})
        g["counts"][r.get("status") or "?"] = g["counts"].get(r.get("status") or "?", 0) + 1
        if r.get("status") != "graded" or r.get("result") not in ("W", "L", "PUSH"):
            continue
        pr = g["props"].setdefault(r.get("prop_type"), {
            "n": 0, "err": [], "abs": [], "w": 0, "l": 0, "push": 0, "bands": {},
            "qualified": [0, 0], "unqualified": [0, 0], "posted": [0, 0], "p_side": [],
            "lean": {"OVER": [0, 0, []], "UNDER": [0, 0, []]}})
        pr["n"] += 1
        act = r.get("result_value")
        proj = (r.get("projection_mean") if isinstance(r.get("projection_mean"), (int, float))
                else r.get("model_projection"))
        err = (act - proj) if isinstance(act, (int, float)) and isinstance(proj, (int, float)) else None
        if err is not None:
            pr["err"].append(err)
            pr["abs"].append(abs(err))
        if r["result"] == "PUSH":
            pr["push"] += 1
            continue
        win = 1 if r["result"] == "W" else 0
        pr["w" if win else "l"] += 1
        b = pr["bands"].setdefault(_band(r.get("confidence")), [0, 0])
        b[0] += win
        b[1] += 1
        q = pr["qualified" if r.get("qualified") else "unqualified"]
        q[0] += win
        q[1] += 1
        ln = pr["lean"].get(str(r.get("lean") or "").upper())
        if ln is not None:
            ln[0] += win
            ln[1] += 1
            if err is not None:
                ln[2].append(err)
        if (str(r.get("slate_date")), str(r.get("book") or ""), _norm(r.get("player")),
                r.get("prop_type")) in posted:
            pr["posted"][0] += win
            pr["posted"][1] += 1
        if isinstance(r.get("p_side"), (int, float)):
            pr["p_side"].append((float(r["p_side"]), win))
    out = {}
    for ver, g in by.items():
        props = {}
        for prop, pr in g["props"].items():
            def rate(x):
                return {"hit": round(x[0] / x[1], 3), "n": x[1]} if x[1] else {"n": 0}

            def mean(x):
                return round(sum(x) / len(x), 3) if x else None
            ps = pr["p_side"]
            pside = None
            if ps:
                cl = [(min(max(p, 1e-6), 1 - 1e-6), h) for p, h in ps]
                pside = {"n": len(ps), "mean_p_side": round(sum(p for p, _ in ps) / len(ps), 3),
                         "hit": round(sum(h for _, h in ps) / len(ps), 3),
                         "brier": round(sum((p - h) ** 2 for p, h in ps) / len(ps), 4),
                         "log_loss": round(-sum(h * math.log(p) + (1 - h) * math.log(1 - p)
                                                for p, h in cl) / len(cl), 4)}
            props[prop] = {
                "graded": pr["n"], "W": pr["w"], "L": pr["l"], "push": pr["push"],
                "bias": mean(pr["err"]), "mae": mean(pr["abs"]),
                "hit": round(pr["w"] / (pr["w"] + pr["l"]), 3) if (pr["w"] + pr["l"]) else None,
                "by_confidence": {k: rate(v) for k, v in sorted(pr["bands"].items())},
                "by_lean": {k: dict(rate(v[:2]), bias=mean(v[2])) for k, v in pr["lean"].items()},
                "qualified": rate(pr["qualified"]), "not_qualified": rate(pr["unqualified"]),
                "posted": rate(pr["posted"]),
                "p_side_vs_hit": pside}
        out[ver] = {"counts": g["counts"], "props": props}
    return {"by_version": out, "rows": len(rows),
            "bias": "actual minus projection_mean (model_projection when no mean): "
                    "positive = the model projected LOW"}
