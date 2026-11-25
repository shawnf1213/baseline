# CS2 model — walk-forward backtest (cs2-2026.11.25-v2)

Generated 2026-11-25T03:18:36+00:00 by `backend/esports/cs2/backtest.py` on a read-only copy of the production store. Evaluated window 2026-09-23 → 2026-11-24; development period to 2026-10-13, the earlier out-of-sample split 2026-10-13 → 2026-11-03, the held-out last three weeks from 2026-11-03.

## Verdict per market (the strict bar, each market on its own)

PASS at a line rule = MAE below the L10 average's, hit rate above the L10 lean's on the rows where the L10 leans, calibration slope of P(lean) in 0.8–1.25 and Brier no worse than the L10 rate — on the full walk-forward window AND the earlier split AND the held-out weeks. A market ships only when it passes at all three line rules.

| market | L10 line (INTERFACE rule) | blend line | season line | strict |
|---|---|---|---|---|
| Kills Map 1 | FAIL (all ✓, split2 ✓, holdout ✗) | **PASS** (all ✓, split2 ✓, holdout ✓) | **PASS** (all ✓, split2 ✓, holdout ✓) | FAIL |
| Headshots Map 1 | **PASS** (all ✓, split2 ✓, holdout ✓) | **PASS** (all ✓, split2 ✓, holdout ✓) | **PASS** (all ✓, split2 ✓, holdout ✓) | **PASS** |
| Kills Maps 1-2 | **PASS** (all ✓, split2 ✓, holdout ✓) | **PASS** (all ✓, split2 ✓, holdout ✓) | FAIL (all ✓, split2 ✗, holdout ✗) | FAIL |
| Headshots Maps 1-2 | **PASS** (all ✓, split2 ✓, holdout ✓) | FAIL (all ✓, split2 ✗, holdout ✓) | FAIL (all ✓, split2 ✗, holdout ✗) | FAIL |

## Decision (2026-11-25)

**Nothing live changes.** v2 is built, tested and **dark**: `model.STRUCTURE` and the service's `CS2_STRUCTURE` stay
`"v1"`, so production keeps pricing with `cs2-2026.11.24-v1` and its `CALIB` (kills_m1 a 0.0561 b 0.7445, hs_m1
a 0.0080 b 0.8878). `service.LIVE_MARKETS` is unchanged (Kills Map 1, Headshots Map 1).

The strict bar, v1 and v2 scored in the same harness on the same rows (v1 re-scored: `report_v1_strict.md`):

| market | v1 (live) | v2 |
|---|---|---|
| Kills Map 1 | **PASS** | FAIL — one cell: held-out L10-line slope **0.798** (bar 0.8); blend and season lines pass |
| Headshots Map 1 | **PASS** | **PASS** |
| Kills Maps 1-2 | FAIL at every line rule | FAIL at the season line only (split2 0.65, holdout 1.48); L10 and blend pass |
| Headshots Maps 1-2 | FAIL at every line rule | FAIL at blend (split2 0.76) and season (split2 0.67, holdout 1.26); L10 passes |

- **Maps 1-2 stay held.** The structural fix worked where it was aimed: the raw (pre-map) calibration slope of Kills
  Maps 1-2 rose from 0.59 to 0.93 over the full window (Headshots 0.64 → 0.83), and both maps-1-2 markets now pass at
  the INTERFACE (L10) line. They still miss at the season line in the two late periods.
- **v2 does not replace v1 on the live markets.** Under the strict bar a new model must pass every cell, and v2's
  Kills Map 1 misses one cell that v1 passes. v2 is better than v1 on MAE, Brier and log-loss in all 36
  market × line-rule × period cells. It is better on hit rate in 31 of 36: it is 0.6–1.4 points worse in five
  held-out cells (Kills Map 1 at the season line, Headshots Map 1 at all three rules, Headshots Maps 1-2 at the
  season line).
- **v2 fixes a bias in v1.** v1's mean projection runs **+6.8%** over actual on Kills Map 1 (15.17 vs 14.21) and
  **+5.4%** on Kills Maps 1-2 (30.30 vs 28.73). v1 leans OVER on 53–59% of rows while UNDER wins 53–54% at the same
  lines. v2's mean is +0.1% / −1.0% off, and it leans OVER on 33–38% of rows. The cause is v1's one round chance per
  matchup: on the development maps it gives 23.0 rounds a map against 21.6 observed.

## What the lead must decide

