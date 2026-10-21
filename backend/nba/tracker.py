"""
NBA live availability tracker — status changes between the board and tip-off.

OPERATOR, 2026-10-16 (priority 7 of the NBA rebuild): "On game days, poll
injury and status sources on the approved schedule, store every status
change, re-run affected projections, and DM me when a posted pick's player
or a key teammate changes status. Add a confirmed-starters check 30 minutes
before tipoff where a source allows it."

THE SCHEDULE (from the Entry 19 brief, approved with the rebuild): on a
game day the injury feed is read every 30 minutes until two hours before
the first tip-off, then every 10 minutes until the last tip-off, and the
watch ends 30 minutes after it. No games, no polling. The feed is one
request, through the proxy, so a full game day costs about 60 reads.

WHAT COUNTS AS A CHANGE. Each read is classified per player for the slate
through nba.availability (out / doubtful / questionable / probable /
available), and a change is a different classification OR a different ESPN
status word or detail, OR a player newly listed or no longer listed. Every
change is stored on the backend (nba_status_events) with the time it was
seen, the source, whether it touched a posted play, and when the alert went
out, so the Monday log can report change-to-alert timing.

WHAT GETS ALERTED. A change to a posted play's own player, or to a teammate
on the same team whose status crosses the out/doubtful line (a "key"
teammate in the only sense the data supports: his absence is what the
teammate-history term reads). The affected plays are re-priced on the new
report and the alert carries old and new projection, lean and minutes.

CONFIRMED STARTERS. Thirty minutes before each tip-off ESPN's game summary
is read once; when it carries starter flags, a posted player who is not
among them (or is missing from the roster) is alerted. When it carries no
flags the check logs that no lineup was published and does nothing — the
source does not always allow it, and the brief says so.

THE FIRST READ AFTER A RESTART SEEDS SILENTLY, as nba.line_monitor does:
a redeploy must not re-announce the morning's report as news.

Everything here that touches the network or the bot is injected or
wrapped, so the comparison logic is testable without either. Rule 2.
"""

import datetime as _dt
import logging
import os
import time

log = logging.getLogger("baseline.nba.tracker")

POLL_FAR_SECS = int(os.getenv("NBA_TRACKER_FAR_SECS", str(30 * 60)) or 30 * 60)
POLL_NEAR_SECS = int(os.getenv("NBA_TRACKER_NEAR_SECS", str(10 * 60)) or 10 * 60)
NEAR_WINDOW_SECS = 2 * 3600          # "within two hours of a tip-off"
AFTER_LAST_TIP_SECS = 30 * 60        # watch ends half an hour after the last tip
STARTERS_BEFORE_SECS = 30 * 60       # the confirmed-starters check
# A teammate's change matters to a posted play when it crosses this line.
KEY_STATUSES = ("out", "doubtful")

STATE = {
    "last_inj": None, "last_poll_at": None, "seeded": False, "slate": None,
    "polls_today": 0, "changes_today": 0, "alerts_today": 0,
    "starters_checked": set(),
}


def _parse_ts(ts) -> float:
    """ISO tip-off -> epoch seconds. None when unparseable."""
    try:
        s = str(ts).replace("Z", "+00:00")
        d = _dt.datetime.fromisoformat(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=_dt.timezone.utc)
        return d.timestamp()
    except Exception:  # noqa: BLE001
        return None


def schedule_state(now: float, tipoffs: list) -> dict:
    """Where the day stands: {phase, interval, first_tip, last_tip}.

    phase: "idle" (no games or the watch is over), "far" (30-minute reads),
    "near" (10-minute reads, inside two hours of a tip-off until the last
    tip plus 30 minutes).
    """
    tips = sorted(t for t in (_parse_ts(x) for x in tipoffs or []) if t)
    if not tips:
        return {"phase": "idle", "interval": None, "first_tip": None, "last_tip": None}
    first, last = tips[0], tips[-1]
    if now > last + AFTER_LAST_TIP_SECS:
        return {"phase": "idle", "interval": None, "first_tip": first, "last_tip": last}
    near = any(t - NEAR_WINDOW_SECS <= now <= t + AFTER_LAST_TIP_SECS for t in tips) \
        or now >= first - NEAR_WINDOW_SECS
    return {"phase": "near" if near else "far",
            "interval": POLL_NEAR_SECS if near else POLL_FAR_SECS,
            "first_tip": first, "last_tip": last}


