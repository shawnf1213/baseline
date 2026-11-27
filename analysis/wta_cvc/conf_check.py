import json, collections
import numpy as np
T = r"D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94\scratchpad\tennis"
cat = {}
for path in (T + r"\corpus_2025.json", "results_1001.json"):
    for m in json.load(open(path, encoding="utf-8")):
        cat[int(m["e"])] = m.get("cat")
pp = json.load(open("priced_plays.json", encoding="utf-8"))
rows = []
for p in pp:
    if p.get("prop_type") != "Break Points Won" or p.get("tour") != "WTA" or p.get("status") != "graded" or p.get("posted_conf") is None:
        continue
    act, line = float(p["actual"]), float(p["line"])
    if act == line or p.get("side") not in ("OVER", "UNDER"): continue
    win = (act > line) == (p["side"] == "OVER")
    ps = float(p["p_over"]) if p["side"] == "OVER" else 1 - float(p["p_over"])
    rows.append(dict(ver=p["model_version"], cat=cat.get(int(p["event_id"])), conf=float(p["posted_conf"]), ps=ps, cal=p.get("p_side_cal"), win=win))
for ver in sorted({r["ver"] for r in rows}):
    for c in ("WTA 125", "WTA"):
        sel = [r for r in rows if r["ver"] == ver and r["cat"] == c]
        if len(sel) < 5: continue
        cal = [r["cal"] for r in sel if r["cal"] is not None]
        print(f"{ver} {c:8} n={len(sel):3}  shown conf {np.mean([r['conf'] for r in sel]):.1f}  model P(side) {100*np.mean([r['ps'] for r in sel]):.1f}"
              f"  calibrated shadow {100*np.mean(cal) if cal else float('nan'):.1f}  won {100*np.mean([r['win'] for r in sel]):.1f}%")
