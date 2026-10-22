"""Does src/ace_points reproduce the study? For sample 2026 holdout records:
replay the corpus with the PRODUCTION Replay up to the record's start, compare
its sums with the study's, then compare production project() with the study's
prediction (frozen params_final.json) on the same inputs."""
import json
import math
import os
import pickle
import sys

sys.path.insert(0, r"E:\baseline\backend")
from src import ace_points as AP  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS = sys.argv[1]
recs = pickle.load(open(os.path.join(HERE, "records_h180.pkl"), "rb"))
prm = json.load(open(os.path.join(HERE, "params_final.json")))
rows = []
for line in open(CORPUS, encoding="utf-8"):
    r = json.loads(line)
    if r.get("sc") == 100 and r.get("surf") in AP.SURFS and r.get("tour") in ("ATP", "WTA"):
        rows.append(r)
rows.sort(key=lambda r: (r["ts"], r["e"]))
picks = [i for i, x in enumerate(recs) if x["ts"] >= 1767225600 and x["surf"] in ("Hard", "Clay")
         and x["tk"] and x["p_win"] is not None][::4000][:8]
rp, j = AP.Replay(), 0
for i in sorted(picks, key=lambda k: recs[k]["ts"]):
    x = recs[i]
    while j < len(rows) and rows[j]["ts"] < x["ts"]:
        rp.update(rows[j])
        j += 1
    pkg = rp.package(x["ts"])
    AP._state["ratings"] = pkg
    real_time = AP.time.time
    AP.time.time = lambda ts=x["ts"]: ts
    try:
        out = AP.project(x["srv"], x["ret"], x["surf"], x["tour"], indoor=bool(x["ind"]), tournament=x["t"],
                         elevation_m=x["elev"], p_win=x["p_win"], best_of_5=bool(x["bo5"]))
    finally:
        AP.time.time = real_time
    s_all_prod = AP.Replay._get(rp.S, (x["srv"], "All"), x["ts"], 4)
    print(f"\n{x['name']} vs {x['ret']} | {x['day']} {x['t']} {x['surf']} ind={x['ind']} | actual {x['A']}")
    print(f"  server sums study {[round(v, 2) for v in x['s_all']]} prod {[round(v, 2) for v in s_all_prod]}")
    # the study's prediction with the frozen parameters, from the STUDY's sums
    K = prm["K"]
    pop = x["pop"]
    def mu(lv, fb):
        p = pop.get(lv) or [0] * 6
        return p[0] / p[1] if p[1] > 20000 else fb
    io = x["io"]
    mu_all = mu("All", 0.07 if x["tour"] == "ATP" else 0.035)
    mu_s = mu(x["surf"], mu_all)
    mu_io = mu(io, mu_s)
    ra = (x["s_all"][0] + K["K1"] * mu_all) / (x["s_all"][1] + K["K1"])
    rs = (x["s_s"][0] + K["K2"] * ra * mu_s / mu_all) / (x["s_s"][1] + K["K2"])
    rio = (x["s_io"][0] + K["K3"] * rs * mu_io / mu_s) / (x["s_io"][1] + K["K3"]) if x["surf"] == "Hard" else rs
    print(f"  server rate/pt study {rio:.5f} prod {out['server_rate_raw']:.5f} | returner study "
          f"{((x['r_s'][0] + K['Kr'] * ((x['r_all'][0] + K['Kr']) / (x['r_all'][1] + K['Kr']))) / (x['r_s'][1] + K['Kr'])):.4f} "
          f"prod {out['returner_aces_allowed']:.4f} | event study {((x['v'][0] + K['Kv']) / (x['v'][1] + K['Kv'])):.4f} "
          f"prod {out['event_factor']:.4f}")
    print(f"  production: {out['aces']:.3f} aces ({out['aces_per_service_point']:.5f}/pt x "
          f"{out['expected_service_points']:.1f} pts), DF {out['double_faults']:.2f}")
