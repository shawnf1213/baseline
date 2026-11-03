"""Population levels from the stat corpus (every match with statistics):
breaks / aces / double faults per player-match by tour, level, surface,
indoor/outdoor, and month — is October-November different, and by how much?

usage: python corpus_levels.py <stat_corpus.jsonl>
"""
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone

sys.stdout.reconfigure(encoding="utf-8")
LV = {"ATP": 2, "WTA": 2, "Challenger": 1, "WTA 125": 1, "ITF Men": 0, "ITF Women": 0}


def g(st, name, j, si):
    v = st.get(name)
    return v[2 * si + j] if v and v[2 * si + j] is not None else None


agg = defaultdict(lambda: [0, 0.0, 0.0, 0.0, 0.0, 0.0])   # n, breaks, aces, dfs, return games, sets
cats = defaultdict(int)
for line in open(sys.argv[1], encoding="utf-8"):
    x = json.loads(line)
    if x.get("sc") != 100 or x.get("tour") not in ("ATP", "WTA"):
        continue
    cats[(x.get("tour"), x.get("cat"))] += 1
    lv = LV.get(x.get("cat") or x["tour"], 2)
    if lv != 2:
        continue
    st = x.get("st") or {}
    surf = x.get("surf") or "?"
    io = ("HardIn" if x.get("ind") else "HardOut") if surf == "Hard" else surf
    d = datetime.fromtimestamp(x["ts"], tz=timezone.utc)
    tname = (x.get("t") or "").lower()
    gs = any(s in tname for s in ("australian open", "roland garros", "wimbledon", "us open", "french open"))
    if x["tour"] == "ATP" and gs:
        continue                     # best of five: separate population
    sets = len([1 for _ in (x.get("score") or "").split() if "-" in _]) or None
    for si in (0, 1):
        so = 1 - si
        saved, faced = g(st, "break points saved", 0, so), g(st, "break points saved", 1, so)
        aces = g(st, "aces", 0, si)
        dfs = g(st, "double faults", 0, si)
        rg = g(st, "return games played", 0, si) or g(st, "service games played", 0, so)
        if faced is None or saved is None or aces is None or dfs is None:
            continue
        b = faced - saved
        for key in ((x["tour"], io, d.year, d.month), (x["tour"], io, "all", 0), (x["tour"], "ALL", d.year, d.month)):
            a = agg[key]
            a[0] += 1
            a[1] += b
            a[2] += aces
            a[3] += dfs
            a[4] += rg or 0
print("categories:", dict(cats))
for tour in ("ATP", "WTA"):
    print("=" * 100)
    print(tour, "tour level (non-slam for ATP), per player-match: breaks | aces | DF | breaks per return game")
    for io in ("HardOut", "HardIn", "Clay", "Grass", "ALL"):
        ks = sorted(k for k in agg if k[0] == tour and k[1] == io and k[2] != "all")
        tot = agg.get((tour, io, "all", 0))
        if tot and tot[0]:
            print(f"  {io:8} ALL      n={tot[0]:6}  BP {tot[1] / tot[0]:.2f}  aces {tot[2] / tot[0]:.2f}  DF {tot[3] / tot[0]:.2f}"
                  f"  b/rg {tot[1] / max(1, tot[4]):.3f}")
        for k in ks:
            a = agg[k]
            if a[0] < 40:
                continue
            print(f"  {io:8} {k[2]}-{k[3]:02d}  n={a[0]:6}  BP {a[1] / a[0]:.2f}  aces {a[2] / a[0]:.2f}  DF {a[3] / a[0]:.2f}"
                  f"  b/rg {a[1] / max(1, a[4]):.3f}")
