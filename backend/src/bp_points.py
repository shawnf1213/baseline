"""
Break Points Won — the matchup break level from opponent-adjusted break rates
(level program step 2, operator 2026-10-22, FREEZE_LOG 51). ATP ONLY.

THE PROBLEM. The production chain (props.project_break_points, C1-C6)
multiplies per-player Sofascore averages — the opponent's break points faced
per match, the returner's conversion, serve-quality gates — none of them
adjusted for the opponents they were earned against ("return rates are not
opponent-adjusted (a Challenger returner faces weaker serves)", its own
comment). On the 153 posted Break Points Won picks that logged it, its
P(over) scored Brier 0.273 (worse than always saying 50%): it said 64% for the
posted side and the side won 53%.

THE MODEL (analysis/bp_points/, frozen from fit_params.json). The unit is the
RETURN GAME — a converted break point ends the service game, so Break Points
Won = breaks = the server's break points faced minus saved. One walk-forward
replay of every match with cached statistics keeps, per player and level (all
surfaces / surface / indoor-outdoor hard), decayed (half-life 365 days):

  returner   breaks over the breaks his/her servers would have conceded to an
             average returner (each server's concession factor at the time)
  server     breaks conceded over what his/her returners would have broken
             against an average server

— one scale from ITF to tour, so a Challenger returner's breaks against weak
servers count for what they were. Shrunk by sample: all-surface toward 1 at 30
pseudo-games, surface toward the all-surface factor at 300, indoor/outdoor hard
toward the surface factor at 300 (chosen on the last half-year of training).
Breaks per return game = exp(w . [1, log returner, log server, log tour rate
on this surface/court, WTA]), Poisson-fitted on 2024-07..2025-12. The matchup
level handed to the production mixture is base_pop x rate / tour-level rate
(props.bp_scenario_mixture's scale: its scenario means are tour-level).

WHY ATP ONLY. On the posted picks: ATP Brier 0.281 (chain) -> 0.221, WTA
0.269 -> 0.274 — WTA lost, and on the 2026 replay its raw-rate version did as
well, so WTA keeps the chain. Explicit level terms on top were fitted and
REJECTED: the mixture already conditions breaks on the match outcome through
the (level-calibrated) win probability, and the terms counted the gap twice.

Built at startup when missing or older than 36 h, then daily 06:30 ET. Until
built (or for a player with no statistics), the chain's number stands.
BP_POINTS=0 is the escape hatch.
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.bp_points")

CACHE_KEY = "bp_points_v1"
ENABLED = (os.getenv("BP_POINTS", "1") or "1").strip().lower() not in ("0", "false", "no", "off")
TOURS = ("ATP",)                              # shipped where it won
H_DAYS = 365.0
LAM = math.log(2) / (H_DAYS * 86400.0)
LV = {"ATP": 2, "WTA": 2, "Challenger": 1, "WTA 125": 1, "ITF Men": 0, "ITF Women": 0}
SURFS = ("Hard", "Clay", "Grass")
K_ACC = 30.0                                  # inside the replay (x0.25 expected breaks)
K1, K2, K3 = 30.0, 300.0, 300.0               # fitted shrinkage (fit_params.json "joint")
W = (-0.6087466, 1.0235034, 1.0733207, 0.5684477, 0.2195588)  # [const, log returner, log server, log tour rate, WTA]
POP_MIN = 2000.0
_lock = threading.Lock()
_state = {"pkg": None, "building": False, "last_build": None, "last_error": None,
          "daily": {"next_at": None, "last_run": None}}


def _io(surf, indoor) -> str | None:
    if surf == "Hard":
        return "HardIn" if indoor else "HardOut"
    return surf if surf in SURFS else None


class Replay:
    """analysis/bp_points/replay.py's joint accumulators, line for line."""

    def __init__(self):
        self.JR, self.JS, self.POP = {}, {}, {}

    @staticmethod
    def _get(d, k, now, width):
        v = d.get(k)
        if v is None:
            return [0.0] * width
        f = math.exp(-LAM * max(0.0, now - v[-1]))
        return [x * f for x in v[:-1]]

    def _add(self, d, k, now, vals):
        cur = self._get(d, k, now, len(vals))
        d[k] = [a + b for a, b in zip(cur, vals)] + [now]

    def mu(self, tour, lvl):
        p = self.POP.get((tour, lvl))
        if p and p[1] > POP_MIN:
            return p[0] / p[1]
        p = self.POP.get((tour, "All"))
        return p[0] / p[1] if p and p[1] > POP_MIN else (0.20 if tour == "ATP" else 0.30)

    def _jfac(self, d, pid, lvl, ts):
        b, e, _ = self._get(d, (pid, lvl), ts, 3)
        return (b + K_ACC * 0.25) / (e + K_ACC * 0.25)

    def update(self, x: dict) -> None:
        if x.get("sc") != 100 or x.get("tour") not in TOURS or x.get("w") not in (1, 2):
            return
        st = x.get("st") or {}
        ts, tour, surf = x["ts"], x["tour"], x.get("surf")
        io = _io(surf, x.get("ind"))
        h, a = x["h"], x["a"]

        def g(name, j, si):
            v = st.get(name)
            return v[2 * si + j] if v and v[2 * si + j] is not None else None

        sides = []
        for si in (0, 1):
            R, S = (h, a) if si == 0 else (a, h)
            so = 1 - si
            saved, faced = g("break points saved", 0, so), g("break points saved", 1, so)
            rg = g("return games played", 0, si) or g("service games played", 0, so)
            if faced is None or saved is None or not rg or rg < 4:
                return
            sides.append((R, S, float(faced - saved), float(rg)))
        keys = ["All"] + ([surf] if surf in SURFS else []) + ([io] if surf == "Hard" else [])
        for R, S, B, RG in sides:
            for k in keys:
                m = self.mu(tour, k)
                fs = self._jfac(self.JS, S, k, ts)
                fr = self._jfac(self.JR, R, k, ts)
                self._add(self.JR, (R, k), ts, [B, RG * m * fs, RG])
                self._add(self.JS, (S, k), ts, [B, RG * m * fr, RG])
                p = self.POP.setdefault((tour, k), [0.0, 0.0])
                p[0] += B
                p[1] += RG
            if LV.get(x.get("cat") or tour, 2) == 2:
                p = self.POP.setdefault((tour, "lvl2"), [0.0, 0.0])
                p[0] += B
                p[1] += RG

    def package(self, now: float) -> dict:
        def enc(d):
            return {f"{pid}|{lvl}": [round(v, 5) for v in vals[:-1]] + [vals[-1]] for (pid, lvl), vals in d.items()}
        return {"version": 1, "built_at": now, "JR": enc(self.JR), "JS": enc(self.JS),
                "POP": {f"{t}|{k}": v for (t, k), v in self.POP.items()}}


