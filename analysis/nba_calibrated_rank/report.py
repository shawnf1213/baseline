"""Build results.md and out/table_main.csv from the backtest outputs (offline)."""
import csv
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")


def J(name):
    return json.load(open(os.path.join(OUT, name), encoding="utf-8"))


M, BOOT, CONC, SENS, OVL = J("metrics_by_version.json"), J("bootstrap.json"), J("concordance.json"), \
    J("sensitivity.json"), J("overlap.json")
KF, TH, SK, TOPK = J("k_fits.json"), J("arm_c_thresholds.json"), J("skipped_versions.json"), J("topk_curves.json")
D = json.load(open(os.path.join(HERE, "rows.json"), encoding="utf-8"))
VERS = list(M.keys())[::-1]           # newest first


def pct(x):
    return "-" if x is None else f"{100 * x:.1f}%"


def f2(x, signed=False):
    return "-" if x is None else (f"{x:+.2f}" if signed else f"{x:.2f}")


def f3(x):
    return "-" if x is None else f"{x:.3f}".lstrip("0") if x < 1 else f"{x:.3f}"


def thin(n):
    return " (very thin)" if n < 10 else " (thin)" if n < 30 else ""


rows_csv = []
L = []
L.append("# NBA calibrated-rank backtest: results")
L.append("")
L.append("## Verdict (operator's rule, applied strictly)")
L.append("")
L.append("**KEEP ranking by the framework number.** Ranking by the calibrated chance fails the rule on the live "
         "model's data (2026.10.31-matchup; 2026.11.03-calibrated has 0 graded lines and prices with the same "
         "projections). The star is no better (2-4 both), the slip legs and slips are worse (14-10 vs 16-8; "
         "3/12 vs 5/12 cashed) and its Brier is worse on both. Only the top-10 list improves (35-19 vs 35-23, "
         "+4.5 pts, 95% CI -5.3 to +13.3 by slate), with lower MAE and an equal Brier. No version passes on "
         "the star, legs and list together.")
L.append("")
L.append(f"Data: one read-only fetch at {D.get('fetched_at')} ({D.get('n')} priced lines; the 2026-11-03 22:02 "
         "snapshot's 13,061 rows are unchanged; the only new rows are 882 PENDING 11/04 lines under "
         "2026.11.03-calibrated). Offline from there. Every number is per model_version, never pooled.")
L.append("")
L.append("Arms on identical pools (stored `qualified` rows, graded + void, one model_version x book x slate):")
L.append("- **A (live)**: framework confidence, tie-break p_side (proxy for edge_sd, which is not a row field).")
L.append("- **B (calibrated)**: p_side, tie-break |edge|.")
L.append("- Both then apply one prop per player, pick_star (pts/reb/ast/fg3m, no coin flip), the list "
         "(10, star first), slip_legs (star + strongest, one per game, 4) and pair_slips ([1,2],[3,4]).")
L.append("")
L.append("Brier = calibrated chance `sigmoid(k*logit(p_side/(1-p_push)))` with an out-of-sample k "
         "(leave-one-slate-out MAP fit within the version). MAE / bias = actual - projection_mean. "
         "Slip cash = cashed / (cashed + lost) under the brief's fallback rule.")
L.append("")
L.append("## Per version: A vs B")
L.append("")
L.append("| Version | Selection | n A / B | A W-L (hit) | B W-L (hit) | MAE A / B | bias A / B | Brier A / B |")
L.append("|---|---|---|---|---|---|---|---|")
for v in VERS:
    a_all, b_all = M[v]["A"]["all"], M[v]["B"]["all"]
    for sel, lab in (("star", "star"), ("legs", "slip legs"), ("list", "top-10 list")):
        a, b = a_all[sel], b_all[sel]
        wl = a["W"] + a["L"]
        L.append(f"| {v} | {lab}{thin(wl)} | {a['n']} / {b['n']} | {a['W']}-{a['L']} ({pct(a['hit'])}) | "
                 f"{b['W']}-{b['L']} ({pct(b['hit'])}) | {f2(a['mae'])} / {f2(b['mae'])} | "
                 f"{f2(a['bias'], True)} / {f2(b['bias'], True)} | "
                 f"{f3((a['loso'] or {}).get('brier'))} / {f3((b['loso'] or {}).get('brier'))} |")
        rows_csv.append({"version": v, "selection": sel, "n_A": a["n"], "n_B": b["n"], "W_A": a["W"], "L_A": a["L"],
                         "W_B": b["W"], "L_B": b["L"], "push_A": a["PUSH"], "push_B": b["PUSH"],
                         "void_A": a["VOID"], "void_B": b["VOID"], "hit_A": a["hit"], "hit_B": b["hit"],
                         "mae_A": a["mae"], "mae_B": b["mae"], "nmae_A": a["nmae"], "nmae_B": b["nmae"],
                         "bias_A": a["bias"], "bias_B": b["bias"],
                         "brier_loso_A": (a["loso"] or {}).get("brier"), "brier_loso_B": (b["loso"] or {}).get("brier"),
                         "logloss_loso_A": (a["loso"] or {}).get("logloss"),
                         "logloss_loso_B": (b["loso"] or {}).get("logloss"),
                         "brier_stored_A": (a["stored"] or {}).get("brier"),
                         "brier_stored_B": (b["stored"] or {}).get("brier"),
                         "gap_pts_A": (a["loso"] or {}).get("gap_pts"), "gap_pts_B": (b["loso"] or {}).get("gap_pts")})
    sa, sb = a_all["slips_fallback"], b_all["slips_fallback"]
    la, lb = a_all["slips_live_slipview"], b_all["slips_live_slipview"]
    L.append(f"| {v} | slips (cash){thin(sa['cashed'] + sa['lost'])} | {sa['slips']} / {sb['slips']} | "
             f"{sa['cashed']}/{sa['cashed'] + sa['lost']} ({pct(sa['cash_rate'])}) | "
             f"{sb['cashed']}/{sb['cashed'] + sb['lost']} ({pct(sb['cash_rate'])}) | "
             f"void A {sa['void_or_refund']} / B {sb['void_or_refund']} | live grader {pct(la['cash_rate'])} / "
             f"{pct(lb['cash_rate'])} | |")
    rows_csv.append({"version": v, "selection": "slips", "n_A": sa["slips"], "n_B": sb["slips"],
                     "W_A": sa["cashed"], "L_A": sa["lost"], "W_B": sb["cashed"], "L_B": sb["lost"],
                     "void_A": sa["void_or_refund"], "void_B": sb["void_or_refund"],
                     "hit_A": sa["cash_rate"], "hit_B": sb["cash_rate"]})
