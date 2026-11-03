"""Selection-free test of the FULL Break Points Won mixture on the stat corpus:
every tour-level best-of-three player-match with a pre-match level, live
mixture vs the elastic fix, same win probability, same line.

  level    production's opponent-adjusted level (src/bp_points replay,
           level_replay.py) — the exact live ATP level since 10/22; for the
           WTA it is the candidate level (live WTA uses the C1-C6 chain,
           which cannot be replayed from the corpus).
  p_sel    walk-forward Elo (surface-blended, K = 250/(n+5)^0.4), logistic-
           recalibrated on matches before 2026-07-01 (the live p_sel is 0.7
           market + 0.3 Elo; the market is not in the corpus). Both arms use
           the same number.
  line     a book-like line built from neither model: floor(the returner's
           trailing-10 breaks mean) + 0.5, at least 5 prior matches.
  periods  train < 2026-07-01 (where the fix's constants were fitted) is
           reported but NOT counted; holdout 2026-07-01..10-17 and live
           window 10-18..11-02 are out of sample.

usage: python corpus_mixture_test.py <stat_corpus.jsonl>
"""
import json
import math
import os
import pickle
import sys
from collections import defaultdict, deque
from datetime import datetime, timezone

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import elastic_model as EM  # noqa: E402
from elastic_model import P  # noqa: E402

T_TRAIN_END = datetime(2026, 7, 1, tzinfo=timezone.utc).timestamp()
T_LIVE = datetime(2026, 10, 18, tzinfo=timezone.utc).timestamp()

# ── walk-forward Elo over every completed match in the corpus ────────────────
rows = []
for line in open(sys.argv[1], encoding="utf-8"):
    x = json.loads(line)
    if x.get("sc") != 100 or x.get("w") not in (1, 2) or x.get("tour") not in ("ATP", "WTA"):
        continue
    rows.append((x["ts"], x["e"], x["tour"], x["h"], x["a"], x["w"], x.get("surf")))
rows.sort()
R = defaultdict(lambda: 1500.0)
N = defaultdict(int)
PRE = {}
for ts, e, tour, h, a, w, surf in rows:
    def blend(pid):
        o, s = R[(tour, pid, "all")], R[(tour, pid, surf)]
        return 0.5 * o + 0.5 * s if N[(tour, pid, surf)] > 0 else o
    rh, ra = blend(h), blend(a)
    ph = 1.0 / (1.0 + 10 ** ((ra - rh) / 400.0))
    PRE[(e, h)] = ph
    PRE[(e, a)] = 1.0 - ph
    sh = 1.0 if w == 1 else 0.0
    for pid, s, p in ((h, sh, ph), (a, 1 - sh, 1 - ph)):
        for k in ("all", surf):
            key = (tour, pid, k)
            K = 250.0 / ((N[key] + 5) ** 0.4)
            R[key] += K * (s - p)
            N[key] += 1
print("elo replayed over", len(rows), "matches", flush=True)

recs = []
for tour in ("ATP", "WTA"):
    for r in pickle.load(open(os.path.join(HERE, f"{tour.lower()}_level_records.pkl"), "rb")):
        if r["level"] and (r["e"], r["R"]) in PRE:
            r["tour"] = tour
            r["p_elo"] = PRE[(r["e"], r["R"])]
            recs.append(r)
recs.sort(key=lambda r: (r["ts"], r["e"]))
# trailing-10 book-like line per returner (strictly before this match)
hist = defaultdict(lambda: deque(maxlen=10))
for r in recs:                                  # date order: the line uses earlier matches only
    h = hist[(r["tour"], r["R"])]
    r["line"] = (math.floor(sum(h) / len(h)) + 0.5) if len(h) >= 5 else None
    r["won"] = r["scen"] in ("S1", "S2")
    h.append(r["B"])

# logistic recalibration of Elo on train (per tour)
cal = {}
for tour in ("ATP", "WTA"):
    tr = [r for r in recs if r["tour"] == tour and r["ts"] < T_TRAIN_END]
    x = np.array([math.log(r["p_elo"] / (1 - r["p_elo"])) for r in tr])
    y = np.array([1.0 if r["won"] else 0.0 for r in tr])
    b = np.array([0.0, 1.0])
    X = np.c_[np.ones(len(x)), x]
    for _ in range(50):
        p = 1 / (1 + np.exp(-(X @ b)))
        step = np.linalg.solve((X * (p * (1 - p))[:, None]).T @ X, X.T @ (y - p))
        b += step
        if np.abs(step).max() < 1e-9:
            break
    cal[tour] = b
    print(f"{tour} Elo recalibration: a {b[0]:+.3f} slope {b[1]:.3f}")
