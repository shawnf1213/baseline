"""Leads 4 and 5: did the lines move against our projections, and do the
OVER picks sit on thin / fallback inputs?"""
from collections import defaultdict
from datetime import date
from common import *

utf8()
P = record_picks()


def period(d):
    return "a <10/12" if d < date(2026, 10, 12) else ("b 10/12-17" if d < date(2026, 10, 18) else "c >=10/18")


print("LEAD 4 — posted count-prop picks: line vs projection vs actual by period x lean")
g = defaultdict(list)
for p in P:
    if p.get("prop_type") not in COUNT_PROPS or p.get("result") not in ("W", "L"):
        continue
    d = iso_date(p.get("generated_at"))
    if not d or d < date(2026, 8, 1):
        continue
    g[(p["prop_type"], period(d), p["lean"])].append(p)
for k in sorted(g):
    rs = g[k]
    ln = [float(r["line"]) for r in rs]
    pr = [r.get("model_projection") for r in rs if isinstance(r.get("model_projection"), (int, float))]
    ac = [r.get("result_value") for r in rs if isinstance(r.get("result_value"), (int, float))]
    orig = [float(r["original_line"]) for r in rs if isinstance(r.get("original_line"), (int, float))]
    w = sum(1 for r in rs if r["result"] == "W")
    print(f"  {k[0]:17} {k[1]:11} {k[2]:5} n={len(rs):3} W-L {w}-{len(rs) - w}  line {mean(ln):.2f} (orig {mean(orig):.2f})"
          f"  proj {mean(pr):.2f}  actual {mean(ac):.2f}  proj-line {mean(pr) - mean(ln):+.2f}  actual-line {mean(ac) - mean(ln):+.2f}")

print("\nLEAD 4 — selection-free priced plays: first line vs last line")
for prop in COUNT_PROPS:
    rs = [r for r in pp_rows() if r["prop_type"] == prop and r["status"] == "graded" and r.get("first_line") is not None]
    up = sum(1 for r in rs if r["line"] > r["first_line"])
    dn = sum(1 for r in rs if r["line"] < r["first_line"])
    print(f"  {prop:17} n={len(rs):3} moved up {up}, down {dn}, unchanged {len(rs) - up - dn};"
          f" mean last-first {mean([r['line'] - r['first_line'] for r in rs]):+.3f}")

print("\nLEAD 5 — Break Points Won posted picks: thin or fallback inputs")
rows = []
for p in P:
    if p.get("prop_type") != "Break Points Won" or p.get("result") not in ("W", "L"):
        continue
    mi = jload(p.get("model_inputs"))
    if not mi:
        continue
    d = iso_date(p.get("generated_at"))
    rows.append(dict(d=d, lean=p["lean"], won=p["result"] == "W", mi=mi))
flags = {
    "C1 = tour average": lambda mi: bool(mi.get("c1_tour_avg_used")),
    "opp surface sample < 10": lambda mi: isinstance(mi.get("c1_opp_surf_sample"), (int, float)) and mi["c1_opp_surf_sample"] < 10,
    "player_n < 10": lambda mi: isinstance(mi.get("player_n"), (int, float)) and mi["player_n"] < 10,
    "opp_n < 10": lambda mi: isinstance(mi.get("opp_n"), (int, float)) and mi["opp_n"] < 10,
    "player/opp fallback": lambda mi: bool(mi.get("player_fallback")) or bool(mi.get("opp_fallback")),
    "C7 momentum at cap": lambda mi: bool(mi.get("c7_momentum_capped")),
    "not market-anchored": lambda mi: mi.get("anchored") is False,
}
for per_ in ("a <10/12", "b 10/12-17", "c >=10/18"):
    for lean in ("OVER", "UNDER"):
        rs = [r for r in rows if period(r["d"]) == per_ and r["lean"] == lean]
        if not rs:
            continue
        parts = []
        for name, f in flags.items():
            sub = [r for r in rs if f(r["mi"])]
            w = sum(1 for r in sub if r["won"])
            parts.append(f"{name}: {len(sub)} ({w}-{len(sub) - w})")
        print(f"  {per_:11} {lean:5} n={len(rs):3} | " + " | ".join(parts))