1. **Keep v1 live (the default, nothing to do), or put v2 to the operator.**
   - The miss is 0.002 on one cell.
   - A block bootstrap by match (below) gives that cell a 5–95% range of 0.59–1.03, against 0.64–1.21 for v1's
     0.906 on the same cell. The two models' slopes there are not distinguishable.
   - The strict bar is the operator's rule, so v2 needs his word.
   - Switching: set `CS2_STRUCTURE=v2` (the service picks it up at boot; `model_version` becomes
     `cs2-2026.11.25-v2` and confidence goes through `model.CALIB_V2`). Also give the frontend labels for the new
     drivers: `service.display_drivers_v2` provides them and becomes `display_drivers` under v2.
2. **Build v2's real-line record in shadow now.** `model.run_shadow_v2()` logs every book line priced by v2 under its
   own version in `cs2_shadow`, and the existing grading reads it. It is not scheduled; it would sit beside
   `model.run_shadow()` in `esports/jobs.py`. That is the fastest way to a real-line answer that does not depend
   on the proxy lines' noise.
3. **The single-period slope check is very noisy at this size** (next section). A held-out period here is 218–235
   matches. A well-calibrated model fails some of the nine cells by chance, and v1's passes are knife-edge too:
   Headshots Map 1's season-line split2 slope is 0.8005, Kills Maps 1-2's L10 holdout 1.2484.

## How noisy the slope cells are (block bootstrap by match, 400 resamples, the calibrated slope)

| cell | slope | 5–95% | resamples inside 0.8–1.25 |
|---|---|---|---|
| v2 Kills Map 1, L10, holdout | 0.798 | 0.59–1.03 | 49% |
| v1 Kills Map 1, L10, holdout | 0.906 | 0.64–1.21 | 66% |
| v2 Kills Map 1, L10, split2 | 1.020 | 0.78–1.24 | 89% |
| v2 Headshots Map 1, L10, holdout | 1.085 | 0.86–1.32 | 86% |
| v2 Kills Maps 1-2, L10, split2 / holdout | 0.909 / 1.034 | 0.65–1.16 / 0.71–1.41 | 76% / 70% |
| v2 Kills Maps 1-2, season, split2 / holdout | 0.648 / 1.483 | 0.38–0.93 / 1.07–1.95 | 18% / 20% |
| v2 Headshots Maps 1-2, blend, split2 | 0.761 | 0.54–1.01 | 40% |
| v2 Headshots Maps 1-2, season, holdout | 1.259 | 0.82–1.73 | 45% |

The season-line maps-1-2 misses are real, not noise:
- **One week drives them.** In the week of 10-19, at the season line, Kills Maps 1-2 had a weekly raw slope of 0.33
  (n 1,302 rows).
- **What happened that week.** Overtimes ran 14.5% against the model's 10.3%, rounds 21.76 a map against 21.43, and
  kills 2.5% over the model's mean.
- **How it carried into the holdout.** The 28-day map then absorbed that week and shrank the next three weeks too
  far (b 0.72–0.82 against weekly raw slopes of 1.1–1.25). That gave the holdout its 1.48.

