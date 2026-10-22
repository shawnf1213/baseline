"""Level program, step 1 (operator 2026-10-22): a match win probability that is
calibrated ACROSS levels.

The diagnosis (analysis/ace_points/level_diag.py, on the stat corpus): the
level-seeded Elo under-rates the higher-level side in every cross-level
matchup (ATP tour v Challenger 54% predicted / 62.5% actual) while same-level
matchups calibrate. This study measures it on the WHOLE results corpus — the
results the production ratings are built from — and fits the correction.

  1. replay the results with the production Elo code (src/elo: K schedule,
     surface blend, level seeds fitted from a flat replay of the TRAINING
     years only; no official rankings, so no rank seeds), recording each
     match's pre-match probability and each player's level mix over the 365
     days before it (tour = 2, Challenger / WTA 125 = 1, ITF = 0);
  2. fit recalibrations on matches before 2026-01-01, per tour;
  3. score 2026, never trained on: log loss, Brier, calibration by matchup;
  4. score the posted picks that logged the production model's win
     probability (model_inputs.model_wp): production model share vs Elo vs
     calibrated Elo, alone and in the production blend (0.7 market).

usage: python winprob_study.py <results_corpus.jsonl> <record_full.json> [elo_state.json]
"""
import collections
import json
import math
import os
import pickle
import re
import sys
import unicodedata
from datetime import datetime, timezone

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
from src.elo import Ratings, win_prob  # noqa: E402
from src.elo import seeding as SEEDING  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS, RECORD = sys.argv[1], sys.argv[2]
ELO_STATE = sys.argv[3] if len(sys.argv) > 3 else None
SPLIT = 1767225600                       # 2026-01-01 00:00 UTC
LV = {"ATP": 2, "WTA": 2, "Challenger": 1, "WTA 125": 1, "ITF Men": 0, "ITF Women": 0}
LV_NAME = {2: "tour", 1: "chall", 0: "itf"}
WINDOW = 365 * 86400


def logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def sig(z):
    return 1.0 / (1.0 + np.exp(-z))


# ── 1. load + replay ─────────────────────────────────────────────────────────
rows = []
for line in open(CORPUS, encoding="utf-8"):
    r = json.loads(line)
    if r.get("w") in (1, 2) and r.get("h") and r.get("a") and r.get("tour") in ("ATP", "WTA"):
        rows.append(r)
rows.sort(key=lambda r: (r["ts"] or 0, r["e"]))
print(f"results {len(rows)} | {rows[0]['day']} .. {rows[-1]['day']}")
print("by category", collections.Counter(r["cat"] for r in rows).most_common())


def upd(R, r):
    h, a = r["h"], r["a"]
    w_id, l_id = (h, a) if r["w"] == 1 else (a, h)
    w_nm, l_nm = (r["hn"], r["an"]) if r["w"] == 1 else (r["an"], r["hn"])
    R.update(w_id, l_id, r.get("surf"), int(r.get("ts") or 0), w_nm, l_nm, r.get("tour"), r.get("cat"))


flat = Ratings()
for r in rows:
    if r["ts"] < SPLIT:
        upd(flat, r)
seeds = SEEDING.fit(flat.players, {})
print("level seeds (train years):", seeds["levels"])
seed_fn = SEEDING.make_seed_fn(seeds, {}, SPLIT)


class Levels:
    """Per player: the levels of his/her matches in the trailing 365 days."""

    def __init__(self):
        self.q = collections.defaultdict(collections.deque)
        self.c = collections.defaultdict(lambda: [0, 0, 0])

    def read(self, pid, ts):
        q, c = self.q[pid], self.c[pid]
        while q and q[0][0] < ts - WINDOW:
            _, lv = q.popleft()
            c[lv] -= 1
        return list(c)

    def add(self, pid, ts, lv):
        self.q[pid].append((ts, lv))
        self.c[pid][lv] += 1


