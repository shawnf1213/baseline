"""Point-level aces and double faults (FREEZE_LOG 49).

Operator, 2026-10-22: "Tennis fantasy score is underrating big servers,
especially on indoor hard courts ... Build the projection from the point level,
not match averages" — server ace rate per service point (surface-specific,
recency-weighted, indoor hard apart from outdoor hard), shrunk by how many
service points stand behind it, the returner's aces allowed per return point,
the event's own ace factor, EXPECTED SERVICE POINTS from the match length and
the shared win probability, and a distribution rather than an average; double
faults the same way.

THE STUDY THIS MUST STAY IDENTICAL TO: analysis/ace_points/ (replay.py walks
the corpus forward, fit.py fits and backtests, finalize.py froze the numbers
below). Fitted 2024-07..2025-12, scored on 2026-01..2026-10-18 (36,956 server
records): aces mean absolute error 2.086 -> 2.043, Brier at the trailing-ten
line 0.217 -> 0.209, side hit 64.3% -> 65.8% (indoor hard 59.9% -> 62.6%).
It LOST on grass, so grass stays on src/ace_ratings (main._rated_aces).

ONE SCALE ACROSS LEVELS. As in src/ace_ratings (FREEZE_LOG 30): each service
point a server plays counts at the RETURNER's aces-allowed factor at the time,
so an ITF or Challenger server's rate is aces against an average returner, and
each returner's expectation is the server's rate on that scale — ITF,
Challenger, WTA 125 and tour level are replayed together.

Pure replay from the results corpus joined to the cached statistics — never a
Sofascore request. Built at startup when missing or older than 36 h, then daily
at 06:20 ET (after the 05:30 corpus refresh and the 06:15 ace ratings).
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
import unicodedata
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.ace_points")

# ── the frozen study (analysis/ace_points/params_final.json) ─────────────────
H_DAYS = 180.0
LAM = math.log(2) / (H_DAYS * 86400.0)
LAM_VEN = math.log(2) / (730.0 * 86400.0)      # events change slowly
K_ACC_PTS, K_ACC_RET = 400.0, 25.0             # inside the accumulators
K1, K2, K3, KR, KV = 50.0, 1600.0, 3200.0, 50.0, 25.0
BETA = {
    "const": -0.05284, "log_ret": 0.92557, "log_ret_x_log_str": -0.22398,
    "log_str": -0.09224, "log_venue": 0.74670, "indoor": -0.15065, "elev_km": 0.04618,
    "clay": 0.35084, "grass": -0.42178, "wta": -0.01593,
    "log_str_x_grass": 0.01451, "log_str_x_indoor": -0.00992, "log_str_x_clay": -0.06839,
}
LEN = {"const": 0.6389960, "log_E_SG": 0.7564352, "log_ppsg_srv": 0.6667395,
       "log_pprg_ret": 0.1126703, "spw_srv": 0.6075173, "rpw_ret": -0.1852979,
       "bo5": 0.0920733, "wta": 0.0410615}
LEN_SMEAR = 1.0449534
R_ACE = {"ATP": 5.6612, "WTA": 4.3854}         # negative binomial: var = mu + mu^2 / r
KD1, KD2, KQ = 100.0, 800.0, 200.0
BETA_DF = {"const": 0.0537976, "log_str": -0.0049367, "clay": -0.0161425,
           "grass": 0.0207154, "wta": -0.0029321, "indoor": -0.1528352}
R_DF = {"ATP": 6.0154, "WTA": 6.0624}
K_G, PPSG_TOUR = 60.0, 6.3
SPW0 = {"ATP": 0.62, "WTA": 0.56}
RPW0 = {"ATP": 0.38, "WTA": 0.44}
MU_FALLBACK = {"ATP": 0.07, "WTA": 0.035}
MU_DF_FALLBACK = {"ATP": 0.05, "WTA": 0.07}
Q_FALLBACK = {"ATP": 0.38, "WTA": 0.40}
POP_MIN_POINTS = 20000.0
SURFS = ("Hard", "Clay", "Grass")
SURFACES_SHIPPED = ("Hard", "Clay")             # grass lost the backtest
_SET_RE = re.compile(r"(\d+)-(\d+)")

CACHE_KEY = "ace_points_v1"
_state = {"ratings": None, "building": False, "last_build": None, "last_error": None,
          "daily": {"next_at": None, "last_run": None}}
_lock = threading.Lock()

# ── THE LEVEL CORRECTION (level program, operator 2026-10-22, FREEZE_LOG 52) ──
# On 2026 the shipped rates ran low for tour servers against every returner
# level and high for lower-level servers against tour returners (ATP tour
# server v Challenger returner 5.60 projected / 6.09 actual, Challenger server
# v tour returner 5.57 / 5.42, tour v ITF 5.06 / 5.66): one ITF-to-tour scale
# is not enough on its own. The correction is a rate multiplier
#     exp(c + a * L_server + b * L_returner)          (per tour)
# with L = the mean level of the player's matches in the previous 365 days
# (ATP/WTA 2, Challenger / WTA 125 1, ITF 0 — src/elo/levels), refitted at
# every daily build on the last 365 days of board-level matches: Poisson,
# exposure = the actual service points x the shipped rate, so match length
# stays the shipped model's. Studied in analysis/ace_points/level_forms.py
# (monthly refits on the trailing 365 days, the way this refit runs).
# ACE_LEVEL_CORR=0 is the escape hatch.
LEVEL_CORR_ON = (os.getenv("ACE_LEVEL_CORR", "1") or "1").strip().lower() not in ("0", "false", "no", "off")
LEVEL_WINDOW_S = 365 * 86400
_LV = {"ATP": 2, "WTA": 2, "Challenger": 1, "WTA 125": 1, "ITF Men": 0, "ITF Women": 0}
_BOARD = {"ATP", "WTA", "Challenger", "WTA 125"}

# ── THE FIRST-SERVE BASIS (operator 2026-10-22, FREEZE_LOG 53) ───────────────
# "aces are how many aces a player can generate per point on average and per
# game average and per set on a given surface based on 1st serves in"; the
# returner "how many aces that player allows per point per game and per set
# based on 1st serves returned"; "the scaling calibration per tour gives more
# context to these numbers". So: aces per service point = first-serve-in %
# (server, surface, shrunk at 300 / 1,200 / 2,400 service points) x aces per
# FIRST SERVE IN (server, joint ITF-to-tour scale, shrunk at 30 / 1,200 /
# 1,200 first serves) x the returner's aces allowed per FIRST SERVE FACED
# (joint, 50) x the event (25) x the study's terms, then the per-tour level
# correction above. Frozen from analysis/ace_points/params_first_serve.json
# (fit_fs.py: shrinkage on 2025-07..12, coefficients on 2024-07..2025-12
# recency-weighted, 2026 holdout TIED with the per-point basis in every cell).
# The fitted first-serve % exponent is 1 - 0.219: servers who land more
# first serves ace slightly less per first serve in. ACE_FIRST_SERVE=0 prices
# on the per-point basis (Entry 49) again.
ACE_FIRST_SERVE = (os.getenv("ACE_FIRST_SERVE", "1") or "1").strip().lower() not in ("0", "false", "no", "off")
K_ACC_FS1 = 240.0                               # ~400 service points at a 60% first-serve rate
KF1, KF2, KF3, KFR, KFV, KFQ = 30.0, 1200.0, 1200.0, 50.0, 25.0, 300.0
BETA_FS = {
    "const": -0.0558902, "log_ret": 0.9212849, "log_ret_x_log_str": -0.2283825, "log_str": -0.095113,
    "log_venue": 0.7119527, "indoor": -0.1258163, "elev_km": 0.0353657, "clay": 0.3529494,
    "grass": -0.3964746, "wta": -0.0096208, "log_str_x_grass": -0.0020999, "log_str_x_indoor": -0.0100271,
    "log_str_x_clay": -0.0626219, "log_first_serve_pct": -0.2193985,
}
R_ACE_FS = {"ATP": 5.5825, "WTA": 4.4094}

# ── SERVICE GAMES FROM BREAKS (operator 2026-10-22, FREEZE_LOG 55) ───────────
# "the amount of service games a player will have per set also depends on how
# many times they will break their opponent / low breaks in a set is more
# service games for both players means more chances for aces". Each side's
# point-win probability on serve (its serve points won against the other's
# return points won, odds-ratio against the tour), a game's hold probability
# from it, a set as a chain of games with alternating serve (6-6 tie-break,
# not a service game) -> service games PER SET from both hold rates; the
# number of sets stays the shared win probability's. Expected service points
# then take the opponent's OWN serve (better holder, longer sets: +0.36) and
# the server's OWN return (breaks more, shorter sets: -0.19) beside the break
# model's games. analysis/ace_points/length_markov.py (LEN4, fitted
# 2024-07..2025-12); ACE_LEN_BREAKS=0 restores the Entry 49 length.
ACE_LEN_BREAKS = (os.getenv("ACE_LEN_BREAKS", "1") or "1").strip().lower() not in ("0", "false", "no", "off")
LEN_BREAKS = {"const": 0.3135735, "log_E_SG": 0.843046, "log_ppsg_srv": 0.6696147, "log_pprg_ret": 0.1102906,
              "spw_srv": 0.3528632, "rpw_ret": 0.1283704, "bo5": 0.0482178, "wta": 0.033243,
              "spw_opp": 0.3627233, "rpw_srv": -0.1868032, "log_break_games": 0.2648363}
LEN_BREAKS_SMEAR = 1.0449081
MU1_FALLBACK = {"ATP": 0.12, "WTA": 0.06}       # aces per first serve in
POP1_MIN = 12000.0
Q_FS_FALLBACK = 0.62                            # first-serve-in %


def _norm(s) -> str:
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9 ]", " ", s)


def tkey(name) -> str:
    """An event across years: the name before any ", country", without years."""
    n = _norm(str(name or "").split(",")[0])
    n = re.sub(r"\b(19|20)\d\d\b", " ", n)
    return " ".join(n.split())[:40]


def _io(surf: str, indoor) -> str:
    return ("HardIn" if indoor else "HardOut") if surf == "Hard" else surf


def _rate(get, mu, sid, rid, surf: str, io: str, tour: str, tk: str, ind: float, elev_km: float):
    """Aces per service point for server `sid` against returner `rid`: the
    study's design (analysis/ace_points/fit.py `design`) at the shipped
    coefficients. `get(store, key, width, lam)` and `mu(level, j0, j1,
    fallback)` read either the stored table (pricing) or the live replay (the
    daily level fit), so both price with one formula."""
    mu_all = mu("All", 0, 1, MU_FALLBACK[tour])
    mu_s = mu(surf, 0, 1, mu_all)
    mu_io = mu(io, 0, 1, mu_s)
    s_all, s_s, s_io = (get("S", (sid, lv), 4) for lv in ("All", surf, io))
    ra = (s_all[0] + K1 * mu_all) / (s_all[1] + K1)
    rs = (s_s[0] + K2 * ra * mu_s / mu_all) / (s_s[1] + K2)
    rio = (s_io[0] + K3 * rs * mu_io / mu_s) / (s_io[1] + K3) if surf == "Hard" else rs
    r_all, r_s = get("R", (rid, "All"), 2), get("R", (rid, surf), 2)
    fa = (r_all[0] + KR) / (r_all[1] + KR)
    f_ret = (r_s[0] + KR * fa) / (r_s[1] + KR)
    v = get("V", (tour, tk), 3, LAM_VEN)
    f_ven = (v[0] + KV) / (v[1] + KV)
    st = math.log(max(1e-4, rio / mu_io))
    lf = math.log(max(0.2, f_ret))
    clay, grass, wta = float(surf == "Clay"), float(surf == "Grass"), float(tour == "WTA")
    terms = {
        "const": BETA["const"], "returner": BETA["log_ret"] * lf,
        "returner_x_strength": BETA["log_ret_x_log_str"] * lf * st,
        "strength": BETA["log_str"] * st,
        "venue": BETA["log_venue"] * math.log(max(0.3, f_ven)),
        "indoor": BETA["indoor"] * ind, "altitude": BETA["elev_km"] * elev_km,
        "surface": BETA["clay"] * clay + BETA["grass"] * grass, "tour": BETA["wta"] * wta,
        "strength_x_surface": (BETA["log_str_x_grass"] * grass + BETA["log_str_x_indoor"] * ind
                               + BETA["log_str_x_clay"] * clay) * st,
    }
    return rio * math.exp(sum(terms.values())), {
        "rio": rio, "mu_io": mu_io, "f_ret": f_ret, "f_ven": f_ven, "terms": terms, "s_all": s_all}


def _rate_fs(get, mu, mu1, sid, rid, surf: str, io: str, tour: str, tk: str, ind: float, elev_km: float):
    """Aces per service point on the FIRST-SERVE basis (analysis/ace_points/
    fit_fs.py `components` + `design`): first-serve-in % x aces per first
    serve in (server) x aces allowed per first serve faced (returner) x the
    event x the terms. `mu1(level, fallback)` reads aces per first serve in."""
    qt_all = mu("All", 4, 5, Q_FS_FALLBACK)
    qt_s = mu(surf, 4, 5, qt_all)
    qt_io = mu(io, 4, 5, qt_s)
    m1_all = mu1("All", MU1_FALLBACK[tour])
    m1_s = mu1(surf, m1_all)
    m1_io = mu1(io, m1_s)
    d_all, d_s, d_io = (get("D", (sid, lv), 4) for lv in ("All", surf, io))
    qa = (d_all[2] + KFQ * qt_all) / (d_all[3] + KFQ)
    qs = (d_s[2] + 4 * KFQ * qa * qt_s / qt_all) / (d_s[3] + 4 * KFQ)
    qio = (d_io[2] + 8 * KFQ * qs * qt_io / qt_s) / (d_io[3] + 8 * KFQ) if surf == "Hard" else qs
    s1a, s1s, s1io = (get("S1", (sid, lv), 4) for lv in ("All", surf, io))
    ra = (s1a[0] + KF1 * m1_all) / (s1a[1] + KF1)
    rs = (s1s[0] + KF2 * ra * m1_s / m1_all) / (s1s[1] + KF2)
    rio = (s1io[0] + KF3 * rs * m1_io / m1_s) / (s1io[1] + KF3) if surf == "Hard" else rs
    r1a, r1s = get("R1", (rid, "All"), 2), get("R1", (rid, surf), 2)
    fa = (r1a[0] + KFR) / (r1a[1] + KFR)
    f_ret = (r1s[0] + KFR * fa) / (r1s[1] + KFR)
    v1 = get("V1", (tour, tk), 3, LAM_VEN)
    f_ven = (v1[0] + KFV) / (v1[1] + KFV)
    st = math.log(max(1e-4, rio / m1_io))
    lf = math.log(max(0.2, f_ret))
    lq = math.log(max(0.3, qio / qt_io))
    clay, grass, wta = float(surf == "Clay"), float(surf == "Grass"), float(tour == "WTA")
    B = BETA_FS
    terms = {
        "const": B["const"], "returner": B["log_ret"] * lf, "returner_x_strength": B["log_ret_x_log_str"] * lf * st,
        "strength": B["log_str"] * st, "venue": B["log_venue"] * math.log(max(0.3, f_ven)),
        "indoor": B["indoor"] * ind, "altitude": B["elev_km"] * elev_km,
        "surface": B["clay"] * clay + B["grass"] * grass, "tour": B["wta"] * wta,
        "strength_x_surface": (B["log_str_x_grass"] * grass + B["log_str_x_indoor"] * ind
                               + B["log_str_x_clay"] * clay) * st,
        "first_serve_pct": B["log_first_serve_pct"] * lq,
    }
    return qio * rio * math.exp(sum(terms.values())), {
        "rio": rio, "mu_io": m1_io, "f_ret": f_ret, "f_ven": f_ven, "terms": terms, "s_all": s1a,
        "first_serve_pct": qio, "tour_first_serve_pct": qt_io, "aces_per_first_serve_in": rio,
        "tour_aces_per_first_serve_in": m1_io}


class Replay:
    """The accumulators of analysis/ace_points/replay.py (new-model half),
    updated match by match in date order. Pure; the database build and the
    local verification share it."""

    def __init__(self):
        self.S, self.R, self.V, self.G, self.RG, self.D, self.POP = {}, {}, {}, {}, {}, {}, {}
        self.S1, self.R1, self.V1, self.POP1 = {}, {}, {}, {}      # the first-serve basis
        self.names = {}
        self.matches = 0

    @staticmethod
    def _get(store, key, now, width, lam=LAM):
        v = store.get(key)
        if v is None:
            return [0.0] * width
        f = math.exp(-lam * max(0.0, now - v[-1]))
        return [x * f for x in v[:-1]]

    def _add(self, store, key, now, vals, lam=LAM):
        cur = self._get(store, key, now, len(vals), lam)
        store[key] = [a + b for a, b in zip(cur, vals)] + [now]

    def _rate_now(self, sid, rid, surf, io, tour, tk, ind, elev_km, ts) -> tuple:
        """(rate, server strength) from the replay's state BEFORE this match."""
        stores = {"S": self.S, "R": self.R, "V": self.V, "D": self.D, "S1": self.S1, "R1": self.R1, "V1": self.V1}

        def get(store, key, width, lam=LAM):
            return self._get(stores[store], key, ts, width, lam)

        def mu(lv, j0, j1, fb):
            p = self.POP.get((tour, lv)) or [0.0] * 6
            return p[j0] / p[j1] if p[j1] > POP_MIN_POINTS else fb

        def mu1(lv, fb):
            p = self.POP1.get((tour, lv)) or [0.0, 0.0]
            return p[0] / p[1] if p[1] > POP1_MIN else fb
        if ACE_FIRST_SERVE:
            rate, parts = _rate_fs(get, mu, mu1, sid, rid, surf, io, tour, tk, ind, elev_km)
        else:
            rate, parts = _rate(get, mu, sid, rid, surf, io, tour, tk, ind, elev_km)
        return rate, _strength(parts)

    def update(self, x: dict, rec: list = None, fit_lo: float = None, elev_fn=None) -> None:
        """One corpus row (stat_corpus export shape). With `rec`, a board-level
        match from `fit_lo` on also records each side's pre-match rate for the
        level correction: (tour, aces, service points, rate, server, returner, ts)."""
        if x.get("sc") != 100 or x.get("surf") not in SURFS or x.get("tour") not in ("ATP", "WTA"):
            return
        st = x.get("st") or {}
        ts, tour, surf = x["ts"], x["tour"], x["surf"]
        io = _io(surf, x.get("ind"))
        tk = tkey(x.get("t"))
        h, a = x["h"], x["a"]
        self.names[h], self.names[a] = x.get("hn"), x.get("an")
        self.matches += 1
        if rec is not None and fit_lo is not None and ts >= fit_lo and (x.get("cat") or tour) in _BOARD:
            pre = []
            for si, (S_id, R_id) in enumerate(((h, a), (a, h))):
                def g0(name, j, si=si):
                    v = st.get(name)
                    return v[2 * si + j] if v and len(v) > 2 * si + j and v[2 * si + j] is not None else None
                A0, SP0, SG0 = g0("aces", 0), g0("first serve", 1), g0("service games played", 0)
                if A0 is None or not SP0 or SP0 < 15 or not SG0:
                    pre = None
                    break
                pre.append((S_id, R_id, float(A0), float(SP0)))
            if pre:
                ek = (elev_fn(x.get("t")) or 0.0) / 1000.0 if elev_fn else 0.0
                ind = 1.0 if x.get("ind") else 0.0
                for S_id, R_id, A0, SP0 in pre:
                    rate0, st0 = self._rate_now(S_id, R_id, surf, io, tour, tk, ind, ek, ts)
                    rec.append((tour, A0, SP0, rate0, S_id, R_id, ts, st0))
        for si, (S_id, R_id) in enumerate(((h, a), (a, h))):
            def g(name, j, si=si):
                v = st.get(name)
                return v[2 * si + j] if v and len(v) > 2 * si + j and v[2 * si + j] is not None else None
            A, DF = g("aces", 0), g("double faults", 0)
            SP, FSIN, SG = g("first serve", 1), g("first serve", 0), g("service games played", 0)
            SPW = g("service points won", 0)
            if A is None or not SP or SP < 15 or not SG:
                continue
            DF, FSIN, SPW = DF or 0.0, FSIN or 0.0, SPW or 0.0
            pa = self.POP.get((tour, "All"), [0.0] * 6)
            mu_all = pa[0] / pa[1] if pa[1] > POP_MIN_POINTS else MU_FALLBACK[tour]
            sa = self._get(self.S, (S_id, "All"), ts, 4)
            r_srv = (sa[0] + K_ACC_PTS * mu_all) / (sa[1] + K_ACC_PTS)
            ra = self._get(self.R, (R_id, "All"), ts, 2)
            f_ret = (ra[0] + K_ACC_RET) / (ra[1] + K_ACC_RET)
            exp_a = r_srv * f_ret * SP
            ss = max(0.0, SP - FSIN)
            for lv in ("All", surf, io):
                self._add(self.S, (S_id, lv), ts, [A, SP * f_ret, SP, 1.0])
                pp = self.POP.setdefault((tour, lv), [0.0] * 6)
                pp[0] += A
                pp[1] += SP
                pp[2] += DF
                pp[3] += ss
                pp[4] += FSIN
                pp[5] += SP
                self._add(self.D, (S_id, lv), ts, [DF, ss, FSIN, SP])
            for lv in ("All", surf):
                self._add(self.R, (R_id, lv), ts, [A, r_srv * SP])
            self._add(self.V, (tour, tk), ts, [A, exp_a, 1.0], LAM_VEN)
            if FSIN >= 8:
                # the first-serve basis (analysis/ace_points/replay.py, the same lines)
                p1 = self.POP1.get((tour, "All"), [0.0, 0.0])
                mu1 = p1[0] / p1[1] if p1[1] > POP1_MIN else MU1_FALLBACK[tour]
                s1a = self._get(self.S1, (S_id, "All"), ts, 4)
                r_srv1 = (s1a[0] + K_ACC_FS1 * mu1) / (s1a[1] + K_ACC_FS1)
                r1a = self._get(self.R1, (R_id, "All"), ts, 2)
                f_ret1 = (r1a[0] + K_ACC_RET) / (r1a[1] + K_ACC_RET)
                for lv in ("All", surf, io):
                    self._add(self.S1, (S_id, lv), ts, [A, FSIN * f_ret1, FSIN, 1.0])
                    q = self.POP1.setdefault((tour, lv), [0.0, 0.0])
                    q[0] += A
                    q[1] += FSIN
                for lv in ("All", surf):
                    self._add(self.R1, (R_id, lv), ts, [A, r_srv1 * FSIN])
                self._add(self.V1, (tour, tk), ts, [A, r_srv1 * f_ret1 * FSIN, 1.0], LAM_VEN)
            self._add(self.G, S_id, ts, [SP, SG, SPW])
            self._add(self.RG, R_id, ts, [SP, SG, SP - SPW])

    def package(self, now: float) -> dict:
        def enc(store):
            return {f"{k[0]}|{k[1]}" if isinstance(k, tuple) else str(k): [round(x, 4) for x in v[:-1]] + [v[-1]]
                    for k, v in store.items()}
        return {"built_at": now, "matches": self.matches, "H_DAYS": H_DAYS,
                "S": enc(self.S), "R": enc(self.R), "V": enc(self.V), "G": enc(self.G),
                "RG": enc(self.RG), "D": enc(self.D),
                "POP": {f"{k[0]}|{k[1]}": v for k, v in self.POP.items()},
                "S1": enc(self.S1), "R1": enc(self.R1), "V1": enc(self.V1),
                "POP1": {f"{k[0]}|{k[1]}": v for k, v in self.POP1.items()}}


