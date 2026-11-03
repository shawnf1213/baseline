"""Where is the BP mixture's P(over) wrong? Bins by P(over), p_sel, level, line."""
from bpdata import *

utf8()
rows = build()


def tab(rs, keyf, bins, label):
    print(f"\n-- {label}")
    for lo, hi in bins:
        g = [r for r in rs if lo <= keyf(r) < hi]
        if not g:
            continue
        y = [1.0 if r["act"] > r["line"] else 0.0 for r in g]
        mm = [P.bp_scenario_mixture(r["ps"], r["line"], r["base"], r["tour"], r["fmt"])["mixture_mean"] for r in g]
        print(f"   [{lo:5.2f},{hi:5.2f}) n={len(g):3}  P(over) {mean([r['po'] for r in g]):.3f} vs over-rate {mean(y):.3f}"
              f" | mix mean {mean(mm):.2f} vs actual {mean([r['act'] for r in g]):.2f} (line {mean([r['line'] for r in g]):.2f})"
              f" | p_sel {mean([r['ps'] for r in g]):.2f} level {mean([r['base'] / pop(r['tour'], r['fmt']) for r in g]):.2f}")


for src in ("pp", "posted"):
    rs = [r for r in rows if r["src"] == src]
    print("=" * 110)
    print(src, len(rs))
    tab(rs, lambda r: r["po"], ((0, .3), (.3, .4), (.4, .5), (.5, .6), (.6, .7), (.7, 1.01)), "by live P(over)")
    tab(rs, lambda r: r["ps"], ((0, .3), (.3, .45), (.45, .55), (.55, .7), (.7, 1.01)), "by p_sel")
    tab(rs, lambda r: r["base"] / pop(r["tour"], r["fmt"]), ((0, .8), (.8, .9), (.9, 1.0), (1.0, 1.1), (1.1, 1.25), (1.25, 9)), "by level (base/pop)")
    for t in ("ATP", "WTA"):
        tab([r for r in rs if r["tour"] == t], lambda r: r["line"], ((0, 1.6), (1.6, 2.6), (2.6, 3.6), (3.6, 4.6), (4.6, 5.6), (5.6, 99)), f"{t} by line")
