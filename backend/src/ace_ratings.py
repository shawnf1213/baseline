"""Ace ratings from EVERY match with statistics (FREEZE_LOG 29).

Operator, 2026-10-18: "aces need a big fix, they're still under projecting at
most times ... look into players average aces and their opponents aces allowed
as well as return depth, someone like medvedev returns basically all the way at
the back wall and rarely gives up aces unless the server is a strong server like
zverev or ben shelton, and even they still may not reach their serve averages
against him".

Two ratings per player and surface, replayed in date order over the results
corpus (`tennis_matches`) joined to the match statistics already cached durably
(`ss_stats_{event_id}`) — never a Sofascore request:

  SERVER    aces per service game, exponentially decayed (half-life 365 days),
            shrunk toward the player's all-surface rate x the tour's surface
            ratio, which is shrunk toward the tour mean.
  RETURNER  aces ALLOWED against what each server normally hits: the sum of the
            aces conceded over the sum of each server's own expectation at the
            time (server per-point rate x that match's service points). This is
            return position made measurable — a deep returner like Medvedev
            reads 0.55, i.e. servers hit 55% of their usual aces against him.

Measured walk-forward on 66,519 board-level server records (2025-01 ->
2026-10), fit on 2025-01 -> 2026-03, scored on the 23,593 records after it:
Poisson deviance 1.626 against 1.918 for the chain it replaces, bias +0.04,
slope 1.06. The old chain read the returner almost flat (best fifth of
returners 3.60 projected vs 2.79 actual, worst fifth 3.85 vs 5.10) and
under-projected the top fifth of servers (5.95 vs 6.35).

The computation here MUST stay identical to the study the coefficients were
fitted on (scratchpad ace_study.py / ace_fit3.py, FREEZE_LOG 29) — the
shrinkage constants, the decay and the returner's expectation are part of the
fitted model, not tuning knobs.
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.ace_ratings")

H_DAYS = 365.0
K_ALL = 400.0                 # pseudo service POINTS, all-surface per-point rate
K_SURF = 400.0                # pseudo service points, surface per-point rate
K_RET = 25.0                  # pseudo EXPECTED aces, returner factor
K_SG = K_ALL / 6.3            # pseudo service GAMES (~6.3 points a game)
_LAM = math.log(2) / (H_DAYS * 86400.0)
_SURFACES = ("Hard", "Clay", "Grass")
_MU_SP_FALLBACK = {"ATP": 0.07, "WTA": 0.035}
_MU_SG_FALLBACK = {"ATP": 0.45, "WTA": 0.25}

# Fitted on all board-level server records 2025-01 -> 2026-10 (n = 66,652),
# Poisson, offset log(rate per service game x service games), on the JOINT
# opponent-quality ratings (FREEZE_LOG 30; the per-side ratings of FREEZE_LOG
# 29 had const +0.0013, returner 0.884, x strength -0.237).
COEF = {
    "const": -0.0189,
    "log_ret": 0.9001,        # returner factor exponent for an average server
    "ret_x_strength": -0.2291,  # ...smaller for a strong server
    "log_strength": -0.0548,  # mild pull of extreme server rates toward the mean
    "pace": 0.0692,           # per 10 points of court pace above the surface baseline
    "elev_km": 0.0987,        # per 1000 m of elevation
    "indoor": 0.1077,
    "clay": 0.0431,
    "grass": -0.0845,
    "wta": -0.0030,
}

# v2 = the joint opponent-quality replay (FREEZE_LOG 30). A new key, so a deploy
# never reads the v1 table with the v2 coefficients.
CACHE_KEY = "ace_ratings_v2"
_state = {"ratings": None, "loaded_at": 0.0, "building": False, "last_build": None,
          "last_error": None, "daily": {"next_at": None, "last_run": None}}
_lock = threading.Lock()


def _decay(vals, t_then, t_now):
    if not t_then:
        return list(vals)
    f = math.exp(-_LAM * max(0.0, t_now - t_then))
    return [v * f for v in vals]


def _stat(cs: dict, name: str, i: int):
    v = cs.get(name)
    return v[i] if v and v[i] is not None else None


def _mu_sg(pop_sg: dict, tour: str, surf: str) -> tuple:
    pa = pop_sg.get((tour, "All"), [0.0, 0.0])
    ps = pop_sg.get((tour, surf), [0.0, 0.0])
    m_all = pa[0] / pa[1] if pa[1] > 2000 else _MU_SG_FALLBACK[tour]
    m_s = ps[0] / ps[1] if ps[1] > 2000 else m_all
    return m_all, m_s


def _server_rate(va: list, vs: list, m_all: float, m_s: float) -> float:
    """Shrunk aces per service game against an AVERAGE returner: the player's
    all-surface rate shrunk to the tour mean, the surface rate shrunk to that
    x the tour's surface ratio. va / vs = [aces, returner-weighted games, n]."""
    g_all = (va[0] + K_SG * m_all) / (va[1] + K_SG)
    return (vs[0] + K_SG * g_all * (m_s / m_all)) / (vs[1] + K_SG)