R = Ratings(seed_fn=seed_fn)
L = Levels()
rec = []
for r in rows:
    h, a, ts, cat, surf = r["h"], r["a"], int(r["ts"] or 0), r.get("cat"), r.get("surf")
    lv = LV.get(cat, 2)
    R._p(h, r["hn"], r["tour"], cat, ts)
    R._p(a, r["an"], r["tour"], cat, ts)
    rh, ra = R.rating(h, surf), R.rating(a, surf)
    ch, ca = L.read(h, ts), L.read(a, ts)
    rec.append({"e": r["e"], "ts": ts, "day": r["day"], "tour": r["tour"], "cat": cat, "lv": lv,
                "surf": surf, "sc": r.get("sc"), "h": h, "a": a, "hn": r["hn"], "an": r["an"],
                "y": 1.0 if r["w"] == 1 else 0.0, "p": win_prob(rh, ra),
                "nh": rh["n"], "na": ra["n"], "ch": ch, "ca": ca})
    upd(R, r)
    L.add(h, ts, lv)
    L.add(a, ts, lv)
print("replayed", len(rec))
pickle.dump({"rec": rec, "seeds": seeds}, open(os.path.join(HERE, "winprob_records.pkl"), "wb"))

# replication check against the stored production ratings
if ELO_STATE:
    st = json.load(open(ELO_STATE, encoding="utf-8"))
    prod = {int(x[0]): x for x in st.get("ratings") or []}
    d, d_est = [], []
    for pid, p in R.players.items():
        x = prod.get(int(pid))
        if x is None or x[2] is None:
            continue
        d.append(p["overall"] - x[2])
        if p["n"] >= 50:
            d_est.append(p["overall"] - x[2])
    d, d_est = np.array(d), np.array(d_est)
    print(f"\nREPLICATION vs production ratings: players {len(d)} | mean diff {d.mean():+.1f} | "
          f"median |diff| {np.median(np.abs(d)):.1f} | 90th pct |diff| {np.percentile(np.abs(d), 90):.1f}")
    print(f"  established (n>=50): {len(d_est)} | mean {d_est.mean():+.1f} | median |diff| "
          f"{np.median(np.abs(d_est)):.1f} | 90th pct {np.percentile(np.abs(d_est), 90):.1f}")
    print("  production meta:", {k: v for k, v in (st.get("elo_meta") or {}).items() if k != "seeding"})
    print("  production seeds:", ((st.get("elo_meta") or {}).get("seeding") or {}).get("levels"))

# ── 2. features ──────────────────────────────────────────────────────────────
P = np.array([x["p"] for x in rec], float)
Y = np.array([x["y"] for x in rec])
TS = np.array([x["ts"] for x in rec])
TOUR = np.array([x["tour"] for x in rec])
EVL = np.array([x["lv"] for x in rec])
SC = np.array([x["sc"] for x in rec])


def lvl_score(c, ev_lv):
    n = sum(c)
    return (2.0 * c[2] + 1.0 * c[1]) / n if n else float(ev_lv)


def lvl_major(c, ev_lv):
    n = sum(c)
    if not n:
        return ev_lv
    return max((2, 1, 0), key=lambda k: (c[k], k))


LH = np.array([lvl_score(x["ch"], x["lv"]) for x in rec])
LA = np.array([lvl_score(x["ca"], x["lv"]) for x in rec])
MH = np.array([lvl_major(x["ch"], x["lv"]) for x in rec])
MA = np.array([lvl_major(x["ca"], x["lv"]) for x in rec])
N365H = np.array([sum(x["ch"]) for x in rec])
N365A = np.array([sum(x["ca"]) for x in rec])
NMIN = np.minimum(np.array([x["nh"] for x in rec]), np.array([x["na"] for x in rec]))
X = logit(P)
DL = LH - LA
burn = TS.min() + 365 * 86400
train = (TS >= burn) & (TS < SPLIT) & (SC == 100)
hold = (TS >= SPLIT) & (SC == 100)
print(f"\ntrain {train.sum()} (from {datetime.fromtimestamp(burn, timezone.utc):%Y-%m-%d}) | holdout {hold.sum()}")