def due(now: float, last_poll_at, state: dict) -> bool:
    if state.get("phase") == "idle":
        return False
    if last_poll_at is None:
        return True
    return (now - last_poll_at) >= (state.get("interval") or POLL_FAR_SECS)


def classify_all(inj: dict, slate_date: str) -> dict:
    """{norm name: {status, raw, detail, team, name, return_date}} for a read."""
    from . import availability as _av
    out = {}
    for key, e in (inj or {}).items():
        av = _av.classify(e, slate_date)
        out[key] = {"status": av.get("status"), "raw": e.get("status") or "",
                    "detail": e.get("detail") or "", "team": e.get("team") or "",
                    "name": e.get("name") or key, "return_date": e.get("return_date"),
                    "note": av.get("note") or ""}
    return out


def diff(prev: dict, cur: dict) -> list:
    """Status changes between two classified reads. Pure."""
    changes = []
    for key in sorted(set(prev) | set(cur)):
        a, b = prev.get(key), cur.get(key)
        if a is None and b is not None:
            changes.append({"key": key, "name": b["name"], "team": b["team"],
                            "old_status": None, "new_status": b["status"],
                            "old_raw": "", "new_raw": b["raw"], "detail": b["detail"],
                            "kind": "listed"})
        elif a is not None and b is None:
            changes.append({"key": key, "name": a["name"], "team": a["team"],
                            "old_status": a["status"], "new_status": None,
                            "old_raw": a["raw"], "new_raw": "", "detail": a["detail"],
                            "kind": "cleared"})
        elif a["status"] != b["status"]:
            changes.append({"key": key, "name": b["name"], "team": b["team"] or a["team"],
                            "old_status": a["status"], "new_status": b["status"],
                            "old_raw": a["raw"], "new_raw": b["raw"], "detail": b["detail"],
                            "kind": "changed"})
        elif a["raw"] != b["raw"] or a["detail"] != b["detail"]:
            # ESPN edited the entry (a new comment, a moved return date) without
            # moving him across a line. Stored, never alerted — measured on the
            # first watched slate (2026-10-16): "available→available" edits
            # were a third of the changes seen.
            changes.append({"key": key, "name": b["name"], "team": b["team"] or a["team"],
                            "old_status": a["status"], "new_status": b["status"],
                            "old_raw": a["raw"], "new_raw": b["raw"], "detail": b["detail"],
                            "kind": "updated"})
    return changes


def material(ch: dict) -> bool:
    """Does a change move a player across an availability line? Only these
    alert; every change is stored."""
    if ch.get("kind") == "updated":
        return False
    if ch.get("kind") == "listed":
        return ch.get("new_status") is not None
    if ch.get("kind") == "cleared":
        return ch.get("old_status") is not None
    return ch.get("old_status") != ch.get("new_status")


def affected(changes: list, posted: list) -> list:
    """Which posted plays a set of changes touches, and why.

    posted: [{player, team, prop, line, lean, book, projection, minutes}].
    Returns [{play, change, why}] where why is "own" or "teammate".
    """
    from . import client as _c
    out = []
    for p in posted or []:
        pk = _c._norm_name(p.get("player") or "")
        pt = _c.normalize_team(p.get("team") or "")
        for ch in changes:
            if not material(ch):
                continue
            if ch["key"] == pk:
                out.append({"play": p, "change": ch, "why": "own"})
            elif pt and _c.normalize_team(ch.get("team") or "") == pt:
                crosses = ((ch["old_status"] in KEY_STATUSES) !=
                           (ch["new_status"] in KEY_STATUSES))
                if crosses:
                    out.append({"play": p, "change": ch, "why": "teammate"})
    return out


