"""Offline look at rows.json before the backtest: fields, versions, statuses, ties."""
import collections as C
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
d = json.load(open(os.path.join(HERE, "rows.json"), encoding="utf-8"))
rows = d["rows"]
print("fetched_at", d.get("fetched_at"), "n", len(rows))
keys = C.Counter(k for r in rows for k in r)
print("fields:", dict(keys))
print("status x version:")
sv = C.Counter((r.get("model_version"), r.get("status"), r.get("result")) for r in rows)
for k, v in sorted(sv.items(), key=lambda x: str(x[0])):
    print("  ", k, v)
print("books:", C.Counter(r.get("book") for r in rows))
print("props:", C.Counter(r.get("prop") for r in rows))
print("qualified by version:", C.Counter((r.get("model_version"), bool(r.get("qualified"))) for r in rows))
# slates per version
sl = C.defaultdict(set)
for r in rows:
    sl[r.get("model_version")].add(r.get("slate_date"))
for v, s in sorted(sl.items(), key=lambda x: str(x[0])):
    print("  ", v, sorted(s))
# slates that straddle versions
bs = C.defaultdict(C.Counter)
for r in rows:
    bs[(r.get("book"), r.get("slate_date"))][r.get("model_version")] += 1
print("book-slates with 2+ versions:")
for k, c in sorted(bs.items()):
    if len(c) > 1:
        print("  ", k, dict(c))
# confidence values & types
cf = C.Counter(type(r.get("confidence")).__name__ for r in rows)
print("confidence types", cf)
print("confidence_framework present:", sum(1 for r in rows if "confidence_framework" in r))
q = [r for r in rows if r.get("qualified")]
print("qualified n", len(q))
print("conf values (qualified):", sorted(C.Counter(r.get("confidence") for r in q).items(), key=lambda x: (x[0] is None, x[0] or 0)))
print("non-integer conf:", sum(1 for r in q if isinstance(r.get("confidence"), float) and r["confidence"] != int(r["confidence"])))
# p_side range
ps = [r.get("p_side") for r in q if isinstance(r.get("p_side"), (int, float))]
print("p_side qualified: min %.4f max %.4f n %d missing %d" % (min(ps), max(ps), len(ps), len(q) - len(ps)))
print("lines integer (qualified):", sum(1 for r in q if isinstance(r.get("line"), (int, float)) and float(r["line"]) == int(r["line"])))
print("projection_mean missing (qualified):", sum(1 for r in q if not isinstance(r.get("projection_mean"), (int, float))))
print("edge missing (qualified):", sum(1 for r in q if not isinstance(r.get("edge"), (int, float))))
print("team/opp missing (qualified):", sum(1 for r in q if not r.get("team") or not r.get("opponent")))
print("lean:", C.Counter(r.get("lean") for r in q))
# p_side vs p_over consistency
bad = 0
for r in q:
    po, psd, ln = r.get("p_over"), r.get("p_side"), r.get("lean")
    if ln == "OVER" and isinstance(po, (int, float)) and isinstance(psd, (int, float)) and abs(po - psd) > 1e-6:
        bad += 1
print("OVER rows with p_side != p_over:", bad)
# example rows
for r in q[:3]:
    print(r)
# posted key?
print("posted values:", C.Counter(str(r.get("posted")) for r in rows))
# ties at top per pool
pools = C.defaultdict(list)
for r in q:
    if r.get("status") in ("graded", "void"):
        pools[(r["model_version"], r["book"], r["slate_date"])].append(r)
tie_top = 0
for k, P in pools.items():
    cs = sorted((x.get("confidence") or 0 for x in P), reverse=True)
    if len(cs) > 1 and cs[0] == cs[1]:
        tie_top += 1
print("pools", len(pools), "pools with tied top confidence", tie_top)
sizes = sorted(len(P) for P in pools.values())
print("pool sizes:", sizes)
