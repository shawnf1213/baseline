"""
NBA confidence recalibration — fitted to graded results, applied at 150.

OPERATOR, 2026-10-16 (priority 8 of the NBA rebuild): "The current formula
can't exceed 77 and doesn't separate winners from losers in preseason.
Propose a recalibration fitted to graded results, and once there are 150
graded picks, apply it."

WHAT THE RECORD SAYS (2026-10-16, 137 graded preseason picks): confidence
sits in two bands only — 60-64 hit 59 % (n=58), 70-74 hit 58 % (n=79). The
additive formula tops out at 77 (full-season sample 55 + minutes 8 +
recency 5 + opponent 7 + usage 4, bonuses capped at +15) and the
preseason ceiling pins everything else at 70, so the number is a label
for "how much data", not a probability of cashing.

THE PROPOSAL. Confidence should BE the fitted probability that the play
cashes, on the 0-100 scale the cards already print: a logistic regression
of the graded result on the inputs that could plausibly separate winners —

    evr        |fair line − book line| / the player's own game-to-game sigma
               (the edge-to-variance ratio the grade already reads)
    raw        the additive component total / 100 (sample depth, minutes
               stability, recency, opponent data, availability — the data
               quality the old number measured)
    combo      1 for PRA / PR / PA / RA (compounded props grade worse:
               PRA went 18-24 in preseason)
    cv         the player's minutes coefficient of variation

— fitted by ridge-regularised IRLS (tiny ridge, so a feature with no
signal shrinks toward zero rather than swinging the fit), with the
calibration table (predicted vs observed by decile), Brier score and
log-loss reported beside the coefficients. The ceiling disappears: a
3-sigma edge on a stable starter can score in the 80s if the record says
such plays cash that often, and a knife-edge PRA can score 55 if they do
not.

THE GATE. The fit is stored on the backend (cache key nba_calibration:v1)
by the Monday job and is APPLIED only when it was fitted on at least
MIN_GRADED regular-season picks of the rebuilt engine (model versions from
2026.10.16-availability on; preseason results are a different population
and are never in the applied fit). Until then the Monday log prints the
provisional fit on whatever has graded, labelled as such, and the posted
confidence is the old number. NBA_CALIBRATION=off disables the apply path
without touching the fit; "force" applies a fit below the gate (research
only). Model version tag 2026.10.16-confidence-fit applies only while the
gate is open, so projection_prev / confidence_prev keep the old number.

Rule 2 throughout.
"""

import json
import logging
import math
import os
import time

log = logging.getLogger("baseline.nba.calibration")

MIN_GRADED = int(os.getenv("NBA_CALIBRATION_MIN", "150") or 150)
MODE = os.getenv("NBA_CALIBRATION", "auto").strip().lower()      # auto | off | force
CACHE_KEY = "nba_calibration:v1"
FEATURES = ("evr", "raw", "combo", "cv")
COMBO_PROPS = ("pra", "pr", "pa", "ra")
REBUILT_FROM = "2026.10.16-availability"
RIDGE = 0.5
CONF_FLOOR, CONF_CEIL = 25, 95

_fit_cache = {"fit": None, "at": 0.0}
FIT_TTL = 6 * 3600


def _drivers(p: dict) -> dict:
    d = p.get("drivers")
    if isinstance(d, dict):
        return d
    try:
        return json.loads(d) if d else {}
    except Exception:  # noqa: BLE001
        return {}


def features_from_pick(p: dict):
    """[evr, raw, combo, cv] for a graded pick, or None when evr is missing."""
    d = _drivers(p)
    evr = d.get("evr")
    if not isinstance(evr, (int, float)):
        return None
    raw = d.get("confidence_raw_total")
    if not isinstance(raw, (int, float)):
        raw = p.get("confidence")         # the clamped number, when the raw total was not stored
    cv = d.get("minutes_cv")
    return [float(evr), float(raw or 0) / 100.0,
            1.0 if p.get("prop_type") in COMBO_PROPS else 0.0,
            float(cv) if isinstance(cv, (int, float)) else 0.0]


def features_live(evr, raw_total, prop, minutes_cv):
    return [float(evr or 0.0), float(raw_total or 0.0) / 100.0,
            1.0 if prop in COMBO_PROPS else 0.0,
            float(minutes_cv) if isinstance(minutes_cv, (int, float)) else 0.0]


def _sigmoid(z: float) -> float:
    if z >= 0:
        e = math.exp(-z)
        return 1.0 / (1.0 + e)
    e = math.exp(z)
    return e / (1.0 + e)


