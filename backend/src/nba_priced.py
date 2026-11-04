"""Every priced NBA line, stored and graded — the backend half of
nba/pricedlines.py (operator, 2026-10-19: "grade every priced line nightly").

Rows live in the durable cache under "nbapp:{slate}:{book}:{player}:{prop}"
(120 days), one per line: the LATEST pricing before tip-off, with the FIRST
pricing's line and projection kept beside it. The bot settles them after the
games with the posted record's own rules and posts the results back. Read per
model version, never pooled (operator, 2026-10-15).
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.nba_priced")

PREFIX = "nbapp:"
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


def _tip_ts(tipoff) -> float | None:
    try:
        t = datetime.fromisoformat(str(tipoff).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return t.timestamp()
    except Exception:  # noqa: BLE001
        return None


def record(book: str, slate: str, rows: list) -> int:
    """Upsert the latest pre-tip pricing of each line; keep the first beside it."""
    from . import database as db
    now = time.time()
    n = 0
    for r in rows or []:
        try:
            if not r.get("player") or not r.get("prop") or r.get("line") is None:
                continue
            tip = _tip_ts(r.get("tipoff"))
            if tip and now > tip:
                continue                  # the game has started: keep the last pre-tip price
            key = _key(slate, book, r["player"], r["prop"])
            row = dict(r, book=book, slate_date=str(slate), priced_at=now, status="pending")
            prev = db.cache_get(key)
            if isinstance(prev, dict) and prev.get("first_priced_at"):
                for k in ("first_priced_at", "first_line", "first_projection", "first_lean"):
                    row[k] = prev.get(k)
                if prev.get("status") not in (None, "pending"):
                    continue              # already settled — never reopen a graded line
            else:
                row.update(first_priced_at=now, first_line=r.get("line"),
                           first_projection=r.get("projection"), first_lean=r.get("lean"))
            if db.cache_set(key, row, ttl_seconds=TTL_S):
                n += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("nba priced record failed: %s", str(exc)[:160])
    return n


def pending(limit: int = 4000) -> list:
    """Pending lines whose slate date has arrived (ET), each with its key."""
    from . import database as db
    today = datetime.now(_et()).strftime("%Y-%m-%d")
    out = []
    for r in db.cache_values_with_prefix(PREFIX, limit=60000):
        if r.get("status") != "pending" or str(r.get("slate_date") or "9999") > today:
            continue
        out.append(dict(r, key=_key(r.get("slate_date"), r.get("book"), r.get("player"), r.get("prop")),
                        prop_type=r.get("prop")))
        if len(out) >= limit:
            break
    return out


def apply_grades(results: list) -> int:
    from . import database as db
    n = 0
    now = time.time()
    for g in results or []:
        try:
            key = str(g.get("key") or "")
            if not key.startswith(PREFIX):
                continue
            row = db.cache_get(key)
            if not isinstance(row, dict) or row.get("status") != "pending":
                continue
            res = str(g.get("result") or "").upper()
            if res not in ("W", "L", "PUSH", "VOID"):
                continue
            row.update(status=("void" if res == "VOID" else "graded"), result=res,
                       actual=g.get("actual"), minutes_actual=g.get("minutes_actual"), graded_at=now)
            if db.cache_set(key, row, ttl_seconds=TTL_S):
                n += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("nba priced grade failed: %s", str(exc)[:160])
    return n


_slope_memo: dict = {"at": 0.0, "fits": {}}
SLOPE_TTL_S = 30 * 60


def slope_fits() -> dict:
    """The shadow calibrated-confidence slope per model version (2026.10.22-
    uncapped, FREEZE_LOG 43): logit(P_hit) = k x logit(P_side), fitted by maximum a
    posteriori on that version's graded priced lines with the starting slope as
    the prior mean. {version: {k, n, k_mle, hit, mean_p_side}}. Never pooled
    across versions; nba/calibration.py applies a version's own k once n
    reaches its MIN_SLOPE_LINES. Memoised for SLOPE_TTL_S."""
    import math
    now = time.time()
    if now - _slope_memo["at"] < SLOPE_TTL_S:
        return _slope_memo["fits"]
    _slope_memo["at"] = now
    try:
        from nba import calibration as _cal
        k0, sd0 = float(_cal.START_SLOPE), float(_cal.SLOPE_PRIOR_SD)
    except Exception:  # noqa: BLE001
        k0, sd0 = 0.36, 0.15
    from . import database as db
    by: dict = {}
    for r in db.cache_values_with_prefix(PREFIX, limit=60000):
        if r.get("status") != "graded" or r.get("result") not in ("W", "L"):
            continue
        ps = r.get("p_side")
        if not isinstance(ps, (int, float)) or not 0.5 <= ps < 1.0:
            continue
        p = min(max(float(ps), 1e-6), 1 - 1e-6)
        by.setdefault(str(r.get("model_version") or "?"), []).append(
            (math.log(p / (1 - p)), 1 if r["result"] == "W" else 0, float(ps),
             str(r.get("lean") or "").upper()))
    fits = {}
    for ver, rows in by.items():
        def solve(prior: bool) -> float:
            k = k0
            for _ in range(60):
                g = h = 0.0
                for z, y, *_ in rows:
                    q = 1.0 / (1.0 + math.exp(-k * z))
                    g += (y - q) * z
                    h -= q * (1 - q) * z * z
                if prior:
                    g -= (k - k0) / sd0 ** 2
                    h -= 1.0 / sd0 ** 2
                if h == 0:
                    break
                step = g / h
                k -= step
                if abs(step) < 1e-9:
                    break
            return k

        def side_hit(lean):
            s = [y for _, y, _, ln in rows if ln == lean]
            return {"n": len(s), "hit": round(sum(s) / len(s), 4) if s else None}
        try:
            # The fit is symmetric; the OVER / UNDER split is reported beside it
            # because the 10/21 slate split hard (OVER 46% / UNDER 69%) while
            # 10/20 split the other way — watched, not fitted (FREEZE_LOG 43).
            fits[ver] = {"k": round(solve(True), 4), "k_mle": round(solve(False), 4), "n": len(rows),
                         "hit": round(sum(y for _, y, _, _ in rows) / len(rows), 4),
                         "mean_p_side": round(sum(p for _, _, p, _ in rows) / len(rows), 4),
                         "over": side_hit("OVER"), "under": side_hit("UNDER"),
                         "prior": [k0, sd0]}
        except Exception as exc:  # noqa: BLE001
            logger.warning("nba slope fit failed for %s: %s", ver, str(exc)[:120])
    _slope_memo["fits"] = fits
    return fits


# edge_sd, p_under, p_push, conf_k and p_hit (operator 2026-11-04): what the
# board ranks by besides the framework number, and what reproduces the shown
# calibrated %. edge_sd has been stored on every row all along — it was only
# missing here — so it serves for past lines too; the others arrive from the
# bot's next pricing (nba/pricedlines._row) and are absent on older lines.
ROW_KEYS = ("slate_date", "book", "player", "team", "opponent", "prop", "line", "lean",
            "p_side", "p_over", "p_under", "p_push", "confidence", "confidence_framework",
            "conf_k", "p_hit", "edge", "edge_sd", "projection", "projection_mean", "actual",
            "result", "status", "qualified", "model_version", "tipoff", "minutes", "posted")


def rows(version: str = None, graded_only: bool = True) -> list:
    """Graded priced lines (or every line), trimmed to ROW_KEYS, for offline
    re-ranking backtests (operator 2026-11-03: "lets do a calibrated
    backtest"). Read-only; never pooled — each row carries its model_version."""
    from . import database as db
    out = []
    for r in db.cache_values_with_prefix(PREFIX, limit=60000):
        if version and str(r.get("model_version") or "?") != version:
            continue
        if graded_only and r.get("status") != "graded":
            continue
        out.append({k: r.get(k) for k in ROW_KEYS if k in r})
    return out


def _band(c) -> str:
    if not isinstance(c, (int, float)):
        return "?"
    return "<60" if c < 60 else "60-64" if c < 65 else "65-69" if c < 70 else "70+"


def summary(version: str = None) -> dict:
    """Per model version (never pooled) and prop: counts, the projection's bias
    and error on every graded line, the lean's hit rate by confidence band, for
    lines that cleared the bar and lines that did not, and P(side) against the
    hit rate. Posted picks are matched from the record and shown apart."""
    from . import database as db
    rows = db.cache_values_with_prefix(PREFIX, limit=60000)
    posted = set()
    try:
        for p in db.nba_picks(preseason="all") or []:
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
        pr = g["props"].setdefault(r.get("prop"), {"n": 0, "err": [], "abs": [], "w": 0, "l": 0, "push": 0,
                                                    "bands": {}, "qualified": [0, 0], "unqualified": [0, 0],
                                                    "posted": [0, 0], "p_side": []})
        pr["n"] += 1
        act = r.get("actual")
        proj = r.get("projection_mean") if isinstance(r.get("projection_mean"), (int, float)) else r.get("projection")
        if isinstance(act, (int, float)) and isinstance(proj, (int, float)):
            pr["err"].append(act - proj)
            pr["abs"].append(abs(act - proj))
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
        if (str(r.get("slate_date")), str(r.get("book") or ""), _norm(r.get("player")), r.get("prop")) in posted:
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
            ps = pr["p_side"]
            props[prop] = {
                "graded": pr["n"], "W": pr["w"], "L": pr["l"], "push": pr["push"],
                "bias": round(sum(pr["err"]) / len(pr["err"]), 3) if pr["err"] else None,
                "mae": round(sum(pr["abs"]) / len(pr["abs"]), 3) if pr["abs"] else None,
                "hit": round(pr["w"] / (pr["w"] + pr["l"]), 3) if (pr["w"] + pr["l"]) else None,
                "by_confidence": {k: rate(v) for k, v in sorted(pr["bands"].items())},
                "qualified": rate(pr["qualified"]), "not_qualified": rate(pr["unqualified"]),
                "posted": rate(pr["posted"]),
                "p_side_vs_hit": ({"n": len(ps), "mean_p_side": round(sum(p for p, _ in ps) / len(ps), 3),
                                   "hit": round(sum(h for _, h in ps) / len(ps), 3)} if ps else None)}
        out[ver] = {"counts": g["counts"], "props": props}
    return {"by_version": out, "rows": len(rows)}
