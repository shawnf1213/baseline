"""Does information the Total Games model does not use predict the outcome
beyond PrizePicks' line? From the results corpus (scores of EVERY match, ITF
included), each player's last 10 best-of-three matches before the play:
  G    the mean total games of their matches (both players averaged)
  P3   the share that went three sets
  TB   tiebreaks per set
Scored on every graded TG priced play, per model version: the lean sign(G - line)
alone, and whether G - line / P3 / TB separate overs from unders."""
import bisect
import collections
import json
import re

import numpy as np

SET_RE = re.compile(r"(\d+)-(\d+)")
by_player = collections.defaultdict(list)
for m in json.load(open("corpus_2025.json", encoding="utf-8")):
    if m.get("sc") != 100 or not m.get("ts"):
        continue
    sets = [(int(a), int(b)) for a, b in SET_RE.findall(m.get("score") or "")]
    if len(sets) not in (2, 3) or any(max(a, b) < 6 for a, b in sets):
        continue
    tot = sum(a + b for a, b in sets)
    tb = sum(1 for a, b in sets if {a, b} == {6, 7})
    for pid in (m.get("h"), m.get("a")):
        if pid is not None:
            by_player[str(pid)].append((float(m["ts"]), tot, len(sets) == 3, tb, len(sets)))
for v in by_player.values():
    v.sort()


def recent(pid, ts, n=10):
    v = by_player.get(str(pid)) or []
    i = bisect.bisect_left(v, (ts, -1, False, -1, -1))
    xs = v[max(0, i - n):i]
    if len(xs) < 5:
        return None
    return (np.mean([x[1] for x in xs]), np.mean([x[2] for x in xs]), sum(x[3] for x in xs) / sum(x[4] for x in xs))


rows = []
for r in json.load(open("priced_plays.json", encoding="utf-8")):
    if r.get("prop_type") != "Total Games" or r.get("status") != "graded" or r.get("actual") is None:
        continue
    act, line = float(r["actual"]), float(r["line"])
    if act == line or "Grand" in str(r.get("court")):
        continue
    a, b = recent(r["player_id"], r["start_ts"]), recent(r["opponent_id"], r["start_ts"])
    if not a or not b:
        continue
    rows.append(dict(ver=r.get("model_version"), y=act > line, line=line, gap=float(r["final"]) - line,
                     G=(a[0] + b[0]) / 2 - line, P3=(a[1] + b[1]) / 2, TB=(a[2] + b[2]) / 2, tour=r.get("tour")))
print("plays with both players' recent matches:", len(rows))


def show(sel, label):
    if len(sel) < 40:
        return
    y = np.array([x["y"] for x in sel])
    G = np.array([x["G"] for x in sel])
    out = [f"{label:26} n={len(sel):4} over-rate {y.mean():.3f}",
           f"model lean {np.mean((np.array([x['gap'] for x in sel]) > 0) == y):.3f}",
           f"recent-games lean {np.mean((G > 0) == y):.3f} (OVER {np.mean(G > 0):.2f})"]
    for lo, hi in ((-99, -2), (-2, 0), (0, 2), (2, 99)):
        m = (G >= lo) & (G < hi)
        if m.sum() >= 15:
            out.append(f"G-line {lo}..{hi}: over {y[m].mean():.2f} (n={m.sum()})")
    print(" | ".join(out))
    P3 = np.array([x["P3"] for x in sel])
    TB = np.array([x["TB"] for x in sel])
    q = np.quantile(P3, [1 / 3, 2 / 3])
    t = np.quantile(TB, [1 / 3, 2 / 3])
    print(f"{'':26} three-set share terciles: over " +
          " / ".join(f"{y[m].mean():.2f}" for m in (P3 <= q[0], (P3 > q[0]) & (P3 <= q[1]), P3 > q[1])) +
          f" | tiebreak terciles: over " +
          " / ".join(f"{y[m].mean():.2f}" for m in (TB <= t[0], (TB > t[0]) & (TB <= t[1]), TB > t[1])))


for ver in ("2026.11.03-bp-elastic", "2026.10.26-fs-scenario", "2026.10.18-fs"):
    vs = [x for x in rows if x["ver"] == ver]
    print(f"\n== {ver}")
    show(vs, "all")
    for t in ("ATP", "WTA"):
        show([x for x in vs if x["tour"] == t], t)
