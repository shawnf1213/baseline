"""Every graded WTA Break Points Won priced play: by event level, surface, model version.
Live P(over) is stored; the event's category comes from the results corpus."""
import json, collections, math
import numpy as np
T = r"D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94\scratchpad\tennis"
cat = {}
for path in (T + r"\corpus_2025.json", "results_1001.json"):
    for m in json.load(open(path, encoding="utf-8")):
        cat[int(m["e"])] = (m.get("cat"), m.get("t"), m.get("rnd"), m.get("score"), m.get("h"), m.get("a"))
pp = json.load(open("priced_plays.json", encoding="utf-8"))
rows = []
for p in pp:
    if p.get("prop_type") != "Break Points Won" or p.get("tour") != "WTA" or p.get("status") != "graded":
        continue
    if p.get("actual") is None or p.get("p_over") is None:
        continue
    c = cat.get(int(p["event_id"]))
    line, act, po = float(p["line"]), float(p["actual"]), float(p["p_over"])
    if act == line:
        continue
    rows.append(dict(ver=p.get("model_version"), cat=(c[0] if c else "?"), surf=p.get("surface"), court=p.get("court"),
                     rnd=(c[2] if c else None), line=line, act=act, po=po, fin=float(p["final"]), y=act > line,
                     conf=p.get("posted_conf"), side=p.get("side"), pcal=p.get("p_side_cal"), ts=p.get("start_ts")))
print("graded WTA BP priced plays (no pushes):", len(rows))
def score(sel, label):
    if not sel: return
    y = np.array([r["y"] for r in sel]); po = np.array([r["po"] for r in sel])
    act = np.array([r["act"] for r in sel]); line = np.array([r["line"] for r in sel]); fin = np.array([r["fin"] for r in sel])
    hit = ((po >= .5) == y).mean()
    conf = [r["conf"] for r in sel if r["conf"] is not None]
    print(f"{label:44} n={len(sel):3} over-rate {y.mean():.3f}  P(over) {po.mean():.3f}  hit {hit:.3f}  Brier {np.mean((po-y)**2):.4f}"
          f"  actual {act.mean():.2f} line {line.mean():.2f} median-proj {fin.mean():.2f}  conf {np.mean(conf) if conf else float('nan'):.1f}")
for ver in sorted({r["ver"] for r in rows}):
    sel = [r for r in rows if r["ver"] == ver]
    score(sel, f"{ver}")
    for c in sorted({r["cat"] for r in sel}, key=str):
        score([r for r in sel if r["cat"] == c], f"   {c}")
        for s in sorted({r["surf"] for r in sel if r["cat"] == c}, key=str):
            score([r for r in sel if r["cat"] == c and r["surf"] == s], f"      {c} {s}")
print()
print("== WTA 125 events, by event (all versions listed separately)")
ev = collections.defaultdict(list)
for r in rows:
    if r["cat"] == "WTA 125":
        ev[(r["court"], r["surf"], r["ver"])].append(r)
for k in sorted(ev, key=lambda k: min(r["ts"] for r in ev[k])):
    score(ev[k], f"{k[0][:22]} {k[1]} {k[2][5:]}")
