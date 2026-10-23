"""
Walk-forward replay of the tennis stat corpus for the ace / double-fault rebuild
(operator, 2026-10-22: "Tennis fantasy score is underrating big servers,
especially on indoor hard courts ... Build the projection from the point level,
not match averages").

ONE PASS, IN DATE ORDER, EVERY NUMBER FROM BEFORE THE MATCH IT DESCRIBES. For
each server-side record of a completed board-level match (ATP, WTA, Challenger,
WTA 125) it stores:

  * the CURRENT production ace model, replicated exactly (src/ace_ratings.py:
    per-service-game rate, decay, K_SG / K_RET shrinkage, joint opponent
    quality) — its rate per service game and the multiplier terms;
  * the raw decayed sums the NEW point-level model is built from — the server's
    aces and returner-weighted service points at three levels (all surfaces,
    surface, indoor/outdoor hard), the tour means at each level, the returner's
    aces allowed against expectation, the event's aces against expectation,
    points per service game, first-serve-in rate, double faults per second
    serve — so the shrinkage strengths can be FITTED afterwards without
    replaying;
  * the pre-match Elo win probability (src/elo, level-seeded), the actuals
    (aces, double faults, service points, games, sets, Fantasy Score by the
    grader's own formula, features._fantasy_score), and trailing-10 lines.

Reads the corpus export only (stat_corpus.jsonl, FREEZE_LOG 29) — no network,
no database. Writes records.pkl beside this file.

usage: python replay.py <stat_corpus.jsonl> <venues.json> [half_life_days]
"""
import collections
import json
import math
import os
import pickle
import re
import sys
import time
import unicodedata

sys.path.insert(0, r"E:\baseline\backend")
from src import ace_ratings as AR                       # noqa: E402  the current model
from src.constants import (COURT_CPR, GENERIC_SURFACE_CPR,  # noqa: E402
                           resolve_court_name)
from src.elo import Ratings                             # noqa: E402

CORPUS, VENUES = sys.argv[1], sys.argv[2]
H_DAYS = float(sys.argv[3]) if len(sys.argv) > 3 else 365.0
LAM = math.log(2) / (H_DAYS * 86400.0)
LAM_VEN = math.log(2) / (730.0 * 86400.0)      # events change slowly: 2-year half-life
BOARD = {"ATP", "WTA", "Challenger", "WTA 125"}
SURFS = ("Hard", "Clay", "Grass")
GS = ("australian open", "roland garros", "french open", "wimbledon", "us open")
SET_RE = re.compile(r"(\d+)-(\d+)")
# Pseudo-counts used INSIDE the accumulators (the server's expectation fed to
# the returner and event sums). The final-level strengths are fitted later.
K_ACC_PTS = 400.0
K_ACC_RET = 25.0
# FIRST-SERVE BASIS (operator 2026-10-22: "aces are how many aces a player can
# generate per point ... based on 1st serves in"; the returner "how many aces
# that player allows ... based on 1st serves returned"): the same joint
# accumulators with FIRST SERVES IN as the exposure.
K_ACC_FS1 = 240.0          # ~400 service points at a 60% first-serve rate
SEED = {"ATP": 1650.0, "WTA": 1650.0, "Challenger": 1500.0, "WTA 125": 1500.0}

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"records_h{int(H_DAYS)}.pkl")


def norm(s):
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9 ]", " ", s)


# ── venues: city -> elevation (as the current study does) ────────────────────
ven = json.load(open(VENUES, encoding="utf-8"))
city_elev = collections.defaultdict(list)
for v in ven:
    e, c = v.get("elevation_m"), norm(v.get("city") or "").strip()
    if isinstance(e, (int, float)) and c and len(c) >= 4:
        city_elev[c].append(e)