# ── the database replay ──────────────────────────────────────────────────────
def _db_rows():
    """Corpus rows with cached statistics, in DATE order, in the export shape."""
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
            rows = [{"e": m.event_id, "ts": m.start_timestamp or 0, "tour": m.tour, "cat": m.category,
                     "t": m.tournament, "surf": m.surface, "ind": 1 if m.indoor else 0,
                     "h": m.home_id, "a": m.away_id, "hn": m.home_name, "an": m.away_name,
                     "sc": m.status_code, "st": cached.get(f"ss_stats_{m.event_id}")}
                    for m in ms]
        for r in rows:
            if r["st"]:
                yield r
        if len(ms) < batch:
            return


def _level_index(results, since_ts: float) -> dict:
    """{player: (timestamps, cumulative [itf, chall, tour] counts)} from EVERY
    result (not only the matches with statistics) — the same population
    src/elo/levels reads each player's level from at pricing time."""
    import bisect  # noqa: F401  (used by _level_at)
    raw = {}
    for m in results:
        ts = int(m.get("start_timestamp") or 0)
        if ts < since_ts:
            continue
        lv = _LV.get(m.get("category"), 2)
        for pid in (m.get("winner_id"), m.get("loser_id")):
            if pid:
                raw.setdefault(pid, []).append((ts, lv))
    idx = {}
    for pid, v in raw.items():
        v.sort()
        tss, cum, c = [], [], [0, 0, 0]
        for ts, lv in v:
            c[lv] += 1
            tss.append(ts)
            cum.append(tuple(c))
        idx[pid] = (tss, cum)
    return idx


