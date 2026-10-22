"""Choose the shipped form: variants that need no event level (the board
does not always know it) against the event-level ones, all on the ROLLING
365-day refit; then the posted picks scored with the chosen rolling fit.
usage: python winprob_pick.py <record_full.json>"""
import collections
import json
import os
import pickle
import re
import sys
import unicodedata
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
rec = pickle.load(open(os.path.join(HERE, "winprob_records.pkl"), "rb"))["rec"]
SPLIT = 1767225600
WINDOW = 365 * 86400


def logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def sig(z):
    return 1.0 / (1.0 + np.exp(-z))


def lvl_score(c, ev):
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else float(ev)


def lvl_major(c, ev):
    n = sum(c)
    return max((2, 1, 0), key=lambda k: (c[k], k)) if n else ev


P = np.array([x["p"] for x in rec], float)
Y = np.array([x["y"] for x in rec])
TS = np.array([x["ts"] for x in rec])
TOUR = np.array([x["tour"] for x in rec])
EV = np.array([x["lv"] for x in rec])
SC = np.array([x["sc"] for x in rec])
LH = np.array([lvl_score(x["ch"], x["lv"]) for x in rec])
LA = np.array([lvl_score(x["ca"], x["lv"]) for x in rec])
DL = LH - LA
MH = np.array([lvl_major(x["ch"], x["lv"]) for x in rec])
MA = np.array([lvl_major(x["ca"], x["lv"]) for x in rec])
X = logit(P)
LMAX = np.maximum(LH, LA)                     # the higher side's level: how "tour" the match is


def F(kind, m):
    x, dl, ev, lm = X[m], DL[m], EV[m], LMAX[m]
    if kind == "gap":
        return np.c_[x, dl]
    if kind == "gap_sq":
        return np.c_[x, dl, dl * np.abs(dl)]
    if kind == "lvslope_gap_sq":           # slope varies with the match's level, no event needed
        return np.c_[x, x * lm, dl, dl * np.abs(dl)]
    if kind == "lvslope_tanh":             # THE SHIPPED FORM (monotone in the level gap)
        return np.c_[x, x * lm, np.tanh(dl)]
    if kind == "evslope_gap_sq":
        return np.c_[x * (ev == 2), x * (ev == 1), x * (ev == 0), dl, dl * np.abs(dl)]
    raise KeyError(kind)


KINDS = ("gap", "gap_sq", "lvslope_gap_sq", "evslope_gap_sq", "lvslope_tanh")


def fit(Fm, y, l2=1.0):
    w = np.zeros(Fm.shape[1])
    prior = np.zeros_like(w)
    prior[0] = 1.0
    w[:] = prior
    for _ in range(60):
        p = sig(Fm @ w)
        g = Fm.T @ (p - y) + l2 * (w - prior)
        H = (Fm * (p * (1 - p))[:, None]).T @ Fm + l2 * np.eye(len(w))
        s = np.linalg.solve(H, g)
        w -= s
        if np.abs(s).max() < 1e-10:
            break
    return w


def ll(p, y):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


