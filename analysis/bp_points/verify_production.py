"""Does src/bp_points reproduce the study? Replay the stat corpus with the
PRODUCTION Replay up to sample 2026 ATP records, compare its decayed sums and
its matchup() rate with the study's (records_h365.pkl + fit_out.pkl PRED['joint']).
usage: python verify_production.py <stat_corpus.jsonl>"""
import json
import os
import pickle
import sys

sys.path.insert(0, r"E:\baseline\backend")
from src import bp_points as BP  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
recs = pickle.load(open(os.path.join(HERE, "records_h365.pkl"), "rb"))
pred = pickle.load(open(os.path.join(HERE, "fit_out.pkl"), "rb"))["PRED"]["joint"]
rows = []
for line in open(sys.argv[1], encoding="utf-8"):
    r = json.loads(line)
    if r.get("sc") == 100 and r.get("tour") in ("ATP", "WTA") and r.get("w") in (1, 2):
        rows.append(r)
rows.sort(key=lambda r: (r["ts"], r["e"]))
picks = [i for i, x in enumerate(recs) if x["ts"] >= 1767225600 and x["tour"] == "ATP"][::2500][:10]
rp, j, worst = BP.Replay(), 0, 0.0
for i in sorted(picks, key=lambda k: recs[k]["ts"]):
    x = recs[i]
    while j < len(rows) and (rows[j]["ts"], rows[j]["e"]) < (x["ts"], -1):
        rp.update(rows[j])
        j += 1
    BP._state["pkg"] = rp.package(x["ts"])
    out = BP.matchup(x["ret"], x["srv"], x["surf"], "ATP", indoor=bool(x["ind"]), best_of_5=bool(x["bo5"]),
                     now=x["ts"])
    prod_jr = BP.Replay._get(rp.JR, (x["ret"], "All"), x["ts"], 3)
    rel = (out["rate_per_return_game"] / pred[i] - 1.0) if out else float("nan")
    worst = max(worst, abs(rel)) if out else worst
    print(f"{x['day']} {x['surf']} ind={x['ind']} | returner sums study {[round(v, 2) for v in x['jr_All']]} "
          f"prod {[round(v, 2) for v in prod_jr]} | rate study {pred[i]:.4f} prod "
          f"{out['rate_per_return_game'] if out else None} ({rel:+.2e})")
print(f"worst relative difference in the rate: {worst:.2e}")