def _level_at(idx: dict, pid, ts: float):
    """Mean level of the player's matches in the 365 days before `ts`, or None."""
    import bisect
    e = idx.get(pid)
    if not e:
        return None
    tss, cum = e
    hi = bisect.bisect_left(tss, ts)
    lo = bisect.bisect_left(tss, ts - LEVEL_WINDOW_S)
    if hi <= lo:
        return None
    top = cum[hi - 1]
    bot = cum[lo - 1] if lo > 0 else (0, 0, 0)
    c = [top[k] - bot[k] for k in range(3)]
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else None


def _strength(parts: dict) -> float:
    """log(the server's own rate / the tour's) on the active basis."""
    return math.log(max(1e-4, parts["rio"] / max(parts["mu_io"], 1e-9)))


def _fit_level_corr(rec: list, idx: dict) -> dict:
    """Per tour: aces ~ Poisson(rate x service points x exp(c + a*L_srv + b*L_ret
    + s1*strength + s2*max(0, strength))) — FREEZE_LOG 53 added the server's
    strength (its top end lifts the biggest servers the base runs short on),
    fitted on the records where BOTH levels are known (as the study fitted);
    pricing reads a missing level as tour (2.0), as the study scored it."""
    import numpy as np
    out = {}
    for tour in ("ATP", "WTA"):
        rows = []
        for r in rec:
            if r[0] != tour or r[3] <= 0:
                continue
            ls_, lr_ = _level_at(idx, r[4], r[6]), _level_at(idx, r[5], r[6])
            if ls_ is not None and lr_ is not None:
                rows.append((r, ls_, lr_))
        if len(rows) < 5000:
            continue
        y = np.array([r[1] for r, _, _ in rows], float)
        off = np.log(np.array([r[2] * r[3] for r, _, _ in rows], float))
        ls = np.array([v for _, v, _ in rows], float)
        lr = np.array([v for _, _, v in rows], float)
        st = np.array([r[7] for r, _, _ in rows], float)
        F = np.c_[np.ones(len(rows)), ls, lr, st, np.maximum(0.0, st)]
        k = F.shape[1]
        w = np.zeros(k)
        for _ in range(60):
            mu = np.exp(off + F @ w)
            s = np.linalg.solve((F * mu[:, None]).T @ F + 1e-3 * np.eye(k), F.T @ (y - mu) - 1e-3 * w)
            w += s
            if float(np.abs(s).max()) < 1e-10:
                break
        mu0, mu1 = np.exp(off), np.exp(off + F @ w)

        def dev(m):
            t = np.where(y > 0, y * np.log(np.maximum(y, 1e-12) / m), 0.0)
            return float(np.mean(2 * (t - (y - m))))
        out[tour] = {"coef": [round(float(v), 6) for v in w], "n": len(rows),
                     "deviance_shipped": round(dev(mu0), 5), "deviance_corrected": round(dev(mu1), 5)}
    return out


