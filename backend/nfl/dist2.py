"""
NFL model v2 — the probability (2026-10-25).

v1'S PROBABILITIES WERE OVERCONFIDENT BY CONSTRUCTION. Its ratio table was each
game's result over that player's own in-sample mean: game noise around a mean
the model already knew, with no term for the projection being wrong. Shown 85%
hit 58% (FREEZE_LOG 63).

v2's table (_ratios2.py) is the walk-forward result over v2's OWN out-of-sample
projection, so the error of the projection is inside the distribution. Two
corrections then sit on top, both measured:

  CAL        per-prop logit calibration (intercept + slope), fitted on 7,225
             out-of-sample events (2025 scored on a 2024 fit, 2026 on 2024-25).
             A slope alone left the OVERs 4.6 points overconfident and the
             UNDERs 3.7 under (receivers worst); with the intercept every prop
             is within 2.5 points by lean and every band within 3.1. This is
             the MODEL's own probability against a typical line.
  K_MARKET   how much of the model's distance from 50/50 survives against a
             BOOK's line. Fitted on the 278 graded 2026 book lines (best 0.25,
             bootstrap median 0.30, 10-90% 0.00-0.55), set at 0.30 — the same
             0.3 model share the tennis win probability carries against the
             market (FREEZE_LOG 18). A book line is the market's median; the
             projection never sees it, only this probability does.
"""

import math

from ._ratios2 import RESID_TABLE

# v4 (2026-11-15): the residual table refitted on v4's OWN walk-forward errors
# under production's information (the reconstructed report's rotation,
# participation weights, part-way normalisation) — v2's table came from a
# replay that knew who played. v4 keeps CAL below: a CAL refitted on v4's
# out-of-sample events tested worse (analysis/nfl_v3_rushpass/results.md).
try:
    from ._ratios4 import RESID_TABLE as RESID_TABLE_V4
except Exception:  # noqa: BLE001 — a missing table falls back to v3's
    RESID_TABLE_V4 = None

CAL = {"pass_yards": (0.04, 0.80), "receiving_yards": (-0.26, 0.66),
       "receptions": (-0.22, 0.64), "rush_yards": (-0.10, 0.74)}
K_MARKET = 0.30


def _band(prop: str, vol, table: dict = None):
    bands = (table or RESID_TABLE).get(prop) or []
    if not bands:
        return None
    v = vol if isinstance(vol, (int, float)) else bands[0]["lo"]
    for b in bands:
        if b["lo"] <= v < b["hi"]:
            return b
    return bands[0] if v < bands[0]["lo"] else bands[-1]


def _cdf(q: list, x: float) -> float:
    """P(ratio <= x) from 99 percentiles, linear between them."""
    if x <= q[0]:
        return 0.01 * (x / q[0]) if q[0] > 0 else 0.01
    if x >= q[-1]:
        return 0.995
    lo, hi = 0, len(q) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if q[mid] < x:
            lo = mid
        else:
            hi = mid
    x0, x1 = q[lo], q[hi]
    frac = (x - x0) / (x1 - x0) if x1 > x0 else 1.0
    return (lo + 1 + frac) / 100.0


def calibrated(p: float, prop: str) -> float:
    a, b = CAL.get(prop, (0.0, 0.76))
    p = min(0.999, max(0.001, p))
    z = a + b * math.log(p / (1 - p))
    return 1.0 / (1.0 + math.exp(-z))


def anchored(p: float) -> float:
    return 0.5 + K_MARKET * (p - 0.5)


def p_over(prop: str, mu: float, line: float, vol, v4: bool = False) -> dict:
    """{p_over, p_under, p_over_raw, median_ratio, basis} or {}.

    `v4` reads v4's residual table (RESID_TABLE_V4); False is v3 exactly."""
    use4 = bool(v4) and bool(RESID_TABLE_V4)
    b = _band(prop, vol, RESID_TABLE_V4 if use4 else None)
    if not b or not isinstance(mu, (int, float)) or mu <= 0:
        return {}
    raw = min(0.995, max(0.005, 1.0 - _cdf(b["q"], float(line) / mu)))
    po = calibrated(raw, prop)
    return {"p_over_raw": round(raw, 4), "p_over": round(po, 4),
            "p_under": round(1.0 - po, 4),
            "lean": "OVER" if po >= 0.5 else "UNDER",
            "median_ratio": b["q"][49],
            "basis": f"{'v4' if use4 else 'v2'} walk-forward {prop} {b['lo']}-{b['hi']} (n={b['n']})"}
