"""v3's residual table (fitted on the v2 replay with KNOWN actives) against the
ratio actual / mu of v3 as production runs it (this replay), band by band: the
median (it sets the fair line, hence the lean) and the spread (10th-90th), which
sets how far a probability moves from 50%."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _env  # noqa: E402,F401
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from nfl._ratios2 import RESID_TABLE  # noqa: E402
from nfl.model2 import VOLUME_FLOOR  # noqa: E402

df = pd.concat([pd.read_csv(os.path.join(_env.OUT, f"h3_{s}.csv")) for s in (2023, 2024, 2025, 2026)],
               ignore_index=True)
for prop, bands in RESID_TABLE.items():
    d = df[(df["prop"] == prop) & (df["vol"] >= VOLUME_FLOOR[prop][1]) & (df["mu"] > 0)]
    print(f"\n{prop} (rows at/above the volume floor: {len(d)})")
    for b in bands:
        lo, hi = b["lo"], b["hi"]
        if b is bands[0]:
            x = d[d["vol"] < hi]
        elif b is bands[-1]:
            x = d[d["vol"] >= lo]
        else:
            x = d[(d["vol"] >= lo) & (d["vol"] < hi)]
        if not len(x):
            continue
        rat = (x["actual"] / x["mu"]).values
        for s in (None, 2026):
            xs = rat if s is None else (x[x["season"] == s]["actual"] / x[x["season"] == s]["mu"]).values
            if len(xs) < 20:
                continue
            q10, q50, q90 = np.percentile(xs, [10, 50, 90])
            print(f"  band {lo}-{hi} {'all ' if s is None else str(s)} n {len(xs):5d} | median {q50:.3f} "
                  f"(table {b['q'][49]:.3f}) | q10 {q10:.3f} (table {b['q'][9]:.3f}) | q90 {q90:.3f} "
                  f"(table {b['q'][89]:.3f}) | mean {xs.mean():.3f}")
