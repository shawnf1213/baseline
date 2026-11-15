"""Book-line backtest of the NBA candidate against the live model, on the SAME
graded priced lines (operator rule, FREEZE_LOG 82: "backtest it against the
current live version on the same historical data. It ships only if it's better
(hit rate and projection error) and calibration isn't worse").

Candidate C ("2026.11.15-base-fit"): no back-to-back minutes cut; minutes blend
0.80 on the newest games with a 3-game half-life (was 0.65 / 5); per-minute
rates on a 10-game half-life (was 5).

HOW THE CANDIDATE IS PRICED ON A STORED LINE. Every stored line carries the live
projection with all of its game terms (pace, defence, venue, market, teammates,
opponents, position). The candidate changes only the BASE, so for each line the
base is replayed from the game logs as of the slate date (games strictly before
it) under both sets of constants with replay_base's production mirror, and the
stored projection is scaled by candidate / live: minutes ratio x the stat's
per-minute-rate ratio (combos: the parts' ratios weighted by the live rates;
fantasy: points 1 / rebounds 1.2 / assists 1.5). The stored fair/mean ratio and
the stored spread (sd = |edge| / edge_sd) carry over, the spread scaled with the
mean. P(side) for BOTH arms comes from the same normal approximation at the line,
so the comparison is like for like; each arm's calibration slope is fitted
leave-one-slate-out (src/nba_priced.slope_fits' prior and solver).

Per model version, never pooled. Hit = the lean was right (pushes excluded).
"""
import collections as C
import json
import math
import os
import random
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import replay_base as rb  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
RAW = os.getenv("NBAPP_RAW", r"D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94"
                             r"\scratchpad\status1114\nbapp_raw.json")
HERE = os.path.dirname(os.path.abspath(__file__))
VERSIONS = ("2026.10.31-matchup", "2026.11.03-calibrated")
LIVE_K = dict(Wm=0.65, HLm=5.0, Wr=0.65, HLr=5.0)
CAND_K = dict(Wm=0.80, HLm=3.0, Wr=0.65, HLr=10.0)
if os.getenv("CAND") == "A":
    CAND_K = dict(LIVE_K)
if os.getenv("CAND") == "B":
    CAND_K = dict(Wm=0.80, HLm=3.0, Wr=0.65, HLr=5.0)
if os.getenv("CAND") == "E":
    CAND_K = dict(Wm=0.65, HLm=5.0, Wr=0.65, HLr=10.0)
COMBO = {"pra": ("pts", "reb", "ast"), "pr": ("pts", "reb"), "pa": ("pts", "ast"), "ra": ("reb", "ast")}
FS_W = {"pts": 1.0, "reb": 1.2, "ast": 1.5}
K0, SD0 = 0.36, 0.15
RNG = random.Random(20261115)