def reprice(play: dict, inj: dict, games: list, season: int = None,
            slate: str = None) -> dict:
    """Re-run one posted play's projection on the new report. {} on failure.

    A player the report now rules out gets no number — the board would not
    price him either — so the alert says "off the board" rather than
    printing a projection for someone who is not playing."""
    from . import props as _props, board as _b, availability as _av
    try:
        idx = _b._team_index(games or [])
        game = _b._game_for(play.get("team"), idx) or None
        av = _av.status_for(inj, play.get("player"), play.get("team"),
                            slate or (game or {}).get("tipoff"))
        if av.get("status") in _av.UNAVAILABLE:
            return {"skipped": True,
                    "reason": f"listed {av['status'].upper()} — off the board, no projection"}
        r = _props.project(play.get("player"), play.get("prop"),
                           line=play.get("line"), game=game, season=season, inj=inj)
        if not r or r.get("skipped"):
            return {"skipped": True, "reason": (r or {}).get("reason") or "no projection"}
        return {"projection": r.get("projection"), "lean": r.get("lean"),
                "minutes": r.get("minutes"), "confidence": r.get("confidence"),
                "availability": r.get("availability"), "absences": (r.get("absences") or {}).get("basis")}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba tracker reprice failed for %s: %s", play.get("player"), str(exc)[:120])
        return {}


def _iso(ts: float) -> str:
    return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).isoformat(timespec="seconds")


def _rerun_view(play: dict, rp: dict):
    """The re-run, as the card shows it: old and new number, lean, minutes."""
    if not rp:
        return None
    if rp.get("skipped"):
        return {"skipped": True, "reason": rp.get("reason") or "not priced"}
    old_lean, new_lean = (play.get("lean") or "").upper(), (rp.get("lean") or "").upper()
    return {"projection_old": play.get("projection"), "projection": rp.get("projection"),
            "lean_old": old_lean, "lean": new_lean,
            "flipped": bool(old_lean and new_lean and old_lean != new_lean),
            "minutes_old": play.get("minutes"), "minutes": rp.get("minutes"),
            "confidence": rp.get("confidence")}


def build_update(hits_by_book: dict, repriced: dict, slate: str, seen_at: float) -> dict:
    """ONE update for a read, both books together, GROUPED BY PLAY (operator,
    2026-10-21: "admin alert needs to be cleaned up"). The old alert was one
    text message per book with one line per (play, change), so a play read
    the same way on both books, or touched by four teammates at once, was
    printed four or eight times over. The same dict feeds the admin card
    (nba.post.build_tracker_embed) and the website's NBA updates tab."""
    from .props import PROP_LABEL
    plays = {}
    for book, hits in (hits_by_book or {}).items():
        for it in hits:
            p, ch = it["play"], it["change"]
            lean = (p.get("lean") or "").upper()
            k = (p.get("player"), p.get("prop"), p.get("line"), lean)
            e = plays.setdefault(k, {
                "player": p.get("player"), "team": p.get("team"), "prop": p.get("prop"),
                "label": PROP_LABEL.get(p.get("prop"), p.get("prop") or ""),
                "line": p.get("line"), "lean": lean, "books": [], "changes": [],
                "rerun": _rerun_view(p, repriced.get((p.get("player"), p.get("prop"), p.get("line"))))})
            if book not in e["books"]:
                e["books"].append(book)
            c = {"name": ch.get("name"), "why": it["why"],
                 "old": ch.get("old_status") or "available", "new": ch.get("new_status") or "available",
                 "detail": ch.get("detail") or ""}
            if c not in e["changes"]:
                e["changes"].append(c)
    # His own status first, then teammates; plays in the order they were posted.
    for e in plays.values():
        e["changes"].sort(key=lambda c: c["why"] != "own")
    return {"kind": "status", "slate": slate, "seen_at": _iso(seen_at),
            "plays": list(plays.values())}


def lineup_update(flagged: list, slate: str, seen_at: float) -> dict:
    """The confirmed-starters check as an update, in the same shape."""
    from .props import PROP_LABEL
    plays = {}
    for f in flagged or []:
        p = f["play"]
        lean = (p.get("lean") or "").upper()
        k = (p.get("player"), p.get("prop"), p.get("line"), lean)
        e = plays.setdefault(k, {
            "player": p.get("player"), "team": p.get("team"), "prop": p.get("prop"),
            "label": PROP_LABEL.get(p.get("prop"), p.get("prop") or ""),
            "line": p.get("line"), "lean": lean, "books": [], "rerun": None,
            "lineup": f["status"]})
        if p.get("book") and p["book"] not in e["books"]:
            e["books"].append(p["book"])
    return {"kind": "lineup", "slate": slate, "seen_at": _iso(seen_at),
            "plays": list(plays.values())}


