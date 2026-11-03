"""Aces / Double Faults (and Break Points Won): the bias correction as it ran
(priced_plays.bias: per MODEL_VERSION, min 50 graded plays) against a
correction that SURVIVES version bumps, walk-forward on every graded priced
play — each play corrected only with plays GRADED before it was priced.

  live      final = raw + the correction production applied (0 nearly always)
  carry-N   raw + mean(actual - raw) over the previous N days' graded plays of
            the prop, ANY version, min M plays, clamp 2.5
  df-serve  the df-serve-1 shadow mean (DF only; FREEZE_LOG 32 forward test)

Lean = sign(projection - line) (how Aces / DF lean). Pushes excluded.
"""
from collections import defaultdict
from common import *

utf8()
rows = [r for r in pp_rows() if r["prop_type"] in COUNT_PROPS and r["status"] == "graded"
        and isinstance(r.get("raw"), (int, float)) and isinstance(r.get("actual"), (int, float))]
rows.sort(key=lambda r: r["priced_at"])
print("graded:", {p: sum(1 for r in rows if r["prop_type"] == p) for p in COUNT_PROPS})
print("bias production applied:", {p: sorted({round(r.get('bias') or 0, 2) for r in rows if r['prop_type'] == p}) for p in COUNT_PROPS})


def carry(r, days, min_n, clamp=2.5):
    t = r["priced_at"]
    errs = [x["actual"] - x["raw"] for x in rows
            if x["prop_type"] == r["prop_type"] and x.get("graded_at") and x["graded_at"] < t
            and x["graded_at"] >= t - days * 86400]
    if len(errs) < min_n:
        return 0.0, len(errs)
    b = sum(errs) / len(errs)
    return max(-clamp, min(clamp, b)), len(errs)


def evaluate(rs, projf, label):
    h, me, ae = [], [], []
    for r in rs:
        p = projf(r)
        if p is None:
            continue
        lean = "OVER" if p > r["line"] else ("UNDER" if p < r["line"] else None)
        x = hit(lean, r["line"], r["actual"]) if lean else None
        if x is not None:
            h.append(x)
        me.append(p - r["actual"])
        ae.append(abs(p - r["actual"]))
    ov = None
    return f"  {label:24} n={len(me):3} hit {fmt_rec(h)} | ME {mean(me):+.2f} MAE {mean(ae):.2f}"


for prop in COUNT_PROPS:
    rs = [r for r in rows if r["prop_type"] == prop]
    print("=" * 110)
    print(prop, len(rs))
    print(evaluate(rs, lambda r: r["final"], "live (final)"))
    print(evaluate(rs, lambda r: r["raw"], "raw (no correction)"))
    for days, mn in ((14, 15), (21, 20), (30, 20), (30, 30), (60, 30)):
        print(evaluate(rs, lambda r, d=days, m=mn: r["raw"] + carry(r, d, m)[0], f"carry {days}d min {mn}"))
    if prop == "Double Faults":
        print(evaluate(rs, lambda r: r.get("shadow_mean"), "df-serve-1 shadow mean"))
    # by live lean
    for lean in ("OVER", "UNDER"):
        sub = [r for r in rs if (r["final"] > r["line"]) == (lean == "OVER")]
        print(f" live lean {lean}:")
        print(evaluate(sub, lambda r: r["final"], "   live"))
        print(evaluate(sub, lambda r: r["raw"] + carry(r, 30, 20)[0], "   carry 30d min 20"))
        if prop == "Double Faults":
            print(evaluate(sub, lambda r: r.get("shadow_mean"), "   df-serve-1"))
    # what the carry correction actually was over time
    cs = [(ts_date(r["priced_at"]), round(carry(r, 30, 20)[0], 2), carry(r, 30, 20)[1]) for r in rs]
    seen = []
    for c in cs:
        if not seen or seen[-1][1:] != c[1:]:
            seen.append(c)
    print("  carry-30/20 path (date, bias, n):", seen[:12], "..." if len(seen) > 12 else "")
