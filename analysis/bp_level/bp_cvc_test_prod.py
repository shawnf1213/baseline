"""ATP Break Points Won: a dedicated CHALLENGER-v-CHALLENGER calibration cell
(operator 11/24), on the walk-forward replay through 11/24, scored 2026-01-01..
10-18 (where the calibrated win probability exists).

C-v-C = both players' 365-day level, from EVERY result (corpus_2025.json —
what the level-calibrated Elo reads), below 1.5 with >= 5 matches each; by the
players, so a qualifying match at a tour event between two such players is
C-v-C. Cells of the rolling 60-day calibration (K 200), all walk-forward:
  V0  live (no calibration, no split)
  V1  FREEZE_LOG 114 as built: 4 mean-level bands, levels from stats matches
  V1r the same bands, levels from every result
  V3  a C-v-C cell + the mean-level bands for every other match
  V2  classes: C-v-C / mixed / tour-v-tour
The mixture's level split uses the mean level (the source of each variant)."""
import bisect
import collections
import json
import math
import pickle
import sys

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402

LMAX = 1.5
D_DAYS, K, BANDS = 60.0, 200.0, (0.75, 1.25, 1.75)
A_LVL = 0.1519
LV = {"ATP": 2, "WTA": 2, "Challenger": 1, "WTA 125": 1, "ITF Men": 0, "ITF Women": 0}
W = (-0.6087466, 1.0235034, 1.0733207, 0.5684477, 0.2195588)
K1, K2, K3 = 30.0, 300.0, 300.0

recs = pickle.load(open("records_h365_1124.pkl", "rb"))
old = pickle.load(open(r"E:\baseline\analysis\bp_points\records_h365.pkl", "rb"))
psel_old = pickle.load(open(r"E:\baseline\analysis\bp_points\fit_out.pkl", "rb"))["psel"]
PSEL = {(r["ts"], r["ret"], r["srv"]): float(psel_old[i]) for i, r in enumerate(old) if np.isfinite(psel_old[i])}
del old
hist = collections.defaultdict(list)
for m in json.load(open("corpus_2025.json", encoding="utf-8")):
    lv = LV.get(m.get("cat"))
    if lv is None or not m.get("ts") or m.get("sc") != 100 or m.get("tour") != "ATP" or m.get("w") not in (1, 2):
        continue
    for pid in (m.get("h"), m.get("a")):
        if pid is not None:
            hist[pid].append((float(m["ts"]), lv))
for v in hist.values():
    v.sort()


def rlevel(pid, ts):
    v = hist.get(pid) or []
    lo, hi = bisect.bisect_left(v, (ts - 365 * 86400, -1)), bisect.bisect_left(v, (ts, -1))
    xs = [x for _, x in v[lo:hi]]
    return (sum(xs) / len(xs)) if len(xs) >= 5 else None


def slvl(c, ev):
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else float(ev)