def fit_logit(F, y, l2=1e-3):
    """No-intercept logistic regression by Newton (features are antisymmetric
    in home/away, so P(a beats b) = 1 - P(b beats a) holds by construction)."""
    w = np.zeros(F.shape[1])
    w[0] = 1.0
    for _ in range(50):
        p = sig(F @ w)
        g = F.T @ (p - y) + l2 * (w - np.eye(F.shape[1])[0])
        H = (F * (p * (1 - p))[:, None]).T @ F + l2 * np.eye(F.shape[1])
        step = np.linalg.solve(H, g)
        w -= step
        if np.abs(step).max() < 1e-9:
            break
    return w


def feats(kind, m):
    x, dl = X[m], DL[m]
    ev = EVL[m]
    if kind == "M1 slope":
        return np.c_[x]
    if kind == "M2 slope + level gap":
        return np.c_[x, dl]
    if kind == "M3 + gap by event level":
        return np.c_[x, dl * (ev == 2), dl * (ev == 1), dl * (ev == 0)]
    if kind == "M4 M3 + gap x |gap|":
        return np.c_[x, dl * (ev == 2), dl * (ev == 1), dl * (ev == 0), dl * np.abs(dl)]
    raise KeyError(kind)


KINDS = ["M1 slope", "M2 slope + level gap", "M3 + gap by event level", "M4 M3 + gap x |gap|"]
W = {}
for t in ("ATP", "WTA"):
    for k in KINDS:
        m = train & (TOUR == t)
        W[(t, k)] = fit_logit(feats(k, m), Y[m])
        print(f"  fit {t} {k:28} n={m.sum()} w={np.round(W[(t, k)], 4).tolist()}")


def predict(kind, m):
    out = np.full(m.sum(), np.nan)
    tt = TOUR[m]
    F = feats(kind, m)
    for t in ("ATP", "WTA"):
        s = tt == t
        out[s] = sig(F[s] @ W[(t, kind)])
    return out


def ll(p, y):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(p, y):
    return float(np.mean((p - y) ** 2))


# ── 3. holdout ───────────────────────────────────────────────────────────────
print("\nHOLDOUT 2026 (never trained on) — log loss / Brier")
preds = {"M0 raw Elo": P[hold]}
for k in KINDS:
    preds[k] = predict(k, hold)
for t in ("ATP", "WTA", None):
    s = (TOUR[hold] == t) if t else np.ones(hold.sum(), bool)
    line = " | ".join(f"{k.split()[0]} {ll(v[s], Y[hold][s]):.4f}/{brier(v[s], Y[hold][s]):.4f}"
                      for k, v in preds.items())
    print(f"  {t or 'ALL':4} n={s.sum():6} | {line}")

print("\nHOLDOUT by matchup (majority level of each side's last 365 days), the HIGHER-level side's view")
print("  tour | matchup | n | actual | raw Elo | M2 | M3 | M4 | LL raw / M2 / M3 / M4")
mh, ma = MH[hold], MA[hold]
yh = Y[hold]
for t in ("ATP", "WTA"):
    for hi, lo in ((2, 2), (2, 1), (2, 0), (1, 1), (1, 0), (0, 0)):
        s1 = (TOUR[hold] == t) & (mh == hi) & (ma == lo)
        s2 = (TOUR[hold] == t) & (mh == lo) & (ma == hi)
        if hi == lo:
            s2 = np.zeros_like(s1)
        n = s1.sum() + s2.sum()
        if n < 60:
            continue

        def view(v):
            return np.r_[v[s1], 1 - v[s2]]
        yv = np.r_[yh[s1], 1 - yh[s2]]
        cols = [view(preds[k]) for k in ("M0 raw Elo", "M2 slope + level gap", "M3 + gap by event level",
                                          "M4 M3 + gap x |gap|")]
        print(f"  {t} | {LV_NAME[hi]:5} v {LV_NAME[lo]:5} | {n:6} | {yv.mean():.3f} | "
              + " | ".join(f"{c.mean():.3f}" for c in cols) + " | "
              + " / ".join(f"{ll(c, yv):.4f}" for c in cols))

