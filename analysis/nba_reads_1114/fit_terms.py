"""Fit each NBA game term's weight on the graded lines (decomp.json), then
backtest the re-weighted projection against live on later slates' book lines.

Model (per stat, Poisson log link, offset = the walk-forward base):
    E[actual] = base x exp(c) x pace^w1 x defence^w2 x market^w3 x home^w4
                x teammates^w5 x position^w6 x opp-absences^w7
w = 1 means the term is sized right as it stands; 0 means it carries nothing.
Over-dispersion: SEs scaled by Pearson chi2 / df.

Then the candidate is the LIVE stored projection with each of the four
recomputed terms re-weighted: pm_live x prod f_i^(w_i - 1), w fitted on slates
BEFORE the test window only. Hit, MAE, Brier and log loss on the test window,
every book's line (book_backtest's normal approximation and leave-one-slate-out
calibration, applied to both arms alike).
"""
import collections as C
import json
import math
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.getenv("NBAPP_RAW", r"D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94"
                             r"\scratchpad\status1114\nbapp_raw.json")
DEC = json.load(open(os.path.join(HERE, "decomp.json"), encoding="utf-8"))
OPP_BETA = {"pts": 0.015, "reb": 0.009, "ast": 0.011, "fg3m": 0.013}
TERMS = ("pace", "def", "mk", "home", "team", "pos", "opp")
SPLIT = os.getenv("SPLIT", "2026-11-08")
K0, SD0 = 0.36, 0.15


def factors(r):
    f = {"pace": r["p_full"] / r["p_no_pace"], "def": r["p_full"] / r["p_no_def"],
         "mk": r["p_full"] / r["p_no_mk"], "home": r["p_full"] / r["p_no_home"],
         "team": r["f_team"] or 1.0, "pos": r["f_pos"] or 1.0}
    od = r.get("opp_delta") or 0.0
    f["opp"] = max(0.9, min(1.1, 1.0 + OPP_BETA[r["prop"]] * od)) if r["version"] != "2026.10.22-fair-edge" else 1.0
    return f


def poisson_fit(rows, terms):
    """Weights for the terms that vary on these rows; a term that never moves
    (market on rebounds, position on threes) reports weight 1 (unchanged), SE 0."""
    live = [t for t in terms if np.std([math.log(factors(r)[t]) for r in rows]) > 1e-6]
    b_, se_, phi_ = _poisson_fit(rows, live)
    b = [b_[0]] + [b_[1 + live.index(t)] if t in live else 1.0 for t in terms]
    se = [se_[0]] + [se_[1 + live.index(t)] if t in live else 0.0 for t in terms]
    return np.array(b), np.array(se), phi_


def _poisson_fit(rows, terms):
    X = np.array([[1.0] + [math.log(factors(r)[t]) for t in terms] for r in rows])
    off = np.array([math.log(r["p_base"]) for r in rows])
    y = np.array([float(r["actual"]) for r in rows])
    b = np.zeros(X.shape[1])
    b[1:] = 1.0
    for _ in range(50):
        eta = off + X @ b
        mu = np.exp(eta)
        W = mu
        z = (eta - off) + (y - mu) / mu
        XtW = X.T * W
        try:
            nb = np.linalg.solve(XtW @ X, XtW @ z)
        except np.linalg.LinAlgError:
            break
        if np.max(np.abs(nb - b)) < 1e-9:
            b = nb
            break
        b = nb
    mu = np.exp(off + X @ b)
    phi_ = float(np.sum((y - mu) ** 2 / mu)) / max(1, len(y) - X.shape[1])
    cov = np.linalg.inv((X.T * mu) @ X) * phi_
    return b, np.sqrt(np.diag(cov)), phi_


print(f"decomposed lines: {len(DEC)}")
# reproduction check: recomputed full x stored terms vs the stored live mean
rep = [(r["p_full"] * r["f_team"] * r["f_pos"], r["pm_live"]) for r in DEC if r["version"] == "2026.11.03-calibrated"]
a = np.array(rep)
print(f"reproduction (11.03 lines): corr {np.corrcoef(a[:, 0], a[:, 1])[0, 1]:.4f}, "
      f"median ratio {np.median(a[:, 0] / a[:, 1]):.4f}, 10-90% {np.quantile(a[:, 0] / a[:, 1], .1):.3f}-"
      f"{np.quantile(a[:, 0] / a[:, 1], .9):.3f}")
spread = {t: np.std([math.log(factors(r)[t]) for r in DEC]) for t in TERMS}
print("sd of log factor per term:", {t: round(v, 4) for t, v in spread.items()})

W_FIT = {}
for label, sel in (("ALL slates", lambda r: True), (f"TRAIN < {SPLIT}", lambda r: r["slate"] < SPLIT)):
    print(f"\n## fitted weights, {label}")
    for prop in ("pts", "reb", "ast", "fg3m"):
        rows = [r for r in DEC if r["prop"] == prop and sel(r)]
        b, se, phi_ = poisson_fit(rows, TERMS)
        print(f"  {prop:5s} n {len(rows):5d} disp {phi_:.2f} | c {b[0]:+.3f} | " +
              "  ".join(f"{t} {w:+.2f}±{s:.2f}" for t, w, s in zip(TERMS, b[1:], se[1:])))
        if label.startswith("TRAIN"):
            W_FIT[prop] = {t: float(w) for t, w in zip(TERMS, b[1:])}

