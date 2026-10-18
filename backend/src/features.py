"""
Isolated feature logic for the Discord bot's new commands (Features 1, 4-7).

Everything here is read-only and self-contained: each function wraps its work
in try/except and returns an empty/typed result on failure, so a problem in one
feature can never crash the API or affect prop calculations. None of this code
touches prop math, archetypes, or court CPI values — it only READS existing
Sofascore helpers and the COURT_CPR dictionary.
"""

import re
import time
import logging
import unicodedata
from datetime import datetime, timezone, timedelta

from src.api.sofascore_client import (
    search_players, get_player_stats_by_surface, get_scheduled_events,
    find_void_match,
)
from src.constants import (
    COURT_CPR, GENERIC_SURFACE_CPR, CPR_NEUTRAL, get_speed_tier,
    resolve_court_name, ST_PACE_PREVIOUS_YEAR,
)

logger = logging.getLogger("baseline.features")

# prop_type (canonical) -> per-match field name in all_matches records
PROP_FIELD = {
    "Aces":                   "aces",
    "Double Faults":          "double_faults",
    "Break Points Won":       "bp_converted_count",
    "Total Games":            "total_match_games",
    # Player Total Games Won was MISSING until 2026-07-15. resolve_pick does
    # PROP_FIELD.get(prop_type) and bails to NEEDS REVIEW on None, so every PTGW
    # pick was unresolvable FOREVER — it sat PENDING and the daily recap silently
    # omitted it, while every other prop resolved normally. Two posted plays
    # (Urgesi, Penickova) were missing from the 7/15 recap for exactly this
    # reason. The data was always present: total_games_won is on every match
    # record. A prop the model can PICK must be a prop the resolver can SCORE.
    "Player Total Games Won": "total_games_won",
    # Fantasy Score is a COMPOSITE (games ± sets ± aces/DF), not a single stat, so
    # it has no field here — resolve_pick computes it from the match record via
    # _fantasy_score(). Same lesson as PTGW above: a prop the model can PICK must
    # be a prop the resolver can SCORE, or it hangs in NEEDS REVIEW forever.
}

_GS_NAMES = ("australian open", "roland garros", "french open", "wimbledon", "us open")


def _fantasy_score(m: dict, tour: str = None):
    """PrizePicks tennis Fantasy Score from a completed-match record:
        FS = 10 + (games_won − games_lost) + 3·(sets_won − sets_lost)
             + 0.5·aces − 0.5·double_faults
    Sets are reconstructed from the result + sets_played: the match winner takes
    `need` sets, the loser the rest.

    `need` IS TOUR-DEPENDENT AT A SLAM. Only the MEN'S draw is best-of-five —
    the women's is best-of-three at every Grand Slam. Matching the tournament
    name alone (fixed 2026-09-03) made every WTA slam match best-of-five, so a
    straight-sets WINNER got sets_won=3 / sets_lost=-1, a margin of 4 instead of
    2, and each set is worth 3 points:

        WTA slam WIN   margin 4 vs 2   -> +6 too HIGH
        WTA slam LOSS  margin -4 vs -2 -> -6 too LOW

    Swiatek beat Podoroska 2-0 at the 2026 US Open and graded 29 against a true
    23, turning an UNDER 24.5 winner into a recorded loss. sets_played >= 4 is
    still sufficient on its own (only a best-of-five can reach four sets), so
    the tour only has to gate the Grand Slam name test.

    Returns None if the core fields are missing (→ NEEDS REVIEW, never a guess)."""
    gw = m.get("total_games_won")
    tmg = m.get("total_match_games")
    sp = m.get("sets_played")
    if not isinstance(gw, (int, float)) or not isinstance(tmg, (int, float)) or not sp:
        return None
    games_lost = tmg - gw
    tourney = (m.get("tournament") or "").lower()
    # Slam QUALIFYING is best of three (FREEZE_LOG 25): the name test alone
    # scored a 2-0 qualifying win as 3 sets won and -1 lost (28 for a true 22).
    is_bo5 = sp >= 4 or ((tour or "").upper() == "ATP"
                         and any(g in tourney for g in _GS_NAMES)
                         and "qualif" not in tourney)
    need = 3 if is_bo5 else 2
    won = bool(m.get("won"))
    sets_won = need if won else (sp - need)
    sets_lost = sp - sets_won
    aces = m.get("aces") or 0
    df = m.get("double_faults") or 0
    fs = (10.0 + (gw - games_lost) + 3.0 * (sets_won - sets_lost)
          + 0.5 * aces - 0.5 * df)
    return round(fs, 1)

