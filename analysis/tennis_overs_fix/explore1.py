"""First look: every graded priced play of the three count props."""
from collections import Counter, defaultdict
from common import *

utf8()
rows = [r for r in pp_rows() if r["prop_type"] in COUNT_PROPS and r["status"] == "graded"]
print("graded count-prop priced plays:", len(rows))
print(Counter((r["prop_type"], r["model_version"]) for r in rows).most_common())
print()
for prop in COUNT_PROPS:
    rs = [r for r in rows if r["prop_type"] == prop]
    print("=" * 100)
    print(prop, len(rs))
    print("  odds_type", Counter(r.get("odds_type") for r in rs))
    print("  tour", Counter(r.get("tour") for r in rs), "surface", Counter(r.get("surface") for r in rs))
    print("  courts", Counter((r.get("court") or "")[:30] for r in rs).most_common(40))
    # level: mean actual vs raw vs final vs line
    for tour in ("ATP", "WTA"):
        t = [r for r in rs if r.get("tour") == tour]
        if not t:
            continue
        print(f"  {tour}: n={len(t)} mean line {mean([r['line'] for r in t]):.2f} raw {mean([r['raw'] for r in t]):.2f}"
              f" final {mean([r['final'] for r in t]):.2f} actual {mean([r['actual'] for r in t]):.2f}"
              f"  P(act>line) {mean([1.0 if r['actual'] > r['line'] else 0.0 for r in t]):.3f}"
              f"  mean p_over {mean([r.get('p_over') for r in t]):.3f}")
    # side = model lean? check consistent with final vs line
    sides = Counter()
    for r in rs:
        s = r.get("side")
        f = r.get("final")
        imp = "OVER" if (f is not None and f > r["line"]) else "UNDER"
        sides[(s, imp)] += 1
    print("  side vs (final>line):", dict(sides))
    po = [r for r in rs if r.get("p_over") is not None]
    print("  has p_over:", len(po), " p_side_raw:", sum(1 for r in rs if r.get("p_side_raw") is not None))
    for lean in ("OVER", "UNDER"):
        L = [r for r in rs if r.get("side") == lean]
        h = [hit(lean, r["line"], r["actual"]) for r in L]
        print(f"  lean {lean:5}: {fmt_rec(h)}  line {mean([r['line'] for r in L]):.2f}  raw {mean([r['raw'] for r in L]):.2f}"
              f"  final {mean([r['final'] for r in L]):.2f}  actual {mean([r['actual'] for r in L]):.2f}"
              f"  bias(final) {mean([r['final'] - r['actual'] for r in L]):+.2f}"
              f"  pside {mean([r.get('p_side_raw') for r in L]):.3f}")
    print()
    print("  by week (start date) x tour:")
    wk = defaultdict(list)
    for r in rs:
        d = ts_date(r.get("start_ts"))
        wkd = d - timedelta(days=d.weekday())
        wk[(wkd, r.get("tour"))].append(r)
    for k in sorted(wk):
        t = wk[k]
        print(f"   {k[0]} {k[1]} n={len(t):3}  line {mean([r['line'] for r in t]):.2f}  final {mean([r['final'] for r in t]):.2f}"
              f"  actual {mean([r['actual'] for r in t]):.2f}  over-rate {mean([1.0 if r['actual'] > r['line'] else 0.0 for r in t]):.2f}"
              f"  first_line {mean([r.get('first_line') for r in t if r.get('first_line') is not None]):.2f}")
    print()
