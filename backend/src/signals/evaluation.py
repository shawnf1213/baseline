"""
Weekly per-signal evaluation — FREEZE_LOG entry 17.

The standing rule: one section per signal in the Monday calibration log —
hit rate posted vs signal-only, lean flips and which side was right, mean
distance to the actual stat, coverage. Operator notes, 2026-10-15: never pool
across model versions; report the weather signal's OUTDOOR sample size beside
its results (most of the next six weeks is played indoors, so a weather
result on a handful of outdoor picks must say so).

Reads the record only. Nothing here feeds a projection, a confidence, a
qualification or a ranking.

Per graded pick (W or L; PUSH and VOID are left out) generated in the window
whose row carries a shadow-signal block, per signal, per model version:

  coverage   picks carrying the signal, how many it applied to, how many
             logged missing and the commonest reasons
  results    on picks where the signal produced a signal-only number:
               hit rate — posted (the recorded W/L) vs signal-only (its lean
               graded against the recorded stat and the line; a stat exactly
               on the line is a push and is left out of both)
               lean flips — and which side the result went
               mean distance to the recorded stat, posted vs signal-only
  weather    the status of every pick: outdoor with a signal-only number,
             outdoor logged only (no effect modelled for the prop), uncertain
             (retractable roof and rain), indoor (a known zero), missing

Fantasy Score leans logged before the 2026-10-15 shadow-lean correction carry
no `p_over_only` and were read on the old rule, so those rows count for
distance but not for the lean metrics (FREEZE_LOG, Phase 4).
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.signals.evaluation")

SIGNALS = ("market", "elo", "fatigue", "weather", "pressure", "motivation", "combined", "bp_no_ta")
WINDOW_DAYS = 30
MIN_SAMPLE = 20          # below this a section prints counts and says the sample is too small
_MIX_PROPS = {"Fantasy Score", "Player Total Games Won", "Break Points Won"}


def _block(raw):
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw:
        try:
            v = json.loads(raw)
            return v if isinstance(v, dict) else {}
        except Exception:  # noqa: BLE001
            return {}
    return {}


def _side_right(lean, actual, line):
    """True / False for a lean against the recorded stat, None for a push or
    when either number is missing."""
    if lean not in ("OVER", "UNDER") or not isinstance(actual, (int, float)) or not isinstance(line, (int, float)):
        return None
    if float(actual) == float(line):
        return None
    return (float(actual) > float(line)) if lean == "OVER" else (float(actual) < float(line))


def _weather_status(w: dict) -> str:
    if not isinstance(w, dict) or not w:
        return "absent"
    if w.get("missing"):
        return "missing"
    if w.get("uncertain"):
        return "uncertain"
    if str(w.get("reason") or "").startswith("indoor"):
        return "indoor"
    if w.get("applies") and isinstance(w.get("multipliers"), dict):
        return "outdoor"
    if isinstance((w.get("inputs") or {}).get("conditions"), dict):
        return "outdoor_logged_only"
    return "other"


def _pct(a, n):
    return round(100.0 * a / n, 1) if n else None


def _section(rows: list, name: str) -> dict:
    """One signal, one model version."""
    carrying = [(p, b) for p, b in rows if isinstance(b.get(name), dict)]
    out = {"picks": len(carrying)}
    if not carrying:
        return out
    sig = [(p, b[name]) for p, b in carrying]
    out["applied"] = sum(1 for _, s in sig if s.get("applies") and not s.get("missing"))
    miss = [str(s.get("reason") or "?")[:70] for _, s in sig if s.get("missing")]
    out["missing"] = len(miss)
    out["missing_reasons"] = Counter(miss).most_common(3)
    if name == "weather":
        st = Counter(_weather_status(s) for _, s in sig)
        out["status"] = dict(st)
        out["outdoor_n"] = st.get("outdoor", 0)
    numbered = [(p, s) for p, s in sig if isinstance(s.get("projection_only"), (int, float))]
    out["with_number"] = len(numbered)
    # Confidence-only signals (motivation) and the combined preview: the hit
    # rate of the picks the signal would have marked up, down or left alone.
    # `provisional` passes through (the combined preview carries it).
    buckets = {"up": [0, 0], "down": [0, 0], "none": [0, 0]}
    flags = Counter()
    prov = False
    for p, s in sig:
        prov = prov or bool(s.get("provisional"))
        flags.update((s.get("flags_fired") or {}).keys())
        co = s.get("confidence_only")
        cur = (s.get("current") or {}).get("confidence", p.get("confidence"))
        if not isinstance(co, (int, float)) or not isinstance(cur, (int, float)):
            continue
        d = float(co) - float(cur)
        b = "up" if d > 0 else "down" if d < 0 else "none"
        buckets[b][0] += 1
        buckets[b][1] += 1 if p.get("result") == "W" else 0
    if any(v[0] for v in buckets.values()):
        out["confidence_adjusted"] = {k: {"n": v[0], "hit_pct": _pct(v[1], v[0])} for k, v in buckets.items()}
    if flags:
        out["flags"] = dict(flags)
    out["provisional"] = prov
    # hit rates and flips
    n_lean = hit_p = hit_s = 0
    flips = flips_sig = flips_post = flips_push = 0
    for p, s in numbered:
        if p.get("prop_type") == "Fantasy Score" and name != "bp_no_ta" and "p_over_only" not in s:
            continue                       # pre-correction FS lean: distance only
        ls, lp = s.get("lean_only"), p.get("lean")
        r_sig = _side_right(ls, p.get("result_value"), p.get("line"))
        posted_right = p.get("result") == "W"
        if r_sig is None:
            if ls and lp and ls != lp:
                flips += 1
                flips_push += 1
            continue
        n_lean += 1
        hit_p += 1 if posted_right else 0
        hit_s += 1 if r_sig else 0
        if ls != lp:
            flips += 1
            if r_sig:
                flips_sig += 1
            elif posted_right:
                flips_post += 1
    out.update({"n_lean": n_lean, "hit_posted_pct": _pct(hit_p, n_lean), "hit_signal_pct": _pct(hit_s, n_lean),
                "flips": flips, "flips_signal_right": flips_sig, "flips_posted_right": flips_post,
                "flips_push": flips_push})
    # distance to the recorded stat
    d_p, d_s = [], []
    for p, s in numbered:
        a, pp = p.get("result_value"), p.get("model_projection")
        if isinstance(a, (int, float)) and isinstance(pp, (int, float)):
            d_p.append(abs(float(pp) - float(a)))
            d_s.append(abs(float(s["projection_only"]) - float(a)))
    out.update({"n_dist": len(d_p),
                "mean_dist_posted": round(sum(d_p) / len(d_p), 3) if d_p else None,
                "mean_dist_signal": round(sum(d_s) / len(d_s), 3) if d_s else None,
                "sample_ok": n_lean >= MIN_SAMPLE})
    return out


# ── READINESS AGAINST THE ACTIVATION RULES (operator, 2026-10-16) ────────────
# Rule 1: ≥150 graded post-guard picks where the signal had data, or 4 weeks,
#         whichever is later; weather counts outdoor picks only.
# Rule 2: beats the posted numbers on the same picks in hit rate AND mean
#         distance from the actual result (n/a for a confidence-only signal).
# Rule 3: confidence no less accurate — each band hits at least as close to
#         its stated confidence as before (measured as the n-weighted mean
#         |hit% − stated| across bands).
# Rule 4: procedural (one at a time, a week apart, new model version).
# Rule 5: motivation needs ≥40 graded picks where a flag actually fired.
# "ready" here is a prompt to the operator, never a switch.
PROGRAM_START = "2026-10-14"
RULE_MIN_PICKS = 150
RULE_MIN_WEEKS = 4
RULE_MIN_FLAGS = 40
CONFIDENCE_ONLY = {"motivation"}
_BANDS = ((50, 60), (60, 65), (65, 70), (70, 75), (75, 80), (80, 85), (85, 90), (90, 101))


def _band_gap(pairs: list):
    """(n-weighted mean |hit% − stated confidence| across bands, per-band
    detail) over [(confidence, hit_bool)]."""
    bands = {}
    for conf, hit in pairs:
        if not isinstance(conf, (int, float)):
            continue
        for lo, hi in _BANDS:
            if lo <= conf < hi:
                b = bands.setdefault((lo, hi), [0, 0, 0.0])
                b[0] += 1
                b[1] += 1 if hit else 0
                b[2] += float(conf)
                break
    tot = sum(b[0] for b in bands.values())
    if not tot:
        return None, {}
    gap = sum(b[0] * abs(100.0 * b[1] / b[0] - b[2] / b[0]) for b in bands.values()) / tot
    detail = {"%d-%d" % k: {"n": b[0], "hit_pct": round(100.0 * b[1] / b[0], 1), "stated": round(b[2] / b[0], 1)}
              for k, b in sorted(bands.items())}
    return round(gap, 2), detail


def readiness(rows: list, now: datetime = None) -> dict:
    """Per signal, the activation rules measured on every graded pick since
    the program started. `rows` = [(pick, signals_block)] for graded picks."""
    now = now or datetime.now(timezone.utc)
    out = {"since": PROGRAM_START, "rules": {"min_picks": RULE_MIN_PICKS, "min_weeks": RULE_MIN_WEEKS,
                                            "min_flags_motivation": RULE_MIN_FLAGS}, "signals": {}}
    for name in SIGNALS:
        if name == "bp_no_ta":
            continue
        carrying = [(p, b[name]) for p, b in rows if isinstance(b.get(name), dict)]
        if not carrying:
            out["signals"][name] = {"n_with_data": 0, "ready": False, "why": ["no graded picks carry this signal yet"]}
            continue
        first = min((p.get("generated_at") or "") for p, _ in carrying if p.get("generated_at"))
        try:
            first_dt = datetime.fromisoformat(str(first).replace("Z", "+00:00"))
            if first_dt.tzinfo is None:
                first_dt = first_dt.replace(tzinfo=timezone.utc)
            weeks = round((now - first_dt).total_seconds() / (7 * 86400), 2)
        except Exception:  # noqa: BLE001
            weeks = None
        if name == "weather":
            data_rows = [(p, s) for p, s in carrying if _weather_status(s) == "outdoor"]
        else:
            data_rows = [(p, s) for p, s in carrying if s.get("applies") and not s.get("missing")]
        n = len(data_rows)
        # rule 2 and rule 3 material, on the picks where the signal had data
        hp = hs = nl = 0
        dp, ds = [], []
        band_posted, band_signal = [], []
        flags_fired = 0
        for p, s in data_rows:
            posted_right = p.get("result") == "W"
            conf = p.get("confidence")
            co = s.get("confidence_only")
            if (s.get("flags_fired") or {}):
                flags_fired += 1
            if name in CONFIDENCE_ONLY:
                band_posted.append((conf, posted_right))
                band_signal.append((co if isinstance(co, (int, float)) else conf, posted_right))
                continue
            if p.get("prop_type") == "Fantasy Score" and "p_over_only" not in s and isinstance(s.get("projection_only"), (int, float)):
                pass    # pre-correction lean: distance only (below)
            r_sig = _side_right(s.get("lean_only"), p.get("result_value"), p.get("line"))
            if r_sig is not None and not (p.get("prop_type") == "Fantasy Score" and "p_over_only" not in s):
                nl += 1
                hp += 1 if posted_right else 0
                hs += 1 if r_sig else 0
                band_posted.append((conf, posted_right))
                band_signal.append((co if isinstance(co, (int, float)) else conf, r_sig))
            a, pp, po = p.get("result_value"), p.get("model_projection"), s.get("projection_only")
            if all(isinstance(x, (int, float)) for x in (a, pp, po)):
                dp.append(abs(float(pp) - float(a)))
                ds.append(abs(float(po) - float(a)))
        hit_p, hit_s = _pct(hp, nl), _pct(hs, nl)
        dist_p = round(sum(dp) / len(dp), 3) if dp else None
        dist_s = round(sum(ds) / len(ds), 3) if ds else None
        gap_p, bands_p = _band_gap(band_posted)
        gap_s, bands_s = _band_gap(band_signal)
        r1 = n >= RULE_MIN_PICKS and isinstance(weeks, (int, float)) and weeks >= RULE_MIN_WEEKS
        if name in CONFIDENCE_ONLY:
            r2 = None
        else:
            r2 = (hit_p is not None and hit_s is not None and dist_p is not None and dist_s is not None
                  and hit_s > hit_p and dist_s < dist_p)
        r3 = (gap_p is not None and gap_s is not None and gap_s <= gap_p)
        r5 = (flags_fired >= RULE_MIN_FLAGS) if name == "motivation" else None
        why = []
        if not r1:
            why.append("rule 1: %d of %d picks with data, %s of %d weeks" % (n, RULE_MIN_PICKS, weeks, RULE_MIN_WEEKS))
        if r2 is False:
            why.append("rule 2: hit %s%% vs posted %s%%, distance %s vs %s" % (hit_s, hit_p, dist_s, dist_p))
        if not r3:
            why.append("rule 3: band gap %s vs posted %s" % (gap_s, gap_p))
        if r5 is False:
            why.append("rule 5: %d of %d picks with a flag fired" % (flags_fired, RULE_MIN_FLAGS))
        out["signals"][name] = {
            "n_with_data": n, "n_carrying": len(carrying), "first_seen": first, "weeks": weeks,
            "graded_leans": nl, "hit_posted_pct": hit_p, "hit_signal_pct": hit_s,
            "mean_dist_posted": dist_p, "mean_dist_signal": dist_s,
            "band_gap_posted": gap_p, "band_gap_signal": gap_s, "bands_posted": bands_p, "bands_signal": bands_s,
            "flags_fired": flags_fired if name == "motivation" else None,
            "rule1": r1, "rule2": r2, "rule3": r3, "rule5": r5,
            "ready": bool(r1 and (r2 is None or r2) and r3 and (r5 is None or r5)), "why": why,
            "note": ("confidence-only signal: rule 2 does not apply; rules 1, 3 and 5 decide"
                     if name in CONFIDENCE_ONLY else
                     "provisional preview, not a candidate for activation" if name == "combined" else None)}
    return out


def weekly(days: int = WINDOW_DAYS) -> dict:
    """Every signal's section, split by model version, over the last `days`."""
    from .. import database
    since = datetime.now(timezone.utc) - timedelta(days=int(days))
    picks = database.picks_recent(since=since)
    graded = [p for p in picks if p.get("result") in ("W", "L")]
    rows = []
    for p in graded:
        b = _block(p.get("signals"))
        if b and not b.get("error"):
            rows.append((p, b))
    by_ver = {}
    for p, b in rows:
        by_ver.setdefault(p.get("model_version") or "pre-a2", []).append((p, b))
    out = {"window_days": int(days), "since": since.isoformat(timespec="seconds"),
           "graded_picks": len(graded), "graded_with_signals": len(rows),
           "min_sample": MIN_SAMPLE, "signals": {}}
    for name in SIGNALS:
        out["signals"][name] = {ver: _section(vrows, name) for ver, vrows in by_ver.items()}
    # Readiness against the activation rules, on every graded pick since the
    # program started (not just the window).
    try:
        since_start = datetime.fromisoformat(PROGRAM_START).replace(tzinfo=timezone.utc)
        all_rows = []
        for p in database.picks_recent(since=since_start):
            if p.get("result") not in ("W", "L"):
                continue
            b = _block(p.get("signals"))
            if b and not b.get("error"):
                all_rows.append((p, b))
        out["readiness"] = readiness(all_rows)
    except Exception as exc:  # noqa: BLE001
        logger.exception("readiness failed")
        out["readiness"] = {"error": str(exc)[:160]}
    out["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return out