def _returner_factor(va: list, vs: list) -> float:
    """Aces allowed / aces the servers would hit against an average returner,
    all-surface shrunk to 1, surface shrunk to the all-surface factor."""
    f_all = (va[0] + K_RET) / (va[1] + K_RET)
    return (vs[0] + K_RET * f_all) / (vs[1] + K_RET)


def replay(rows) -> dict:
    """Replay (event_id, ts, tour, surface, status_code, home_id, away_id,
    home_name, away_name, compact_stats) rows IN DATE ORDER into the rating
    sums. Pure: the database build and the local verification share it.

    OPPONENT QUALITY ON BOTH SIDES (FREEZE_LOG 30 — operator: "opponents
    quality should be looked at as well, obviously an itf player will not face
    as many aces as if they were facing a tour level player"). Each service
    game a server plays counts as the RETURNER's factor at the time, so his
    rate is aces against an average returner — an ITF server's rate built
    against weak returners is deflated to the common scale. Each returner's
    expectation is the server's rate on that same scale x the games played. The
    two are updated together, match by match, so both ratings sit on one scale
    across ITF, Challenger, WTA 125 and tour level."""
    srv: dict = {}        # (pid, surf|"All") -> [A, sum(SG x returner factor), n, t]
    ret: dict = {}        # (pid, surf|"All") -> [aces allowed, expected, n, t]
    pop_sg: dict = {}     # (tour, surf|"All") -> [A, SG]
    names: dict = {}
    n_matches = n_sides = 0
    _zero = [0.0, 0.0, 0.0]
    for (eid, ts, tour, surf, sc, hid, aid, hn, an, cs) in rows:
        if not cs or sc != 100 or surf not in _SURFACES or tour not in ("ATP", "WTA"):
            continue
        n_matches += 1
        names[hid], names[aid] = hn, an
        for si, S, R in ((0, hid, aid), (2, aid, hid)):
            A = _stat(cs, "aces", si)
            SP = _stat(cs, "first serve", si + 1)
            SG = _stat(cs, "service games played", si)
            if A is None or not SP or SP < 15 or not SG:
                continue
            n_sides += 1
            m_all, m_s = _mu_sg(pop_sg, tour, surf)
            # ── both ratings BEFORE this match ──
            a_all, a_s = srv.get((S, "All")), srv.get((S, surf))
            g = _server_rate(_decay(a_all[:3], a_all[3], ts) if a_all else _zero,
                             _decay(a_s[:3], a_s[3], ts) if a_s else _zero, m_all, m_s)
            b_all, b_s = ret.get((R, "All")), ret.get((R, surf))
            r = _returner_factor(_decay(b_all[:3], b_all[3], ts) if b_all else _zero,
                                 _decay(b_s[:3], b_s[3], ts) if b_s else _zero)
            # ── update: the server's games weighted by THIS returner's factor,
            #    the returner's expectation from the server's joint rate ──
            for key, store, vals in (((S, "All"), srv, [A, SG * r, 1.0]),
                                     ((S, surf), srv, [A, SG * r, 1.0]),
                                     ((R, "All"), ret, [A, g * SG, 1.0]),
                                     ((R, surf), ret, [A, g * SG, 1.0])):
                cur = store.get(key)
                base = _decay(cur[:3], cur[3], ts) if cur else [0.0, 0.0, 0.0]
                store[key] = [base[0] + vals[0], base[1] + vals[1], base[2] + vals[2], ts]
            for key in ((tour, "All"), (tour, surf)):
                p = pop_sg.setdefault(key, [0.0, 0.0])
                p[0] += A
                p[1] += SG
    return {"srv_sg": srv, "ret": ret, "pop_sg": pop_sg, "names": names,
            "matches": n_matches, "sides": n_sides}


def _package(rep: dict, now: float) -> dict:
    srv_sg, ret, pop_sg, names = rep["srv_sg"], rep["ret"], rep["pop_sg"], rep["names"]
    players: dict = {}
    for store, tag in ((srv_sg, "sg"), (ret, "ret")):
        for (pid, surf), v in store.items():
            d = _decay(v[:3], v[3], now)
            players.setdefault(str(pid), {}).setdefault(tag, {})[surf] = [round(x, 4) for x in d]
    for pid, d in players.items():
        try:
            nm = names.get(int(pid))
        except (TypeError, ValueError):
            nm = None
        if nm:
            d["name"] = nm
    return {"built_at": now, "params": {"H_DAYS": H_DAYS, "K_ALL": K_ALL, "K_SURF": K_SURF,
                                        "K_RET": K_RET, "K_SG": K_SG},
            "pop_sg": {f"{k[0]}|{k[1]}": v for k, v in pop_sg.items()},
            "players": players, "matches": rep["matches"], "sides": rep["sides"]}


