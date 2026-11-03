"""One Break Points Won evaluation table from production's own logged numbers.

  pp      every graded priced play (selection-free, 10/18 ->): the mixture's
          real input level is logged by the bp-rel-1 shadow (rel_level_live =
          base / population), the match win probability is NOT logged, so it is
          solved back from the logged P(over) (the mixture is monotone in it).
  posted  posted picks with model_inputs (09/01 ->): p_sel logged; the level
          is solved back from the logged P(over) too, because the logged
          bp_base_proj is the C1-C6 sub-total (main.py's response dict shadows
          the mixture input with result["base_proj"]), not what the mixture saw
          once bp_points / indoor / H2H moved it.

Both reconstructions are checked against the logged fair line (the displayed
projection, which is the mixture's median). Rows whose reconstruction does not
reproduce the logged numbers are dropped and counted.
"""
from __future__ import annotations

import os
import sys
from datetime import date

from common import *

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "backend"))
from src.calculations import props as P  # noqa: E402

BASE_POP = P._BP_BASE_POP


def fmt_of(r):
    s = (r.get("court") or r.get("t") or "").lower()
    if r.get("tour") == "ATP" and any(g in s for g in ("australian open", "roland garros", "wimbledon", "us open")) \
            and "qualif" not in s:
        return "best_of_5"
    return "best_of_3"


def pop(tour, fmt):
    return P._BP_BASE_POP_BO5 if fmt == "best_of_5" else BASE_POP.get(tour, BASE_POP["ATP"])


def solve_psel(p_over, line, base, tour, fmt):
    lo, hi = 0.02, 0.98
    f = lambda ps: P.bp_scenario_mixture(ps, line, base, tour, fmt)["p_over"]
    flo, fhi = f(lo), f(hi)
    if not (min(flo, fhi) - 1e-3 <= p_over <= max(flo, fhi) + 1e-3):
        return None
    inc = fhi > flo
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        v = f(mid)
        if (v < p_over) == inc:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def solve_base(p_over, line, p_sel, tour, fmt):
    pp_ = pop(tour, fmt)
    lo, hi = 0.5 * pp_, 2.0 * pp_          # the mixture's own scale clamp
    f = lambda b: P.bp_scenario_mixture(p_sel, line, b, tour, fmt)["p_over"]
    flo, fhi = f(lo), f(hi)
    if not (flo - 2e-3 <= p_over <= fhi + 2e-3):
        return None
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if f(mid) < p_over:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def build(verbose=True):
    out, drop = [], {"pp_nolevel": 0, "pp_nosolve": 0, "pp_fair_mismatch": 0,
                     "posted_nosolve": 0, "posted_fair_mismatch": 0, "posted_nopsel": 0}
    seen = set()
    for r in pp_rows():
        if r["prop_type"] != "Break Points Won" or r["status"] != "graded":
            continue
        tour = r.get("tour") or "ATP"
        fmt = fmt_of(r)
        lvl = r.get("rel_level_live")
        if not isinstance(lvl, (int, float)) or not isinstance(r.get("p_over"), (int, float)):
            drop["pp_nolevel"] += 1
            continue
        base = lvl * pop(tour, fmt)
        ps = solve_psel(r["p_over"], r["line"], base, tour, fmt)
        if ps is None:
            drop["pp_nosolve"] += 1
            continue
        fair = P.bp_fair_line(ps, base, tour, fmt)
        if abs(round(fair, 1) - float(r["raw"])) > 0.15:
            drop["pp_fair_mismatch"] += 1
            continue
        d = ts_date(r.get("start_ts"))
        out.append(dict(src="pp", d=d, tour=tour, fmt=fmt, line=float(r["line"]), base=base, ps=ps,
                        po=float(r["p_over"]), fair=float(r["raw"]), act=float(r["actual"]),
                        lean=r.get("side") or ("OVER" if r["p_over"] > 0.5 else "UNDER"),
                        ver=r.get("model_version"), court=r.get("court") or "", player=r.get("player"),
                        opp=r.get("opponent"), key=(r.get("player"), str(d)),
                        event_id=int(r["event_id"]), player_id=int(r["player_id"]),
                        opponent_id=int(r["opponent_id"])))
        seen.add((r.get("player"), str(d)))
    for p in record_picks():
        if p.get("prop_type") != "Break Points Won" or p.get("result") not in ("W", "L"):
            continue
        mi = jload(p.get("model_inputs"))
        if not mi or not isinstance(mi.get("bp_p_over"), (int, float)):
            continue
        ps = mi.get("p_sel")
        if not isinstance(ps, (int, float)):
            drop["posted_nopsel"] += 1
            continue
        ps = ps / 100.0 if ps > 1 else ps
        d = iso_date(p.get("generated_at"))
        t = (p.get("tournament") or "")
        line = float(p["line"])
        # tour: the logged c1_tour_avg_used is the tour's bp-faced average; else the line scale
        tour = None
        tl = t.lower()
        if "wta" in tl:
            tour = "WTA"
        fmt = "best_of_5" if "best of 5" in str(mi.get("match_format") or "").lower() else "best_of_3"
        cands = [tour] if tour else ["ATP", "WTA"]
        best = None
        for tr in cands:
            b = solve_base(float(mi["bp_p_over"]), line, ps, tr, fmt)
            if b is None:
                continue
            fair = P.bp_fair_line(ps, b, tr, fmt)
            lf = mi.get("bp_fair_line")
            err = abs(fair - float(lf)) if isinstance(lf, (int, float)) else 0.0
            # tie-break toward the tour whose population the logged sub-total sits near
            sub = mi.get("bp_base_proj")
            dist = abs((sub or b) - b) / pop(tr, fmt)
            score = err + 0.2 * dist
            if best is None or score < best[0]:
                best = (score, tr, b, fair, err)
        if best is None:
            drop["posted_nosolve"] += 1
            continue
        _, tr, b, fair, err = best
        if err > 0.15:
            drop["posted_fair_mismatch"] += 1
            continue
        out.append(dict(src="posted", d=d, tour=tr, fmt=fmt, line=line, base=b, ps=ps,
                        po=float(mi["bp_p_over"]), fair=float(mi.get("bp_fair_line") or fair),
                        act=float(p["result_value"]), lean=p["lean"], ver=p.get("model_version"),
                        court=t, player=p.get("player"), opp=p.get("opponent"),
                        key=(p.get("player"), str(d)), dup=(p.get("player"), str(d)) in seen,
                        conf=p.get("confidence"), sub=mi.get("bp_base_proj")))
    if verbose:
        from collections import Counter
        print("BP rows:", Counter(r["src"] for r in out), "dropped:", drop)
    return out


if __name__ == "__main__":
    utf8()
    rows = build()
    from collections import Counter
    print(Counter((r["src"], r["tour"]) for r in rows))
    for r in rows[:5]:
        print(r)