hold = (TS >= SPLIT) & (SC == 100)
pred = {k: np.full(len(rec), np.nan) for k in KINDS}
months = sorted({datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m") for t in TS[hold]})
last_w = {}
for mo in months:
    y_, mm = int(mo[:4]), int(mo[5:])
    m0 = int(datetime(y_, mm, 1, tzinfo=timezone.utc).timestamp())
    m1 = int(datetime(y_ + (mm == 12), mm % 12 + 1, 1, tzinfo=timezone.utc).timestamp())
    tr = (TS >= m0 - WINDOW) & (TS < m0) & (SC == 100)
    tgt = (TS >= m0) & (TS < m1)              # every match of the month (picks may be retirements-free)
    for k in KINDS:
        for t in ("ATP", "WTA"):
            w = fit(F(k, tr & (TOUR == t)), Y[tr & (TOUR == t)])
            last_w[(k, t)] = w
            m = tgt & (TOUR == t)
            pred[k][m] = sig(F(k, m) @ w)

print("ROLLING refit, holdout 2026 log loss")
for t in ("ATP", "WTA"):
    s = hold & (TOUR == t)
    print(f"  {t} raw {ll(P[s], Y[s]):.4f} | " + " | ".join(f"{k} {ll(pred[k][s], Y[s]):.4f}" for k in KINDS))
print("by matchup (higher side's view): actual | raw | " + " | ".join(KINDS))
for t in ("ATP", "WTA"):
    for hi, lo in ((2, 2), (2, 1), (2, 0), (1, 1), (1, 0), (0, 0)):
        s1 = hold & (TOUR == t) & (MH == hi) & (MA == lo)
        s2 = hold & (TOUR == t) & (MH == lo) & (MA == hi) if hi != lo else np.zeros(len(rec), bool)
        n = s1.sum() + s2.sum()
        if n < 60:
            continue
        yv = np.r_[Y[s1], 1 - Y[s2]]
        cells = [f"{np.r_[P[s1], 1 - P[s2]].mean():.3f}/{ll(np.r_[P[s1], 1 - P[s2]], yv):.4f}"]
        for k in KINDS:
            v = np.r_[pred[k][s1], 1 - pred[k][s2]]
            cells.append(f"{v.mean():.3f}/{ll(v, yv):.4f}")
        print(f"  {t} {hi}v{lo} n={n:6} {yv.mean():.3f} | " + " | ".join(cells))
print("latest monthly fit (the 365 days before October 2026):")
for (k, t), w in sorted(last_w.items()):
    print(f"  {k:16} {t}: {np.round(w, 4).tolist()}")


# ── posted picks ─────────────────────────────────────────────────────────────
def _norm(s):
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", " ", s.lower()).strip()


def _key(name):
    parts = _norm(name).split()
    return (parts[-1] + " " + parts[0][0]) if len(parts) >= 2 else (parts[0] if parts else "")


by_pair = collections.defaultdict(list)
for i, x in enumerate(rec):
    if x["ts"] >= SPLIT:
        by_pair[frozenset((_key(x["hn"]), _key(x["an"])))].append(i)
seen = {}
for p in json.load(open(sys.argv[1], encoding="utf8")).get("picks") or []:
    mi = p.get("model_inputs")
    try:
        mi = json.loads(mi) if isinstance(mi, str) else (mi or {})
    except Exception:  # noqa: BLE001
        mi = {}
    if not isinstance(mi, dict) or not isinstance(mi.get("model_wp"), (int, float)):
        continue
    mw, kw = mi["model_wp"], mi.get("market_wp")
    mw = mw / 100.0 if mw > 1 else mw
    kw = (kw / 100.0 if kw > 1 else kw) if isinstance(kw, (int, float)) else np.nan
    pday = (p.get("generated_at") or "")[:10]
    best = None
    for i in by_pair.get(frozenset((_key(p["player"]), _key(p["opponent"]))), []):
        dd = abs((datetime.strptime(rec[i]["day"], "%Y-%m-%d") - datetime.strptime(pday, "%Y-%m-%d")).days)
        if dd <= 2 and (best is None or rec[i]["day"] >= rec[best]["day"]):
            best = i
    if best is None or rec[best]["sc"] != 100:
        continue
    seen.setdefault(rec[best]["e"], (best, _key(p["player"]) == _key(rec[best]["hn"]), mw, kw,
                                     p.get("model_version") or "?"))
idx = np.array([v[0] for v in seen.values()])
home = np.array([v[1] for v in seen.values()])
MW = np.array([v[2] for v in seen.values()])
KW = np.array([v[3] for v in seen.values()])
VER = np.array([v[4] for v in seen.values()])
yy = np.where(home, Y[idx], 1 - Y[idx])
cand = {"production model share": MW, "raw Elo": np.where(home, P[idx], 1 - P[idx])}
for k in KINDS:
    cand[k] = np.where(home, pred[k][idx], 1 - pred[k][idx])
hm = np.isfinite(KW)
print(f"\nPOSTED PICKS per match: {len(idx)} ({hm.sum()} with a market read) | versions "
      f"{collections.Counter(VER).most_common()}")
print(f"  market alone: LL {ll(KW[hm], yy[hm]):.4f}")
for k, v in cand.items():
    print(f"  {k:24} alone LL {ll(v, yy):.4f} | 0.7 market + 0.3 it: LL {ll(0.7 * KW[hm] + 0.3 * v[hm], yy[hm]):.4f}")
cross = np.array([MH[i] != MA[i] for i in idx])
print(f"  cross-level: {cross.sum()} matches")
for k, v in cand.items():
    c = cross & hm
    print(f"    {k:24} alone LL {ll(v[cross], yy[cross]):.4f} | blend LL "
          f"{ll(0.7 * KW[c] + 0.3 * v[c], yy[c]):.4f}")
# per model version (never pooled for a decision; the counts say how thin each is)
for ver in sorted(set(VER)):
    s = (VER == ver) & hm
    if s.sum() < 15:
        continue
    print(f"  version {ver} (n {s.sum()}): blend LL model share {ll(0.7 * KW[s] + 0.3 * MW[s], yy[s]):.4f} | "
          f"shipped {ll(0.7 * KW[s] + 0.3 * cand['lvslope_tanh'][s], yy[s]):.4f} | market {ll(KW[s], yy[s]):.4f}")
json.dump({f"{k}|{t}": w.tolist() for (k, t), w in last_w.items()},
          open(os.path.join(HERE, "winprob_latest_fit.json"), "w"), indent=1)