def _fit_logistic(X: list, y: list, ridge: float = RIDGE, iters: int = 50):
    """Ridge-regularised IRLS. Returns (intercept, coefs) — plain Python."""
    import numpy as np
    A = np.array([[1.0] + list(x) for x in X], dtype=float)
    t = np.array(y, dtype=float)
    n, k = A.shape
    w = np.zeros(k)
    R = np.eye(k) * ridge
    R[0, 0] = 0.0                                  # the intercept is free
    for _ in range(iters):
        z = A @ w
        p = 1.0 / (1.0 + np.exp(-z))
        W = p * (1.0 - p) + 1e-9
        H = (A.T * W) @ A + R
        g = A.T @ (t - p) - R @ w
        try:
            step = np.linalg.solve(H, g)
        except np.linalg.LinAlgError:
            break
        w = w + step
        if float(np.max(np.abs(step))) < 1e-8:
            break
    return float(w[0]), [float(c) for c in w[1:]]


def predict(fit: dict, x: list) -> float:
    z = float(fit.get("intercept") or 0.0)
    for c, v in zip(fit.get("coef") or [], x):
        z += c * v
    return _sigmoid(z)


def _table(fit: dict, rows: list) -> dict:
    """Calibration table by predicted-probability band, Brier and log loss."""
    bands = {}
    brier, ll, n = 0.0, 0.0, 0
    for x, yv in rows:
        p = predict(fit, x)
        b = f"{int(p * 100 // 10 * 10)}-{int(p * 100 // 10 * 10) + 9}"
        e = bands.setdefault(b, {"n": 0, "w": 0, "p_sum": 0.0})
        e["n"] += 1
        e["w"] += int(yv)
        e["p_sum"] += p
        brier += (p - yv) ** 2
        ll += -(yv * math.log(max(p, 1e-9)) + (1 - yv) * math.log(max(1 - p, 1e-9)))
        n += 1
    out = {k: {"n": v["n"], "hit_pct": round(v["w"] / v["n"] * 100, 1),
               "pred_pct": round(v["p_sum"] / v["n"] * 100, 1)}
           for k, v in sorted(bands.items())}
    return {"bands": out, "brier": round(brier / n, 4) if n else None,
            "logloss": round(ll / n, 4) if n else None, "n": n}


def _auc(fit: dict, rows: list):
    pos = [predict(fit, x) for x, yv in rows if yv == 1]
    neg = [predict(fit, x) for x, yv in rows if yv == 0]
    if not pos or not neg:
        return None
    wins = sum(1 for a in pos for b in neg if a > b) + 0.5 * sum(1 for a in pos for b in neg if a == b)
    return round(wins / (len(pos) * len(neg)), 3)


def fit(picks: list, population: str = "regular") -> dict:
    """Fit on graded W/L picks of the rebuilt engine. population: "regular"
    (what can be applied) or "preseason" (illustrative). Returns the fit
    dict, with eligible=False and why when it cannot be applied."""
    from . import versions as _v
    rebuilt = set(_v.tags()[_v.index(REBUILT_FROM):])
    rows = []
    for p in picks:
        if p.get("result") not in ("W", "L") or p.get("excluded_from_record"):
            continue
        is_pre = int(p.get("preseason") or 0) == 1
        if (population == "regular") == is_pre:
            continue
        if population == "regular" and (p.get("model_version") not in rebuilt):
            continue
        x = features_from_pick(p)
        if x is None:
            continue
        rows.append((x, 1 if p["result"] == "W" else 0))
    out = {"population": population, "n": len(rows), "features": list(FEATURES),
           "min_graded": MIN_GRADED, "fitted_at": time.time(),
           "versions": sorted({p.get("model_version") for p in picks if p.get("result") in ("W", "L")} - {None}),
           "eligible": False, "why": ""}
    if len(rows) < 10:
        out["why"] = f"only {len(rows)} graded {population} picks with features — nothing to fit"
        return out
    try:
        b0, coef = _fit_logistic([x for x, _ in rows], [yv for _, yv in rows])
    except Exception as exc:  # noqa: BLE001
        out["why"] = f"fit failed: {str(exc)[:80]}"
        return out
    out.update({"intercept": round(b0, 4), "coef": [round(c, 4) for c in coef]})
    out.update(_table(out, rows))
    out["auc"] = _auc(out, rows)
    base = sum(yv for _, yv in rows) / len(rows)
    out["base_rate_pct"] = round(base * 100, 1)
    if population != "regular":
        out["why"] = "preseason population — illustrative, never applied"
    elif len(rows) < MIN_GRADED:
        out["why"] = f"{len(rows)} of {MIN_GRADED} graded regular-season picks — gate closed"
    else:
        out["eligible"] = True
    return out