def build() -> dict:
    from . import database as db
    if not getattr(db, "_READY", False) or db.TennisMatch is None:
        return {"ok": False, "error": "database not ready"}
    t0 = time.time()
    rp = Replay()
    now = time.time()
    rec = [] if LEVEL_CORR_ON else None
    fit_lo = now - LEVEL_WINDOW_S
    _elev = {}

    def elev(t):
        if t not in _elev:
            try:
                from . import venues as _ven
                _elev[t] = _ven.elevation_for(t or "")
            except Exception:  # noqa: BLE001
                _elev[t] = None
        return _elev[t]
    for r in _db_rows():
        rp.update(r, rec, fit_lo, elev)
    out = rp.package(now)
    if rec:
        try:
            idx = _level_index(db.tennis_matches_iter(since_ts=int(fit_lo - LEVEL_WINDOW_S)), fit_lo - LEVEL_WINDOW_S)
            out["level_corr"] = _fit_level_corr(rec, idx)
            out["level_corr_window"] = {"from": fit_lo, "to": now, "records": len(rec)}
        except Exception as exc:  # noqa: BLE001 — the shipped rates stand without it
            logger.exception("ace points level correction failed")
            out["level_corr_error"] = str(exc)[:160]
    try:
        db.cache_set(CACHE_KEY, out, ttl_seconds=None)
    except Exception as exc:  # noqa: BLE001
        logger.warning("ace points persist failed: %s", str(exc)[:160])
    with _lock:
        _state["ratings"] = out
    summary = {"ok": True, "matches": out["matches"], "servers": len(out["G"]),
               "level_corr": out.get("level_corr") or out.get("level_corr_error"),
               "seconds": round(time.time() - t0, 1)}
    logger.info("ACE_POINTS | built | %s", summary)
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
        if isinstance(r, dict) and r.get("S"):
            _state["ratings"] = r
        return _state.get("ratings")


