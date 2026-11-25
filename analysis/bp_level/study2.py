"""Challenger study, step 2 — every priced play (unselected), by match tier and
by the gap in the level of opposition the two players' numbers were earned
against (the operator's hypothesis, 11/24: "low challenger ranked players being
compared to higher ranked challenger players").

Level of a match: ATP/WTA = 2, Challenger / WTA 125 = 1, ITF = 0 (the level
program's scale). A player's opposition level L = the mean level of his
matches in the 365 days before the play; ITF share = the share of those at ITF.
"""
import bisect
import collections
import json
import math
import os
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
corpus = json.load(open(os.path.join(HERE, "corpus.json"), encoding="utf-8"))
plays = [r for r in json.load(open(os.path.join(HERE, "priced_plays.json"), encoding="utf-8")) if r.get("start_ts")
         and r.get("status") == "graded" and r.get("actual") is not None]
LEV = {"ATP": 2, "WTA": 2, "Challenger": 1, "WTA 125": 1, "ITF Men": 0, "ITF Women": 0}
cat_of = {m["e"]: m.get("cat") for m in corpus}
hist = collections.defaultdict(list)          # player id -> [(ts, level)]
for m in corpus:
    lv = LEV.get(m.get("cat"))
    if lv is None or not m.get("ts"):
        continue
    for pid in (m.get("h"), m.get("a")):
        if pid is not None:
            hist[str(pid)].append((float(m["ts"]), lv))
for v in hist.values():
    v.sort()


def opp_level(pid, ts, days=365):
    v = hist.get(str(pid)) or []
    i = bisect.bisect_left(v, (ts, -1))
    lo = bisect.bisect_left(v, (ts - days * 86400, -1))
    xs = [lv for _, lv in v[lo:i]]
    if len(xs) < 5:
        return None, None, len(xs)
    return statistics.fmean(xs), sum(1 for x in xs if x == 0) / len(xs), len(xs)


rows = []
for p in plays:
    cat = cat_of.get(p["event_id"])
    tier = {2: "tour", 1: "chall", 0: "itf"}.get(LEV.get(cat), "?")
    lp, ip, np_ = opp_level(p["player_id"], p["start_ts"])
    lo, io, no_ = opp_level(p["opponent_id"], p["start_ts"])
    act, fin, raw, line = float(p["actual"]), float(p["final"]), float(p["raw"]), float(p["line"])
    lean_over = fin > line
    push = act == line
    hit = None if push else ((act > line) == lean_over)
    rows.append({"tier": tier, "cat": cat, "prop": p["prop_type"], "ver": p["model_version"], "tour": p.get("tour"),
                 "lp": lp, "lo": lo, "ip": ip, "io": io, "act": act, "fin": fin, "raw": raw, "line": line,
                 "hit": hit, "day": p["start_ts"]})
print("graded priced plays:", len(rows), "tiers:", collections.Counter(r["tier"] for r in rows))


def summ(rs):
    if not rs:
        return "-"
    e = [r["act"] - r["fin"] for r in rs]
    h = [r["hit"] for r in rs if r["hit"] is not None]
    return (f"n={len(rs):4} err {statistics.fmean(e):+6.2f} MAE {statistics.fmean(abs(x) for x in e):5.2f} "
            f"lean-hit {100 * sum(h) / max(1, len(h)):5.1f}% (n={len(h)})")


print("\n(A) by tier x prop (signed error = actual - shown projection)")
for prop in ("Total Games", "Player Total Games Won", "Fantasy Score", "Break Points Won", "Double Faults", "Aces"):
    for tier in ("tour", "chall"):
        rs = [r for r in rows if r["prop"] == prop and r["tier"] == tier]
        if rs:
            print(f"  {prop:24} {tier:6} {summ(rs)}")

print("\n(B) Challenger-tier Total Games by the players' opposition-level gap |Lp - Lo|")
tg = [r for r in rows if r["prop"] == "Total Games" and r["tier"] == "chall" and r["lp"] is not None and r["lo"] is not None]
for a, b in ((0, 0.15), (0.15, 0.35), (0.35, 0.6), (0.6, 9)):
    print(f"  gap {a:.2f}-{b:.2f}: {summ([r for r in tg if a <= abs(r['lp'] - r['lo']) < b])}")
print("  by the WEAKER player's ITF share (the one with lower L):")
for a, b in ((0, 0.2), (0.2, 0.5), (0.5, 0.8), (0.8, 1.01)):
    sel = [r for r in tg if a <= (r["ip"] if r["lp"] < r["lo"] else r["io"]) < b]
    print(f"  weaker player's ITF share {a:.1f}-{b:.1f}: {summ(sel)}")

print("\n(C) Challenger-tier games-won / FS / BP Won: the projected player's level vs his opponent's (Lp - Lo)")
for prop in ("Player Total Games Won", "Fantasy Score", "Break Points Won"):
    rs = [r for r in rows if r["prop"] == prop and r["tier"] == "chall" and r["lp"] is not None and r["lo"] is not None]
    for name, cond in (("player WEAKER (Lp < Lo - 0.2)", lambda r: r["lp"] < r["lo"] - 0.2),
                       ("similar", lambda r: abs(r["lp"] - r["lo"]) <= 0.2),
                       ("player STRONGER (Lp > Lo + 0.2)", lambda r: r["lp"] > r["lo"] + 0.2)):
        print(f"  {prop:24} {name:32} {summ([r for r in rs if cond(r)])}")

print("\n(D) the same for the tour tier, for contrast (Total Games by |Lp - Lo|)")
tgt = [r for r in rows if r["prop"] == "Total Games" and r["tier"] == "tour" and r["lp"] is not None and r["lo"] is not None]
for a, b in ((0, 0.15), (0.15, 0.35), (0.35, 9)):
    print(f"  gap {a:.2f}-{b:.2f}: {summ([r for r in tgt if a <= abs(r['lp'] - r['lo']) < b])}")

print("\n(E) Challenger tier over time (Total Games)")
import datetime as dt  # noqa: E402
by_m = collections.defaultdict(list)
for r in rows:
    if r["tier"] == "chall" and r["prop"] == "Total Games":
        by_m[dt.datetime.utcfromtimestamp(r["day"]).strftime("%Y-%m-%d")[:7] + (" late" if dt.datetime.utcfromtimestamp(r["day"]).day > 15 else " early")].append(r)
for k in sorted(by_m):
    print(f"  {k:14} {summ(by_m[k])}")
