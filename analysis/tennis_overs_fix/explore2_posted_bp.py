"""Posted Break Points Won picks with logged model_inputs (Sep -> Nov):
calibration of the mixture's P(side), level of base / fair line vs actual,
split by period, tour, lean, p_sel band."""
from collections import defaultdict
from datetime import date
from common import *

utf8()
P = record_picks()
rows = []
for p in P:
    if p.get("prop_type") != "Break Points Won" or p.get("result") not in ("W", "L"):
        continue
    mi = jload(p.get("model_inputs"))
    if not mi or not isinstance(mi.get("bp_p_over"), (int, float)):
        continue
    d = iso_date(p.get("generated_at"))
    act = p.get("result_value")
    if act is None:
        continue
    ps = mi.get("p_sel")
    if isinstance(ps, (int, float)) and ps > 1:
        ps /= 100.0
    rows.append(dict(d=d, lean=p["lean"], line=float(p["line"]), act=float(act), won=p["result"] == "W",
                     po=float(mi["bp_p_over"]), base=mi.get("bp_base_proj"), mix=mi.get("bp_mixture_mean"),
                     fair=mi.get("bp_fair_line"), proj=p.get("model_projection"), ps=ps,
                     tour=("WTA" if (p.get("tournament") or "").lower().find("wta") >= 0 else None),
                     ver=p.get("model_version"), t=p.get("tournament") or "", conf=p.get("confidence"),
                     player=p.get("player"), mi=mi, surface=p.get("surface")))
print("posted BP with bp_p_over:", len(rows))
# tour from c1_tour_avg_used or base level heuristics: use tournament name list
import re


def tour_of(r):
    mi = r["mi"]
    # the WTA BP population base is ~3.96; ATP 2.01 — use the line as a tie-break
    t = r["t"].lower()
    if "wta" in t or "women" in t:
        return "WTA"
    if "atp" in t or "men" in t:
        return "ATP"
    return "WTA" if r["line"] >= 3.0 else "ATP"


for r in rows:
    r["tour"] = tour_of(r)


def per(rs, label):
    if not rs:
        return
    h = [1 if r["won"] else 0 for r in rs]
    pside = [r["po"] if r["lean"] == "OVER" else 1 - r["po"] for r in rs]
    over = [1.0 if r["act"] > r["line"] else 0.0 for r in rs]
    br = mean([(r["po"] - (1.0 if r["act"] > r["line"] else 0.0)) ** 2 for r in rs])
    print(f"  {label:34} n={len(rs):3} hit {fmt_rec(h)} P(side) {mean(pside):.3f} | line {mean([r['line'] for r in rs]):.2f}"
          f" fair {mean([r['fair'] for r in rs if r['fair'] is not None]):.2f} mix {mean([r['mix'] for r in rs if r['mix'] is not None]):.2f}"
          f" base {mean([r['base'] for r in rs if r['base'] is not None]):.2f} act {mean([r['act'] for r in rs]):.2f}"
          f" | mix-act {mean([r['mix'] - r['act'] for r in rs if r['mix'] is not None]):+.2f}"
          f" | P(over) {mean([r['po'] for r in rs]):.3f} vs over-rate {mean(over):.3f} Brier {br:.3f}"
          f" | p_sel {mean([r['ps'] for r in rs if r['ps'] is not None]):.2f}")


def period(d):
    if d < date(2026, 10, 12):
        return "1 <10/12"
    if d < date(2026, 10, 18):
        return "2 10/12-10/17"
    return "3 >=10/18"


print("\nBY PERIOD x LEAN")
for per_ in ("1 <10/12", "2 10/12-10/17", "3 >=10/18"):
    for lean in ("OVER", "UNDER"):
        per([r for r in rows if period(r["d"]) == per_ and r["lean"] == lean], f"{per_} {lean}")
print("\nBY PERIOD x TOUR x LEAN")
for per_ in ("1 <10/12", "2 10/12-10/17", "3 >=10/18"):
    for tour in ("ATP", "WTA"):
        for lean in ("OVER", "UNDER"):
            per([r for r in rows if period(r["d"]) == per_ and r["lean"] == lean and r["tour"] == tour],
                f"{per_} {tour} {lean}")
print("\nBY MONTH-HALF x LEAN")
for lean in ("OVER", "UNDER"):
    g = defaultdict(list)
    for r in rows:
        g[(r["d"].month, 1 if r["d"].day <= 15 else 2)].append(r)
    for k in sorted(g):
        per([r for r in g[k] if r["lean"] == lean], f"{k} {lean}")
print("\nBY p_sel band x LEAN (all periods)")
for lean in ("OVER", "UNDER"):
    for lo, hi in ((0, .35), (.35, .5), (.5, .65), (.65, .8), (.8, 1.01)):
        per([r for r in rows if r["lean"] == lean and r["ps"] is not None and lo <= r["ps"] < hi],
            f"{lean} p_sel {lo:.2f}-{hi:.2f}")
print("\nBY p_sel band x LEAN (>=10/12)")
for lean in ("OVER", "UNDER"):
    for lo, hi in ((0, .35), (.35, .5), (.5, .65), (.65, .8), (.8, 1.01)):
        per([r for r in rows if r["lean"] == lean and r["d"] >= date(2026, 10, 12)
             and r["ps"] is not None and lo <= r["ps"] < hi], f"{lean} p_sel {lo:.2f}-{hi:.2f}")
print("\nversions:")
from collections import Counter
print(Counter((period(r["d"]), r["ver"]) for r in rows))
print("\nsurface:", Counter((period(r["d"]), r["surface"]) for r in rows))
