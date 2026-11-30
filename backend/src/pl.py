"""A member's own P/L — the plays they took from the boards (operator,
2026-10-19: "a tab that allows users to track their P/L based on the plays
they take using the optimizer on the website").

AN ENTRY is what the member actually placed: one to eight legs (each a line
from our boards, with the side THEY took), the book, the kind of entry, the
stake and the payout multiplier their app showed. Private to the signed-in
identity (database.PlEntry.user_key) and erased with the account.

LEGS GRADE THEMSELVES from what Baseline already grades — never from a feed
fetched for this:
  NBA     every priced line, settled nightly (src/nba_priced, FREEZE_LOG 35),
          then the posted record;
  tennis  every priced play (src/priced_plays, FREEZE_LOG 29) — the actual
          stat for that player, prop and match;
  NFL     the posted record only (unposted NFL lines are not graded anywhere),
          so the member marks those legs.
A leg is graded at the MEMBER'S line and side: W, L, PUSH on an exact line,
VOID when the player did not play.

THE ENTRY SETTLES BY THE BOOK'S PLAIN RULE where the rule is plain — any lost
leg loses a power or single entry; every leg won pays stake x multiplier.
Everything else (a void or push inside the entry, any flex) goes to REVIEW:
the books' reduced-entry tables move, so the member enters what their app
actually paid, in one tap. Manual settlement always wins over auto.
"""
from __future__ import annotations

import json
import logging
import time
import unicodedata
from datetime import datetime, timezone

logger = logging.getLogger("baseline.pl")

MAX_LEGS = 8
SPORTS = ("tennis", "nba", "nfl")
BOOKS = ("prizepicks", "underdog", "other")
TYPES = ("power", "flex", "single")
FINAL = ("won", "lost", "refunded", "settled")
OPEN = ("open", "review")
_tennis_cache = {"at": 0.0, "idx": None}


# ── identity ─────────────────────────────────────────────────────────────────
def user_key(req) -> str | None:
    """'discord:<id>' / 'email:<address>' / 'iap:<purchase>' for the request's
    session, or None."""
    try:
        from . import discord_auth
        tok = req.headers.get("authorization", "").replace("Bearer ", "").strip()
        data = discord_auth.read_session(tok) if tok else None
        sub = str((data or {}).get("sub") or "").strip()
        if not sub or sub == "state":
            return None
        kind = (data.get("k") or "discord").strip().lower()
        if kind == "iap":   # an App Store purchase with no account (FREEZE_LOG 121)
            return f"iap:{sub}"
        return f"email:{sub.lower()}" if kind == "email" else f"discord:{sub}"
    except Exception:  # noqa: BLE001
        return None


def _norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return " ".join(s.replace(".", "").replace("-", " ").replace("'", "").split())


def _num(v, lo=None, hi=None):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x != x:                                   # NaN
        return None
    if lo is not None and x < lo:
        return None
    if hi is not None and x > hi:
        return None
    return x


def _clean_leg(l) -> dict | None:
    if not isinstance(l, dict):
        return None
    sport = str(l.get("sport") or "").lower()
    side = str(l.get("side") or "").upper()
    line = _num(l.get("line"), 0, 10000)
    player = str(l.get("player") or "").strip()[:80]
    if sport not in SPORTS or side not in ("OVER", "UNDER") or line is None or not player:
        return None
    st = _num(l.get("start_ts"), 0, 4e9)
    return {
        "sport": sport, "player": player,
        "opponent": str(l.get("opponent") or "")[:80], "team": str(l.get("team") or "")[:12],
        "prop": str(l.get("prop") or l.get("prop_key") or "")[:40],
        "prop_key": str(l.get("prop_key") or l.get("prop") or "")[:40],
        "line": line, "side": side,
        "slate_date": str(l.get("slate_date") or "")[:10],
        "start_ts": int(st) if st else None,
        "projection": _num(l.get("projection")), "confidence": _num(l.get("confidence")),
        "result": None, "actual": None, "graded_by": None,
    }


