"""Break Points Won: current live mixture vs the fix, on production's own
logged numbers (out of sample: the fix's constants come from corpus matches
before 2026-07-01; every logged row is from 2026-09-01 on).

  pp      every graded priced play 10/18-11/02 (selection-free) — PRIMARY
  posted  posted picks 09/01-11/02 whose logged numbers the current code
          reproduces (selected by an older model) — secondary

Variants (each scored against the same rows):
  live        props.bp_scenario_mixture on the live level (what shipped)
  elastic     the fitted scenario model on the SAME live level
  joint       live scaling on the opponent-adjusted level (src/bp_points) for both tours
  fix         the fitted scenario model on the opponent-adjusted level (falls back
              to the live level when a side has no statistics) — the candidate

usage: python backtest_bp.py <stat_corpus.jsonl>
"""
import pickle
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta

from bpdata import *
import elastic_model as EM

utf8()
HERE = os.path.dirname(os.path.abspath(__file__))
rows = build()

# ── the opponent-adjusted level for every logged row, from the walk-forward replay
LVL, BYID = {}, defaultdict(list)
for tour in ("ATP", "WTA"):
    for r in pickle.load(open(os.path.join(HERE, f"{tour.lower()}_level_records.pkl"), "rb")):
        if r["level"]:
            LVL[(r["e"], r["R"])] = r["level"]
            BYID[r["R"]].append((r["day"], r["level"], r["S"], r["e"]))


def _norm(s):
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", " ", s.lower()).split()


def _key(name):
    p = _norm(name)
    return (p[-1] + " " + p[0][0]) if len(p) >= 2 else (p[0] if p else "")


IDS = defaultdict(set)
for line in open(sys.argv[1], encoding="utf-8"):
    x = json.loads(line)
    if x.get("tour") in ("ATP", "WTA"):
        IDS[_key(x.get("hn"))].add(x["h"])
        IDS[_key(x.get("an"))].add(x["a"])

matched = defaultdict(int)
for r in rows:
    r["jl"] = None
    if r["src"] == "pp":
        r["jl"] = LVL.get((r["event_id"], r["player_id"]))
    else:
        best = None
        for pid in IDS.get(_key(r["player"]), ()):
            for day, lv, S, e in BYID.get(pid, ()):
                dd = (datetime.strptime(day, "%Y-%m-%d").date() - r["d"]).days
                if -1 <= dd <= 3 and (best is None or abs(dd) < best[0]):
                    best = (abs(dd), lv)
        if best:
            r["jl"] = best[1]
    matched[(r["src"], r["tour"], r["jl"] is not None)] += 1
print("opponent-adjusted level found:", dict(matched))

for r in rows:
    lv_live = r["base"] / pop(r["tour"], r["fmt"])
    r["lv_live"] = lv_live
    lv_fix = r["jl"] if r["jl"] else lv_live
    L = EM.live(r["ps"], r["line"], lv_live, r["tour"], r["fmt"])
    r["m"] = {
        "live": (L["p_over"], L["fair"], L["mixture_mean"]),
        "elastic": (EM.mixture(r["ps"], r["line"], lv_live, r["tour"], r["fmt"])["p_over"],
                    EM.fair(r["ps"], lv_live, r["tour"], r["fmt"]),
                    EM.mixture(r["ps"], r["line"], lv_live, r["tour"], r["fmt"])["mixture_mean"]),
    }
    J = EM.live(r["ps"], r["line"], lv_fix, r["tour"], r["fmt"])
    r["m"]["joint"] = (J["p_over"], J["fair"], J["mixture_mean"])
    F = EM.mixture(r["ps"], r["line"], lv_fix, r["tour"], r["fmt"])
    r["m"]["fix"] = (F["p_over"], EM.fair(r["ps"], lv_fix, r["tour"], r["fmt"]), F["mixture_mean"])
    for v in ("G", "A", "P"):
        for tag, lv in (("", lv_live), ("_j", lv_fix)):
            M = EM.mixture(r["ps"], r["line"], lv, r["tour"], r["fmt"], variant=v)
            r["m"][f"{v}{tag}"] = (M["p_over"], EM.fair(r["ps"], lv, r["tour"], r["fmt"], variant=v), M["mixture_mean"])
    # per-tour candidates chosen on the corpus VALIDATION window (07-01..10-17):
    # ATP refit means on the live scaling ("A"), WTA the p-conditioned elastic model ("P")
    r["m"]["cand"] = r["m"]["A"] if r["tour"] == "ATP" else r["m"]["P"]
    r["m"]["cand_j"] = r["m"]["A_j"] if r["tour"] == "ATP" else r["m"]["P_j"]
    # WHAT SHIPS (props.BP_SCEN_ELASTIC, default tours WTA): the WTA on the
    # p-conditioned elastic model at the live level, the ATP untouched
    r["m"]["ship"] = r["m"]["live"] if r["tour"] == "ATP" else r["m"]["P"]