def _break_points_saved(m: dict):
    """Break points SAVED in one match = faced x save%.

    Sofascore reports the save side as a percentage plus a faced count, never a
    saved count, so like _fantasy_score this is COMPOSITE and has no entry in
    PROP_FIELD. Both inputs are stored per match (_SPLIT_NUMERIC_KEYS), so this
    reconstructs the count the market actually settles on.

    Shipping the prop without this was the exact failure PROP_FIELD's own comment
    warns about — a prop the model can PICK must be a prop the resolver can
    SCORE, or it hangs in NEEDS REVIEW forever (as PTGW did until 2026-07-15).
    Returns None if either input is missing, so it degrades to NEEDS REVIEW
    rather than inventing a number.
    """
    faced = m.get("bp_faced_count")
    pct = m.get("bp_saved")
    if not isinstance(faced, (int, float)) or not isinstance(pct, (int, float)):
        return None
    if faced < 0 or pct < 0:
        return None
    return round(faced * (pct / 100.0))


FRESH_AMBER_DAYS = 21
FRESH_RED_DAYS   = 45
RED_CONF_PENALTY = 15


def _norm(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "")
                if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", " ", s.lower()).strip()


def _ratio(a: str, b: str) -> float:
    from difflib import SequenceMatcher
    return SequenceMatcher(None, a, b).ratio()


def resolve_player(name: str, tour: str = "") -> dict:
    """Best-effort name -> {id, tour, name}. Searches the given tour, or both."""
    if not name:
        return {}
    tours = (tour.upper(),) if tour else ("ATP", "WTA")
    nnorm = _norm(name)
    parts = nnorm.split()
    last = parts[-1] if parts else nnorm
    # COMPOUND SURNAMES (FREEZE_LOG 27) — the same fix the bot got in Entry 23:
    # the last word alone ("martinez") never found "Ariana Geerlings Martinez",
    # so the 10/18 star could not grade itself ("player not resolved"). The
    # last word is still tried first; only when nothing clears the bar does
    # the search widen to the full name and the other surname words.
    queries = [last if len(last) >= 3 else nnorm]
    for q in [nnorm] + [t for t in parts[:-1] if len(t) >= 4]:
        if q not in queries:
            queries.append(q)
    best, best_score = None, 0.0
    for q in queries:
        for t in tours:
            try:
                res = search_players(q, t) or []
            except Exception:  # noqa: BLE001
                res = []
            for p in res:
                cn = _norm(p.get("name", ""))
                score = 0.75 * _ratio(nnorm, cn) + 0.25 * _ratio(last, cn.split()[-1] if cn.split() else cn)
                # Same words in any order / with a suffix or an extra surname.
                if _same_opponent(nnorm, cn) and len(set(nnorm.split()) & set(cn.split())) >= 2:
                    score = max(score, 0.95)
                if score > best_score:
                    best_score, best = score, {**p, "tour": t}
        if best and best_score >= 0.80:
            return {"id": str(best["id"]), "tour": best.get("tour", "ATP"), "name": best.get("name", "")}
    return {}


def _val(m: dict, field: str):
    v = m.get(field)
    return float(v) if isinstance(v, (int, float)) else None