def _db_rows():
    """Corpus rows with cached statistics, in date order, in batches."""
    from . import database as db
    from .stat_corpus import compact_stats
    last_ts, last_e, batch = -1, -1, 3000
    while True:
        with db._session() as s:
            ms = (s.query(db.TennisMatch)
                   .filter((db.TennisMatch.start_timestamp > last_ts)
                           | ((db.TennisMatch.start_timestamp == last_ts)
                              & (db.TennisMatch.event_id > last_e)))
                   .order_by(db.TennisMatch.start_timestamp, db.TennisMatch.event_id)
                   .limit(batch).all())
            if not ms:
                return
            last_ts, last_e = ms[-1].start_timestamp or 0, ms[-1].event_id
            keys = [f"ss_stats_{m.event_id}" for m in ms]
            cached = {}
            for ce in s.query(db.CacheEntry).filter(db.CacheEntry.cache_key.in_(keys)).all():
                try:
                    cached[ce.cache_key] = compact_stats(json.loads(ce.value))
                except Exception:  # noqa: BLE001
                    continue
            rows = [(m.event_id, m.start_timestamp or 0, m.tour, m.surface, m.status_code,
                     m.home_id, m.away_id, m.home_name, m.away_name,
                     cached.get(f"ss_stats_{m.event_id}")) for m in ms]
        for r in rows:
            yield r
        if len(ms) < batch:
            return


def build() -> dict:
    """Replay the corpus with cached statistics and store the final ratings.
    Returns a summary. Never fetches from Sofascore."""
    from . import database as db
    if not getattr(db, "_READY", False) or db.TennisMatch is None:
        return {"ok": False, "error": "database not ready"}
    t0 = time.time()
    out = _package(replay(_db_rows()), time.time())
    try:
        db.cache_set(CACHE_KEY, out, ttl_seconds=None)
    except Exception as exc:  # noqa: BLE001
        logger.warning("ace ratings persist failed: %s", str(exc)[:160])
    with _lock:
        _state["ratings"] = out
        _state["loaded_at"] = time.time()
    summary = {"ok": True, "matches": out["matches"], "sides": out["sides"],
               "players": len(out["players"]), "seconds": round(time.time() - t0, 1)}
    logger.info("ACE_RATINGS | built | %s", summary)
    return summary


def _ratings():
    r = _state.get("ratings")
    if r is not None:
        return r
    with _lock:
        if _state.get("ratings") is not None:
            return _state["ratings"]
        try:
            from . import database as db
            r = db.cache_get(CACHE_KEY)
        except Exception:  # noqa: BLE001
            r = None
        if isinstance(r, dict) and r.get("players"):
            _state["ratings"] = r
            _state["loaded_at"] = time.time()
        return _state.get("ratings")


def available() -> bool:
    r = _ratings()
    return bool(r and r.get("players"))


def lookup(server_id, returner_id, surface: str, tour: str) -> dict | None:
    """The server's shrunk aces per service game on this surface, the tour
    mean, the server's strength, and the returner's shrunk aces-allowed
    factor — computed exactly as in the fitted study. None when the ratings
    table has not been built."""
    r = _ratings()
    if not r or not r.get("players"):
        return None
    tour = "WTA" if str(tour or "").upper() == "WTA" else "ATP"
    surf = surface if surface in _SURFACES else "Hard"
    now = time.time()
    built = float(r.get("built_at") or now)
    pop = r.get("pop_sg") or {}
    pa = pop.get(f"{tour}|All") or [0.0, 0.0]
    ps = pop.get(f"{tour}|{surf}") or [0.0, 0.0]
    mu_all = pa[0] / pa[1] if pa[1] > 2000 else _MU_SG_FALLBACK[tour]
    mu_s = ps[0] / ps[1] if ps[1] > 2000 else mu_all
    P = r["players"]
    sp = P.get(str(server_id)) or {}
    rp = P.get(str(returner_id)) or {}
    ga = _decay((sp.get("sg") or {}).get("All") or [0.0, 0.0, 0.0], built, now)
    gs = _decay((sp.get("sg") or {}).get(surf) or [0.0, 0.0, 0.0], built, now)
    g_all = (ga[0] + K_SG * mu_all) / (ga[1] + K_SG)
    g_surf = (gs[0] + K_SG * g_all * (mu_s / mu_all)) / (gs[1] + K_SG)
    ra = _decay((rp.get("ret") or {}).get("All") or [0.0, 0.0, 0.0], built, now)
    rs = _decay((rp.get("ret") or {}).get(surf) or [0.0, 0.0, 0.0], built, now)
    supp_all = (ra[0] + K_RET) / (ra[1] + K_RET)
    supp_s = (rs[0] + K_RET * supp_all) / (rs[1] + K_RET)
    return {"g_surf": g_surf, "g_all": g_all, "mu_sg": mu_s, "strength": g_surf / mu_s,
            "supp": supp_s, "supp_all": supp_all,
            "n_srv": round(ga[2], 1), "n_srv_surf": round(gs[2], 1),
            "n_ret": round(ra[2], 1), "n_ret_surf": round(rs[2], 1),
            "server_name": sp.get("name"), "returner_name": rp.get("name"),
            "built_at": built}


