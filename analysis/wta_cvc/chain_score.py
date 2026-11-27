"""2026 walk-forward scoring by cell: the live chain (replayed) v the opponent-adjusted
rate, raw and with the rolling Challenger-v-Challenger calibration (60 days, K 200),
optionally with an in-event conditions factor (the event's earlier days, shrunk).
Same Elo win probability, same trailing-10 line, same outcome for every variant."""
import bisect
import collections
import math
import pickle
import sys

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402


def elastic(p, line, base):
    """the live WTA elastic mixture (props.bp_scenario_mixture, bp-elastic-1)."""
    p = max(0.02, min(0.98, p))
    p3w, p3l = PR._scenario_p3(p, PR._PTGW_SCEN_FIT["WTA"], tour="WTA")
    pr = {"S1": p * (1 - p3w), "S2": p * p3w, "S3": (1 - p) * p3l, "S4": (1 - p) * (1 - p3l)}
    scale = max(PR._BP_SCALE_LO, min(PR._BP_SCALE_HI, base / PR._BP_BASE_POP["WTA"]))
    z = max(-PR._BP_ELASTIC_Z, min(PR._BP_ELASTIC_Z, math.log(p / (1 - p))))
    po = mm = 0.0
    for s in ("S1", "S2", "S3", "S4"):
        A, G, H, PHI = PR._BP_ELASTIC["WTA"][s]
        mu = A * scale ** G * math.exp(H * z)
        if line is not None:
            po += pr[s] * PR._count_sf(line, mu, math.sqrt(PHI * mu))
        mm += pr[s] * mu
    return po, mm

rows = pickle.load(open("eval_rows.pkl", "rb"))
D_DAYS, KCAL, BANDS = 60.0, 200.0, (0.75, 1.25, 1.75)
K_EV = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0      # pseudo-breaks for the event factor


def calcell(x):
    if x["cell"] == "cvc":
        return "cvc"
    known = [v for v in (x["lr"], x["ls"]) if v is not None]
    return bisect.bisect(BANDS, sum(known) / len(known) if known else (2.0 if x["cat"] == "WTA" else 1.0))


# rolling calibration sums of the opponent-adjusted rate (breaks / rate x return games), by cell and day
daily = collections.defaultdict(lambda: collections.defaultdict(lambda: [0.0, 0.0]))
for x in rows:
    x["cc"] = calcell(x)
    c = daily[x["cc"]][x["d"]]
    c[0] += x["B"]
    c[1] += x["rate"] * x["RG"]
cum = {}
for cell, dd in daily.items():
    ds = sorted(dd)
    cum[cell] = (ds, np.cumsum([dd[d][0] for d in ds]), np.cumsum([dd[d][1] for d in ds]))


def cal_at(cell, day):
    ds, cb, cp = cum[cell]
    hi = bisect.bisect_left(ds, day) - 1
    lo = bisect.bisect_left(ds, day - D_DAYS) - 1
    if hi < 0:
        return 1.0
    b, p = cb[hi], cp[hi]
    if lo >= 0:
        b, p = b - cb[lo], p - cp[lo]
    return (b + KCAL) / (p + KCAL)


# in-event factor: the same event's EARLIER days (same tournament name, within 8 days), breaks / calibrated prediction
ev_days = collections.defaultdict(lambda: collections.defaultdict(lambda: [0.0, 0.0]))
for x in rows:
    x["ck"] = cal_at(x["cc"], x["d"])
for x in rows:
    ev_days[(x["t"], x["surf"])][x["d"]][0] += x["B"]
    ev_days[(x["t"], x["surf"])][x["d"]][1] += x["rate"] * x["ck"] * x["RG"]


def ev_at(x):
    dd = ev_days[(x["t"], x["surf"])]
    b = p = 0.0
    for d, (bb, pp) in dd.items():
        if x["d"] - 8 <= d < x["d"]:
            b += bb
            p += pp
    return (b + K_EV) / (p + K_EV)


test = [x for x in rows if x["day"] >= "2026-01-01" and x["line"] is not None]
V = ("live chain", "opp-adj", "opp-adj+cal", "opp-adj+cal+event")
for x in test:
    ck = x["ck"]
    ev = ev_at(x)
    bases = (x["base"], x["jbase"], x["jbase"] * ck, x["jbase"] * ck * ev)
    x["po"], x["mm"] = [], []
    for b in bases:
        po, mm = elastic(x["p"], x["line"], b)
        x["po"].append(po)
        x["mm"].append(mm)
    x["ev"] = ev


def score(sel, label):
    sel = [x for x in sel if x["B"] != x["line"]]
    if not sel:
        return
    y = np.array([x["B"] > x["line"] for x in sel], float)
    act = np.array([x["B"] for x in sel])
    print(f"{label} n={len(sel)} over-rate {y.mean():.3f} actual {act.mean():.2f}")
    for k, nm in enumerate(V):
        po = np.clip(np.array([x["po"][k] for x in sel]), 1e-4, 1 - 1e-4)
        mm = np.array([x["mm"][k] for x in sel])
        slope = np.polyfit(mm, act, 1)[0]
        print(f"   {nm:18} P(over) {po.mean():.3f} hit {((po >= .5) == y).mean():.3f} Brier {np.mean((po - y) ** 2):.4f} "
              f"| mean {mm.mean():.2f} bias {np.mean(mm - act):+.3f} MAE {np.mean(np.abs(mm - act)):.3f} "
              f"corr {np.corrcoef(mm, act)[0, 1]:.3f} slope {slope:.2f}")


print(f"K_EV {K_EV}")
for cell in ("cvc", "mix", "tvt"):
    score([x for x in test if x["cell"] == cell], f"== {cell} 2026")
score([x for x in test if x["cell"] == "cvc" and x["cat"] == "WTA 125"], "== cvc at WTA 125 events 2026")
score([x for x in test if x["cell"] == "cvc" and x["cat"] == "WTA"], "== cvc at tour events (qualifying) 2026")
score([x for x in test if x["cell"] == "cvc" and x["day"] >= "2026-09-01"], "== cvc Sep-Nov 2026 (end of year)")
score([x for x in test if x["cat"] == "WTA 125"], "== every match at WTA 125 events 2026")
