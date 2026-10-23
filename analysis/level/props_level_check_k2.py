"""Level program step 1 — does the calibrated win probability fix the props
that hang on it? The full-season replay's Fantasy Score ran 1.3-1.4 points
LOW for a tour player against a Challenger player and 1.3-1.6 HIGH the other
way (analysis/ace_points/level_diag.py). Same records, same aces and double
faults (the shipped point model), the production scenario construction —
only the match win probability changes: the production-replicating Elo
(winprob_study.py, whole results corpus) raw vs level-calibrated (the shipped
form, x + x*Lmax + tanh(dL), refitted monthly on the trailing 365 days).
No market in either (none is stored historically); in production the market
carries 0.7 of the blend, so the live effect is about 0.3 of what shows here.
usage: python props_level_check.py   (from analysis/level; runs ../ace_points/shipped_table.py)"""
import collections
import math
import os
import pickle
import runpy
import sys
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
AP = os.path.join(HERE, "..", "ace_points")
SPLIT, WINDOW = 1767225600, 365 * 86400

# ── the calibrated probabilities on the full-results replay ─────────────────
rec = pickle.load(open(os.path.join(HERE, "winprob_records.pkl"), "rb"))["rec"]


def logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def sig(z):
    return 1 / (1 + np.exp(-z))


def lv(c, ev):
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else float(ev)


def maj(c, ev):
    return max((2, 1, 0), key=lambda k: (c[k], k)) if sum(c) else ev


P0 = np.array([x["p"] for x in rec], float)
Y = np.array([x["y"] for x in rec])
TS = np.array([x["ts"] for x in rec])
TOUR = np.array([x["tour"] for x in rec])
SC = np.array([x["sc"] for x in rec])
LH = np.array([lv(x["ch"], x["lv"]) for x in rec])
LA = np.array([lv(x["ca"], x["lv"]) for x in rec])
MH = np.array([maj(x["ch"], x["lv"]) for x in rec])
MA = np.array([maj(x["ca"], x["lv"]) for x in rec])
Fx = np.c_[logit(P0), logit(P0) * np.maximum(LH, LA), np.tanh(LH - LA)]


def fit(Fm, y, l2=1.0):
    pr = np.zeros(Fm.shape[1]); pr[0] = 1.0
    w = pr.copy()
    for _ in range(60):
        p = sig(Fm @ w)
        s = np.linalg.solve((Fm * (p * (1 - p))[:, None]).T @ Fm + l2 * np.eye(len(w)),
                            Fm.T @ (p - y) + l2 * (w - pr))
        w -= s
        if np.abs(s).max() < 1e-10:
            break
    return w


