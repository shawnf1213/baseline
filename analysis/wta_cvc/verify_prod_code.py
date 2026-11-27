"""Production src/bp_points.Replay on the real corpus: (a) the men's package is identical with and
without the women's rows; (b) the production matchup() for this week's Buenos Aires lines."""
import json, sys, time, math
sys.path.insert(0, r"E:\baseline\backend")
from src import bp_points as BP  # noqa: E402
T = "D:/claude-tmp/claude/9cd73c0fba3c2402/e8d667b1-a1a0-4c03-a151-233c281e0f94/scratchpad/tennis"
rows = {}
for line in open("stat_corpus_1127.jsonl", encoding="utf-8"):
    x = json.loads(line); rows[x["e"]] = x
for path in (T + "/corpus_2025.json", "results_1001.json"):
    for x in json.load(open(path, encoding="utf-8")):
        if x["e"] not in rows and x.get("ts"):
            x = dict(x); x["st"] = None; rows[x["e"]] = x
seq = sorted(rows.values(), key=lambda r: (r["ts"], r["e"]))
now = 1795780000.0          # ~ the production build time on 11/27 06:30 ET
def build(tours):
    rp = BP.Replay(cal_since=now - BP.CAL_DAYS * 86400, tours=tours)
    t0 = time.time()
    for r in seq:
        if r["ts"] < now:
            rp.update(r)
    pk = rp.package(now); pk["_s"] = round(time.time() - t0, 1)
    return pk
men, both = build(("ATP",)), build(("ATP", "WTA"))
print("build seconds: men", men["_s"], "| men+women", both["_s"], "| JR keys", len(men["JR"]), "->", len(both["JR"]),
      "| json MB", round(len(json.dumps(men)) / 1e6, 2), "->", round(len(json.dumps(both)) / 1e6, 2))
atp_ids = {k.split("|")[0] for k in men["JR"]} | {k.split("|")[0] for k in men["JS"]}
same = all(both[s].get(k) == v for s in ("JR", "JS") for k, v in men[s].items())
same &= {k: v for k, v in both["POP"].items() if k.startswith("ATP|")} == men["POP"]
same &= both["CAL"] == men["CAL"] and both["CAL_SUMS"] == men["CAL_SUMS"]
same &= all(both["LV"].get(k) == v for k, v in men["LV"].items())
print("men's package identical with the women's rows replayed:", same, "| men's cells", men["CAL"])
# (b) production matchup() on this week's Buenos Aires lines
pp = json.load(open("priced_plays.json", encoding="utf-8"))
BP._state["pkg"], BP.WTA_CVC = both, True
seen = set()
for p in sorted(pp, key=lambda p: (p.get("start_ts") or 0)):
    if p.get("prop_type") != "Break Points Won" or "Buenos Aires" not in str(p.get("court")) or (p.get("start_ts") or 0) < 1795300000:
        continue
    k = (p["player_id"], p["opponent_id"], p["start_ts"])
    if k in seen: continue
    seen.add(k)
    m = BP.matchup(p["player_id"], p["opponent_id"], "Clay", "WTA", now=float(p["start_ts"]))
    print(f"  {p['player'][:26]:26} v {p['opponent'][:22]:22} line {p['line']:>4} ->",
          f"base {m['base']:.2f} (level {m['level_avg']:.2f}, cal {m['level_cal']})" if m else "chain stands (not Challenger v Challenger)")

print("\n== what differs")
for s in ("JR", "JS"):
    d = [k for k, v in men[s].items() if both[s].get(k) != v]
    print(s, "differing keys", len(d), d[:5])
print("POP ATP equal:", {k: v for k, v in both["POP"].items() if k.startswith("ATP|")} == men["POP"])
print("CAL equal:", both["CAL"] == men["CAL"], "| CAL_SUMS equal:", both["CAL_SUMS"] == men["CAL_SUMS"])
dl = [k for k, v in men["LV"].items() if both["LV"].get(k) != v]
print("LV differing", len(dl), [(k, men["LV"][k], both["LV"].get(k)) for k in dl[:5]])
ids = set(dl) | {k.split("|")[0] for s in ("JR", "JS") for k, v in men[s].items() if both[s].get(k) != v}
for x in seq:
    if str(x["h"]) in ids or str(x["a"]) in ids:
        if x["tour"] == "WTA":
            print("  WTA row with a men's id:", x["e"], x.get("day"), x.get("cat"), x.get("hn"), "v", x.get("an"), x["h"], x["a"])
            break

print("\n== P(over) with the production base (same solved win probability as the live row)")
src = open("realline_wta2.py", encoding="utf-8").read()
import numpy as np
from src.calculations import props as PR
exec(src[src.index("def elastic"):src.index("rows = []")])
for p in sorted(pp, key=lambda p: (p.get("start_ts") or 0)):
    if p.get("prop_type") != "Break Points Won" or "Buenos Aires" not in str(p.get("court")) or (p.get("start_ts") or 0) < 1795300000:
        continue
    m = BP.matchup(p["player_id"], p["opponent_id"], "Clay", "WTA", now=float(p["start_ts"]))
    if not m:
        continue
    sol = solve_p(float(p["p_over"]), float(p["final"]), float(p["line"]))
    if not sol:
        continue
    po, mm = elastic(sol[1], float(p["line"]), m["base"])
    fair = median(lambda x: elastic(sol[1], x, m["base"])[0])
    print(f"  {p['player'][:26]:26} {p['line']:>4} live {p.get('side'):5} P(over) {float(p['p_over']):.3f} fair {p['final']} -> new P(over) {po:.3f} "
          f"fair {round(fair, 1)} lean {'OVER' if po >= .5 else 'UNDER'} | {p.get('actual') if p.get('actual') is not None else p.get('status')}")
