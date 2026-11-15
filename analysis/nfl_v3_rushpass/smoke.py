"""End-to-end smoke test of model2.project on this weekend's PENDING priced
lines (11/15-11/16), as v3 and as v4, with no injury report (inj={}, no
network). Checks the path runs, v3 stays close to what production stored (it
priced with the live ESPN report, so not to the digit), and shows how v4 moves
the rushing and passing rows."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _env  # noqa: E402
from nfl import model2 as m2  # noqa: E402

rows = [r for r in json.load(open(_env.PRICED, encoding="utf-8"))["rows"]
        if r.get("status") == "pending" and r.get("model_version") == "2026.11.03-nfl-v3"]
seen, out = set(), []
for r in rows:
    k = (r["player"], r["prop_type"])
    if k in seen:
        continue
    seen.add(k)
    game = {"player_team": r["team"], "opponent_team": r["opponent"],
            "player_spread": None, "total": None, "kickoff": r.get("kickoff")}
    a = m2.project(r["player"], r["prop_type"], line=float(r["line"]), game=game, season=2026,
                   week=int(r["week"]), inj={}, fix=True, v4=False)
    b = m2.project(r["player"], r["prop_type"], line=float(r["line"]), game=game, season=2026,
                   week=int(r["week"]), inj={}, fix=True, v4=True)
    if not a or not b or a.get("skipped") or b.get("skipped"):
        continue
    out.append((r["prop_type"], r["player"], float(r["line"]), r["projection_mean"],
                a["projection_mean"], b["projection_mean"], a.get("lean"), b.get("lean"),
                a.get("p_over"), b.get("p_over"), b["availability"].get("v4"), b.get("dist_basis")))
print("priced", len(out), "of", len(seen), "pending player-props")
import statistics as st  # noqa: E402
for prop in ("rush_yards", "pass_yards", "receiving_yards", "receptions"):
    x = [o for o in out if o[0] == prop]
    if not x:
        continue
    ratio_prod = st.mean(o[4] / o[3] for o in x if o[3])
    ratio_v4 = st.mean(o[5] / o[4] for o in x if o[4])
    flips = sum(1 for o in x if o[6] != o[7])
    print(f"{prop:16s} n {len(x):3d} | v3 here / v3 production mean ratio {ratio_prod:.3f} | v4 / v3 {ratio_v4:.3f} | "
          f"lean flips {flips} | OVER share v3 {sum(o[6] == 'OVER' for o in x) / len(x):.2f} v4 {sum(o[7] == 'OVER' for o in x) / len(x):.2f}")
print("v4 flag on v4 rows:", all(o[10] for o in out), "| basis example:", out[0][11] if out else None)
for o in sorted([o for o in out if o[0] == "rush_yards"], key=lambda o: o[5] / o[4])[:6]:
    print(f"  {o[1]:22s} line {o[2]:5.1f} prod {o[3]:6.1f} v3 {o[4]:6.1f} v4 {o[5]:6.1f} lean {o[6]}->{o[7]}")