def available() -> bool:
    r = _ratings()
    return bool(r and r.get("S"))


def _expected_total_games(p_win: float, tour: str, best_of_5: bool) -> float:
    """Expected total games from the production scenario construction (the
    same props._scenario_p3 + props.scenario_games every scenario prop uses)."""
    from .calculations import props as P
    p = max(0.02, min(0.98, float(p_win)))
    fmt = "best_of_5" if best_of_5 else "best_of_3"
    fit = P._PTGW_SCEN_BO5 if best_of_5 else P._PTGW_SCEN_FIT.get(tour, P._PTGW_SCEN_FIT["ATP"])
    p3w, p3l = P._scenario_p3(p, fit, tour=tour)
    pr = {"S1": p * (1 - p3w), "S2": p * p3w, "S3": (1 - p) * p3l, "S4": (1 - p) * (1 - p3l)}
    sg = P.scenario_games(p, tour, fmt)
    return sum(pr[s] * (sg[s][0][0] + sg[s][1][0]) for s in pr)


def project(server_id, returner_id, surface: str, tour: str, *, indoor: bool = False,
            tournament: str = "", elevation_m=None, p_win: float = 0.5,
            best_of_5: bool = False) -> dict | None:
    """The server's expected aces and double faults in THIS match, with their
    negative-binomial variances and every part. None when the table is not
    built or the surface is not one the study shipped (grass)."""
    r = _ratings()
    if not r or not r.get("S") or surface not in SURFACES_SHIPPED:
        return None
    try:
        tour = "WTA" if str(tour or "").upper() == "WTA" else "ATP"
        surf, io = surface, _io(surface, indoor)
        now, built = time.time(), float(r.get("built_at") or time.time())

        def get(store, key, width, lam=LAM):
            k = "|".join(str(p) for p in key) if isinstance(key, tuple) else str(key)
            v = (r.get(store) or {}).get(k)
            if not v:
                return [0.0] * width
            f = math.exp(-lam * max(0.0, now - float(v[-1])))
            return [float(x) * f for x in v[:-1]]

        pop = r.get("POP") or {}

        def mu(lv, j0, j1, fb):
            p = pop.get(f"{tour}|{lv}") or [0.0] * 6
            return p[j0] / p[j1] if p[j1] > POP_MIN_POINTS else fb

        sid, rid = str(server_id), str(returner_id)
        ind = 1.0 if indoor else 0.0
        clay, grass, wta = float(surf == "Clay"), float(surf == "Grass"), float(tour == "WTA")
        elev = max(0.0, float(elevation_m or 0.0)) / 1000.0
        pop1 = r.get("POP1") or {}

        def mu1(lv, fb):
            p = pop1.get(f"{tour}|{lv}") or [0.0, 0.0]
            return p[0] / p[1] if p[1] > POP1_MIN else fb
        first_serve = bool(ACE_FIRST_SERVE and r.get("S1"))
        if first_serve:
            rate, parts = _rate_fs(get, mu, mu1, sid, rid, surf, io, tour, tkey(tournament), ind, elev)
        else:
            rate, parts = _rate(get, mu, sid, rid, surf, io, tour, tkey(tournament), ind, elev)
        rio, mu_io, f_ret, f_ven, terms, s_all = (parts[k] for k in ("rio", "mu_io", "f_ret", "f_ven",
                                                                     "terms", "s_all"))
        r_nb = R_ACE_FS[tour] if first_serve else R_ACE[tour]
        # THE LEVEL CORRECTION (FREEZE_LOG 52): each side's 365-day level, as
        # the daily build fitted it; a player with no result in a year reads
        # as tour level, as in the fit.
        lc = ((r.get("level_corr") or {}).get(tour) or {}).get("coef") if LEVEL_CORR_ON else None
        level_factor, l_srv, l_ret = 1.0, None, None
        if lc:
            l_srv, l_ret = _player_level(server_id), _player_level(returner_id)
            st_ = _strength(parts)
            feats = (1.0, 2.0 if l_srv is None else l_srv, 2.0 if l_ret is None else l_ret, st_, max(0.0, st_))
            level_factor = math.exp(sum(c * f for c, f in zip(lc, feats)))
            rate *= level_factor
        # expected service points: match length (shared win probability) x
        # this server's points per service game against this returner
        e_sg = _expected_total_games(p_win if isinstance(p_win, (int, float)) else 0.5,
                                     tour, bool(best_of_5)) / 2.0
        g, rg = get("G", sid, 3), get("RG", rid, 3)
        ppsg = (g[0] + K_G * PPSG_TOUR) / (g[1] + K_G)
        pprg = (rg[0] + K_G * PPSG_TOUR) / (rg[1] + K_G)
        spw = (g[2] + 300.0 * SPW0[tour]) / (g[0] + 300.0)
        rpw = (rg[2] + 300.0 * RPW0[tour]) / (rg[0] + 300.0)
        # SERVICE GAMES FROM BREAKS (FREEZE_LOG 55): the opponent's own serve
        # and the server's own return set how often each side is broken.
        g_opp, rg_own = get("G", rid, 3), get("RG", sid, 3)
        spw_opp = (g_opp[2] + 300.0 * SPW0[tour]) / (g_opp[0] + 300.0)
        rpw_own = (rg_own[2] + 300.0 * RPW0[tour]) / (rg_own[0] + 300.0)
        o0 = SPW0[tour] / (1.0 - SPW0[tour])

        def _odds(x):
            return x / (1.0 - x)
        p_srv = _odds(spw) * _odds(1.0 - rpw) / o0
        p_srv = p_srv / (1.0 + p_srv)
        p_opp = _odds(spw_opp) * _odds(1.0 - rpw_own) / o0
        p_opp = p_opp / (1.0 + p_opp)
        h_srv, h_opp = _hold_prob(p_srv), _hold_prob(p_opp)
        sg_set, games_set = _set_service_games(h_srv, h_opp)
        e_sets = _expected_sets(p_win if isinstance(p_win, (int, float)) else 0.5, tour, bool(best_of_5))
        e_sg_break = e_sets * sg_set
        if ACE_LEN_BREAKS:
            Lb = LEN_BREAKS
            e_sp = LEN_BREAKS_SMEAR * math.exp(
                Lb["const"] + Lb["log_E_SG"] * math.log(max(1.0, e_sg)) + Lb["log_ppsg_srv"] * math.log(ppsg)
                + Lb["log_pprg_ret"] * math.log(pprg) + Lb["spw_srv"] * spw + Lb["rpw_ret"] * rpw
                + Lb["bo5"] * float(bool(best_of_5)) + Lb["wta"] * wta + Lb["spw_opp"] * spw_opp
                + Lb["rpw_srv"] * rpw_own + Lb["log_break_games"] * math.log(e_sg_break / max(1.0, e_sg)))
        else:
            e_sp = LEN_SMEAR * math.exp(LEN["const"] + LEN["log_E_SG"] * math.log(max(1.0, e_sg))
                                        + LEN["log_ppsg_srv"] * math.log(ppsg)
                                        + LEN["log_pprg_ret"] * math.log(pprg)
                                        + LEN["spw_srv"] * spw + LEN["rpw_ret"] * rpw
                                        + LEN["bo5"] * float(bool(best_of_5)) + LEN["wta"] * wta)
        aces = max(0.0, rate * e_sp)
        # double faults per SECOND serve, the same construction
        d_all, d_s = get("D", f"{sid}|All", 4), get("D", f"{sid}|{surf}", 4)
        mu_df_all = mu("All", 2, 3, MU_DF_FALLBACK[tour])
        mu_df_s = mu(surf, 2, 3, mu_df_all)
        q_tour = mu("All", 3, 5, Q_FALLBACK[tour])
        rda = (d_all[0] + KD1 * mu_df_all) / (d_all[1] + KD1)
        rds = (d_s[0] + KD2 * rda * mu_df_s / mu_df_all) / (d_s[1] + KD2)
        q_srv = ((d_all[3] - d_all[2]) + KQ * q_tour) / (d_all[3] + KQ)
        df_rate = rds * math.exp(BETA_DF["const"] + BETA_DF["log_str"] * math.log(max(1e-4, rds / mu_df_s))
                                 + BETA_DF["clay"] * clay + BETA_DF["grass"] * grass
                                 + BETA_DF["wta"] * wta + BETA_DF["indoor"] * ind)
        dfs = max(0.0, df_rate * e_sp * q_srv)
        out = {
            "model": "ace_points_fs1" if first_serve else "ace_points_v1",
            "basis": "first_serve" if first_serve else "service_point",
            "aces": aces, "ace_var": aces + aces * aces / r_nb,
            "double_faults": dfs, "df_var": dfs + dfs * dfs / R_DF[tour],
            # the same rate per point, per service game and per set (operator:
            # "per point on average and per game average and per set")
            "aces_per_service_point": rate,
            "aces_per_service_game": aces / max(e_sg_break if ACE_LEN_BREAKS else e_sg, 1e-9),
            "aces_per_set": aces / max(e_sets, 1e-9), "expected_sets": e_sets,
            # breaks -> service games (FREEZE_LOG 55)
            "hold_server": h_srv, "hold_opponent": h_opp, "service_games_per_set": sg_set,
            "games_per_set": games_set, "expected_service_games_from_breaks": e_sg_break,
            "opponent_serve_points_won": spw_opp, "server_return_points_won": rpw_own,
            "length_model": "breaks" if ACE_LEN_BREAKS else "scenario",
            "server_rate_raw": rio, "tour_rate": mu_io,
            "server_strength": rio / mu_io, "returner_aces_allowed": f_ret, "event_factor": f_ven,
            "expected_service_games": e_sg, "expected_service_points": e_sp,
            "points_per_service_game": ppsg, "df_per_second_serve": df_rate, "second_serve_share": q_srv,
            "service_points_behind_rate": round(s_all[2], 1), "indoor": bool(ind), "event": tkey(tournament),
            "terms": {k: round(math.exp(x), 4) for k, x in terms.items()},
            "level_factor": round(level_factor, 4), "server_level": l_srv, "returner_level": l_ret,
            "nb_r": r_nb, "built_at": built,
        }
        if first_serve:
            qio = parts["first_serve_pct"]
            out.update({
                "first_serve_pct": qio, "tour_first_serve_pct": parts["tour_first_serve_pct"],
                # this match: everything (returner, event, level) per first serve in
                "aces_per_first_serve_in": rate / max(qio, 1e-9),
                # the server's own, against an average returner, and the tour's
                "server_aces_per_first_serve_in": parts["aces_per_first_serve_in"],
                "tour_aces_per_first_serve_in": parts["tour_aces_per_first_serve_in"],
                # the returner: aces an average server hits per first serve he/she faces
                "returner_aces_allowed_per_first_serve": f_ret * parts["tour_aces_per_first_serve_in"],
                "expected_first_serves_in": e_sp * qio,
            })
        return out
    except Exception as exc:  # noqa: BLE001 — a failure costs the new number, never the projection
        logger.warning("ace points project failed: %s", str(exc)[:160])
        return None


