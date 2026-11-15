"""Do the game terms carry their weight? On the graded live lines, split each
single-stat projection into the BASE (replayed from the logs as of the slate:
minutes x per-minute rate, live constants) and the GAME TERMS (projection / base:
pace, defence, venue, market, teammates, opponents, position), and regress the
outcome on both, in logs. A slope of 1 on the terms means they are sized right;
below 1, they move the number further than the outcomes do. No line is used."""
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import book_backtest as bb  # noqa: E402  (loads the logs and the stored lines; prints its own report first)

print("\n\n# GAME TERMS DIAGNOSIS")
for ver in bb.VERSIONS:
    best = {}
    for r in bb.lines:
        if r["model_version"] != ver or r["prop"] not in ("pts", "reb", "ast", "fg3m"):
            continue
        k = (r["slate_date"], r["player"], r["prop"])
        if k not in best or r.get("book") == "prizepicks":
            best[k] = r
    X, Y, rows = [], [], []
    for r in best.values():
        rec = bb.record_for(r["player"], r.get("team"), r["slate_date"])
        if rec is None:
            continue
        b = bb.rb.base_for(rec, **bb.LIVE_K)
        if not b:
            continue
        m = bb.rb.minutes_model(rec, b[0])
        base = m * b[1][r["prop"]]
        pm = float(r["projection_mean"])
        if base <= 0.2 or pm <= 0.2:
            continue
        af = r.get("absence_fit") or {}
        a_f = (af.get("m") or 1.0) * (af.get(r["prop"]) or 1.0) if af else 1.0
        pd_ = r.get("position_defence") or {}
        p_f = pd_.get(r["prop"]) if (pd_.get("applied") and isinstance(pd_.get(r["prop"]), (int, float))) else 1.0
        terms = pm / base
        other = terms / (a_f * p_f)
        y = math.log((r["actual"] + 1.0) / (base + 1.0))
        rows.append((r["prop"], math.log(a_f), math.log(p_f), math.log(other), y, base, pm, r["actual"]))
    if not rows:
        continue
    A = np.array([[1.0, a, p, o] for _, a, p, o, _, _, _, _ in rows])
    Yv = np.array([y for *_, y, _, _, _ in rows])
    coef, *_ = np.linalg.lstsq(A, Yv, rcond=None)
    res = Yv - A @ coef
    s2 = float(res @ res) / (len(Yv) - A.shape[1])
    cov = s2 * np.linalg.inv(A.T @ A)
    se = np.sqrt(np.diag(cov))
    print(f"\n## {ver}: n {len(rows)} single-stat lines (one per player/prop/slate)")
    for name, c, s in zip(("intercept", "teammate term", "position term", "other game terms"), coef, se):
        print(f"  {name:18s} slope {c:+.3f} (SE {s:.3f})")
    o = np.array([r[3] for r in rows])
    print(f"  other game terms: sd of log factor {o.std():.4f}; 10th..90th pct x{math.exp(np.quantile(o, .1)):.3f}..x{math.exp(np.quantile(o, .9)):.3f}")
    base_err = np.array([r[7] - r[5] for r in rows])
    proj_err = np.array([r[7] - r[6] for r in rows])
    print(f"  MAE base-only {np.abs(base_err).mean():.4f} (bias {base_err.mean():+.3f}) vs full projection "
          f"{np.abs(proj_err).mean():.4f} (bias {proj_err.mean():+.3f})")
    for prop in ("pts", "reb", "ast", "fg3m"):
        sub = [r for r in rows if r[0] == prop]
        if len(sub) < 80:
            continue
        A2 = np.array([[1.0, a + p + o] for _, a, p, o, _, _, _, _ in sub])
        Y2 = np.array([r[4] for r in sub])
        c2, *_ = np.linalg.lstsq(A2, Y2, rcond=None)
        r2 = Y2 - A2 @ c2
        s22 = float(r2 @ r2) / (len(Y2) - 2)
        se2 = math.sqrt((s22 * np.linalg.inv(A2.T @ A2))[1, 1])
        be = np.array([r[7] - r[5] for r in sub])
        pe = np.array([r[7] - r[6] for r in sub])
        print(f"   {prop:5s} n {len(sub):4d}: all terms slope {c2[1]:+.3f} (SE {se2:.3f}); MAE base {np.abs(be).mean():.3f} "
              f"vs full {np.abs(pe).mean():.3f}")
