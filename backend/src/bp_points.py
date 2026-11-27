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

THE ROLLING LEVEL CALIBRATION (2026-11-24, FREEZE_LOG 114; operator: "lock in
on ... challenger data for tennis"). The rate above reads the population on an
all-time scale, so it cannot follow the break environment of the season at a
level: at men's Challengers, breaks ran 7-14% ABOVE the rate every September
to January (2025 and 2026 alike) and 9-14% below it February to June, and the
rate's level-gap error pointed the same way (a higher-level returner's breaks
under-read by 10%, a lower-level one's over-read by 17%: thin-data low-level
opponents are shrunk toward the all-level average). Each daily build now also
keeps every player's 365-day level (tour 2 / Challenger 1 / ITF 0, from the
same matches the replay reads) and, per LEVEL BAND of a match (the mean of the
two players' levels: < 0.75, 0.75-1.25, 1.25-1.75, >= 1.75), the breaks over
the rate's own pre-match prediction across the 60 days before the build,
shrunk with 200 pseudo-breaks. matchup() multiplies the rate by its band's
factor (best of three only — the fit and the test were best of three) and
returns the match level for the mixture's level split (props.bp_scenario_mixture).
Walk-forward 2026 replay and every graded ATP priced play: see FREEZE_LOG 114.
BP_LEVEL_CAL=0 restores the uncalibrated rate.

CHALLENGER v CHALLENGER (2026-11-24, FREEZE_LOG 116; operator: "challenger vs
challenger matches for end of the year to be calibrated specifically for
challenger vs challenger matchups when detected even during qualifying rounds
for main tour tournaments"). The levels come from EVERY completed result (the
level-calibrated Elo's source), not only matches with statistics, and a match
is CHALLENGER v CHALLENGER when both players' 365-day level is below 1.5 with
at least 5 matches each — read off the PLAYERS, so a qualifying round at a
tour event between two Challenger-level players is one. Those matches have a
calibration cell of their own ("cvc"); every other match keeps its mean-level
band, so a tour player against a local wildcard is no longer averaged into the
Challenger band.

WOMEN'S CHALLENGER v CHALLENGER (2026-11-27, FREEZE_LOG 119; operator: "womens
low tier challenger break points needs to be looked at and calibrated"). The
WTA kept the chain above because it lost overall on the posted picks. Below tour
level the chain's returner and server factors are measured against the WTA TOUR
average (32% return games won, 68% hold, "ranked outside 100"), while both
players' histories were earned against 125/ITF-level opposition. A Challenger-
level returner who breaks a lot against Challenger-level servers therefore reads
as an elite returner: walk-forward replay of the chain (2025-07..2026-11, women's
Challenger v Challenger, 8,594 player-matches), actual over the chain's mixture
mean ran 1.033 for its weakest returner factor and 0.923 for its strongest,
where this rate stays 0.958-1.029 across the same groups. On 2026 (5,521 player-
matches, the same win probability and trailing line for both), this rate scored
hit 65.7% v 62.9%, Brier 0.2177 v 0.2263 and mean absolute error 1.649 v 1.702
breaks, ahead in all eleven months, at WTA 125 events and in tour-event
qualifying alike. So a WTA match with BOTH players below level 1.5 (the same
detection as FREEZE_LOG 116, so qualifying rounds count) now takes this rate;
every other WTA match keeps the chain. No level calibration for the women: the
rate is already calibrated there (actual / predicted breaks 0.987 per return
game, 1.011 per match), and the rolling factor, an event-conditions factor and
a level split were each tested and added nothing. The build reads WTA rows only
while this is on, and never into the men's calibration cells.
Released 2026-11-27 (operator: "ship it now"), 2026.11.27-wta-cvc. BP_WTA_CVC=0
turns it off (the chain for every WTA match, and the build is exactly the men's).
"""
from __future__ import annotations

import bisect
import collections
import json
import logging
import math
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.bp_points")

CACHE_KEY = "bp_points_v2"
CACHE_KEY_V1 = "bp_points_v1"                 # read while v2 has not been built yet (no calibration)
ENABLED = (os.getenv("BP_POINTS", "1") or "1").strip().lower() not in ("0", "false", "no", "off")
LEVEL_CAL = (os.getenv("BP_LEVEL_CAL", "1") or "1").strip().lower() not in ("0", "false", "no", "off")
CAL_DAYS = 60.0                               # trailing window of the level calibration
CAL_K = 200.0                                 # pseudo-breaks the calibration is shrunk with
CAL_BANDS = (0.75, 1.25, 1.75)                # match-level band edges (mean of the two 365-day levels)
CVC_LEVEL_MAX = 1.5                           # FREEZE_LOG 116: both players below this = Challenger v Challenger
LEVEL_MIN_N = 5                               # matches in the 365 days before a player's level counts
LEVEL_WINDOW_S = 365 * 86400
SET_RE = re.compile(r"(\d+)-(\d+)")
GS = ("australian open", "roland garros", "french open", "wimbledon", "us open")
TOURS = ("ATP",)                              # shipped where it won (every ATP match)
# FREEZE_LOG 119: women's Challenger v Challenger only. Released 2026-11-27
# (operator: "ship it now"); BP_WTA_CVC=0 turns it off, and the build then reads
# the men's rows alone, exactly as before.
WTA_CVC = (os.getenv("BP_WTA_CVC", "1") or "1").strip().lower() in ("1", "true", "yes", "on")
BUILD_TOURS = TOURS + (("WTA",) if WTA_CVC else ())


def _ns(tour, pid) -> str:
    """A women's player's key (FREEZE_LOG 119). The source reuses some player ids
    across tours (48 in the corpus through 11/27: ITF Women rows carrying an id
    that also appears in men's rows), so every tour outside TOURS keeps its
    players' sums and levels under "<tour>:<id>", where a man's can never be."""
    return f"{tour}:{pid}"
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


def _lvl(c, default=None):
    """A 365-day level from [ITF, Challenger, tour] counts (tour 2, Challenger 1,
    ITF 0); `default` with fewer than LEVEL_MIN_N matches."""
    n = sum(c) if c else 0
    return (2.0 * c[2] + c[1]) / n if n >= LEVEL_MIN_N else default


def _band(la: float) -> int:
    return bisect.bisect(CAL_BANDS, la)


def _cell(c_r, c_s, fallback=None):
    """(calibration cell, match level) for a returner's and a server's level
    counts (FREEZE_LOG 116): "cvc" when both players are known and below
    CVC_LEVEL_MAX — Challenger v Challenger, whatever the event — else the
    band of the mean of the known levels (`fallback`, the event's level, when
    neither is known; then the level is None for the mixture's split)."""
    lr, ls = _lvl(c_r), _lvl(c_s)
    known = [x for x in (lr, ls) if x is not None]
    la = (sum(known) / len(known)) if known else None
    if lr is not None and ls is not None and lr < CVC_LEVEL_MAX and ls < CVC_LEVEL_MAX:
        return "cvc", la
    if la is None:
        return (str(_band(float(fallback))) if fallback is not None else None), None
    return str(_band(la)), la


def _bo5(x: dict) -> bool:
    """analysis/bp_points/replay.py's best-of-five read: four or more sets, or an
    ATP slam main draw."""
    sets = SET_RE.findall(x.get("score") or "")
    tname = (x.get("t") or "").lower()
    return len(sets) >= 4 or (x.get("tour") == "ATP" and any(g in tname for g in GS)
                              and "qualif" not in (x.get("rnd") or "").lower() and "qualif" not in tname)


class Replay:
    """analysis/bp_points/replay.py's joint accumulators, line for line — plus
    (FREEZE_LOG 114) every player's 365-day level and the level calibration's
    sums: per match-level band, the breaks and the rate's own pre-match
    prediction for best-of-three matches since `cal_since`. `tours` are the
    tours replayed (FREEZE_LOG 119: the WTA too while BP_WTA_CVC is on); the
    calibration sums are the men's alone whatever is replayed."""

    def __init__(self, cal_since: float = None, tours=None):
        self.JR, self.JS, self.POP = {}, {}, {}
        self.LVQ = collections.defaultdict(collections.deque)
        self.LVC = collections.defaultdict(lambda: [0, 0, 0])
        self.cal_since = cal_since
        self.tours = tuple(tours) if tours else BUILD_TOURS
        self.CAL = {}                      # band -> [breaks, predicted breaks, records]

    def levels(self, pid, ts) -> list:
        q, c = self.LVQ[pid], self.LVC[pid]
        while q and q[0][0] < ts - LEVEL_WINDOW_S:
            _, lv = q.popleft()
            c[lv] -= 1
        return list(c)

    def _read_factor(self, d, pid, surf, io, ts):
        """bp_points._factor on the live accumulators at `ts` (the same shrinkage)."""
        bA, eA, nA = self._get(d, (pid, "All"), ts, 3)
        bS, eS, _ = self._get(d, (pid, surf), ts, 3) if surf else (0.0, 0.0, 0.0)
        bI, eI, _ = self._get(d, (pid, io), ts, 3) if io else (0.0, 0.0, 0.0)
        fA = (bA + K1) / (eA + K1)
        fS = (bS + K2 * fA) / (eS + K2)
        return ((bI + K3 * fS) / (eI + K3) if surf == "Hard" else fS), nA

    def predicted_rate(self, R, S, tour, surf, io, ts):
        """The rate matchup() would have read for this returner v server at `ts`."""
        surf = surf if surf in SURFS else None
        fr, nr = self._read_factor(self.JR, R, surf, io, ts)
        fs, ns = self._read_factor(self.JS, S, surf, io, ts)
        if nr <= 0 or ns <= 0:
            return None
        mu_io = self.mu(tour, io or surf or "All")
        return math.exp(W[0] + W[1] * math.log(max(fr, 0.05)) + W[2] * math.log(max(fs, 0.05))
                        + W[3] * math.log(mu_io) + W[4] * (tour == "WTA"))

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
        if x.get("sc") != 100 or x.get("tour") not in self.tours or x.get("w") not in (1, 2):
            return
        if x.get("tour") not in TOURS:                        # FREEZE_LOG 119: see _ns
            x = dict(x, h=_ns(x["tour"], x["h"]), a=_ns(x["tour"], x["a"]))
        h, a, ts = x["h"], x["a"], x["ts"]
        lv_ev = LV.get(x.get("cat") or x["tour"], 2)
        pre = (self.levels(h, ts), self.levels(a, ts))        # 365-day levels BEFORE this match
        try:
            self._update(x, pre, lv_ev)
        finally:                                              # every match counts toward the levels
            for pid in (h, a):
                self.LVQ[pid].append((ts, lv_ev))
                self.LVC[pid][lv_ev] += 1

    def _update(self, x: dict, pre, lv_ev) -> None:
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
        # ── the level calibration's sums: the rate's PRE-MATCH prediction, in the
        # match's cell (Challenger v Challenger, or its mean-level band) ──
        if (self.cal_since is not None and ts >= self.cal_since and tour in TOURS
                and SET_RE.search(x.get("score") or "") and not _bo5(x)):
            key, _ = _cell(pre[0], pre[1], fallback=lv_ev)
            cell = self.CAL.setdefault(key, [0.0, 0.0, 0])
            for R, S, B, RG in sides:
                rt = self.predicted_rate(R, S, tour, surf, io, ts)
                if rt is not None:
                    cell[0] += B
                    cell[1] += rt * RG
                    cell[2] += 1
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
        lv = {}
        for pid in list(self.LVC):
            c = self.levels(pid, now)
            if sum(c) > 0:
                lv[str(pid)] = c
        return {"version": 2, "built_at": now, "tours": list(self.tours), "JR": enc(self.JR), "JS": enc(self.JS),
                "POP": {f"{t}|{k}": v for (t, k), v in self.POP.items()},
                "LV": lv,
                "CAL": {str(b): round((v[0] + CAL_K) / (v[1] + CAL_K), 5) for b, v in self.CAL.items()},
                "CAL_SUMS": {str(b): [round(v[0], 2), round(v[1], 2), v[2]] for b, v in self.CAL.items()},
                "cal_since": self.cal_since}


def _db_rows():
    """Every completed result in DATE order (src/ace_points._db_rows plus the
    category and winner the break replay needs). Rows without cached
    statistics carry st=None: they count toward the players' levels only
    (FREEZE_LOG 116), never toward the break sums."""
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
            keep = [m for m in ms if m.status_code == 100 and m.tour in BUILD_TOURS and m.winner in (1, 2)]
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
                     "w": m.winner, "sc": m.status_code, "st": cached.get(f"ss_stats_{m.event_id}"),
                     "t": m.tournament, "rnd": m.round_name, "score": m.score}
                    for m in keep]
        for r in rows:
            yield r                     # st None: the levels only (FREEZE_LOG 116)
        if len(ms) < batch:
            return


def build() -> dict:
    from . import database as db
    if not getattr(db, "_READY", False) or db.TennisMatch is None:
        return {"ok": False, "error": "database not ready"}
    t0 = time.time()
    rp = Replay(cal_since=t0 - CAL_DAYS * 86400, tours=BUILD_TOURS)
    n = n_all = 0
    for r in _db_rows():
        rp.update(r)
        n_all += 1
        n += 1 if r.get("st") else 0
    pkg = rp.package(time.time())
    pkg["matches"] = n                       # with statistics (the break sums)
    pkg["results"] = n_all                   # every completed result (the levels)
    try:
        db.cache_set(CACHE_KEY, pkg, ttl_seconds=None)
    except Exception as exc:  # noqa: BLE001
        logger.warning("bp points persist failed: %s", str(exc)[:160])
    with _lock:
        _state["pkg"] = pkg
    out = {"ok": True, "matches": n, "returners": len(pkg["JR"]), "levels": len(pkg["LV"]),
           "level_cal": pkg["CAL"], "level_cal_sums": pkg["CAL_SUMS"], "seconds": round(time.time() - t0, 1)}
    logger.info("BP_POINTS | built | %s", out)
    return out


def _pkg():
    pk = _state.get("pkg")
    if pk is not None:
        return pk
    with _lock:
        if _state.get("pkg") is not None:
            return _state["pkg"]
        for key in (CACHE_KEY, CACHE_KEY_V1):          # v1 (no levels) until v2 is built
            try:
                from . import database as db
                pk = db.cache_get(key)
            except Exception:  # noqa: BLE001
                pk = None
            if isinstance(pk, dict) and pk.get("JR"):
                _state["pkg"] = pk
                break
        return _state.get("pkg")


def _match_cell(pk, returner_id, server_id):
    """(calibration cell, match level) from the two players' 365-day level
    counts at the last build — Challenger v Challenger detected by the
    players (FREEZE_LOG 116); (None, None) when neither player is known."""
    lvs = pk.get("LV") or {}
    return _cell(lvs.get(str(returner_id)), lvs.get(str(server_id)))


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
    (tour not shipped, package not built, or no statistics for a side). A WTA
    match is read only while BP_WTA_CVC is on and only when both players are
    Challenger-level, best of three (FREEZE_LOG 119); otherwise the chain stands."""
    t = (tour or "").upper()
    wta = t == "WTA" and WTA_CVC
    if not ENABLED or (t not in TOURS and not wta) or not returner_id or not server_id:
        return None
    pk = _pkg()
    if not pk:
        return None
    if wta:
        returner_id, server_id = _ns("WTA", returner_id), _ns("WTA", server_id)
        if best_of_5 or _match_cell(pk, returner_id, server_id)[0] != "cvc":
            return None                      # a women's match that is not Challenger v Challenger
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
    # FREEZE_LOG 114: the rolling level calibration (best of three only) and the
    # match level handed on to the mixture's level split. The cells are the
    # men's: the women's Challenger v Challenger rate takes none (FREEZE_LOG 119).
    band, la = _match_cell(pk, returner_id, server_id)
    cal = 1.0
    if LEVEL_CAL and not wta and not best_of_5 and band is not None and pk.get("CAL"):
        cal = float(pk["CAL"].get(str(band), 1.0))
    rate_c = rate * cal
    from .calculations import props as P
    base_pop = P._BP_BASE_POP_BO5 if best_of_5 else P._BP_BASE_POP.get(t, P._BP_BASE_POP["ATP"])
    mu_ref = _mu(pk, t, "lvl2")
    return {"base": base_pop * rate_c / mu_ref, "rate_per_return_game": rate_c, "tour_level_rate": mu_ref,
            "returner_factor": fr, "server_factor": fs, "returner_games": round(n_r, 1),
            "server_games": round(n_s, 1), "built_at": pk.get("built_at"),
            "rate_uncalibrated": rate, "level_cal": cal, "level_band": band, "level_avg": la,
            "challenger_v_challenger": band == "cvc", "wta_cvc": wta}


def status() -> dict:
    pk = _pkg() or {}
    return {"enabled": ENABLED, "tours": list(TOURS), "wta_cvc_on": WTA_CVC,
            "package_tours": pk.get("tours") or ["ATP"], "built_at": pk.get("built_at"),
            "version": pk.get("version", 1), "matches": pk.get("matches"), "results": pk.get("results"),
            "returners": len(pk.get("JR") or {}), "levels": len(pk.get("LV") or {}),
            "level_cal_on": LEVEL_CAL, "level_cal": pk.get("CAL"), "level_cal_sums": pk.get("CAL_SUMS"),
            "building": _state["building"], "last_build": _state["last_build"],
            "last_error": _state["last_error"], "daily": _state["daily"]}


def _stale(pk) -> bool:
    """Build at startup: no package, a v1 package, one older than 36 h, or (FREEZE_LOG
    119) one built without the women's rows while BP_WTA_CVC is on."""
    return (not pk or int(pk.get("version") or 1) < 2
            or (WTA_CVC and "WTA" not in (pk.get("tours") or ["ATP"]))
            or (time.time() - float(pk.get("built_at") or 0)) > 36 * 3600)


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
        if _stale(_pkg()):
            time.sleep(70)                 # after the ace-points / level builds have begun
            _once()
        while True:
            nxt = _next()
            _state["daily"]["next_at"] = nxt.isoformat(timespec="seconds")
            time.sleep(max(60.0, (nxt - datetime.now(timezone.utc)).total_seconds()))
            _once()
            _state["daily"]["last_run"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    threading.Thread(target=_loop, name="bp-points-daily", daemon=True).start()
