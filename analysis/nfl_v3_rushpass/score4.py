"""v3 (live) against the v4 candidate on the SAME events — the operator's rule
(2026-11-03): v4 ships only if its lean's hit rate is higher AND its projection
error is lower AND its calibration (Brier, log loss) is not worse.

  v3  mu from the h3 replay; probability from production's v3 table and CAL
      (_ratios2 / dist2.CAL, fitted 2026-10-25 on 2024-26 — it saw these seasons)
  v4  mu from the h4 replay; probability from v4's WALK-FORWARD table and CAL
      (fit_dist4.py: for 2025 events a 2023-24 table and a CAL from 2024's
      out-of-sample events; for 2026 a 2023-25 table, CAL from 2024-25)

Data sets
  proxy-2025, proxy-2026  every board-relevant player-game (trailing-four volume at
                          the prop's floor), line = his last four games' mean on the
                          half point (backtest2._proxy_line)
  book-priced             every GRADED priced line we logged (weeks 7-10 of 2026,
                          both books, the v2 and v3 slates) — selection-free
  book-early              the weeks 2-8 lines of the v3 acceptance (posted picks +
                          the website board snapshots), not already in book-priced
Pooled across props within each data set; never across model versions.

usage: py score4.py [--md out.md]
"""
import glob
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _env  # noqa: E402
import pandas as pd  # noqa: E402
from nfl import dist2 as D2  # noqa: E402
from nfl.usage import _norm_player  # noqa: E402
import fit_dist4 as F  # noqa: E402

PROPS = ("receptions", "receiving_yards", "rush_yards", "pass_yards")
FLOOR = F.FLOOR
BANDS = ((0.50, 0.55), (0.55, 0.60), (0.60, 0.65), (0.65, 0.70), (0.70, 0.75), (0.75, 1.01))
WF = json.load(open(os.path.join(_env.OUT, "dist4_walkforward.json"), encoding="utf-8"))


def p_v3(prop, mu, line, vol):
    e = D2.p_over(prop, mu, float(line), vol)
    return (e["p_over"], e["lean"]) if e else (None, None)


def p_v4(prop, mu, line, vol, season):
    s = WF["walkforward"]["2025" if int(season) <= 2025 else "2026"]
    raw = F.p_raw(s["table"], prop, mu, line, vol)
    a, b = s["cal"][prop]
    raw = min(0.999, max(0.001, raw))
    p = 1.0 / (1.0 + math.exp(-(a + b * math.log(raw / (1 - raw)))))
    return p, ("OVER" if p >= 0.5 else "UNDER")


def p_v4_v3cal(prop, mu, line, vol, season):
    """v4's walk-forward table with v3's CAL (a diagnostic arm)."""
    s = WF["walkforward"]["2025" if int(season) <= 2025 else "2026"]
    raw = F.p_raw(s["table"], prop, mu, line, vol)
    p = D2.calibrated(raw, prop)
    return p, ("OVER" if p >= 0.5 else "UNDER")


def p_v4_prod(prop, mu, line, vol, season, cal=True):
    """v4's PRODUCTION table (2023-26) and CAL — the footing v3's own table and
    CAL stand on in this comparison (both fitted on seasons scored here)."""
    s = WF["production"]
    raw = F.p_raw(s["table"], prop, mu, line, vol)
    if cal:
        a, b = s["cal"][prop]
        raw = min(0.999, max(0.001, raw))
        p = 1.0 / (1.0 + math.exp(-(a + b * math.log(raw / (1 - raw)))))
    else:
        p = D2.calibrated(raw, prop)
    return p, ("OVER" if p >= 0.5 else "UNDER")


# arm -> (projection, probability). "v3" is live; "v4" is the candidate AS
# CODED (part-way normalisation + v4's walk-forward table + v3's CAL). The
# others separate the projection change from the probability change, and
# "v4-calrefit" is the full refit (table AND CAL from v4's own out-of-sample
# events), tested and not adopted.
ARMS = {"v3": ("v3", lambda pr, mu, ln, vol, s: p_v3(pr, mu, ln, vol)),
        "v4": ("v4", p_v4_v3cal),
        "v4-calrefit": ("v4", p_v4),
        "v4mu+v3prob": ("v4", lambda pr, mu, ln, vol, s: p_v3(pr, mu, ln, vol)),
        "v4-prodfit": ("v4", p_v4_prod),
        "v4-prodtable+v3cal": ("v4", lambda pr, mu, ln, vol, s: p_v4_prod(pr, mu, ln, vol, s, cal=False))}
SHOW = tuple(a for a in os.getenv("SCORE_ARMS", "v3,v4").split(",") if a in ARMS)


