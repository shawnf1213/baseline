"""
Level-calibrated Elo — the match win probability's MODEL SHARE (level program
step 1, operator 2026-10-22, FREEZE_LOG 50).

THE PROBLEM. Our Elo (this package) is calibrated WITHIN a level but not
ACROSS levels. On 2026's 74,687 completed matches (never trained on), the
higher-level side of an ATP tour v Challenger matchup was given 57.3% and won
62.0%; WTA tour v WTA 125, 55.4% / 60.2%; tour v ITF 68.8% / 73.0% (ATP) and
61.5% / 65.7% (WTA). Players who win steadily at a lower level inflate
against each other, and the pools meet too rarely to pull the scale back.
The model share it replaces (props._estimate_win_prob, ranking / win rate /
dominance / form shares) was worse still on the posted picks.

THE FIX. A player's LEVEL is the mean level of his/her matches in the 365
days before the match (ATP/WTA = 2, Challenger / WTA 125 = 1, ITF = 0). With
x = logit(raw Elo probability, surface-blended as src/elo.win_prob),
dL = L_player - L_opponent and Lmax = max(L_player, L_opponent):

    logit p = a*x + c*x*Lmax + b*tanh(dL)                    (per tour)

a and c re-scale the Elo gap (the raw ratings are under-confident in
ITF-level matches and slightly over-confident in tour-level ones); b adds
the level gap, saturating, so it can only ever favour the higher-level side
and a tour regular is never marked down against an equally rated ITF player
(a dL*|dL| form fitted as well but turned negative past dL ~1.5 — rejected).
Symmetric by construction: P(a beats b) = 1 - P(b beats a). The latest fit
(the 365 days before October 2026) gives, at equal Elo, +0.21 / +0.35 /
+0.44 logit for a level gap of 0.5 / 1 / 2 (ATP).

FITTED EVERY DAY (06:40 ET, after the 05:30 Elo refresh) on the last 365
days of completed matches, each match's probability taken BEFORE its result
in a seeded replay of the whole corpus with this package's own code. The
same replay's end state supplies the ratings used at pick time, so the fit
and the numbers it is applied to come from one pass (and a result that
landed after the incremental refresh moved past its timestamp is included).

MEASURED (analysis/level/, monthly refits on the trailing 365 days, the 2026
holdout): log loss ATP 0.5792 -> 0.5763, WTA 0.5681 -> 0.5649; ATP tour v
Challenger 0.6292 -> 0.6221 (57.3% -> 61.4%, actual 62.0%), WTA tour v 125
0.6051 -> 0.6005 (55.4% -> 59.3%, actual 60.2%); every probability band
within about a point of its actual. On the 274 posted-pick matches that
logged the old model share: 0.6202 (old share alone) vs 0.5690, and inside
the production blend (0.7 market): 0.5718 -> 0.5623.

A player missing from the package (no result in the corpus) leaves the old
model share in place. LEVEL_WP=0 is the escape hatch.
"""
from __future__ import annotations

import logging
import math
import os
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.elo.levels")

CACHE_KEY = "elo_levels_v1"
FORM = "x, x*Lmax, tanh(dL)"
WINDOW_S = 365 * 86400
LEVEL = {"ATP": 2, "WTA": 2, "Challenger": 1, "WTA 125": 1, "ITF Men": 0, "ITF Women": 0}
L2 = 1.0                      # ridge toward the identity: slope 1, no level terms
MIN_FIT = 5000                # completed matches a tour needs in the window
ENABLED = (os.getenv("LEVEL_WP", "1") or "1").strip().lower() not in ("0", "false", "no", "off")
_lock = threading.Lock()
_state = {"pkg": None, "building": False, "last_build": None, "last_error": None,
          "daily": {"next_at": None, "last_run": None}}


def _logit(p: float) -> float:
    p = min(1.0 - 1e-4, max(1e-4, float(p)))
    return math.log(p / (1.0 - p))


def _features(x: float, l_p: float, l_o: float) -> tuple:
    return (x, x * max(l_p, l_o), math.tanh(l_p - l_o))


def _level(counts, default=None):
    n = sum(counts)
    return (2.0 * counts[2] + 1.0 * counts[1]) / n if n else default


