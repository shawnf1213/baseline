"""NBA wave posting — pure helpers (no Discord, no network), so they are testable.

OPERATOR, 2026-11-15: "if wave posting covers the most edges for injury timing
lets try that but only one potd should be posted for the entire day".

WHY. On the graded lines (analysis/nba_reads_1114/gap_info.md) 45 of the 64
regulars who sat without being on our report were listed out by ESPN AFTER our
last pricing (median 68 minutes before tip) but before the game — and the 11:00
board priced every game of the night from the 11:00 report. The books move on
that news up to tip. So the board posts in WAVES: the day's games grouped by
tip-off, each group posted NBA_WAVE_LEAD_MIN minutes before its first tip, from
a fresh scan (fresh injury report, fresh lines).

THE DAY'S SHAPE.
  waves      games sorted by tip-off; a wave is the first remaining game and
             every game tipping within NBA_WAVE_SPAN_MIN minutes of it. Fixed
             once per slate from the full day's schedule.
  the ⭐      ONE per book per day: the wave with the most games (ties: the
             earlier) — the biggest pool — may post it; when it has no ⭐-grade
             play, a later wave may; an earlier wave never does.
  slips      OPERATOR, 2026-11-15, after wave 2: "i want waves going forward to
             be posted in slips, with a max of 2 slips per wave". Each wave
             posts its slips and nothing else: up to NBA_WAVE_MAX_SLIPS (2),
             from its own top four legs, one per game (FREEZE_LOG 68's four
             strongest) — so a 2–3 game wave makes one slip, four games or
             more make two, and a one-game wave posts nothing. The day's slip
             cap (MAX_SLIPS_A_DAY) does not apply to waves. The ⭐ leads its
             wave's first slip, or posts alone as its card when no other game
             of the wave has a play (FREEZE_LOG 79's ⭐-alone rule).
  the list   only with NBA_WAVE_SLIPS=0: each wave's own plays, up to
             NBA_MAX_PLAYS, with at most MAX_SLIPS_A_DAY slips per book per day
             across all waves.
  the header a wave header — never the "No Pick of the Day" line, which would
             be wrong on a day whose ⭐ posts in another wave.
  restarts   a wave whose games already hold this book's plays in the record
             is not posted again (already_posted), so a restart inside a
             wave's window cannot post it twice.
"""
import datetime as _dt

try:
    from zoneinfo import ZoneInfo
    _ET = ZoneInfo("America/New_York")
except Exception:  # noqa: BLE001
    _ET = _dt.timezone(_dt.timedelta(hours=-5))


def parse_tip(tip):
    """ESPN's tip-off ("2026-11-15T18:00Z") -> an aware UTC datetime, or None."""
    if isinstance(tip, _dt.datetime):
        return tip if tip.tzinfo else tip.replace(tzinfo=_dt.timezone.utc)
    try:
        s = str(tip or "").strip().replace("Z", "+00:00")
        d = _dt.datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=_dt.timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def _et_clock(d: _dt.datetime) -> str:
    e = d.astimezone(_ET)
    h12 = e.hour % 12 or 12
    ampm = "AM" if e.hour < 12 else "PM"
    return f"{h12} {ampm}" if not e.minute else f"{h12}:{e.minute:02d} {ampm}"


def wave_label(first_tip: _dt.datetime, last_tip: _dt.datetime, n_games: int) -> str:
    """'1 PM tip' / '4 PM–5 PM tips (3 games)' — Eastern time."""
    a, b = _et_clock(first_tip), _et_clock(last_tip)
    if n_games <= 1 or a == b:
        return f"{a} ET tip" + ("" if n_games <= 1 else f"s ({n_games} games)")
    return f"{a}–{b} ET tips ({n_games} games)"


def plan(games: list, span_min: int = 60) -> dict:
    """{"waves": [{id, first_tip, last_tip, game_ids, label}], "potd": index or None}
    from a slate's schedule rows ({game_id, tipoff, preseason}). Exhibitions and
    rows without a tip-off or id are left out. Never raises."""
    rows = []
    for g in games or []:
        try:
            if g.get("preseason"):
                continue
            t = parse_tip(g.get("tipoff"))
            gid = g.get("game_id")
            if t is None or gid in (None, ""):
                continue
            rows.append((t, str(gid)))
        except Exception:  # noqa: BLE001
            continue
    rows.sort()
    waves = []
    i = 0
    span = _dt.timedelta(minutes=max(0, int(span_min)))
    while i < len(rows):
        first = rows[i][0]
        ids, last = [], first
        while i < len(rows) and rows[i][0] <= first + span:
            ids.append(rows[i][1])
            last = rows[i][0]
            i += 1
        waves.append({"id": len(waves), "first_tip": first, "last_tip": last, "game_ids": ids,
                      "label": wave_label(first, last, len(ids))})
    potd = None
    if waves:
        best = max(len(w["game_ids"]) for w in waves)
        potd = next(w["id"] for w in waves if len(w["game_ids"]) == best)
    return {"waves": waves, "potd": potd}


def due(p: dict, now: _dt.datetime, done: set, lead_min: int = 40) -> list:
    """The waves to post now: not done, and now within [first tip − lead, first tip)."""
    out = []
    lead = _dt.timedelta(minutes=max(0, int(lead_min)))
    for w in (p or {}).get("waves") or []:
        if w["id"] in (done or set()):
            continue
        if w["first_tip"] - lead <= now < w["first_tip"]:
            out.append(w)
    return out


def star_allowed(p: dict, wave: dict, star_posted: bool) -> bool:
    """Only one ⭐ a day: the most-games wave, or a later one while none has posted."""
    if star_posted or p.get("potd") is None:
        return False
    return wave["id"] >= p["potd"]


def wave_slips(legs: list, max_slips: int) -> list:
    """The wave's slips from its legs (the ⭐ first, then the strongest, one per
    game): consecutive pairs, at most `max_slips`. A slip is two legs or
    nothing — an odd last leg is left out."""
    legs = [x for x in legs or [] if x is not None]
    return [legs[i:i + 2] for i in range(0, len(legs) // 2 * 2, 2)][:max(0, int(max_slips))]


def wave_teams(rows: list, wave: dict) -> set:
    """The teams playing in a wave's games, read off the scan rows (the record's
    own spelling of the teams, which ESPN's schedule does not share)."""
    ids = {str(i) for i in (wave or {}).get("game_ids") or []}
    return {str(t) for r in rows or [] if str(r.get("game_id")) in ids
            for t in (r.get("team"), r.get("opponent")) if t}


def already_posted(record: list, rows: list, wave: dict) -> bool:
    """Does the record already hold this book's plays on this wave's games?
    Each team plays once a day, so a play on one of them means the wave posted
    (a restart inside its window must not post it twice)."""
    teams = wave_teams(rows, wave)
    return bool(teams) and any(str(p.get("team") or "") in teams for p in record or [])


def slips_left(legs_logged: int, max_a_day: int, held: int = 0) -> int:
    """Slips this wave may still post: the day's cap less what already posted —
    counted from the record's slip legs (two a slip, rounded up) or what this
    process holds, whichever is more."""
    done = max((max(0, int(legs_logged)) + 1) // 2, max(0, int(held)))
    return max(0, int(max_a_day) - done)
