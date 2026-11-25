"""Verify (11/24) that production's src/bp_points (FREEZE_LOG 114 build) reproduces
the backtest: run its Replay over the local stat corpus through 11/24, then
compare (1) its level-calibration factors with the analysis's rolling factor
for the same 60 days, (2) today's matchups (uncalibrated rate vs the live
production probe; the calibrated level and the mixture vs today_examples.py)."""
import bisect
import collections
import json
import math
import pickle
import sys
import time

sys.path.insert(0, r"E:\baseline\backend")
from src import bp_points as BP  # noqa: E402
from src.calculations import props as PR  # noqa: E402

rows = []
for line in open("stat_corpus_1124.jsonl", encoding="utf-8"):
    r = json.loads(line)
    if r.get("tour") == "ATP" and r.get("st"):
        rows.append(r)
rows.sort(key=lambda r: (r["ts"], r["e"]))
end = rows[-1]["ts"] + 3600
t0 = time.time()
rp = BP.Replay(cal_since=end - BP.CAL_DAYS * 86400)
for r in rows:
    rp.update(r)
pk = rp.package(end)
print(f"production replay: {len(rows)} ATP rows in {time.time() - t0:.0f}s; levels {len(pk['LV'])}")
print("production CAL:", pk["CAL"], "sums:", pk["CAL_SUMS"])

# the analysis's factor for the same window, from the scratch replay records
recs = pickle.load(open("records_h365_1124.pkl", "rb"))
W, K1, K2, K3 = BP.W, BP.K1, BP.K2, BP.K3


def lvl(c, ev):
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


sums = collections.defaultdict(lambda: [0.0, 0.0, 0])
for r in recs:
    if r["tour"] != "ATP" or r["bo5"] or r["ts"] < end - BP.CAL_DAYS * 86400:
        continue
    fr, nr = factor(r, "jr")
    fs, ns = factor(r, "js")
    if nr <= 0 or ns <= 0:
        continue
    k = r["io"] if r.get("io") in r["mu"] else (r["surf"] if r.get("surf") in r["mu"] else "All")
    rt = math.exp(W[0] + W[1] * math.log(max(fr, .05)) + W[2] * math.log(max(fs, .05)) + W[3] * math.log(r["mu"][k]))
    b = bisect.bisect(BP.CAL_BANDS, 0.5 * (lvl(r["lv_r"], r["lv_ev"]) + lvl(r["lv_s"], r["lv_ev"])))
    s = sums[b]
    s[0] += r["B"]
    s[1] += rt * r["RG"]
    s[2] += 1
print("analysis CAL:  ", {str(b): round((v[0] + BP.CAL_K) / (v[1] + BP.CAL_K), 5) for b, v in sorted(sums.items())},
      "sums:", {str(b): [round(v[0], 2), round(v[1], 2), v[2]] for b, v in sorted(sums.items())})

# today's matchups through the production read
BP._state["pkg"] = pk
for nm, rid, sid, p, line in (("Schoolkate v Ellis", "275471", "119140", 0.7525, 2.5),
                              ("Dellavedova v Moriya", "192246", "32466", 0.684, 3.5)):
    m = BP.matchup(rid, sid, "Hard", "ATP", now=end)
    live = PR.bp_scenario_mixture(p, line, m["base"] / m["level_cal"], "ATP")
    new = PR.bp_scenario_mixture(p, line, m["base"], "ATP", level=m["level_avg"])
    print(f"\n{nm}: returner {m['returner_factor']:.4f} server {m['server_factor']:.4f} "
          f"rate {m['rate_uncalibrated']:.4f} -> x{m['level_cal']:.4f} (band {m['level_band']}, level {m['level_avg']:.3f})")
    print(f"   old construction  base {m['base'] / m['level_cal']:.3f}  mean {live['mixture_mean']:.3f}  "
          f"P(over {line}) {live['p_over']:.3f}")
    print(f"   FREEZE_LOG 114    base {m['base']:.3f}  mean {new['mixture_mean']:.3f}  P(over {line}) {new['p_over']:.3f}"
          f"  level part {new['level_part']}  fair {PR.bp_fair_line(p, m['base'], 'ATP', level=m['level_avg']):.2f}")
