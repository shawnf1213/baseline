"""Total Games fixes that KEEP TG on the board (operator 11/24: "find a different
fix for step 3 that keeps total games on the board"). Every graded TG priced
play, scored per model version (never pooled), walk-forward:

  T0  live: lean = final (raw + bias) v line
  T1  no bias correction: raw v line
  T2  the lean from the TG's own ERROR DISTRIBUTION: P(over) = share of past
      residuals (actual - raw, same version, graded before this play, trailing
      28 days) above line - raw — a median-aware probability (the three-set tail
      makes the mean sit above the median, which is why the mean-v-line lean
      says OVER on 80-88% of lines)
  T3  T2 per tour      T4  T2 per tour x Challenger-v-Challenger
The board-like view: each day, the 3 most confident TG plays (T0/T1 by |gap|,
T2-T4 by P(side)) — what a board would post."""
import bisect
import collections
import json
import math
import sys

import numpy as np

WINDOW = 28 * 86400
MIN_N = 60
LEV = {"ATP": 2, "WTA": 2, "Challenger": 1, "WTA 125": 1, "ITF Men": 0, "ITF Women": 0}
hist = collections.defaultdict(list)
for m in json.load(open("corpus_2025.json", encoding="utf-8")):
    lv = LEV.get(m.get("cat"))
    if lv is None or not m.get("ts") or m.get("sc") != 100:
        continue
    for pid in (m.get("h"), m.get("a")):
        if pid is not None:
            hist[str(pid)].append((float(m["ts"]), lv))
for v in hist.values():
    v.sort()


def level(pid, ts):
    v = hist.get(str(pid)) or []
    lo, hi = bisect.bisect_left(v, (ts - 365 * 86400, -1)), bisect.bisect_left(v, (ts, -1))
    xs = [x for _, x in v[lo:hi]]
    return (sum(xs) / len(xs)) if len(xs) >= 5 else None


plays = []
for r in json.load(open("priced_plays.json", encoding="utf-8")):
    if r.get("prop_type") != "Total Games" or r.get("status") != "graded" or r.get("actual") is None:
        continue
    act, line, raw = float(r["actual"]), float(r["line"]), float(r["raw"])
    a, b = level(r["player_id"], r["start_ts"]), level(r["opponent_id"], r["start_ts"])
    plays.append(dict(ver=r.get("model_version"), tour=r.get("tour"), act=act, line=line, raw=raw,
                      final=float(r["final"]), priced=float(r.get("priced_at") or r["start_ts"]),
                      graded=float(r.get("graded_at") or 1e12), day=int(float(r["start_ts"]) // 86400),
                      cvc=(a is not None and b is not None and a < 1.5 and b < 1.5)))
plays.sort(key=lambda p: p["priced"])
print("graded TG plays:", len(plays), collections.Counter(p["ver"] for p in plays).most_common(6))


def p_resid(p, pool):
    """P(actual > line) from the pool's residual distribution (actual - raw), with
    pushes split; +1/+2 smoothing."""
    thr = p["line"] - p["raw"]
    rs = [q["act"] - q["raw"] for q in pool]
    above = sum(1 for x in rs if x > thr) + 0.5 * sum(1 for x in rs if x == thr)
    return (above + 1.0) / (len(rs) + 2.0)


def pool_for(p, key):
    out = [q for q in plays if q["ver"] == p["ver"] and q["graded"] < p["priced"]
           and q["graded"] >= p["priced"] - WINDOW and key(q) == key(p)]
    if len(out) < MIN_N:          # carry: the newest earlier version's rows (the bias-carry rule)
        older = [q for q in plays if q["ver"] != p["ver"] and q["graded"] < p["priced"]
                 and q["graded"] >= p["priced"] - WINDOW and key(q) == key(p)]
        out = out + older[-(MIN_N - len(out)):]
    return out if len(out) >= MIN_N else None


KEYS = {"T2": lambda q: 0, "T3": lambda q: q["tour"], "T4": lambda q: (q["tour"], q["cvc"])}
for p in plays:
    p["P"] = {}
    for name, key in KEYS.items():
        pool = pool_for(p, key)
        p["P"][name] = p_resid(p, pool) if pool else None


def hit(over_side, p):
    return (p["act"] > p["line"]) == over_side


def report(sel, label):
    sel = [p for p in sel if p["act"] != p["line"] and all(p["P"][k] is not None for k in KEYS)]
    if not sel:
        return
    y = np.array([p["act"] > p["line"] for p in sel], float)
    out = [f"{label:30} n={len(sel):4} over-rate {y.mean():.3f}"]
    out.append(f"T0 {np.mean([hit(p['final'] > p['line'], p) for p in sel]):.3f} (OVER {np.mean([p['final'] > p['line'] for p in sel]):.2f})")
    out.append(f"T1 {np.mean([hit(p['raw'] > p['line'], p) for p in sel]):.3f} (OVER {np.mean([p['raw'] > p['line'] for p in sel]):.2f})")
    for k in KEYS:
        P = np.array([p["P"][k] for p in sel])
        out.append(f"{k} {np.mean((P >= .5) == (y == 1)):.3f} (OVER {np.mean(P >= .5):.2f}) Brier {np.mean((P - y) ** 2):.4f}")
    print(" | ".join(out))
    # the confident tail and the board-like daily top 3
    for k in KEYS:
        P = np.array([p["P"][k] for p in sel])
        for thr in (0.55, 0.60):
            m = np.maximum(P, 1 - P) >= thr
            if m.sum() >= 10:
                print(f"      {k} P(side) >= {thr:.2f}: n={m.sum():4} hit {np.mean(((P >= .5) == (y == 1))[m]):.3f}")
    by_day = collections.defaultdict(list)
    for p in sel:
        by_day[p["day"]].append(p)
    def top3(score, side):
        hs = []
        for d, ps in by_day.items():
            for p in sorted(ps, key=score, reverse=True)[:3]:
                hs.append(hit(side(p), p))
        return f"{np.mean(hs):.3f} (n={len(hs)})"
    print(f"      daily top 3: T0 {top3(lambda p: abs(p['final'] - p['line']), lambda p: p['final'] > p['line'])} | "
          f"T1 {top3(lambda p: abs(p['raw'] - p['line']), lambda p: p['raw'] > p['line'])} | " +
          " | ".join(f"{k} {top3(lambda p, k=k: max(p['P'][k], 1 - p['P'][k]), lambda p, k=k: p['P'][k] >= .5)}" for k in KEYS))


for ver in ("2026.11.03-bp-elastic", "2026.10.26-fs-scenario", "2026.10.18-fs"):
    vs = [p for p in plays if p["ver"] == ver]
    print(f"\n== {ver}")
    report(vs, "all")
    report([p for p in vs if p["cvc"]], "Challenger v Challenger")
    report([p for p in vs if not p["cvc"]], "not C-v-C")
    for t in ("ATP", "WTA"):
        report([p for p in vs if p["tour"] == t], t)
