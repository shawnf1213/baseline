"""
Match context for the website's Projections tab (operator, 2026-10-15).

The readings the shadow signals take for a match (FREEZE_LOG entry 17) —
each player's Elo, the market's price, each player's recent schedule, and the
conditions at the venue — shown to members as stats beside the serve-and-
return table, styled like every other stat on the tab.

DISPLAY ONLY. Built after the posted projection, lean and confidence are
final, from readings the request already made, and nothing here feeds back
into them. Only READINGS are published: no signal adjustment and no
signal-only projection leaves the shadow log.

Every section is optional. A reading the request did not have is left out,
never estimated: the tab shows a dash or drops the row.

The forecast is MET Norway's (CC BY 4.0 / NLOD 2.0); `conditions.credit` is
set whenever a forecast is included, and the tab prints it under the card.
"""
from __future__ import annotations

import logging

logger = logging.getLogger("baseline.match_context")

VERSION = 1
CREDIT = "Weather data from MET Norway (CC BY 4.0)"


def _num(v, nd=None):
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return None
    return round(float(v), nd) if nd is not None else float(v)


# ── RATINGS ──────────────────────────────────────────────────────────────────
def _rating_view(r: dict | None, tour: str) -> dict | None:
    if not isinstance(r, dict) or not isinstance(r.get("used"), (int, float)):
        return None
    out = {"elo": _num(r.get("used"), 0), "elo_overall": _num(r.get("overall"), 0),
           "elo_surface": _num(r.get("surface_rating"), 0), "matches": r.get("n"),
           "surface_matches": r.get("n_surface")}
    try:
        from .elo import inactive, rank_of
        out["inactive"] = bool(inactive(r))
        out["rank"] = rank_of(tour, r.get("overall")) if not out["inactive"] else None
    except Exception:  # noqa: BLE001
        out["inactive"], out["rank"] = None, None
    return out


def _ratings(signals: dict, player_id, opponent_id, surface: str, tour: str) -> dict | None:
    """Both players' Elo on this surface and the Elo win probability. Reuses
    the shadow layer's reading when it took one (same store, same moment);
    otherwise reads the two stored ratings itself — the shadow Elo does not
    run on props sized without a win probability (Double Faults, Break
    Points Saved), but a rating is a fact about the players, not the prop."""
    ra = rb = None
    e = (signals or {}).get("elo") or {}
    ins = e.get("inputs") if isinstance(e, dict) and not e.get("missing") else None
    if isinstance(ins, dict) and isinstance(ins.get("player"), dict) and isinstance(ins.get("opponent"), dict):
        ra, rb = ins["player"], ins["opponent"]
    else:
        try:
            from . import database
            from .elo import Ratings
            a, b = database.tennis_elo_get(player_id), database.tennis_elo_get(opponent_id)
            if a or b:
                R = Ratings()
                R.players = {k: v for k, v in (("a", a), ("b", b)) if v}
                ra, rb = R.rating("a", surface), R.rating("b", surface)
        except Exception:  # noqa: BLE001
            logger.debug("match context: Elo read failed", exc_info=True)
            return None
    pv, ov = _rating_view(ra, tour), _rating_view(rb, tour)
    if not pv and not ov:
        return None
    wp = None
    if pv and ov:
        try:
            from .elo import win_prob
            p = win_prob(ra, rb)
            wp = round(100.0 * float(p), 1) if isinstance(p, (int, float)) else None
        except Exception:  # noqa: BLE001
            wp = None
    return {"surface": surface, "player": pv, "opponent": ov, "elo_win_prob": wp}


# ── SCHEDULE ─────────────────────────────────────────────────────────────────
def _schedule_view(prof: dict | None) -> dict | None:
    if not isinstance(prof, dict) or not prof.get("matches_considered"):
        return None
    pm = prof.get("prev_match") or {}
    m72, known, n72 = prof.get("minutes_last_72h"), prof.get("minutes_last_72h_known_for"), prof.get("matches_last_72h")
    # Court time is shown only when every match in the window has a duration;
    # a partial total would read as a complete one.
    full72 = isinstance(m72, (int, float)) and (not n72 or known == n72)
    return {"rest_days": _num(prof.get("rest_days"), 1),
            "matches_72h": n72,
            "minutes_72h": _num(m72, 0) if full72 else None,
            "matches_7d": prof.get("matches_last_7d"),
            "sets_7d": prof.get("sets_last_7d"),
            "consecutive_weeks": prof.get("consecutive_weeks"),
            "qualifying_this_week": prof.get("qualifying_this_week"),
            "tz_hours_crossed": _num(prof.get("tz_hours_crossed"), 1),
            "last_match": {"date": pm.get("date"), "minutes": _num(pm.get("minutes"), 0),
                           "sets": pm.get("sets"), "round": pm.get("round"),
                           "tournament": pm.get("tournament")} if pm else None}