with open(os.path.join(OUT, "table_main.csv"), "w", newline="", encoding="utf-8") as f:
    keys = []
    for r in rows_csv:
        keys += [k for k in r if k not in keys]
    w = csv.DictWriter(f, fieldnames=keys)
    w.writeheader()
    w.writerows(rows_csv)

L.append("")
L.append("## Paired bootstrap, B - A hit rate (percentage points, 5000 resamples)")
L.append("")
L.append("| Version | slates | list: diff [95% CI by slate] | legs: diff [95% CI by slate] | list by game | legs by game |")
L.append("|---|---|---|---|---|---|")
for v in VERS:
    bl, bg = BOOT[v]["list"], BOOT[v]["legs"]
    s = bl["by_slate"]["clusters"]

    def c(x):
        return f"{x['diff_pts']:+.1f} [{x['ci95_pts'][0]:+.1f}, {x['ci95_pts'][1]:+.1f}]" if x else "-"
    L.append(f"| {v} | {s}{' (CI not meaningful)' if s < 3 else ' (coarse)' if s < 5 else ''} | {c(bl['by_slate'])} | "
             f"{c(bg['by_slate'])} | {c(bl['by_game'])} ({bl['by_game']['clusters']} games) | "
             f"{c(bg['by_game'])} ({bg['by_game']['clusters']} games) |")

L.append("")
L.append("## Supplementary reads (not part of the rule)")
L.append("")
L.append("Within-pool concordance over every W/L pair of qualified rows (share where the winner has the higher "
         "number; 0.5 = no ordering power):")
L.append("")
L.append("| Version | pairs | framework conf | p_side |")
L.append("|---|---|---|---|")
for v in VERS:
    c = CONC[v]
    L.append(f"| {v} | {c['pairs']} | {c['auc_framework']:.3f} | {c['auc_p_side']:.3f} |")
L.append("")
L.append("Arm A with random tie-breaks inside equal framework confidence (400 draws, mean hit) vs B:")
L.append("")
L.append("| Version | star A-rand / B | legs A-rand / B | list A-rand / B |")
L.append("|---|---|---|---|")
for v in VERS:
    s = SENS["A_random_ties"][v]
    b = M[v]["B"]["all"]
    L.append(f"| {v} | {pct(s['star']['mean_hit'])} / {pct(b['star']['hit'])} | {pct(s['legs']['mean_hit'])} / "
             f"{pct(b['legs']['hit'])} | {pct(s['list']['mean_hit'])} / {pct(b['list']['hit'])} |")
L.append("")
L.append("Overlap of the two arms' selections (same plays chosen):")
L.append("")
for v in VERS:
    o = OVL[v]
    L.append(f"- {v}: same star {o['same_star']}, list {o['list_shared']}, legs {o['legs_shared']}")
L.append("")
L.append("Optional arm C (B order + p_side >= t) and C2 (A order + p_side >= t); t chosen on the PREVIOUS "
         "version only (max list hit, >= 30 W/L):")
L.append("")
L.append("| Version | t (chosen on) | C star / legs / list | C2 star / legs / list |")
L.append("|---|---|---|---|")
for v in VERS:
    t = TH[v]
    if t.get("t") is None:
        L.append(f"| {v} | none ({t.get('chosen_on') or 'no earlier version'}) | - | - |")
        continue
    c, c2 = M[v]["C"]["all"], M[v]["C2"]["all"]

    def trio(m):
        return " / ".join(f"{m[s]['W']}-{m[s]['L']}" for s in ("star", "legs", "list"))
    L.append(f"| {v} | {t['t']} ({t['chosen_on']}) | {trio(c)} | {trio(c2)} |")
