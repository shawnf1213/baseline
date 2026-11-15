"""The three pre-registered NBA reads, run 2026-11-14/15 (operator: "do steps 1-3").

OFFLINE: reads the read-only dump of every priced NBA line (nbapp: cache rows,
fetched through the Postgres public proxy in a READ ONLY session) at
NBAPP_RAW (default: the 11/14 status scratch folder). No network.

Per model version, NEVER pooled. Projection error is read on DE-DUPLICATED
lines: the same player/prop/slate priced on both books carries one projection
and one outcome, so it counts once (the PrizePicks row when both exist).
Never judged by W-L (FREEZE_LOG 69 / 77 / 78 pre-registrations).

  READ 1 (FREEZE_LOG 69, due 11/03): minutes MAE on graded lines, overall and
         with a listed-out teammate (n >= 300); with and without each stored
         minutes term. (The stored minutes_prev is the previous TAG's minutes,
         which isolates only the newest tag of each build — reported where it
         differs.)
  READ 2 (FREEZE_LOG 77, due 11/04): points / rebounds / assists MAE and bias
         with the fitted teammate term divided back out, where it moved the
         projection 2%+ (n >= 300) and overall; star-out lines apart.
  READ 3 (FREEZE_LOG 78, due 11/14): error and bias with the position factors
         divided back out, all lines and where a factor moved 1%+; does the
         shadow head-to-head reading predict the residual (n >= 500)?
"""
import collections as C
import json
import math
import os
import random
import sys

RAW = os.getenv("NBAPP_RAW", r"D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94"
                             r"\scratchpad\status1114\nbapp_raw.json")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
