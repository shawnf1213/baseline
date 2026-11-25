"""Challenger study, step 4 — Total Games at Challenger level by lean side and
by how far the projection sits from the line (where the board's confident
picks come from), against the tour."""
import collections
import json
import os
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
corpus = json.load(open(os.path.join(HERE, "corpus.json"), encoding="utf-8"))
LEV = {"ATP": "tour", "WTA": "tour", "Challenger": "chall", "WTA 125": "chall", "ITF Men": "itf", "ITF Women": "itf"}
cat_of = {m["e"]: LEV.get(m.get("cat")) for m in corpus}
meta = {m["e"]: m for m in corpus}
plays = [r for r in json.load(open(os.path.join(HERE, "priced_plays.json"), encoding="utf-8"))
         if r.get("status") == "graded" and r.get("start_ts") and r.get("actual") is not None]

# Elo-free strength proxy: each player's win rate in the 365 days before the play,
# shrunk, and his opposition level — the "who is really better" read
import bisect  # noqa: E402
hist = collections.defaultdict(list)
for m in corpus:
    if m.get("ts") and m.get("w") in (1, 2) and LEV.get(m.get("cat")):
        lv = {"tour": 2, "chall": 1, "itf": 0}[LEV[m["cat"]]]
        for side, pid in ((1, m.get("h")), (2, m.get("a"))):
            if pid is not None:
                hist[str(pid)].append((float(m["ts"]), lv, 1 if m["w"] == side else 0))
for v in hist.values():
    v.sort()


def form(pid, ts):
    v = hist.get(str(pid)) or []
    lo, hi = bisect.bisect_left(v, (ts - 365 * 86400, -1, -1)), bisect.bisect_left(v, (ts, -1, -1))
    xs = v[lo:hi]
    if len(xs) < 8:
        return None
    lvl = statistics.fmean(x[1] for x in xs)
    wr = (sum(x[2] for x in xs) + 5) / (len(xs) + 10)
    return lvl + 1.5 * (wr - 0.5)          # a crude strength index: level plus how much he wins at it


def summ(rs):
    if not rs:
        return "-"
    h = [r["hit"] for r in rs if r["hit"] is not None]
    e = [r["act"] - r["fin"] for r in rs]
    return f"n={len(rs):4} hit {100 * sum(h) / max(1, len(h)):5.1f}%  err {statistics.fmean(e):+5.2f}"


rows = []
for p in plays:
    if p["prop_type"] != "Total Games":
        continue
    tier = cat_of.get(p["event_id"])
    act, fin, line = float(p["actual"]), float(p["final"]), float(p["line"])
    over = fin > line
    s1, s2 = form(p["player_id"], p["start_ts"]), form(p["opponent_id"], p["start_ts"])
    rows.append({"tier": tier, "act": act, "fin": fin, "line": line, "over": over, "d": fin - line,
                 "hit": None if act == line else ((act > line) == over),
                 "gap": abs(s1 - s2) if (s1 is not None and s2 is not None) else None,
                 "bo5": "Grand" in str(meta.get(p["event_id"], {}).get("t") or "")})
for tier in ("chall", "tour"):
    rs = [r for r in rows if r["tier"] == tier]
    print(f"\n== Total Games, {tier} (n={len(rs)})")
    print("  lean OVER :", summ([r for r in rs if r["over"]]))
    print("  lean UNDER:", summ([r for r in rs if not r["over"]]))
    for a, b in ((0, 1), (1, 2), (2, 3.5), (3.5, 99)):
        o = [r for r in rs if r["over"] and a <= r["d"] < b]
        u = [r for r in rs if not r["over"] and a <= -r["d"] < b]
        print(f"  |proj - line| {a}-{b}:  OVER {summ(o):34}  UNDER {summ(u)}")
    print("  by the strength-index gap between the two players (level + win rate):")
    for a, b in ((0, 0.15), (0.15, 0.35), (0.35, 0.6), (0.6, 9)):
        sel = [r for r in rs if r["gap"] is not None and a <= r["gap"] < b]
        o = [r for r in sel if r["over"]]
        u = [r for r in sel if not r["over"]]
        print(f"    gap {a:.2f}-{b:.2f}: all {summ(sel):32} | OVER {summ(o):30} | UNDER {summ(u)}")
