"""WTA break rates by level, surface, season; the joint (opponent-adjusted) rate's bias by level cell;
between-event dispersion at WTA 125 / ITF level. Walk-forward records (every number from before its match)."""
import pickle, math, collections, bisect, datetime as dt
import numpy as np
recs = pickle.load(open("records_h365_1127.pkl", "rb"))
W = (-0.6087466, 1.0235034, 1.0733207, 0.5684477, 0.2195588)
K1, K2, K3 = 30.0, 300.0, 300.0
def factor(r, pre):
    bA, eA, nA = r.get(f"{pre}_All", [0, 0, 0])
    surf, io = r.get("surf"), r.get("io")
    bS, eS, _ = r.get(f"{pre}_{surf}", [0, 0, 0]) if surf in ("Hard", "Clay", "Grass") else (0, 0, 0)
    fA = (bA + K1) / (eA + K1)
    fS = (bS + K2 * fA) / (eS + K2)
    if surf == "Hard" and io:
        bI, eI, _ = r.get(f"{pre}_{io}", [0, 0, 0])
        return (bI + K3 * fS) / (eI + K3), nA
    return fS, nA
def rate(r):
    fr, nr = factor(r, "jr"); fs, ns = factor(r, "js")
    if nr <= 0 or ns <= 0:
        return None
    k = r["io"] if r.get("io") in r["mu"] else (r["surf"] if r.get("surf") in r["mu"] else "All")
    return math.exp(W[0] + W[1] * math.log(max(fr, .05)) + W[2] * math.log(max(fs, .05))
                    + W[3] * math.log(r["mu"][k]) + W[4] * (r["tour"] == "WTA"))
def lvl(c, ev):
    n = sum(c); return (2.0 * c[2] + c[1]) / n if n else float(ev)
wta = [r for r in recs if r["tour"] == "WTA" and not r["bo5"]]
print("WTA best-of-3 records:", len(wta), collections.Counter(r["cat"] for r in wta))
for r in wta:
    r["_rate"] = rate(r)
    r["_lr"] = lvl(r["lv_r"], r["lv_ev"]) if sum(r["lv_r"]) >= 5 else None
    r["_ls"] = lvl(r["lv_s"], r["lv_ev"]) if sum(r["lv_s"]) >= 5 else None
    r["_cvc"] = r["_lr"] is not None and r["_ls"] is not None and r["_lr"] < 1.5 and r["_ls"] < 1.5
    r["_ym"] = r["day"][:7]
print("\n== raw breaks per return game by category x surface (2025-01..2026-11)")
g = collections.defaultdict(lambda: [0.0, 0.0, 0])
for r in wta:
    if r["day"] < "2025-01-01": continue
    for key in ((r["cat"], r["surf"]), (r["cat"], "All")):
        g[key][0] += r["B"]; g[key][1] += r["RG"]; g[key][2] += 1
for k in sorted(g, key=str):
    b, rg, n = g[k]
    print(f"  {k[0]:10} {str(k[1]):6} n={n:6}  breaks/RG {b/rg:.4f}  breaks/match {b/n:.2f}  RG/match {rg/n:.2f}")
print("\n== joint rate bias (actual / predicted breaks) by cell, 2025-07..2026-11")
def bias(sel, label):
    sel = [r for r in sel if r["_rate"] is not None]
    if not sel: return
    B = sum(r["B"] for r in sel); P = sum(r["_rate"] * r["RG"] for r in sel)
    print(f"  {label:42} n={len(sel):6}  actual/pred {B/P:.3f}  breaks/match {B/len(sel):.2f}")
recent = [r for r in wta if r["day"] >= "2025-07-01"]
for c in ("WTA", "WTA 125", "ITF Women"):
    for s in ("Hard", "Clay", "Grass", None):
        sel = [r for r in recent if r["cat"] == c and (s is None or r["surf"] == s)]
        bias(sel, f"{c} {s or 'all'}")
bias([r for r in recent if r["_cvc"]], "C-v-C (players <1.5, any event)")
bias([r for r in recent if r["_cvc"] and r["cat"] == "WTA 125"], "C-v-C at WTA 125 events")
bias([r for r in recent if r["_cvc"] and r["cat"] == "WTA"], "C-v-C at tour events (qualifying etc.)")
bias([r for r in recent if not r["_cvc"] and r["cat"] == "WTA 125"], "not C-v-C at WTA 125 events")
print("\n== by month, WTA 125 + C-v-C (actual/pred)")
for ym in sorted({r["_ym"] for r in recent}):
    sel = [r for r in recent if r["_ym"] == ym and r["_rate"] is not None]
    a = [r for r in sel if r["cat"] == "WTA 125"]; b = [r for r in sel if r["_cvc"]]; t = [r for r in sel if r["cat"] == "WTA" and not r["_cvc"]]
    f = lambda s: (sum(r["B"] for r in s) / sum(r["_rate"] * r["RG"] for r in s)) if s else float("nan")
    print(f"  {ym}  WTA125 n={len(a):4} {f(a):.3f} | C-v-C n={len(b):5} {f(b):.3f} | tour non-CvC n={len(t):4} {f(t):.3f}")