os.makedirs(OUT, exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

VERSIONS = ["2026.10.16-early-season", "2026.10.21-points-by-shot", "2026.10.22-fair-edge",
            "2026.10.27-opponent-absences", "2026.10.28-absence-fit", "2026.10.31-matchup",
            "2026.11.03-calibrated"]
SINGLE = ("pts", "reb", "ast", "fg3m", "nba_fantasy_pts")
RNG = random.Random(20261115)

D = json.load(open(RAW, encoding="utf-8"))
ROWS = [r for r in D["rows"] if r.get("status") == "graded" and isinstance(r.get("actual"), (int, float))]
print("fetched", D["fetched_at"], "| graded rows", len(ROWS))


def pmean(r):
    v = r.get("projection_mean")
    return float(v) if isinstance(v, (int, float)) else (float(r["projection"]) if isinstance(r.get("projection"), (int, float)) else None)


def dedupe(rows):
    """One row per (version, slate, player, prop); PrizePicks first."""
    best = {}
    for r in rows:
        k = (r.get("model_version"), r.get("slate_date"), r.get("player"), r.get("prop"))
        if k not in best or (best[k].get("book") != "prizepicks" and r.get("book") == "prizepicks"):
            best[k] = r
    return list(best.values())


def stats(errs):
    if not errs:
        return {"n": 0}
    n = len(errs)
    mae = sum(abs(e) for e in errs) / n
    bias = sum(errs) / n
    return {"n": n, "mae": round(mae, 3), "bias": round(bias, 3)}


def boot_diff(a_err, b_err, nboot=2000):
    """Paired bootstrap of MAE(b) - MAE(a) on the same lines: (diff, lo, hi)."""
    n = len(a_err)
    if n < 20:
        return None
    d = [abs(b) - abs(a) for a, b in zip(a_err, b_err)]
    base = sum(d) / n
    sims = []
    for _ in range(nboot):
        s = 0.0
        for _ in range(n):
            s += d[RNG.randrange(n)]
        sims.append(s / n)
    sims.sort()
    return round(base, 4), round(sims[int(0.025 * nboot)], 4), round(sims[int(0.975 * nboot)], 4)


def fmt(s):
    return f"n {s['n']:5d}  MAE {s.get('mae', float('nan')):.3f}  bias {s.get('bias', float('nan')):+.3f}" if s["n"] else "n     0"


REPORT = {}
lines_md = []


def say(s=""):
    print(s)
    lines_md.append(s)


# ── READ 1: MINUTES ──────────────────────────────────────────────────────────
say("# READ 1 — minutes (FREEZE_LOG 69, due 2026-11-03)")
say("Minutes error = actual minutes − projected minutes, on de-duplicated graded lines")
say("(one row per player-slate: minutes do not depend on the prop).")
say("")
for ver in VERSIONS:
    rs = [r for r in ROWS if r.get("model_version") == ver and isinstance(r.get("minutes_actual"), (int, float))
          and isinstance(r.get("minutes"), (int, float)) and r["minutes_actual"] > 0]
    # one row per player-slate
    seen, one = set(), []
    for r in sorted(rs, key=lambda x: x.get("book") != "prizepicks"):
        k = (r.get("slate_date"), r.get("player"))
        if k in seen:
            continue
        seen.add(k)
        one.append(r)
    if not one:
        continue
    err = [r["minutes_actual"] - r["minutes"] for r in one]
    say(f"## {ver}")
    say(f"- all player-slates: {fmt(stats(err))}")
    out_mate = [r for r in one if (r.get("absence_fit") or {}).get("mates") and any(
        str(m).endswith(":out") for m in (r.get("absence_fit") or {}).get("mates") or [])]
    if out_mate:
        say(f"- with a listed-out teammate (fitted term): {fmt(stats([r['minutes_actual'] - r['minutes'] for r in out_mate]))}")
    # With / without each stored term, on the rows that carry the derivation.
    der = [r for r in one if isinstance(r.get("minutes_base"), (int, float))]
    if der:
        def without(r, term):
            m = float(r["minutes"])
            af = r.get("minutes_absence_factor")
            af = float(af) if isinstance(af, (int, float)) and af > 0 else 1.0
            comps = r.get("minutes_components") or {}
            if term == "absence":
                return m / af
            if term in comps and isinstance(comps[term], (int, float)):
                # minutes = (base + additive terms) x absence factor; a term's stored
                # value is in minutes before the absence factor.
                return m - float(comps[term]) * af
            return m
        for term in ("absence", "role_trend", "blowout", "rest", "return", "restriction"):
            moved = [r for r in der if abs(without(r, term) - r["minutes"]) >= 0.05]
            if len(moved) < 30:
                continue
            e_with = [r["minutes_actual"] - r["minutes"] for r in moved]
            e_wo = [r["minutes_actual"] - without(r, term) for r in moved]
            sw, so = stats(e_with), stats(e_wo)
            bd = boot_diff(e_wo, e_with)
            say(f"- term `{term}` (moved {len(moved)} player-slates): with {sw['mae']:.3f} (bias {sw['bias']:+.3f}) "
                f"vs without {so['mae']:.3f} (bias {so['bias']:+.3f}); with − without {bd[0]:+.3f} [{bd[1]:+.3f}, {bd[2]:+.3f}]"
                if bd else f"- term `{term}`: n {len(moved)}")
    prev = [r for r in one if isinstance(r.get("minutes_prev"), (int, float)) and abs(r["minutes_prev"] - r["minutes"]) >= 0.05]
    if prev:
        e1 = [r["minutes_actual"] - r["minutes"] for r in prev]
        e0 = [r["minutes_actual"] - r["minutes_prev"] for r in prev]
        say(f"- vs the previous tag's re-priced minutes (rows where they differ, n {len(prev)}): "
            f"this {stats(e1)['mae']:.3f} vs previous {stats(e0)['mae']:.3f}")
    # By role / games played: where are the misses?
    say("")

# ── READ 2: THE FITTED TEAMMATE TERM ─────────────────────────────────────────
say("# READ 2 — the league-wide teammate term (FREEZE_LOG 77, due 2026-11-04)")
say("Projection without the term = projection_mean / (minutes factor m × the stat's rate factor).")
say("Points use the shot model, whose two-point/free-throw factor is built so the points")
say("total scales by the fitted points factor; dividing the mean by m × pts is that inverse.")
say("Star out = a listed-out teammate whose name carries ':out' and whose removal moved the")
say("player's points factor by 5%+ (the term's own size; no outcome used).")
say("")
for ver in ("2026.10.28-absence-fit", "2026.10.31-matchup", "2026.11.03-calibrated"):
    rs = dedupe([r for r in ROWS if r.get("model_version") == ver and r.get("prop") in ("pts", "reb", "ast")])
    say(f"## {ver}")
    for prop in ("pts", "reb", "ast", "ALL"):
        sub = rs if prop == "ALL" else [r for r in rs if r.get("prop") == prop]
        e_with, e_wo, moved_with, moved_wo, star_with, star_wo = [], [], [], [], [], []
        for r in sub:
            pm = pmean(r)
            if pm is None:
                continue
            af = r.get("absence_fit") or {}
            m = af.get("m") if isinstance(af.get("m"), (int, float)) else 1.0
            f = af.get(r["prop"]) if isinstance(af.get(r["prop"]), (int, float)) else 1.0
            tot = (m or 1.0) * (f or 1.0)
            wo = pm / tot if tot > 0 else pm
            e_with.append(r["actual"] - pm)
            e_wo.append(r["actual"] - wo)
            if abs(tot - 1.0) >= 0.02:
                moved_with.append(r["actual"] - pm)
                moved_wo.append(r["actual"] - wo)
                outs = [s for s in af.get("mates") or [] if str(s).endswith(":out")]
                if outs and abs((af.get("pts") or 1.0) * (m or 1.0) - 1.0) >= 0.05:
                    star_with.append(r["actual"] - pm)
                    star_wo.append(r["actual"] - wo)
        if not e_with:
            continue
        a, b = stats(e_with), stats(e_wo)
        mv_a, mv_b = stats(moved_with), stats(moved_wo)
        bd = boot_diff(moved_wo, moved_with) if moved_with else None
        say(f"- {prop:4s} all: with {a['mae']:.3f} (bias {a['bias']:+.3f}) vs without {b['mae']:.3f} "
            f"(bias {b['bias']:+.3f}), n {a['n']}")
        if mv_a["n"]:
            say(f"  - moved 2%+: n {mv_a['n']}: with {mv_a['mae']:.3f} (bias {mv_a['bias']:+.3f}) vs without "
                f"{mv_b['mae']:.3f} (bias {mv_b['bias']:+.3f}); with − without "
                + (f"{bd[0]:+.3f} [{bd[1]:+.3f}, {bd[2]:+.3f}]" if bd else "n/a"))
        if star_with:
            s_a, s_b = stats(star_with), stats(star_wo)
            say(f"  - star out (n {s_a['n']}): with {s_a['mae']:.3f} (bias {s_a['bias']:+.3f}) vs without "
                f"{s_b['mae']:.3f} (bias {s_b['bias']:+.3f})")
    say("")

# ── READ 3: POSITION DEFENCE AND THE SHADOW H2H ──────────────────────────────
say("# READ 3 — position defence and head-to-head (FREEZE_LOG 78, due 2026-11-14)")
say("Projection without the position term = projection_mean / factor (single stats).")
say("")
for ver in ("2026.10.31-matchup", "2026.11.03-calibrated"):
    rs = dedupe([r for r in ROWS if r.get("model_version") == ver and r.get("prop") in SINGLE])
    say(f"## {ver}")
    tot_with, tot_wo, mv_with, mv_wo = [], [], [], []
    per = C.defaultdict(lambda: [[], [], [], []])
    for r in rs:
        pm = pmean(r)
        pd_ = r.get("position_defence") or {}
        if pm is None or not pd_:
            continue
        f = pd_.get(r["prop"]) if (pd_.get("applied") and isinstance(pd_.get(r["prop"]), (int, float))) else 1.0
        wo = pm / f if f else pm
        ew, eo = r["actual"] - pm, r["actual"] - wo
        tot_with.append(ew)
        tot_wo.append(eo)
        per[r["prop"]][0].append(ew)
        per[r["prop"]][1].append(eo)
        if abs(f - 1.0) >= 0.01:
            mv_with.append(ew)
            mv_wo.append(eo)
            per[r["prop"]][2].append(ew)
            per[r["prop"]][3].append(eo)
    a, b = stats(tot_with), stats(tot_wo)
    say(f"- all single-stat lines: with {a['mae']:.3f} (bias {a['bias']:+.3f}) vs without {b['mae']:.3f} "
        f"(bias {b['bias']:+.3f}), n {a['n']}")
    if mv_with:
        c_, d_ = stats(mv_with), stats(mv_wo)
        bd = boot_diff(mv_wo, mv_with)
        say(f"- factor moved 1%+: n {c_['n']}: with {c_['mae']:.3f} (bias {c_['bias']:+.3f}) vs without "
            f"{d_['mae']:.3f} (bias {d_['bias']:+.3f}); with − without {bd[0]:+.3f} [{bd[1]:+.3f}, {bd[2]:+.3f}]")
    for prop, (w, o, mw, mo) in sorted(per.items()):
        if mw:
            say(f"  - {prop}: moved 1%+ n {len(mw)}: with {stats(mw)['mae']:.3f} vs without {stats(mo)['mae']:.3f}")
    # H2H: does log(h2h_shrunk) predict log(actual / projection) beyond the projection?
    xs, ys, ns = [], [], []
    for r in rs:
        pm = pmean(r)
        pd_ = r.get("position_defence") or {}
        sh = (pd_.get("h2h_shrunk") or {}).get(r["prop"])
        if pm is None or pm <= 0 or not isinstance(sh, (int, float)) or sh <= 0:
            continue
        # residual on a ratio scale, with a +1 guard so a zero night stays finite
        y = math.log((r["actual"] + 1.0) / (pm + 1.0))
        x = math.log(sh)
        xs.append(x)
        ys.append(y)
        ns.append(int(pd_.get("h2h_n") or 0))
    if len(xs) >= 50:
        n = len(xs)
        mx, my = sum(xs) / n, sum(ys) / n
        sxx = sum((x - mx) ** 2 for x in xs)
        sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        syy = sum((y - my) ** 2 for y in ys)
        beta = sxy / sxx if sxx else float("nan")
        r_ = sxy / math.sqrt(sxx * syy) if sxx and syy else float("nan")
        resid = [y - my - beta * (x - mx) for x, y in zip(xs, ys)]
        se = math.sqrt(sum(e * e for e in resid) / (n - 2) / sxx) if sxx else float("nan")
        say(f"- H2H (shrunk) vs residual log((actual+1)/(proj+1)): n {n}, slope {beta:+.3f} (SE {se:.3f}, "
            f"t {beta / se:+.2f}), r {r_:+.3f}. A slope of 1 = the shrunk reading is right as it stands; 0 = no signal.")
        # deeper samples only
        deep = [(x, y) for x, y, k in zip(xs, ys, ns) if k >= 5]
        if len(deep) >= 50:
            n2 = len(deep)
            mx2 = sum(x for x, _ in deep) / n2
            my2 = sum(y for _, y in deep) / n2
            sxx2 = sum((x - mx2) ** 2 for x, _ in deep)
            sxy2 = sum((x - mx2) * (y - my2) for x, y in deep)
            b2 = sxy2 / sxx2 if sxx2 else float("nan")
            res2 = [y - my2 - b2 * (x - mx2) for x, y in deep]
            se2 = math.sqrt(sum(e * e for e in res2) / (n2 - 2) / sxx2) if sxx2 else float("nan")
            say(f"  - meetings >= 5: n {n2}, slope {b2:+.3f} (SE {se2:.3f}, t {b2 / se2:+.2f})")
    say("")

with open(os.path.join(HERE, "results.md"), "w", encoding="utf-8") as f:
    f.write("\n".join(lines_md) + "\n")
print("\nwrote", os.path.join(HERE, "results.md"))
