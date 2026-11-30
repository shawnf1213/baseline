# NBA calibrated-rank backtest: results

## Verdict (operator's rule, applied strictly)

**KEEP ranking by the framework number.** Ranking by the calibrated chance fails the rule on the live model's data (2026.10.31-matchup; 2026.11.03-calibrated has 0 graded lines and prices with the same projections). The star is no better (2-4 both), the slip legs and slips are worse (14-10 vs 16-8; 3/12 vs 5/12 cashed) and its Brier is worse on both. Only the top-10 list improves (35-19 vs 35-23, +4.5 pts, 95% CI -5.3 to +13.3 by slate), with lower MAE and an equal Brier. No version passes on the star, legs and list together.

Data: one read-only fetch at 2026-11-04T00:41:18-0500 (13943 priced lines; the 2026-11-03 22:02 snapshot's 13,061 rows are unchanged; the only new rows are 882 PENDING 11/04 lines under 2026.11.03-calibrated). Offline from there. Every number is per model_version, never pooled.

Arms on identical pools (stored `qualified` rows, graded + void, one model_version x book x slate):
- **A (live)**: framework confidence, tie-break p_side (proxy for edge_sd, which is not a row field).
- **B (calibrated)**: p_side, tie-break |edge|.
- Both then apply one prop per player, pick_star (pts/reb/ast/fg3m, no coin flip), the list (10, star first), slip_legs (star + strongest, one per game, 4) and pair_slips ([1,2],[3,4]).

Brier = calibrated chance `sigmoid(k*logit(p_side/(1-p_push)))` with an out-of-sample k (leave-one-slate-out MAP fit within the version). MAE / bias = actual - projection_mean. Slip cash = cashed / (cashed + lost) under the brief's fallback rule.

## Per version: A vs B

| Version | Selection | n A / B | A W-L (hit) | B W-L (hit) | MAE A / B | bias A / B | Brier A / B |
|---|---|---|---|---|---|---|---|
| 2026.10.31-matchup | star (very thin) | 6 / 6 | 2-4 (33.3%) | 2-4 (33.3%) | 2.09 / 2.21 | +0.20 / +2.21 | .294 / .337 |
| 2026.10.31-matchup | slip legs (thin) | 24 / 24 | 16-8 (66.7%) | 14-10 (58.3%) | 4.89 / 4.00 | -1.64 / +0.26 | .236 / .248 |
| 2026.10.31-matchup | top-10 list | 60 / 60 | 35-23 (60.3%) | 35-19 (64.8%) | 5.35 / 4.67 | -1.23 / +0.57 | .246 / .245 |
| 2026.10.31-matchup | slips (cash) (thin) | 12 / 12 | 5/12 (41.7%) | 3/12 (25.0%) | void A 0 / B 0 | live grader 41.7% / 25.0% | |
| 2026.10.28-absence-fit | star (very thin) | 7 / 7 | 5-2 (71.4%) | 3-4 (42.9%) | 2.24 / 5.30 | -0.87 / -1.05 | .256 / .254 |
| 2026.10.28-absence-fit | slip legs | 30 / 30 | 18-12 (60.0%) | 20-10 (66.7%) | 4.85 / 4.41 | -1.01 / -3.04 | .257 / .246 |
| 2026.10.28-absence-fit | top-10 list | 77 / 77 | 38-36 (51.3%) | 46-31 (59.7%) | 4.79 / 4.53 | +0.64 / -0.72 | .254 / .248 |
| 2026.10.28-absence-fit | slips (cash) (thin) | 14 / 14 | 6/14 (42.9%) | 6/14 (42.9%) | void A 0 / B 0 | live grader 42.9% / 42.9% | |
| 2026.10.27-opponent-absences | star (very thin) | 4 / 4 | 2-2 (50.0%) | 1-3 (25.0%) | 1.24 / 2.10 | +1.00 / +2.10 | .319 / .355 |
| 2026.10.27-opponent-absences | slip legs (thin) | 16 / 16 | 13-3 (81.2%) | 12-4 (75.0%) | 3.07 / 2.18 | +0.14 / +0.57 | .233 / .239 |
| 2026.10.27-opponent-absences | top-10 list | 40 / 40 | 26-14 (65.0%) | 29-11 (72.5%) | 4.01 / 3.39 | -0.59 / -0.40 | .240 / .237 |
| 2026.10.27-opponent-absences | slips (cash) (very thin) | 8 / 8 | 5/8 (62.5%) | 4/8 (50.0%) | void A 0 / B 0 | live grader 62.5% / 50.0% | |
| 2026.10.22-fair-edge | star (thin) | 12 / 12 | 3-8 (27.3%) | 4-7 (36.4%) | 4.01 / 4.07 | -0.47 / +1.72 | .260 / .288 |
| 2026.10.22-fair-edge | slip legs | 42 / 42 | 18-21 (46.2%) | 23-18 (56.1%) | 7.22 / 5.68 | -3.26 / -0.32 | .255 / .259 |
| 2026.10.22-fair-edge | top-10 list | 114 / 114 | 62-49 (55.9%) | 63-48 (56.8%) | 5.90 / 5.34 | -2.32 / -1.93 | .251 / .253 |
| 2026.10.22-fair-edge | slips (cash) (thin) | 20 / 20 | 4/19 (21.1%) | 5/19 (26.3%) | void A 1 / B 1 | live grader 21.1% / 30.0% | |
| 2026.10.21-points-by-shot | star (very thin) | 4 / 4 | 2-1 (66.7%) | 2-1 (66.7%) | 4.61 / 4.61 | -3.94 / -3.94 | .149 / .149 |
| 2026.10.21-points-by-shot | slip legs (thin) | 12 / 12 | 8-2 (80.0%) | 8-2 (80.0%) | 3.94 / 3.94 | -2.52 / -2.35 | .160 / .160 |
| 2026.10.21-points-by-shot | top-10 list (thin) | 32 / 32 | 21-8 (72.4%) | 22-7 (75.9%) | 3.91 / 3.74 | -2.11 / -2.13 | .205 / .200 |
| 2026.10.21-points-by-shot | slips (cash) (very thin) | 6 / 6 | 3/4 (75.0%) | 3/4 (75.0%) | void A 2 / B 2 | live grader 83.3% / 83.3% | |
| 2026.10.16-early-season | star (very thin) | 4 / 4 | 2-2 (50.0%) | 1-3 (25.0%) | 4.23 / 4.24 | -0.12 / +0.44 | .288 / .327 |
| 2026.10.16-early-season | slip legs (thin) | 13 / 13 | 10-3 (76.9%) | 8-5 (61.5%) | 3.06 / 3.19 | +0.06 / +0.10 | .226 / .241 |
| 2026.10.16-early-season | top-10 list | 32 / 32 | 16-16 (50.0%) | 14-18 (43.8%) | 3.76 / 3.93 | +0.97 / +1.12 | .255 / .265 |
| 2026.10.16-early-season | slips (cash) (very thin) | 5 / 5 | 2/5 (40.0%) | 1/5 (20.0%) | void A 0 / B 0 | live grader 40.0% / 20.0% | |

## Paired bootstrap, B - A hit rate (percentage points, 5000 resamples)

| Version | slates | list: diff [95% CI by slate] | legs: diff [95% CI by slate] | list by game | legs by game |
|---|---|---|---|---|---|
| 2026.10.31-matchup | 3 (coarse) | +4.5 [-5.3, +13.3] | -8.3 [-25.0, +12.5] | +4.5 [-11.6, +21.9] (21 games) | -8.3 [-30.3, +13.0] (19 games) |
| 2026.10.28-absence-fit | 4 (coarse) | +8.4 [-7.1, +23.4] | +6.7 [-28.6, +43.3] | +8.4 [-4.0, +22.5] (26 games) | +6.7 [-13.3, +27.9] (22 games) |
| 2026.10.27-opponent-absences | 2 (CI not meaningful) | +7.5 [-5.0, +20.0] | -6.2 [-12.5, +0.0] | +7.5 [-10.1, +20.0] (14 games) | -6.2 [-18.8, +0.0] (9 games) |
| 2026.10.22-fair-edge | 6 | +0.9 [-4.4, +7.5] | +9.9 [-5.9, +26.1] | +0.9 [-10.9, +13.0] (36 games) | +9.9 [-9.6, +29.2] (33 games) |
| 2026.10.21-points-by-shot | 2 (CI not meaningful) | +3.4 [+0.0, +5.3] | +0.0 [+0.0, +0.0] | +3.4 [+0.0, +10.5] (10 games) | +0.0 [-7.5, +7.5] (8 games) |
| 2026.10.16-early-season | 2 (CI not meaningful) | -6.2 [-10.0, +0.0] | -15.4 [-16.7, -14.3] | -6.2 [-10.6, +0.0] (9 games) | -15.4 [-38.5, +0.0] (8 games) |

## Supplementary reads (not part of the rule)

Within-pool concordance over every W/L pair of qualified rows (share where the winner has the higher number; 0.5 = no ordering power):

| Version | pairs | framework conf | p_side |
|---|---|---|---|
| 2026.10.31-matchup | 17606 | 0.532 | 0.575 |
| 2026.10.28-absence-fit | 19583 | 0.528 | 0.529 |
| 2026.10.27-opponent-absences | 4002 | 0.514 | 0.545 |
| 2026.10.22-fair-edge | 74793 | 0.543 | 0.516 |
| 2026.10.21-points-by-shot | 30746 | 0.521 | 0.586 |
| 2026.10.16-early-season | 2651 | 0.553 | 0.443 |

Arm A with random tie-breaks inside equal framework confidence (400 draws, mean hit) vs B:

| Version | star A-rand / B | legs A-rand / B | list A-rand / B |
|---|---|---|---|
| 2026.10.31-matchup | 55.5% / 33.3% | 60.5% / 58.3% | 59.8% / 64.8% |
| 2026.10.28-absence-fit | 65.1% / 42.9% | 60.1% / 66.7% | 50.8% / 59.7% |
| 2026.10.27-opponent-absences | 72.4% / 25.0% | 74.1% / 75.0% | 66.1% / 72.5% |
| 2026.10.22-fair-edge | 38.9% / 36.4% | 49.9% / 56.1% | 55.9% / 56.8% |
| 2026.10.21-points-by-shot | 29.1% / 66.7% | 42.9% / 80.0% | 50.4% / 75.9% |
| 2026.10.16-early-season | 49.9% / 25.0% | 73.5% / 61.5% | 49.1% / 43.8% |

Overlap of the two arms' selections (same plays chosen):

- 2026.10.31-matchup: same star 2/6, list 25/60, legs 8/24
- 2026.10.28-absence-fit: same star 2/7, list 41/77, legs 9/30
- 2026.10.27-opponent-absences: same star 2/4, list 19/40, legs 6/16
- 2026.10.22-fair-edge: same star 3/12, list 56/114, legs 14/42
- 2026.10.21-points-by-shot: same star 4/4, list 30/32, legs 11/12
- 2026.10.16-early-season: same star 3/4, list 29/32, legs 11/13

Optional arm C (B order + p_side >= t) and C2 (A order + p_side >= t); t chosen on the PREVIOUS version only (max list hit, >= 30 W/L):

| Version | t (chosen on) | C star / legs / list | C2 star / legs / list |
|---|---|---|---|
| 2026.10.31-matchup | 0.68 (2026.10.28-absence-fit) | 2-4 / 14-8 / 29-16 | 3-3 / 15-6 / 32-15 |
| 2026.10.28-absence-fit | 0.52 (2026.10.27-opponent-absences) | 3-4 / 20-10 / 46-31 | 5-2 / 18-12 / 38-36 |
| 2026.10.27-opponent-absences | 0.78 (2026.10.22-fair-edge) | 1-3 / 4-3 / 5-5 | 2-2 / 5-2 / 5-5 |
| 2026.10.22-fair-edge | none (2026.10.21-points-by-shot) | - | - |
| 2026.10.21-points-by-shot | 0.58 (2026.10.16-early-season) | 2-1 / 8-2 / 19-7 | 2-1 / 8-2 / 18-8 |
| 2026.10.16-early-season | none (no earlier version) | - | - |

Slopes: stored k (in-sample) and leave-one-slate-out k (used for Brier):

- 2026.10.31-matchup: stored 0.2037 (refit 0.2037, n 2711); LOSO 2026-10-31 0.1306, 2026-11-01 0.2373, 2026-11-02 0.3124
- 2026.10.28-absence-fit: stored 0.0429 (refit 0.0429, n 2668); LOSO 2026-10-28 0.1705, 2026-10-29 0.036, 2026-10-30 0.0484, 2026-10-31 0.0375
- 2026.10.27-opponent-absences: stored 0.1989 (refit 0.1989, n 880); LOSO 2026-10-27 0.2133, 2026-10-28 0.2923
- 2026.10.22-fair-edge: stored 0.0905 (refit 0.0905, n 4929); LOSO 2026-10-22 0.0441, 2026-10-23 0.0278, 2026-10-24 0.1844, 2026-10-25 0.1419, 2026-10-26 0.0947, 2026-10-27 0.0909
- 2026.10.21-points-by-shot: stored 0.1876 (refit 0.1876, n 852); LOSO 2026-10-21 0.3513, 2026-10-22 0.1883
- 2026.10.16-early-season: stored 0.2007 (refit 0.2007, n 349); LOSO 2026-10-20 0.3039, 2026-10-21 0.2275

Skipped versions: 2026.10.22-uncapped: 1 rows {'graded': 1}, qualified 0, confidence_framework stored: False; 2026.10.27-role-prior: 10 rows {'graded': 10}, qualified 3, confidence_framework stored: False; 2026.11.03-calibrated: 882 rows {'pending': 882}, qualified 147, confidence_framework stored: False

## Exceptions and caveats

- 2026.11.03-calibrated has 0 graded lines. There was no 11/03 slate; its 882 rows are pending 11/04 lines. Its tag changed only the shown confidence, not the projections, so 10.31-matchup carries the live model's evidence. Its rows do NOT store confidence_framework or edge_sd (nba/pricedlines._row sends only `confidence`, now the calibrated %). Arm A therefore cannot be rebuilt for that version from this endpoint unless those fields are added. Check: the stored % = round(100*calibrated_p(p_side, p_push, k=0.2037)) on 881/881 checkable 11/04 rows.
- Thin samples: the star has 4-12 per version and slips 5-20; legs 12-42 and the list 32-114. No B-A interval excludes zero except the degenerate 2-slate ones. The slate bootstrap has 2-6 slates per version, so a game-cluster bootstrap is shown beside it.
- Arm A's tie-break: edge_sd is not a row field, so p_side stands in for it. 29 of 40 pools tie on the top framework confidence. With random tie-breaks the 10.31 read is unchanged in direction (A-rand star 55.5%, legs 60.5%, list 59.8% vs B 33.3 / 58.3 / 64.8).
- Pool = the stored `qualified` flag, because the edge_sd gate can't be recomputed. 0 qualified rows break the p/conf gates, and 70 non-qualified rows clear them, so edge_sd or the prior-season gate decided those. Each row is the LATEST pre-tip pricing, not the 11:00 board's snapshot, so arm A is a re-ranking, not the posted record. Today's posting rules are applied to every version.
- 10 book-slates straddle two versions. Each version's share is its own pool (never pooled). Dropping those partial pools changes one direction: 10.27's slip legs go from B worse (12-4 vs 13-3) to a tie (7-1 each). 10.31 has no partial pools.
- Slips: NBA rows carry no resolved_at, so the brief's fallback grades them (cashed only when both legs W; void when any leg is PUSH or VOID and none is L). backend/slipview.result() as it runs on NBA rows, where W+PUSH cashes, differs only in 10.21 (75% -> 83%, both arms) and 10.22 B (26% -> 30%).
- Calibration uses a leave-one-slate-out k (same MAP solver; the full refit reproduces every stored k exactly). The stored in-sample k gives the same direction on 10.31. The slopes are small (0.03-0.35), so nearly every selected play sits in the 50-60% bands. Where B differs, its top band is overconfident (10.31 list, 60-64%: n=7, hit 43%).
- p_push is unknown on 269 qualified whole-line OVER rows (p_under is not a row field), so it is set to 0 there. Derived p_push on whole-line UNDERs averages 0.7%. Ranking by p_side/(1-p_push) picks the identical plays in every version.
- Coin flips are reproduced as |projection - line| < KNIFE_EDGE (projection_mean for the two pre-fair-edge versions). prior_season_only and preseason are not row fields: such rows never qualify and are never recorded.
- Raw MAE mixes props. Normalised by each prop's MAE, 10.31 legs are worse under B (0.993 vs 0.966) and the list better (0.955 vs 1.030).
- Mechanism: B's star is nearly always an extreme-p_side UNDER on a low line (10.31: 6 of 6 UNDER, mean p_side 0.89). p_side orders the whole qualified pool a little better than the framework number in 3 of 6 versions (10.31 concordance 0.575 vs 0.532). Its top end, where the star and slip legs come from, is the least reliable part.
- Optional C/C2: the thresholds chosen on the previous version are unstable (0.52-0.78, none for two versions). C2 (framework order plus p_side >= 0.68) did well on 10.31, but that is one out-of-sample read with no support elsewhere. Nothing to ship; at most pre-register it in shadow.
- Skipped versions: 2026.10.22-uncapped (1 row) and 2026.10.27-role-prior (10 rows). The rows match /api/admin/nba_priced exactly (0 mismatches over 60 version x prop cells).
