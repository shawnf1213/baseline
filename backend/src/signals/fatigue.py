"""
Signal 3 — fatigue and schedule (shadow). FREEZE_LOG entry 17, Phase 3.

WHAT IT READS, for each player, from the match history we already hold
(`all_matches`: timestamp, tournament, minutes on court when the payload had
per-set durations, round name, sets played) and the venue table:

    prev_match_minutes     minutes on court in the most recent completed match
    hours_since_prev       hours from that match's start to this match's start
    minutes_last_72h       minutes on court in matches started within 72 h
    matches_last_7d        matches started within 7 days
    sets_last_7d           sets played in those matches
    rest_days              days since the last match (start to start)
    consecutive_weeks      consecutive ISO weeks (ending this week) with a match
    last_week_matches      matches in the previous ISO week (depth proxy)
    qualifying_this_week   matches this week whose round says qualifying
    tz_hours_crossed       hours between the previous tournament's venue zone
                           and this one's, when the previous event was at a
                           different tournament within 10 days
    doubles_this_week      NOT AVAILABLE from the singles player id — logged
                           as missing, never guessed (Phase 0)

THE PROPOSAL (shadow, provisional weights — the weekly evaluation decides):
a fatigue score per player in [0, 1] built from the components above, the
DIFFERENTIAL between the two players, and a win-probability move of
−8 × (F_player − F_opponent) points, capped ±8 like every signal. The
projection with only this signal applied is the prop's own projector re-run
at that win probability (main.py `_reproject`). A component with no data
contributes nothing and is listed under `missing`.

    minutes_last_72h   0 at ≤ 90 min, 1 at ≥ 300 min          weight 0.35
    rest               1 if < 1 day, 0.5 if < 2 days, else 0   weight 0.25
    consecutive_weeks  0 at ≤ 2, 1 at ≥ 5                      weight 0.15
    last_week_depth    0 at ≤ 2 matches, 1 at ≥ 5               weight 0.10
    qualifying         1 if any qualifying match this week      weight 0.05
    travel             0 at ≤ 3 h crossed, 1 at ≥ 9 h,
                       only within 3 days of the switch         weight 0.10

Nothing here is applied; the shadow block logs it beside the posted numbers.
"""
from __future__ import annotations

import datetime as dt
import logging
import re

from . import clamp_win_prob, missing

logger = logging.getLogger("baseline.signals.fatigue")

K_PTS = 8.0
WEIGHTS = {"minutes_72h": 0.35, "rest": 0.25, "weeks": 0.15, "depth": 0.10, "qualifying": 0.05, "travel": 0.10}
_QUAL = re.compile(r"qualif", re.I)


def _iso_week(ts: float):
    d = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).date()
    y, w, _ = d.isocalendar()
    return (y, w)


def _zone_offset_hours(tournament: str, at_ts: float):
    """UTC offset (hours) of the tournament's venue zone at `at_ts`, or None."""
    try:
        from ..venue_tz import zone_for
        z = zone_for(tournament or "")
        if not z:
            return None
        import zoneinfo
        tz = zoneinfo.ZoneInfo(z) if isinstance(z, str) else z
        off = dt.datetime.fromtimestamp(at_ts, tz=tz).utcoffset()
        return off.total_seconds() / 3600.0 if off is not None else None
    except Exception:  # noqa: BLE001
        return None


def player_profile(matches: list, start_ts: float, tournament: str) -> dict:
    """Schedule facts for one player ahead of a match starting at start_ts."""
    ms = [m for m in (matches or []) if isinstance(m, dict) and isinstance(m.get("timestamp"), (int, float))
          and 0 < float(m["timestamp"]) < float(start_ts)]
    ms.sort(key=lambda m: -float(m["timestamp"]))
    out = {"matches_considered": len(ms)}
    miss = []
    if not ms:
        return {"matches_considered": 0, "missing": ["no match history before this match"]}
    prev = ms[0]
    out["prev_match"] = {"tournament": prev.get("tournament"), "date": prev.get("date"),
                         "minutes": prev.get("minutes"), "sets": prev.get("sets_played"),
                         "round": prev.get("round")}
    out["hours_since_prev"] = round((float(start_ts) - float(prev["timestamp"])) / 3600.0, 1)
    out["rest_days"] = round(out["hours_since_prev"] / 24.0, 2)
    if not isinstance(prev.get("minutes"), (int, float)):
        miss.append("prev_match_minutes")
    w72 = [m for m in ms if float(start_ts) - float(m["timestamp"]) <= 72 * 3600]
    w7 = [m for m in ms if float(start_ts) - float(m["timestamp"]) <= 7 * 86400]
    mins72 = [m.get("minutes") for m in w72 if isinstance(m.get("minutes"), (int, float))]
    out["matches_last_72h"] = len(w72)
    # No match in the window is a KNOWN zero (fresh); matches without durations
    # are unknown and stay missing.
    out["minutes_last_72h"] = round(sum(mins72), 1) if mins72 else (0.0 if not w72 else None)
    out["minutes_last_72h_known_for"] = len(mins72)
    if w72 and len(mins72) < len(w72):
        miss.append("minutes_last_72h (%d of %d matches have durations)" % (len(mins72), len(w72)))
    out["matches_last_7d"] = len(w7)
    sets7 = [m.get("sets_played") for m in w7 if isinstance(m.get("sets_played"), (int, float))]
    out["sets_last_7d"] = int(sum(sets7)) if sets7 else None
    # consecutive weeks with a match, ending with the week of this match
    this_wk = _iso_week(start_ts)
    weeks = {_iso_week(float(m["timestamp"])) for m in ms if float(start_ts) - float(m["timestamp"]) <= 70 * 86400}
    weeks.add(this_wk)
    n, y, w = 0, this_wk[0], this_wk[1]
    probe = dt.date.fromisocalendar(this_wk[0], this_wk[1], 1)
    while (probe.isocalendar()[0], probe.isocalendar()[1]) in weeks and n < 12:
        n += 1
        probe -= dt.timedelta(days=7)
    out["consecutive_weeks"] = n
    last_wk_day = dt.date.fromisocalendar(this_wk[0], this_wk[1], 1) - dt.timedelta(days=7)
    last_wk = (last_wk_day.isocalendar()[0], last_wk_day.isocalendar()[1])
    out["last_week_matches"] = sum(1 for m in ms if _iso_week(float(m["timestamp"])) == last_wk)
    out["qualifying_this_week"] = sum(1 for m in ms if _iso_week(float(m["timestamp"])) == this_wk
                                      and _QUAL.search(str(m.get("round") or "") + " " + str(m.get("tournament") or "")))
    # travel: previous tournament different from this one, within 10 days
    out["tz_hours_crossed"] = None
    prev_t = next((m for m in ms if (m.get("tournament") or "") != (tournament or "")
                   and float(start_ts) - float(m["timestamp"]) <= 10 * 86400), None)
    if prev_t:
        a = _zone_offset_hours(prev_t.get("tournament"), float(prev_t["timestamp"]))
        b = _zone_offset_hours(tournament, float(start_ts))
        if a is None or b is None:
            miss.append("tz_hours_crossed (venue zone unresolved: %s)" % ("previous" if a is None else "current"))
        else:
            out["tz_hours_crossed"] = round(abs(b - a), 1)
            out["travel_days_ago"] = round((float(start_ts) - float(prev_t["timestamp"])) / 86400.0, 1)
            out["previous_tournament"] = prev_t.get("tournament")
    out["doubles_this_week"] = None
    miss.append("doubles_this_week (not available from the singles player id)")
    out["missing"] = miss
    return out


