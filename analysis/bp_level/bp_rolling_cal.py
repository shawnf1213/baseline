"""Test 6 (11/24) — a ROLLING LEVEL CALIBRATION for ATP Break Points Won: the
live rate x (breaks / predicted breaks over the trailing D days, among
completed matches of the same LEVEL BAND — the mean of the two players'
365-day levels), shrunk with K pseudo-breaks. The ace model already runs a
daily calibration of this kind (FREEZE_LOG 49/52). Walk-forward: a record's
factor uses only matches finished on earlier days.

  C0  live
  C4  live rate x rolling band calibration, the live (table) mixture
  C5  C4 + the level-separated mixture (Test 3's C2)
2026 ATP best-of-three records, calibrated win probability, trailing-10 lines."""
import bisect
import collections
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
A_LVL = pickle.load(open("bp_candidates_out.pkl", "rb"))["a"]
SPLIT = 1767225600
D_DAYS = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
K = float(sys.argv[2]) if len(sys.argv) > 2 else 200.0
BANDS = (0.75, 1.25, 1.75)


def lvl(c, ev):
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else float(ev)


def band(la):
    return bisect.bisect(BANDS, la)


# every ATP best-of-three record (all years) feeds the rolling sums, by day
daily = collections.defaultdict(lambda: collections.defaultdict(lambda: [0.0, 0.0]))
for i, r in enumerate(recs):
    if r["tour"] != "ATP" or r["bo5"] or not np.isfinite(PRED[i]):
        continue
    la = 0.5 * (lvl(r["lv_r"], r["lv_ev"]) + lvl(r["lv_s"], r["lv_ev"]))
    d = int(r["ts"] // 86400)
    cell = daily[band(la)][d]
    cell[0] += r["B"]
    cell[1] += PRED[i] * r["RG"]
days_sorted = {b: sorted(v) for b, v in daily.items()}
cum = {}
for b, ds in days_sorted.items():
    cb, cp, acc = 0.0, 0.0, []
    for d in ds:
        cb += daily[b][d][0]
        cp += daily[b][d][1]
        acc.append((cb, cp))
    cum[b] = acc


def cal(b, day):
    ds = days_sorted.get(b) or []
    hi = bisect.bisect_left(ds, day) - 1                  # strictly earlier days
    lo = bisect.bisect_left(ds, day - D_DAYS) - 1
    if hi < 0:
        return 1.0
    cb, cp = cum[b][hi]
    if lo >= 0:
        cb -= cum[b][lo][0]
        cp -= cum[b][lo][1]
    return (cb + K) / (cp + K)


def mix_c2(p, line, base, la):
    ls = math.exp(A_LVL * (2.0 - la))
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


rows = []
for i, r in enumerate(recs):
    if r["tour"] != "ATP" or r["ts"] < SPLIT or r["bo5"] or not np.isfinite(PSEL[i]) or not np.isfinite(PRED[i]):
        continue
    la = 0.5 * (lvl(r["lv_r"], r["lv_ev"]) + lvl(r["lv_s"], r["lv_ev"]))
    c = cal(band(la), int(r["ts"] // 86400))
    base = PR._BP_BASE_POP["ATP"] * PRED[i] / r["mu_tourlvl"]
    p, line = float(PSEL[i]), (r["line"] if r["line"] is not None else 2.5)
    m0 = PR.bp_scenario_mixture(p, line, base, "ATP")
    m4 = PR.bp_scenario_mixture(p, line, base * c, "ATP")
    po5, mm5 = mix_c2(p, line, base * c, la)
    rows.append(dict(month=r["day"][:7], ev=r["lv_ev"], B=r["B"], line=r["line"], p=p, c=c,
                     po=(m0["p_over"], m4["p_over"], po5), mm=(m0["mixture_mean"], m4["mixture_mean"], mm5)))
NAMES = ("C0 live", "C4 rolling cal", "C5 cal+level-sep")
print(f"rolling window {D_DAYS:.0f} days, K {K:.0f};  2026 ATP BO3 records {len(rows)}")


def score(sel, label):
    if len(sel) < 60:
        return
    act = np.mean([x["B"] for x in sel])
    ln = [x for x in sel if x["line"] is not None and x["B"] != x["line"]]
    y = np.array([x["B"] > x["line"] for x in ln])
    out = [f"{label:26} n={len(sel):5} act {act:.2f} cal {np.mean([x['c'] for x in sel]):.3f}"]
    for k, nm in enumerate(NAMES):
        mm = np.mean([x["mm"][k] for x in sel])
        po = np.clip(np.array([x["po"][k] for x in ln]), 1e-4, 1 - 1e-4)
        out.append(f"{nm}: mix {mm:.2f} hit {((po >= .5) == y).mean():.3f} Brier {np.mean((po - y) ** 2):.4f} "
                   f"LL {-np.mean(y * np.log(po) + (1 - y) * np.log(1 - po)):.4f}")
    print(" | ".join(out))


score(rows, "ALL 2026")
for evn, ev in (("Challenger events", 1), ("tour events", 2)):
    sel = [x for x in rows if x["ev"] == ev]
    print(f"\n-- {evn}")
    score(sel, "all")
    score([x for x in sel if x["p"] < 0.4], "underdogs p<0.40")
    score([x for x in sel if 0.4 <= x["p"] <= 0.6], "close")
    score([x for x in sel if x["p"] > 0.6], "favourites p>0.60")
    for mth in sorted({x["month"] for x in sel}):
        score([x for x in sel if x["month"] == mth], f"  {mth}")