PC = np.full(len(rec), np.nan)
for mo in sorted({datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m") for t in TS[TS >= SPLIT]}):
    y_, mm = int(mo[:4]), int(mo[5:])
    m0 = int(datetime(y_, mm, 1, tzinfo=timezone.utc).timestamp())
    m1 = int(datetime(y_ + (mm == 12), mm % 12 + 1, 1, tzinfo=timezone.utc).timestamp())
    tr = (TS >= m0 - WINDOW) & (TS < m0) & (SC == 100)
    for t in ("ATP", "WTA"):
        w = fit(Fx[tr & (TOUR == t)], Y[tr & (TOUR == t)])
        m = (TS >= m0) & (TS < m1) & (TOUR == t)
        PC[m] = sig(Fx[m] @ w)
idx = {}
for i, x in enumerate(rec):
    if x["ts"] >= SPLIT:
        idx[(x["ts"], frozenset((x["h"], x["a"])))] = i

# ── the ace study's records, shipped aces / double faults ───────────────────
os.chdir(AP)
sys.argv = ["shipped_table.py"]
g = runpy.run_path("shipped_table.py", run_name="__st__")
recs = pickle.load(open("records_h180.pkl", "rb"))
Pm = g["P"] if "P" in g else None
import src.calculations.props as PROPS  # noqa: E402  (fit.py put backend on the path)

new, df_new, wta, hold = g["new"], g["df_new"], g["wta"], g["hold"]
ACE_K2 = pickle.load(open(os.path.join(AP, "level_forms_out.pkl"), "rb"))["pred"]["K2"]
r_arr, r_df = g["r_arr"], g["r_df"]
FS, line_fs = g["FS"], g["line_fs"]
SM, MB = PROPS._FS_SET_MARGIN, PROPS._FS_MARGIN_BOUNDS
_c = {}


def scen(p, tour, bo5):
    k = (round(float(p), 3), tour, bo5)
    if k not in _c:
        fmt = "best_of_5" if bo5 else "best_of_3"
        fitp = PROPS._PTGW_SCEN_BO5 if bo5 else PROPS._PTGW_SCEN_FIT.get(tour, PROPS._PTGW_SCEN_FIT["ATP"])
        pp = max(0.02, min(0.98, float(p)))
        p3w, p3l = PROPS._scenario_p3(pp, fitp, tour=tour)
        pr = {"S1": pp * (1 - p3w), "S2": pp * p3w, "S3": (1 - pp) * p3l, "S4": (1 - pp) * (1 - p3l)}
        sg = PROPS.scenario_games(pp, tour, fmt)
        parts = []
        for s in ("S1", "S2", "S3", "S4"):
            lo, hi = MB[fmt][s]
            fm = sg[s][0][0] - sg[s][1][0]
            parts.append((pr[s], max(lo, min(hi, fm)) + 3.0 * SM[fmt][s] + 10.0,
                          sg[s][0][1] ** 2 + sg[s][1][1] ** 2))
        gw = sum(pr[s] * sg[s][0][0] for s in pr)
        tg = sum(pr[s] * (sg[s][0][0] + sg[s][1][0]) for s in pr)
        _c[k] = (parts, gw, tg)
    return _c[k]


def fs_po(parts, a, av, d, dv, line):
    mean = po = 0.0
    for p, base, gvar in parts:
        mu = base + 0.5 * (a - d)
        sd = math.sqrt(gvar + 0.25 * (av + dv))
        mean += p * mu
        po += p * PROPS._norm_sf(line, mu, sd)
    return mean, po


rows = collections.defaultdict(list)
miss = 0
for i in np.where(hold)[0]:
    r = recs[i]
    j = idx.get((r["ts"], frozenset((r["srv"], r["ret"]))))
    if j is None or not np.isfinite(PC[j]):
        miss += 1
        continue
    home = rec[j]["h"] == r["srv"]
    p_raw = P0[j] if home else 1 - P0[j]
    p_cal = PC[j] if home else 1 - PC[j]
    lv_s, lv_r = (MH[j], MA[j]) if home else (MA[j], MH[j])
    a, d = new[i], df_new[i]
    av, dv = a + a * a / r_arr[i], d + d * d / r_df[i]
    out = {"tour": r["tour"], "mu": f"{['itf', 'chall', 'tour'][lv_s]} v {['itf', 'chall', 'tour'][lv_r]}",
           "fs": FS[i], "line": line_fs[i], "gw": r["gw"], "tg": r["gw"] + r["gl"], "won": r["won"]}
    a2 = ACE_K2[i] if np.isfinite(ACE_K2[i]) else a
    av2 = a2 + a2 * a2 / r_arr[i]
    for tag, p, aa, aav in (("raw", p_raw, a, av), ("cal", p_cal, a, av), ("calK2", p_cal, a2, av2)):
        parts, gw, tg = scen(p, r["tour"], bool(r["bo5"]))
        m, po = fs_po(parts, aa, aav, d, dv, line_fs[i] if line_fs[i] == line_fs[i] else 15.5)
        out.update({f"fs_{tag}": m, f"po_{tag}": po, f"gw_{tag}": gw, f"tg_{tag}": tg, f"p_{tag}": p})
    rows[(out["tour"], out["mu"])].append(out)
    rows[(out["tour"], "ALL")].append(out)
print(f"\nmatched {sum(len(v) for k, v in rows.items() if k[1] == 'ALL')} holdout server records ({miss} unmatched)")
print("FS: calibrated win prob, shipped aces vs level-corrected aces (K2)")
print("tour | matchup (server v returner) | n | FS actual | FS mean K0 / K2 | FS MAE K0 / K2 | FS hit K0 / K2 "
      "| FS Brier K0 / K2 | PTGW bias | TG bias | win% actual / p")
for (t, mu) in sorted(rows, key=lambda k: (k[0], k[1] != "ALL", k[1])):
    v = rows[(t, mu)]
    if len(v) < 80:
        continue
    A = lambda k: np.array([x[k] for x in v], float)  # noqa: E731
    fs, line = A("fs"), A("line")
    hl = np.isfinite(line) & (fs != line)
    ov = (fs > line)[hl]
    cells = []
    for tag in ("cal", "calK2"):
        cells.append((A(f"fs_{tag}").mean(), np.abs(fs - A(f"fs_{tag}")).mean(),
                      ((A(f"po_{tag}")[hl] > 0.5) == ov).mean(), np.mean((A(f"po_{tag}")[hl] - ov) ** 2),
                      (A("gw") - A(f"gw_{tag}")).mean(), (A("tg") - A(f"tg_{tag}")).mean(), A(f"p_{tag}").mean()))
    (m0, e0, h0, b0, g0, t0_, p0), (m1, e1, h1, b1, g1, t1, p1) = cells
    print(f"{t} | {mu:14} | {len(v):5} | {fs.mean():5.2f} | {m0:5.2f} / {m1:5.2f} | {e0:.3f} / {e1:.3f} | "
          f"{h0:.3f} / {h1:.3f} | {b0:.4f} / {b1:.4f} | {g0:+.2f} / {g1:+.2f} | {t0_:+.2f} / {t1:+.2f} | "
          f"{A('won').mean():.3f} / {p0:.3f} / {p1:.3f}")