for r in recs:
    a, s = cal[r["tour"]]
    z = math.log(r["p_elo"] / (1 - r["p_elo"]))
    r["ps"] = 1 / (1 + math.exp(-(a + s * z)))

ev = [r for r in recs if r["line"] is not None]
print("records with a line:", len(ev), flush=True)
THR = np.arange(0.5, 10.0, 1.0)


VARS = ("live", "full", "G", "A", "P")


def score(r):
    out = {}
    pop = P._BP_BASE_POP[r["tour"]]
    base = r["level"] * pop
    for k in VARS:
        if k == "live":
            po_at = lambda t: P.bp_scenario_mixture(r["ps"], t, base, r["tour"])
            fa = P.bp_fair_line(r["ps"], base, r["tour"])
        else:
            po_at = lambda t, k=k: EM.mixture(r["ps"], t, r["level"], r["tour"], variant=k)
            fa = EM.fair(r["ps"], r["level"], r["tour"], variant=k)
        m = po_at(r["line"])
        po, mm = m["p_over"], m["mixture_mean"]
        cdf = [1 - po_at(t)["p_over"] for t in THR]
        ind = [1.0 if r["B"] <= t else 0.0 for t in THR]
        rps = float(np.mean([(c - i) ** 2 for c, i in zip(cdf, ind)]))
        out[k] = (po, fa, mm, rps)
    return out


t0 = __import__("time").time()
for i, r in enumerate(ev):
    r["m"] = score(r)
print(f"scored in {__import__('time').time() - t0:.0f}s", flush=True)


def summarize(rs, k):
    y = np.array([1.0 if r["B"] > r["line"] else 0.0 for r in rs])
    po = np.array([r["m"][k][0] for r in rs])
    fa = np.array([r["m"][k][1] for r in rs])
    mm = np.array([r["m"][k][2] for r in rs])
    rps = np.array([r["m"][k][3] for r in rs])
    act = np.array([r["B"] for r in rs])
    lean_over = po > 0.5
    hitv = np.where(lean_over, y, 1 - y)
    return dict(n=len(rs), hit=hitv.mean(), n_over=int(lean_over.sum()),
                hit_over=hitv[lean_over].mean() if lean_over.any() else float("nan"),
                hit_under=hitv[~lean_over].mean() if (~lean_over).any() else float("nan"),
                me=(fa - act).mean(), mae=np.abs(fa - act).mean(), me_mean=(mm - act).mean(),
                brier=((po - y) ** 2).mean(), rps=rps.mean(), po=po.mean(), y=y.mean())


def show(label, rs):
    for k in VARS:
        s = summarize(rs, k)
        print(f"  {label:28} {k:4} n={s['n']:6} hit {100 * s['hit']:5.1f}% (OVER {s['n_over']:5} @ {100 * s['hit_over']:5.1f}%,"
              f" UNDER @ {100 * s['hit_under']:5.1f}%) | fair ME {s['me']:+.3f} MAE {s['mae']:.3f} | mean ME {s['me_mean']:+.3f}"
              f" | Brier {s['brier']:.4f} RPS {s['rps']:.4f} | P(over) {s['po']:.3f} vs {s['y']:.3f}")


RES = {}
for per, sel in (("train <07-01 (in-sample)", lambda r: r["ts"] < T_TRAIN_END),
                 ("holdout 07-01..10-17", lambda r: T_TRAIN_END <= r["ts"] < T_LIVE),
                 ("live window 10-18..11-02", lambda r: r["ts"] >= T_LIVE),
                 ("ALL OUT OF SAMPLE", lambda r: r["ts"] >= T_TRAIN_END)):
    print("=" * 150)
    print(per)
    for tour in ("ATP", "WTA"):
        rs = [r for r in ev if r["tour"] == tour and sel(r)]
        if not rs:
            continue
        show(f"{tour}", rs)
        # "would-be picks": the model is at least 5 points off 50%
        for k in VARS:
            sub = [r for r in rs if abs(r["m"][k][0] - 0.5) >= 0.05]
            s = summarize(sub, k) if sub else None
            if s:
                print(f"     {k:4} confident (|P-0.5|>=.05) n={s['n']:5} hit {100 * s['hit']:5.1f}% OVER {s['n_over']} @ {100 * s['hit_over']:5.1f}%"
                      f" UNDER @ {100 * s['hit_under']:5.1f}%")
        RES[(per, tour)] = {k: summarize(rs, k) for k in VARS}
pickle.dump({"RES": RES, "ev": [{k: r[k] for k in ("ts", "tour", "e", "R", "B", "line", "ps", "level", "scen", "ind", "m")}
                                for r in ev]}, open(os.path.join(HERE, "corpus_mixture_out.pkl"), "wb"))