print("\nHOLDOUT reliability (favourite's view), raw vs M3")
for t in ("ATP", "WTA"):
    s = TOUR[hold] == t
    for k in ("M0 raw Elo", "M3 + gap by event level"):
        v = preds[k][s]
        y = yh[s]
        fav = np.where(v >= 0.5, v, 1 - v)
        yf = np.where(v >= 0.5, y, 1 - y)
        cells = []
        for lo, hi_ in ((0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.01)):
            b = (fav >= lo) & (fav < hi_)
            if b.sum() >= 30:
                cells.append(f"{lo:.1f}: {fav[b].mean():.3f}->{yf[b].mean():.3f} (n {b.sum()})")
        print(f"  {t} {k.split()[0]}: " + " | ".join(cells))

# ── 4. posted picks with the production model's win probability ──────────────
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

picks = json.load(open(RECORD, encoding="utf8")).get("picks") or []
seen = {}
for p in picks:
    mi = p.get("model_inputs")
    try:
        mi = json.loads(mi) if isinstance(mi, str) else (mi or {})
    except Exception:  # noqa: BLE001
        mi = {}
    if not isinstance(mi, dict):
        continue
    mw, kw = mi.get("model_wp"), mi.get("market_wp")
    if not isinstance(mw, (int, float)):
        continue
    mw = mw / 100.0 if mw > 1 else mw
    kw = (kw / 100.0 if kw > 1 else kw) if isinstance(kw, (int, float)) else None
    pday = (p.get("generated_at") or "")[:10]
    best = None
    for i in by_pair.get(frozenset((_key(p["player"]), _key(p["opponent"]))), []):
        dd = abs((datetime.strptime(rec[i]["day"], "%Y-%m-%d") - datetime.strptime(pday, "%Y-%m-%d")).days)
        if dd <= 2 and (best is None or rec[i]["day"] >= rec[best]["day"]):
            best = i
    if best is None or rec[best]["sc"] != 100:
        continue
    home = _key(p["player"]) == _key(rec[best]["hn"])
    seen.setdefault(rec[best]["e"], (best, home, mw, kw, p.get("model_version") or "?"))

idx = np.array([v[0] for v in seen.values()])
home = np.array([v[1] for v in seen.values()])
MW = np.array([v[2] for v in seen.values()])
KW = np.array([v[3] if v[3] is not None else np.nan for v in seen.values()])
mask = np.zeros(len(rec), bool)
mask[idx] = True
order = np.argsort(np.argsort(idx))           # predict() returns rows in index order
calib = {k: predict(k, mask)[order] for k in ("M2 slope + level gap", "M3 + gap by event level")}
ph = {"raw Elo": P[idx], **calib}
yy = np.where(home, Y[idx], 1 - Y[idx])
pl = {k: np.where(home, v, 1 - v) for k, v in ph.items()}
pl["production model share"] = MW
has_m = np.isfinite(KW)
print(f"\nPOSTED PICKS (2026, per match): {len(idx)} matches, {has_m.sum()} with a market read")
for k, v in pl.items():
    print(f"  {k:26} alone: LL {ll(v, yy):.4f}  Brier {brier(v, yy):.4f}")
if has_m.sum():
    y2 = yy[has_m]
    print(f"  {'market alone':26}        LL {ll(KW[has_m], y2):.4f}  Brier {brier(KW[has_m], y2):.4f}")
    for k, v in pl.items():
        b = 0.7 * KW[has_m] + 0.3 * v[has_m]
        print(f"  0.7 market + 0.3 {k:20} LL {ll(b, y2):.4f}  Brier {brier(b, y2):.4f}")
cross = np.array([MH[i] != MA[i] for i in idx])
print(f"  cross-level matches among them: {cross.sum()}")
if cross.sum() >= 10:
    for k, v in pl.items():
        print(f"    cross-level {k:26} LL {ll(v[cross], yy[cross]):.4f}")
json.dump({f"{t}|{k}": w.tolist() for (t, k), w in W.items()},
          open(os.path.join(HERE, "winprob_fit.json"), "w"), indent=1)