def _hold_prob(p: float) -> float:
    """P(the server holds a game) from P(winning a point on serve)."""
    p = min(0.99, max(0.01, float(p)))
    q = 1.0 - p
    return p ** 4 * (1 + 4 * q + 10 * q * q) + 20 * p ** 3 * q ** 3 * p * p / (1 - 2 * p * q)


def _set_service_games(h_s: float, h_r: float) -> tuple:
    """(the server's expected service games in a set, the set's expected games)
    from both hold probabilities — a chain of games with alternating serve, the
    tie-break at 6-6 counted as a game but not a service game; who serves first
    averaged out (analysis/ace_points/length_markov.py `set_service_games`)."""
    out_sg, out_g = 0.0, 0.0
    for s_first in (True, False):
        P = {(0, 0): 1.0}
        esg = eg = 0.0
        for k in range(13):
            for i in range(k + 1):
                j = k - i
                pr = P.get((i, j))
                if not pr:
                    continue
                if (i == 6 and j <= 4) or (j == 6 and i <= 4) or i == 7 or j == 7:
                    eg += pr * (i + j)
                    continue
                if i == 6 and j == 6:
                    eg += pr * 13
                    continue
                s_serves = (k % 2 == 0) == s_first
                win = h_s if s_serves else (1.0 - h_r)
                if s_serves:
                    esg += pr
                P[(i + 1, j)] = P.get((i + 1, j), 0.0) + pr * win
                P[(i, j + 1)] = P.get((i, j + 1), 0.0) + pr * (1.0 - win)
        out_sg += esg / 2.0
        out_g += eg / 2.0
    return out_sg, out_g