def metrics(rows, arm):
    n = hit = 0
    err = abserr = 0.0
    nerr = 0
    br = ll = 0.0
    lean = {"OVER": [0, 0], "UNDER": [0, 0]}
    bands = [[0, 0.0, 0] for _ in BANDS]
    proj, pf = ARMS[arm]
    for r in rows:
        mu, vol = r[f"{proj}_mu"], r[f"{proj}_vol"]
        a, ln = r["actual"], r["line"]
        err += a - mu
        abserr += abs(a - mu)
        nerr += 1
        if a == ln:
            continue
        p, ls = pf(r["prop"], mu, ln, vol, r["season"])
        if p is None:
            continue
        y = 1 if a > ln else 0
        win = 1 if (ls == "OVER") == (y == 1) else 0
        n += 1
        hit += win
        lean[ls][0] += win
        lean[ls][1] += 1
        pc = min(1 - 1e-6, max(1e-6, p))
        br += (p - y) ** 2
        ll += -(y * math.log(pc) + (1 - y) * math.log(1 - pc))
        ps = p if ls == "OVER" else 1 - p
        for i, (lo, hi) in enumerate(BANDS):
            if lo <= ps < hi:
                bands[i][0] += 1
                bands[i][1] += ps
                bands[i][2] += win
                break
    if not n:
        return None
    return {"n": n, "hit": hit / n, "me": err / nerr, "mae": abserr / nerr,
            "brier": br / n, "logloss": ll / n,
            "ece": sum(abs(b[1] / b[0] - b[2] / b[0]) * b[0] for b in bands if b[0]) / n,
            "over_share": lean["OVER"][1] / n,
            "hit_over": lean["OVER"][0] / lean["OVER"][1] if lean["OVER"][1] else None,
            "n_over": lean["OVER"][1],
            "hit_under": lean["UNDER"][0] / lean["UNDER"][1] if lean["UNDER"][1] else None,
            "n_under": lean["UNDER"][1],
            "mean_pside": None}


def joined():
    h3 = pd.concat([pd.read_csv(os.path.join(_env.OUT, f"h3_{s}.csv")) for s in (2025, 2026)])
    h4 = pd.concat([pd.read_csv(os.path.join(_env.OUT, f"h4_{s}.csv")) for s in (2025, 2026)])
    keys = ["season", "week", "team", "key", "prop"]
    m = h3.merge(h4[keys + ["mu", "vol"]], on=keys, suffixes=("_3", "_4"))
    m = m[(m["mu_3"] > 0) & (m["mu_4"] > 0)]
    m = m.rename(columns={"mu_3": "v3_mu", "vol_3": "v3_vol", "mu_4": "v4_mu", "vol_4": "v4_vol"})
    return m


def proxy_rows(m, season):
    d = m[(m["season"] == season) & m["proxy_line"].notna()]
    d = d[d.apply(lambda r: r["trail_vol"] >= FLOOR[r["prop"]], axis=1)]
    rows = d.to_dict("records")
    for r in rows:
        r["line"] = r["proxy_line"]
    return rows


def book_priced(m):
    idx = {(r["team"], r["key"], int(r["week"]), r["prop"]): r
           for r in m[m["season"] == 2026].to_dict("records")}
    out, seen = [], set()
    for r in json.load(open(_env.PRICED, encoding="utf-8"))["rows"]:
        if r.get("status") != "graded" or r.get("result") not in ("W", "L", "PUSH"):
            continue
        k = (r.get("team"), _norm_player(r.get("player")), int(r.get("week") or 0), r.get("prop_type"))
        h = idx.get(k)
        if not h:
            continue
        x = dict(h)
        x["line"] = float(r["line"])
        x["actual"] = float(r["result_value"])
        x["book"], x["slate"], x["ver"] = r.get("book"), r.get("slate_date"), r.get("model_version")
        out.append(x)
        seen.add((r.get("book"), r.get("slate_date"), _norm_player(r.get("player")), r.get("prop_type")))
    return out, seen


