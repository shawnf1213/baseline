"""Score the harness rows: v1 vs v2 (as production runs it) vs fixed v2 on the
SAME events — the operator's rule (2026-11-02): fixed v2 "beats v1" only if
its lean's hit rate is higher AND its projection error is lower AND its
calibration is not worse.

Data sets
  proxy-2025 / proxy-2026   every board-relevant player-game, line = his last
                            four games' mean on the half point (backtest2)
  book-2026                 the book lines we actually logged (nfl_picks
                            weeks 2-8 + the website board's last snapshot of
                            each v2 slate), joined to the same harness rows

Per arm: n, hit rate of the lean (pushes out), mean error and MAE of the MEAN
projection (actual - mu), Brier and log loss of P(over) (pushes out), the
OVER share of leans and each lean's hit rate, and band calibration
(P(side) bands: n, mean P, hit; ECE = n-weighted |mean P - hit|).

usage: python score.py [--md out.md]
"""
import json
import math
import os
import sys

import _env
from nfl import dist2 as D2
from nfl import props as P
from nfl import distributions as D1
from nfl.usage import _norm_player

ARMS = ("v1", "v2R", "fix1R", "fixR", "v2A", "fixA", "replay", "replayF")
LABEL = {"v1": "v1 (rollback)", "v2R": "v2 as live", "fixR": "fixed v2",
         "v2A": "v2 no report", "fixA": "fixed v2 no report", "replay": "v2 replay (oracle)",
         "fix1R": "fix part 1 only", "replayF": "fixed v2 replay (oracle)"}
PROPS = ("receptions", "receiving_yards", "rush_yards", "pass_yards")
BANDS = ((0.50, 0.55), (0.55, 0.60), (0.60, 0.65), (0.65, 0.70), (0.70, 0.75), (0.75, 1.01))


def p_over(arm, prop, mu, line, vol):
    """(P(over | not push), lean) for one arm at one line."""
    if not isinstance(mu, (int, float)) or mu != mu or mu <= 0:
        return None, None
    if arm == "v1":
        cv = P.cv_for(prop, vol)
        if prop in P.COUNT_PROPS:
            r = P._nb_over(mu, line, cv)
            po, pu = r["p_over"], r["p_under"]
            p = po / (po + pu) if (po + pu) > 0 else 0.5
            return p, ("OVER" if po >= pu else "UNDER")
        e = D1.p_over(prop, mu, float(line), vol)
        p = e["p_over"] if e else P._gamma_sf(float(line), mu, cv)
        return p, ("OVER" if p >= 0.5 else "UNDER")
    e = D2.p_over(prop, mu, float(line), vol)
    if not e:
        return None, None
    return e["p_over"], e["lean"]


def metrics(rows, arm):
    """rows: list of dicts with prop, actual, line, {arm}_mu, {arm}_vol."""
    n = hit = 0
    err = abserr = 0.0
    nerr = 0
    br = ll = 0.0
    nb = 0
    lean = {"OVER": [0, 0], "UNDER": [0, 0]}
    bands = [[0, 0.0, 0] for _ in BANDS]
    for r in rows:
        mu = r.get(f"{arm}_mu")
        if not isinstance(mu, (int, float)) or mu != mu:
            continue
        a, ln = r["actual"], r["line"]
        err += a - mu
        abserr += abs(a - mu)
        nerr += 1
        if a == ln:
            continue                      # push
        p, ls = p_over(arm, r["prop"], mu, ln, r.get(f"{arm}_vol"))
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
        nb += 1
        ps = p if ls == "OVER" else 1 - p
        for i, (lo, hi) in enumerate(BANDS):
            if lo <= ps < hi:
                bands[i][0] += 1
                bands[i][1] += ps
                bands[i][2] += win
                break
    if not n:
        return None
    ece = sum(abs(b[1] / b[0] - b[2] / b[0]) * b[0] for b in bands if b[0]) / n
    return {"n": n, "hit": hit / n, "me": err / nerr, "mae": abserr / nerr,
            "brier": br / nb, "logloss": ll / nb, "over_share": lean["OVER"][1] / n,
            "hit_over": (lean["OVER"][0] / lean["OVER"][1]) if lean["OVER"][1] else None,
            "n_over": lean["OVER"][1],
            "hit_under": (lean["UNDER"][0] / lean["UNDER"][1]) if lean["UNDER"][1] else None,
            "n_under": lean["UNDER"][1],
            "ece": ece,
            "bands": [(f"{int(lo * 100)}-{int(min(hi, 1.0) * 100) if hi < 1 else ''}",
                       b[0], (b[1] / b[0]) if b[0] else None, (b[2] / b[0]) if b[0] else None)
                      for (lo, hi), b in zip(BANDS, bands)]}


