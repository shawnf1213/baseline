"""
Signal 6 — pressure and momentum (shadow). FREEZE_LOG entry 17, Phase 6.

WHAT IT MEASURES, per player, over the last 52 weeks (at most 60 matches):

    bounce-back   after LOSING the first set, how often the player wins the
                  second (Phase 0: "comeback rate after losing the first set")
    closing       after WINNING the first set, how often they win the second
    tiebreaks     tiebreaks won of tiebreaks played
    serving to stay in a set / serving for a set
                  hold rate in those games against the player's overall hold
                  rate, from Sofascore point-by-point (`/event/{id}/point-by-
                  point`), read for the player's last 20 matches

  The first three come from set scores already in hand (the match history the
  projection fetched); the serve figures from point-by-point, which is fetched
  ONLY by the paced prefetch job below and read from the durable cache at pick
  time. Nothing is fetched while a projection runs.

CENTRED ON THE POPULATION, NOT ON THE PLAYER. Every player wins second sets
less often after losing the first than their overall set rate, because the
first-set winner is more often the better player on the day. Comparing a
player to their own set rate would therefore read everyone as "folding" and
shorten every match. Each rate is compared with what the POPULATION does at
the player's strength: a weighted linear fit of bounce-back, closing and
tiebreak rate on set-win rate across every player in the results corpus with
40+ sets in two years (`fit_baseline`, stored as `pressure_baseline`). The
serve figures are compared with the pooled ratio of stay-in / for-the-set
holds to overall holds across every cached point-by-point match.

  deviation = (successes − expected × n) / (n + K)      K = 8 pseudo-matches,
  each needing at least MIN_N opportunities, else missing (no adjustment).

FEEDS EXPECTED SETS (Phase 0 spec). Best of three only; best of five logs
missing in this phase. P(third set) = P(the first-set loser wins the second):

  trailing score  = bounce-back + ½ tiebreak + ½ serving-to-stay-in
  leading score   = closing     + ½ tiebreak + ½ serving-for-the-set
  ΔP(third set)   = ½ [ s (trail_opp − lead_player) + (1 − s)(trail_player − lead_opp) ]

where s is the player's chance of winning a set implied by the win
probability the posted projection used (s²(3 − 2s) = p). Capped at ±0.15
sets; the props are then re-run through the shared re-projection at
expected sets ± ΔP (Fantasy Score, Player Total Games Won, Aces, Total
Games) and the difference is added to the posted number, so ΔP = 0
reproduces it exactly; capped ±8 % like every signal. Break Points Won logs
the inputs only (expected sets do not enter its mixture); Double Faults and
Break Points Saved log the inputs only (no expected-sets path in the shadow
re-projection). The weights and K are declared, not fitted; the weekly
evaluation decides whether any of this earns a place.
"""
from __future__ import annotations

import json
import logging
import random
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from . import missing

logger = logging.getLogger("baseline.signals.pressure")

APPLIES = {"Fantasy Score", "Player Total Games Won", "Aces", "Total Games"}
WINDOW_WEEKS = 52
MAX_MATCHES = 60
PBP_MATCHES = 20
K = 8.0
MIN_N = 8
W_TB = 0.5
W_SERVE = 0.5
ES_DELTA_CAP = 0.15
BASELINE_KEY = "pressure_baseline"
PBP_BASELINE_KEY = "pressure_pbp_baseline"
PBP_SUMMARY_KEY = "pressure_pbp:%s"
PBP_EVENT_KEY = "pbp:%s"
PBP_SUMMARY_TTL_S = 8 * 86400

_SET = re.compile(r"^(\d{1,2})-(\d{1,2})$")


# ── SET SCORES ───────────────────────────────────────────────────────────────
def parse_sets(score: str):
    """[(home, away), ...] from "6-4 3-6 7-6", or None when unparsable."""
    out = []
    for tok in (score or "").split():
        m = _SET.match(tok)
        if not m:
            return None
        out.append((int(m.group(1)), int(m.group(2))))
    return out or None


def _legal(a: int, b: int) -> bool:
    hi, lo = max(a, b), min(a, b)
    return (hi == 6 and lo <= 4) or (hi == 7 and lo in (5, 6)) or (hi > 7 and hi - lo == 2)