def multiplier(lk: dict, surface: str, tour: str, pace_delta: float = 0.0,
               elevation_m: float = None, indoor: bool = False) -> tuple:
    """(multiplier on rate x service games, parts) from the fitted coefficients."""
    s = max(1e-6, float(lk["strength"]))
    lr = math.log(max(0.2, float(lk["supp"])))
    ls = math.log(s)
    terms = {
        "const": COEF["const"],
        "returner": (COEF["log_ret"] + COEF["ret_x_strength"] * ls) * lr,
        "strength": COEF["log_strength"] * ls,
        "pace": COEF["pace"] * (float(pace_delta or 0.0) / 10.0),
        "altitude": COEF["elev_km"] * (max(0.0, float(elevation_m or 0.0)) / 1000.0),
        "indoor": COEF["indoor"] if indoor else 0.0,
        "surface": (COEF["clay"] if surface == "Clay" else COEF["grass"] if surface == "Grass" else 0.0),
        "tour": COEF["wta"] if str(tour or "").upper() == "WTA" else 0.0,
    }
    return math.exp(sum(terms.values())), {k: round(math.exp(v), 4) for k, v in terms.items()}


def status() -> dict:
    r = _ratings()
    return {"available": bool(r and r.get("players")),
            "built_at": (datetime.fromtimestamp(r["built_at"], timezone.utc).isoformat(timespec="seconds")
                         if r and r.get("built_at") else None),
            "players": len((r or {}).get("players") or {}), "matches": (r or {}).get("matches"),
            "building": _state["building"], "last_build": _state["last_build"],
            "last_error": _state["last_error"], "daily": _state["daily"]}


def start_build() -> bool:
    if _state["building"]:
        return False

    def _body():
        _state["building"] = True
        try:
            _state["last_build"] = build()
            _state["last_error"] = None
        except Exception as exc:  # noqa: BLE001
            logger.exception("ACE_RATINGS build failed")
            _state["last_error"] = str(exc)[:200]
        finally:
            _state["building"] = False
    threading.Thread(target=_body, name="ace-ratings-build", daemon=True).start()
    return True


def start_daily() -> None:
    """Build once at startup when the stored ratings are missing or older than
    36h, then every day at 06:15 ET — after the 05:30 corpus refresh, hours
    before any board."""
    if (os.getenv("ACE_RATINGS_DAILY", "1") or "1").strip().lower() not in ("1", "true", "yes", "on"):
        return

    def _next():
        try:
            from zoneinfo import ZoneInfo
            et = ZoneInfo("America/New_York")
        except Exception:  # noqa: BLE001
            et = timezone(timedelta(hours=-4))
        now = datetime.now(et)
        nxt = now.replace(hour=6, minute=15, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        return nxt.astimezone(timezone.utc)

    def _loop():
        try:
            r = _ratings()
            if not r or (time.time() - float(r.get("built_at") or 0)) > 36 * 3600:
                time.sleep(15)            # let startup settle; projections fall back until built
                _state["last_build"] = build()
        except Exception as exc:  # noqa: BLE001
            logger.exception("ACE_RATINGS startup build failed")
            _state["last_error"] = str(exc)[:200]
        while True:
            nxt = _next()
            _state["daily"]["next_at"] = nxt.isoformat(timespec="seconds")
            time.sleep(max(60.0, (nxt - datetime.now(timezone.utc)).total_seconds()))
            try:
                _state["last_build"] = build()
                _state["last_error"] = None
            except Exception as exc:  # noqa: BLE001
                logger.exception("ACE_RATINGS daily build failed")
                _state["last_error"] = str(exc)[:200]
            _state["daily"]["last_run"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    threading.Thread(target=_loop, name="ace-ratings-daily", daemon=True).start()