L.append("")
L.append("Slopes: stored k (in-sample) and leave-one-slate-out k (used for Brier):")
L.append("")
for v in VERS:
    L.append(f"- {v}: stored {KF[v]['stored_k']} (refit {KF[v]['refit_k_all']}, n {KF[v]['refit_n_all']}); LOSO "
             + ", ".join(f"{s} {x['k']}" for s, x in KF[v]["loso"].items()))
L.append("")
L.append("Skipped versions: " + "; ".join(f"{v}: {x['rows']} rows {x['status']}, qualified {x['qualified']}, "
                                           f"confidence_framework stored: {x['has_confidence_framework']}"
                                           for v, x in SK.items()))
L.append("")
L.append("## Exceptions and caveats")
L.append("")
for c in (
    "2026.11.03-calibrated has 0 graded lines. There was no 11/03 slate; its 882 rows are pending 11/04 lines. "
    "Its tag changed only the shown confidence, not the projections, so 10.31-matchup carries the live model's "
    "evidence. Its rows do NOT store confidence_framework or edge_sd (nba/pricedlines._row sends only "
    "`confidence`, now the calibrated %). Arm A therefore cannot be rebuilt for that version from this endpoint "
    "unless those fields are added. Check: the stored % = round(100*calibrated_p(p_side, p_push, k=0.2037)) "
    "on 881/881 checkable 11/04 rows.",
    "Thin samples: the star has 4-12 per version and slips 5-20; legs 12-42 and the list 32-114. No B-A "
    "interval excludes zero except the degenerate 2-slate ones. The slate bootstrap has 2-6 slates per "
    "version, so a game-cluster bootstrap is shown beside it.",
    "Arm A's tie-break: edge_sd is not a row field, so p_side stands in for it. 29 of 40 pools tie on the top "
    "framework confidence. With random tie-breaks the 10.31 read is unchanged in direction (A-rand star 55.5%, "
    "legs 60.5%, list 59.8% vs B 33.3 / 58.3 / 64.8).",
    "Pool = the stored `qualified` flag, because the edge_sd gate can't be recomputed. 0 qualified rows break "
    "the p/conf gates, and 70 non-qualified rows clear them, so edge_sd or the prior-season gate decided "
    "those. Each row is the LATEST pre-tip pricing, not the 11:00 board's snapshot, so arm A is a re-ranking, "
    "not the posted record. Today's posting rules are applied to every version.",
    "10 book-slates straddle two versions. Each version's share is its own pool (never pooled). Dropping "
    "those partial pools changes one direction: 10.27's slip legs go from B worse (12-4 vs 13-3) to a tie "
    "(7-1 each). 10.31 has no partial pools.",
    "Slips: NBA rows carry no resolved_at, so the brief's fallback grades them (cashed only when both legs "
    "W; void when any leg is PUSH or VOID and none is L). backend/slipview.result() as it runs on NBA rows, "
    "where W+PUSH cashes, differs only in 10.21 (75% -> 83%, both arms) and 10.22 B (26% -> 30%).",
    "Calibration uses a leave-one-slate-out k (same MAP solver; the full refit reproduces every stored k "
    "exactly). The stored in-sample k gives the same direction on 10.31. The slopes are small (0.03-0.35), "
    "so nearly every selected play sits in the 50-60% bands. Where B differs, its top band is "
    "overconfident (10.31 list, 60-64%: n=7, hit 43%).",
    "p_push is unknown on 269 qualified whole-line OVER rows (p_under is not a row field), so it is set to 0 "
    "there. Derived p_push on whole-line UNDERs averages 0.7%. Ranking by p_side/(1-p_push) picks the "
    "identical plays in every version.",
    "Coin flips are reproduced as |projection - line| < KNIFE_EDGE (projection_mean for the two "
    "pre-fair-edge versions). prior_season_only and preseason are not row fields: such rows never qualify "
    "and are never recorded.",
    "Raw MAE mixes props. Normalised by each prop's MAE, 10.31 legs are worse under B (0.993 vs 0.966) and the "
    "list better (0.955 vs 1.030).",
    "Mechanism: B's star is nearly always an extreme-p_side UNDER on a low line (10.31: 6 of 6 UNDER, mean "
    "p_side 0.89). p_side orders the whole qualified pool a little better than the framework number in 3 of "
    "6 versions (10.31 concordance 0.575 vs 0.532). Its top end, where the star and slip legs come from, is "
    "the least reliable part.",
    "Optional C/C2: the thresholds chosen on the previous version are unstable (0.52-0.78, none for two "
    "versions). C2 (framework order plus p_side >= 0.68) did well on 10.31, but that is one out-of-sample "
    "read with no support elsewhere. Nothing to ship; at most pre-register it in shadow.",
    "Skipped versions: 2026.10.22-uncapped (1 row) and 2026.10.27-role-prior (10 rows). The rows match "
    "/api/admin/nba_priced exactly (0 mismatches over 60 version x prop cells).",
):
    L.append(f"- {c}")
open(os.path.join(HERE, "results.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
print("\n".join(L))
