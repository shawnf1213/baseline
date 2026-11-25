"""Test 5 (11/24) — refit the ATP Break Points Won scenario means on EVERY level
(the live ATP table and the unused ATP elastic were fitted on tour-level
matches), with the match's LEVEL separated from the MATCHUP:

    E[breaks | scenario s] = A_s x ls^l_s x m^G_s x exp(H_s x logit p)
      ls = exp(a (2 - Lavg))      the level curve (fitted 2024-07..2025-12)
      m  = scale / ls             this returner v this server relative to the level
      p  = the calibrated win probability (the replay's psel)

Train 2026-01-01..06-30, test 2026-07-01..10-18 (both on the calibrated p, so
the win-probability slope means the same thing in both). Live = the ATP table
with the 1.0 / 0.35 scale. Trailing-10 lines; best of three only."""
import math
import pickle
import sys

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402

HERE = r"E:\baseline\analysis\bp_points"
recs = pickle.load(open(HERE + r"\records_h365.pkl", "rb"))
fo = pickle.load(open(HERE + r"\fit_out.pkl", "rb"))
PRED, PSEL = fo["PRED"]["joint"], fo["psel"]
A_LVL = pickle.load(open("bp_candidates_out.pkl", "rb"))["a"]
T0, T1 = 1767225600, 1782864000           # 2026-01-01, 2026-07-01


def lvl(c, ev):
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else float(ev)


rows = []
for i, r in enumerate(recs):
    if r["tour"] != "ATP" or r["ts"] < T0 or r["bo5"] or not np.isfinite(PSEL[i]) or not np.isfinite(PRED[i]):
        continue
    if r["sets"] not in (2, 3):
        continue
    base = PR._BP_BASE_POP["ATP"] * PRED[i] / r["mu_tourlvl"]
    scale = max(PR._BP_SCALE_LO, min(PR._BP_SCALE_HI, base / PR._BP_BASE_POP["ATP"]))
    la = 0.5 * (lvl(r["lv_r"], r["lv_ev"]) + lvl(r["lv_s"], r["lv_ev"]))
    ls = math.exp(A_LVL * (2.0 - la))
    p = float(PSEL[i])
    s = ("S1" if r["sets"] == 2 else "S2") if r["won"] else ("S3" if r["sets"] == 3 else "S4")
    rows.append(dict(ts=r["ts"], ev=r["lv_ev"], B=r["B"], line=r["line"], p=p, base=base, scale=scale, ls=ls,
                     m=scale / ls, s=s, z=max(-2.0, min(2.0, math.log(p / (1 - p)))),
                     dl=lvl(r["lv_r"], r["lv_ev"]) - lvl(r["lv_s"], r["lv_ev"])))
train = [x for x in rows if x["ts"] < T1]
test = [x for x in rows if x["ts"] >= T1]
print(f"ATP best-of-three records: train {len(train)}  test {len(test)}")


def pfit(X, y, off):
    b = np.zeros(X.shape[1])
    b[0] = math.log(max(1e-3, y.mean() / np.exp(off).mean()))
    for _ in range(100):
        mu = np.exp(X @ b + off)
        step = np.linalg.solve((X * mu[:, None]).T @ X + 1e-9 * np.eye(X.shape[1]), X.T @ (y - mu))
        b += step
        if np.abs(step).max() < 1e-10:
            break
    mu = np.exp(X @ b + off)
    return b, float(np.sum((y - mu) ** 2) / np.sum(mu))


FITS = {}
for variant in ("free", "lvl1"):
    FITS[variant] = {}
    for s in ("S1", "S2", "S3", "S4"):
        g = [x for x in train if x["s"] == s]
        y = np.array([x["B"] for x in g])
        lm, lls, z = (np.log([x["m"] for x in g]), np.log([x["ls"] for x in g]), np.array([x["z"] for x in g]))
        if variant == "free":
            b, phi = pfit(np.c_[np.ones(len(g)), lls, lm, z], y, np.zeros(len(g)))
            FITS[variant][s] = dict(A=math.exp(b[0]), l=b[1], G=b[2], H=b[3], PHI=phi, n=len(g))
        else:
            b, phi = pfit(np.c_[np.ones(len(g)), lm, z], y, lls)
            FITS[variant][s] = dict(A=math.exp(b[0]), l=1.0, G=b[1], H=b[2], PHI=phi, n=len(g))
    print(variant, {s: {k: round(v, 3) for k, v in d.items()} for s, d in FITS[variant].items()})


def mix_fit(x, line, fit):
    pfit_ = PR._PTGW_SCEN_FIT["ATP"]
    p3w, p3l = PR._scenario_p3(x["p"], pfit_, tour="ATP")
    pr = {"S1": x["p"] * (1 - p3w), "S2": x["p"] * p3w, "S3": (1 - x["p"]) * p3l, "S4": (1 - x["p"]) * (1 - p3l)}
    po = mm = 0.0
    for s in ("S1", "S2", "S3", "S4"):
        f = fit[s]
        mu = f["A"] * x["ls"] ** f["l"] * x["m"] ** f["G"] * math.exp(f["H"] * x["z"])
        po += pr[s] * PR._count_sf(line, mu, math.sqrt(max(f["PHI"], 0.3) * mu))
        mm += pr[s] * mu
    return po, mm


def score(sel, label):
    if len(sel) < 60:
        return
    act = np.mean([x["B"] for x in sel])
    ln = [x for x in sel if x["line"] is not None and x["B"] != x["line"]]
    y = np.array([x["B"] > x["line"] for x in ln])
    out = [f"{label:30} n={len(sel):5} act {act:.2f}"]
    for name in ("live", "free", "lvl1"):
        if name == "live":
            mm = np.mean([PR.bp_scenario_mixture(x["p"], 2.5, x["base"], "ATP")["mixture_mean"] for x in sel])
            po = np.array([PR.bp_scenario_mixture(x["p"], x["line"], x["base"], "ATP")["p_over"] for x in ln])
        else:
            mm = np.mean([mix_fit(x, 2.5, FITS[name])[1] for x in sel])
            po = np.array([mix_fit(x, x["line"], FITS[name])[0] for x in ln])
        po = np.clip(po, 1e-4, 1 - 1e-4)
        out.append(f"{name}: mix {mm:.2f} hit {((po >= .5) == y).mean():.3f} Brier {np.mean((po - y) ** 2):.4f} "
                   f"LL {-np.mean(y * np.log(po) + (1 - y) * np.log(1 - po)):.4f}")
    print(" | ".join(out))


for nm, part in (("TEST 07-01..10-18", test), ("TRAIN 01-01..06-30 (in-sample)", train)):
    print(f"\n===== {nm}")
    score(part, "ALL")
    for evn, ev in (("Challenger events", 1), ("tour events", 2)):
        sel = [x for x in part if x["ev"] == ev]
        score(sel, evn)
        score([x for x in sel if x["p"] < 0.4], "  underdogs p<0.40")
        score([x for x in sel if 0.4 <= x["p"] <= 0.6], "  close 0.40-0.60")
        score([x for x in sel if x["p"] > 0.6], "  favourites p>0.60")
        score([x for x in sel if x["dl"] > 0.5], "  returner level +0.5 above")
        score([x for x in sel if x["dl"] < -0.5], "  returner level 0.5 below")
pickle.dump({"fits": FITS, "a": A_LVL}, open("bp_refit_out.pkl", "wb"))
