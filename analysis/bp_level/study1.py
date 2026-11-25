"""Challenger study, step 1 — the posted record since ranks were stored (9/24).

Questions:
  (1) how have Challenger-level picks done lately vs before, vs the tour?
  (2) is the projection biased by the RANK GAP inside Challenger-level matches
      — over-projecting the lower-ranked player's production?
"""
import collections
import json
import math
import os
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
js = json.load(open(os.path.join(HERE, "record.json"), encoding="utf-8"))
picks = [dict(p, book="prizepicks") for p in js.get("picks") or []]
picks += [dict(p, book="underdog") for p in ((js.get("underdog") or {}).get("picks") or [])]

# production props: higher = better for the player, except DF; TG is the match's
FOR_PLAYER = {"Player Total Games Won", "Aces", "Break Points Won", "Fantasy Score", "Break Points Saved"}
AGAINST = {"Double Faults"}


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


rows = []
for p in picks:
    if p.get("excluded_from_record"):
        continue
    res = str(p.get("result") or "").upper()
    if res not in ("W", "L", "WIN", "LOSS", "PUSH", "P"):
        continue
    pr, orr = p.get("player_rank"), p.get("opponent_rank")
    if pr is None or orr is None:
        continue
    proj, act, line = num(p.get("model_projection")), num(p.get("result_value")), num(p.get("line"))
    day = str(p.get("generated_at") or p.get("resolved_at") or "")[:10]
    rows.append({"day": day, "prop": p.get("prop_type"), "book": p["book"], "res": res[0],
                 "pr": int(pr), "or": int(orr), "chall": int(p.get("both_challenger_level") or 0),
                 "proj": proj, "act": act, "line": line, "lean": str(p.get("lean") or "").upper(),
                 "conf": num(p.get("confidence")), "ver": p.get("model_version"), "tour": p.get("tournament")})
print("graded picks with ranks:", len(rows), "first", min(r["day"] for r in rows), "last", max(r["day"] for r in rows))


def level(r):
    lo, hi = min(r["pr"], r["or"]), max(r["pr"], r["or"])
    if lo > 100:
        return "chall (both >100)"
    if hi <= 100:
        return "tour (both <=100)"
    return "mixed"


def wl(rs):
    w = sum(1 for r in rs if r["res"] == "W")
    l = sum(1 for r in rs if r["res"] == "L")
    return f"{w}-{l} {100 * w / max(1, w + l):.1f}%"


print("\n(1) hit rate by level and period")
for per, cond in (("9/24-11/02", lambda r: r["day"] < "2026-11-03"), ("11/03-11/24", lambda r: r["day"] >= "2026-11-03"),
                  ("11/14-11/24", lambda r: r["day"] >= "2026-11-14")):
    rs = [r for r in rows if cond(r)]
    by = collections.defaultdict(list)
    for r in rs:
        by[level(r)].append(r)
    print(f"  {per:12} all {wl(rs):18}", " | ".join(f"{k}: {wl(v)} n={len(v)}" for k, v in sorted(by.items())))
print("  both_challenger_level flag, recent:", wl([r for r in rows if r["chall"] and r["day"] >= "2026-11-03"]),
      "| earlier:", wl([r for r in rows if r["chall"] and r["day"] < "2026-11-03"]))

print("\n(2) signed error (actual - projection) for the projected player's production, Challenger-level and mixed")
def gap(r):
    return math.log(max(1, r["pr"]) / max(1, r["or"]))     # > 0: the projected player is ranked WORSE
for lev in ("chall (both >100)", "mixed", "tour (both <=100)"):
    print(f"  -- {lev}")
    for prop in sorted({r["prop"] for r in rows}):
        rs = [r for r in rows if level(r) == lev and r["prop"] == prop and r["proj"] is not None and r["act"] is not None]
        if len(rs) < 12:
            continue
        worse = [r["act"] - r["proj"] for r in rs if gap(r) > math.log(1.5)]
        better = [r["act"] - r["proj"] for r in rs if gap(r) < -math.log(1.5)]
        close = [r["act"] - r["proj"] for r in rs if abs(gap(r)) <= math.log(1.5)]
        f = lambda xs: f"{statistics.fmean(xs):+.2f} (n={len(xs)})" if xs else "  -   "
        print(f"     {prop:24} player ranked WORSE: {f(worse):16} close: {f(close):16} player ranked BETTER: {f(better)}")

print("\n(3) Total Games: signed error by the match's rank gap (|log ratio|)")
for lev in ("chall (both >100)", "mixed", "tour (both <=100)"):
    rs = [r for r in rows if level(r) == lev and r["prop"] == "Total Games" and r["proj"] is not None and r["act"] is not None]
    for lo_, hi_ in ((0, math.log(1.5)), (math.log(1.5), math.log(3)), (math.log(3), 99)):
        xs = [r["act"] - r["proj"] for r in rs if lo_ <= abs(gap(r)) < hi_]
        if xs:
            print(f"  {lev:20} gap x{math.exp(lo_):.1f}-x{min(99, math.exp(hi_)):.1f}: mean err {statistics.fmean(xs):+.2f}  n={len(xs)}  "
                  f"{wl([r for r in rs if lo_ <= abs(gap(r)) < hi_])}")

print("\n(4) recent Challenger-level picks (11/14+), worst misses")
rec = sorted([r for r in rows if r["day"] >= "2026-11-14" and level(r) != "tour (both <=100)" and r["proj"] is not None
              and r["act"] is not None], key=lambda r: -abs(r["act"] - r["proj"]))
for r in rec[:14]:
    print(f"  {r['day']} {r['prop']:22} #{r['pr']:<4} vs #{r['or']:<4} line {r['line']} proj {r['proj']:.1f} act {r['act']:.0f} "
          f"{r['lean']:5} {r['res']} conf {r['conf']} {r['tour']}")