def phi(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


# ── the game logs, walk-forward records per (player, slate) ───────────────────
cur = rb.load(2027)
prev = rb.load(2026)
team_dates = {t: set(g["game_date"]) for t, g in cur.groupby("team_abbreviation")}
prev_by = {k: g.sort_values("game_date", ascending=False) for k, g in prev.groupby("key")}
cur_by = {k: g.sort_values("game_date") for k, g in cur.groupby("key")}


def record_for(player, team, slate):
    key = rb.norm(player)
    g = cur_by.get(key)
    d = pd.Timestamp(slate)
    if g is None:
        return None
    h = g[g["game_date"] < d]
    n = len(h)
    pv = prev_by.get(key)
    p_ok = pv is not None and len(pv) >= 10
    if not p_ok and n < 8:
        return None
    mins = h["min"].to_numpy()[::-1]
    hs = {s: h[s].to_numpy()[::-1] for s in rb.STATS}
    tm = rb.norm(team).upper() if team else (h["team_abbreviation"].iloc[-1] if n else None)
    # team abbreviation in the logs' form
    tm = {"GS": "GSW", "SA": "SAS", "NY": "NYK", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS", "PHO": "PHX"}.get(tm, tm)
    b2b = (d - pd.Timedelta(days=1)) in team_dates.get(tm, set())
    days_since = int((d - h["game_date"].iloc[-1]).days) if n else None
    p_team = pv["team_abbreviation"].iloc[0] if p_ok else None
    return {"key": key, "date": d, "n": n, "p_ok": p_ok, "moved": bool(p_ok and tm and tm != p_team),
            "p_min": float(pv["min"].mean()) if p_ok else None,
            "p_rate": ({s: float(pv[s].sum() / pv["min"].sum()) for s in rb.STATS}
                       if p_ok and pv["min"].sum() > 0 else None),
            "hist_m": mins, "hist_s": hs, "b2b": b2b, "days_since": days_since}


_memo = {}


def ratios(player, team, slate):
    k = (rb.norm(player), slate)
    if k in _memo:
        return _memo[k]
    r = record_for(player, team, slate)
    out = None
    if r is not None:
        bl = rb.base_for(r, **LIVE_K)
        bc = rb.base_for(r, **CAND_K)
        if bl and bc:
            ml = rb.minutes_model(r, bl[0])
            mc = rb.minutes_model(r, bc[0], b2b=False)
            if ml > 0:
                rr = {s: (bc[1][s] / bl[1][s]) if bl[1][s] > 0 else 1.0 for s in rb.STATS}
                out = {"m": mc / ml, "r": rr, "pm_live": bl[1], "b2b": r["b2b"]}
    _memo[k] = out
    return out


def stat_ratio(prop, q):
    if prop in rb.STATS:
        return q["m"] * q["r"][prop]
    parts = COMBO.get(prop)
    if parts:
        w = {s: q["pm_live"][s] for s in parts}
        tot = sum(w.values())
        return q["m"] * (sum(w[s] * q["r"][s] for s in parts) / tot if tot > 0 else 1.0)
    if prop == "nba_fantasy_pts":
        w = {s: FS_W[s] * q["pm_live"][s] for s in FS_W}
        tot = sum(w.values())
        return q["m"] * (sum(w[s] * q["r"][s] for s in FS_W) / tot if tot > 0 else 1.0)
    return None


# ── the stored lines ─────────────────────────────────────────────────────────
D = json.load(open(RAW, encoding="utf-8"))["rows"]
lines = [r for r in D if r.get("model_version") in VERSIONS and r.get("status") == "graded"
         and isinstance(r.get("actual"), (int, float)) and isinstance(r.get("projection_mean"), (int, float))
         and isinstance(r.get("line"), (int, float)) and isinstance(r.get("fair_line"), (int, float))]
sd_ratio = C.defaultdict(list)
for r in lines:
    e, es = r.get("edge"), r.get("edge_sd")
    if isinstance(e, (int, float)) and isinstance(es, (int, float)) and es > 0.02 and abs(e) > 0.05:
        sd_ratio[r["prop"]].append((abs(e) / es) / max(0.5, r["projection_mean"]))
sd_med = {p: float(np.median(v)) for p, v in sd_ratio.items()}

rows = []
missing = 0
for r in lines:
    q = ratios(r["player"], r.get("team"), r["slate_date"])
    if q is None:
        missing += 1
        continue
    f = stat_ratio(r["prop"], q)
    if f is None:
        missing += 1
        continue
    pm = float(r["projection_mean"])
    mr = float(r["fair_line"]) / pm if pm > 0 else 1.0
    e, es = r.get("edge"), r.get("edge_sd")
    sd = (abs(e) / es) if (isinstance(e, (int, float)) and isinstance(es, (int, float)) and es > 0.02 and abs(e) > 0.05) \
        else sd_med.get(r["prop"], 0.3) * max(0.5, pm)
    new_pm = pm * f
    rows.append({**{k: r.get(k) for k in ("model_version", "slate_date", "book", "player", "prop", "line", "actual",
                                           "qualified", "lean", "result")},
                 "pm_live": pm, "pm_cand": new_pm, "fair_live": float(r["fair_line"]), "fair_cand": new_pm * mr,
                 "sd_live": sd, "sd_cand": sd * f, "b2b": q["b2b"], "f": f})
print(f"lines {len(lines)}, priced both ways {len(rows)}, no replay {missing}")


def side(fair, line, sd):
    po = 1.0 - phi((line - fair) / sd) if sd > 0 else (1.0 if fair > line else 0.0)
    lean = "OVER" if fair > line else "UNDER"
    return lean, (po if lean == "OVER" else 1.0 - po)


def outcome(lean, actual, line):
    if actual == line:
        return None
    return 1 if ((actual > line) == (lean == "OVER")) else 0


def fit_k(pairs):
    k = K0
    for _ in range(60):
        g = h = 0.0
        for z, y in pairs:
            qq = 1.0 / (1.0 + math.exp(-k * z))
            g += (y - qq) * z
            h -= qq * (1 - qq) * z * z
        g -= (k - K0) / SD0 ** 2
        h -= 1.0 / SD0 ** 2
        if h == 0:
            break
        step = g / h
        k -= step
        if abs(step) < 1e-9:
            break
    return k


def arm_eval(rs, arm):
    res = []
    for r in rs:
        lean, ps = side(r[f"fair_{arm}"], r["line"], r[f"sd_{arm}"])
        y = outcome(lean, r["actual"], r["line"])
        if y is None:
            continue
        ps = min(max(ps, 0.5 + 1e-6), 1 - 1e-6)
        res.append({"slate": r["slate_date"], "z": math.log(ps / (1 - ps)), "y": y, "lean": lean,
                    "gap": abs(r[f"fair_{arm}"] - r["line"]) / max(1e-6, r[f"sd_{arm}"]), "r": r})
    # leave-one-slate-out calibration
    by = C.defaultdict(list)
    for x in res:
        by[x["slate"]].append(x)
    brier = ll = 0.0
    for s, xs in by.items():
        others = [(x["z"], x["y"]) for t, ys in by.items() if t != s for x in ys]
        k = fit_k(others) if others else K0
        for x in xs:
            p = 1.0 / (1.0 + math.exp(-k * x["z"]))
            x["p"] = p
            brier += (p - x["y"]) ** 2
            ll += -(x["y"] * math.log(p) + (1 - x["y"]) * math.log(1 - p))
    n = len(res)
    return res, {"n": n, "hit": sum(x["y"] for x in res) / n if n else float("nan"),
                 "brier": brier / n if n else float("nan"), "ll": ll / n if n else float("nan")}


def mae_block(rs):
    best = {}
    for r in rs:
        k = (r["slate_date"], r["player"], r["prop"])
        if k not in best or r["book"] == "prizepicks":
            best[k] = r
    u = list(best.values())
    el = [r["actual"] - r["pm_live"] for r in u]
    ec = [r["actual"] - r["pm_cand"] for r in u]
    return {"n": len(u), "mae_live": float(np.mean(np.abs(el))), "mae_cand": float(np.mean(np.abs(ec))),
            "bias_live": float(np.mean(el)), "bias_cand": float(np.mean(ec)),
            "mean_proj_live": float(np.mean([r["pm_live"] for r in u])),
            "mean_proj_cand": float(np.mean([r["pm_cand"] for r in u])), "pairs": (el, ec)}


def boot_mae(el, ec, nboot=2000):
    d = np.abs(np.array(ec)) - np.abs(np.array(el))
    n = len(d)
    idx = np.random.default_rng(20261115).integers(0, n, size=(nboot, n))
    sims = d[idx].mean(axis=1)
    return float(d.mean()), float(np.quantile(sims, 0.025)), float(np.quantile(sims, 0.975))


out_md = []


def say(s=""):
    print(s)
    out_md.append(s)


say("# NBA candidate C vs live on the graded book lines")
say(f"Lines: {len(lines)} graded on {', '.join(VERSIONS)}; priced both ways {len(rows)} (no replay: {missing}).")
for ver in VERSIONS:
    rs = [r for r in rows if r["model_version"] == ver]
    if not rs:
        continue
    say(f"\n## {ver} ({len({r['slate_date'] for r in rs})} slates)")
    m = mae_block(rs)
    d, lo, hi = boot_mae(*m["pairs"])
    say(f"- projection error (one row per player/prop/slate, n {m['n']}): MAE live {m['mae_live']:.4f} → "
        f"candidate {m['mae_cand']:.4f} (Δ {d:+.4f} [{lo:+.4f}, {hi:+.4f}]); bias {m['bias_live']:+.3f} → "
        f"{m['bias_cand']:+.3f}; mean projection {m['mean_proj_live']:.3f} → {m['mean_proj_cand']:.3f}")
    rl, sl = arm_eval(rs, "live")
    rc, sc = arm_eval(rs, "cand")
    say(f"- every line: hit live {sl['hit'] * 100:.2f}% → candidate {sc['hit'] * 100:.2f}% (n {sl['n']} / {sc['n']}); "
        f"Brier {sl['brier']:.4f} → {sc['brier']:.4f}; log loss {sl['ll']:.4f} → {sc['ll']:.4f}")
    flips = sum(1 for a, b in zip(rl, rc) if a["lean"] != b["lean"])
    say(f"- leans flipped: {flips}")
    for lean in ("OVER", "UNDER"):
        a = [x for x in rl if x["lean"] == lean]
        b = [x for x in rc if x["lean"] == lean]
        say(f"  - {lean}: live {sum(x['y'] for x in a)}-{len(a) - sum(x['y'] for x in a)} "
            f"({100 * sum(x['y'] for x in a) / max(1, len(a)):.1f}%) → candidate {sum(x['y'] for x in b)}-"
            f"{len(b) - sum(x['y'] for x in b)} ({100 * sum(x['y'] for x in b) / max(1, len(b)):.1f}%)")
    for thr in (0.25, 0.5):
        a = [x for x in rl if x["gap"] >= thr]
        b = [x for x in rc if x["gap"] >= thr]
        say(f"  - gap ≥ {thr} sd: live {100 * sum(x['y'] for x in a) / max(1, len(a)):.2f}% (n {len(a)}) → candidate "
            f"{100 * sum(x['y'] for x in b) / max(1, len(b)):.2f}% (n {len(b)})")
    qa = [x for x in rl if x["r"].get("qualified")]
    qb = [x for x in rc if x["r"].get("qualified")]
    say(f"  - the live board's qualified lines (same rows): live {100 * sum(x['y'] for x in qa) / max(1, len(qa)):.2f}% → "
        f"candidate {100 * sum(x['y'] for x in qb) / max(1, len(qb)):.2f}% (n {len(qa)})")
    # stored-lean sanity: our normal approximation's lean vs the stored lean
    agree = sum(1 for x in rl if x["lean"] == x["r"].get("lean"))
    say(f"  - check: live arm's lean equals the stored lean on {agree} of {len(rl)} lines")
    per = C.defaultdict(lambda: [[], []])
    for a, b in zip(rl, rc):
        per[a["r"]["prop"]][0].append(a["y"])
        per[a["r"]["prop"]][1].append(b["y"])
    say("  - by prop (hit live → candidate): " + "; ".join(
        f"{p} {100 * np.mean(v[0]):.1f}→{100 * np.mean(v[1]):.1f} (n {len(v[0])})" for p, v in sorted(per.items())))
    b2b = [r for r in rs if r["b2b"]]
    if b2b:
        mb = mae_block(b2b)
        say(f"  - back-to-back lines (n {mb['n']}): MAE {mb['mae_live']:.3f} → {mb['mae_cand']:.3f}, bias "
            f"{mb['bias_live']:+.3f} → {mb['bias_cand']:+.3f}")

with open(os.path.join(HERE, "book_backtest.md"), "w", encoding="utf-8") as f:
    f.write("\n".join(out_md) + "\n")
