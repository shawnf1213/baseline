"""Challenger-v-Challenger calibration, walk-forward on every graded priced play
(11/24, operator: "challenger vs challenger matches for end of the year ...
calibrated specifically for challenger vs challenger matchups when detected
even during qualifying rounds for main tour tournaments").

DETECTION (by the players, never the event): both players' 365-day level
(tour 2 / Challenger 1 / ITF 0, every result in the corpus — what the
level-calibrated Elo reads) below LMAX, each with >= 5 matches in the window.
A qualifying round at a tour event between two such players is C-v-C.

CALIBRATION (outcome-based, C-v-C plays only, refitted as each play is priced
from C-v-C plays of the SAME model version graded before it, trailing WINDOW
days, priors as src/calibration):
  mixture props (BP, PTGW, FS): Platt on logit P(over)   (calibration._platt_fit)
  mean-lean props (TG, Aces, DF): P(over) = sigmoid(c + b x (projection - line)),
      priors c ~ N(0, 0.5^2), b ~ N(0, 0.3^2) per unit — no skill unless shown
Scored per model version (never pooled): live lean vs calibrated lean."""
import bisect
import collections
import json
import math
import sys

sys.path.insert(0, r"E:\baseline\backend")
from src import calibration as CAL  # noqa: E402

LMAX = float(sys.argv[1]) if len(sys.argv) > 1 else 1.5
WINDOW = float(sys.argv[2]) if len(sys.argv) > 2 else 45.0
MIN_N = 20
LEV = {"ATP": 2, "WTA": 2, "Challenger": 1, "WTA 125": 1, "ITF Men": 0, "ITF Women": 0}
MIX = ("Break Points Won", "Player Total Games Won", "Fantasy Score")

corpus = json.load(open("corpus.json", encoding="utf-8"))
hist = collections.defaultdict(list)
cat_of = {}
for m in corpus:
    cat_of[m["e"]] = m.get("cat")
    lv = LEV.get(m.get("cat"))
    if lv is None or not m.get("ts"):
        continue
    for pid in (m.get("h"), m.get("a")):
        if pid is not None:
            hist[str(pid)].append((float(m["ts"]), lv))
for v in hist.values():
    v.sort()


def level(pid, ts):
    v = hist.get(str(pid)) or []
    lo, hi = bisect.bisect_left(v, (ts - 365 * 86400, -1)), bisect.bisect_left(v, (ts, -1))
    xs = [x for _, x in v[lo:hi]]
    return (sum(xs) / len(xs)) if len(xs) >= 5 else None


def fit_gap(rows):
    """posterior mode of P(over) = sig(c + b gap), priors c~N(0,.5^2), b~N(0,.3^2)."""
    sc, sb = 0.5, 0.3
    c = b = 0.0
    for _ in range(50):
        gc, gb = -c / sc ** 2, -b / sb ** 2
        icc, ibb, icb = 1 / sc ** 2, 1 / sb ** 2, 0.0
        for x, y in rows:
            mu = 1 / (1 + math.exp(-(c + b * x)))
            gc += y - mu
            gb += (y - mu) * x
            w = mu * (1 - mu)
            icc += w
            ibb += w * x * x
            icb += w * x
        det = icc * ibb - icb * icb
        dc, db = (ibb * gc - icb * gb) / det, (icc * gb - icb * gc) / det
        c, b = c + dc, b + db
        if abs(dc) + abs(db) < 1e-9:
            break
    return c, b


plays = []
for r in json.load(open("priced_plays.json", encoding="utf-8")):
    if r.get("status") != "graded" or r.get("actual") is None or not r.get("start_ts"):
        continue
    act, line = float(r["actual"]), float(r["line"])
    if act == line:
        continue
    lp, lo = level(r["player_id"], r["start_ts"]), level(r["opponent_id"], r["start_ts"])
    cvc = lp is not None and lo is not None and lp < LMAX and lo < LMAX
    gap = float(r["final"]) - line
    po = r.get("p_over")
    plays.append(dict(prop=r["prop_type"], ver=r.get("model_version"), tour=r.get("tour"), cvc=cvc,
                      ev=cat_of.get(r["event_id"]), lp=lp, lo=lo, ts=float(r["start_ts"]),
                      priced=float(r.get("priced_at") or r["start_ts"]), graded=float(r.get("graded_at") or 1e12),
                      y=1.0 if act > line else 0.0, gap=gap, po=(float(po) if po is not None else None)))