def _expected_sets(p_win: float, tour: str, best_of_5: bool) -> float:
    """Expected sets from the same scenario construction (best of three:
    2 + P(a deciding set)); best of five from the gap buckets."""
    from .calculations import props as P
    p = max(0.02, min(0.98, float(p_win)))
    if best_of_5:
        return float(P._expected_sets_from_gap(abs(2.0 * p - 1.0) * 100.0, True)[0])
    fit = P._PTGW_SCEN_FIT.get(tour, P._PTGW_SCEN_FIT["ATP"])
    p3w, p3l = P._scenario_p3(p, fit, tour=tour)
    return 2.0 + p * p3w + (1.0 - p) * p3l


def _player_level(pid):
    """The player's mean level over the last 365 days (src/elo/levels), or None."""
    try:
        from .elo import levels as _lv
        return _lv.level_of(pid)
    except Exception:  # noqa: BLE001
        return None


def status() -> dict:
    r = _ratings()
    return {"available": bool(r and r.get("S")),
            "built_at": (datetime.fromtimestamp(r["built_at"], timezone.utc).isoformat(timespec="seconds")
                         if r and r.get("built_at") else None),
            "matches": (r or {}).get("matches"), "building": _state["building"],
            "level_corr": (r or {}).get("level_corr"), "level_corr_on": LEVEL_CORR_ON,
            "last_build": _state["last_build"], "last_error": _state["last_error"],
            "daily": _state["daily"]}