def stored() -> dict:
    """The fit the backend holds, cached for FIT_TTL. {} when none."""
    now = time.time()
    if _fit_cache["fit"] is not None and now - _fit_cache["at"] < FIT_TTL:
        return _fit_cache["fit"]
    try:
        from . import store as _store
        d = _store._get("/api/nba/calibration") or {}
        f = d.get("fit") or {}
    except Exception:  # noqa: BLE001
        f = {}
    _fit_cache.update({"fit": f, "at": now})
    return f


def active(fit_: dict = None) -> bool:
    if MODE == "off":
        return False
    f = fit_ if fit_ is not None else stored()
    if not f or not f.get("coef"):
        return False
    if MODE == "force":
        return True
    return bool(f.get("eligible"))


def calibrated(evr, raw_total, prop, minutes_cv, fit_: dict = None) -> dict:
    """{applied, confidence, p_win, fit_n} — the fitted confidence when the
    gate is open, else applied=False."""
    f = fit_ if fit_ is not None else stored()
    if not active(f):
        return {"applied": False, "confidence": None, "p_win": None,
                "fit_n": (f or {}).get("n")}
    x = features_live(evr, raw_total, prop, minutes_cv)
    p = predict(f, x)
    conf = int(max(CONF_FLOOR, min(CONF_CEIL, round(p * 100))))
    return {"applied": True, "confidence": conf, "p_win": round(p, 4),
            "fit_n": f.get("n"), "features": x}


# ── THE CALIBRATED CHANCE OF HITTING, IN SHADOW (2026.10.22-uncapped) ────────
# OPERATOR, 2026-10-22: "one thing that needs to change is that 68% confidence
# cap, nba confidence needs to be calibrated accordingly, subs arent gonna
# understand why the cap exists the way we do" — and, when this number was
# first proposed as the posted one: "the point isnt to tank the confidence
# numbers, i just want true confidence to show and have a disbersment of
# confidence numbers such as nfl and tennis". So the early-season ceilings are
# off (confidence.calculate_confidence early_cap) and the framework's own
# number posts; THIS number is computed on every row and stored beside it as
# conf_shadow — never shown — the way tennis carries its calibrated shadow
# (FREEZE_LOG 33), so whether the posted numbers mean what they say is measured
# rather than assumed.
#
# WHAT IT IS: the chance the play hits. The model already computes its
# own probability of the side it leans (p_over / p_under from the player's
# exact distribution); graded against what happened, that probability runs too
# far from 50 — the 10/21 slate's 839 priced lines averaged a stated 62% and
# the side hit 47% — so it is pulled toward 50 on the logit scale:
#
#     logit(P_hit) = SLOPE x logit(P_side)
#
# One parameter, symmetric in OVER and UNDER, monotone in the model's own
# probability: the ranking of plays does not move, only how sure the number
# claims to be. Pushes are taken out first (P_side / (1 - P_push)).
#
# THE SLOPE IS FITTED, PER MODEL VERSION, ON EVERY GRADED PRICED LINE (not the
# posted picks — they are a selection; FREEZE_LOG 35 grades every priced line
# nightly). The backend fits it by maximum a posteriori with START_SLOPE as the
# prior mean (src/nba_priced.slope_fit) and this module applies a version's own
# fit once it has MIN_SLOPE_LINES graded lines; until then START_SLOPE applies.
# START_SLOPE is the fit on the 10/20-10/21 board lines re-priced by this build
# as of tip-off (345 lines, 10 games; FREEZE_LOG 43): k = 0.363, 90% interval
# by game bootstrap -0.02 to 0.82 — two nights is not much, hence the refit.
# Log loss there: raw P_side 0.707 (worse than a coin flip, 0.693), calibrated
# 0.686. At k = 0.36 a P_side of 0.60 / 0.70 / 0.80 / 0.90 posts 54 / 58 / 62 /
# 69.
#
START_SLOPE = float(os.getenv("NBA_CONF_SLOPE", "0.36") or 0.36)
SLOPE_PRIOR_SD = 0.15
MIN_SLOPE_LINES = int(os.getenv("NBA_CONF_SLOPE_MIN", "150") or 150)
_slope_cache = {"by_version": {}, "at": 0.0}


def _logit(p: float) -> float:
    p = min(max(float(p), 1e-6), 1 - 1e-6)
    return math.log(p / (1.0 - p))


def calibrated_p(p_side, p_push=0.0, k: float = None):
    """The calibrated chance the lean hits, 0-1. None when p_side is missing."""
    if not isinstance(p_side, (int, float)):
        return None
    pp = float(p_push) if isinstance(p_push, (int, float)) else 0.0
    p = float(p_side) / (1.0 - pp) if pp < 0.999 else float(p_side)
    k = START_SLOPE if k is None else float(k)
    return _sigmoid(k * _logit(p))