def _played_at(legs: list, created_at) -> str | None:
    """When the entry's games were played: the latest leg start, or the latest
    slate date, else when it was logged. This orders the P/L curve and the
    period filters, not settled_at, because a leg is graded when the member
    next opens the tab, so every entry graded on one visit settles at the
    same instant."""
    at = []
    for l in legs:
        if not isinstance(l, dict):
            continue
        if l.get("start_ts"):
            try:
                at.append(datetime.fromtimestamp(float(l["start_ts"]), timezone.utc).isoformat())
            except (TypeError, ValueError, OverflowError, OSError):
                pass
        if l.get("slate_date"):
            at.append(f"{l['slate_date']}T23:59:00+00:00")
    if at:
        return max(at)
    return created_at.isoformat() if created_at else None


def _row(r) -> dict:
    try:
        legs = json.loads(r.legs or "[]")
    except Exception:  # noqa: BLE001
        legs = []
    sports = {l.get("sport") for l in legs if isinstance(l, dict)}
    return {
        "id": r.id, "book": r.book, "entry_type": r.entry_type,
        "stake": r.stake, "payout_mult": r.payout_mult, "legs": legs,
        "sport": (sports.pop() if len(sports) == 1 else "mixed"),
        "status": r.status, "payout": r.payout, "pnl": r.pnl,
        "settled_by": r.settled_by or "", "notes": r.notes or "",
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "settled_at": r.settled_at.isoformat() if r.settled_at else None,
        "played_at": _played_at(legs, r.created_at),
    }


# ── create / update / delete ─────────────────────────────────────────────────
def create(user: str, p: dict) -> dict:
    from . import database as db
    legs = [x for x in (_clean_leg(l) for l in (p.get("legs") or [])[:MAX_LEGS]) if x]
    stake = _num(p.get("stake"), 0.01, 100000)
    mult = _num(p.get("payout_mult"), 1.0, 2000)
    if not legs or stake is None or mult is None:
        raise ValueError("an entry needs at least one leg, a stake and a payout multiplier")
    book = str(p.get("book") or "prizepicks").lower()
    etype = str(p.get("entry_type") or "power").lower()
    with db._session() as s:
        r = db.PlEntry(user_key=user, book=book if book in BOOKS else "other",
                       entry_type=etype if etype in TYPES else "power",
                       stake=round(stake, 2), payout_mult=round(mult, 3),
                       legs=json.dumps(legs), status="open",
                       notes=str(p.get("notes") or "")[:200])
        s.add(r)
        s.commit()
        s.refresh(r)
        return _row(r)


def _finalise(r, outcome: str, payout=None, by: str = "manual") -> None:
    if outcome == "won":
        pay = r.stake * r.payout_mult
    elif outcome == "lost":
        pay = 0.0
    elif outcome == "refunded":
        pay = r.stake
    else:                                         # "settled" with an entered payout
        pay = float(payout)
    r.status, r.payout = outcome, round(pay, 2)
    r.pnl = round(pay - r.stake, 2)
    r.settled_at = datetime.now(timezone.utc)
    r.settled_by = by


def update(user: str, entry_id: int, p: dict) -> dict | None:
    """action: settle (outcome won|lost|refunded|payout [+ payout]), reopen,
    leg (index + result W|L|PUSH|VOID|null), or edit (stake, payout_mult, notes)."""
    from . import database as db
    with db._session() as s:
        r = s.query(db.PlEntry).filter(db.PlEntry.id == int(entry_id),
                                        db.PlEntry.user_key == user).first()
        if r is None:
            return None
        action = str(p.get("action") or "edit").lower()
        if action == "settle":
            outcome = str(p.get("outcome") or "").lower()
            if outcome == "payout":
                pay = _num(p.get("payout"), 0, 10_000_000)
                if pay is None:
                    raise ValueError("enter the payout your app showed")
                _finalise(r, "settled", pay)
            elif outcome in ("won", "lost", "refunded"):
                _finalise(r, outcome)
            else:
                raise ValueError("outcome must be won, lost, refunded or payout")
        elif action == "reopen":
            r.status, r.payout, r.pnl, r.settled_at, r.settled_by = "open", None, None, None, ""
        elif action == "leg":
            legs = json.loads(r.legs or "[]")
            i = int(p.get("index", -1))
            res = p.get("result")
            res = str(res).upper() if res is not None else None
            if not (0 <= i < len(legs)) or res not in (None, "W", "L", "PUSH", "VOID"):
                raise ValueError("bad leg or result")
            legs[i].update(result=res, graded_by=("manual" if res else None))
            r.legs = json.dumps(legs)
            if r.settled_by != "manual":
                r.status, r.payout, r.pnl, r.settled_at, r.settled_by = "open", None, None, None, ""
        else:
            if r.status in FINAL:
                raise ValueError("reopen a settled entry before editing it")
            st = _num(p.get("stake"), 0.01, 100000) if "stake" in p else r.stake
            mu = _num(p.get("payout_mult"), 1.0, 2000) if "payout_mult" in p else r.payout_mult
            if st is None or mu is None:
                raise ValueError("bad stake or multiplier")
            r.stake, r.payout_mult = round(st, 2), round(mu, 3)
            if "notes" in p:
                r.notes = str(p.get("notes") or "")[:200]
        r.updated_at = datetime.now(timezone.utc)
        _auto_status(r)
        s.commit()
        s.refresh(r)
        return _row(r)