def _fit(rows: list) -> dict:
    """No-intercept logistic regression by Newton, ridge toward the identity."""
    import numpy as np
    k = len(rows[0]) - 1
    F = np.array([r[:k] for r in rows], float)
    y = np.array([r[k] for r in rows], float)
    prior = np.zeros(k)
    prior[0] = 1.0
    w = prior.copy()
    for _ in range(60):
        p = 1.0 / (1.0 + np.exp(-(F @ w)))
        g = F.T @ (p - y) + L2 * (w - prior)
        H = (F * (p * (1.0 - p))[:, None]).T @ F + L2 * np.eye(k)
        s = np.linalg.solve(H, g)
        w -= s
        if float(np.abs(s).max()) < 1e-10:
            break

    def _ll(p):
        p = np.clip(p, 1e-4, 1 - 1e-4)
        return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
    p_raw = 1.0 / (1.0 + np.exp(-F[:, 0]))
    p_cal = 1.0 / (1.0 + np.exp(-(F @ w)))
    return {"coef": [round(float(v), 6) for v in w], "n": int(len(y)),
            "ll_raw": round(_ll(p_raw), 5), "ll_cal": round(_ll(p_cal), 5)}


def build() -> dict:
    from .. import database as db
    from . import Ratings, win_prob
    from . import seeding as _seed
    if not getattr(db, "_READY", False):
        return {"ok": False, "error": "database not ready"}
    t0 = time.time()
    now = int(time.time())
    seeds = (db.cache_get("elo_meta") or {}).get("seeding") or {}
    # Level seeds only: the official rankings are a network read, and the
    # offline replication (analysis/level) matched the stored ratings to a
    # median 4 Elo points without them.
    R = Ratings(seed_fn=_seed.make_seed_fn(seeds, {}, now) if seeds else None)
    hist = defaultdict(deque)                       # pid -> deque[(ts, level)]
    cnt = defaultdict(lambda: [0, 0, 0])

    def trim(pid, ts):
        q, c = hist[pid], cnt[pid]
        while q and q[0][0] < ts - WINDOW_S:
            _, lv = q.popleft()
            c[lv] -= 1
        return c

    fit_lo = now - WINDOW_S
    rows = {"ATP": [], "WTA": []}
    n = 0
    for m in db.tennis_matches_iter(since_ts=0, with_score=True):
        tour, cat = m.get("tour"), m.get("category")
        ts = int(m.get("start_timestamp") or 0)
        h, a = m.get("home_id"), m.get("away_id")
        lv = LEVEL.get(cat, 2)
        if not h or not a:
            continue
        if ts >= fit_lo and tour in rows and m.get("status_code") == 100:
            R._p(h, None, tour, cat, ts)
            R._p(a, None, tour, cat, ts)
            p = win_prob(R.rating(h, m.get("surface")), R.rating(a, m.get("surface")))
            if p is not None:
                lh, la = _level(trim(h, ts), lv), _level(trim(a, ts), lv)
                rows[tour].append(_features(_logit(p), lh, la) + (1.0 if m.get("winner") == 1 else 0.0,))
        R.update(m["winner_id"], m["loser_id"], m.get("surface"), ts,
                 m.get("winner_name"), m.get("loser_name"), tour, cat)
        for pid in (h, a):
            hist[pid].append((ts, lv))
            cnt[pid][lv] += 1
            trim(pid, ts)
        n += 1
    fits = {}
    for tour, rr in rows.items():
        if len(rr) >= MIN_FIT:
            fits[tour] = _fit(rr)
    players = {}
    for pid, p in R.players.items():
        c = list(trim(pid, now))
        players[str(pid)] = [round(p["overall"], 1), p["n"],
                             round(p["Hard"], 1), p["n_Hard"], round(p["Clay"], 1), p["n_Clay"],
                             round(p["Grass"], 1), p["n_Grass"], int(p.get("last_ts") or 0)] + c
    pkg = {"version": 1, "form": FORM, "built_at": now, "matches": n, "fits": fits,
           "coef": {t: f["coef"] for t, f in fits.items()}, "players": players,
           "seeded": bool(seeds), "seconds": round(time.time() - t0, 1)}
    try:
        db.cache_set(CACHE_KEY, pkg, ttl_seconds=None)
    except Exception as exc:  # noqa: BLE001
        logger.warning("elo levels persist failed: %s", str(exc)[:160])
    with _lock:
        _state["pkg"] = pkg
    summary = {"ok": True, "matches": n, "players": len(players), "fits": fits, "seconds": pkg["seconds"]}
    logger.info("ELO_LEVELS | built | %s", summary)
    return summary


def _pkg():
    pk = _state.get("pkg")
    if pk is not None:
        return pk
    with _lock:
        if _state.get("pkg") is not None:
            return _state["pkg"]
        try:
            from .. import database as db
            pk = db.cache_get(CACHE_KEY)
        except Exception:  # noqa: BLE001
            pk = None
        if isinstance(pk, dict) and pk.get("players") and pk.get("coef"):
            _state["pkg"] = pk
        return _state.get("pkg")


