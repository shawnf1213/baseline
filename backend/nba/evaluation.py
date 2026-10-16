"""
NBA weekly evaluation — the Monday log's NBA section.

OPERATOR, 2026-10-16: "Add an NBA section to the Monday weekly log: record
by prop type and confidence band, old versus new projection results for
each change, minutes accuracy, and the tracker's alert timing, split by
preseason and regular season." And item 9: "Report combo results by type."

EVERYTHING IS SPLIT TWICE: preseason against regular season (an exhibition
record says nothing about the season), and by model_version within each
(operator rule 2026-10-15: never pool across versions). The "old versus
new" tables read the per-pick ladder (drivers.projection_by_version) that
the board stores, so each shipped change is judged on the SAME picks: for
every graded pick, the lean each version's projection implied against the
posted line is scored against the result, and each version's distance to
the recorded stat is averaged.

Reads the record through nba.store (the backend API). Never raises; a
section that cannot be built says why.
"""

import json
import logging
import statistics as _st

log = logging.getLogger("baseline.nba.evaluation")

BANDS = ((60, 65), (65, 70), (70, 75), (75, 80), (80, 101))
COMBO_PROPS = ("pra", "pr", "pa", "ra")
MIN_SAMPLE = 20


def _drivers(p: dict) -> dict:
    d = p.get("drivers")
    if isinstance(d, dict):
        return d
    try:
        return json.loads(d) if d else {}
    except Exception:  # noqa: BLE001
        return {}


def _lean_of(projection, line):
    if not isinstance(projection, (int, float)) or not isinstance(line, (int, float)):
        return None
    if projection > line:
        return "OVER"
    if projection < line:
        return "UNDER"
    return None


def _hit(lean, line, actual):
    """W / L / PUSH for a lean against the recorded stat; None if unknowable."""
    if lean is None or not isinstance(actual, (int, float)) or not isinstance(line, (int, float)):
        return None
    if actual == line:
        return "PUSH"
    return "W" if (actual > line) == (lean == "OVER") else "L"


def _rate(rows: list) -> dict:
    w = sum(1 for r in rows if r.get("result") == "W")
    l = sum(1 for r in rows if r.get("result") == "L")
    pu = sum(1 for r in rows if r.get("result") == "PUSH")
    vd = sum(1 for r in rows if r.get("result") == "VOID")
    return {"n": len(rows), "w": w, "l": l, "push": pu, "void": vd,
            "hit_pct": round(w / (w + l) * 100, 1) if (w + l) else None}


def _by(rows: list, key) -> dict:
    out = {}
    for r in rows:
        out.setdefault(key(r), []).append(r)
    return out


def section(picks: list) -> dict:
    """One split (preseason OR regular) -> per model version tables."""
    graded = [p for p in picks if p.get("result") in ("W", "L", "PUSH")]
    out = {"picks": len(picks), "graded": len(graded), "versions": {}}
    for ver, rows in _by(graded, lambda p: p.get("model_version") or "untagged").items():
        v = {"graded": len(rows), "sample_ok": len(rows) >= MIN_SAMPLE,
             "record": _rate(rows), "by_prop": {}, "by_band": {}, "combos": {},
             "ladder": {}, "minutes": {}}
        for pt, rs in sorted(_by(rows, lambda p: p.get("prop_type") or "?").items()):
            v["by_prop"][pt] = _rate(rs)
        for lo, hi in BANDS:
            b = [p for p in rows if isinstance(p.get("confidence"), (int, float))
                 and lo <= p["confidence"] < hi]
            if b:
                v["by_band"][f"{lo}-{hi if hi < 101 else 100}"] = _rate(b)
        combos = [p for p in rows if p.get("prop_type") in COMBO_PROPS]
        singles = [p for p in rows if p.get("prop_type") not in COMBO_PROPS]
        v["combos"] = {"combo": _rate(combos), "single": _rate(singles),
                       "by_type": {pt: _rate(rs) for pt, rs in
                                   sorted(_by(combos, lambda p: p.get("prop_type")).items())}}
        # ── old versus new, on the same picks ────────────────────────────
        lad = {}
        for p in rows:
            d = _drivers(p)
            pbv = d.get("projection_by_version") or {}
            if not pbv and isinstance(p.get("projection_prev"), (int, float)):
                pbv = {p.get("prev_model_version") or "previous": p["projection_prev"],
                       ver: p.get("model_projection")}
            actual = p.get("result_value")
            for tag, proj in pbv.items():
                if not isinstance(proj, (int, float)):
                    continue
                e = lad.setdefault(tag, {"n": 0, "w": 0, "l": 0, "push": 0, "dist": []})
                h = _hit(_lean_of(proj, p.get("line")), p.get("line"), actual)
                if h is None:
                    continue
                e["n"] += 1
                e[{"W": "w", "L": "l", "PUSH": "push"}[h]] += 1
                if isinstance(actual, (int, float)):
                    e["dist"].append(abs(float(proj) - float(actual)))
        for tag, e in lad.items():
            v["ladder"][tag] = {
                "n": e["n"], "w": e["w"], "l": e["l"], "push": e["push"],
                "hit_pct": round(e["w"] / (e["w"] + e["l"]) * 100, 1) if (e["w"] + e["l"]) else None,
                "mean_dist": round(_st.mean(e["dist"]), 2) if e["dist"] else None}
        # ── minutes accuracy ─────────────────────────────────────────────
        mm = [(float(p["minutes_proj"]), float(p["minutes_actual"]), _drivers(p))
              for p in rows if isinstance(p.get("minutes_proj"), (int, float))
              and isinstance(p.get("minutes_actual"), (int, float))]
        if mm:
            errs = [a - b for a, b, _ in mm]
            v["minutes"] = {
                "n": len(mm),
                "mae": round(_st.mean(abs(e) for e in errs), 2),
                "bias": round(_st.mean(errs), 2),
                "within_4": round(sum(1 for e in errs if abs(e) <= 4) / len(mm) * 100, 1),
            }
            fired = {}
            for a, b, d in mm:
                comps = (d.get("minutes_components") or {})
                for k in (comps.keys() or ["none"]):
                    fired.setdefault(k, []).append(a - b)
                if not comps:
                    fired.setdefault("none", []).append(a - b)
            v["minutes"]["by_term"] = {k: {"n": len(es), "mae": round(_st.mean(abs(e) for e in es), 2),
                                           "bias": round(_st.mean(es), 2)}
                                       for k, es in fired.items()}
        out["versions"][ver] = v
    return out


