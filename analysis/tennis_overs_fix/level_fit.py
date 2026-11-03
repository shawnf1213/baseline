"""Within each scenario, does production's ATP level predict breaks the way the
mixture assumes (win: table x level; loss: table x (1 + 0.35 (level - 1)))?
Poisson fits of B ~ a_s * level^g_s on train, scored on later holdouts."""
import math
import os
import pickle
import sys
from datetime import datetime, timezone

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "backend"))
from src.calculations import props as P  # noqa: E402

TOUR = sys.argv[1] if len(sys.argv) > 1 else "ATP"
recs = [r for r in pickle.load(open(os.path.join(HERE, f"{TOUR.lower()}_level_records.pkl"), "rb")) if r["level"]]
T_TRAIN_END = datetime(2026, 7, 1, tzinfo=timezone.utc).timestamp()
T_HOLD_END = datetime(2026, 10, 18, tzinfo=timezone.utc).timestamp()
fit = P._BP_SCEN_FIT[TOUR]["scen"]
LW = P.BP_LOSS_MATCHUP_WEIGHT


def live_mu(s, lv):
    lv = max(P._BP_SCALE_LO, min(P._BP_SCALE_HI, lv))
    f = lv if s in ("S1", "S2") else 1.0 + (lv - 1.0) * LW
    return fit[s][0] * f


def poisson_fit(x, y):
    """log mu = a + g log x, Newton."""
    X = np.c_[np.ones(len(x)), np.log(x)]
    b = np.array([math.log(max(1e-3, y.mean())), 0.5])
    for _ in range(50):
        mu = np.exp(X @ b)
        g = X.T @ (y - mu)
        H = (X * mu[:, None]).T @ X
        step = np.linalg.solve(H, g)
        b += step
        if np.abs(step).max() < 1e-9:
            break
    return b


def pdev(y, mu):
    mu = np.maximum(mu, 1e-9)
    t = np.where(y > 0, y * np.log(np.where(y > 0, y, 1) / mu), 0.0)
    return 2 * np.mean(t - (y - mu))


for label, sel in (("train <2026-07", lambda r: r["ts"] < T_TRAIN_END),
                   ("hold 2026-07..10-17", lambda r: T_TRAIN_END <= r["ts"] < T_HOLD_END),
                   ("live window 10-18+", lambda r: r["ts"] >= T_HOLD_END)):
    rs = [r for r in recs if sel(r)]
    print("=" * 100)
    print(label, "n", len(rs), " mean level", round(np.mean([r["level"] for r in rs]), 3))
    for s in ("S1", "S2", "S3", "S4"):
        g = [r for r in rs if r["scen"] == s]
        if len(g) < 30:
            continue
        lv = np.array([r["level"] for r in g])
        y = np.array([r["B"] for r in g])
        mu_live = np.array([live_mu(s, l) for l in lv])
        line = f"  {s} n={len(g):5} actual {y.mean():.2f} | live table x level {mu_live.mean():.2f} (ratio {y.mean() / mu_live.mean():.3f}) dev {pdev(y, mu_live):.4f}"
        if label.startswith("train"):
            b = poisson_fit(lv, y)
            globals().setdefault("FIT", {})[s] = b
            line += f" | fitted a={math.exp(b[0]):.3f} g={b[1]:.3f}"
        b = globals()["FIT"][s]
        mu_fit = np.exp(b[0] + b[1] * np.log(lv))
        line += f" | fitted-on-train mean {mu_fit.mean():.2f} dev {pdev(y, mu_fit):.4f}"
        print(line)
        # by level bins
        for lo, hi in ((0, .8), (.8, .95), (.95, 1.05), (1.05, 1.2), (1.2, 9)):
            m = (lv >= lo) & (lv < hi)
            if m.sum() >= 25:
                print(f"      level [{lo:.2f},{hi:.2f}) n={m.sum():5} actual {y[m].mean():.2f} live {mu_live[m].mean():.2f}"
                      f" fit {mu_fit[m].mean():.2f}  level {lv[m].mean():.2f}")
    # indoor vs outdoor ratio at the whole-match level
    for ind in (0, 1):
        g = [r for r in rs if r["ind"] == ind and r["surf"] == "Hard"]
        if len(g) > 50:
            y = np.array([r["B"] for r in g])
            ml = np.array([live_mu(r["scen"], r["level"]) for r in g])
            print(f"  Hard {'indoor' if ind else 'outdoor'} n={len(g)} actual {y.mean():.2f} live-conditional {ml.mean():.2f} ratio {y.mean() / ml.mean():.3f}")
