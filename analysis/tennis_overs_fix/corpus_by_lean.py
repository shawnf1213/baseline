"""Corpus test (corpus_mixture_test.py output) split by each model's own lean,
with P(side) band calibration — live vs the shipped WTA model ("P")."""
import os
import pickle
import sys
from datetime import datetime, timezone

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
ev = pickle.load(open(os.path.join(HERE, "corpus_mixture_out.pkl"), "rb"))["ev"]
T0 = datetime(2026, 7, 1, tzinfo=timezone.utc).timestamp()
T1 = datetime(2026, 10, 18, tzinfo=timezone.utc).timestamp()


def block(rs, k):
    po = np.array([r["m"][k][0] for r in rs])
    fa = np.array([r["m"][k][1] for r in rs])
    mm = np.array([r["m"][k][2] for r in rs])
    y = np.array([1.0 if r["B"] > r["line"] else 0.0 for r in rs])
    act = np.array([r["B"] for r in rs])
    over = po > 0.5
    out = {}
    for lean, m in (("OVER", over), ("UNDER", ~over)):
        if not m.any():
            continue
        hit = (y[m] if lean == "OVER" else 1 - y[m]).mean()
        out[lean] = (int(m.sum()), hit, (fa[m] - act[m]).mean(), np.abs(fa[m] - act[m]).mean(),
                     (mm[m] - act[m]).mean(), ((po[m] - y[m]) ** 2).mean())
    ps = np.where(over, po, 1 - po)
    hitv = np.where(over, y, 1 - y)
    bands = []
    for lo, hi in ((0.5, 0.55), (0.55, 0.6), (0.6, 0.65), (0.65, 0.7), (0.7, 1.01)):
        m = (ps >= lo) & (ps < hi)
        if m.sum() >= 20:
            bands.append(f"{lo:.2f}-{hi:.2f}: claimed {ps[m].mean():.3f} hit {hitv[m].mean():.3f} (n={m.sum()})")
    return out, bands


for label, sel in (("OUT OF SAMPLE 07-01..11-02", lambda r: r["ts"] >= T0),
                   ("live window 10-18..11-02", lambda r: r["ts"] >= T1)):
    print("=" * 120)
    print(label)
    for tour in ("ATP", "WTA"):
        rs = [r for r in ev if r["tour"] == tour and sel(r)]
        for k in ("live", "P"):
            out, bands = block(rs, k)
            for lean, (n, hit, me, mae, mme, br) in out.items():
                print(f"  {tour} {k:4} {lean:5} n={n:5} hit {100 * hit:5.1f}% | fair ME {me:+.3f} MAE {mae:.3f}"
                      f" | mean ME {mme:+.3f} | Brier {br:.4f}")
            print(f"  {tour} {k:4} bands: " + " | ".join(bands))
