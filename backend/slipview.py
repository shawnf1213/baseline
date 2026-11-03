"""Slips, graded — what the recaps show while the boards post slips.

Operator, 2026-10-27: "send the results as the slip pairing, but keeping the
pick of the day tracking", then "yes until lists go out again this is how i
want recaps to look for all 3 sports". Sport-neutral: the tennis and NFL recaps
(discord-bot/bot.py) and the NBA recap (nba/recap.py) group and grade with
these, switched on by the bot's POTD_PAIR_ONLY.

THE RECORDS KEEP NO SLIP COLUMN, but every posting run logs its slip plays
together and in slip order — the ⭐ first, then its partner, then the second
slip (bot._slip_plays); a rescan or the tennis Late Value logs its one pair.
So a run is the rows logged within RUN_GAP_S of each other, its slips are
consecutive pairs, and slips are numbered in posting order: "⭐ Slip",
"Slip 2", "Slip 3" (operator, 2026-10-27: "3pm rescan slip should just read
slip 3"). Pairs never cross runs, so a ⭐ posted alone stays a one-leg slip.
"""
import datetime as _dt

RUN_GAP_S = 120
TXT = {"W": "✅ CASHED", "L": "❌ MISSED", "PUSH": "⚪ PUSH",
       "REFUNDED": "↩️ REFUNDED", "PENDING": "⏳ LIVE"}


def _logged_at(r) -> float:
    """A record row's generated_at as epoch seconds (0 when unreadable)."""
    try:
        return _dt.datetime.fromisoformat(
            str(r.get("generated_at") or "").replace("Z", "+00:00")).timestamp()
    except Exception:  # noqa: BLE001
        return 0.0


def is_star(r) -> bool:
    """The ⭐ under either name the records use (NBA is_star; tennis and NFL is_potd)."""
    return bool(r.get("is_star") or r.get("is_potd"))


def is_single(r) -> bool:
    """A play posted as a SINGLE (FREEZE_LOG 82: slips only from confidence
    bands with a 60%+ graded record): tennis logs it as pick_group "single",
    NBA and NFL carry drivers.post_kind == "single"."""
    if str(r.get("pick_group") or "") == "single":
        return True
    d = r.get("drivers")
    if isinstance(d, str):
        try:
            import json as _json
            d = _json.loads(d)
        except Exception:  # noqa: BLE001
            d = None
    return isinstance(d, dict) and d.get("post_kind") == "single"


def singles(rows: list) -> list:
    """The day's singles, in posting order."""
    return sorted([r for r in rows if is_single(r)],
                  key=lambda x: (x.get("id") or 0, _logged_at(x)))


def groups(rows: list) -> list:
    """One book's slips for a slate, rebuilt from its record rows, in posting
    order: [(label, legs)]. "Slip 1" leads when no ⭐ was earned. Singles are
    not slips and never pair (FREEZE_LOG 82)."""
    runs = []
    for r in sorted([x for x in rows if not is_single(x)],
                    key=lambda x: (x.get("id") or 0, _logged_at(x))):
        t = _logged_at(r)
        if runs and abs(t - runs[-1][0]) <= RUN_GAP_S:
            runs[-1][1].append(r)
        else:
            runs.append((t, [r]))
    out = []
    for _t, run in runs:
        for j in range(0, len(run), 2):
            legs = run[j:j + 2]
            n = len(out) + 1
            out.append(("⭐ Slip" if n == 1 and is_star(legs[0]) else f"Slip {n}", legs))
    return out


def result(legs: list) -> str:
    """A slip graded as one unit. Any missed leg misses it, even beside a
    refunded leg (operator, 2026-10-27: "if a refund is one leg and the other
    leg misses it is a lost slip"); otherwise a live leg holds it, a VOID leg
    refunds it (operator, 2026-10-15: "if 1 play voids the slip is refunded"),
    all pushes push it, and the rest cashed (a pushed leg drops out)."""
    # Anything not settled (PENDING, tennis's NEEDS REVIEW) is live.
    res = [str(r.get("result") or "").upper() for r in legs]
    res = [x if x in ("W", "L", "PUSH", "VOID") else "PENDING" for x in res]
    if "L" in res:
        return "L"
    if "PENDING" in res:
        return "PENDING"
    if "VOID" in res:
        return "REFUNDED"
    return "W" if "W" in res else "PUSH"


def record_line(results: list) -> str:
    """'**Slips:** 2/3 cashed (67%)  ·  1 live'. A slip cashed or missed; a
    refunded or pushed slip is out of both sides, like a VOID pick."""
    cash, miss = results.count("W"), results.count("L")
    played = cash + miss
    line = (f"**Slips:** {cash}/{played} cashed ({cash / played * 100:.0f}%)"
            if played else "**Slips:** none settled yet")
    rest = [f"{results.count(k)} {txt}" for k, txt in
            (("PENDING", "live"), ("REFUNDED", "refunded"), ("PUSH", "pushed"))
            if results.count(k)]
    return line + ("  ·  " + " · ".join(rest) if rest else "")
