"""Does src/ace_points's FIRST-SERVE basis reproduce fit_fs.py? Replay the
corpus with the PRODUCTION Replay up to sample 2026 records, then compare
production project()'s rate per service point (no level correction in this
offline table) with the study's rate_pt, and the first-serve parts.
usage: python verify_fs.py <stat_corpus.jsonl>"""
import json
import os
import pickle
import sys

sys.path.insert(0, r"E:\baseline\backend")
from src import ace_points as AP  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
recs = pickle.load(open(os.path.join(HERE, "records_h180.pkl"), "rb"))
fo = pickle.load(open(os.path.join(HERE, "fit_fs_out.pkl"), "rb"))
LM = pickle.load(open(os.path.join(HERE, "length_markov_out.pkl"), "rb"))
rows = []
for line in open(sys.argv[1], encoding="utf-8"):
    r = json.loads(line)
    if r.get("sc") == 100 and r.get("surf") in AP.SURFS and r.get("tour") in ("ATP", "WTA"):
        rows.append(r)
rows.sort(key=lambda r: (r["ts"], r["e"]))
picks = [i for i, x in enumerate(recs) if x["ts"] >= 1767225600 and x["surf"] in ("Hard", "Clay")
         and x["FSIN"] and x["FSIN"] > 0][::3000][:10]
rp, j, worst = AP.Replay(), 0, 0.0
for i in sorted(picks, key=lambda k: recs[k]["ts"]):
    x = recs[i]
    while j < len(rows) and (rows[j]["ts"], rows[j]["e"]) < (x["ts"], -1):
        rp.update(rows[j])
        j += 1
    AP._state["ratings"] = rp.package(x["ts"])
    real = AP.time.time
    AP.time.time = lambda ts=x["ts"]: ts
    try:
        out = AP.project(x["srv"], x["ret"], x["surf"], x["tour"], indoor=bool(x["ind"]), tournament=x["t"],
                         elevation_m=x["elev"], p_win=(x["p_win"] if x["p_win"] is not None else 0.5),
                         best_of_5=bool(x["bo5"]))
    finally:
        AP.time.time = real
    rel = out["aces_per_service_point"] / fo["rate_pt"][i] - 1.0
    worst = max(worst, abs(rel))
    print(f"{x['day']} {x['surf']} ind={x['ind']} | first-serve % study {fo['qio'][i]:.4f} prod {out['first_serve_pct']:.4f} | "
          f"aces/1st-in study {fo['rio'][i]:.4f} prod {out['server_aces_per_first_serve_in']:.4f} | returner study "
          f"{fo['fr'][i]:.3f} prod {out['returner_aces_allowed']:.3f} | rate study {fo['rate_pt'][i]:.5f} prod "
          f"{out['aces_per_service_point']:.5f} ({rel:+.1e}) | basis {out['basis']}")
    print(f"    hold study {LM['h_S'][i]:.4f} prod {out['hold_server']:.4f} | opp {LM['h_R'][i]:.4f} prod {out['hold_opponent']:.4f} | "
          f"break service games study {LM['E_SG_break'][i]:.3f} prod {out['expected_service_games_from_breaks']:.3f} | "
          f"service points study {LM['ESP']['LEN4'][i]:.2f} prod {out['expected_service_points']:.2f}")
print(f"worst relative difference in the rate: {worst:.2e}")