def _same_start(ins: dict, start_ts) -> bool:
    """Was this shadow reading taken for THIS match's start? (The shadow layer
    reads the moneyline event's start even when that event is a different
    match; the context only accepts a reading timed to the match shown.)"""
    try:
        return (isinstance(start_ts, (int, float)) and start_ts > 0
                and int(ins.get("start_timestamp")) == int(start_ts))
    except (TypeError, ValueError):
        return False


def _schedule(signals: dict, p_matches, o_matches, start_ts, tournament: str) -> dict | None:
    f = (signals or {}).get("fatigue") or {}
    ins = f.get("inputs") if isinstance(f, dict) else None
    pp = op = None
    if (isinstance(ins, dict) and _same_start(ins, start_ts)
            and (isinstance(ins.get("player"), dict) or isinstance(ins.get("opponent"), dict))):
        pp, op = ins.get("player"), ins.get("opponent")
    elif isinstance(start_ts, (int, float)) and start_ts > 0:
        try:
            from .signals.fatigue import player_profile
            pp = player_profile(p_matches or [], float(start_ts), tournament or "")
            op = player_profile(o_matches or [], float(start_ts), tournament or "")
        except Exception:  # noqa: BLE001
            logger.debug("match context: schedule read failed", exc_info=True)
            return None
    pv, ov = _schedule_view(pp), _schedule_view(op)
    if not pv and not ov:
        return None
    return {"player": pv, "opponent": ov}


# ── CONDITIONS ───────────────────────────────────────────────────────────────
def _conditions(signals: dict, start_ts) -> dict | None:
    w = (signals or {}).get("weather") or {}
    if not isinstance(w, dict):
        return None
    ins = w.get("inputs") or {}
    v = ins.get("venue") or {}
    if not v or v.get("status") != "resolved":
        return None
    reason = str(w.get("reason") or "")
    flag = v.get("indoor_for_surface") or v.get("indoor")
    setting = ("indoor" if reason.startswith("indoor")
               else "outdoor" if flag == "outdoor"
               else "indoor" if flag == "indoor" else None)
    venue = ", ".join(x for x in (v.get("city"), v.get("country")) if x) or None
    out = {"venue": venue, "setting": setting, "roof": bool(v.get("roof")), "forecast": None, "credit": None}
    c = ins.get("conditions") if not w.get("missing") else None
    if setting == "outdoor" and isinstance(c, dict) and _same_start(ins, start_ts):
        out["forecast"] = {k: c.get(k) for k in ("temp_c", "humidity_pct", "wind_ms", "gust_ms",
                                                 "precip_mm_h", "precip_prob_pct", "cloud_pct",
                                                 "window_start", "window_end")}
        out["credit"] = CREDIT
    return out


def build(signals: dict, player_id, opponent_id, surface: str, tour: str,
          market_wp, p_matches, o_matches, start_ts, tournament: str) -> dict:
    """The tab's match-context block. Each section is None when its reading
    was not available for this request."""
    out = {"version": VERSION, "ratings": None, "market": None, "schedule": None, "conditions": None}
    try:
        out["ratings"] = _ratings(signals, player_id, opponent_id, surface, tour)
    except Exception:  # noqa: BLE001
        logger.debug("match context: ratings failed", exc_info=True)
    if isinstance(market_wp, (int, float)):
        out["market"] = {"win_prob": round(100.0 * float(market_wp), 1)}
    try:
        out["schedule"] = _schedule(signals, p_matches, o_matches, start_ts, tournament)
    except Exception:  # noqa: BLE001
        logger.debug("match context: schedule failed", exc_info=True)
    try:
        out["conditions"] = _conditions(signals, start_ts)
    except Exception:  # noqa: BLE001
        logger.debug("match context: conditions failed", exc_info=True)
    return out
