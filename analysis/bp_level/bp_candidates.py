"""Test 3 (11/24) — candidate fixes for ATP Break Points Won at Challenger level,
on the walk-forward replay (analysis/bp_points/records_h365.pkl), 2026 holdout,
the live rate, the calibrated win probability, trailing-10 lines.

  C0  live: ATP table, winner x scale, loser x (1 + 0.35 (scale - 1))
  C1  the ATP elastic constants already recorded in props._BP_ELASTIC (fitted
      on tour-level matches, never switched on for the ATP)
  C2  LEVEL-SEPARATED table: the scale splits into the match's LEVEL (how
      many breaks a match between players of this average level produces,
      relative to tour level — applied in every scenario, winner and loser)
      and the MATCHUP (this returner v this server relative to that level —
      full in a win, 0.35 in a loss, as live). At tour level (level 2) the
      split is 1 x scale: identical to live.

The level curve ls(L) = exp(a (2 - L)), L = the mean of the two players'
365-day levels, a fitted (Poisson) on 2024-07..2025-12 ATP records only."""
import math
import pickle
import sys

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402

HERE = r"E:\baseline\analysis\bp_points"
recs = pickle.load(open(HERE + r"\records_h365.pkl", "rb"))
fo = pickle.load(open(HERE + r"\fit_out.pkl", "rb"))
PRED, PSEL = fo["PRED"]["joint"], fo["psel"]
SPLIT, FIT0 = 1767225600, 1719792000


def lvl(c, ev):
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else float(ev)


# ── fit the level curve on 2024-07..2025-12 (ATP): breaks per return game over
# the tour-level rate, as exp(a (2 - Lavg)) ─────────────────────────────────
xs, ys, ws = [], [], []
for r in recs:
    if r["tour"] != "ATP" or not (FIT0 <= r["ts"] < SPLIT) or r["bo5"]:
        continue
    la = 0.5 * (lvl(r["lv_r"], r["lv_ev"]) + lvl(r["lv_s"], r["lv_ev"]))
    xs.append(2.0 - la)
    ys.append(r["B"])
    ws.append(r["RG"] * r["mu_tourlvl"])
xs, ys, ws = np.array(xs), np.array(ys), np.array(ws)
a = 0.0
for _ in range(50):                      # Newton on the Poisson log-likelihood
    mu = ws * np.exp(a * xs)
    g, h = np.sum((ys - mu) * xs), np.sum(mu * xs * xs)
    a += g / h
print(f"level curve: ls(L) = exp({a:.4f} x (2 - L))   ls(1) = {math.exp(a):.3f}  ls(0.5) = {math.exp(1.5 * a):.3f}"
      f"  (fit n={len(xs)})")


def mix_c2(p, line, base, fmt, la):
    ls = math.exp(a * (2.0 - la))
    base_pop = PR._BP_BASE_POP_BO5 if fmt == "best_of_5" else PR._BP_BASE_POP["ATP"]
    scale = max(PR._BP_SCALE_LO, min(PR._BP_SCALE_HI, base / base_pop))
    m = scale / ls                                         # the matchup part
    pfit = PR._PTGW_SCEN_BO5 if fmt == "best_of_5" else PR._PTGW_SCEN_FIT["ATP"]
    p3w, p3l = PR._scenario_p3(p, pfit, tour="ATP")
    pr = {"S1": p * (1 - p3w), "S2": p * p3w, "S3": (1 - p) * p3l, "S4": (1 - p) * (1 - p3l)}
    bfit = (PR._BP_SCEN_BO5 if fmt == "best_of_5" else PR._BP_SCEN_FIT["ATP"])["scen"]
    po = mm = 0.0
    for s in ("S1", "S2", "S3", "S4"):
        mu0, sd0 = bfit[s]
        f = scale if s in ("S1", "S2") else ls * (1.0 + (m - 1.0) * PR.BP_LOSS_MATCHUP_WEIGHT)
        mu_s, sd_s = mu0 * f, sd0 * math.sqrt(f)
        po += pr[s] * PR._count_sf(line, mu_s, sd_s)
        mm += pr[s] * mu_s
    return po, mm


