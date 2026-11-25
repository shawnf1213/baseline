"""Test 1 (11/24) — does the LIVE opponent-adjusted break rate (src/bp_points,
FREEZE_LOG 51) carry a level-gap bias? Unselected: every returner-side record
of the walk-forward replay (analysis/bp_points/records_h365.pkl, factors read
BEFORE each match). Breaks actual / predicted, by the gap between the
returner's and the server's 365-day level (tour 2 / Challenger 1 / ITF 0),
2026 only (the rate was fitted on 2024-07..2025-12)."""
import math
import pickle
import sys

import numpy as np

recs = pickle.load(open(r"E:\baseline\analysis\bp_points\records_h365.pkl", "rb"))
W = (-0.6087466, 1.0235034, 1.0733207, 0.5684477, 0.2195588)
K1, K2, K3 = 30.0, 300.0, 300.0
SPLIT = 1767225600          # 2026-01-01


def lvl(c, ev):
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else float(ev)


def factor(r, side):
    pre = "jr" if side == "r" else "js"
    bA, eA, nA = r.get(f"{pre}_All", [0, 0, 0])
    surf, io = r.get("surf"), r.get("io")
    bS, eS, _ = r.get(f"{pre}_{surf}", [0, 0, 0]) if surf in ("Hard", "Clay", "Grass") else (0, 0, 0)
    fA = (bA + K1) / (eA + K1)
    fS = (bS + K2 * fA) / (eS + K2)
    if surf == "Hard" and io:
        bI, eI, _ = r.get(f"{pre}_{io}", [0, 0, 0])
        return (bI + K3 * fS) / (eI + K3), nA
    return fS, nA


rows = []
for r in recs:
    if r["ts"] < SPLIT:
        continue
    fr, nr = factor(r, "r")
    fs, ns = factor(r, "s")
    if nr <= 0 or ns <= 0:
        continue
    k = r["io"] if r.get("io") in r["mu"] else (r["surf"] if r.get("surf") in r["mu"] else "All")
    mu = r["mu"][k]
    rate = math.exp(W[0] + W[1] * math.log(max(fr, .05)) + W[2] * math.log(max(fs, .05))
                    + W[3] * math.log(mu) + W[4] * (r["tour"] == "WTA"))
    rows.append((r["tour"], r["lv_ev"], lvl(r["lv_r"], r["lv_ev"]), lvl(r["lv_s"], r["lv_ev"]),
                 r["B"], r["RG"], rate * r["RG"], nr, ns, r["won"]))
print("2026 returner-side records with both sides' statistics:", len(rows))
T = np.array([x[0] for x in rows])
EV = np.array([x[1] for x in rows])
LR = np.array([x[2] for x in rows])
LS = np.array([x[3] for x in rows])
B = np.array([x[4] for x in rows])
PRED = np.array([x[6] for x in rows])
NS = np.array([x[8] for x in rows])
WON = np.array([x[9] for x in rows])
DL = LR - LS


def cell(m):
    if m.sum() < 30:
        return f"n={m.sum():5}      -     "
    return f"n={m.sum():5} act/pred {B[m].sum() / PRED[m].sum():.3f}"


for tour in ("ATP", "WTA"):
    print(f"\n== {tour}: actual / predicted breaks by returner level - server level (dL)")
    for evn, ev in (("all events", None), ("Challenger / 125 events", 1), ("tour events", 2), ("ITF events", 0)):
        base = (T == tour) if ev is None else ((T == tour) & (EV == ev))
        cells = []
        for a, b in ((-9, -0.6), (-0.6, -0.25), (-0.25, 0.25), (0.25, 0.6), (0.6, 9)):
            cells.append(f"dL {a:+.2f}..{b:+.2f}: " + cell(base & (DL >= a) & (DL < b)))
        print(f"  {evn:24} " + " | ".join(cells))
    m = T == tour
    print("  by the SERVER's level (all events):",
          " | ".join(f"Ls {a:.1f}-{b:.1f}: " + cell(m & (LS >= a) & (LS < b))
                     for a, b in ((0, .35), (.35, .75), (.75, 1.25), (1.25, 1.65), (1.65, 2.01))))
    print("  by the RETURNER's level (all events):",
          " | ".join(f"Lr {a:.1f}-{b:.1f}: " + cell(m & (LR >= a) & (LR < b))
                     for a, b in ((0, .35), (.35, .75), (.75, 1.25), (1.25, 1.65), (1.65, 2.01))))
    print("  server sample (pseudo... return games behind the server factor):",
          " | ".join(f"n_s {a}-{b}: " + cell(m & (NS >= a) & (NS < b))
                     for a, b in ((0, 60), (60, 150), (150, 400), (400, 1e9))))