# sanity: live recomputation reproduces the logged numbers on pp rows
dif = [abs(r["m"]["live"][0] - r["po"]) for r in rows if r["src"] == "pp"]
print(f"pp live P(over) recomputed vs logged: max |diff| {max(dif):.4f}")


def metrics(rs, k):
    n = len(rs)
    if not n:
        return None
    po = [r["m"][k][0] for r in rs]
    fa = [r["m"][k][1] for r in rs]
    mm = [r["m"][k][2] for r in rs]
    y = [1.0 if r["act"] > r["line"] else 0.0 for r in rs]
    lean = ["OVER" if p > 0.5 else "UNDER" for p in po]
    h = [hit(l, r["line"], r["act"]) for l, r in zip(lean, rs)]
    hh = [x for x in h if x is not None]
    brier = mean([(p - t) ** 2 for p, t in zip(po, y)])
    ll = -mean([t * math.log(max(1e-4, p)) + (1 - t) * math.log(max(1e-4, 1 - p)) for p, t in zip(po, y)])
    return {"n": n, "w": sum(hh), "l": len(hh) - sum(hh), "hit": (sum(hh) / len(hh)) if hh else float("nan"),
            "me": mean([f - r["act"] for f, r in zip(fa, rs)]), "mae": mean([abs(f - r["act"]) for f, r in zip(fa, rs)]),
            "me_mean": mean([m - r["act"] for m, r in zip(mm, rs)]),
            "brier": brier, "ll": ll, "po": mean(po), "y": mean(y),
            "n_over": sum(1 for l in lean if l == "OVER")}


def line(label, m):
    if not m:
        return f"  {label:34} -"
    return (f"  {label:34} n={m['n']:3} hit {m['w']:>3}-{m['l']:<3} {100 * m['hit']:5.1f}% | fair-act ME {m['me']:+.2f} MAE {m['mae']:.2f}"
            f" | mean-act {m['me_mean']:+.2f} | Brier {m['brier']:.4f} LL {m['ll']:.4f} | P(over) {m['po']:.3f} vs {m['y']:.3f}"
            f" | OVER leans {m['n_over']}")


VARIANTS = ("live", "ship", "elastic", "G", "A", "P", "cand", "joint", "fix", "G_j", "A_j", "P_j", "cand_j")
REPORT = {}
for src in ("pp", "posted"):
    print("=" * 140)
    print(src.upper())
    for tour in ("ALL", "ATP", "WTA"):
        rs = [r for r in rows if r["src"] == src and (tour == "ALL" or r["tour"] == tour)]
        print(f" {tour}  (n={len(rs)})")
        for k in VARIANTS:
            m = metrics(rs, k)
            REPORT[(src, tour, "all", k)] = m
            print(line(k, m))
    # by each model's own lean
    print(" by the model's OWN lean:")
    for tour in ("ALL", "ATP", "WTA"):
        for lean in ("OVER", "UNDER"):
            for k in VARIANTS:
                rs = [r for r in rows if r["src"] == src and (tour == "ALL" or r["tour"] == tour)
                      and (("OVER" if r["m"][k][0] > 0.5 else "UNDER") == lean)]
                m = metrics(rs, k)
                REPORT[(src, tour, lean, k)] = m
                print(line(f"{tour} {lean} {k}", m))
    # P(side) band calibration
    print(" band calibration of P(side) (side = the model's lean):")
    for k in ("live", "ship"):
        bands = defaultdict(lambda: [0, 0, 0.0])
        for r in rows:
            if r["src"] != src:
                continue
            p = r["m"][k][0]
            side_over = p > 0.5
            ps = p if side_over else 1 - p
            h = hit("OVER" if side_over else "UNDER", r["line"], r["act"])
            if h is None:
                continue
            b = "50-55" if ps < .55 else "55-60" if ps < .6 else "60-65" if ps < .65 else "65+"
            bands[b][0] += h
            bands[b][1] += 1
            bands[b][2] += ps
        print(f"   {k:5}: " + "  ".join(f"{b}: {v[0]}/{v[1]} = {v[0] / v[1]:.3f} (claimed {v[2] / v[1]:.3f})"
                                       for b, v in sorted(bands.items())))

pickle.dump({"rows": rows, "report": REPORT}, open(os.path.join(HERE, "backtest_bp_out.pkl"), "wb"))
