"""Realised Break Points Won per scenario (S1 win 2-0, S2 win 2-1, S3 lose 1-2,
S4 lose 0-2) on best-of-three tour-level matches, against the mixture's fitted
table (props._BP_SCEN_FIT), by tour x court type x period.

usage: python corpus_scenarios.py <stat_corpus.jsonl>
"""
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "backend"))
from src.calculations import props as P  # noqa: E402

LV = {"ATP": 2, "WTA": 2, "Challenger": 1, "WTA 125": 1, "ITF Men": 0, "ITF Women": 0}
SET_RE = re.compile(r"(\d+)-(\d+)")
GS = ("australian open", "roland garros", "french open", "wimbledon", "us open")


def g(st, name, j, si):
    v = st.get(name)
    return v[2 * si + j] if v and v[2 * si + j] is not None else None


agg = defaultdict(lambda: defaultdict(list))
for line in open(sys.argv[1], encoding="utf-8"):
    x = json.loads(line)
    if x.get("sc") != 100 or x.get("tour") not in ("ATP", "WTA") or x.get("w") not in (1, 2):
        continue
    lv = LV.get(x.get("cat") or x["tour"], 2)
    tname = (x.get("t") or "").lower()
    if x["tour"] == "ATP" and any(s in tname for s in GS) and "qualif" not in tname:
        continue
    sets = [(int(a), int(b)) for a, b in SET_RE.findall(x.get("score") or "")]
    if len(sets) not in (2, 3):
        continue
    st = x.get("st") or {}
    surf = x.get("surf") or "?"
    io = ("HardIn" if x.get("ind") else "HardOut") if surf == "Hard" else surf
    d = datetime.fromtimestamp(x["ts"], tz=timezone.utc)
    per = "2024" if d.year == 2024 else ("2025" if d.year == 2025 else
                                         ("2026a" if d < datetime(2026, 10, 18, tzinfo=timezone.utc) else "2026b"))
    for si in (0, 1):
        so = 1 - si
        saved, faced = g(st, "break points saved", 0, so), g(st, "break points saved", 1, so)
        if faced is None or saved is None:
            continue
        won = (x["w"] == 1) == (si == 0)
        s = ("S1" if len(sets) == 2 else "S2") if won else ("S4" if len(sets) == 2 else "S3")
        B = faced - saved
        lvl = {2: "tour", 1: "chall", 0: "itf"}[lv]
        for key in ((x["tour"], lvl, io, per), (x["tour"], lvl, "ALL", per), (x["tour"], lvl, io, "ALL"),
                    (x["tour"], lvl, "ALL", "ALL")):
            agg[key][s].append(B)

for tour in ("ATP", "WTA"):
    fit = P._BP_SCEN_FIT[tour]["scen"]
    print("=" * 110)
    print(tour, "table:", {k: v[0] for k, v in fit.items()}, "pop", P._BP_BASE_POP[tour])
    for lvl in ("tour", "chall", "itf"):
        for io in ("ALL", "HardOut", "HardIn", "Clay", "Grass"):
            for per in ("ALL", "2024", "2025", "2026a", "2026b"):
                a = agg.get((tour, lvl, io, per))
                if not a:
                    continue
                n = sum(len(v) for v in a.values())
                if n < 150:
                    continue
                cells = []
                for s in ("S1", "S2", "S3", "S4"):
                    v = a.get(s, [])
                    m = sum(v) / len(v) if v else float("nan")
                    sd = (sum((t - m) ** 2 for t in v) / max(1, len(v) - 1)) ** 0.5 if len(v) > 1 else float("nan")
                    cells.append(f"{s} {m:4.2f}/{sd:4.2f} ({m / fit[s][0]:.2f}x) n{len(v)}")
                p3 = (len(a.get("S2", [])) + len(a.get("S3", []))) / n
                allb = [t for v in a.values() for t in v]
                print(f"  {lvl:5} {io:7} {per:5} n={n:6} mean {sum(allb) / n:.2f} p3 {p3:.2f} | " + " | ".join(cells))
