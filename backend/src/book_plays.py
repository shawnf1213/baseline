"""FanDuel tennis plays — the moneyline, To Win At Least 1 Set and the match
game spread (operator 2026-11-02, FREEZE_LOG 81).

Operator: "i want to start posting moneylines too, since fanduel can be fetched
can we limit it to tennis covering to win a set and spreads".

PRICING. Every side is priced on the match's ONE set of scenario probabilities
(S1 win in straights, S2 win in a decider, S3 lose in a decider, S4 lose in
straights) at the shared match win probability (FREEZE_LOG 18: 0.7 de-vigged
market + 0.3 level-calibrated Elo):

    Moneyline       P(win)          = S1 + S2
    To Win A Set    P(takes a set)  = 1 - S4     (the opponent's: 1 - S1)
    Game Spread     props.game_spread_mixture at FanDuel's own handicap

so the three can never describe different matches, and they read the same
numbers as Player Total Games Won, Fantasy Score and the website's spread.
FanDuel's two-way price is de-vigged proportionally for the fair probability
beside ours; EV is ours against FanDuel's actual price, p x decimal - 1.

THE LOG. Every priced side of every match is recorded before the match starts
— one row per match x market x side, the latest pricing kept beside the first —
in the durable cache under "bk:", like the priced plays (no schema change; a
redeploy loses nothing). The bot flags what it posted. Graded from the results
corpus (tennis_matches) at 06:50 and 13:20 ET; a retirement or walkover is VOID
(a set already won before a retirement still settles To Win A Set).
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

logger = logging.getLogger("baseline.book_plays")

PREFIX = "bk:"
# The pricing generation, beside the model version: "fd-2" = the scenario
# probabilities without the Total Games coupling (FREEZE_LOG 81's fix, the same
# day the log began). A row re-priced under a new generation starts its
# first-pricing fields over, so a closing-line read never spans two pricings.
BOOK_VERSION = "fd-2"
TTL_S = 180 * 86400
GRADE_AFTER_S = 4 * 3600
GIVE_UP_S = 6 * 86400
MARKETS = ("Moneyline", "To Win A Set", "Game Spread")
_CODE = {"Moneyline": "ml", "To Win A Set": "set", "Game Spread": "spread"}
_state = {"recorded": 0, "last_grade": None, "daily": {"next_at": None, "last_run": None}}


def _key(event_id, market, side_id):
    return f"{PREFIX}{event_id}:{_CODE.get(market, market)}:{side_id}"


def american_from_p(p):
    """The fair American price of a probability (what our number says the bet
    is worth), rounded like a book prints it."""
    try:
        p = float(p)
    except (TypeError, ValueError):
        return None
    if not 0.0 < p < 1.0:
        return None
    return int(round(-100.0 * p / (1.0 - p))) if p >= 0.5 else int(round(100.0 * (1.0 - p) / p))


def _devig(a_dec, b_dec):
    try:
        ia, ib = 1.0 / float(a_dec), 1.0 / float(b_dec)
    except (TypeError, ValueError, ZeroDivisionError):
        return None, None
    tot = ia + ib
    return ((ia / tot) if tot > 0 else None), tot


def _side(market, who, name, sid, price, p, p_fair, overround, handicap=None):
    dec = float(price["decimal"])
    p = max(0.0, min(1.0, float(p)))
    return {"market": market, "side": who, "side_name": name, "side_id": str(sid),
            "handicap": handicap, "decimal": round(dec, 4), "american": price.get("american"),
            "p": round(p, 4), "p_fair": (round(p_fair, 4) if isinstance(p_fair, float) else None),
            "edge": (round(p - p_fair, 4) if isinstance(p_fair, float) else None),
            "ev": round(p * dec - 1.0, 4), "fair_american": american_from_p(p),
            "overround": (round(overround, 4) if isinstance(overround, float) else None)}


def price_match(fd: dict, scen: dict, names: tuple, ids: tuple, tour="ATP",
                match_format="best_of_3", levels=None) -> list:
    """Every side FanDuel prices on the three markets, with our probability.

    fd     book_odds.match_markets for this match ("player" = OUR player)
    scen   {S1..S4} from the player's point of view (props.match_scenario_probs)
    names  (player, opponent) display names;  ids  their Sofascore ids
    """
    if not (fd or {}).get("found") or not scen:
        return []
    try:
        s = {k: float(scen.get(k) or 0.0) for k in ("S1", "S2", "S3", "S4")}
    except (TypeError, ValueError):
        return []
    tot = sum(s.values())
    if tot <= 0:
        return []
    s = {k: v / tot for k, v in s.items()}
    who = {"player": (names[0], ids[0]), "opponent": (names[1], ids[1])}
    out = []

    ml = fd.get("moneyline") or {}
    if ml.get("player") and ml.get("opponent"):
        pf, ovr = _devig(ml["player"]["decimal"], ml["opponent"]["decimal"])
        if pf is not None:
            pw = s["S1"] + s["S2"]
            out.append(_side("Moneyline", "player", *who["player"], ml["player"], pw, pf, ovr))
            out.append(_side("Moneyline", "opponent", *who["opponent"], ml["opponent"],
                             1.0 - pw, 1.0 - pf, ovr))

    for w, p_set in (("player", 1.0 - s["S4"]), ("opponent", 1.0 - s["S1"])):
        yn = (fd.get("win_a_set") or {}).get(w) or {}
        if yn.get("yes") and yn.get("no"):
            pf, ovr = _devig(yn["yes"]["decimal"], yn["no"]["decimal"])
            if pf is not None:
                out.append(_side("To Win A Set", w, *who[w], yn["yes"], p_set, pf, ovr))

    gs = fd.get("game_spread") or {}
    if gs.get("player") and gs.get("opponent"):
        try:
            from .calculations.props import game_spread_mixture
            h = float(gs["player"]["handicap"])
            res = game_spread_mixture(s, h, tour=tour, match_format=match_format, levels=levels)
        except Exception as exc:  # noqa: BLE001
            logger.info("BOOK_PLAYS | spread pricing failed: %s", str(exc)[:120])
            res = None
        if res and isinstance(res.get("p_cover"), (int, float)):
            pf, ovr = _devig(gs["player"]["decimal"], gs["opponent"]["decimal"])
            if pf is not None:
                pc = float(res["p_cover"])
                out.append(dict(_side("Game Spread", "player", *who["player"], gs["player"],
                                      pc, pf, ovr, handicap=h),
                                margin_proj=res.get("margin_proj")))
                out.append(dict(_side("Game Spread", "opponent", *who["opponent"], gs["opponent"],
                                      1.0 - pc, 1.0 - pf, ovr, handicap=-h),
                                margin_proj=(-res["margin_proj"]
                                             if isinstance(res.get("margin_proj"), (int, float))
                                             else None)))
    return out


def record(req, sides: list, event_id, start_ts, fd: dict, wp, anchored: bool,
           model_version: str) -> int:
    """Upsert every priced side before its match starts. The FIRST pricing's
    price and numbers stay beside the latest — the closing-line read."""
    try:
        if not sides or not event_id:
            return 0
        now = time.time()
        if isinstance(start_ts, (int, float)) and start_ts and now > float(start_ts):
            return 0
        from . import database as db
        n = 0
        for sd in sides:
            key = _key(event_id, sd["market"], sd["side_id"])
            row = dict(sd)
            row.update({
                "event_id": int(event_id), "fd_event_id": fd.get("event_id"),
                "fd_event_name": fd.get("event_name"),
                "player_id": str(req.player_id), "opponent_id": str(req.opponent_id),
                "player": req.player_name or "", "opponent": req.opponent_name or "",
                "tour": req.tour, "surface": req.surface, "court": req.court or "",
                "start_ts": start_ts, "priced_at": now, "win_prob": wp,
                "anchored": bool(anchored), "model_version": model_version,
                "book_version": BOOK_VERSION, "status": "pending"})
            prev = db.cache_get(key)
            if (isinstance(prev, dict) and prev.get("first_priced_at")
                    and prev.get("book_version") == BOOK_VERSION):
                for k in ("first_priced_at", "first_decimal", "first_american", "first_p",
                          "first_ev", "first_handicap", "posted", "posted_at", "posted_rank",
                          "posted_decimal", "posted_american", "posted_p", "posted_ev",
                          "posted_handicap", "selected", "selected_at"):
                    if k in prev:
                        row[k] = prev[k]
            else:
                row.update({"first_priced_at": now, "first_decimal": sd["decimal"],
                            "first_american": sd["american"], "first_p": sd["p"],
                            "first_ev": sd["ev"], "first_handicap": sd.get("handicap")})
            if db.cache_set(key, row, ttl_seconds=TTL_S):
                n += 1
        _state["recorded"] += n
        return n
    except Exception as exc:  # noqa: BLE001 — never cost a projection
        logger.warning("book play record failed: %s", str(exc)[:160])
        return 0


def mark(plays: list, posted: bool) -> int:
    """Flag the plays the bot selected (posted, or held back while posting is
    off), freezing the price it showed: a posted play is graded at the number
    the member saw, not at a later move."""
    from . import database as db
    n, now = 0, time.time()
    for i, p in enumerate(plays or [], start=1):
        try:
            key = _key(p["event_id"], p["market"], p["side_id"])
            row = db.cache_get(key)
            if not isinstance(row, dict):
                continue
            row.update({"selected": True, "selected_at": now})
            if posted:
                row.update({"posted": True, "posted_at": now, "posted_rank": i,
                            "posted_decimal": p.get("decimal", row.get("decimal")),
                            "posted_american": p.get("american", row.get("american")),
                            "posted_p": p.get("p", row.get("p")),
                            "posted_ev": p.get("ev", row.get("ev")),
                            "posted_handicap": p.get("handicap", row.get("handicap"))})
            if db.cache_set(key, row, ttl_seconds=TTL_S):
                n += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("book play mark failed: %s", str(exc)[:160])
    return n


def _settle(row: dict, m) -> tuple:
    """(status, won) for one side against a corpus result row."""
    sid = int(row["side_id"])
    if sid == int(m.home_id or -1):
        mine, code = "home", 1
    elif sid == int(m.away_id or -1):
        mine, code = "away", 2
    else:
        return "no_result", None
    pairs = [(int(a), int(b)) for a, b in re.findall(r"(\d+)-(\d+)", m.score or "")[:5]]
    g_me = sum(a if mine == "home" else b for a, b in pairs)
    g_them = sum(b if mine == "home" else a for a, b in pairs)
    sets_me = (m.home_sets if mine == "home" else m.away_sets) or 0
    mk = row.get("market")
    if m.status_code != 100:
        # Retired / defaulted: not a completed match. A set already won is a
        # settled To Win A Set; everything else is void.
        if mk == "To Win A Set" and sets_me >= 1:
            return "graded", True
        return "void", None
    if mk == "Moneyline":
        return "graded", (m.winner == code)
    if mk == "To Win A Set":
        return "graded", sets_me >= 1
    if mk == "Game Spread":
        h = row.get("posted_handicap") if row.get("posted") else row.get("handicap")
        if not isinstance(h, (int, float)):
            return "no_result", None
        return "graded", (g_me - g_them + float(h)) > 0
    return "no_result", None


def grade_pending(max_events: int = 200) -> dict:
    from . import database as db
    rows = db.cache_values_with_prefix(PREFIX, limit=60000)
    now = time.time()
    pend: dict = {}
    for r in rows:
        if r.get("status") != "pending":
            continue
        st = r.get("start_ts") or r.get("priced_at") or 0
        if now - float(st) < GRADE_AFTER_S:
            continue
        pend.setdefault(int(r["event_id"]), []).append(r)
    graded = voided = skipped = 0
    for eid in list(pend.keys())[:max_events]:
        plays = pend[eid]
        try:
            with db._session() as s:
                m0 = s.get(db.TennisMatch, eid)
                m = (SimpleNamespace(home_id=m0.home_id, away_id=m0.away_id, winner=m0.winner,
                                     status_code=m0.status_code, home_sets=m0.home_sets,
                                     away_sets=m0.away_sets, score=m0.score)
                     if m0 is not None else None)
        except Exception:  # noqa: BLE001
            m = None
        if m is None:
            st = plays[0].get("start_ts") or plays[0].get("priced_at") or 0
            if now - float(st) > GIVE_UP_S:
                for p in plays:
                    p.update(status="no_result", graded_at=now)
                    db.cache_set(_key(eid, p["market"], p["side_id"]), p, ttl_seconds=TTL_S)
            skipped += 1
            continue
        for p in plays:
            status, won = _settle(p, m)
            p.update(status=status, graded_at=now, status_code=m.status_code)
            if status == "graded":
                p["won"] = bool(won)
                graded += 1
            elif status == "void":
                voided += 1
            db.cache_set(_key(eid, p["market"], p["side_id"]), p, ttl_seconds=TTL_S)
    out = {"events_pending": len(pend), "graded": graded, "voided": voided,
           "skipped_no_result": skipped}
    _state["last_grade"] = dict(out, at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    logger.info("BOOK_PLAYS | graded | %s", out)
    return out


def units(row: dict) -> float | None:
    """1 unit staked: a win pays decimal - 1 at the price that counts (the
    posted one for a posted play), a loss costs 1, a void costs nothing."""
    if row.get("status") == "void":
        return 0.0
    if row.get("status") != "graded":
        return None
    dec = row.get("posted_decimal") if row.get("posted") else row.get("decimal")
    try:
        return (float(dec) - 1.0) if row.get("won") else -1.0
    except (TypeError, ValueError):
        return None


def summary(version: str = None, bar_ev: float = 0.05, lo: int = -250, hi: int = 250) -> dict:
    """The shadow log by model version and market: every priced side's
    calibration against FanDuel's own fair probability (Brier, ours vs theirs),
    the sides that clear the posting bar, and the posted plays, in units."""
    from . import database as db
    rows = db.cache_values_with_prefix(PREFIX, limit=60000)
    out: dict = {}
    for r in rows:
        if version and (r.get("model_version") or "?") != version:
            continue
        v = f"{r.get('model_version') or '?'} / {r.get('book_version') or 'fd-1'}"
        mk = r.get("market") or "?"
        b = out.setdefault(v, {}).setdefault(mk, {
            "priced": 0, "pending": 0, "graded": 0, "void": 0,
            "brier_ours": 0.0, "brier_fanduel": 0.0, "n_brier": 0,
            "bar": {"n": 0, "won": 0, "units": 0.0},
            "posted": {"n": 0, "won": 0, "lost": 0, "void": 0, "pending": 0, "units": 0.0}})
        b["priced"] += 1
        st = r.get("status")
        b["pending"] += st == "pending"
        b["void"] += st == "void"
        if st == "graded":
            b["graded"] += 1
            y = 1.0 if r.get("won") else 0.0
            if isinstance(r.get("p"), (int, float)) and isinstance(r.get("p_fair"), (int, float)):
                b["brier_ours"] += (float(r["p"]) - y) ** 2
                b["brier_fanduel"] += (float(r["p_fair"]) - y) ** 2
                b["n_brier"] += 1
            am = r.get("american")
            if (isinstance(r.get("ev"), (int, float)) and r["ev"] >= bar_ev
                    and isinstance(am, (int, float)) and lo <= am <= hi):
                b["bar"]["n"] += 1
                b["bar"]["won"] += bool(r.get("won"))
                b["bar"]["units"] += units(r) or 0.0
        if r.get("posted"):
            pb = b["posted"]
            pb["n"] += 1
            if st == "graded":
                pb["won" if r.get("won") else "lost"] += 1
                pb["units"] += units(r) or 0.0
            elif st == "void":
                pb["void"] += 1
            else:
                pb["pending"] += 1
    for v in out.values():
        for b in v.values():
            n = b.pop("n_brier")
            b["brier_ours"] = round(b["brier_ours"] / n, 4) if n else None
            b["brier_fanduel"] = round(b["brier_fanduel"] / n, 4) if n else None
            b["brier_n"] = n
            b["bar"]["units"] = round(b["bar"]["units"], 2)
            b["posted"]["units"] = round(b["posted"]["units"], 2)
    return {"by_version": out, "bar": {"ev": bar_ev, "american": [lo, hi]},
            "recorded_this_process": _state["recorded"], "last_grade": _state["last_grade"],
            "daily": _state["daily"]}


def posted_plays(since_ts: float = 0.0) -> list:
    """Every posted play since `since_ts`, oldest first — what a recap reads."""
    from . import database as db
    rows = [r for r in db.cache_values_with_prefix(PREFIX, limit=60000)
            if r.get("posted") and float(r.get("posted_at") or 0) >= float(since_ts or 0)]
    rows.sort(key=lambda r: (float(r.get("posted_at") or 0), int(r.get("posted_rank") or 0)))
    for r in rows:
        r["units"] = units(r)
    return rows


def start_daily() -> None:
    """Grade at 06:50 and 13:20 ET — after the 05:30 corpus refresh and the
    priced-play grading."""
    if (os.getenv("BOOK_PLAYS_GRADE", "1") or "1").strip().lower() not in ("1", "true", "yes", "on"):
        return

    def _next():
        try:
            from zoneinfo import ZoneInfo
            et = ZoneInfo("America/New_York")
        except Exception:  # noqa: BLE001
            et = timezone(timedelta(hours=-5))
        now = datetime.now(et)
        cands = [now.replace(hour=h, minute=mi, second=0, microsecond=0) for h, mi in ((6, 50), (13, 20))]
        cands = [c if c > now else c + timedelta(days=1) for c in cands]
        return min(cands).astimezone(timezone.utc)

    def _loop():
        while True:
            nxt = _next()
            _state["daily"]["next_at"] = nxt.isoformat(timespec="seconds")
            time.sleep(max(60.0, (nxt - datetime.now(timezone.utc)).total_seconds()))
            try:
                grade_pending()
            except Exception:  # noqa: BLE001
                logger.exception("BOOK_PLAYS grading failed")
            _state["daily"]["last_run"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    threading.Thread(target=_loop, name="book-plays-grade", daemon=True).start()
