"""Verify (11/24) that production's src/bp_points (FREEZE_LOG 116: levels from
every result, the Challenger-v-Challenger cell) reproduces the study: feed its
Replay every ATP result (statistics where cached) through 11/24 and compare its
calibration sums per cell with the study's for the same 60 days; then today's
two posted plays through the production read."""
import bisect
import collections
import json
import math
import pickle
import sys

sys.path.insert(0, r"E:\baseline\backend")
from src import bp_points as BP  # noqa: E402
from src.calculations import props as PR  # noqa: E402

stats_rows = {}
for line in open("stat_corpus_1124.jsonl", encoding="utf-8"):
    r = json.loads(line)
    if r.get("tour") == "ATP":
        stats_rows[r["e"]] = r
rows = dict(stats_rows)
for m in json.load(open("corpus_2025.json", encoding="utf-8")):
    if m.get("tour") == "ATP" and m["e"] not in rows:
        rows[m["e"]] = dict(m, st=None)
rows = sorted(rows.values(), key=lambda r: (r["ts"], r["e"]))
end = rows[-1]["ts"] + 3600
since = end - BP.CAL_DAYS * 86400
rp = BP.Replay(cal_since=since)
for r in rows:
    rp.update(r)
pk = rp.package(end)
print(f"production replay: {len(rows)} ATP results ({sum(1 for r in rows if r.get('st'))} with statistics); "
      f"levels {len(pk['LV'])}")
print("production CAL_SUMS:", dict(sorted(pk["CAL_SUMS"].items())))

# the study's sums, same definitions (levels: completed ATP results; cells; the rate's pre-match read)
LV = BP.LV
hist = collections.defaultdict(list)
for r in rows:
    if r.get("sc") == 100 and r.get("w") in (1, 2) and LV.get(r.get("cat") or "ATP") is not None:
        lv = LV.get(r.get("cat") or "ATP", 2)
        for pid in (r["h"], r["a"]):
            hist[pid].append((float(r["ts"]), lv))


def rlevel(pid, ts):
    v = hist.get(pid) or []
    lo, hi = bisect.bisect_left(v, (ts - 365 * 86400, -1)), bisect.bisect_left(v, (ts, -1))
    xs = [x for _, x in v[lo:hi]]
    return (sum(xs) / len(xs)) if len(xs) >= 5 else None


recs = pickle.load(open("records_h365_1124.pkl", "rb"))
W, K1, K2, K3 = BP.W, BP.K1, BP.K2, BP.K3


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
    if r["tour"] != "ATP" or r["bo5"] or r["ts"] < since:
        continue
    fr, nr = factor(r, "jr")
    fs, ns = factor(r, "js")
    if nr <= 0 or ns <= 0:
        continue
    k = r["io"] if r.get("io") in r["mu"] else (r["surf"] if r.get("surf") in r["mu"] else "All")
    rt = math.exp(W[0] + W[1] * math.log(max(fr, .05)) + W[2] * math.log(max(fs, .05)) + W[3] * math.log(r["mu"][k]))
    a, b = rlevel(r["ret"], r["ts"]), rlevel(r["srv"], r["ts"])
    known = [x for x in (a, b) if x is not None]
    if a is not None and b is not None and a < 1.5 and b < 1.5:
        cell = "cvc"
    else:
        cell = str(bisect.bisect(BP.CAL_BANDS, (sum(known) / len(known)) if known else float(r["lv_ev"])))
    s = sums[cell]
    s[0] += r["B"]
    s[1] += rt * r["RG"]
    s[2] += 1
print("study CAL_SUMS:     ", {c: [round(v[0], 2), round(v[1], 2), v[2]] for c, v in sorted(sums.items())})
print("production CAL:", dict(sorted(pk["CAL"].items())))

BP._state["pkg"] = pk
for nm, rid, sid, p, line in (("Schoolkate v Ellis", "275471", "119140", 0.7525, 2.5),
                              ("Dellavedova v Moriya", "192246", "32466", 0.684, 3.5)):
    m = BP.matchup(rid, sid, "Hard", "ATP", now=end)
    live = PR.bp_scenario_mixture(p, line, m["base"] / m["level_cal"], "ATP")
    new = PR.bp_scenario_mixture(p, line, m["base"], "ATP", level=m["level_avg"])
    print(f"{nm}: cell {m['level_band']} (C-v-C {m['challenger_v_challenger']}, level {m['level_avg']:.3f}) "
          f"x{m['level_cal']:.4f} | old P(over {line}) {live['p_over']:.3f} -> {new['p_over']:.3f}")