def delete(user: str, entry_id: int) -> bool:
    from . import database as db
    with db._session() as s:
        n = s.query(db.PlEntry).filter(db.PlEntry.id == int(entry_id),
                                        db.PlEntry.user_key == user).delete(synchronize_session=False)
        s.commit()
        return bool(n)


# ── grading ──────────────────────────────────────────────────────────────────
def _grade(side: str, line: float, actual: float) -> str:
    if actual == line:
        return "PUSH"
    return "W" if (actual > line) == (side == "OVER") else "L"


def _tennis_index() -> dict:
    """{(player, prop): [(start_ts, status, actual)]} from every priced play —
    rebuilt at most every five minutes."""
    now = time.time()
    if _tennis_cache["idx"] is not None and now - _tennis_cache["at"] < 300:
        return _tennis_cache["idx"]
    from . import database as db
    from .priced_plays import PREFIX
    idx: dict = {}
    for r in db.cache_values_with_prefix(PREFIX, limit=60000):
        idx.setdefault((_norm(r.get("player")), r.get("prop_type")), []).append(
            (float(r.get("start_ts") or 0), r.get("status"), r.get("actual")))
    _tennis_cache.update(at=now, idx=idx)
    return idx


def _tennis_actual(leg: dict):
    rows = _tennis_index().get((_norm(leg["player"]), leg.get("prop_key")), [])
    target = leg.get("start_ts")
    if not target and leg.get("slate_date"):
        try:
            target = datetime.fromisoformat(leg["slate_date"] + "T18:00:00+00:00").timestamp()
        except ValueError:
            target = None
    best = None
    for st, status, actual in rows:
        if not target or not st or abs(st - target) > 48 * 3600:
            continue
        if best is None or abs(st - target) < abs(best[0] - target):
            best = (st, status, actual)
    if best is None:
        return None
    if best[1] == "graded" and isinstance(best[2], (int, float)):
        return float(best[2])
    if best[1] in ("void", "no_result"):
        return "VOID"
    return None


def _nba_actual(leg: dict):
    from . import database as db
    from .nba_priced import _key
    for book in ("prizepicks", "underdog"):
        r = db.cache_get(_key(leg.get("slate_date"), book, leg["player"], leg.get("prop_key")))
        if isinstance(r, dict):
            if r.get("status") == "graded" and isinstance(r.get("actual"), (int, float)):
                return float(r["actual"])
            if r.get("status") == "void":
                return "VOID"
    for p in db.nba_picks(slate_date=leg.get("slate_date"), preseason="all") or []:
        if _norm(p.get("player")) == _norm(leg["player"]) and p.get("prop_type") == leg.get("prop_key"):
            if str(p.get("result") or "").upper() == "VOID":
                return "VOID"
            if isinstance(p.get("result_value"), (int, float)):
                return float(p["result_value"])
    return None


def _nfl_actual(leg: dict):
    from . import database as db
    for p in db.nfl_picks(slate_date=leg.get("slate_date")) or []:
        if _norm(p.get("player")) == _norm(leg["player"]) and p.get("prop_type") == leg.get("prop_key"):
            if str(p.get("result") or "").upper() == "VOID":
                return "VOID"
            if isinstance(p.get("result_value"), (int, float)):
                return float(p["result_value"])
    return None