def starters_for_game(game_id: str) -> dict:
    """ESPN game summary -> {norm name: starter bool} when lineups carry
    starter flags; {} when none are published (or on any failure)."""
    from . import client as _c
    try:
        from core import proxy as _px
        r = _px.get(f"{_c.ESPN}/summary", "nba", params={"event": str(game_id)},
                    headers=_c._ESPN_HEADERS, timeout=_c.TIMEOUT)
        if r is None:
            return {}
        r.raise_for_status()
        d = r.json() or {}
        out, any_flag = {}, False
        for side in d.get("rosters") or []:
            for ent in side.get("roster") or []:
                ath = ent.get("athlete") or {}
                nm = ath.get("displayName") or ""
                if not nm:
                    continue
                st = bool(ent.get("starter"))
                any_flag = any_flag or st
                out[_c._norm_name(nm)] = st
        return out if any_flag else {}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba tracker starters failed for %s: %s", game_id, str(exc)[:120])
        return {}


def starters_check(posted: list, games: list, now: float) -> list:
    """Posted plays whose game tips within STARTERS_BEFORE_SECS and whose
    player is not a confirmed starter when a lineup is published.
    Returns [{play, status}] with status 'not_starting' or 'missing'."""
    from . import client as _c, board as _b
    out = []
    idx = _b._team_index(games or [])
    by_game = {}
    for p in posted or []:
        g = _b._game_for(p.get("team"), idx) or {}
        tip = _parse_ts(g.get("tipoff"))
        gid = g.get("game_id")
        if not gid or not tip or not (0 <= tip - now <= STARTERS_BEFORE_SECS):
            continue
        if gid in STATE["starters_checked"]:
            continue
        by_game.setdefault(gid, []).append(p)
    for gid, plays in by_game.items():
        st = starters_for_game(gid)
        STATE["starters_checked"].add(gid)
        if not st:
            log.info("nba tracker: no lineup published yet for game %s (%d posted play(s))",
                     gid, len(plays))
            continue
        for p in plays:
            k = _c._norm_name(p.get("player") or "")
            if k not in st:
                out.append({"play": p, "status": "missing"})
            elif not st[k] and float(p.get("minutes") or 0) >= 28:
                out.append({"play": p, "status": "not_starting"})
        log.info("nba tracker: lineup read for game %s — %d starter flag(s), %d posted play(s) checked",
                 gid, sum(1 for v in st.values() if v), len(plays))
    return out


def summary(days: int = 30) -> dict:
    """Alert timing for the weekly log, from the stored events."""
    from . import store as _store
    try:
        d = _store._get("/api/nba/tracker/summary", {"days": days}) or {}
        return d if d else {"n": 0, "note": "no tracker summary from the backend"}
    except Exception as exc:  # noqa: BLE001
        return {"n": 0, "note": f"tracker summary failed: {str(exc)[:80]}"}


def record_events(changes: list, slate: str, seen_at: float, affected_keys: set,
                  alerted_at=None, tip_at=None) -> int:
    """Persist a read's changes to the backend. Returns rows written."""
    from . import store as _store
    if not changes:
        return 0
    rows = []
    for ch in changes:
        rows.append({
            "sport": "nba", "slate_date": slate, "player": ch.get("name"),
            "team": ch.get("team"), "old_status": ch.get("old_status"),
            "new_status": ch.get("new_status"), "old_raw": ch.get("old_raw"),
            "new_raw": ch.get("new_raw"), "detail": ch.get("detail"),
            "kind": ch.get("kind"), "source": "espn",
            "seen_at": _dt.datetime.fromtimestamp(seen_at, _dt.timezone.utc).isoformat(),
            "posted_affected": 1 if ch.get("key") in affected_keys else 0,
            "alerted_at": (_dt.datetime.fromtimestamp(alerted_at, _dt.timezone.utc).isoformat()
                           if alerted_at and ch.get("key") in affected_keys else None),
            "tip_at": tip_at,
        })
    try:
        d = _store._post("/api/nba/tracker/events", {"events": rows}) or {}
        return int(d.get("written") or 0)
    except Exception as exc:  # noqa: BLE001
        log.warning("nba tracker: could not store %d event(s): %s", len(rows), str(exc)[:120])
        return 0