# ── Feature 3 — freshness (days since last match) ───────────────────────────
def freshness_from_matches(all_matches: list) -> dict:
    """Return {days_since_last, level, message, confidence_penalty}. level is one
    of '', 'amber', 'red'. Never blocks — purely advisory."""
    if not all_matches:
        return {"days_since_last": None, "level": "", "message": "", "confidence_penalty": 0}
    ts = max((m.get("timestamp", 0) or 0) for m in all_matches)
    if not ts:
        return {"days_since_last": None, "level": "", "message": "", "confidence_penalty": 0}
    days = int((time.time() - ts) // 86400)
    if days > FRESH_RED_DAYS:
        return {"days_since_last": days, "level": "red",
                "message": (f"Player may be inactive or injured — last match was {days} days ago. "
                            "Data may not reflect current form."),
                "confidence_penalty": RED_CONF_PENALTY}
    if days > FRESH_AMBER_DAYS:
        return {"days_since_last": days, "level": "amber",
                "message": (f"Player may be inactive or injured — last match was {days} days ago. "
                            "Data may not reflect current form."),
                "confidence_penalty": 0}
    return {"days_since_last": days, "level": "", "message": "", "confidence_penalty": 0}


# ── Feature 5 — player form ─────────────────────────────────────────────────
def get_form(player_id: str, tour: str = "ATP") -> dict:
    """Last-15 form: current streak, last-10 results, and a last-5-vs-prev-5
    trend for aces / break points won / double faults."""
    try:
        data = get_player_stats_by_surface(player_id, tour) or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("get_form stats failed pid=%s: %s", player_id, exc)
        return {}
    matches = (data.get("all_matches") or [])[:15]
    if not matches:
        return {}

    # Current streak from the most recent match backward.
    streak_type, streak_len = None, 0
    for m in matches:
        won = bool(m.get("won"))
        t = "W" if won else "L"
        if streak_type is None:
            streak_type, streak_len = t, 1
        elif t == streak_type:
            streak_len += 1
        else:
            break

    last10 = [{
        "won": bool(m.get("won")),
        "opponent": m.get("opponent_name", ""),
        "surface": m.get("surface", ""),
        "date": m.get("date", ""),
    } for m in matches[:10]]

    def _avg_field(subset, field):
        vals = [_val(m, field) for m in subset]
        vals = [v for v in vals if v is not None]
        return round(sum(vals) / len(vals), 1) if vals else None

    recent5, prev5 = matches[:5], matches[5:10]
    trend = {}
    for label, field in (("aces", "aces"), ("break_points_won", "bp_converted_count"),
                         ("double_faults", "double_faults")):
        r, p = _avg_field(recent5, field), _avg_field(prev5, field)
        direction = "flat"
        if r is not None and p is not None:
            direction = "up" if r > p else "down" if r < p else "flat"
        trend[label] = {"recent5": r, "prev5": p, "direction": direction}

    alert = streak_len >= 5
    return {
        "streak_type": streak_type, "streak_len": streak_len,
        "form_alert": alert,
        "last10": last10,
        "trend": trend,
        "match_count": len(matches),
        "freshness": freshness_from_matches(data.get("all_matches") or []),
    }


def streak_only(player_id: str, tour: str = "ATP") -> dict:
    """Lightweight {streak_type, streak_len} for the midnight board scan."""
    f = get_form(player_id, tour)
    return {"streak_type": f.get("streak_type"), "streak_len": f.get("streak_len", 0)}


# ── Feature 6 — historical prop lookup ──────────────────────────────────────
# The two COMPOSITE props have no PROP_FIELD entry; their per-match value is
# computed by the SAME functions resolve_pick grades them with, so a history
# chart and a graded result can never disagree about what a match scored.
_COMPOSITE_PROPS = ("Fantasy Score", "Break Points Saved")


def _history_value(m: dict, prop_type: str, field: str, tour: str):
    if prop_type == "Fantasy Score":
        # A match that ended early carries a PARTIAL score (and the resolver's
        # retirement rules), which is not what a full-match projection is read
        # against — so it is left out of the history, never shown as a low score.
        if m.get("match_ended_early"):
            return None
        return _fantasy_score(m, tour)
    if prop_type == "Break Points Saved":
        if m.get("match_ended_early"):
            return None
        v = _break_points_saved(m)
        return float(v) if v is not None else None
    return _val(m, field)


def get_history(player_id: str, tour: str, prop_type: str, surface: str, line: float) -> dict:
    """Over/under counts vs ``line`` for ``prop_type`` across the player's last
    20 matches on ``surface``, plus average and the last 10 individual results."""
    field = PROP_FIELD.get(prop_type)
    if not field and prop_type not in _COMPOSITE_PROPS:
        return {"error": f"unsupported prop_type {prop_type!r}"}
    try:
        data = get_player_stats_by_surface(player_id, tour) or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("get_history stats failed pid=%s: %s", player_id, exc)
        return {}
    surf = (surface or "").title()
    pool = []
    for m in (data.get("all_matches") or []):
        if surf and m.get("surface") != surf:
            continue
        v = _history_value(m, prop_type, field, tour)
        if v is not None:
            pool.append((m, v))
        if len(pool) >= 20:               # most recent 20 on surface with the stat
            break
    if not pool:
        return {"player_matches": 0, "over": 0, "under": 0, "average": None,
                "hit_rate": None, "line": line, "surface": surf,
                "prop_type": prop_type, "last10": []}

    vals = [v for _, v in pool]
    over = sum(1 for v in vals if v > line)
    under = sum(1 for v in vals if v < line)
    push = sum(1 for v in vals if v == line)
    avg = round(sum(vals) / len(vals), 1)
    hit_rate = round(over / len(pool) * 100, 0)

    last10 = [{
        "date": m.get("date", ""),
        "opponent": m.get("opponent_name", ""),
        "value": v,
        "over": v > line,
    } for m, v in pool[:10]]

    return {
        "player_matches": len(pool), "over": over, "under": under, "push": push,
        "average": avg, "hit_rate": hit_rate, "line": line, "surface": surf,
        "prop_type": prop_type, "last10": last10,
    }


# ── Feature 1 — results auto-resolution ─────────────────────────────────────
def _same_opponent(want: str, got: str) -> bool:
    """Is the finished match's opponent the pick's opponent? (FREEZE_LOG 25.)

    The last word alone used to settle it, so a pick on Etcheverry v Francisco
    Cerundolo graded W off his match two days earlier against Juan Manuel
    Cerundolo. Now: the same name; every word of the shorter name in the longer
    (suffixes and initials aside); or the same surname AND the same first
    initial. A close overall spelling (0.85) still counts."""
    if not want or not got:
        return False
    if want == got:
        return True
    _suf = {"jr", "sr", "ii", "iii", "iv"}
    wa = [t for t in want.split() if t not in _suf]
    wb = [t for t in got.split() if t not in _suf]
    sa, sb = {t for t in wa if len(t) > 1}, {t for t in wb if len(t) > 1}
    short, long_ = (sa, sb) if len(sa) <= len(sb) else (sb, sa)
    if len(short) >= 2 and short <= long_:
        return True
    if wa and wb and wa[-1] == wb[-1] and wa[0][:1] == wb[0][:1]:
        return True
    return _ratio(want, got) >= 0.85


def _ts_of(generated_at) -> float:
    """Epoch seconds of a pick's generated_at (ISO string), or 0."""
    if not generated_at:
        return 0.0
    try:
        from datetime import datetime as _dt, timezone as _tz
        d = _dt.fromisoformat(str(generated_at).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=_tz.utc)
        return d.timestamp()
    except Exception:  # noqa: BLE001
        return 0.0


def resolve_pick(player: str, opponent: str, prop_type: str,
                 line: float, lean: str, generated_at: str = None,
                 book: str = None) -> dict:
    """Find the player's most recent COMPLETED match vs ``opponent`` and decide
    whether ``lean`` over/under ``line`` for ``prop_type`` was correct.
    Returns {result: W/L/NEEDS REVIEW, value, opponent_matched, date}.

    ``generated_at`` (the pick's own timestamp) ties the grade to a match that
    started AFTER the pick was made (3h of slack). Without it, the newest
    finished match vs that opponent in the last 3 days was taken, so a pick on
    a match not yet played — or withdrawn — could be graded off an earlier
    meeting (FREEZE_LOG 25)."""
    is_fs = prop_type == "Fantasy Score"
    is_bps = prop_type == "Break Points Saved"
    field = PROP_FIELD.get(prop_type)
    if not field and not is_fs and not is_bps:
        return {"result": "NEEDS REVIEW", "reason": "unsupported prop"}
    p = resolve_player(player)
    if not p:
        return {"result": "NEEDS REVIEW", "reason": "player not resolved"}

    opp_norm = _norm(opponent)
    now = time.time()
    _not_before = (_ts_of(generated_at) - 3 * 3600) if generated_at else 0.0

    def _find_match(payload: dict):
        """The completed match vs `opponent` in the last ~3 days, or None.

        Lifted out of the body so it can be run against the CACHED snapshot
        before deciding whether a fresh fetch is warranted. FREEZE_LOG 25: the
        match must start after the pick was made, and the opponent must be the
        same person, not just the same surname.
        """
        for m in (payload.get("all_matches") or []):   # most recent first
            if not m.get("won") and not m.get("score"):
                continue
            ts = m.get("timestamp", 0) or 0
            if ts and (now - ts) > 3 * 86400:
                break                                  # too old; newest-first
            if _not_before and ts and ts < _not_before:
                break                                  # played before the pick existed
            on = _norm(m.get("opponent_name", ""))
            if on and _same_opponent(opp_norm, on):
                return m
        return None

    # ── CACHE FIRST, FRESH ONLY IF THE MATCH REALLY IS MISSING ───────────────
    # This was an unconditional force_fresh=True, and that is what broke
    # resolution outright on 2026-10-02: all 13 pending picks returned
    # NEEDS REVIEW / "resolver error", which is /api/results/resolve's
    # asyncio.wait_for(timeout=90.0) firing. Measured, every call took 90.1s.
    #
    # force_fresh POPS the events cache, so resolution always took the cold
    # path: begin_player_session() sleeps 1.5-3.5s, then up to MAX_PAGES_DEFAULT
    # (50) pages of career history in batches of five, retrying failed pages on
    # a rotated port, then stats for up to STATS_EVENT_CAP (50) events. For
    # Sabalenka that is a 755-match refetch. It cannot fit in 90 seconds, so it
    # never once completed and nothing graded.
    #
    # AND THE CACHE ALREADY HELD THE ANSWER. The same snapshot read WITHOUT
    # force_fresh came back in 16.6s with today's completed match against
    # Zarazua at the head of all_matches and bp_converted_count = 4 on it.
    #
    # force_fresh was added for a real failure — a 6h snapshot that predates a
    # just-finished match, reported as a false "completed match not found" — so
    # it is kept, as the FALLBACK it should always have been. The cached read
    # settles the normal case; the expensive one runs only when the match is
    # genuinely absent, which is exactly the case it was written for.
    try:
        data = get_player_stats_by_surface(p["id"], p["tour"]) or {}
    except Exception as exc:  # noqa: BLE001
        return {"result": "NEEDS REVIEW", "reason": f"stats error: {exc}"}
    best = _find_match(data)
    if best is None:
        # NOT PLAYED YET? Ask the cheap, hourly-cached schedule first (FREEZE_LOG
        # 27). Every pending pick on a match still to come used to force a full-
        # career refetch on every 2-hour pass — several rows per player — the
        # burst pattern behind the Sofascore 403 waves. When the scheduled match
        # against this opponent has not started, or started under 2h ago, there
        # is nothing to grade yet and nothing to refetch.
        try:
            from src.api.sofascore_client import get_player_next_match as _gnm
            _nm = _gnm(p["id"], p["tour"]) or {}
            _st = float(_nm.get("start_timestamp") or 0)
            if (_nm.get("opponent_name") and _same_opponent(opp_norm, _norm(_nm["opponent_name"]))
                    and _st and _st > now - 2 * 3600):
                return {"result": "NEEDS REVIEW",
                        "reason": "match not finished yet (scheduled %s UTC)"
                                  % datetime.fromtimestamp(_st, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")}
        except Exception:  # noqa: BLE001 — fall through to the refetch, as before
            pass
        logger.info("RESOLVE_REFETCH | %s vs %s | not in the cached snapshot — "
                    "forcing a fresh fetch", player, opponent)
        try:
            data = get_player_stats_by_surface(
                p["id"], p["tour"], force_fresh=True) or {}
        except Exception as exc:  # noqa: BLE001
            return {"result": "NEEDS REVIEW", "reason": f"stats error: {exc}"}
        best = _find_match(data)
    if best is None:
        # No completed match — check whether it was CANCELLED / POSTPONED /
        # WALKED OVER so the pick can be auto-voided (DNP) instead of hanging.
        void = find_void_match(p["id"], opponent)
        if void:
            return {"result": "VOID", "reason": f"match {void.get('status', 'cancelled')}",
                    "opponent_matched": opponent, "date": void.get("date")}
        return {"result": "NEEDS REVIEW", "reason": "completed match not found"}

    # ── RETIREMENT — PRIZEPICKS' PUBLISHED TENNIS POLICY, NOT A HOUSE RULE ───
    # From the PrizePicks Tennis scoring chart (DNP and Reboot Policy):
    #
    #   "In the event of a Retirement, all projections from the match will be
    #    DNP'd with the following exceptions:
    #      1. If MORE is selected and the athlete exceeds their projection, this
    #         will result in a win.
    #      2. If LESS is selected and the athlete exceeds their projection, this
    #         will result in a loss.
    #      3. Fantasy Score projections will be scored as if the winning athlete
    #         won all remaining scheduled games, provided the match completes the
    #         first set. If the match does not complete the first set, the
    #         Fantasy Score projection will be DNP'd."
    #
    # THREE REAL PICKS THIS GOVERNS, all previously graded wrong:
    #   Cocciaretto  retired in the FIRST set, MORE 5.0 break points won, had 0.
    #                Not exceeded -> DNP. It had been graded a LOSS.
    #   O'Connell    opponent retired in the second set; he had ALREADY cleared
    #                his ace line -> exception 1 -> WIN. It had been DNP'd.
    #   Bencic       retired, LESS on Fantasy Score, first set completed ->
    #                exception 3, and since a retiring player wins no further
    #                games her score is final and below the line -> WIN. It had
    #                been DNP'd.
    #
    # NOTE THE ASYMMETRY IS THEIRS, NOT OURS. A LESS that has already been
    # exceeded LOSES; a LESS that has not been exceeded is a DNP, NOT a win. My
    # first pass at this graded any unexceeded LESS as a win, which would have
    # quietly inflated the record on every retirement.
    # A record built before the early-finish flag was set on every record (or
    # served from a cache that predates it) is read from its own score line too:
    # "6-3 2-1" did not play out whatever the record says (FREEZE_LOG 25).
    if not best.get("match_ended_early"):
        try:
            from src.api.sofascore_client import _score_str_incomplete
            if _score_str_incomplete(best.get("score") or ""):
                best = {**best, "match_ended_early": True}
        except Exception:  # noqa: BLE001
            pass
    if best.get("match_ended_early"):
        _early_val = (_fantasy_score(best, p.get("tour")) if is_fs
                      else _break_points_saved(best) if is_bps
                      else _val(best, field))
        _ln = (lean or "").upper()
        _why = f"match ended early ({best.get('status_desc') or 'retirement'})"
        _sets_done = best.get("sets_played") or 0
        _base = {"opponent_matched": best.get("opponent_name"),
                 "date": best.get("date"), "ended_early": True}

        # Exception 3 — Fantasy Score has its own rule and is checked FIRST,
        # because it survives a retirement that would DNP every other prop.
        if is_fs:
            if _sets_done < 1:
                return {"result": "VOID",
                        "reason": f"{_why} — first set not completed (FS DNP rule)",
                        "partial_value": _early_val, **_base}
            if _early_val is None:
                return {"result": "VOID", "reason": f"{_why} — score unavailable",
                        **_base}
            # PrizePicks scores the rest of the match as won by the WINNER. That
            # moves BOTH players' scores, so the partial line is only a bound
            # (FREEZE_LOG 25 — the old comment said a retiree's score was final,
            # but every game credited to the winner is a game LOST by the
            # retiree, -1 each, and -3 for each set): the winner's final is at
            # least the partial value, the retiree's at most. Graded only where
            # the bound settles the side; otherwise NEEDS REVIEW, never a guess.
            _v, _l = float(_early_val), float(line)
            if best.get("won"):          # the opponent retired: final >= partial
                if _ln == "OVER" and _v > _l:
                    _res = "W"
                elif _ln == "UNDER" and _v >= _l:
                    _res = "L"
                else:
                    _res = None
            else:                        # the selected player retired: final <= partial
                if _ln == "UNDER" and _v < _l:
                    _res = "W"
                elif _ln == "OVER" and _v <= _l:
                    _res = "L"
                else:
                    _res = None
            if _res is None and str(book or "").lower() == "underdog":
                # UNDERDOG'S RULE (FREEZE_LOG 28): a market that does not reach
                # its natural end is VOID unless it was already determined — no
                # crediting of remaining games, which is PrizePicks' exception 3.
                return {"result": "VOID", "value": _early_val, "line": line, "lean": _ln,
                        "reason": f"{_why} — Underdog voids an undetermined market", **_base}
            if _res is None:
                return {"result": "NEEDS REVIEW", "value": _early_val, "line": line,
                        "lean": _ln,
                        "reason": (f"{_why} — Fantasy Score: PrizePicks credits the winner "
                                   f"with the remaining games; the partial {_v:g} does not "
                                   f"settle {_ln} {_l:g}, so grade by hand"), **_base}
            return {"result": _res, "value": _early_val, "line": line,
                    "lean": _ln, "reason": f"{_why} — FS settled by the partial-score bound",
                    **_base}

        # Exceptions 1 and 2 — settled only by EXCEEDING the projection.
        if _early_val is not None:
            if _ln == "OVER" and float(_early_val) > float(line):
                return {"result": "W", "value": _early_val, "line": line,
                        "lean": _ln,
                        "reason": f"{_why} — MORE already exceeded at {_early_val:g}",
                        **_base}
            if _ln == "UNDER" and float(_early_val) > float(line):
                return {"result": "L", "value": _early_val, "line": line,
                        "lean": _ln,
                        "reason": f"{_why} — LESS already exceeded at {_early_val:g}",
                        **_base}
        return {"result": "VOID", "reason": _why,
                "partial_value": _early_val, **_base}

    if is_fs:
        value = _fantasy_score(best, p.get("tour"))
    elif is_bps:
        value = _break_points_saved(best)
    else:
        value = _val(best, field)
    if value is None:
        return {"result": "NEEDS REVIEW", "reason": "stat unavailable",
                "opponent_matched": best.get("opponent_name"), "date": best.get("date")}

    ln = (lean or "").upper()
    # PUSH — the stat landed EXACTLY on the line (only possible on a whole-number
    # line; impossible on a half-line). Neither a win nor a loss.
    if float(value) == float(line):
        return {"result": "PUSH", "value": value, "line": line, "lean": ln,
                "opponent_matched": best.get("opponent_name"), "date": best.get("date")}
    if ln == "OVER":
        won = value > line
    elif ln == "UNDER":
        won = value < line
    else:
        return {"result": "NEEDS REVIEW", "reason": "no lean", "value": value}
    return {"result": "W" if won else "L", "value": value,
            "line": line, "lean": ln,
            "opponent_matched": best.get("opponent_name"), "date": best.get("date")}


# ── Feature 4 — slate ───────────────────────────────────────────────────────
def _court_cpi(tournament: str, surface: str, tour: str):
    key = resolve_court_name(tournament, tour, surface)
    cpi = COURT_CPR.get(key)
    if cpi is None:
        cpi = GENERIC_SURFACE_CPR.get((surface or "").title(), CPR_NEUTRAL)
    try:
        tier = get_speed_tier(cpi)
    except Exception:  # noqa: BLE001
        tier = ""
    return cpi, tier


def get_slate(date_str: str = "") -> dict:
    """Live + upcoming ATP/WTA singles, grouped by tour with CPI and status.

    Sofascore's per-date endpoint returns a WINDOW that bleeds into the next day,
    so we bucket each non-finished match by its REAL date (in US Eastern) from its
    start time, then show the soonest date that still has matches — labelled with
    that actual date. So once today's card is done, the slate rolls to tomorrow
    and says so, instead of showing tomorrow's matches under today's date.
    """
    from datetime import timedelta
    try:
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001
        et = timezone.utc
    today = date_str or datetime.now(et).strftime("%Y-%m-%d")

    def _collect(query_date: str) -> dict:
        groups: dict = {}
        try:
            for e in (get_scheduled_events(query_date) or []):
                status = (e.get("status") or "").lower()
                if status in ("finished", "aftermatch", "ended"):
                    continue
                ts = e.get("start_timestamp") or 0
                if not ts:
                    continue
                ed = datetime.fromtimestamp(ts, et).strftime("%Y-%m-%d")
                if ed < today:       # ignore anything earlier than 'today'
                    continue
                groups.setdefault(ed, []).append(e)
        except Exception as exc:  # noqa: BLE001
            logger.warning("get_slate collect failed for %s: %s", query_date, exc)
        return groups

    groups = _collect(today)
    if not groups:   # today's window had nothing upcoming — look at tomorrow
        groups = _collect((datetime.now(et) + timedelta(days=1)).strftime("%Y-%m-%d"))
    if not groups:
        # WAS `available: True, count: 0` UNCONDITIONALLY, which renders as
        # "No live or upcoming matches found" — indistinguishable from a day
        # nobody is playing. On 2026-09-26 the 00:00 slate said exactly that
        # about a full Saturday card, because the Sofascore category fetches
        # were 403ing under the burst throttle. Ask whether we were refused.
        try:
            from src.api.sofascore_client import scheduled_fetch_blocked
            _tom = (datetime.now(et) + timedelta(days=1)).strftime("%Y-%m-%d")
            if scheduled_fetch_blocked(today) or scheduled_fetch_blocked(_tom):
                logger.warning("get_slate: schedule fetch was BLOCKED for %s — "
                               "reporting unavailable rather than an empty slate",
                               today)
                return {"available": False, "atp": [], "wta": [], "count": 0,
                        "date": today, "is_today": True}
        except Exception:  # noqa: BLE001 — never let the check break the slate
            pass
        return {"available": True, "atp": [], "wta": [], "count": 0,
                "date": today, "is_today": True}

    chosen = today if today in groups else min(groups.keys())
    out = {"available": True, "atp": [], "wta": [], "count": 0,
           "date": chosen, "is_today": chosen == today}
    for e in sorted(groups[chosen], key=lambda x: x.get("start_timestamp", 0)):
        cpi, tier = _court_cpi(e.get("tournament", ""), e.get("surface", ""), e.get("tour", ""))
        row = {
            "p1": e.get("p1_name", ""), "p2": e.get("p2_name", ""),
            "tournament": e.get("tournament", ""), "surface": e.get("surface", ""),
            "cpi": cpi, "speed_tier": tier,
            "start_timestamp": e.get("start_timestamp", 0),
            "tour": e.get("tour", ""), "status": (e.get("status") or "").lower(),
        }
        (out["atp"] if e.get("tour") == "ATP" else out["wta"]).append(row)
    out["count"] = len(out["atp"]) + len(out["wta"])
    return out


# ── Feature 7 — court report ────────────────────────────────────────────────
def _speed_category(cpi: float) -> str:
    try:
        return get_speed_tier(cpi)
    except Exception:  # noqa: BLE001
        return "Average"