def weekly(days: int = 30) -> dict:
    """The NBA section: {window_days, preseason: section, regular: section,
    tracker: {...}}. Never raises."""
    from . import store as _store
    out = {"window_days": days, "preseason": {}, "regular": {}, "tracker": {}}
    try:
        picks = _store.picks_for(since_days=days, preseason="all") or []
        picks = [p for p in picks if not p.get("excluded_from_record")]
        pre = [p for p in picks if int(p.get("preseason") or 0) == 1]
        reg = [p for p in picks if int(p.get("preseason") or 0) == 0]
        out["preseason"] = section(pre)
        out["regular"] = section(reg)
        try:
            from . import tracker as _tr
            out["tracker"] = _tr.summary(days=days)
        except Exception as exc:  # noqa: BLE001 — the tracker ships separately
            out["tracker"] = {"n": 0, "note": f"tracker summary unavailable: {str(exc)[:80]}"}
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba weekly evaluation failed: %s", exc)
        out["error"] = str(exc)[:200]
        return out


def lines(w: dict) -> list:
    """The section as log lines (the bot prints them under 'NBA |')."""
    L = []
    if w.get("error"):
        return [f"NBA | weekly section unavailable ({w['error']})"]
    for split in ("preseason", "regular"):
        s = w.get(split) or {}
        L.append(f"NBA | {split.upper()} | last {w.get('window_days')}d | {s.get('picks', 0)} picks, "
                 f"{s.get('graded', 0)} graded")
        for ver, v in (s.get("versions") or {}).items():
            rec = v["record"]
            L.append(f"NBA | {split} | model {ver} | {rec['w']}-{rec['l']}"
                     f"{'-' + str(rec['push']) if rec['push'] else ''} | hit {rec['hit_pct']}%"
                     f"{'' if v['sample_ok'] else ' | SAMPLE TOO SMALL'}")
            for pt, r in v["by_prop"].items():
                L.append(f"NBA | {split} |   prop {pt:<16} n={r['n']:>3} | {r['w']}-{r['l']} | hit {r['hit_pct']}%")
            for band, r in v["by_band"].items():
                L.append(f"NBA | {split} |   band {band:<7} n={r['n']:>3} | {r['w']}-{r['l']} | hit {r['hit_pct']}%")
            cb = v.get("combos") or {}
            if cb:
                L.append(f"NBA | {split} |   combos {cb['combo']['w']}-{cb['combo']['l']} ({cb['combo']['hit_pct']}%) "
                         f"vs singles {cb['single']['w']}-{cb['single']['l']} ({cb['single']['hit_pct']}%) | by type "
                         + ", ".join(f"{k} {r['w']}-{r['l']}" for k, r in cb["by_type"].items()))
            for tag, r in v["ladder"].items():
                L.append(f"NBA | {split} |   version {tag:<30} n={r['n']:>3} | {r['w']}-{r['l']} | hit {r['hit_pct']}% "
                         f"| mean distance {r['mean_dist']}")
            mn = v.get("minutes") or {}
            if mn:
                L.append(f"NBA | {split} |   minutes n={mn['n']} | MAE {mn['mae']} | bias {mn['bias']:+} | "
                         f"within 4: {mn['within_4']}% | by term "
                         + ", ".join(f"{k} n={r['n']} MAE {r['mae']} bias {r['bias']:+}"
                                     for k, r in (mn.get("by_term") or {}).items()))
    t = w.get("tracker") or {}
    if t.get("n"):
        L.append(f"NBA | TRACKER | {t['n']} status change(s) in {w.get('window_days')}d | "
                 f"{t.get('alerts', 0)} alert(s) | median change→alert {t.get('median_alert_secs')}s | "
                 f"median change→tip {t.get('median_to_tip_mins')} min | posted players affected {t.get('posted_affected', 0)}")
    else:
        L.append(f"NBA | TRACKER | {t.get('note') or 'no status changes recorded'}")
    return L