def _db_rows():
    """Every result with cached statistics, in DATE order (src/ace_points._db_rows
    plus the category and winner the break replay needs)."""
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
            keep = [m for m in ms if m.status_code == 100 and m.tour in TOURS and m.winner in (1, 2)]
            keys = [f"ss_stats_{m.event_id}" for m in keep]
            cached = {}
            if keys:
                for ce in s.query(db.CacheEntry).filter(db.CacheEntry.cache_key.in_(keys)).all():
                    try:
                        cached[ce.cache_key] = compact_stats(json.loads(ce.value))
                    except Exception:  # noqa: BLE001
                        continue
            rows = [{"e": m.event_id, "ts": m.start_timestamp or 0, "tour": m.tour, "cat": m.category,
                     "surf": m.surface, "ind": 1 if m.indoor else 0, "h": m.home_id, "a": m.away_id,
                     "w": m.winner, "sc": m.status_code, "st": cached.get(f"ss_stats_{m.event_id}")}
                    for m in keep]
        for r in rows:
            if r["st"]:
                yield r
        if len(ms) < batch:
            return


def build() -> dict:
    from . import database as db
    if not getattr(db, "_READY", False) or db.TennisMatch is None:
        return {"ok": False, "error": "database not ready"}
    t0 = time.time()
    rp = Replay()
    n = 0
    for r in _db_rows():
        rp.update(r)
        n += 1
    pkg = rp.package(time.time())
    pkg["matches"] = n
    try:
        db.cache_set(CACHE_KEY, pkg, ttl_seconds=None)
    except Exception as exc:  # noqa: BLE001
        logger.warning("bp points persist failed: %s", str(exc)[:160])
    with _lock:
        _state["pkg"] = pkg
    out = {"ok": True, "matches": n, "returners": len(pkg["JR"]), "seconds": round(time.time() - t0, 1)}
    logger.info("BP_POINTS | built | %s", out)
    return out


def _pkg():
    pk = _state.get("pkg")
    if pk is not None:
        return pk
    with _lock:
        if _state.get("pkg") is not None:
            return _state["pkg"]
        try:
            from . import database as db
            pk = db.cache_get(CACHE_KEY)
        except Exception:  # noqa: BLE001
            pk = None
        if isinstance(pk, dict) and pk.get("JR"):
            _state["pkg"] = pk
        return _state.get("pkg")


