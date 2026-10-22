"""
Results by MATCHUP LEVEL and prop type — the Monday report's level section
(operator, 2026-10-22: "add a section to the Monday weekly report tracking
results by matchup level and prop type"; FREEZE_LOG 50).

Each side's level is the majority level of his/her matches in the 365 days
up to the latest daily build of src/elo/levels (tour = ATP/WTA, chall =
Challenger / WTA 125, itf), read for the player first: "tour v chall" is a
tour player against a Challenger player. It is the level NOW, not at pick
time — over a 30-day window the two rarely differ, and the report says so.

Two populations, never pooled with each other or across model versions
(operator, 2026-10-15):

  posted   the published record: graded W/L picks, excluded rows left out
           (names are matched to the results corpus, ±2 days, as the Elo
           comparison does — posted picks carry no player ids)
  priced   every play the board priced (src/priced_plays), graded against
           the recorded stat: the lean is P(over) >= 0.5 where the play
           carries one (mixture props), else projection vs line; a stat on
           the line is a push and is left out

Reads the record only; feeds nothing.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.level_report")

LABEL = {2: "tour", 1: "chall", 0: "itf"}
WINDOW_DAYS = 30


def _majority(row) -> str | None:
    if not row or len(row) < 12:
        return None
    c = row[9:12]                      # [itf, chall, tour] in the trailing 365 days
    if not sum(c):
        return None
    return LABEL[max((2, 1, 0), key=lambda k: (c[k], k))]


def _label(players: dict, pid, oid) -> str:
    a, b = _majority(players.get(str(pid))), _majority(players.get(str(oid)))
    if a is None or b is None:
        return "unknown"
    return f"{a} v {b}"


def _cell(d: dict, ver: str, prop: str, lab: str) -> dict:
    return d.setdefault(ver, {}).setdefault(prop, {}).setdefault(lab, {"n": 0, "w": 0})


def _finish(d: dict) -> dict:
    for ver in d.values():
        for prop in ver.values():
            for c in prop.values():
                c["hit_pct"] = round(100.0 * c["w"] / c["n"], 1) if c["n"] else None
                if "err" in c:
                    e = c.pop("err")
                    c["mean_err"] = round(sum(e) / len(e), 3) if e else None
    return d


def weekly(days: int = WINDOW_DAYS) -> dict:
    from . import database as db
    from .elo import compare as _cmp
    from .elo import levels as _lv
    pk = _lv._pkg() or {}
    players = pk.get("players") or {}
    out = {"window_days": int(days), "levels_built_at": pk.get("built_at"),
           "note": "each side's level is its majority level over the 365 days to the latest build, not at pick time"}
    if not players:
        out["error"] = "level package not built"
        return out
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=int(days))

    # ── posted record ───────────────────────────────────────────────────────
    posted = {}
    try:
        picks = [p for p in db.picks_recent(since=since)
                 if p.get("result") in ("W", "L") and not p.get("excluded_from_record")]
        by_pair = _cmp._index_events((since - timedelta(days=2)).strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d"))
        unmatched = 0
        for p in picks:
            ev = _cmp._match_event(p, by_pair, now)
            if ev is None:
                unmatched += 1
                lab = "unknown"
            else:
                home = _cmp._key(p["player"]) == _cmp._key(ev["home_name"])
                pid, oid = (ev["home_id"], ev["away_id"]) if home else (ev["away_id"], ev["home_id"])
                lab = _label(players, pid, oid)
            c = _cell(posted, p.get("model_version") or "pre-a2", p.get("prop_type") or "?", lab)
            c["n"] += 1
            c["w"] += 1 if p["result"] == "W" else 0
        out["posted_graded"] = len(picks)
        out["posted_unmatched"] = unmatched
    except Exception as exc:  # noqa: BLE001
        logger.exception("level report: posted section failed")
        out["posted_error"] = str(exc)[:160]
    out["posted"] = _finish(posted)

    # ── every priced play ───────────────────────────────────────────────────
    priced = {}
    try:
        cut = time.time() - int(days) * 86400
        n = 0
        for r in db.cache_values_with_prefix("pp:", limit=60000):
            if r.get("status") != "graded" or float(r.get("priced_at") or 0) < cut:
                continue
            a, line = r.get("actual"), r.get("line")
            if not isinstance(a, (int, float)) or not isinstance(line, (int, float)) or float(a) == float(line):
                continue
            po, fin = r.get("p_over"), r.get("final")
            if isinstance(po, (int, float)):
                over = po >= 0.5
            elif isinstance(fin, (int, float)) and float(fin) != float(line):
                over = float(fin) > float(line)
            else:
                continue
            c = _cell(priced, r.get("model_version") or "?", r.get("prop_type") or "?",
                      _label(players, r.get("player_id"), r.get("opponent_id")))
            c["n"] += 1
            c["w"] += 1 if (float(a) > float(line)) == over else 0
            if isinstance(r.get("raw"), (int, float)):
                c.setdefault("err", []).append(float(a) - float(r["raw"]))
            n += 1
        out["priced_graded"] = n
    except Exception as exc:  # noqa: BLE001
        logger.exception("level report: priced section failed")
        out["priced_error"] = str(exc)[:160]
    out["priced"] = _finish(priced)
    out["at"] = now.isoformat(timespec="seconds")
    return out