def completed(sets) -> tuple:
    """(best_of, winner_side 'h'/'a') for a match that played out, else (None, None)."""
    if not sets or not all(_legal(a, b) for a, b in sets):
        return None, None
    h = sum(1 for a, b in sets if a > b)
    w = len(sets) - h
    top = max(h, w)
    if top == 2 and len(sets) in (2, 3):
        bo = 3
    elif top == 3 and len(sets) in (3, 4, 5):
        bo = 5
    else:
        return None, None
    side = "h" if h > w else "a"
    last_h = sets[-1][0] > sets[-1][1]
    if (side == "h") != last_h:             # the match winner must take the last set
        return None, None
    return bo, side


def _player_sets(sets, player_home: bool):
    return [(a, b) if player_home else (b, a) for a, b in sets]


def _tally(per_match: list) -> dict:
    """Totals over [(player-perspective sets)] lists."""
    t = {"matches": 0, "sets_played": 0, "sets_won": 0, "lost_s1": 0, "won_s2_after_lost_s1": 0,
         "won_s1": 0, "won_s2_after_won_s1": 0, "tb_played": 0, "tb_won": 0}
    for ps in per_match:
        t["matches"] += 1
        t["sets_played"] += len(ps)
        t["sets_won"] += sum(1 for a, b in ps if a > b)
        for a, b in ps:
            if {a, b} == {7, 6}:
                t["tb_played"] += 1
                t["tb_won"] += 1 if a > b else 0
        if len(ps) >= 2:
            if ps[0][0] < ps[0][1]:
                t["lost_s1"] += 1
                t["won_s2_after_lost_s1"] += 1 if ps[1][0] > ps[1][1] else 0
            else:
                t["won_s1"] += 1
                t["won_s2_after_won_s1"] += 1 if ps[1][0] > ps[1][1] else 0
    t["set_win_rate"] = round(t["sets_won"] / t["sets_played"], 4) if t["sets_played"] else None
    return t


def set_profile(matches: list, start_ts: float) -> dict:
    """Set-score tallies for one player from the projection's match history
    (`all_matches`: home-side score string + the player's own `won`)."""
    lo = float(start_ts) - WINDOW_WEEKS * 7 * 86400
    ms = [m for m in (matches or []) if isinstance(m, dict) and isinstance(m.get("timestamp"), (int, float))
          and lo <= float(m["timestamp"]) < float(start_ts)]
    ms.sort(key=lambda m: -float(m["timestamp"]))
    per, skipped = [], 0
    for m in ms:
        if len(per) >= MAX_MATCHES:
            break
        sets = parse_sets(m.get("score"))
        bo, wside = completed(sets)
        if not bo or not isinstance(m.get("won"), bool):
            skipped += 1
            continue
        player_home = (wside == "h") == bool(m["won"])
        per.append(_player_sets(sets, player_home))
    t = _tally(per)
    t["skipped_incomplete"] = skipped
    return t


# ── POPULATION BASELINE (corpus) ─────────────────────────────────────────────
def _wls(points):
    """Weighted least squares y = a + b x over [(x, y, w)]."""
    sw = sum(w for _, _, w in points)
    if sw <= 0:
        return None
    mx = sum(w * x for x, _, w in points) / sw
    my = sum(w * y for _, y, w in points) / sw
    sxx = sum(w * (x - mx) ** 2 for x, _, w in points)
    if sxx <= 0:
        return None
    b = sum(w * (x - mx) * (y - my) for x, y, w in points) / sxx
    return {"a": round(my - b * mx, 5), "b": round(b, 5), "n": len(points), "weight": round(sw, 1)}


