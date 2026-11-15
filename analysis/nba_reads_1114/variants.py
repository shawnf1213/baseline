"""Structural variants of the NBA game terms, each scored against live on the
graded book lines (every book), by window: TRAIN (< SPLIT, where the term fits
were read) and TEST (>= SPLIT, untouched when the variants were chosen).

  H0  home: the player's own home/away split dropped; the league baseline only
      (+/-1.5% on scoring stats at home / away, nothing on rebounds / assists)
  H1  home: no venue term at all
  D5  defence at half strength (factor^0.5) on every stat
  H0D5  both
"""
import collections as C
import json
import math
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.argv = [sys.argv[0]]
RAW = os.getenv("NBAPP_RAW", r"D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94"
                             r"\scratchpad\status1114\nbapp_raw.json")
SPLIT = os.getenv("SPLIT", "2026-11-08")
K0, SD0 = 0.36, 0.15
DEC = json.load(open(os.path.join(HERE, "decomp.json"), encoding="utf-8"))
ODDS = json.load(open(os.path.join(HERE, "odds.json"), encoding="utf-8"))
home_of = C.defaultdict(set)
for g in ODDS.values():
    home_of[g["date"]].add(g["home"])
RAWROWS = json.load(open(RAW, encoding="utf-8"))["rows"]
ALIAS = {"GS": "GSW", "SA": "SAS", "NY": "NYK", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS", "PHO": "PHX", "BRK": "BKN"}
team_of = {}
for r in RAWROWS:
    team_of[(r.get("model_version"), r.get("slate_date"), r.get("player"), r.get("prop"))] = r.get("team")


def is_home(r):
    t = team_of.get((r["version"], r["slate"], r["player"], r["prop"]))
    t = ALIAS.get(str(t or "").upper(), str(t or "").upper())
    return t in home_of.get(r["slate"], set())


def ratio(r, variant):
    f_home = r["p_full"] / r["p_no_home"]
    f_def = r["p_full"] / r["p_no_def"]
    x = 1.0
    if variant in ("H0", "H0D5"):
        base = 0.015 if r["prop"] in ("pts", "fg3m") else 0.0
        x *= (1.0 + (base if is_home(r) else -base)) / f_home
    if variant == "H1":
        x *= 1.0 / f_home
    if variant in ("D5", "H0D5"):
        x *= f_def ** -0.5
    return x


def phi(v):
    return 0.5 * (1.0 + math.erf(v / math.sqrt(2.0)))


def fit_k(pairs):
    k = K0
    for _ in range(60):
        g = h = 0.0
        for z, y in pairs:
            q = 1.0 / (1.0 + math.exp(-k * z))
            g += (y - q) * z
            h -= q * (1 - q) * z * z
        g -= (k - K0) / SD0 ** 2
        h -= 1.0 / SD0 ** 2
        step = g / h
        k -= step
        if abs(step) < 1e-9:
            break
    return k


def score(lines, rat):
    res = []
    for r in lines:
        q = rat[(r["model_version"], r["slate_date"], r["player"], r["prop"])]
        pm = float(r["projection_mean"])
        mr = float(r["fair_line"]) / pm if pm > 0 else 1.0
        e, es = r.get("edge"), r.get("edge_sd")
        sd = abs(e) / es if (isinstance(e, (int, float)) and isinstance(es, (int, float)) and es > 0.02
                             and abs(e) > 0.05) else max(0.5, 0.35 * pm)
        fair, sdx = pm * q * mr, sd * q
        lean = "OVER" if fair > r["line"] else "UNDER"
        po = 1.0 - phi((r["line"] - fair) / sdx)
        ps = min(max(po if lean == "OVER" else 1 - po, 0.5 + 1e-6), 1 - 1e-6)
        if r["actual"] == r["line"]:
            continue
        y = 1 if ((r["actual"] > r["line"]) == (lean == "OVER")) else 0
        res.append({"slate": r["slate_date"], "z": math.log(ps / (1 - ps)), "y": y, "gap": abs(fair - r["line"]) / sdx})
    by = C.defaultdict(list)
    for x in res:
        by[x["slate"]].append(x)
    br = ll = 0.0
    for s, xs in by.items():
        k = fit_k([(x["z"], x["y"]) for t, ys in by.items() if t != s for x in ys])
        for x in xs:
            p = 1.0 / (1.0 + math.exp(-k * x["z"]))
            br += (p - x["y"]) ** 2
            ll += -(x["y"] * math.log(p) + (1 - x["y"]) * math.log(1 - p))
    n = len(res)
    g5 = [x["y"] for x in res if x["gap"] >= 0.5]
    g25 = [x["y"] for x in res if x["gap"] >= 0.25]
    return {"n": n, "hit": 100 * np.mean([x["y"] for x in res]), "brier": br / n, "ll": ll / n,
            "g25": (100 * np.mean(g25), len(g25)), "g5": (100 * np.mean(g5), len(g5))}


def mae(lines, rat):
    best = {}
    for r in lines:
        k = (r["slate_date"], r["player"], r["prop"])
        if k not in best or r.get("book") == "prizepicks":
            best[k] = r
    el = np.array([r["actual"] - r["projection_mean"] for r in best.values()])
    ec = np.array([r["actual"] - r["projection_mean"] * rat[(r["model_version"], r["slate_date"], r["player"], r["prop"])]
                   for r in best.values()])
    d = np.abs(ec) - np.abs(el)
    idx = np.random.default_rng(7).integers(0, len(d), size=(2000, len(d)))
    sims = d[idx].mean(axis=1)
    return np.abs(el).mean(), np.abs(ec).mean(), d.mean(), np.quantile(sims, .025), np.quantile(sims, .975), el.mean(), ec.mean()


keys = {(r["version"], r["slate"], r["player"], r["prop"]): r for r in DEC}
LINES = [r for r in RAWROWS if (r.get("model_version"), r.get("slate_date"), r.get("player"), r.get("prop")) in keys
         and r.get("status") == "graded"
         and all(isinstance(r.get(x), (int, float)) for x in ("actual", "projection_mean", "line", "fair_line"))]
print(f"lines {len(LINES)} (every book) on {len(keys)} decomposed player/prop/slates")
for window, sel in (("TRAIN", lambda r: r["slate_date"] < SPLIT), ("TEST", lambda r: r["slate_date"] >= SPLIT),
                    ("TEST 11.03 only", lambda r: r["slate_date"] >= SPLIT and r["model_version"] == "2026.11.03-calibrated"),
                    ("ALL 11.03", lambda r: r["model_version"] == "2026.11.03-calibrated")):
    ls = [r for r in LINES if sel(r)]
    live_rat = {k: 1.0 for k in keys}
    base = score(ls, live_rat)
    print(f"\n## {window}: n {base['n']}  LIVE hit {base['hit']:.2f}%  Brier {base['brier']:.4f}  LL {base['ll']:.4f}  "
          f"gap≥.25 {base['g25'][0]:.2f}% (n {base['g25'][1]})  gap≥.5 {base['g5'][0]:.2f}% (n {base['g5'][1]})")
    for v in ("H0", "H1", "D5", "H0D5"):
        rat = {k: ratio(r, v) for k, r in keys.items()}
        s = score(ls, rat)
        m = mae(ls, rat)
        print(f"  {v:5s} hit {s['hit']:.2f}%  Brier {s['brier']:.4f}  LL {s['ll']:.4f}  gap≥.25 {s['g25'][0]:.2f}% "
              f"(n {s['g25'][1]})  gap≥.5 {s['g5'][0]:.2f}% (n {s['g5'][1]}) | MAE {m[0]:.4f} → {m[1]:.4f} "
              f"(Δ {m[2]:+.4f} [{m[3]:+.4f}, {m[4]:+.4f}]) bias {m[5]:+.3f} → {m[6]:+.3f}")