def tick(now: float, slate: str, games: list, posted_by_book: dict,
         fetch_injuries, season: int = None) -> dict:
    """One tracker pass. Pure apart from the injected fetch and the backend
    writes. Returns {polled, changes, affected, update, starters} for the
    bot: `update` is the one grouped update for this read (build_update), or
    None when no posted play was touched. Never raises.
    """
    out = {"polled": False, "changes": [], "affected": [], "update": None,
           "starters": [], "phase": None}
    try:
        tips = [g.get("tipoff") for g in (games or [])]
        st = schedule_state(now, tips)
        out["phase"] = st["phase"]
        if STATE.get("slate") != slate:
            STATE.update({"slate": slate, "last_inj": None, "last_poll_at": None,
                          "seeded": False, "polls_today": 0, "changes_today": 0,
                          "alerts_today": 0, "starters_checked": set()})
        if not due(now, STATE.get("last_poll_at"), st):
            return out
        inj = fetch_injuries() or {}
        STATE["last_poll_at"] = now
        STATE["polls_today"] += 1
        out["polled"] = True
        if not inj:
            log.warning("nba tracker: injury read came back empty — nothing compared")
            return out
        cur = classify_all(inj, slate)
        prev = STATE.get("last_inj")
        STATE["last_inj"] = cur
        if prev is None:
            STATE["seeded"] = True
            log.info("nba tracker: seeded with %d listed player(s) for %s (%s phase, every %ss)",
                     len(cur), slate, st["phase"], st["interval"])
            return out
        changes = diff(prev, cur)
        out["changes"] = changes
        if not changes:
            log.info("nba tracker: read %d — no status changes (%d listed)",
                     STATE["polls_today"], len(cur))
            return out
        STATE["changes_today"] += len(changes)
        _mat = [c for c in changes if material(c)]
        _upd = len(changes) - len(_mat)
        log.warning("nba tracker: %d status change(s)%s: %s", len(_mat),
                    f" (+{_upd} entry edit(s) stored, not alerted)" if _upd else "",
                    "; ".join(f"{c['name']} {c['old_status'] or 'available'}→{c['new_status'] or 'available'}"
                              for c in _mat)[:800] or "none material")
        affected_keys = set()
        alerted_at = None
        from . import availability as _av, client as _c
        hits_by_book, repriced = {}, {}
        for book, posted in (posted_by_book or {}).items():
            hits = affected(changes, posted)
            # A PLAY WHOSE OWN PLAYER IS ALREADY OUT IS ALREADY OFF. Every
            # later teammate change re-ran it only to print "listed OUT — not
            # priced" again (LaMelo Ball, 10/16: four alerts after his own).
            # His own change still alerts, once, when it happens.
            hits = [it for it in hits if it["why"] == "own"
                    or (cur.get(_c._norm_name(it["play"].get("player") or "")) or {}).get("status")
                    not in _av.UNAVAILABLE]
            if not hits:
                continue
            for it in hits:
                p = it["play"]
                key = (p.get("player"), p.get("prop"), p.get("line"))
                if key not in repriced:
                    repriced[key] = reprice(p, inj, games, season, slate=slate)
                affected_keys.add(it["change"]["key"])
            hits_by_book[book] = hits
            out["affected"].extend(hits)
        if hits_by_book:
            out["update"] = build_update(hits_by_book, repriced, slate, now)
            alerted_at = now
            STATE["alerts_today"] += 1
        first_tip = st.get("first_tip")
        record_events(changes, slate, now, affected_keys, alerted_at=alerted_at,
                      tip_at=(_dt.datetime.fromtimestamp(first_tip, _dt.timezone.utc).isoformat()
                              if first_tip else None))
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba tracker tick failed: %s", exc)
        return out