def fit_baseline(days: int = 730, min_sets: int = 40) -> dict:
    """Fit bounce-back, closing and tiebreak rate on set-win rate across the
    corpus, store it as `pressure_baseline`."""
    from .. import database
    since = int(time.time()) - int(days) * 86400
    per = {}
    rows = 0
    for m in database.tennis_matches_iter(since_ts=since, with_score=True):
        rows += 1
        if m.get("status_code") != 100:
            continue
        sets = parse_sets(m.get("score"))
        bo, wside = completed(sets)
        if not bo:
            continue
        for pid, home in ((m.get("home_id"), True), (m.get("away_id"), False)):
            if pid is None:
                continue
            per.setdefault(pid, []).append(_player_sets(sets, home))
    pts_b, pts_c, pts_t = [], [], []
    players = 0
    for pid, lst in per.items():
        t = _tally(lst)
        if t["sets_played"] < min_sets or t["set_win_rate"] is None:
            continue
        players += 1
        x = t["set_win_rate"]
        if t["lost_s1"]:
            pts_b.append((x, t["won_s2_after_lost_s1"] / t["lost_s1"], t["lost_s1"]))
        if t["won_s1"]:
            pts_c.append((x, t["won_s2_after_won_s1"] / t["won_s1"], t["won_s1"]))
        if t["tb_played"]:
            pts_t.append((x, t["tb_won"] / t["tb_played"], t["tb_played"]))
    out = {"bounce": _wls(pts_b), "close": _wls(pts_c), "tiebreak": _wls(pts_t),
           "players": players, "corpus_rows": rows, "days": int(days), "min_sets": int(min_sets),
           "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    database.cache_set(BASELINE_KEY, out)
    logger.info("PRESSURE baseline | %s", out)
    return out


def _expected(fit: dict, x: float):
    if not fit or not isinstance(x, (int, float)):
        return None
    return max(0.02, min(0.98, fit["a"] + fit["b"] * float(x)))


def _deviation(successes: int, n: int, expected) -> float | None:
    if expected is None or n < MIN_N:
        return None
    return round((successes - expected * n) / (n + K), 4)


# ── POINT-BY-POINT ───────────────────────────────────────────────────────────
def _zero():
    return {"service_games": 0, "holds": 0, "stay_games": 0, "stay_holds": 0, "for_games": 0, "for_holds": 0}


def pbp_counts(payload: dict) -> dict | None:
    """Per side ('home', 'away'): service games and holds overall, serving to
    stay in a set (receiver on 5+ and ahead) and serving for a set (server on
    5+ and ahead). Tiebreak games are left out."""
    sets = (payload or {}).get("pointByPoint") or []
    if not sets:
        return None
    res = {"home": _zero(), "away": _zero()}
    seen = 0
    for st in sets:
        for g in sorted(st.get("games") or [], key=lambda g: g.get("game") or 0):
            sc = g.get("score") or {}
            hs, as_, srv, win = sc.get("homeScore"), sc.get("awayScore"), sc.get("serving"), sc.get("scoring")
            if not isinstance(hs, int) or not isinstance(as_, int) or srv not in (1, 2) or win not in (1, 2):
                continue
            bh, ba = (hs - 1, as_) if win == 1 else (hs, as_ - 1)
            if bh < 0 or ba < 0 or (bh == 6 and ba == 6):
                continue
            seen += 1
            side = "home" if srv == 1 else "away"
            s_b, r_b = (bh, ba) if srv == 1 else (ba, bh)
            held = 1 if win == srv else 0
            c = res[side]
            c["service_games"] += 1
            c["holds"] += held
            if r_b >= 5 and r_b > s_b:
                c["stay_games"] += 1
                c["stay_holds"] += held
            if s_b >= 5 and s_b > r_b:
                c["for_games"] += 1
                c["for_holds"] += held
    return res if seen else None


def _fetch_pbp(event_id) -> tuple:
    """(counts or None, http status, estimated bytes). Through the throttled client."""
    from ..api import sofascore_client as sc
    data, status = sc._get(f"{sc.BASE_URL}/event/{int(event_id)}/point-by-point", with_status=True)
    try:
        nbytes = len(json.dumps(data, separators=(",", ":"))) if isinstance(data, (dict, list)) else 0
    except Exception:  # noqa: BLE001
        nbytes = 0
    return (pbp_counts(data) if isinstance(data, dict) else None), status, nbytes


def event_counts(event_id, fetch: bool = False, stats: dict = None):
    """Cached per-event counts; with fetch=True a miss is fetched and cached
    (absent on 404 or an empty payload; a failed fetch is NOT cached)."""
    from .. import database
    key = PBP_EVENT_KEY % int(event_id)
    v = database.cache_get(key)
    if v is not None or not fetch:
        return v
    counts, status, nbytes = _fetch_pbp(event_id)
    if stats is not None:
        stats["fetched"] = stats.get("fetched", 0) + 1
        stats["bytes_est"] = stats.get("bytes_est", 0) + nbytes
        stats.setdefault("status", {}).setdefault(str(status), 0)
        stats["status"][str(status)] += 1
    if counts is not None:
        v = {"counts": counts, "at": int(time.time())}
        database.cache_set(key, v)
    elif status in (200, 404):
        v = {"absent": True, "status": status, "at": int(time.time())}
        database.cache_set(key, v)
    return v


def player_pbp_summary(player_id, fetch: bool = False, pace_s: float = 2.5, stats: dict = None) -> dict:
    """The player's serve-under-pressure totals over their last PBP_MATCHES
    corpus results; stored as `pressure_pbp:{id}`."""
    from .. import database
    since = int(time.time()) - WINDOW_WEEKS * 7 * 86400
    rows = database.tennis_matches_for_player(player_id, limit=PBP_MATCHES, since_ts=since)
    tot, used, absent, pending = _zero(), [], 0, 0
    for r in rows:
        before = (stats or {}).get("fetched", 0)
        v = event_counts(r["event_id"], fetch=fetch, stats=stats)
        if fetch and (stats or {}).get("fetched", 0) > before:
            time.sleep(max(0.5, pace_s + random.uniform(-0.5, 0.8)))
        if not v:
            pending += 1
            continue
        if v.get("absent"):
            absent += 1
            continue
        side = (v.get("counts") or {}).get(r["side"]) or {}
        for k in tot:
            tot[k] += int(side.get(k) or 0)
        used.append(r["event_id"])
    out = dict(tot, player_id=int(player_id), matches=len(used), absent=absent, pending=pending,
               corpus_matches=len(rows), events=used,
               hold_rate=(round(tot["holds"] / tot["service_games"], 4) if tot["service_games"] else None),
               at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    if fetch or used:
        database.cache_set(PBP_SUMMARY_KEY % int(player_id), out, ttl_seconds=PBP_SUMMARY_TTL_S)
    return out


def refresh_pbp_baseline() -> dict | None:
    """Pooled ratios across every cached point-by-point match: stay-in and
    for-the-set hold rates over the overall hold rate."""
    from .. import database
    tot = _zero()
    n = 0
    for v in database.cache_values_with_prefix("pbp:", limit=50000):
        c = (v or {}).get("counts") if isinstance(v, dict) else None
        if not c:
            continue
        n += 1
        for side in ("home", "away"):
            for k in tot:
                tot[k] += int((c.get(side) or {}).get(k) or 0)
    if not tot["service_games"] or not tot["stay_games"] or not tot["for_games"]:
        return None
    hold = tot["holds"] / tot["service_games"]
    out = {"matches": n, **tot, "hold_rate": round(hold, 4),
           "stay_ratio": round((tot["stay_holds"] / tot["stay_games"]) / hold, 4),
           "for_ratio": round((tot["for_holds"] / tot["for_games"]) / hold, 4),
           "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    database.cache_set(PBP_BASELINE_KEY, out)
    logger.info("PRESSURE pbp baseline | %s", out)
    return out


# ── THE SHADOW READING ───────────────────────────────────────────────────────
def _set_prob_from_match(p: float) -> float:
    """Per-set win probability s with s²(3 − 2s) = p (best of three)."""
    lo, hi = 0.0, 1.0
    for _ in range(50):
        mid = (lo + hi) / 2
        if mid * mid * (3 - 2 * mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _components(sp: dict, pbp: dict, base: dict, pbase: dict) -> dict:
    x = sp.get("set_win_rate")
    out = {"R": _deviation(sp.get("won_s2_after_lost_s1", 0), sp.get("lost_s1", 0), _expected(base.get("bounce"), x)),
           "C": _deviation(sp.get("won_s2_after_won_s1", 0), sp.get("won_s1", 0), _expected(base.get("close"), x)),
           "T": _deviation(sp.get("tb_won", 0), sp.get("tb_played", 0), _expected(base.get("tiebreak"), x)),
           "S": None, "F": None}
    hold = (pbp or {}).get("hold_rate")
    if pbase and isinstance(hold, (int, float)):
        out["S"] = _deviation(int(pbp.get("stay_holds") or 0), int(pbp.get("stay_games") or 0),
                              max(0.02, min(0.98, hold * float(pbase["stay_ratio"]))))
        out["F"] = _deviation(int(pbp.get("for_holds") or 0), int(pbp.get("for_games") or 0),
                              max(0.02, min(0.98, hold * float(pbase["for_ratio"]))))
    have = [k for k, v in out.items() if v is not None]
    z = lambda v: v if isinstance(v, (int, float)) else 0.0  # noqa: E731
    out["trail"] = (round(z(out["R"]) + W_TB * z(out["T"]) + W_SERVE * z(out["S"]), 4)
                    if any(out[k] is not None for k in ("R", "T", "S")) else None)
    out["lead"] = (round(z(out["C"]) + W_TB * z(out["T"]) + W_SERVE * z(out["F"]), 4)
                   if any(out[k] is not None for k in ("C", "T", "F")) else None)
    out["have"] = have
    return out


def capture(p_matches: list, o_matches: list, start_ts, player_id, opponent_id,
            current_wp, best_of: int, prop_type: str) -> dict:
    """Inputs, components and the proposed change in expected sets (capped).
    The caller re-projects and fills projection_only."""
    from .. import database
    applies = prop_type in APPLIES
    st = float(start_ts) if isinstance(start_ts, (int, float)) and start_ts > 0 else time.time()
    base = database.cache_get(BASELINE_KEY) or {}
    pbase = database.cache_get(PBP_BASELINE_KEY) or {}
    sp_p, sp_o = set_profile(p_matches, st), set_profile(o_matches, st)
    pb_p = database.cache_get(PBP_SUMMARY_KEY % player_id) if player_id else None
    pb_o = database.cache_get(PBP_SUMMARY_KEY % opponent_id) if opponent_id else None
    pbp_view = lambda s: ({k: s.get(k) for k in ("matches", "absent", "pending", "service_games", "holds",  # noqa: E731
                                                  "hold_rate", "stay_games", "stay_holds", "for_games",
                                                  "for_holds", "at")} if isinstance(s, dict)
                          else {"missing": "no point-by-point summary for this player yet (filled by the board prefetch)"})
    inputs = {"window_weeks": WINDOW_WEEKS, "max_matches": MAX_MATCHES, "pbp_matches": PBP_MATCHES,
              "k": K, "min_n": MIN_N, "weights": {"tiebreak": W_TB, "serve": W_SERVE},
              "start_timestamp": int(st), "best_of": best_of,
              "baseline": {k: base.get(k) for k in ("bounce", "close", "tiebreak", "players", "at")} if base else None,
              "pbp_baseline": ({k: pbase.get(k) for k in ("matches", "hold_rate", "stay_ratio", "for_ratio", "at")}
                               if pbase else None),
              "player": {"sets": sp_p, "pbp": pbp_view(pb_p)},
              "opponent": {"sets": sp_o, "pbp": pbp_view(pb_o)}}
    if not base.get("bounce") or not base.get("close"):
        return dict(missing("no population baseline yet (pressure_baseline)", **inputs), applies=applies)
    if best_of != 3:
        return dict(missing("best of five is not modelled in this phase", **inputs), applies=applies)
    cp = _components(sp_p, pb_p if isinstance(pb_p, dict) else None, base, pbase)
    co = _components(sp_o, pb_o if isinstance(pb_o, dict) else None, base, pbase)
    inputs["player"]["components"], inputs["opponent"]["components"] = cp, co
    if not cp["have"] and not co["have"]:
        return dict(missing("neither player clears the minimum samples", **inputs), applies=applies)
    if not isinstance(current_wp, (int, float)):
        return dict(missing("prop ran without a win probability", **inputs), applies=applies)
    s = _set_prob_from_match(max(0.02, min(0.98, float(current_wp))))
    z = lambda v: v if isinstance(v, (int, float)) else 0.0  # noqa: E731
    d = 0.5 * (s * (z(co["trail"]) - z(cp["lead"])) + (1.0 - s) * (z(cp["trail"]) - z(co["lead"])))
    capped = abs(d) > ES_DELTA_CAP
    dc = max(-ES_DELTA_CAP, min(ES_DELTA_CAP, d))
    inputs["set_win_prob"] = round(s, 4)
    out = {"applies": applies, "missing": False, "reason": None, "inputs": inputs,
           "es_delta": round(dc, 4), "es_delta_uncapped": round(d, 4), "capped": capped,
           "adjustment": {"expected_sets": round(dc, 4)}, "projection_only": None}
    if not applies:
        out["note"] = ("expected sets do not enter the Break Points Won mixture" if prop_type == "Break Points Won"
                       else "no expected-sets path for %s in the shadow re-projection" % prop_type)
    return out


# ── PREFETCH JOB (paced, inside the backend) ─────────────────────────────────
_lock = threading.Lock()
_state = {"job": None, "started_at": None, "finished_at": None, "result": None, "error": None,
          "progress": {}, "daily": {"enabled": None, "last_run": None, "next_at": None, "last_result": None}}


def status() -> dict:
    from .. import database
    out = {k: v for k, v in _state.items()}
    out["running"] = bool(_state["job"]) and _state["finished_at"] is None
    try:
        out["baseline"] = database.cache_get(BASELINE_KEY)
        out["pbp_baseline"] = database.cache_get(PBP_BASELINE_KEY)
    except Exception:  # noqa: BLE001
        pass
    return out


def _board_players() -> list:
    """Every player the board pricer has priced in the last 12 hours, from both
    books: the live feeds carry names only, and the pricer is what resolves
    them to Sofascore ids. Read from its saved store (durable cache, written
    every pass) as well as memory, because right after a restart the pricer
    has not reloaded yet."""
    ids = []

    def add(v):
        if v is not None and str(v).isdigit() and int(v) not in ids:
            ids.append(int(v))
    try:
        from .. import board_pricer as BP
        from .. import database
        pools = [dict(BP._priced)]
        saved = database.cache_get(BP.PERSIST_KEY)
        if isinstance(saved, dict):
            pools.append(saved)
        for pool in pools:
            for rec in pool.values():
                if isinstance(rec, dict) and rec.get("status") == "priced":
                    add(rec.get("player_id"))
                    add(rec.get("opponent_id"))
    except Exception:  # noqa: BLE001
        logger.exception("PRESSURE prefetch: board players read failed")
    return ids


def prefetch(player_ids=None, pace_s: float = 2.5, stop_after_refused: int = 12) -> dict:
    """Fill point-by-point for each player's last PBP_MATCHES results, one
    request at a time; stop early on repeated refusals."""
    ids = list(player_ids or _board_players())
    stats = {"players": len(ids), "done": 0, "fetched": 0, "bytes_est": 0, "status": {}}
    _state["progress"] = stats
    t0 = time.time()
    for pid in ids:
        refused = sum(v for k, v in stats["status"].items() if k not in ("200", "404"))
        if refused >= stop_after_refused:
            stats["stopped"] = "refused"
            break
        try:
            player_pbp_summary(pid, fetch=True, pace_s=pace_s, stats=stats)
        except Exception:  # noqa: BLE001
            logger.exception("PRESSURE prefetch: player %s failed", pid)
        # Signal 7 rides along: one paced /team/{id} read for a player whose
        # nationality neither the cache nor the search cache knows.
        try:
            from . import motivation as _mo
            before = stats.get("country_requests", 0)
            _mo.player_country(pid, fetch=True, stats=stats)
            if stats.get("country_requests", 0) > before:
                time.sleep(max(0.5, pace_s + random.uniform(-0.5, 0.8)))
        except Exception:  # noqa: BLE001
            logger.exception("PRESSURE prefetch: nationality for %s failed", pid)
        stats["done"] += 1
    stats["elapsed_s"] = round(time.time() - t0)
    # The weekly jobs line (operator note 3, 2026-10-16): requests actually
    # sent through the proxy (cache hits are not requests) and their size.
    try:
        from .. import jobs_log
        jobs_log.record("pressure_prefetch", requests=stats["fetched"] + stats.get("country_requests", 0),
                        bytes_est=stats["bytes_est"], elapsed_s=stats["elapsed_s"], via="proxy",
                        players=stats["players"], pbp_requests=stats["fetched"],
                        country_requests=stats.get("country_requests", 0),
                        absent_404=stats["status"].get("404", 0), stopped=stats.get("stopped"))
    except Exception:  # noqa: BLE001
        logger.exception("job log record failed (ignored)")
    try:
        stats["pbp_baseline"] = refresh_pbp_baseline()
    except Exception:  # noqa: BLE001
        logger.exception("PRESSURE pbp baseline failed")
    logger.info("PRESSURE prefetch | %s", {k: v for k, v in stats.items() if k != "pbp_baseline"})
    return stats


def _other_job_running() -> str | None:
    """One Sofascore-heavy job at a time. Reads the jobs' in-memory state, not
    their status() (which queries the corpus and the venue table)."""
    try:
        from ..elo import jobs as _ej
        if _ej._state.get("job") and _ej._state.get("finished_at") is None:
            return "an Elo job is running"
    except Exception:  # noqa: BLE001
        pass
    try:
        from .. import venues as _v
        if _v._state.get("job") and _v._state.get("finished_at") is None:
            return "a venue job is running"
    except Exception:  # noqa: BLE001
        pass
    return None


def _run(name, fn, *a, **kw) -> bool:
    with _lock:
        if _state["job"] and _state["finished_at"] is None:
            return False
        _state.update({"job": name, "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       "finished_at": None, "result": None, "error": None, "progress": {}})

    def _body():
        try:
            _state["result"] = fn(*a, **kw)
        except Exception as exc:  # noqa: BLE001
            logger.exception("PRESSURE job %s failed", name)
            _state["error"] = str(exc)[:200]
        finally:
            _state["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    threading.Thread(target=_body, name="pressure-" + name, daemon=True).start()
    return True


def start_prefetch(player_ids=None, pace_s: float = 2.5):
    why = _other_job_running()
    if why:
        return False, why
    return _run("prefetch", prefetch, player_ids, pace_s), None


def start_baseline(days: int = 730):
    why = _other_job_running()
    if why:
        return False, why
    return _run("baseline", fit_baseline, int(days)), None


# Daily, well clear of the boards: 06:45 ET (after the 05:30 Elo refresh) and
# 12:15 ET (fresh lines for the 15:00 board), never inside 14:30-15:30.
DAILY_AT_ET = ((6, 45), (12, 15))


def _next_run_utc():
    try:
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001
        et = timezone(timedelta(hours=-4))
    now = datetime.now(et)
    cands = []
    for h, m in DAILY_AT_ET:
        c = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if c <= now:
            c += timedelta(days=1)
        cands.append(c)
    return min(cands).astimezone(timezone.utc)


def start_daily(enabled: bool = True) -> None:
    _state["daily"]["enabled"] = bool(enabled)
    if not enabled:
        return

    def _loop():
        from .. import database
        while True:
            nxt = _next_run_utc()
            _state["daily"]["next_at"] = nxt.isoformat(timespec="seconds")
            time.sleep(max(30.0, (nxt - datetime.now(timezone.utc)).total_seconds()))
            try:
                why = _other_job_running()
                if why:
                    _state["daily"]["last_result"] = {"skipped": why}
                else:
                    base = database.cache_get(BASELINE_KEY) or {}
                    age_d = None
                    try:
                        age_d = (datetime.now(timezone.utc) - datetime.fromisoformat(base["at"])).days
                    except Exception:  # noqa: BLE001
                        age_d = None
                    if age_d is None or age_d >= 7:
                        fit_baseline()
                    _state["daily"]["last_result"] = {k: v for k, v in prefetch().items() if k != "pbp_baseline"}
            except Exception as exc:  # noqa: BLE001
                logger.exception("PRESSURE daily run failed")
                _state["daily"]["last_result"] = {"error": str(exc)[:200]}
            _state["daily"]["last_run"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            time.sleep(120)

    threading.Thread(target=_loop, name="pressure-daily", daemon=True).start()
