"""Test 2 (11/24) — after the production mixture conditions on the
level-calibrated win probability, is there still a level-gap bias in Break
Points Won? 2026 ATP+WTA returner records of the walk-forward replay; the live
rate (fit_out PRED['joint']), the production mapping (base = base_pop x rate /
tour-level rate, default loss weight) and the calibrated win probability
(fit_out psel). Mixture mean vs actual breaks, and P(over) at the trailing-10
line, by the returner-minus-server level gap and by event level."""
import pickle
import sys

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402

HERE = r"E:\baseline\analysis\bp_points"
recs = pickle.load(open(HERE + r"\records_h365.pkl", "rb"))
fo = pickle.load(open(HERE + r"\fit_out.pkl", "rb"))
PRED, PSEL = fo["PRED"]["joint"], fo["psel"]
SPLIT = 1767225600


def lvl(c, ev):
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else float(ev)


rows = []
for i, r in enumerate(recs):
    if r["ts"] < SPLIT or not np.isfinite(PSEL[i]) or not np.isfinite(PRED[i]):
        continue
    fmt = "best_of_5" if r["bo5"] else "best_of_3"
    base_pop = PR._BP_BASE_POP_BO5 if r["bo5"] else PR._BP_BASE_POP[r["tour"]]
    base = base_pop * PRED[i] / r["mu_tourlvl"]
    line = r["line"] if r["line"] is not None else 2.5
    mx = PR.bp_scenario_mixture(float(PSEL[i]), line, base, r["tour"], fmt)
    rows.append(dict(tour=r["tour"], ev=r["lv_ev"], dl=lvl(r["lv_r"], r["lv_ev"]) - lvl(r["lv_s"], r["lv_ev"]),
                     B=r["B"], mix=mx["mixture_mean"], base=base, p=float(PSEL[i]),
                     line=r["line"], po=mx["p_over"] if r["line"] is not None else None))
print("2026 records scored:", len(rows))
for tour in ("ATP", "WTA"):
    for evn, ev in (("Challenger/125 events", 1), ("tour events", 2)):
        print(f"\n== {tour} {evn}")
        for a, b in ((-9, -0.6), (-0.6, -0.25), (-0.25, 0.25), (0.25, 0.6), (0.6, 9)):
            s = [x for x in rows if x["tour"] == tour and x["ev"] == ev and a <= x["dl"] < b]
            if len(s) < 40:
                continue
            act = np.mean([x["B"] for x in s])
            mix = np.mean([x["mix"] for x in s])
            base = np.mean([x["base"] for x in s])
            pw = np.mean([x["p"] for x in s])
            ln = [x for x in s if x["line"] is not None and x["B"] != x["line"]]
            y = np.array([x["B"] > x["line"] for x in ln])
            po = np.array([x["po"] for x in ln])
            print(f"  dL {a:+.2f}..{b:+.2f}: n={len(s):5}  win p {pw:.2f}  actual {act:.2f}  "
                  f"mixture {mix:.2f} (act/mix {act / mix:.3f})  base {base:.2f}  | at trailing-10 lines "
                  f"n={len(ln)} P(over) {po.mean():.3f} vs over-rate {y.mean():.3f}  hit {((po >= .5) == y).mean():.3f}  "
                  f"Brier {np.mean((po - y) ** 2):.4f}")
