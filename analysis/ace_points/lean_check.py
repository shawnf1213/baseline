"""Aces lean rule on the holdout: projection MEAN vs line (production's rule)
against P(over) > 0.5 from each model's distribution, both models."""
import runpy, sys
import numpy as np
sys.argv = ["fit.py", "records_h180.pkl"]
g = runpy.run_path("fit.py", run_name="__fit__")
A, hold, line_a, cur, new = g["A"], g["hold"], g["line_a"], g["cur_full"], g["new_full"]
r_arr, p_nb, p_po, surf4, top10 = g["r_ace_arr"], g["p_over_nb"], g["p_over_pois"], g["surf4"], g["top10"]
m0 = hold & np.isfinite(line_a)
for lab, m in (("ALL", m0), ("indoor hard", m0 & (surf4 == "indoor hard")), ("top 10%", m0 & top10)):
    ov = A[m] > line_a[m]
    pc, pn = p_po(line_a[m], cur[m]), p_nb(line_a[m], new[m], r_arr[m])
    print(f"{lab:12} n {m.sum()} | cur mean-lean {((cur[m] > line_a[m]) == ov).mean():.3f} P-lean {((pc > .5) == ov).mean():.3f} "
          f"| new mean-lean {((new[m] > line_a[m]) == ov).mean():.3f} P-lean {((pn > .5) == ov).mean():.3f} "
          f"| OVER share new mean {(new[m] > line_a[m]).mean():.3f} P {(pn > .5).mean():.3f} actual {ov.mean():.3f}")