# ── the candidate on the test window ─────────────────────────────────────────
REWEIGHT = ("pace", "def", "mk", "home")
CAP = (0.0, 1.0)          # a weight is never negative and never above 1: shrink only


def cand_ratio(r):
    f = factors(r)
    w = W_FIT[r["prop"]]
    x = 1.0
    for t in REWEIGHT:
        wt = min(CAP[1], max(CAP[0], w[t]))
        x *= f[t] ** (wt - 1.0)
    return x


print(f"\n## candidate weights used (train < {SPLIT}, capped to [0, 1]):")
for p, w in W_FIT.items():
    print(f"  {p}: " + ", ".join(f"{t} {min(1, max(0, w[t])):.2f}" for t in REWEIGHT))

key_ratio = {(r["version"], r["slate"], r["player"], r["prop"]): cand_ratio(r) for r in DEC}
RAWROWS = json.load(open(RAW, encoding="utf-8"))["rows"]
test = []
for r in RAWROWS:
    k = (r.get("model_version"), r.get("slate_date"), r.get("player"), r.get("prop"))
    if k not in key_ratio or r.get("status") != "graded" or r.get("slate_date") < SPLIT:
        continue
    if not all(isinstance(r.get(x), (int, float)) for x in ("actual", "projection_mean", "line", "fair_line")):
        continue
    test.append((r, key_ratio[k]))
print(f"\ntest lines (every book, slates >= {SPLIT}): {len(test)}")


def phi(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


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


def evaluate(arm):
    res = []
    for r, ratio in test:
        pm = float(r["projection_mean"])
        mr = float(r["fair_line"]) / pm if pm > 0 else 1.0
        e, es = r.get("edge"), r.get("edge_sd")
        sd = abs(e) / es if (isinstance(e, (int, float)) and isinstance(es, (int, float)) and es > 0.02
                             and abs(e) > 0.05) else max(0.5, 0.35 * pm)
        f = 1.0 if arm == "live" else ratio
        fair = pm * f * mr
        sdx = sd * f
        lean = "OVER" if fair > r["line"] else "UNDER"
        po = 1.0 - phi((r["line"] - fair) / sdx)
        ps = po if lean == "OVER" else 1 - po
        if r["actual"] == r["line"]:
            continue
        y = 1 if ((r["actual"] > r["line"]) == (lean == "OVER")) else 0
        ps = min(max(ps, 0.5 + 1e-6), 1 - 1e-6)
        res.append({"slate": r["slate_date"], "z": math.log(ps / (1 - ps)), "y": y, "lean": lean,
                    "gap": abs(fair - r["line"]) / sdx, "prop": r["prop"], "q": r.get("qualified")})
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
    return res, {"n": n, "hit": 100 * sum(x["y"] for x in res) / n, "brier": br / n, "ll": ll / n}


rl, sl = evaluate("live")
rc, sc = evaluate("cand")
print(f"every line: hit {sl['hit']:.2f}% → {sc['hit']:.2f}% (n {sl['n']}); Brier {sl['brier']:.4f} → {sc['brier']:.4f}; "
      f"log loss {sl['ll']:.4f} → {sc['ll']:.4f}")
for thr in (0.25, 0.5):
    a = [x for x in rl if x["gap"] >= thr]
    b = [x for x in rc if x["gap"] >= thr]
    print(f"  gap ≥ {thr} sd: {100 * np.mean([x['y'] for x in a]):.2f}% (n {len(a)}) → "
          f"{100 * np.mean([x['y'] for x in b]):.2f}% (n {len(b)})")
for lean in ("OVER", "UNDER"):
    a = [x for x in rl if x["lean"] == lean]
    b = [x for x in rc if x["lean"] == lean]
    print(f"  {lean}: {100 * np.mean([x['y'] for x in a]):.2f}% (n {len(a)}) → {100 * np.mean([x['y'] for x in b]):.2f}% (n {len(b)})")
for prop in ("pts", "reb", "ast", "fg3m"):
    a = [x["y"] for x in rl if x["prop"] == prop]
    b = [x["y"] for x in rc if x["prop"] == prop]
    print(f"  {prop}: {100 * np.mean(a):.2f}% → {100 * np.mean(b):.2f}% (n {len(a)})")
# projection error, one row per player/prop/slate
best = {}
for r, ratio in test:
    k = (r["slate_date"], r["player"], r["prop"])
    if k not in best or r.get("book") == "prizepicks":
        best[k] = (r, ratio)
el = np.array([r["actual"] - r["projection_mean"] for r, _ in best.values()])
ec = np.array([r["actual"] - r["projection_mean"] * q for r, q in best.values()])
d = np.abs(ec) - np.abs(el)
idx = np.random.default_rng(1).integers(0, len(d), size=(2000, len(d)))
sims = d[idx].mean(axis=1)
print(f"MAE (n {len(d)}): {np.abs(el).mean():.4f} → {np.abs(ec).mean():.4f} (Δ {d.mean():+.4f} "
      f"[{np.quantile(sims, .025):+.4f}, {np.quantile(sims, .975):+.4f}]); bias {el.mean():+.3f} → {ec.mean():+.3f}")
for prop in ("pts", "reb", "ast", "fg3m"):
    s = [(r, q) for r, q in best.values() if r["prop"] == prop]
    a_ = np.array([abs(r["actual"] - r["projection_mean"]) for r, _ in s])
    b_ = np.array([abs(r["actual"] - r["projection_mean"] * q) for r, q in s])
    print(f"  {prop}: MAE {a_.mean():.4f} → {b_.mean():.4f} (n {len(s)})")
