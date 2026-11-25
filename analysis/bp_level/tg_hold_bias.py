"""Test 4 (11/24) — Total Games' hold input at Challenger level. Total Games
takes games per set from the COMBINED HOLD: the mean of the two players' own
service-games-won %, each from their own matches, not adjusted for the
returners those holds came against. On the replay (records_h365.pkl, pre-match
reads), per match: the naive combined break rate (what production feeds,
1 - hold) vs the opponent-adjusted one (src/bp_points' rates, both directions)
vs what happened. 2026, by event level, average level and level gap."""
import collections
import math
import pickle

import numpy as np

recs = pickle.load(open(r"E:\baseline\analysis\bp_points\records_h365.pkl", "rb"))
W = (-0.6087466, 1.0235034, 1.0733207, 0.5684477, 0.2195588)
K1, K2, K3 = 30.0, 300.0, 300.0
SPLIT = 1767225600


def lvl(c, ev):
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else float(ev)


def jfactor(r, pre):
    bA, eA, nA = r.get(f"{pre}_All", [0, 0, 0])
    surf, io = r.get("surf"), r.get("io")
    bS, eS, _ = r.get(f"{pre}_{surf}", [0, 0, 0]) if surf in ("Hard", "Clay", "Grass") else (0, 0, 0)
    fA = (bA + K1) / (eA + K1)
    fS = (bS + K2 * fA) / (eS + K2)
    if surf == "Hard" and io:
        bI, eI, _ = r.get(f"{pre}_{io}", [0, 0, 0])
        return (bI + K3 * fS) / (eI + K3), nA
    return fS, nA


def naive_conceded(r):
    """the server's own breaks conceded per service game (production's hold input,
    1 - service games won %), surface-blended like production's 60/40 is not
    reproducible here: all-surface decayed rate, shrunk 10 games to the tour mean."""
    b, sg = r.get("ns_All", [0, 0])
    m = r["mu"]["All"]
    return (b + 10 * m) / (sg + 10) if sg + 10 > 0 else m


by_match = collections.defaultdict(list)
for r in recs:
    if r["ts"] >= SPLIT and not r["bo5"]:
        by_match[(r["ts"], frozenset((r["ret"], r["srv"])))].append(r)
rows = []
for k, rs in by_match.items():
    if len(rs) != 2:
        continue
    act_b = sum(x["B"] for x in rs)
    rg = sum(x["RG"] for x in rs)
    naive = np.mean([naive_conceded(x) for x in rs])           # mean of the two servers' own rates
    joint = []
    for x in rs:
        fr, nr = jfactor(x, "jr")
        fs, ns = jfactor(x, "js")
        kk = x["io"] if x.get("io") in x["mu"] else (x["surf"] if x.get("surf") in x["mu"] else "All")
        joint.append(math.exp(W[0] + W[1] * math.log(max(fr, .05)) + W[2] * math.log(max(fs, .05))
                              + W[3] * math.log(x["mu"][kk]) + W[4] * (x["tour"] == "WTA")))
    la, lb = lvl(rs[0]["lv_r"], rs[0]["lv_ev"]), lvl(rs[1]["lv_r"], rs[1]["lv_ev"])
    rows.append(dict(tour=rs[0]["tour"], ev=rs[0]["lv_ev"], act=act_b / rg, naive=naive, joint=float(np.mean(joint)),
                     la=0.5 * (la + lb), gap=abs(la - lb), games=rs[0]["gw"] + rs[0]["gl"], sets=rs[0]["sets"]))
print("2026 best-of-three matches with both sides:", len(rows))


def cell(s):
    if len(s) < 40:
        return f"n={len(s):5}  -"
    a = np.mean([x["act"] for x in s])
    nv = np.mean([x["naive"] for x in s])
    jt = np.mean([x["joint"] for x in s])
    return (f"n={len(s):5} breaks/svc game: actual {a:.3f}  naive {nv:.3f} ({nv - a:+.3f})  "
            f"adjusted {jt:.3f} ({jt - a:+.3f})  -> combined hold actual {100 * (1 - a):.1f}% naive {100 * (1 - nv):.1f}% "
            f"adjusted {100 * (1 - jt):.1f}%")


for tour in ("ATP", "WTA"):
    for evn, ev in (("Challenger/125 events", 1), ("tour events", 2)):
        s0 = [x for x in rows if x["tour"] == tour and x["ev"] == ev]
        print(f"\n== {tour} {evn}: {cell(s0)}")
        for a_, b_ in ((0, 0.25), (0.25, 0.5), (0.5, 0.8), (0.8, 9)):
            print(f"   level gap {a_:.2f}-{b_:.2f}: " + cell([x for x in s0 if a_ <= x["gap"] < b_]))
        for a_, b_ in ((0, 0.6), (0.6, 1.0), (1.0, 1.4), (1.4, 2.01)):
            print(f"   avg level {a_:.1f}-{b_:.1f}:   " + cell([x for x in s0 if a_ <= x["la"] < b_]))