Weekly overtime shares swing between 6.8% and 14.6% around a modelled 10.3% (the closeness draw slightly
under-predicts overtime, as Valorant's does: 10.3% against 11.4% on the evaluated weeks).

## What changed in the model (v2, `backend/esports/cs2/`)

The Valorant / Dota 2 structure, catered to CS2. Every choice below was made on development-period evidence only
(maps before 2026-10-13). The numbers are from that period.

- **Kills per WON and per LOST round** (`stats.round_refs`, `model.round_rates`).
  - The form: kills on a map = A × team rounds + B × opponent rounds.
  - The fit: per role, a player wins 1.41× his KPR per won round and 0.57× per lost round. The ratio is normalised
    by his own won-round share, so that at the round mix his KPR was earned at it returns his KPR.
  - Why: actual / expected kills is 0.99–1.02 in every scoreline bucket (close, middling, stomp, overtime; won or
    lost). v1's map-level won / lost KPR was 0.86–1.14 in the same buckets: it over-paid rounds in a long win and
    under-paid a stomp.
- **The map-win chance is tau-scaled** (`stats.fit_tau`). The map Elo is over-confident: the logistic slope of
  results on its logit is 0.56, and next-map log-loss goes from 0.6901 to 0.6859. Elo K was re-checked and v1's
  24/40 was kept: K 16–48 moved log-loss by 0.002.
- **A series strength draw** (`stats.fit_sweep_sigma`, sd ≈ 1.0, refitted walk-forward). Best-of-threes end 2-0
  59.1% of the time, against 50.5% from independent maps at the tau-scaled chance. Both maps share the draw.
- **A per-map closeness draw** (`stats.fit_sigma_map`, by the scorelines' likelihood). Log-likelihood per map goes
  from −3.3586 to −3.2995 at sd 1.75, the same value Valorant found. Development maps (2,537 standard
  scorelines), observed vs model:

  | | stomps (won by 8+) | overtimes | rounds a map |
  |---|---|---|---|
  | observed | 24.2% | 11.1% | 21.53 |
  | v2: tau, series draw, closeness draw (sd 1.75) | 24.2% | 10.2% | 21.42 |
  | tau and series draw, no closeness draw | 13.5% | 14.0% | 22.56 |
  | v1: one round chance at the raw Elo chance | 10.2% | 15.8% | 23.01 |
- **A shared form frailty and the NB dispersion**, by method of moments on walk-forward residuals given the real
  scorelines (`stats.fit_dispersion`, the Valorant function).
  - The frailty came out small, s2 0.003–0.005: given the real scorelines, a player's two maps barely co-move.
  - The maps-1-2 width therefore comes mostly from the series and closeness draws.
  - At the last refit: d 1.11, s2 0.0029 (18,626 within-series pairs), residual bias 0.998.
- **No per-round opponent penalty** (`model.OPP_GAMMA_V2 = 0`; v1 used 0.30). See below.
- **Unchanged from v1:** the player's KPR, form, per-map KPR and map pools, HS% thinning, the fair line (the median)
  and the 28-day calibration rule.

## Development, disclosed

- **The order of work.** The structure (round-level rates, tau, both draws, the frailty) was chosen from three
  development-period diagnostics before any v2 backtest ran: scoreline buckets, Elo calibration and sweep rates.
  The variants below were then run on the development period only (2026-09-23 → 10-13; 3,215 / 2,758 rows). Every
  variant except "γ 0" keeps v1's opponent factor γ = 0.30.
- **The variants** (L10 line; MAE / hit on the same rows / raw slope of P(lean) / calibrated log-loss):

  | variant | Kills Map 1 | Kills Maps 1-2 | Headshots Maps 1-2 | log-loss, 4 markets |
  |---|---|---|---|---|
  | v1 | 4.104 / 59.5% / 0.96 / 0.6632 | 6.215 / 56.7% / 0.57 / 0.6804 | 4.003 / 57.2% / 0.41 / 0.6849 | 2.6909 |
  | v2 structure, γ 0.30 | 4.045 / 61.0% / 1.00 / 0.6539 | 6.076 / 59.2% / 0.60 / 0.6660 | 3.891 / 59.4% / 0.63 / 0.6706 | 2.6416 |
  | **v2 structure, γ 0 (chosen)** | 4.053 / 60.5% / 1.07 / 0.6566 | 6.046 / 58.6% / **0.99** / 0.6654 | 3.873 / 59.0% / **0.89** / 0.6700 | 2.6436 |
  | γ 0.30, no closeness draw | 4.079 / 59.8% / 0.95 / 0.6588 | 6.117 / 57.3% / 0.77 / 0.6725 | 3.954 / 58.3% / 0.58 / 0.6796 | 2.6687 |
  | γ 0.30, no frailty | 4.045 / 60.9% / 1.01 / 0.6539 | 6.074 / 58.9% / 0.64 / 0.6660 | 3.891 / 59.3% / 0.63 / 0.6707 | 2.6416 |
  | γ 0.30, no tau | 4.051 / 60.8% / 0.98 / 0.6543 | 6.105 / 59.0% / 0.56 / 0.6665 | 3.905 / 59.0% / 0.59 / 0.6710 | 2.6436 |
  | γ 0.30, no series draw | 4.044 / 61.2% / 0.97 / 0.6539 | 6.073 / 59.0% / 0.64 / 0.6660 | 3.892 / 59.3% / 0.63 / 0.6707 | 2.6418 |
- **Why γ 0.** With the round-level form, v1's per-round opponent penalty counted the opponent twice: the scoreline
  already gives an underdog fewer won rounds (Valorant's finding).
  - At γ 0.30 the maps-1-2 sums stayed over-confident, with a raw slope of 0.60 / 0.58 / 0.68 at the
    L10 / blend / season lines. At γ 0 it is 0.99 / 0.98 / 1.04.
  - The mean given the real scorelines moved from 1.0% low to 0.2% low.
  - γ 0 costs Kills Map 1 a little: log-loss 0.6539 → 0.6566. The summed log-loss is within 0.002 either way.
  - It was chosen because it fixes the problem this release targets, maps-1-2 calibration. γ 0.15 was not tried.
- **Two kept terms that do not move the development figures:**
  - The frailty: its fitted variance is tiny. It is kept, small as fitted, because the brief asked for it.
  - The series draw: without it the closeness sd absorbs the variance (2.25) and the maps-1-2 raw slope drops
    to 0.64. It is kept, as the sweep rate asks.
- **What was already seen.** v1's split2 and holdout results were known from the v1 report. No v2 choice read them.
  Each v2 late-period figure in this report comes from one final run.
- **After the final run nothing in the model changed.** Three things were added: the constants written into
  `model.FIT` / `model.CALIB_V2`, the dark switch, and the shadow and display helpers.
- **The harness changed for both versions** (v1 re-scored under the same rules):
  - the league refs come from rows before the ISO week's Monday;
  - every timestamp is normalised;
  - hit rate is compared on the same rows as the L10 lean;
  - calibration is the weekly walk-forward 28-day rule. v1's form (one fit on the 28 days before each split) is
    reported beside it.
  - Check: re-scored here, v1 reproduces its production `CALIB` exactly (kills_m1 a 0.0561 b 0.7445, hs_m1 0.0080 /
    0.8878, fitted on 10-27 → 11-24) and its window (8,939 rows against 8,930).

## What flatters these numbers

- **Proxy lines.** No real book line decides anything here.
  - The graded 11/23 shadow rows, re-priced walk-forward: v2 65/108 (60.2%), v1 65/108, the 11/23 skeleton 68/108,
    the L10 lean 62/89 (69.7%).
  - That is one day of matches with correlated outcomes. It informs, it does not decide.
- **Rows are not independent.** Ten players share each match and two maps each series. A held-out period is ~220
  matches, and a week's shock (an overtime-heavy event) moves every row together.
- **A short store.** The store began 2026-08-26, so September's histories are thin. The development period is three
  weeks, and the first refits rest on few residuals.
- **The population** is every player with 10+ prior maps in a tier s/a/b match, not only the players books post.

## Reproduce

`cd backend && py -3 -m esports.cs2.backtest --db esports/cs2/_data/cs2_prod2.sqlite --out ../analysis/cs2_backtest`.
The store is a read-only copy of production's, taken 11/24. Add `--v1 --tag v1_strict` for v1 in the same harness,
and `--end 2026-10-13 --tag X --opts '{...}'` for a development-period variant. The tables below regenerate; this
narrative is the run's `--notes`.

## Full walk-forward window

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER / OVER (model's OVER share) | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Map 1 | L10 line | 8,939 | **4.180** / 4.410 / 4.354 | 60.6% vs 53.2% | 53.4% / 46.6% (36.6% OVER) | 0.97 (1.02) | 0.2328 vs 0.2542 | PASS |
| Kills Map 1 | blend line | 8,939 | **4.180** / 4.410 / 4.354 | 59.2% vs 51.7% | 53.6% / 46.4% (34.9% OVER) | 1.04 (1.02) | 0.2352 vs 0.2573 | PASS |
| Kills Map 1 | season line | 8,939 | **4.180** / 4.410 / 4.354 | 58.5% vs 51.9% | 53.5% / 46.5% (33.6% OVER) | 1.00 (1.00) | 0.2372 vs 0.2591 | PASS |
| Headshots Map 1 | L10 line | 8,939 | **2.602** / 2.739 / 2.706 | 60.8% vs 53.7% | 54.4% / 45.6% (38.0% OVER) | 0.99 (0.99) | 0.2316 vs 0.2543 | PASS |
| Headshots Map 1 | blend line | 8,939 | **2.602** / 2.739 / 2.706 | 59.5% vs 52.3% | 54.3% / 45.7% (36.9% OVER) | 0.99 (0.98) | 0.2349 vs 0.2579 | PASS |
| Headshots Map 1 | season line | 8,939 | **2.602** / 2.739 / 2.706 | 59.2% vs 53.3% | 55.0% / 45.0% (34.4% OVER) | 0.98 (0.95) | 0.2359 vs 0.2583 | PASS |
| Kills Maps 1-2 | L10 line | 8,166 | **6.167** / 6.424 / 6.351 | 58.6% vs 52.1% | 53.5% / 46.5% (32.5% OVER) | 0.94 (1.02) | 0.2367 vs 0.2552 | PASS |
| Kills Maps 1-2 | blend line | 8,166 | **6.167** / 6.424 / 6.351 | 57.5% vs 50.5% | 53.2% / 46.8% (30.7% OVER) | 0.90 (1.00) | 0.2401 vs 0.2583 | PASS |
| Kills Maps 1-2 | season line | 8,166 | **6.167** / 6.424 / 6.351 | 57.5% vs 51.4% | 53.3% / 46.7% (30.1% OVER) | 0.92 (1.00) | 0.2404 vs 0.2593 | PASS |
| Headshots Maps 1-2 | L10 line | 8,166 | **3.848** / 3.990 / 3.949 | 58.9% vs 52.5% | 54.3% / 45.7% (35.0% OVER) | 0.92 (0.97) | 0.2380 vs 0.2554 | PASS |
| Headshots Maps 1-2 | blend line | 8,166 | **3.848** / 3.990 / 3.949 | 57.4% vs 51.4% | 54.2% / 45.8% (33.4% OVER) | 0.87 (0.93) | 0.2411 vs 0.2578 | PASS |
| Headshots Maps 1-2 | season line | 8,166 | **3.848** / 3.990 / 3.949 | 57.0% vs 52.9% | 54.4% / 45.6% (31.0% OVER) | 0.83 (0.89) | 0.2422 vs 0.2581 | PASS |

## Held-out last three weeks

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER / OVER (model's OVER share) | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Map 1 | L10 line | 2,167 | **4.178** / 4.435 / 4.334 | 60.3% vs 53.1% | 52.0% / 48.0% (39.5% OVER) | 0.80 (0.95) | 0.2333 vs 0.2537 | FAIL (slope) |
| Kills Map 1 | blend line | 2,167 | **4.178** / 4.435 / 4.334 | 57.1% vs 50.8% | 52.2% / 47.8% (36.5% OVER) | 0.94 (0.97) | 0.2371 vs 0.2589 | PASS |
| Kills Map 1 | season line | 2,167 | **4.178** / 4.435 / 4.334 | 56.3% vs 51.6% | 51.6% / 48.4% (34.2% OVER) | 1.05 (1.01) | 0.2398 vs 0.2615 | PASS |
| Headshots Map 1 | L10 line | 2,167 | **2.595** / 2.705 / 2.656 | 59.1% vs 54.3% | 51.8% / 48.2% (41.5% OVER) | 1.08 (0.94) | 0.2339 vs 0.2532 | PASS |
| Headshots Map 1 | blend line | 2,167 | **2.595** / 2.705 / 2.656 | 56.9% vs 52.0% | 51.7% / 48.3% (39.1% OVER) | 1.01 (0.89) | 0.2403 vs 0.2590 | PASS |
| Headshots Map 1 | season line | 2,167 | **2.595** / 2.705 / 2.656 | 55.9% vs 52.5% | 52.3% / 47.7% (35.8% OVER) | 1.01 (0.82) | 0.2433 vs 0.2621 | PASS |
| Kills Maps 1-2 | L10 line | 2,004 | **6.207** / 6.511 / 6.401 | 59.4% vs 51.2% | 52.1% / 47.9% (33.3% OVER) | 1.03 (1.19) | 0.2340 vs 0.2566 | PASS |
| Kills Maps 1-2 | blend line | 2,004 | **6.207** / 6.511 / 6.401 | 57.5% vs 48.6% | 51.8% / 48.2% (31.6% OVER) | 1.01 (1.22) | 0.2396 vs 0.2619 | PASS |
| Kills Maps 1-2 | season line | 2,004 | **6.207** / 6.511 / 6.401 | 56.8% vs 50.3% | 51.9% / 48.0% (29.6% OVER) | 1.48 (1.23) | 0.2404 vs 0.2627 | FAIL (slope) |
| Headshots Maps 1-2 | L10 line | 2,004 | **3.799** / 3.948 / 3.892 | 59.0% vs 54.6% | 51.8% / 48.2% (35.9% OVER) | 0.93 (1.09) | 0.2364 vs 0.2524 | PASS |
| Headshots Maps 1-2 | blend line | 2,004 | **3.799** / 3.948 / 3.892 | 56.8% vs 52.5% | 51.9% / 48.1% (33.5% OVER) | 1.05 (1.13) | 0.2416 vs 0.2565 | PASS |
| Headshots Maps 1-2 | season line | 2,004 | **3.799** / 3.948 / 3.892 | 56.1% vs 55.1% | 51.2% / 48.8% (29.8% OVER) | 1.26 (1.28) | 0.2424 vs 0.2559 | FAIL (slope) |

## Earlier out-of-sample split

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER / OVER (model's OVER share) | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Map 1 | L10 line | 3,557 | **4.295** / 4.501 / 4.454 | 61.0% vs 53.6% | 53.0% / 47.0% (35.8% OVER) | 1.02 (1.08) | 0.2329 vs 0.2542 | PASS |
| Kills Map 1 | blend line | 3,557 | **4.295** / 4.501 / 4.454 | 59.8% vs 52.2% | 53.8% / 46.2% (33.7% OVER) | 1.11 (1.09) | 0.2351 vs 0.2577 | PASS |
| Kills Map 1 | season line | 3,557 | **4.295** / 4.501 / 4.454 | 58.8% vs 52.6% | 54.1% / 45.9% (32.4% OVER) | 0.99 (1.07) | 0.2371 vs 0.2587 | PASS |
| Headshots Map 1 | L10 line | 3,557 | **2.652** / 2.790 / 2.751 | 61.5% vs 54.4% | 54.4% / 45.6% (36.9% OVER) | 0.89 (0.98) | 0.2316 vs 0.2526 | PASS |
| Headshots Map 1 | blend line | 3,557 | **2.652** / 2.790 / 2.751 | 60.3% vs 53.0% | 54.6% / 45.4% (35.7% OVER) | 0.92 (0.97) | 0.2345 vs 0.2565 | PASS |
| Headshots Map 1 | season line | 3,557 | **2.652** / 2.790 / 2.751 | 60.2% vs 54.7% | 55.8% / 44.2% (33.1% OVER) | 0.86 (0.92) | 0.2351 vs 0.2553 | PASS |
| Kills Maps 1-2 | L10 line | 3,404 | **6.241** / 6.488 / 6.420 | 58.1% vs 52.7% | 52.9% / 47.1% (34.3% OVER) | 0.91 (1.03) | 0.2386 vs 0.2541 | PASS |
| Kills Maps 1-2 | blend line | 3,404 | **6.241** / 6.488 / 6.420 | 56.3% vs 51.6% | 52.7% / 47.3% (31.2% OVER) | 0.84 (1.00) | 0.2416 vs 0.2569 | PASS |
| Kills Maps 1-2 | season line | 3,404 | **6.241** / 6.488 / 6.420 | 56.9% vs 52.4% | 52.7% / 47.3% (30.2% OVER) | 0.65 (0.96) | 0.2422 vs 0.2584 | FAIL (slope) |
| Headshots Maps 1-2 | L10 line | 3,404 | **3.857** / 3.986 / 3.951 | 58.6% vs 52.5% | 53.8% / 46.2% (35.3% OVER) | 0.98 (1.07) | 0.2382 vs 0.2550 | PASS |
| Headshots Maps 1-2 | blend line | 3,404 | **3.857** / 3.986 / 3.951 | 57.6% vs 51.8% | 53.6% / 46.4% (33.2% OVER) | 0.76 (0.98) | 0.2419 vs 0.2571 | FAIL (slope) |
| Headshots Maps 1-2 | season line | 3,404 | **3.857** / 3.986 / 3.951 | 57.5% vs 53.3% | 54.1% / 45.9% (30.2% OVER) | 0.67 (0.88) | 0.2432 vs 0.2573 | FAIL (slope) |

## Development period

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER / OVER (model's OVER share) | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Map 1 | L10 line | 3,215 | **4.053** / 4.293 / 4.258 | 60.5% vs 52.8% | 54.7% / 45.3% (35.5% OVER) | 1.05 (1.00) | 0.2324 vs 0.2544 | PASS |
| Kills Map 1 | blend line | 3,215 | **4.053** / 4.293 / 4.258 | 60.0% vs 51.7% | 54.4% / 45.6% (35.2% OVER) | 1.05 (0.98) | 0.2341 vs 0.2558 | PASS |
| Kills Map 1 | season line | 3,215 | **4.053** / 4.293 / 4.258 | 59.8% vs 51.5% | 54.3% / 45.7% (34.5% OVER) | 1.00 (0.94) | 0.2354 vs 0.2578 | PASS |
| Headshots Map 1 | L10 line | 3,215 | **2.553** / 2.706 / 2.689 | 61.1% vs 52.6% | 56.1% / 43.9% (36.8% OVER) | 1.04 (1.02) | 0.2300 vs 0.2569 | PASS |
| Headshots Map 1 | blend line | 3,215 | **2.553** / 2.706 / 2.689 | 60.3% vs 51.8% | 55.7% / 44.3% (36.8% OVER) | 1.04 (1.02) | 0.2316 vs 0.2587 | PASS |
| Headshots Map 1 | season line | 3,215 | **2.553** / 2.706 / 2.689 | 60.5% vs 52.3% | 56.0% / 44.0% (34.9% OVER) | 1.07 (1.03) | 0.2319 vs 0.2592 | PASS |
| Kills Maps 1-2 | L10 line | 2,758 | **6.046** / 6.282 / 6.229 | 58.6% vs 52.1% | 55.3% / 44.7% (29.6% OVER) | 0.95 (0.90) | 0.2364 vs 0.2555 | PASS |
| Kills Maps 1-2 | blend line | 2,758 | **6.046** / 6.282 / 6.229 | 59.0% vs 50.7% | 55.0% / 45.0% (29.3% OVER) | 0.99 (0.89) | 0.2386 vs 0.2575 | PASS |
| Kills Maps 1-2 | season line | 2,758 | **6.046** / 6.282 / 6.229 | 58.6% vs 50.9% | 54.9% / 45.1% (30.2% OVER) | 1.00 (0.92) | 0.2383 vs 0.2579 | PASS |
| Headshots Maps 1-2 | L10 line | 2,758 | **3.873** / 4.024 / 3.988 | 59.0% vs 51.2% | 56.9% / 43.1% (33.8% OVER) | 0.87 (0.79) | 0.2387 vs 0.2581 | PASS |
| Headshots Maps 1-2 | blend line | 2,758 | **3.873** / 4.024 / 3.988 | 57.6% vs 50.2% | 56.6% / 43.4% (33.4% OVER) | 0.92 (0.80) | 0.2398 vs 0.2598 | PASS |
| Headshots Maps 1-2 | season line | 2,758 | **3.873** / 4.024 / 3.988 | 57.1% vs 50.7% | 57.1% / 42.9% (32.8% OVER) | 0.86 (0.75) | 0.2409 vs 0.2606 | PASS |

MAE in bold is the model's (the published projection, the median); hit rates are the model's lean and the L10 lean on the same rows (the rows where the L10 leans; L10 ties are no lean); 'always UNDER / OVER' is the naive side at the same lines. Probabilities are the walk-forward calibrated ones (each week mapped by a fit on the 28 days before it, the production rule).

## Calibration

Raw slope of P(lean) (before any map) and the calibrated slope under v1's form (each split mapped by one fit on the 28 days before it began):

| market | line rule | raw: dev / split2 / holdout | v1-form calibrated: split2 / holdout |
|---|---|---|---|
| Kills Map 1 | L10 line | 1.07 / 1.08 / 0.85 | 1.01 / 0.77 |
| Kills Map 1 | blend line | 1.04 / 1.19 / 1.13 | 1.14 / 0.95 |
| Kills Map 1 | season line | 1.04 / 1.07 / 1.14 | 1.03 / 1.06 |
| Headshots Map 1 | L10 line | 1.17 / 0.99 / 1.14 | 0.84 / 1.17 |
| Headshots Map 1 | blend line | 1.21 / 1.08 / 1.11 | 0.89 / 1.05 |
| Headshots Map 1 | season line | 1.23 / 1.02 / 1.08 | 0.83 / 1.04 |
| Kills Maps 1-2 | L10 line | 0.99 / 0.86 / 0.97 | 0.88 / 1.07 |
| Kills Maps 1-2 | blend line | 0.98 / 0.83 / 0.91 | 0.84 / 1.01 |
| Kills Maps 1-2 | season line | 1.04 / 0.64 / 1.18 | 0.61 / 1.53 |
| Headshots Maps 1-2 | L10 line | 0.89 / 0.83 / 0.77 | 0.94 / 0.99 |
| Headshots Maps 1-2 | blend line | 1.00 / 0.70 / 0.78 | 0.70 / 1.11 |
| Headshots Maps 1-2 | season line | 1.07 / 0.66 / 0.92 | 0.61 / 1.33 |

- Kills Map 1, held out, L10 lines (bin: n / stated / hit): 45-50: 16 / 49.5 / 37.5; 50-55: 544 / 52.9 / 54.0; 55-60: 554 / 57.4 / 59.7; 60-65: 438 / 62.3 / 61.4; 65-70: 296 / 67.4 / 67.9; 70-75: 192 / 72.2 / 65.1; 75-80: 66 / 77.2 / 72.7; 80-85: 30 / 82.4 / 83.3; 85-90: 21 / 87.5 / 85.7; 90-95: 9 / 91.7 / 100.0; 95-100: 1 / 97.5 / 100.0
- Headshots Map 1, held out, L10 lines (bin: n / stated / hit): 45-50: 16 / 49.1 / 56.2; 50-55: 468 / 52.8 / 49.6; 55-60: 604 / 57.5 / 54.1; 60-65: 466 / 62.3 / 61.8; 65-70: 300 / 67.3 / 72.0; 70-75: 181 / 72.4 / 64.1; 75-80: 83 / 77.2 / 71.1; 80-85: 30 / 81.6 / 90.0; 85-90: 15 / 86.9 / 100.0; 90-95: 4 / 92.3 / 100.0
- Kills Maps 1-2, held out, L10 lines (bin: n / stated / hit): 45-50: 23 / 49.7 / 52.2; 50-55: 630 / 52.6 / 52.1; 55-60: 552 / 57.2 / 58.5; 60-65: 386 / 62.3 / 66.6; 65-70: 235 / 67.5 / 67.7; 70-75: 118 / 71.8 / 73.7; 75-80: 41 / 77.0 / 75.6; 80-85: 14 / 82.3 / 78.6; 85-90: 4 / 86.2 / 50.0; 90-95: 1 / 90.2 / 100.0
- Headshots Maps 1-2, held out, L10 lines (bin: n / stated / hit): 50-55: 552 / 53.2 / 56.5; 55-60: 626 / 57.3 / 56.7; 60-65: 447 / 62.4 / 62.2; 65-70: 240 / 67.2 / 63.3; 70-75: 88 / 72.1 / 77.3; 75-80: 40 / 77.0 / 75.0; 80-85: 9 / 82.1 / 100.0; 85-90: 1 / 85.3 / 100.0; 90-95: 1 / 91.3 / 100.0

Production map candidates (`model.CALIB_V2`), fitted on the last 28 days of rows at each line rule:

- L10 line: Kills Map 1 a=0.0882, b=0.9278 (n 3251), Headshots Map 1 a=-0.0508, b=1.1736 (n 3251), Kills Maps 1-2 a=0.0212, b=0.999 (n 3229), Headshots Maps 1-2 a=0.0565, b=0.8636 (n 3229)
- blend line: Kills Map 1 a=-0.0385, b=1.2079 (n 3251), Headshots Map 1 a=-0.0508, b=1.178 (n 3251), Kills Maps 1-2 a=0.059, b=0.879 (n 3229), Headshots Maps 1-2 a=0.0687, b=0.8176 (n 3229)
- season line: Kills Map 1 a=-0.0264, b=1.1518 (n 3251), Headshots Map 1 a=-0.0533, b=1.1443 (n 3251), Kills Maps 1-2 a=0.0049, b=1.0102 (n 3229), Headshots Maps 1-2 a=-0.0035, b=0.9466 (n 3229)

## The fitted constants at the last refit

- Refit 2026-11-18T00:00:00Z: Elo temperature tau = 0.7376, series-strength sd = 0.9323, map-closeness sd = 1.75, NB dispersion d = 1.1145, shared frailty variance s2 = 0.00287 (residual bias 0.9981, pairs 18626).
- League refs at the last week: `{"kpr": 0.6627904061956504, "win_ratio": 1.1094162600825903, "loss_ratio": 0.8902569953654835, "hs_pct": 0.5171399652770273, "dispersion": 1.270156828484458, "by_role": {"rifler": {"rows": 25902, "kpr": 0.6565128438281428, "win_ratio": 1.10560365389618, "loss_ratio": 0.8920203221926276}, "support": {"rows": 2682, "kpr": 0.5971720454270454, "win_ratio": 1.110254974046805, "loss_ratio": 0.8855144609013301}, "entry": {"rows": 8925, "kpr": 0.6930987961809879, "win_ratio": 1.115236850838371, "loss_ratio": 0.8852643345955332}, "star": {"rows": 847, "kpr": 0.789291217257319, "win_ratio": 1.0920822662211078, "loss_ratio": 0.8991702369647127}}, "round": {"_all": {"a": 1.40776, "b": 0.58742, "rows": 38206}, "rifler": {"a": 1.39496, "b": 0.59985, "rows": 25823}, "support": {"a": 1.40854, "b": 0.58406, "rows": 2673}, "entry": {"a": 1.44789, "b": 0.55056, "rows": 8834}, "star": {"a": 1.37163, "b": 0.`.
- Elo next-map log-loss (both teams 5+ maps): dev 0.68319 (n 853); split2 0.67463 (n 942); holdout 0.66938 (n 603).
- Scorelines, development period (observed vs model): `{"n": 1040, "observed": {"ot_share": 0.099, "mean_rounds": 21.368, "stomp_share": 0.2404}, "model": {"ot": 0.1026, "rounds": 21.4353, "stomp": 0.2397}, "model_no_closeness_draw": {"ot": 0.1407, "rounds": 22.5824, "stomp": 0.1335}}`.
- Real lines (graded 11/23 shadow rows, re-priced): `{"n": 108, "model_hit": 65, "skeleton_hit": 68, "l10_n": 89, "l10_hit": 62, "by_market": {"kills_m1": {"n": 40, "model_hit": 29, "skeleton_hit": 27, "l10_n": 37, "l10_hit": 30}, "hs_m1": {"n": 39, "model_hit": 22, "skeleton_hit": 21, "l10_n": 29, "l10_hit": 14}, "kills_m12": {"n": 17, "model_hit": 10, "skeleton_hit": 13, "l10_n": 14, "l10_hit": 11}, "hs_m12": {"n": 12, "model_hit": 4, "skeleton_hit": 7, "l10_n": 9, "l10_hit": 7}}}`.
- Options: `{"structure": "v2", "use_tau": true, "use_sigma_series": true, "use_sigma_map": true, "use_frailty": true, "gamma": 0.0, "form_weight": 0.25, "use_maps": true, "disp_mult": 1.0}`.
