"""Confidence that means the chance a play hits; edge that means value against
break-even — SHADOW (FREEZE_LOG 33).

Operator, 2026-10-19: "Make confidence mean the chance a play hits, and edge
mean value against break-even ... Fit a walk-forward calibration map (isotonic
or logistic) from raw P(side) to realized hit rate on unselected priced plays,
per prop. Keep the evidence score as a separate minimum-data requirement, not
part of the number ... Fix a forward test now ... Show both numbers in shadow
until it passes."

What the posted picks said (2026.07.23-bp-a2, the only version with a sample):
    prop                    n    shown   P(side)  hit rate (95% CI)
    Break Points Won       179   70.8    64.0     54.2 (46.9-61.3)
    Fantasy Score           76   69.2    69.2     53.9 (42.8-64.7)
    Player Total Games Won 113   70.3    70.3     52.2 (43.1-61.2)
Break Points' gap of 16.6 = evidence blend +6.8 + P(side) above the hit rate
+9.8 (miscalibration and selection together — only unselected plays can split
them). Resolution was ~0: among posted plays a higher P(side) did not hit more.

THE MAP IS LOGISTIC, NOT ISOTONIC. The board carries ~30 Player Total Games
Won, ~7 Fantasy Score and 1-5 Break Points lines a day; isotonic steps need
hundreds of plays per prop before they mean anything. The map is Platt scaling
of the model's own P(over),
    logit P(over) = c + b x logit(raw P(over))
per prop and per model version, on the UNSELECTED graded priced plays, with a
prior centred on the identity — c ~ N(0, 0.25^2), b ~ N(1, 0.5^2) — so it is
the model's own number until graded plays move it. The widths were chosen by
simulation at the board's sample sizes (12 plausible miscalibrations x 60
replications): the lowest error against the truth at every n from 30 to 500,
ahead of the raw number from n = 30 and of a flat prior everywhere. A prop is
fitted from its 30th graded play; before that its map is the identity.

Per mixture prop, every pricing carries (shadow; nothing posted moves):
  p_side_raw     the mixture's probability of the lean side, no evidence blend
  p_side_cal     the walk-forward map of it
  shadow_conf    100 x p_side_cal — the confidence that means the chance it hits
  ev_pts         100 x (p_side_cal - the format's break-even), points per leg
  evidence_ok    the minimum-data requirement, kept OUT of the number: the
                 confidence engine's data ceiling >= 75 (not tour-average/thin)
"""
from __future__ import annotations

import logging
import math
import os
import threading
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.calibration")

BREAK_EVEN = 0.5774          # per leg, two-pick power play at 3x: (1/3) ** 0.5
# Per-leg break-even by pick format. Standard lines on both books pay 3x on a
# two-pick power play (p^2 x 3 = 1). A demon's payout is boosted per pick and
# is not on the board feed, so it is held to the standard bar — stricter than
# its own — flagged, and left out of the break-even test.
BREAK_EVENS = {"standard": BREAK_EVEN}
MIX_PROPS = ("Break Points Won", "Player Total Games Won", "Fantasy Score")
MIN_FIT_N = 30               # graded unselected plays before a prop's first fit
PRIOR_SD_BIAS = 0.25         # c ~ N(0, 0.25^2)
PRIOR_SD_SLOPE = 0.5         # b ~ N(1, 0.5^2)
EVIDENCE_MIN_CEILING = 75    # minimum-data requirement (data ceiling)
MAP_KEY = "calmap_v2|{prop}|{version}"
_maps: dict = {"by": {}}       # (prop, version) -> (loaded_at, map or None)
_state = {"last_fit": None, "daily": {"next_at": None}}


def _version():
    from . import database as db
    return db.MODEL_VERSION


def _logit(p) -> float:
    p = min(0.99, max(0.01, float(p)))
    return math.log(p / (1.0 - p))


