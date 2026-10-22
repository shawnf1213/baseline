"""STEP 1 of the level program (operator, 2026-10-22: "Our tennis projections
treat a player's stats the same no matter what level they were earned at").

  1. Is the Elo (level-seeded, src/elo) calibrated ACROSS levels? Predicted
     vs actual win rate by matchup level and tour.
  2. Where do aces and Fantasy Score miss, by matchup level?

A player's level at a match = the majority category of his/her matches in the
365 days BEFORE it (tour / Challenger-125 / ITF) — no look-ahead. Holdout 2026.
usage: python level_diag.py <stat_corpus.jsonl>
"""
import bisect
import collections
import json
import pickle
import runpy
import sys

import numpy as np

CORPUS = sys.argv[1]
TOUR = {"ATP", "WTA"}
CH = {"Challenger", "WTA 125"}


def lvl_of(cat):
    return "tour" if cat in TOUR else "chall" if cat in CH else "itf"


hist = collections.defaultdict(list)          # pid -> [(ts, level)]
for line in open(CORPUS, encoding="utf-8"):
    r = json.loads(line)
    if r.get("sc") != 100:
        continue
    lv = lvl_of(r.get("cat"))
    hist[r["h"]].append((r["ts"], lv))
    hist[r["a"]].append((r["ts"], lv))
for v in hist.values():
    v.sort()
tss = {k: [t for t, _ in v] for k, v in hist.items()}


def level_at(pid, ts):
    v = hist.get(pid) or []
    if not v:
        return "unknown"
    hi = bisect.bisect_left(tss[pid], ts)
    lo = bisect.bisect_left(tss[pid], ts - 365 * 86400)
    c = collections.Counter(l for _, l in v[lo:hi])
    if not c:
        return "new"
    return c.most_common(1)[0][0]


sys.argv = ["shipped_table.py"]
g = runpy.run_path("shipped_table.py", run_name="__st__")
recs = pickle.load(open("records_h180.pkl", "rb"))
N = len(recs)
A, FS, hold = g["A"], g["FS"], g["hold"]
cur, new = g["cur"], g["new"]
fsc, fsn = g["fsc_med"], g["fsn_med"]
won = np.array([r["won"] for r in recs], float)
pw = np.array([r["p_win"] if r["p_win"] is not None else np.nan for r in recs], float)
tour = np.array([r["tour"] for r in recs])
lv_s = np.array([level_at(r["srv"], r["ts"]) for r in recs])
lv_r = np.array([level_at(r["ret"], r["ts"]) for r in recs])
order = {"tour": 0, "chall": 1, "itf": 2, "new": 3, "unknown": 3}
mu_label = np.array([f"{a} v {b}" for a, b in zip(lv_s, lv_r)])

print("\n1. ELO CALIBRATION BY MATCHUP LEVEL (2026, the higher-level / favoured side's view)")
print("matchup (player v opponent) | tour | n | mean Elo p(win) | actual win rate | gap | Brier")
for t in ("ATP", "WTA"):
    for lab in ("tour v tour", "tour v chall", "chall v tour", "tour v itf", "itf v tour",
                "chall v chall", "chall v itf", "itf v chall", "itf v itf"):
        m = hold & (tour == t) & (mu_label == lab) & np.isfinite(pw)
        if m.sum() < 40:
            continue
        print(f"  {lab:14} | {t} | {m.sum():5} | {pw[m].mean():.3f} | {won[m].mean():.3f} | "
              f"{won[m].mean() - pw[m].mean():+.3f} | {np.mean((pw[m] - won[m]) ** 2):.4f}")
    for lo, hi in ((0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.01)):
        m = hold & (tour == t) & (pw >= lo) & (pw < hi)
        cross = m & (lv_s != lv_r)
        print(f"  {t} p {lo:.1f}-{hi:.1f}: all n {m.sum()} actual {won[m].mean():.3f} | cross-level n {cross.sum()} "
              f"actual {won[cross].mean() if cross.sum() else float('nan'):.3f}")

print("\n2. ACES AND FANTASY SCORE BY MATCHUP LEVEL (2026)")
print("matchup | tour | n | aces actual / current / new | MAE cur / new | FS actual / cur med / new med | FS MAE cur / new")
for t in ("ATP", "WTA"):
    for lab in ("tour v tour", "tour v chall", "chall v tour", "tour v itf", "itf v tour",
                "chall v chall", "chall v itf", "itf v chall", "itf v itf"):
        m = hold & (tour == t) & (mu_label == lab)
        if m.sum() < 40:
            continue
        print(f"  {lab:14} | {t} | {m.sum():5} | {A[m].mean():.2f} / {cur[m].mean():.2f} / {new[m].mean():.2f} | "
              f"{np.abs(A[m] - cur[m]).mean():.2f} / {np.abs(A[m] - new[m]).mean():.2f} | "
              f"{FS[m].mean():.1f} / {np.nanmean(fsc[m]):.1f} / {np.nanmean(fsn[m]):.1f} | "
              f"{np.nanmean(np.abs(FS[m] - fsc[m])):.2f} / {np.nanmean(np.abs(FS[m] - fsn[m])):.2f}")