def start_build() -> bool:
    if _state["building"]:
        return False

    def _body():
        _state["building"] = True
        try:
            _state["last_build"] = build()
            _state["last_error"] = None
        except Exception as exc:  # noqa: BLE001
            logger.exception("ACE_POINTS build failed")
            _state["last_error"] = str(exc)[:200]
        finally:
            _state["building"] = False
    threading.Thread(target=_body, name="ace-points-build", daemon=True).start()
    return True


def start_daily() -> None:
    """Build at startup when missing or older than 36 h, then daily 06:20 ET."""
    if (os.getenv("ACE_POINTS_DAILY", "1") or "1").strip().lower() not in ("1", "true", "yes", "on"):
        return

    def _next():
        try:
            from zoneinfo import ZoneInfo
            et = ZoneInfo("America/New_York")
        except Exception:  # noqa: BLE001
            et = timezone(timedelta(hours=-4))
        now = datetime.now(et)
        nxt = now.replace(hour=6, minute=20, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        return nxt.astimezone(timezone.utc)

    def _loop():
        try:
            r = _ratings()
            if not r or (time.time() - float(r.get("built_at") or 0)) > 36 * 3600:
                time.sleep(20)
                _state["building"] = True
                try:
                    _state["last_build"] = build()
                finally:
                    _state["building"] = False
        except Exception as exc:  # noqa: BLE001
            logger.exception("ACE_POINTS startup build failed")
            _state["last_error"] = str(exc)[:200]
        while True:
            nxt = _next()
            _state["daily"]["next_at"] = nxt.isoformat(timespec="seconds")
            time.sleep(max(60.0, (nxt - datetime.now(timezone.utc)).total_seconds()))
            try:
                _state["building"] = True
                _state["last_build"] = build()
                _state["last_error"] = None
            except Exception as exc:  # noqa: BLE001
                logger.exception("ACE_POINTS daily build failed")
                _state["last_error"] = str(exc)[:200]
            finally:
                _state["building"] = False
            _state["daily"]["last_run"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    threading.Thread(target=_loop, name="ace-points-daily", daemon=True).start()
