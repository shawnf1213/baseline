"""Step 2 diagnosis (operator 2026-11-14 "do steps 1-3"): why do NBA OVER leans
lose, and where is the projection less accurate than the line?

OFFLINE on the read-only dump. Live version only (2026.11.03-calibrated, which
prices with the 2026.10.31-matchup projections); one row per player/prop/slate.
The line is used to DIAGNOSE (projection-model-independence), never as an input.
"""
import collections as C
import json
import math
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
RAW = os.getenv("NBAPP_RAW", r"D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94"
                             r"\scratchpad\status1114\nbapp_raw.json")
LIVE = os.getenv("VER", "2026.11.03-calibrated")
D = json.load(open(RAW, encoding="utf-8"))["rows"]


def pm(r):
    v = r.get("projection_mean")
    return float(v) if isinstance(v, (int, float)) else None


rows = [r for r in D if r.get("model_version") == LIVE and r.get("status") == "graded"
        and isinstance(r.get("actual"), (int, float)) and pm(r) is not None and isinstance(r.get("line"), (int, float))]
best = {}
for r in rows:
    k = (r["slate_date"], r["player"], r["prop"])
    if k not in best or (best[k].get("book") != "prizepicks" and r.get("book") == "prizepicks"):
        best[k] = r
rows = list(best.values())
print("live de-duplicated graded lines:", len(rows))


def mae(xs):
    return sum(abs(x) for x in xs) / len(xs) if xs else float("nan")


def mean(xs):
    return sum(xs) / len(xs) if xs else float("nan")


def ols(xs, ys):
    n = len(xs)
    mx, my = mean(xs), mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    b = sxy / sxx if sxx else float("nan")
    res = [y - my - b * (x - mx) for x, y in zip(xs, ys)]
    se = math.sqrt(sum(e * e for e in res) / max(1, n - 2) / sxx) if sxx else float("nan")
    return b, se


# 1. Projection vs line accuracy, per prop, and the regression of the outcome's
#    distance from the line on the projection's distance from the line.
print("\n1. accuracy and how far the projection's gap to the line carries (slope 1 = the gap is right on average)")
for prop in ("pts", "reb", "ast", "fg3m", "nba_fantasy_pts", "pra", "pr", "pa", "ra", "ALL"):
    sub = rows if prop == "ALL" else [r for r in rows if r["prop"] == prop]
    if len(sub) < 50:
        continue
    e_p = [r["actual"] - pm(r) for r in sub]
    e_l = [r["actual"] - r["line"] for r in sub]
    # scale-free: gaps as a share of the line
    xs = [(pm(r) - r["line"]) / max(1.0, r["line"]) for r in sub]
    ys = [(r["actual"] - r["line"]) / max(1.0, r["line"]) for r in sub]
    b, se = ols(xs, ys)
    print(f"  {prop:16s} n {len(sub):5d}  MAE proj {mae(e_p):6.3f} line {mae(e_l):6.3f}  bias proj {mean(e_p):+6.3f} "
          f"line {mean(e_l):+6.3f}  slope {b:+.3f} (SE {se:.3f})")

# 2. Minutes vs per-minute rate: which part of the miss is it, by lean?
print("\n2. log(actual/proj) = minutes part + rate part, single stats with minutes, by lean")
single = [r for r in rows if r["prop"] in ("pts", "reb", "ast", "fg3m", "nba_fantasy_pts")
          and isinstance(r.get("minutes_actual"), (int, float)) and r["minutes_actual"] > 0
          and isinstance(r.get("minutes"), (int, float)) and r["minutes"] > 0]
for lean in ("OVER", "UNDER"):
    sub = [r for r in single if r["lean"] == lean]
    m_part = [math.log(r["minutes_actual"] / r["minutes"]) for r in sub]
    t_part = [math.log((r["actual"] + 0.5) / (pm(r) + 0.5)) for r in sub]
    print(f"  {lean:5s} n {len(sub):5d}  total {mean(t_part):+.4f}  minutes part {mean(m_part):+.4f}  "
          f"rate part {mean(t_part) - mean(m_part):+.4f}  | minutes MAE {mae([r['minutes_actual'] - r['minutes'] for r in sub]):.2f} "
          f"bias {mean([r['minutes_actual'] - r['minutes'] for r in sub]):+.2f}")

# 3. Where the OVER misses concentrate: cuts by input (no outcome used to define a cut)
print("\n3. OVER vs UNDER by population (bias = actual - projection mean; hit = lean right)")


def cut(name, fn):
    groups = C.defaultdict(list)
    for r in rows:
        groups[fn(r)].append(r)
    print(f"  -- {name}")
    for g in sorted(groups, key=lambda x: str(x)):
        sub = groups[g]
        for lean in ("OVER", "UNDER"):
            s = [r for r in sub if r["lean"] == lean]
            if len(s) < 40:
                continue
            w = sum(1 for r in s if r.get("result") == "W")
            l = sum(1 for r in s if r.get("result") == "L")
            print(f"     {str(g):28s} {lean:5s} n {len(s):5d} hit {w / max(1, w + l) * 100:5.1f}%  "
                  f"bias {mean([r['actual'] - pm(r) for r in s]):+6.3f}  min bias "
                  f"{mean([r['minutes_actual'] - r['minutes'] for r in s if isinstance(r.get('minutes_actual'), (int, float)) and r['minutes_actual'] > 0]):+5.2f}")


def mins_band(r):
    m = r.get("minutes") or 0
    return "<20" if m < 20 else "20-26" if m < 26 else "26-32" if m < 32 else "32+"


def games_band(r):
    g = r.get("games_current")
    if not isinstance(g, (int, float)):
        return "?"
    return "g<5" if g < 5 else "g5-9" if g < 10 else "g10+"


def absf(r):
    af = r.get("absence_fit") or {}
    m = af.get("m") if isinstance(af.get("m"), (int, float)) else 1.0
    f = af.get(r["prop"]) if isinstance(af.get(r["prop"]), (int, float)) else 1.0
    t = m * f
    return "teammate term up 3%+" if t >= 1.03 else "teammate term down 3%+" if t <= 0.97 else "teammate term ~0"


def comps(r):
    c = r.get("minutes_components") or {}
    keys = [k for k, v in c.items() if isinstance(v, (int, float)) and abs(v) >= 0.3]
    return "+".join(sorted(keys)) or "none"


def edge_band(r):
    g = abs(pm(r) - r["line"]) / max(1.0, r["line"])
    return "gap<5%" if g < 0.05 else "gap5-10%" if g < 0.10 else "gap10-20%" if g < 0.20 else "gap20%+"


cut("projected minutes", mins_band)
cut("games this season", games_band)
cut("teammate term on this stat", absf)
cut("minutes components", comps)
cut("gap to the line (projection)", edge_band)
cut("prop", lambda r: r["prop"])
cut("rotation flag", lambda r: r.get("rotation") or "?")
cut("availability", lambda r: r.get("availability") or "not listed")