def slope(version: str = None) -> dict:
    """{k, basis, n} — the version's own fitted slope once it has
    MIN_SLOPE_LINES graded priced lines, else START_SLOPE. Never raises."""
    from . import versions as _v
    ver = version or _v.MODEL_VERSION
    now = time.time()
    try:
        if now - _slope_cache["at"] > FIT_TTL:
            _slope_cache["at"] = now        # one attempt per TTL, success or not —
            from . import store as _store   # a scan prices hundreds of rows
            d = _store._get("/api/nba/calibration") or {}
            _slope_cache["by_version"] = d.get("slopes") or {}
        f = (_slope_cache["by_version"] or {}).get(ver) or {}
        if isinstance(f.get("k"), (int, float)) and int(f.get("n") or 0) >= MIN_SLOPE_LINES:
            return {"k": float(f["k"]), "n": int(f["n"]),
                    "basis": f"fitted on {int(f['n'])} graded lines of {ver}"}
        # A NEW version has no graded lines of its own yet (FREEZE_LOG 82): use
        # the newest EARLIER version's own fit (one version, never a pool)
        # rather than the hand-set starting slope, which is more confident
        # than every fitted one (0.04-0.31 against 0.36).
        tags = _v.tags()
        if ver in tags:
            for older in reversed(tags[:tags.index(ver)]):
                g = (_slope_cache["by_version"] or {}).get(older) or {}
                if isinstance(g.get("k"), (int, float)) and int(g.get("n") or 0) >= MIN_SLOPE_LINES:
                    return {"k": float(g["k"]), "n": int(g["n"]),
                            "basis": (f"fitted on {int(g['n'])} graded lines of {older} "
                                      f"({ver} has {int(f.get('n') or 0)} so far)")}
        return {"k": START_SLOPE, "n": int(f.get("n") or 0),
                "basis": (f"starting slope ({int(f.get('n') or 0)} of {MIN_SLOPE_LINES} "
                          f"graded lines of {ver} so far)")}
    except Exception:  # noqa: BLE001 — Rule 2
        return {"k": START_SLOPE, "n": 0, "basis": "starting slope (fit unavailable)"}


def refit_and_store(days: int = 120) -> dict:
    """Fit on the record and store the result on the backend. Returns
    {regular: fit, preseason: fit, stored: bool}. The Monday job runs this."""
    from . import store as _store
    out = {"regular": {}, "preseason": {}, "stored": False}
    try:
        picks = _store.picks_for(since_days=days, preseason="all") or []
        out["regular"] = fit(picks, "regular")
        out["preseason"] = fit(picks, "preseason")
        d = _store._post("/api/nba/calibration", {"fit": out["regular"],
                                                    "preseason_fit": out["preseason"]}) or {}
        out["stored"] = bool(d.get("ok"))
        _fit_cache.update({"fit": out["regular"], "at": time.time()})
        log.warning("nba calibration: regular n=%s eligible=%s (%s) | preseason n=%s auc=%s | stored=%s",
                    out["regular"].get("n"), out["regular"].get("eligible"),
                    out["regular"].get("why") or "gate open", out["preseason"].get("n"),
                    out["preseason"].get("auc"), out["stored"])
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba calibration refit failed: %s", exc)
    return out


def lines(res: dict) -> list:
    """Monday-log lines for a refit result."""
    L = []
    for pop in ("regular", "preseason"):
        f = res.get(pop) or {}
        if not f:
            continue
        if not f.get("coef"):
            L.append(f"NBA | CALIBRATION | {pop}: {f.get('why') or 'no fit'}")
            continue
        L.append(f"NBA | CALIBRATION | {pop} | n={f['n']} (gate {f.get('min_graded')}) | "
                 f"{'APPLIED' if f.get('eligible') and pop == 'regular' and active(f) else 'proposal only'} | "
                 f"intercept {f['intercept']} | coef evr {f['coef'][0]}, raw {f['coef'][1]}, "
                 f"combo {f['coef'][2]}, cv {f['coef'][3]} | AUC {f.get('auc')} | Brier {f.get('brier')} | "
                 f"log loss {f.get('logloss')} | base rate {f.get('base_rate_pct')}%"
                 + (f" | {f['why']}" if f.get("why") else ""))
        for band, b in (f.get("bands") or {}).items():
            L.append(f"NBA | CALIBRATION |   pred {band:<6} n={b['n']:>3} | predicted {b['pred_pct']}% | observed {b['hit_pct']}%")
    return L