city_elev = {c: sorted(v)[len(v) // 2] for c, v in city_elev.items()}
_elev_c, _pace_c = {}, {}


def elevation(t):
    if t not in _elev_c:
        n, best = " " + norm(t) + " ", None
        for c, e in city_elev.items():
            if " " + c + " " in n and (best is None or len(c) > best[0]):
                best = (len(c), e)
        _elev_c[t] = best[1] if best else None
    return _elev_c[t]


def pace_delta(t, tour, surf):
    k = (t, tour, surf)
    if k not in _pace_c:
        key = resolve_court_name(t or "", tour, surf) if t else ""
        cpr = COURT_CPR.get(key) if key else None
        base = GENERIC_SURFACE_CPR.get(surf, 36)
        _pace_c[k] = (float(cpr) - float(base)) if isinstance(cpr, (int, float)) else 0.0
    return _pace_c[k]


def tkey(t):
    """Event identity across years: the tournament name without years/sponsors."""
    n = norm(t)
    n = re.sub(r"\b(19|20)\d\d\b", " ", n)
    return " ".join(n.split())[:40]


class Acc:
    """Exponentially decayed sums keyed by anything."""
    __slots__ = ("d", "lam")

    def __init__(self, lam):
        self.d, self.lam = {}, lam

    def get(self, k, now, width):
        v = self.d.get(k)
        if v is None:
            return [0.0] * width
        f = math.exp(-self.lam * max(0.0, now - v[-1]))
        return [x * f for x in v[:-1]]

    def add(self, k, now, vals):
        cur = self.get(k, now, len(vals))
        self.d[k] = [a + b for a, b in zip(cur, vals)] + [now]


def main():
    t0 = time.time()
    rows = []
    for line in open(CORPUS, encoding="utf-8"):
        r = json.loads(line)
        if r.get("sc") != 100 or r.get("surf") not in SURFS or r.get("tour") not in ("ATP", "WTA"):
            continue
        rows.append(r)
    rows.sort(key=lambda r: (r["ts"], r["e"]))
    print(f"matches {len(rows)} loaded in {time.time() - t0:.0f}s", flush=True)

    # current model state (src/ace_ratings.replay, verbatim math)
    srv_c, ret_c, pop_c = {}, {}, {}
    zero3 = [0.0, 0.0, 0.0]
    # new model state
    S = Acc(LAM)        # (pid, lvl) -> [aces, pts x returner factor, pts, n]
    R = Acc(LAM)        # (pid, lvl) -> [aces allowed, expected]
    V = Acc(LAM_VEN)    # (tour, event) -> [aces, expected, n]
    POP = {}            # (tour, lvl) -> [aces, pts, df, ss, fsin, sp]
    G = Acc(LAM)        # pid -> [service pts, service games, pts won on serve]
    RG = Acc(LAM)       # pid -> [return pts faced, return games, return pts won]
    D = Acc(LAM)        # (pid, lvl) -> [df, second serves, first serves in, sp]
    S1 = Acc(LAM)       # (pid, lvl) -> [aces, first serves in x returner factor, first serves in, n]
    R1 = Acc(LAM)       # (pid, lvl) -> [aces allowed, expected on the first serves faced]
    V1 = Acc(LAM_VEN)   # (tour, event) -> [aces, expected on first serves in, n]
    POP1 = {}           # (tour, lvl) -> [aces, first serves in]
    elo = Ratings(seed_fn=lambda pid, tour, cat, ts: SEED.get(cat, 1350.0))
    hist_a = collections.defaultdict(lambda: collections.deque(maxlen=10))
    hist_fs = collections.defaultdict(lambda: collections.deque(maxlen=10))
    out = []

    for x in rows:
        ts, tour, surf, cat = x["ts"], x["tour"], x["surf"], x.get("cat") or tour
        ind = 1 if x.get("ind") else 0
        io = ("HardIn" if ind else "HardOut") if surf == "Hard" else surf
        st = x.get("st") or {}
        sets = [(int(a), int(b)) for a, b in SET_RE.findall(x.get("score") or "")]
        tname = x.get("t") or ""
        bo5 = len(sets) >= 4 or (tour == "ATP" and any(g in tname.lower() for g in GS)
                                 and "qualif" not in (x.get("rnd") or "").lower()
                                 and "qualif" not in tname.lower())
        h, a, w = x["h"], x["a"], x.get("w")
        sides = []
        for si, (S_id, R_id) in enumerate(((h, a), (a, h))):
            def g(name, j, si=si):
                v = st.get(name)
                return v[2 * si + j] if v and v[2 * si + j] is not None else None
            A, DF = g("aces", 0), g("double faults", 0)
            SP, FSIN, SG = g("first serve", 1), g("first serve", 0), g("service games played", 0)
            SPW = g("service points won", 0)
            sides.append((S_id, R_id, A, DF, SP, FSIN, SG, SPW))
        valid = [s for s in sides if s[2] is not None and s[4] and s[4] >= 15 and s[6]]
        board = cat in BOARD

        # ── score parse (games / sets / tiebreaks) ──
        gh = sum(p for p, q in sets)
        ga = sum(q for p, q in sets)
        tb = sum(1 for p, q in sets if (p, q) in ((7, 6), (6, 7)))
        need = 3 if bo5 else 2
        sp = len(sets)

        # ── PRE-MATCH reads ──
        if board and len(valid) == 2 and sets and w in (1, 2):
            p_home = elo.pre_match(h, a, surf)
            elev = elevation(tname)
            pdel = pace_delta(tname, tour, surf)
            tk = tkey(tname)
            for si, (S_id, R_id, A, DF, SP, FSIN, SG, SPW) in enumerate(sides):
                won = (w == 1) == (si == 0)
                gw, gl = (gh, ga) if si == 0 else (ga, gh)
                sw = need if won else sp - need
                fs = 10.0 + (gw - gl) + 3.0 * (sw - (sp - sw)) + 0.5 * A - 0.5 * (DF or 0)
                # current model (ace_ratings.lookup math, pre-match sums)
                m_all, m_s = AR._mu_sg(pop_c, tour, surf)
                a_all, a_s = srv_c.get((S_id, "All")), srv_c.get((S_id, surf))
                g_surf = AR._server_rate(AR._decay(a_all[:3], a_all[3], ts) if a_all else zero3,
                                         AR._decay(a_s[:3], a_s[3], ts) if a_s else zero3, m_all, m_s)
                b_all, b_s = ret_c.get((R_id, "All")), ret_c.get((R_id, surf))
                supp = AR._returner_factor(AR._decay(b_all[:3], b_all[3], ts) if b_all else zero3,
                                           AR._decay(b_s[:3], b_s[3], ts) if b_s else zero3)
                # new model raw sums
                rec = {
                    "ts": ts, "day": x.get("day"), "tour": tour, "cat": cat, "surf": surf, "ind": ind,
                    "io": io, "t": tname, "tk": tk, "bo5": int(bo5), "srv": S_id, "ret": R_id,
                    "name": x["hn"] if si == 0 else x["an"],
                    "A": A, "DF": DF or 0.0, "SP": SP, "FSIN": FSIN or 0.0, "SG": SG, "won": int(won),
                    "gw": gw, "gl": gl, "sets": sp, "tb": tb, "fs": fs,
                    "p_win": (p_home if si == 0 else (1 - p_home)) if p_home is not None else None,
                    "elev": elev, "pace": pdel,
                    "cur_g": g_surf, "cur_mu": m_s, "cur_supp": supp,
                    "pop": {lv: list(POP.get((tour, lv), [0.0] * 6)) for lv in ("All", surf, io)},
                    "s_all": S.get((S_id, "All"), ts, 4), "s_s": S.get((S_id, surf), ts, 4),
                    "s_io": S.get((S_id, io), ts, 4),
                    "r_all": R.get((R_id, "All"), ts, 2), "r_s": R.get((R_id, surf), ts, 2),
                    "v": V.get((tour, tk), ts, 3),
                    "g_srv": G.get(S_id, ts, 3), "g_ret": RG.get(R_id, ts, 3),
                    "g_opp_srv": G.get(R_id, ts, 3),
                    "rg_srv": RG.get(S_id, ts, 3),          # the server's own RETURN record
                    "d_all": D.get((S_id, "All"), ts, 4), "d_s": D.get((S_id, surf), ts, 4),
                    "d_io": D.get((S_id, io), ts, 4),
                    "s1_all": S1.get((S_id, "All"), ts, 4), "s1_s": S1.get((S_id, surf), ts, 4),
                    "s1_io": S1.get((S_id, io), ts, 4),
                    "r1_all": R1.get((R_id, "All"), ts, 2), "r1_s": R1.get((R_id, surf), ts, 2),
                    "v1": V1.get((tour, tk), ts, 3),
                    "pop1": {lv: list(POP1.get((tour, lv), [0.0, 0.0])) for lv in ("All", surf, io)},
                    "line_a": (math.floor(sum(hist_a[S_id]) / len(hist_a[S_id])) + 0.5)
                    if len(hist_a[S_id]) >= 5 else None,
                    "line_fs": (math.floor(sum(hist_fs[S_id]) / len(hist_fs[S_id])) + 0.5)
                    if len(hist_fs[S_id]) >= 5 else None,
                }
                out.append(rec)
            for si, (S_id, R_id, A, DF, SP, FSIN, SG, SPW) in enumerate(sides):
                won = (w == 1) == (si == 0)
                gw, gl = (gh, ga) if si == 0 else (ga, gh)
                sw = need if won else sp - need
                hist_a[S_id].append(A)
                hist_fs[S_id].append(10.0 + (gw - gl) + 3.0 * (sw - (sp - sw)) + 0.5 * A - 0.5 * (DF or 0))

        # ── UPDATES (every level, ITF included, so the ratings share one scale) ──
        for (S_id, R_id, A, DF, SP, FSIN, SG, SPW) in valid:
            # current model (ace_ratings.replay verbatim)
            m_all, m_s = AR._mu_sg(pop_c, tour, surf)
            a_all, a_s = srv_c.get((S_id, "All")), srv_c.get((S_id, surf))
            gcur = AR._server_rate(AR._decay(a_all[:3], a_all[3], ts) if a_all else zero3,
                                   AR._decay(a_s[:3], a_s[3], ts) if a_s else zero3, m_all, m_s)
            b_all, b_s = ret_c.get((R_id, "All")), ret_c.get((R_id, surf))
            rcur = AR._returner_factor(AR._decay(b_all[:3], b_all[3], ts) if b_all else zero3,
                                       AR._decay(b_s[:3], b_s[3], ts) if b_s else zero3)
            for key, store, vals in (((S_id, "All"), srv_c, [A, SG * rcur, 1.0]),
                                     ((S_id, surf), srv_c, [A, SG * rcur, 1.0]),
                                     ((R_id, "All"), ret_c, [A, gcur * SG, 1.0]),
                                     ((R_id, surf), ret_c, [A, gcur * SG, 1.0])):
                cur = store.get(key)
                base = AR._decay(cur[:3], cur[3], ts) if cur else [0.0, 0.0, 0.0]
                store[key] = [base[0] + vals[0], base[1] + vals[1], base[2] + vals[2], ts]
            for key in ((tour, "All"), (tour, surf)):
                p = pop_c.setdefault(key, [0.0, 0.0])
                p[0] += A
                p[1] += SG
            # new model: server per-point rate vs an AVERAGE returner, joint scale
            pa = POP.get((tour, "All"), [0.0] * 6)
            mu_all = pa[0] / pa[1] if pa[1] > 20000 else (0.07 if tour == "ATP" else 0.035)
            sa = S.get((S_id, "All"), ts, 4)
            r_srv = (sa[0] + K_ACC_PTS * mu_all) / (sa[1] + K_ACC_PTS)
            ra = R.get((R_id, "All"), ts, 2)
            f_ret = (ra[0] + K_ACC_RET) / (ra[1] + K_ACC_RET)
            exp_a = r_srv * f_ret * SP
            for lv in ("All", surf, io):
                S.add((S_id, lv), ts, [A, SP * f_ret, SP, 1.0])
                POP.setdefault((tour, lv), [0.0] * 6)
                pp = POP[(tour, lv)]
                pp[0] += A
                pp[1] += SP
                pp[2] += (DF or 0.0)
                pp[3] += max(0.0, SP - (FSIN or 0.0))
                pp[4] += (FSIN or 0.0)
                pp[5] += SP
                D.add((S_id, lv), ts, [DF or 0.0, max(0.0, SP - (FSIN or 0.0)), FSIN or 0.0, SP])
            for lv in ("All", surf):
                R.add((R_id, lv), ts, [A, r_srv * SP])
            V.add((tour, tkey(tname)), ts, [A, exp_a, 1.0])
            # first-serve basis: aces per first serve in, joint scale
            if FSIN and FSIN >= 8:
                p1 = POP1.get((tour, "All"), [0.0, 0.0])
                mu1 = p1[0] / p1[1] if p1[1] > 12000 else (0.12 if tour == "ATP" else 0.06)
                s1a = S1.get((S_id, "All"), ts, 4)
                r_srv1 = (s1a[0] + K_ACC_FS1 * mu1) / (s1a[1] + K_ACC_FS1)
                r1a = R1.get((R_id, "All"), ts, 2)
                f_ret1 = (r1a[0] + K_ACC_RET) / (r1a[1] + K_ACC_RET)
                for lv in ("All", surf, io):
                    S1.add((S_id, lv), ts, [A, FSIN * f_ret1, FSIN, 1.0])
                    q = POP1.setdefault((tour, lv), [0.0, 0.0])
                    q[0] += A
                    q[1] += FSIN
                for lv in ("All", surf):
                    R1.add((R_id, lv), ts, [A, r_srv1 * FSIN])
                V1.add((tour, tkey(tname)), ts, [A, r_srv1 * f_ret1 * FSIN, 1.0])
            G.add(S_id, ts, [SP, SG, SPW or 0.0])
            RG.add(R_id, ts, [SP, SG, SP - (SPW or 0.0)])
        if w in (1, 2):
            try:
                win, lose = (h, a) if w == 1 else (a, h)
                elo.update(win, lose, surf, ts, tour=tour, category=cat)
            except Exception:  # noqa: BLE001
                pass

    pickle.dump(out, open(OUT, "wb"))
    print(f"records {len(out)} -> {OUT} in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