def book_early(m, seen):
    import datetime as dt
    from nfl import client
    picks = json.load(open(os.path.join(_env.PROD_DIR_V3, "nfl_picks.json"), encoding="utf-8"))["picks"]
    src = []
    for p in picks:
        if p.get("season") != 2026 or not p.get("week") or int(p["week"]) < 2:
            continue
        if not isinstance(p.get("line"), (int, float)):
            continue
        src.append({"book": p.get("book"), "slate": p.get("slate_date"), "player": p["player"],
                    "team": p.get("team"), "prop": p.get("prop_type"), "line": float(p["line"]),
                    "week": int(p["week"])})
    for f in sorted(glob.glob(os.path.join(_env.PROD_DIR_V3, "board_*.json"))):
        for r in json.load(open(f, encoding="utf-8")).get("rows") or []:
            if isinstance(r.get("line"), (int, float)):
                src.append({"book": r.get("book"), "slate": r.get("slate_date"), "player": r["player"],
                            "team": r.get("team"), "prop": r.get("prop_type"), "line": float(r["line"]),
                            "week": None})
    idx = {}
    for r in m[m["season"] == 2026].to_dict("records"):
        idx[(r["team"], r["key"], int(r["week"]), r["prop"])] = r
    out, done = [], set(seen)
    for r in src:
        k0 = (r["book"], r["slate"], _norm_player(r["player"]), r["prop"])
        if k0 in done:
            continue
        done.add(k0)
        wk = r["week"]
        if wk is None:
            try:
                wk = client.current_week(today=dt.date.fromisoformat(r["slate"]))
            except Exception:  # noqa: BLE001
                continue
        h = idx.get((r["team"], _norm_player(r["player"]), int(wk), r["prop"]))
        if not h:
            continue
        x = dict(h)
        x["line"] = r["line"]
        out.append(x)
    return out


def table(title, rows, md):
    md.append(f"\n### {title} (n events {len(rows)})\n")
    md.append("| prop | arm | n | hit | bias | MAE | Brier | log loss | ECE | OVER share | hit OVER (n) | hit UNDER (n) |")
    md.append("|" + "---|" * 12)
    res = {}
    for prop in PROPS + ("ALL",):
        rs = [r for r in rows if prop == "ALL" or r["prop"] == prop]
        if not rs:
            continue
        for arm in SHOW:
            m = metrics(rs, arm)
            if not m:
                continue
            res[(prop, arm)] = m
            ho = f"{m['hit_over']:.3f} ({m['n_over']})" if m["hit_over"] is not None else f"- ({m['n_over']})"
            hu = f"{m['hit_under']:.3f} ({m['n_under']})" if m["hit_under"] is not None else f"- ({m['n_under']})"
            md.append(f"| {prop} | {arm} | {m['n']} | {m['hit']:.3f} | {m['me']:+.2f} | {m['mae']:.2f} | "
                      f"{m['brier']:.4f} | {m['logloss']:.4f} | {m['ece']:.3f} | {m['over_share']:.2f} | {ho} | {hu} |")
    return res


def rule(all_res, md, cand="v4"):
    md.append(f"\n### The operator's rule ({cand} vs v3): hit higher AND MAE lower AND Brier and log loss not worse\n")
    md.append("| data set | prop | n | hit v4 / v3 | MAE v4 / v3 | Brier v4 / v3 | log loss v4 / v3 | hit | error | calibration | passes |")
    md.append("|" + "---|" * 11)
    verdict = {}
    for ds, res in all_res.items():
        for prop in PROPS + ("ALL",):
            a, b = res.get((prop, cand)), res.get((prop, "v3"))
            if not a or not b:
                continue
            c1, c2 = a["hit"] > b["hit"], a["mae"] < b["mae"]
            c3 = a["brier"] <= b["brier"] and a["logloss"] <= b["logloss"]
            md.append(f"| {ds} | {prop} | {a['n']} | {a['hit']:.3f} / {b['hit']:.3f} | {a['mae']:.2f} / {b['mae']:.2f} | "
                      f"{a['brier']:.4f} / {b['brier']:.4f} | {a['logloss']:.4f} / {b['logloss']:.4f} | "
                      f"{'PASS' if c1 else 'FAIL'} | {'PASS' if c2 else 'FAIL'} | {'PASS' if c3 else 'FAIL'} | "
                      f"{'YES' if (c1 and c2 and c3) else 'no'} |")
            if prop == "ALL":
                verdict[ds] = c1 and c2 and c3
    return verdict


def main():
    m = joined()
    sets = {"proxy-2025": proxy_rows(m, 2025), "proxy-2026": proxy_rows(m, 2026)}
    bp, seen = book_priced(m)
    sets["book-priced"] = bp
    sets["book-early"] = book_early(m, seen)
    sets["book-all"] = sets["book-priced"] + sets["book-early"]
    md, all_res = [], {}
    for nm, rows in sets.items():
        all_res[nm] = table(nm, rows, md)
    for cand in SHOW:
        if cand == "v3":
            continue
        v = rule(all_res, md, cand)
        md.append(f"\n**{cand} — verdict per data set (ALL props):** "
                  + ", ".join(f"{k} {'PASS' if x else 'FAIL'}" for k, x in v.items()))
    text = "\n".join(md)
    print(text)
    if "--md" in sys.argv:
        with open(sys.argv[sys.argv.index("--md") + 1], "w", encoding="utf-8") as f:
            f.write(text)


if __name__ == "__main__":
    main()