def factor(r, pre):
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
    if r["tour"] != "ATP" or r["bo5"]:
        continue
    fr, nr = factor(r, "jr")
    fs, ns = factor(r, "js")
    if nr <= 0 or ns <= 0:
        continue
    k = r["io"] if r.get("io") in r["mu"] else (r["surf"] if r.get("surf") in r["mu"] else "All")
    rate = math.exp(W[0] + W[1] * math.log(max(fr, .05)) + W[2] * math.log(max(fs, .05)) + W[3] * math.log(r["mu"][k]))
    ls_s = 0.5 * (slvl(r["lv_r"], r["lv_ev"]) + slvl(r["lv_s"], r["lv_ev"]))
    lr, lsv = rlevel(r["ret"], r["ts"]), rlevel(r["srv"], r["ts"])
    known = [x for x in (lr, lsv) if x is not None]
    la_r = (sum(known) / len(known)) if known else float(r["lv_ev"])
    cvc = lr is not None and lsv is not None and lr < LMAX and lsv < LMAX
    tvt = lr is not None and lsv is not None and lr >= LMAX and lsv >= LMAX
    rows.append(dict(ts=r["ts"], day=int(r["ts"] // 86400), month=r["day"][:7], ev=r["lv_ev"], B=r["B"],
                     pred=rate * r["RG"], base=PR._BP_BASE_POP["ATP"] * rate / r["mu_tourlvl"], line=r["line"],
                     p=PSEL.get((r["ts"], r["ret"], r["srv"])), la_s=ls_s, la_r=la_r, cvc=cvc,
                     cells={"V1": bisect.bisect(BANDS, ls_s), "V1r": bisect.bisect(BANDS, la_r),
                            "V3": ("cvc" if cvc else bisect.bisect(BANDS, la_r)),
                            "V2": ("cvc" if cvc else ("tvt" if tvt else "mix"))}))
print(f"ATP BO3 records {len(rows)}; C-v-C {sum(x['cvc'] for x in rows)}; with a win probability "
      f"{sum(x['p'] is not None for x in rows)}")

# rolling sums per variant and cell
cal = {}
for v in ("V1", "V1r", "V3", "V2"):
    daily = collections.defaultdict(lambda: collections.defaultdict(lambda: [0.0, 0.0]))
    for x in rows:
        c = daily[x["cells"][v]][x["day"]]
        c[0] += x["B"]
        c[1] += x["pred"]
    cal[v] = {}
    for cell, dd in daily.items():
        ds = sorted(dd)
        cb = np.cumsum([dd[d][0] for d in ds])
        cp = np.cumsum([dd[d][1] for d in ds])
        cal[v][cell] = (ds, cb, cp)


def factor_at(v, cell, day):
    ds, cb, cp = cal[v][cell]
    hi = bisect.bisect_left(ds, day) - 1
    lo = bisect.bisect_left(ds, day - D_DAYS) - 1
    if hi < 0:
        return 1.0
    b, p = cb[hi], cp[hi]
    if lo >= 0:
        b, p = b - cb[lo], p - cp[lo]
    return (b + K) / (p + K)


def mix(p, line, base, la, split=True):
    ls = math.exp(A_LVL * (2.0 - la)) if split else 1.0
    scale = max(PR._BP_SCALE_LO, min(PR._BP_SCALE_HI, base / PR._BP_BASE_POP["ATP"]))
    m = scale / ls
    p3w, p3l = PR._scenario_p3(p, PR._PTGW_SCEN_FIT["ATP"], tour="ATP")
    pr = {"S1": p * (1 - p3w), "S2": p * p3w, "S3": (1 - p) * p3l, "S4": (1 - p) * (1 - p3l)}
    po = mm = 0.0
    for s in ("S1", "S2", "S3", "S4"):
        mu0, sd0 = PR._BP_SCEN_FIT["ATP"]["scen"][s]
        f = scale if s in ("S1", "S2") else ls * (1.0 + (m - 1.0) * PR.BP_LOSS_MATCHUP_WEIGHT)
        po += pr[s] * PR._count_sf(line, mu0 * f, sd0 * math.sqrt(f))
        mm += pr[s] * mu0 * f
    return po, mm


test = [x for x in rows if x["p"] is not None and x["ts"] >= 1767225600]
NAMES = ("V0", "V1", "V1r", "V3", "V2")
for x in test:
    line = x["line"] if x["line"] is not None else 2.5
    out = {"V0": mix(x["p"], line, x["base"], 2.0, split=False)}
    for v in ("V1", "V1r", "V3", "V2"):
        c = factor_at(v, x["cells"][v], x["day"])
        out[v] = mix(x["p"], line, x["base"] * c, x["la_s"] if v == "V1" else x["la_r"])
    x["out"] = out


def score(sel, label):
    if len(sel) < 60:
        return
    act = np.mean([x["B"] for x in sel])
    ln = [x for x in sel if x["line"] is not None and x["B"] != x["line"]]
    y = np.array([x["B"] > x["line"] for x in ln])
    cells = [f"{label:30} n={len(sel):5} act {act:.2f}"]
    for v in NAMES:
        mm = np.mean([x["out"][v][1] for x in sel])
        po = np.clip(np.array([x["out"][v][0] for x in ln]), 1e-4, 1 - 1e-4)
        cells.append(f"{v}: mix {mm:.2f} hit {((po >= .5) == y).mean():.3f} Brier {np.mean((po - y) ** 2):.4f}")
    print(" | ".join(cells))


score(test, "ALL ATP 2026")
score([x for x in test if x["cvc"]], "C-v-C (by the players)")
score([x for x in test if x["cvc"] and x["ev"] == 1], "  C-v-C at Challenger events")
score([x for x in test if x["cvc"] and x["ev"] == 2], "  C-v-C at TOUR events (qual.)")
score([x for x in test if not x["cvc"] and x["ev"] == 1], "not C-v-C at Challenger events")
score([x for x in test if not x["cvc"] and x["ev"] == 2], "not C-v-C at tour events")
score([x for x in test if x["cvc"] and x["month"] >= "2026-08"], "C-v-C Aug-Oct (end of year)")
for mth in ("2026-08", "2026-09", "2026-10"):
    score([x for x in test if x["cvc"] and x["month"] == mth], f"  C-v-C {mth}")
print("\ncurrent factors (60 days to the replay's end):", {v: {str(c): round(factor_at(v, c, max(r['day'] for r in rows) + 1), 4)
                                                             for c in cal[v]} for v in ("V1", "V1r", "V3", "V2")})