rows = []
for i, r in enumerate(recs):
    if r["tour"] != "ATP" or r["ts"] < SPLIT or not np.isfinite(PSEL[i]) or not np.isfinite(PRED[i]):
        continue
    fmt = "best_of_5" if r["bo5"] else "best_of_3"
    base_pop = PR._BP_BASE_POP_BO5 if r["bo5"] else PR._BP_BASE_POP["ATP"]
    base = base_pop * PRED[i] / r["mu_tourlvl"]
    lr, ls_ = lvl(r["lv_r"], r["lv_ev"]), lvl(r["lv_s"], r["lv_ev"])
    line = r["line"] if r["line"] is not None else 2.5
    p = float(PSEL[i])
    PR.BP_SCEN_ELASTIC_TOURS = frozenset({"WTA"})
    m0 = PR.bp_scenario_mixture(p, line, base, "ATP", fmt)
    PR.BP_SCEN_ELASTIC_TOURS = frozenset({"WTA", "ATP"})
    m1 = PR.bp_scenario_mixture(p, line, base, "ATP", fmt)
    PR.BP_SCEN_ELASTIC_TOURS = frozenset({"WTA"})
    po2, mm2 = (m0["p_over"], m0["mixture_mean"]) if r["bo5"] else mix_c2(p, line, base, fmt, 0.5 * (lr + ls_))
    rows.append(dict(ev=r["lv_ev"], dl=lr - ls_, la=0.5 * (lr + ls_), B=r["B"], line=r["line"], p=p,
                     po=(m0["p_over"], m1["p_over"], po2), mm=(m0["mixture_mean"], m1["mixture_mean"], mm2)))
print("2026 ATP records:", len(rows))
NAMES = ("C0 live", "C1 elastic", "C2 level-sep")


def report(sel, label):
    if len(sel) < 60:
        return
    act = np.array([x["B"] for x in sel])
    out = [f"{label:34} n={len(sel):5} act {act.mean():.2f}"]
    ln = [x for x in sel if x["line"] is not None and x["B"] != x["line"]]
    y = np.array([x["B"] > x["line"] for x in ln])
    for k, nm in enumerate(NAMES):
        mm = np.array([x["mm"][k] for x in sel])
        po = np.clip(np.array([x["po"][k] for x in ln]), 1e-4, 1 - 1e-4)
        out.append(f"{nm}: mix {mm.mean():.2f} hit {((po >= .5) == y).mean():.3f} Brier {np.mean((po - y) ** 2):.4f} "
                   f"LL {-np.mean(y * np.log(po) + (1 - y) * np.log(1 - po)):.4f}")
    print(" | ".join(out))


report(rows, "ALL ATP 2026")
for evn, ev in (("Challenger events", 1), ("tour events", 2)):
    print(f"\n-- {evn}")
    report([x for x in rows if x["ev"] == ev], f"{evn} all")
    for a_, b_ in ((-9, -0.6), (-0.6, -0.25), (-0.25, 0.25), (0.25, 0.6), (0.6, 9)):
        report([x for x in rows if x["ev"] == ev and a_ <= x["dl"] < b_], f"  dL {a_:+.2f}..{b_:+.2f}")
    for a_, b_ in ((0, 0.75), (0.75, 1.25), (1.25, 1.75), (1.75, 2.01)):
        report([x for x in rows if x["ev"] == ev and a_ <= x["la"] < b_], f"  match level {a_:.2f}-{b_:.2f}")
    report([x for x in rows if x["ev"] == ev and x["p"] < 0.4], "  underdogs (p < 0.40)")
    report([x for x in rows if x["ev"] == ev and x["p"] > 0.6], "  favourites (p > 0.60)")
pickle.dump({"a": a, "rows": rows}, open("bp_candidates_out.pkl", "wb"))