def _sig(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _load_map(prop: str, version: str):
    """The prop's map for this version, re-read from the durable cache at most
    every 15 minutes per key (other workers pick a refit up within that)."""
    now = time.time()
    key = (prop, version)
    hit = _maps["by"].get(key)
    if hit is not None and now - hit[0] < 900:
        return hit[1]
    try:
        from . import database as db
        m = db.cache_get(MAP_KEY.format(prop=prop, version=version))
    except Exception:  # noqa: BLE001
        m = None
    m = m if isinstance(m, dict) and isinstance(m.get("b"), (int, float)) else None
    _maps["by"][key] = (now, m)
    return m


def _map_side(m: dict, p_side_raw: float, side: str) -> float:
    """A side's calibrated probability: the map acts on P(over), so a bias in
    the model's P(over) moves OVER and UNDER leans in opposite directions."""
    po = p_side_raw if side == "OVER" else 1.0 - p_side_raw
    pc = _sig(m["c"] + m["b"] * _logit(po))
    return pc if side == "OVER" else 1.0 - pc


def _map_name(prop: str, variant: str = "") -> str:
    """A variant (e.g. "rel", Break Points' reliability-weighted probability,
    FREEZE_LOG 34) has its own map: a different raw number, a different law."""
    return f"{prop}|{variant}" if variant else prop


def apply(prop: str, p_side_raw: float, side: str = "OVER", version: str = None, variant: str = ""):
    """(p_side_cal, map_n): the calibrated probability; identity without a map."""
    m = _load_map(_map_name(prop, variant), version or _version())
    if not m:
        return p_side_raw, 0
    return _map_side(m, p_side_raw, side), m.get("n", 0)


def shadow(prop_type: str, lean: str, p_over, data_ceiling, posted_conf,
           odds_type: str = "standard", variant: str = "") -> dict | None:
    if prop_type not in MIX_PROPS or not isinstance(p_over, (int, float)):
        return None
    lean = (lean or "").upper()
    if lean not in ("OVER", "UNDER"):
        return None
    p_raw = float(p_over) if lean == "OVER" else 1.0 - float(p_over)
    p_cal, n = apply(prop_type, p_raw, lean, variant=variant)
    fmt = (odds_type or "standard").lower()
    be = BREAK_EVENS.get(fmt, BREAK_EVEN)
    return {"p_side_raw": round(p_raw, 4), "p_side_cal": round(p_cal, 4),
            "shadow_conf": round(100.0 * p_cal, 1),
            "ev_pts": round(100.0 * (p_cal - be), 1),
            "evidence_ok": bool(isinstance(data_ceiling, (int, float)) and data_ceiling >= EVIDENCE_MIN_CEILING),
            "data_ceiling": data_ceiling, "posted_conf": posted_conf, "map_n": n,
            "odds_type": fmt, "break_even": be,
            "break_even_basis": ("two-pick power play at 3x" if fmt in BREAK_EVENS
                                 else "the standard bar — this format's payout is not on the board feed")}


def _platt_fit(pairs, sd_c: float = PRIOR_SD_BIAS, sd_b: float = PRIOR_SD_SLOPE) -> dict:
    """Posterior mode of (c, b) and its spread — Newton on the likelihood plus
    the identity prior. pairs: (raw P(over), 1.0 if the over hit else 0.0)."""
    xs = [(_logit(p), float(y)) for p, y in pairs]

    def info(c, b):
        icc, ibb, icb = 1.0 / sd_c ** 2, 1.0 / sd_b ** 2, 0.0
        for x, _ in xs:
            mu = _sig(c + b * x)
            w = mu * (1.0 - mu)
            icc += w
            ibb += w * x * x
            icb += w * x
        return icc, ibb, icb

    c, b = 0.0, 1.0
    for _ in range(60):
        gc, gb = -c / sd_c ** 2, -(b - 1.0) / sd_b ** 2
        for x, y in xs:
            r = y - _sig(c + b * x)
            gc += r
            gb += r * x
        icc, ibb, icb = info(c, b)
        det = icc * ibb - icb * icb
        dc, db = (ibb * gc - icb * gb) / det, (icc * gb - icb * gc) / det
        c, b = c + dc, b + db
        if abs(dc) + abs(db) < 1e-10:
            break
    icc, ibb, icb = info(c, b)
    det = icc * ibb - icb * icb
    return {"c": round(c, 4), "b": round(b, 4), "sd_c": round(math.sqrt(ibb / det), 4),
            "sd_b": round(math.sqrt(icc / det), 4), "n": len(xs)}


def _over_pairs(rows, key: str = "p_side_raw"):
    """(raw P(over), over hit) from side-folded rows."""
    return [((float(r[key]) if r["side"] == "OVER" else 1.0 - float(r[key])),
             (r["hit"] if r["side"] == "OVER" else 1.0 - r["hit"])) for r in rows]


def _norm(s) -> str:
    import unicodedata as _ud
    return " ".join("".join(c for c in _ud.normalize("NFKD", str(s or "")) if not _ud.combining(c))
                    .lower().replace("-", " ").split())


def _graded_mix(version: str = None, lo_ts: float = None, hi_ts: float = None):
    """Graded mixture-prop priced plays with the side, P(side) and the hit.
    Rows priced before the shadow existed (10/18-19) stored P(over) but no side:
    for all three props the lean IS "OVER if P(over) >= 0.5" (main.py, the
    probability-base blocks), so the side is derived from it — flagged."""
    from . import database as db
    from .priced_plays import PREFIX
    out = []
    for r in db.cache_values_with_prefix(PREFIX, limit=60000):
        if r.get("prop_type") not in MIX_PROPS or r.get("status") != "graded":
            continue
        if version and r.get("model_version") != version:
            continue
        st = float(r.get("start_ts") or r.get("priced_at") or 0)
        if (lo_ts and st < lo_ts) or (hi_ts and st >= hi_ts):
            continue
        side, line, act = (r.get("side") or "").upper(), r.get("line"), r.get("actual")
        p_side = r.get("p_side_raw")
        derived = False
        if not isinstance(p_side, (int, float)) and isinstance(r.get("p_over"), (int, float)):
            po = float(r["p_over"])
            side, p_side, derived = ("OVER", po, True) if po >= 0.5 else ("UNDER", 1.0 - po, True)
        if side not in ("OVER", "UNDER") or not isinstance(line, (int, float)) or not isinstance(act, (int, float)):
            continue
        if act == line or not isinstance(p_side, (int, float)):
            continue                  # a push settles nothing
        r = dict(r, side=side, p_side_raw=float(p_side), derived_side=derived,
                 hit=1.0 if ((act > line) if side == "OVER" else (act < line)) else 0.0)
        out.append(r)
    return out


def _mark_posted(rows) -> int:
    """Flag the priced plays that were POSTED (the selected subset): a pick on
    the same player, prop, line and side, generated in the 48 hours before the
    match. The line must match — a row holds the LATEST pre-match pricing, and a
    pick at another line is a different bet with a different P(side)."""
    from . import database as db
    idx: dict = {}
    for p in db.all_picks():
        if p.get("excluded_from_record") or p.get("prop_type") not in MIX_PROPS:
            continue
        g = p.get("generated_at")
        try:
            gt = datetime.fromisoformat(str(g).replace("Z", "+00:00"))
            if gt.tzinfo is None:
                gt = gt.replace(tzinfo=timezone.utc)
        except Exception:  # noqa: BLE001
            continue
        idx.setdefault((_norm(p.get("player")), p["prop_type"]), []).append(
            (gt.timestamp(), p.get("line"), (p.get("lean") or "").upper(), p.get("confidence")))
    n = 0
    for r in rows:
        r["posted"], r["posted_shown"] = False, None
        st = float(r.get("start_ts") or 0)
        for gts, line, lean, conf in idx.get((_norm(r.get("player")), r["prop_type"]), []):
            if (st - 48 * 3600 <= gts <= st + 3 * 3600 and isinstance(line, (int, float))
                    and abs(float(line) - float(r["line"])) < 0.01 and lean == r["side"]):
                r["posted"], r["posted_shown"] = True, conf
                n += 1
                break
    return n


def fit_maps() -> dict:
    """Refit each prop's map on the UNSELECTED graded priced plays of the CURRENT
    model version — posted plays are left out, so the map is not bent by the
    selection it is measured against (walk-forward: what is graded now
    calibrates what is priced next)."""
    from . import database as db
    ver = _version()
    rows = _graded_mix(version=ver)
    try:
        _mark_posted(rows)
    except Exception:  # noqa: BLE001
        logger.exception("CALIBRATION posted join failed — fitting on every priced play")
    res = {}
    for prop in MIX_PROPS:
        un = [r for r in rows if r["prop_type"] == prop and not r.get("posted")]
        if len(un) < MIN_FIT_N:
            res[prop] = {"n": len(un), "map": "identity (fewer than %d graded)" % MIN_FIT_N}
            continue
        m = _platt_fit(_over_pairs(un))
        m.update(kind="platt", fitted_at=time.time(), version=ver)
        db.cache_set(MAP_KEY.format(prop=prop, version=ver), m, ttl_seconds=None)
        res[prop] = {"n": m["n"], "map": "logit P(over) = %.3f + %.3f x raw (sd %.3f, %.3f)"
                     % (m["c"], m["b"], m["sd_c"], m["sd_b"])}
    # Break Points' reliability-weighted probability (FREEZE_LOG 34): its own map.
    name = _map_name("Break Points Won", "rel")
    un = [r for r in rows if r["prop_type"] == "Break Points Won" and not r.get("posted")
          and isinstance(r.get("p_side_rel"), (int, float))]
    if len(un) < MIN_FIT_N:
        res[name] = {"n": len(un), "map": "identity (fewer than %d graded)" % MIN_FIT_N}
    else:
        m = _platt_fit(_over_pairs(un, "p_side_rel"))
        m.update(kind="platt", fitted_at=time.time(), version=ver)
        db.cache_set(MAP_KEY.format(prop=name, version=ver), m, ttl_seconds=None)
        res[name] = {"n": m["n"], "map": "logit P(over) = %.3f + %.3f x raw (sd %.3f, %.3f)"
                     % (m["c"], m["b"], m["sd_c"], m["sd_b"])}
    _maps["by"].clear()
    _state["last_fit"] = dict(res, at=datetime.now(timezone.utc).isoformat(timespec="seconds"), version=ver)
    logger.info("CALIBRATION | maps fitted | %s", _state["last_fit"])
    return _state["last_fit"]


# ── THE FORWARD TEST, PRE-REGISTERED 2026-10-19 BEFORE ANY RESULT (FREEZE_LOG 33) ──
# Sample   every graded priced play of Break Points Won, Player Total Games Won
#          and Fantasy Score (both books, bot and website pricer), match start
#          2026-10-20 .. 2026-11-02 ET; pushes excluded; per model version,
#          never pooled. The three props are scored TOGETHER per version (the
#          board is one board, and Break Points alone prices 1-5 lines a day),
#          and each prop is reported on its own. Only plays priced with a FITTED
#          map count (map_n >= 30 at pricing): before its first fit a prop's
#          shadow number is the raw P(side), reported as the raw read.
# Test A   calibration of the SHADOW confidence as shown at pricing: bands
#          50-55, 55-60, 60-65, 65-70, 70+; every band with >= 30 graded plays
#          must have its mean stated probability inside the Wilson interval of
#          its realized hit rate — family-wise 95% (Bonferroni over the tested
#          bands, so a calibrated number passes 95% of the time, not ~80%) —
#          and at least two bands must be tested. The posted confidence's bands
#          are reported beside it (comparison only).
# Test B   break-even: STANDARD-line plays (the format whose payout, and so
#          break-even, is known) meeting the data requirement with ev_pts > 0 —
#          the set the EV floor admits; the EV ranking picks the board from it
#          on the calibrated number itself, so the map's promise carries to
#          whatever it picks — at least 100, must hit above 57.74%, AND their
#          mean stated probability must lie inside the 95% Wilson interval of
#          their realized hit rate (they clear break-even by the predicted
#          margin). Reported beside, not scored: the like-for-like shadow board
#          (each match day's posted mixture slots refilled by EV, one per match,
#          two per prop) and the board actually posted, with the margin the
#          shadow numbers predicted for it.
# Decision both tests pass for a version -> its mixture props move to the shadow
#          numbers (calibrated confidence, EV ranking and floor), EXCEPT a prop
#          whose own tested band (>= 30 plays) fails Test A. Under-sampled at
#          11/02 (Test B < 100 or fewer than two tested bands): extended once by
#          a week; still under-sampled at 11/09 -> reported, nothing moves.
FT_START, FT_END = "2026-10-20", "2026-11-02"
BANDS = [(50, 55), (55, 60), (60, 65), (65, 70), (70, 101)]

# ── BREAK POINTS' RELIABILITY-WEIGHTED PROBABILITY, PRE-REGISTERED 2026-10-19 ──
# (FREEZE_LOG 34, bp-rel-1; written before any live result.) Evidence before
# the test: the corpus walk-forward holdout (log score -1.6749 vs -1.6989 live,
# RPS 0.7460 vs 0.7578, calibration error 3.60 vs 4.68 points).
# Sample   every graded Break Points Won priced play carrying both numbers,
#          match start 2026-10-20 .. 11-02 ET, pushes excluded, per model version.
# Test     paired, on the same plays: the reliability-weighted P(side) must beat
#          the raw mixture P(side) on BOTH log loss and Brier score, over at
#          least 50 plays (Break Points prices 1-5 lines a day).
# Decision it wins -> it becomes the input of Break Points' calibrated shadow
#          number (still shadow: the posted number moves only under FREEZE_LOG
#          33's test). Under 50 at 11/02 -> extended once, to 11/16; still under
#          50 then -> reported with its intervals, nothing moves.
REL_MIN_N = 50


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (c - h, c + h)


def _bands(rows, key):
    """Hit rate per confidence band against its mean stated probability. The
    intervals are FAMILY-WISE 95% (Bonferroni over the bands tested): with a
    plain 95% interval on each of four or five bands, a perfectly calibrated
    number would fail one about one time in five."""
    from statistics import NormalDist
    groups = []
    for lo, hi in BANDS:
        b = [r for r in rows if isinstance(r.get(key), (int, float)) and lo <= r[key] < hi]
        if b:
            groups.append((lo, hi, b))
    k_tested = max(1, sum(1 for _, _, b in groups if len(b) >= 30))
    z = NormalDist().inv_cdf(1.0 - 0.025 / k_tested)
    out = []
    for lo, hi, b in groups:
        k = sum(r["hit"] for r in b)
        stated = sum(r[key] for r in b) / len(b) / 100.0
        ci = wilson(k, len(b), z)
        out.append({"band": f"{lo}-{hi if hi < 101 else ''}", "n": len(b), "stated": round(stated, 3),
                    "hit": round(k / len(b), 3), "ci": [round(ci[0], 3), round(ci[1], 3)], "z": round(z, 3),
                    "tested": len(b) >= 30, "pass": (ci[0] <= stated <= ci[1]) if len(b) >= 30 else None})
    return out


def _set_stats(rows, key: str, scale: float = 100.0) -> dict:
    """n, mean stated probability, realized hit rate, its 95% Wilson interval,
    and the margin over break-even both predicted (stated) and realized."""
    rows = [r for r in rows if isinstance(r.get(key), (int, float))]
    if not rows:
        return {"n": 0}
    k = sum(r["hit"] for r in rows)
    n = len(rows)
    st = sum(float(r[key]) for r in rows) / n / scale
    ci = wilson(k, n)
    return {"n": n, "stated": round(st, 3), "hit": round(k / n, 3), "ci": [round(ci[0], 3), round(ci[1], 3)],
            "predicted_margin": round(st - BREAK_EVEN, 3), "realized_margin": round(k / n - BREAK_EVEN, 3),
            "_hit": k / n, "_stated": st, "_ci": ci}


def _public(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


def _et():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001
        return timezone(timedelta(hours=-4))


def _scored(rs) -> dict:
    """Tests A and B on one set of rows (a version's three props, or one prop)."""
    live = [r for r in rs if r["map_live"]]
    a = _bands(live, "shadow_conf")
    tested = [b for b in a if b["tested"]]
    b = _set_stats([r for r in live if r["eligible"]], "shadow_conf")
    test_b = bool(b["n"] >= 100 and b["_hit"] > BREAK_EVEN and b["_ci"][0] <= b["_stated"] <= b["_ci"][1])
    posted = [r for r in rs if r.get("posted")]
    return {"n": len(rs), "n_map_live": len(live),
            "raw_read_before_map": _public(_set_stats([r for r in rs if not r["map_live"]], "p_side_raw", 1.0)),
            "test_a_bands": a, "test_a_pass": bool(len(tested) >= 2 and all(x["pass"] for x in tested)),
            "failed_bands": [x["band"] for x in tested if not x["pass"]], "tested_bands": len(tested),
            "posted_conf_bands": _bands(live, "posted_conf"),
            "test_b": dict(_public(b), passed=test_b),
            "posted_board": {"shown": _public(_set_stats(posted, "posted_shown")),
                             "shadow": _public(_set_stats(posted, "shadow_conf"))}}


def forward_test(start: str = FT_START, end: str = FT_END) -> dict:
    et = _et()
    lo = datetime.fromisoformat(start).replace(tzinfo=et).timestamp()
    hi = (datetime.fromisoformat(end) + timedelta(days=1)).replace(tzinfo=et).timestamp()
    rows = _graded_mix(lo_ts=lo, hi_ts=hi)
    try:
        n_posted = _mark_posted(rows)
    except Exception:  # noqa: BLE001
        logger.exception("CALIBRATION posted join failed (forward test reports without it)")
        n_posted = None
    for r in rows:
        r["map_live"] = bool((r.get("map_n") or 0) >= MIN_FIT_N and isinstance(r.get("shadow_conf"), (int, float)))
        r["eligible"] = bool(r["map_live"] and r.get("evidence_ok") and isinstance(r.get("ev_pts"), (int, float))
                             and r["ev_pts"] > 0 and (r.get("odds_type") or "standard") in BREAK_EVENS)
    out = {"window": [start, end], "break_even": BREAK_EVEN, "min_fit_n": MIN_FIT_N,
           "posted_matched": n_posted, "by_version": {}}
    for ver in sorted({str(r.get("model_version")) for r in rows}):
        rv = [r for r in rows if str(r.get("model_version")) == ver]
        res = _scored(rv)
        res["by_prop"] = {p: _scored([r for r in rv if r["prop_type"] == p]) for p in MIX_PROPS
                          if any(r["prop_type"] == p for r in rv)}
        if res["tested_bands"] < 2 or res["test_b"]["n"] < 100:
            res["verdict"] = "under-sampled — extend once by a week (to 11/09)"
        elif res["test_a_pass"] and res["test_b"]["passed"]:
            res["verdict"] = "PASSES"
            res["switch"] = {p: ("moves to the shadow numbers" if not v["failed_bands"]
                                 else "stays in shadow — its own band failed: " + ", ".join(v["failed_bands"]))
                             for p, v in res["by_prop"].items()}
        else:
            res["verdict"] = "DOES NOT PASS — stays in shadow"
        # The like-for-like shadow board: each ET match day's POSTED mixture
        # slots refilled from that day's eligible plays by EV, one play per
        # match and two per prop (the board's own walk). Reported only.
        days: dict = {}
        for r in rv:
            days.setdefault(datetime.fromtimestamp(float(r.get("start_ts") or 0), et).strftime("%Y-%m-%d"), []).append(r)
        picked = []
        for _d, rd in sorted(days.items()):
            slots = sum(1 for r in rd if r.get("posted"))
            seen, per_prop, took = set(), {}, 0
            for r in sorted((r for r in rd if r["eligible"]), key=lambda r: -float(r["ev_pts"])):
                if took >= slots:
                    break
                if r.get("event_id") in seen or per_prop.get(r["prop_type"], 0) >= 2:
                    continue
                seen.add(r.get("event_id"))
                per_prop[r["prop_type"]] = per_prop.get(r["prop_type"], 0) + 1
                picked.append(r)
                took += 1
        res["shadow_board_by_ev"] = _public(_set_stats(picked, "shadow_conf"))
        res["bp_reliability_paired"] = _paired_rel([r for r in rv if r["prop_type"] == "Break Points Won"])
        out["by_version"][ver] = res
    return out


def _paired_rel(rows) -> dict:
    """FREEZE_LOG 34's paired test: raw vs reliability-weighted P(side), same plays."""
    rs = [r for r in rows if isinstance(r.get("p_side_rel"), (int, float))]
    n = len(rs)
    if not n:
        return {"n": 0, "verdict": "no graded plays with both numbers yet"}

    def scores(key):
        ll = br = 0.0
        for r in rs:
            p = min(1 - 1e-6, max(1e-6, float(r[key])))
            h = r["hit"]
            ll -= h * math.log(p) + (1 - h) * math.log(1 - p)
            br += (p - h) ** 2
        return ll / n, br / n
    ll_raw, br_raw = scores("p_side_raw")
    ll_rel, br_rel = scores("p_side_rel")
    wins = ll_rel < ll_raw and br_rel < br_raw
    return {"n": n, "log_loss": {"raw": round(ll_raw, 4), "rel": round(ll_rel, 4)},
            "brier": {"raw": round(br_raw, 4), "rel": round(br_rel, 4)},
            "hit": round(sum(r["hit"] for r in rs) / n, 3),
            "mean_p_side": {"raw": round(sum(r["p_side_raw"] for r in rs) / n, 3),
                            "rel": round(sum(r["p_side_rel"] for r in rs) / n, 3)},
            "verdict": (("WINS — becomes the input of Break Points' calibrated shadow number" if wins
                         else "DOES NOT WIN — the raw number stays the input")
                        if n >= REL_MIN_N else f"under-sampled (n {n} < {REL_MIN_N}) — extend once, to 11/16")}


def _calib_stats(rows) -> dict:
    """Calibration of the raw P(side): hit rate, log loss, Brier and its Murphy
    decomposition (equal-count bins), and the reliability curve."""
    n = len(rows)
    if n == 0:
        return {"n": 0}
    pr = sorted((float(r["p_side_raw"]), float(r["hit"])) for r in rows)
    k = sum(h for _, h in pr)
    obar = k / n
    ci = wilson(k, n)
    ll = -sum(h * math.log(max(1e-9, p)) + (1 - h) * math.log(max(1e-9, 1 - p)) for p, h in pr) / n
    brier = sum((p - h) ** 2 for p, h in pr) / n
    nb = 10 if n >= 100 else 5
    m = max(1, n // nb)
    rel = res = 0.0
    curve = []
    for i in range(0, n, m):
        b = pr[i:i + m]
        pb = sum(p for p, _ in b) / len(b)
        ob = sum(h for _, h in b) / len(b)
        rel += len(b) * (pb - ob) ** 2
        res += len(b) * (ob - obar) ** 2
        curve.append({"p": round(pb, 3), "hit": round(ob, 3), "n": len(b)})
    return {"n": n, "p_side": round(sum(p for p, _ in pr) / n, 3), "hit": round(obar, 3),
            "ci": [round(ci[0], 3), round(ci[1], 3)], "log_loss": round(ll, 4),
            "log_loss_coin": round(math.log(2), 4), "brier": round(brier, 4),
            "reliability": round(rel / n, 4), "resolution": round(res / n, 4),
            "uncertainty": round(obar * (1 - obar), 4), "curve": curve}


def measure(version: str = None) -> dict:
    """Step 1-2: calibration of each mixture prop's raw P(side) on EVERY graded
    priced play, per prop and model version (never pooled); the unselected and
    the POSTED subsets apart; and, where both are large enough, the gap between
    the shown confidence and the posted hit rate split three ways:
        evidence/caps   shown - P(side)            (the blend and the caps)
        miscalibration  P(side) - m(P(side))       (m: the map fitted on the
                                                    UNSELECTED plays)
        selection       m(P(side)) - hit           (posted plays hit less than
                                                    unselected plays of the same
                                                    P(side): the winner's curse)"""
    rows = _graded_mix(version=version)
    try:
        n_posted = _mark_posted(rows)
    except Exception:  # noqa: BLE001
        logger.exception("CALIBRATION posted join failed")
        n_posted = None
    out = {"posted_matched": n_posted, "break_even": BREAK_EVEN, "by": {}}
    for prop in MIX_PROPS:
        for ver in sorted({str(r.get("model_version")) for r in rows if r["prop_type"] == prop}):
            rs = [r for r in rows if r["prop_type"] == prop and str(r.get("model_version")) == ver]
            un = [r for r in rs if not r.get("posted")]
            po = [r for r in rs if r.get("posted")]
            res = {"all": _calib_stats(rs), "unselected": _calib_stats(un), "posted": _calib_stats(po),
                   "side_derived_from_p_over": sum(1 for r in rs if r.get("derived_side"))}
            if len(un) >= MIN_FIT_N:
                res["map_of_unselected"] = _platt_fit(_over_pairs(un))
            sh = [r for r in po if isinstance(r.get("posted_shown"), (int, float))]
            if len(un) >= MIN_FIT_N and len(sh) >= 10:
                mp = res["map_of_unselected"]
                n = len(sh)
                shown = sum(float(r["posted_shown"]) for r in sh) / n / 100.0
                praw = sum(r["p_side_raw"] for r in sh) / n
                mapped = sum(_map_side(mp, r["p_side_raw"], r["side"]) for r in sh) / n
                hit = sum(r["hit"] for r in sh) / n
                res["gap_split"] = {"n": n, "shown": round(shown, 3), "p_side_raw": round(praw, 3),
                                    "map_of_unselected": round(mapped, 3), "hit": round(hit, 3),
                                    "gap": round(shown - hit, 3), "evidence_and_caps": round(shown - praw, 3),
                                    "miscalibration": round(praw - mapped, 3), "selection": round(mapped - hit, 3)}
            out["by"][f"{prop} | {ver}"] = res
    return out


def board(limit: int = 80) -> list:
    """The upcoming mixture plays with BOTH numbers — the posted confidence and
    the shadow (calibrated) confidence and EV — to read beside the board."""
    from . import database as db
    from .priced_plays import PREFIX
    now = time.time()
    out = []
    for r in db.cache_values_with_prefix(PREFIX, limit=60000):
        if r.get("prop_type") not in MIX_PROPS or r.get("status") != "pending":
            continue
        if float(r.get("start_ts") or 0) < now - 3 * 3600 or not isinstance(r.get("shadow_conf"), (int, float)):
            continue
        out.append({k: r.get(k) for k in ("player", "opponent", "prop_type", "line", "side", "posted_conf",
                                          "shadow_conf", "ev_pts", "evidence_ok", "p_side_raw", "map_n",
                                          "p_side_rel", "shadow_conf_rel", "ev_pts_rel", "rel_reliability",
                                          "odds_type", "model_version", "start_ts")})
    out.sort(key=lambda x: -float(x.get("ev_pts") if isinstance(x.get("ev_pts"), (int, float)) else -999))
    return out[:limit]


def status() -> dict:
    ver = _version()
    maps = {}
    for p in MIX_PROPS + (_map_name("Break Points Won", "rel"),):
        m = _load_map(p, ver)
        maps[p] = ({k: m.get(k) for k in ("c", "b", "sd_c", "sd_b", "n")} if m else None)
    return {"version": ver, "maps": maps, "min_fit_n": MIN_FIT_N,
            "prior": {"sd_bias": PRIOR_SD_BIAS, "sd_slope": PRIOR_SD_SLOPE},
            "break_even": BREAK_EVEN, "evidence_min_ceiling": EVIDENCE_MIN_CEILING,
            "last_fit": _state["last_fit"], "daily": _state["daily"]}


def start_daily() -> None:
    """Refit the maps at 07:05 and 13:35 ET, after each priced-play grading."""
    if (os.getenv("CALIBRATION_FIT", "1") or "1").strip().lower() not in ("1", "true", "yes", "on"):
        return

    def _next():
        now = datetime.now(_et())
        c = [now.replace(hour=h, minute=m, second=0, microsecond=0) for h, m in ((7, 5), (13, 35))]
        c = [x if x > now else x + timedelta(days=1) for x in c]
        return min(c).astimezone(timezone.utc)

    def _loop():
        while True:
            nxt = _next()
            _state["daily"]["next_at"] = nxt.isoformat(timespec="seconds")
            time.sleep(max(60.0, (nxt - datetime.now(timezone.utc)).total_seconds()))
            try:
                fit_maps()
            except Exception:  # noqa: BLE001
                logger.exception("CALIBRATION fit failed")

    threading.Thread(target=_loop, name="calibration-fit", daemon=True).start()