def score(prof: dict) -> dict:
    """Fatigue score in [0, 1] and its components (each in [0, 1])."""
    comps = {}
    m72 = prof.get("minutes_last_72h")
    if isinstance(m72, (int, float)):
        comps["minutes_72h"] = max(0.0, min(1.0, (float(m72) - 90.0) / 210.0))
    rd = prof.get("rest_days")
    if isinstance(rd, (int, float)):
        comps["rest"] = 1.0 if rd < 1.0 else 0.5 if rd < 2.0 else 0.0
    cw = prof.get("consecutive_weeks")
    if isinstance(cw, (int, float)):
        comps["weeks"] = max(0.0, min(1.0, (float(cw) - 2.0) / 3.0))
    lw = prof.get("last_week_matches")
    if isinstance(lw, (int, float)):
        comps["depth"] = max(0.0, min(1.0, (float(lw) - 2.0) / 3.0))
    q = prof.get("qualifying_this_week")
    if isinstance(q, (int, float)):
        comps["qualifying"] = 1.0 if q > 0 else 0.0
    tz = prof.get("tz_hours_crossed")
    if isinstance(tz, (int, float)) and isinstance(prof.get("travel_days_ago"), (int, float)):
        comps["travel"] = (max(0.0, min(1.0, (float(tz) - 3.0) / 6.0)) if prof["travel_days_ago"] <= 3.0 else 0.0)
    wsum = sum(WEIGHTS[k] for k in comps)
    total = (sum(WEIGHTS[k] * v for k, v in comps.items()) / wsum) if wsum > 0 else None
    return {"score": (round(total, 3) if total is not None else None), "components": {k: round(v, 3) for k, v in comps.items()},
            "weights_used": {k: WEIGHTS[k] for k in comps}}


def capture(p_matches: list, o_matches: list, start_ts, tournament: str, current_wp) -> dict:
    """Both profiles, both scores, the differential proposal (capped)."""
    if not isinstance(start_ts, (int, float)) or start_ts <= 0:
        return missing("no scheduled start time for this match")
    pp, op = player_profile(p_matches, float(start_ts), tournament), player_profile(o_matches, float(start_ts), tournament)
    ps, os_ = score(pp), score(op)
    inputs = {"start_timestamp": int(start_ts), "tournament": tournament, "player": pp, "opponent": op,
              "player_score": ps, "opponent_score": os_, "weights": WEIGHTS, "k_pts": K_PTS}
    if ps["score"] is None or os_["score"] is None or not isinstance(current_wp, (int, float)):
        return dict(missing("no fatigue score for " + ("both players" if ps["score"] is None and os_["score"] is None
                                                       else "the player" if ps["score"] is None else "the opponent"
                                                       if os_["score"] is None else "no current win probability"),
                            **inputs), applies=True)
    diff = ps["score"] - os_["score"]
    pts = -K_PTS * diff
    proposed = float(current_wp) + pts / 100.0
    wp_shadow, capped = clamp_win_prob(float(current_wp), proposed)
    return {"applies": True, "missing": False, "reason": None, "inputs": inputs,
            "fatigue_differential": round(diff, 3),
            "wp_proposed": round(proposed, 4), "wp_shadow": round(wp_shadow, 4),
            "adjustment": {"win_prob_pts": round(100.0 * (wp_shadow - float(current_wp)), 2)},
            "capped": capped, "projection_only": None}