_SOURCES = {"tennis": _tennis_actual, "nba": _nba_actual, "nfl": _nfl_actual}


def _grade_legs(legs: list) -> bool:
    """Fill each ungraded leg from its sport's graded store. True if any changed."""
    changed = False
    for l in legs:
        if l.get("result") or l.get("graded_by") == "manual":
            continue
        try:
            a = _SOURCES[l["sport"]](l)
        except Exception:  # noqa: BLE001 — a missing source leaves the leg pending
            a = None
        if a is None:
            continue
        if a == "VOID":
            l.update(result="VOID", actual=None, graded_by="auto")
        else:
            l.update(result=_grade(l["side"], float(l["line"]), a), actual=a, graded_by="auto")
        changed = True
    return changed


def _auto_status(r) -> None:
    """Recompute an entry's status from its legs, unless the member settled it."""
    if r.settled_by == "manual" and r.status in FINAL:
        return
    legs = json.loads(r.legs or "[]")
    res = [l.get("result") for l in legs]
    if r.entry_type != "flex" and "L" in res:
        if r.status != "lost":
            _finalise(r, "lost", by="auto")
    elif res and all(x == "W" for x in res):
        if r.status != "won":
            _finalise(r, "won", by="auto")
    elif res and all(x in ("W", "L", "PUSH", "VOID") for x in res):
        # A void or push inside the entry, or a flex: the book's reduced
        # payout is the member's to enter. A flex with every leg lost is lost.
        if r.entry_type == "flex" and all(x == "L" for x in res):
            _finalise(r, "lost", by="auto")
        elif r.status not in FINAL:
            r.status = "review"
    elif r.status not in FINAL:
        r.status = "open"


def load(user: str) -> dict:
    """Every entry of this member, open legs graded first, plus the summary."""
    from . import database as db
    with db._session() as s:
        rows = (s.query(db.PlEntry).filter(db.PlEntry.user_key == user)
                .order_by(db.PlEntry.created_at.desc(), db.PlEntry.id.desc()).all())
        dirty = False
        for r in rows:
            if r.status not in OPEN:
                continue
            legs = json.loads(r.legs or "[]")
            if _grade_legs(legs):
                r.legs = json.dumps(legs)
                dirty = True
            before = (r.status, r.payout)
            _auto_status(r)
            dirty = dirty or before != (r.status, r.payout)
        if dirty:
            s.commit()
        entries = [_row(r) for r in rows]
    return {"entries": entries, "summary": summary(entries)}


def summary(entries: list) -> dict:
    settled = [e for e in entries if e["status"] in FINAL]
    staked = sum(e["stake"] for e in settled)
    returned = sum(e["payout"] or 0.0 for e in settled)
    net = returned - staked

    def _split(key):
        out = {}
        for e in settled:
            g = out.setdefault(e[key], {"staked": 0.0, "net": 0.0, "n": 0})
            g["staked"] += e["stake"]
            g["net"] += (e["pnl"] or 0.0)
            g["n"] += 1
        return {k: {"staked": round(v["staked"], 2), "net": round(v["net"], 2), "n": v["n"],
                    "roi": round(v["net"] / v["staked"], 4) if v["staked"] else None}
                for k, v in out.items()}
    series, cum = [], 0.0
    for e in sorted(settled, key=lambda e: (e.get("played_at") or "", e["id"])):
        cum += e["pnl"] or 0.0
        series.append({"at": e.get("played_at"), "net": round(cum, 2), "id": e["id"]})
    open_ = [e for e in entries if e["status"] in OPEN]
    return {
        "net": round(net, 2), "staked": round(staked, 2), "returned": round(returned, 2),
        "roi": round(net / staked, 4) if staked else None,
        "won": sum(1 for e in settled if (e["pnl"] or 0) > 0),
        "lost": sum(1 for e in settled if (e["pnl"] or 0) < 0),
        "even": sum(1 for e in settled if (e["pnl"] or 0) == 0),
        "open": len(open_), "open_stake": round(sum(e["stake"] for e in open_), 2),
        "review": sum(1 for e in entries if e["status"] == "review"),
        "by_sport": _split("sport"), "by_book": _split("book"), "series": series,
    }