print(f"graded plays {len(plays)}; C-v-C (both 365-day levels < {LMAX}) {sum(p['cvc'] for p in plays)}")
print("C-v-C by event category:", dict(collections.Counter(p["ev"] for p in plays if p["cvc"])))
print("non-C-v-C at Challenger/125 events:", sum(1 for p in plays if not p["cvc"] and p["ev"] in ("Challenger", "WTA 125")),
      "| C-v-C at tour events (qualifying etc.):", sum(1 for p in plays if p["cvc"] and p["ev"] in ("ATP", "WTA")))

# walk-forward
for p in plays:
    p["pc"] = None
by_key = collections.defaultdict(list)
for p in plays:
    if p["cvc"]:
        by_key[(p["prop"], p["ver"], p["tour"] if p["prop"] == "Break Points Won" else "")].append(p)
for key, rows in by_key.items():
    prop = key[0]
    rows.sort(key=lambda p: p["priced"])
    for i, p in enumerate(rows):
        train = [q for q in rows if q["graded"] < p["priced"] and q["graded"] >= p["priced"] - WINDOW * 86400]
        if len(train) < MIN_N:
            continue
        if prop in MIX and p["po"] is not None:
            m = CAL._platt_fit([(min(max(q["po"], 1e-4), 1 - 1e-4), q["y"]) for q in train if q["po"] is not None])
            p["pc"] = CAL._sig(m["c"] + m["b"] * CAL._logit(min(max(p["po"], 1e-4), 1 - 1e-4)))
        elif prop not in MIX:
            c, b = fit_gap([(q["gap"], q["y"]) for q in train])
            p["pc"] = 1 / (1 + math.exp(-(c + b * p["gap"])))


def report(sel, label):
    sel = [p for p in sel if p["pc"] is not None]
    if not sel:
        return
    y = [p["y"] for p in sel]
    live_side = [((p["po"] >= 0.5) if p["po"] is not None else (p["gap"] > 0)) for p in sel]
    cal_side = [p["pc"] >= 0.5 for p in sel]
    hit_l = sum((s and yy == 1) or (not s and yy == 0) for s, yy in zip(live_side, y)) / len(sel)
    hit_c = sum((s and yy == 1) or (not s and yy == 0) for s, yy in zip(cal_side, y)) / len(sel)
    msg = f"{label:44} n={len(sel):4} over-rate {sum(y) / len(y):.3f} | live hit {hit_l:.3f}"
    if all(p["po"] is not None for p in sel):
        bl = sum((p["po"] - p["y"]) ** 2 for p in sel) / len(sel)
        msg += f" Brier {bl:.4f} meanP {sum(p['po'] for p in sel) / len(sel):.3f}"
    bc = sum((p["pc"] - p["y"]) ** 2 for p in sel) / len(sel)
    msg += f" | calibrated hit {hit_c:.3f} Brier {bc:.4f} meanP {sum(p['pc'] for p in sel) / len(sel):.3f}"
    # the confident tail (what a board would take): P(side) >= 0.60
    def tail(key_p):
        t = [(max(pp, 1 - pp), (pp >= .5) == (p["y"] == 1)) for p, pp in key_p if max(pp, 1 - pp) >= 0.60]
        return (len(t), (sum(h for _, h in t) / len(t)) if t else float("nan"))
    if all(p["po"] is not None for p in sel):
        nl, hl = tail([(p, p["po"]) for p in sel])
        msg += f" | P(side)>=.60 live {nl} @ {hl:.3f}"
    nc, hc = tail([(p, p["pc"]) for p in sel])
    msg += f" cal {nc} @ {hc:.3f}"
    print(msg)


for ver in sorted({p["ver"] for p in plays}, key=str, reverse=True):
    vs = [p for p in plays if p["ver"] == ver and p["cvc"] and p["pc"] is not None]
    if not vs:
        continue
    print(f"\n== {ver} (C-v-C plays with a fit)")
    for prop in ("Total Games", "Fantasy Score", "Player Total Games Won", "Break Points Won", "Aces", "Double Faults"):
        report([p for p in vs if p["prop"] == prop], prop)
        if prop == "Break Points Won":
            for t in ("ATP", "WTA"):
                report([p for p in vs if p["prop"] == prop and p["tour"] == t], f"  {prop} {t}")