def _read(pk, side: str, pid, lvl, now):
    v = (pk.get(side) or {}).get(f"{pid}|{lvl}")
    if not v:
        return [0.0, 0.0, 0.0]
    f = math.exp(-LAM * max(0.0, now - float(v[-1])))
    return [float(x) * f for x in v[:-1]]


def _mu(pk, tour, lvl):
    p = (pk.get("POP") or {}).get(f"{tour}|{lvl}")
    if p and p[1] > POP_MIN:
        return p[0] / p[1]
    p = (pk.get("POP") or {}).get(f"{tour}|All")
    return p[0] / p[1] if p and p[1] > POP_MIN else (0.20 if tour == "ATP" else 0.30)


def _factor(pk, side, pid, surf, io, now):
    bA, eA, nA = _read(pk, side, pid, "All", now)
    bS, eS, _ = _read(pk, side, pid, surf, now) if surf else (0.0, 0.0, 0.0)
    bI, eI, _ = _read(pk, side, pid, io, now) if io else (0.0, 0.0, 0.0)
    fA = (bA + K1) / (eA + K1)
    fS = (bS + K2 * fA) / (eS + K2)
    f = (bI + K3 * fS) / (eI + K3) if surf == "Hard" else fS
    return f, nA


def matchup(returner_id, server_id, surface, tour, *, indoor=False, best_of_5=False,
            now: float = None) -> dict | None:
    """The matchup break level for the props.bp_scenario_mixture scale, or None
    (tour not shipped, package not built, or no statistics for a side)."""
    t = (tour or "").upper()
    if not ENABLED or t not in TOURS or not returner_id or not server_id:
        return None
    pk = _pkg()
    if not pk:
        return None
    now = time.time() if now is None else now
    surf = surface if surface in SURFS else None
    io = _io(surf, indoor)
    fr, n_r = _factor(pk, "JR", returner_id, surf, io, now)
    fs, n_s = _factor(pk, "JS", server_id, surf, io, now)
    if n_r <= 0 or n_s <= 0:
        return None                          # a side with no statistics: the chain stands
    mu_io = _mu(pk, t, io or surf or "All")
    rate = math.exp(W[0] + W[1] * math.log(max(fr, 0.05)) + W[2] * math.log(max(fs, 0.05))
                    + W[3] * math.log(mu_io) + W[4] * (t == "WTA"))
    from .calculations import props as P
    base_pop = P._BP_BASE_POP_BO5 if best_of_5 else P._BP_BASE_POP.get(t, P._BP_BASE_POP["ATP"])
    mu_ref = _mu(pk, t, "lvl2")
    return {"base": base_pop * rate / mu_ref, "rate_per_return_game": rate, "tour_level_rate": mu_ref,
            "returner_factor": fr, "server_factor": fs, "returner_games": round(n_r, 1),
            "server_games": round(n_s, 1), "built_at": pk.get("built_at")}


def status() -> dict:
    pk = _pkg() or {}
    return {"enabled": ENABLED, "tours": list(TOURS), "built_at": pk.get("built_at"),
            "matches": pk.get("matches"), "returners": len(pk.get("JR") or {}),
            "building": _state["building"], "last_build": _state["last_build"],
            "last_error": _state["last_error"], "daily": _state["daily"]}


def start_daily() -> None:
    """Build at startup when missing or older than 36 h, then daily 06:30 ET."""
    if not ENABLED:
        return

    def _next():
        try:
            from zoneinfo import ZoneInfo
            et = ZoneInfo("America/New_York")
        except Exception:  # noqa: BLE001
            et = timezone(timedelta(hours=-4))
        now = datetime.now(et)
        nxt = now.replace(hour=6, minute=30, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        return nxt.astimezone(timezone.utc)

    def _once():
        _state["building"] = True
        try:
            _state["last_build"] = build()
            _state["last_error"] = None
        except Exception as exc:  # noqa: BLE001
            logger.exception("BP_POINTS build failed")
            _state["last_error"] = str(exc)[:200]
        finally:
            _state["building"] = False

    def _loop():
        pk = _pkg()
        if not pk or (time.time() - float(pk.get("built_at") or 0)) > 36 * 3600:
            time.sleep(70)                 # after the ace-points / level builds have begun
            _once()
        while True:
            nxt = _next()
            _state["daily"]["next_at"] = nxt.isoformat(timespec="seconds")
            time.sleep(max(60.0, (nxt - datetime.now(timezone.utc)).total_seconds()))
            _once()
            _state["daily"]["last_run"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    threading.Thread(target=_loop, name="bp-points-daily", daemon=True).start()