def load_harness(seasons=(2025, 2026)):
    import pandas as pd
    fr = []
    for s in seasons:
        p = os.path.join(_env.HERE, f"harness_{s}.csv")
        if os.path.exists(p):
            fr.append(pd.read_csv(p))
    df = pd.concat(fr, ignore_index=True)
    need = [f"{a}_mu" for a in ARMS]
    df = df.dropna(subset=need)
    df = df[(df[need] > 0).all(axis=1)]
    return df


def book_rows(h26):
    """The logged 2026 book lines joined to the harness rows."""
    picks = json.load(open(os.path.join(_env.PROD_DIR, "nfl_picks.json"), encoding="utf-8"))["picks"]
    src = []
    for p in picks:
        if p.get("season") != 2026 or not p.get("week") or int(p["week"]) < 2:
            continue
        if not isinstance(p.get("line"), (int, float)):
            continue
        src.append({"book": p.get("book"), "slate": p.get("slate_date"), "player": p["player"],
                    "team": p.get("team"), "prop": p.get("prop_type"), "line": float(p["line"]),
                    "week": int(p["week"]), "origin": "posted", "ver": p.get("model_version") or ""})
    import glob
    for f in sorted(glob.glob(os.path.join(_env.PROD_DIR, "board_*.json"))):
        for r in json.load(open(f, encoding="utf-8")).get("rows") or []:
            if not isinstance(r.get("line"), (int, float)):
                continue
            src.append({"book": r.get("book"), "slate": r.get("slate_date"), "player": r["player"],
                        "team": r.get("team"), "prop": r.get("prop_type"), "line": float(r["line"]),
                        "week": None, "origin": "board", "ver": "2026.10.26-nfl-v2"})
    # one line per (book, slate, player, prop); the posted record wins
    seen, uniq = set(), []
    for r in src:
        k = (r["book"], r["slate"], _norm_player(r["player"]), r["prop"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)
    idx = {}
    for r in h26.to_dict("records"):
        idx.setdefault((r["team"], r["key"], r["prop"]), []).append(r)
    from nfl.board import _et_date  # noqa: F401  (week from the slate date below)
    import datetime as dt
    from nfl import client
    out = []
    for r in uniq:
        wk = r["week"]
        if wk is None:
            try:
                wk = client.current_week(today=dt.date.fromisoformat(r["slate"]))
            except Exception:  # noqa: BLE001
                continue
        cand = [h for h in idx.get((r["team"], _norm_player(r["player"]), r["prop"]), [])
                if int(h["week"]) == int(wk)]
        if not cand:
            continue
        h = dict(cand[0])
        h["line"] = r["line"]
        h["book"], h["origin"], h["slate"] = r["book"], r["origin"], r["slate"]
        out.append(h)
    return out


def table(title, rows, md):
    md.append(f"\n### {title}\n")
    hdr = ("| prop | arm | n | hit | mean err | MAE | Brier | log loss | ECE | OVER share "
           "| hit OVER (n) | hit UNDER (n) |")
    md.append(hdr)
    md.append("|" + "---|" * 12)
    res = {}
    for prop in PROPS + ("ALL",):
        rs = [r for r in rows if prop == "ALL" or r["prop"] == prop]
        if not rs:
            continue
        for arm in ARMS:
            m = metrics(rs, arm)
            if not m:
                continue
            res[(prop, arm)] = m
            ho = f"{m['hit_over']:.3f} ({m['n_over']})" if m["hit_over"] is not None else f"- ({m['n_over']})"
            hu = f"{m['hit_under']:.3f} ({m['n_under']})" if m["hit_under"] is not None else f"- ({m['n_under']})"
            md.append(f"| {prop} | {LABEL[arm]} | {m['n']} | {m['hit']:.3f} | {m['me']:+.2f} | "
                      f"{m['mae']:.2f} | {m['brier']:.4f} | {m['logloss']:.4f} | {m['ece']:.3f} | "
                      f"{m['over_share']:.2f} | {ho} | {hu} |")
    return res


def bands_table(title, rows, md, arms=("v1", "v2R", "fixR")):
    md.append(f"\n#### {title} — band calibration (P(side): n / mean P / hit)\n")
    md.append("| band | " + " | ".join(LABEL[a] for a in arms) + " |")
    md.append("|---|" + "---|" * len(arms))
    ms = {a: metrics(rows, a) for a in arms}
    for i, (lo, hi) in enumerate(BANDS):
        cells = []
        for a in arms:
            b = ms[a]["bands"][i] if ms[a] else None
            cells.append(f"{b[1]} / {b[2]:.3f} / {b[3]:.3f}" if b and b[1] else "0")
        md.append(f"| {ms[arms[0]]['bands'][i][0]} | " + " | ".join(cells) + " |")


def verdict(res, label, md):
    v1, fx = res.get(("ALL", "v1")), res.get(("ALL", "fixR"))
    if not v1 or not fx:
        return
    c1 = fx["hit"] > v1["hit"]
    c2 = fx["mae"] < v1["mae"]
    c3 = fx["brier"] <= v1["brier"] and fx["logloss"] <= v1["logloss"]
    md.append(f"\n**{label} — fixed v2 vs v1 (ALL):** hit {fx['hit']:.3f} vs {v1['hit']:.3f} "
              f"({'PASS' if c1 else 'FAIL'}); MAE {fx['mae']:.2f} vs {v1['mae']:.2f} "
              f"({'PASS' if c2 else 'FAIL'}); Brier {fx['brier']:.4f} vs {v1['brier']:.4f}, "
              f"log loss {fx['logloss']:.4f} vs {v1['logloss']:.4f} ({'PASS' if c3 else 'FAIL'}); "
              f"ECE {fx['ece']:.3f} vs {v1['ece']:.3f}.")


def rule_table(all_res, md):
    """Fixed v2 vs v1 under the operator's rule, per data set and prop:
    hit higher AND MAE lower AND Brier and log loss not worse."""
    md.append("\n### The operator's rule, per data set and prop (fixed v2 vs v1)\n")
    md.append("| data set | prop | n | hit fixed / v1 | MAE fixed / v1 | Brier fixed / v1 | "
              "log loss fixed / v1 | hit | error | calibration | beats v1 |")
    md.append("|" + "---|" * 11)
    for ds, res in all_res.items():
        for prop in PROPS + ("ALL",):
            v1, fx = res.get((prop, "v1")), res.get((prop, "fixR"))
            if not v1 or not fx:
                continue
            c1 = fx["hit"] > v1["hit"]
            c2 = fx["mae"] < v1["mae"]
            c3 = fx["brier"] <= v1["brier"] and fx["logloss"] <= v1["logloss"]
            md.append(f"| {ds} | {prop} | {fx['n']} | {fx['hit']:.3f} / {v1['hit']:.3f} | "
                      f"{fx['mae']:.2f} / {v1['mae']:.2f} | {fx['brier']:.4f} / {v1['brier']:.4f} | "
                      f"{fx['logloss']:.4f} / {v1['logloss']:.4f} | {'PASS' if c1 else 'FAIL'} | "
                      f"{'PASS' if c2 else 'FAIL'} | {'PASS' if c3 else 'FAIL'} | "
                      f"{'YES' if (c1 and c2 and c3) else 'no'} |")


def main():
    df = load_harness()
    md = []
    sets = {}
    for s in (2025, 2026):
        d = df[df["season"] == s].to_dict("records")
        for r in d:
            r["line"] = r["proxy_line"]
        sets[f"proxy-{s}"] = d
    sets["proxy-2025+2026"] = sets["proxy-2025"] + sets["proxy-2026"]
    sets["book-2026"] = book_rows(df[df["season"] == 2026])
    all_res = {}
    for nm in ("proxy-2025", "proxy-2026", "proxy-2025+2026", "book-2026"):
        rows = sets[nm]
        res = table(f"{nm} (n events {len(rows)})", rows, md)
        bands_table(nm, rows, md)
        verdict(res, nm, md)
        all_res[nm] = res
    rule_table(all_res, md)
    text = "\n".join(md)
    print(text)
    if "--md" in sys.argv:
        with open(sys.argv[sys.argv.index("--md") + 1], "w", encoding="utf-8") as f:
            f.write(text)


if __name__ == "__main__":
    main()