def _used(row: list, surface) -> float:
    """The surface-blended rating src/elo.Ratings.rating() reads."""
    from . import BLEND_N, _surface_key
    s = _surface_key(surface)
    if not s:
        return float(row[0])
    j = {"Hard": 2, "Clay": 4, "Grass": 6}[s]
    n_s = row[j + 1] or 0
    w = n_s / (n_s + BLEND_N) if n_s else 0.0
    return w * float(row[j]) + (1.0 - w) * float(row[0])


def level_of(pid) -> float | None:
    """A player's mean level over the 365 days to the latest build (ATP/WTA 2,
    Challenger / WTA 125 1, ITF 0), or None — read by src/ace_points's level
    correction (FREEZE_LOG 52)."""
    pk = _pkg()
    row = ((pk or {}).get("players") or {}).get(str(pid))
    return _level(row[9:12]) if row else None


def match_win_prob(player_id, opponent_id, surface, tour) -> dict | None:
    """P(player beats opponent), level-calibrated, or None when either player
    or the tour's fit is missing (the caller keeps its old number)."""
    if not ENABLED or player_id in (None, "") or opponent_id in (None, ""):
        return None
    pk = _pkg()
    if not pk:
        return None
    t = (tour or "").upper()
    coef = (pk.get("coef") or {}).get(t)
    a, b = (pk.get("players") or {}).get(str(player_id)), (pk.get("players") or {}).get(str(opponent_id))
    if not coef or not a or not b or pk.get("form") != FORM:
        return None
    from . import expected
    p_raw = expected(_used(a, surface), _used(b, surface))
    l_p, l_o = _level(a[9:12]), _level(b[9:12])
    # No result in 365 days: no level gap is claimed for that side.
    if l_p is None and l_o is None:
        l_p = l_o = 2.0
    elif l_p is None:
        l_p = l_o
    elif l_o is None:
        l_o = l_p
    f = _features(_logit(p_raw), l_p, l_o)
    z = sum(w * v for w, v in zip(coef, f))
    p = 1.0 / (1.0 + math.exp(-z))
    return {"p": p, "p_raw": p_raw, "level_player": round(l_p, 3), "level_opponent": round(l_o, 3),
            "n_player": a[1], "n_opponent": b[1], "built_at": pk.get("built_at")}


def status() -> dict:
    pk = _pkg() or {}
    return {"enabled": ENABLED, "built_at": pk.get("built_at"), "matches": pk.get("matches"),
            "players": len(pk.get("players") or {}), "fits": pk.get("fits"),
            "building": _state["building"], "last_build": _state["last_build"],
            "last_error": _state["last_error"], "daily": _state["daily"]}


def start_build() -> bool:
    with _lock:
        if _state["building"]:
            return False
        _state["building"] = True

    def _run():
        try:
            _state["last_build"] = build()
            _state["last_error"] = None
        except Exception as exc:  # noqa: BLE001
            logger.exception("ELO_LEVELS build failed")
            _state["last_error"] = str(exc)[:200]
        finally:
            _state["building"] = False
    threading.Thread(target=_run, name="elo-levels-build", daemon=True).start()
    return True


def start_daily() -> None:
    """Build at startup when missing or older than 36 h, then daily 06:40 ET."""
    if not ENABLED:
        return

    def _next():
        try:
            from zoneinfo import ZoneInfo
            et = ZoneInfo("America/New_York")
        except Exception:  # noqa: BLE001
            et = timezone(timedelta(hours=-4))
        now = datetime.now(et)
        nxt = now.replace(hour=6, minute=40, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        return nxt.astimezone(timezone.utc)

    def _once():
        _state["building"] = True
        try:
            _state["last_build"] = build()
            _state["last_error"] = None
        except Exception as exc:  # noqa: BLE001
            logger.exception("ELO_LEVELS build failed")
            _state["last_error"] = str(exc)[:200]
        finally:
            _state["building"] = False

    def _loop():
        pk = _pkg()
        if not pk or (time.time() - float(pk.get("built_at") or 0)) > 36 * 3600:
            time.sleep(45)                 # after the ace-points startup build has begun
            _once()
        while True:
            nxt = _next()
            _state["daily"]["next_at"] = nxt.isoformat(timespec="seconds")
            time.sleep(max(60.0, (nxt - datetime.now(timezone.utc)).total_seconds()))
            _once()
            _state["daily"]["last_run"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    threading.Thread(target=_loop, name="elo-levels-daily", daemon=True).start()
