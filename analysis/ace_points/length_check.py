"""Operator 2026-10-22: "the amount of service games a player will have per set
also depends on how many times they will break their opponent / low breaks in a
set is more service games for both players means more chances for aces".
How far off is the shipped length (expected service points, fit.py LEN:
scenario games from the win probability x the server's points per game, the
server's serve and the returner's return — NOT the returner's own hold) by the
OPPONENT's serving strength and the server's? 2026 holdout."""
import os, pickle
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
recs = pickle.load(open(os.path.join(HERE, "records_h180.pkl"), "rb"))
SH = pickle.load(open(os.path.join(HERE, "shipped_arrays.pkl"), "rb"))
SP, SG, E_SP, hold, wta, A = SH["SP"], SH["SG"], SH["E_SP"], SH["hold"], SH["wta"], SH["A"]
g_srv = np.array([r["g_srv"] for r in recs]); g_opp = np.array([r["g_opp_srv"] for r in recs])
spw0 = np.where(wta > 0, 0.56, 0.62)
spw_s = (g_srv[:, 2] + 300 * spw0) / (g_srv[:, 0] + 300)          # the server's serve points won
spw_r = (g_opp[:, 2] + 300 * spw0) / (g_opp[:, 0] + 300)          # the OPPONENT's own serve points won
ok = hold & (SP > 0) & (SG > 0) & np.isfinite(E_SP)
res = np.log(SP / E_SP)
for t, w in (("ATP", 0), ("WTA", 1)):
    m = ok & (wta == w)
    qs = np.quantile(spw_r[m], [0.2, 0.4, 0.6, 0.8]); qv = np.quantile(spw_s[m], [0.2, 0.4, 0.6, 0.8])
    print(f"\n{t}: actual / projected service points, by the OPPONENT's own serve strength (quintile) x the server's")
    print("  opponent \ server  | " + " | ".join(f"S{j + 1}" for j in range(5)) + " | all (SG actual/proj)")
    for i in range(5):
        lo = -9 if i == 0 else qs[i - 1]; hi = 9 if i == 4 else qs[i]
        mi = m & (spw_r >= lo) & (spw_r < hi)
        cells = []
        for j in range(5):
            lo2 = -9 if j == 0 else qv[j - 1]; hi2 = 9 if j == 4 else qv[j]
            mm = mi & (spw_s >= lo2) & (spw_s < hi2)
            cells.append(f"{np.exp(res[mm].mean()):.3f}" if mm.sum() > 80 else "  -  ")
        print(f"  O{i + 1} ({spw_r[mi].mean():.3f})     | " + " | ".join(cells) +
              f" | {np.exp(res[mi].mean()):.3f}  aces act/proj {A[mi].mean():.2f}/{(SH['new'][mi]).mean():.2f}")
