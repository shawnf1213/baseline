# CS2 model — walk-forward backtest (cs2-2026.11.24-v1)

Generated 2026-11-25T03:18:19+00:00 by `backend/esports/cs2/backtest.py` on a read-only copy of the production store. Evaluated window 2026-09-23 → 2026-11-24; development period to 2026-10-13, the earlier out-of-sample split 2026-10-13 → 2026-11-03, the held-out last three weeks from 2026-11-03.

## Verdict per market (the strict bar, each market on its own)

PASS at a line rule = MAE below the L10 average's, hit rate above the L10 lean's on the rows where the L10 leans, calibration slope of P(lean) in 0.8–1.25 and Brier no worse than the L10 rate — on the full walk-forward window AND the earlier split AND the held-out weeks. A market ships only when it passes at all three line rules.

| market | L10 line (INTERFACE rule) | blend line | season line | strict |
|---|---|---|---|---|
| Kills Map 1 | **PASS** (all ✓, split2 ✓, holdout ✓) | **PASS** (all ✓, split2 ✓, holdout ✓) | **PASS** (all ✓, split2 ✓, holdout ✓) | **PASS** |
| Headshots Map 1 | **PASS** (all ✓, split2 ✓, holdout ✓) | **PASS** (all ✓, split2 ✓, holdout ✓) | **PASS** (all ✓, split2 ✓, holdout ✓) | **PASS** |
| Kills Maps 1-2 | FAIL (all ✗, split2 ✓, holdout ✓) | FAIL (all ✗, split2 ✓, holdout ✗) | FAIL (all ✗, split2 ✓, holdout ✓) | FAIL |
| Headshots Maps 1-2 | FAIL (all ✓, split2 ✗, holdout ✗) | FAIL (all ✓, split2 ✓, holdout ✗) | FAIL (all ✗, split2 ✓, holdout ✗) | FAIL |

**This is `cs2-2026.11.24-v1` (live, unchanged) re-scored in the v2 harness under the strict bar**, so that the
two versions compare on the same rows, periods and calibration rule. `report.md` is v2's report; `report_v1.md`
is v1's original release report (FREEZE_LOG 108).

- Re-scored here, v1 reproduces its production `CALIB` exactly. Fitted on 10-27 → 11-24 at the L10 line:
  - kills_m1 a 0.0561, b 0.7445;
  - hs_m1 a 0.0080, b 0.8878.
- It also reproduces its evaluated window: 8,939 Kills Map 1 rows against the original report's 8,930.
- **Verdict:** Kills Map 1 and Headshots Map 1 pass the strict bar, and Kills / Headshots Maps 1-2 fail at every
  line rule.
- **Two of v1's passes are knife-edge:**
  - Headshots Map 1's season-line split2 slope is 0.8005;
  - Kills Maps 1-2's L10 holdout slope is 1.2484 (that market fails elsewhere anyway).

## Full walk-forward window

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER / OVER (model's OVER share) | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Map 1 | L10 line | 8,939 | **4.243** / 4.410 / 4.354 | 59.8% vs 53.2% | 53.4% / 46.6% (54.6% OVER) | 0.84 (0.98) | 0.2366 vs 0.2542 | PASS |
| Kills Map 1 | blend line | 8,939 | **4.243** / 4.410 / 4.354 | 58.0% vs 51.7% | 53.6% / 46.4% (54.9% OVER) | 0.91 (0.98) | 0.2391 vs 0.2573 | PASS |
| Kills Map 1 | season line | 8,939 | **4.243** / 4.410 / 4.354 | 57.6% vs 51.9% | 53.5% / 46.5% (54.7% OVER) | 0.84 (0.94) | 0.2404 vs 0.2591 | PASS |
| Headshots Map 1 | L10 line | 8,939 | **2.645** / 2.739 / 2.706 | 59.6% vs 53.7% | 54.4% / 45.6% (52.9% OVER) | 0.94 (1.01) | 0.2360 vs 0.2543 | PASS |
| Headshots Map 1 | blend line | 8,939 | **2.645** / 2.739 / 2.706 | 58.5% vs 52.3% | 54.3% / 45.7% (53.6% OVER) | 0.91 (0.98) | 0.2394 vs 0.2579 | PASS |
| Headshots Map 1 | season line | 8,939 | **2.645** / 2.739 / 2.706 | 57.7% vs 53.3% | 55.0% / 45.0% (52.4% OVER) | 0.91 (0.95) | 0.2404 vs 0.2583 | PASS |
| Kills Maps 1-2 | L10 line | 8,166 | **6.337** / 6.424 / 6.351 | 56.8% vs 52.1% | 53.5% / 46.5% (59.4% OVER) | 0.79 (1.01) | 0.2422 vs 0.2552 | FAIL (slope) |
| Kills Maps 1-2 | blend line | 8,166 | **6.337** / 6.424 / 6.351 | 55.5% vs 50.5% | 53.2% / 46.8% (60.5% OVER) | 0.76 (0.99) | 0.2446 vs 0.2583 | FAIL (slope) |
| Kills Maps 1-2 | season line | 8,166 | **6.337** / 6.424 / 6.351 | 55.7% vs 51.4% | 53.3% / 46.7% (60.5% OVER) | 0.72 (0.98) | 0.2449 vs 0.2593 | FAIL (slope) |
| Headshots Maps 1-2 | L10 line | 8,166 | **3.946** / 3.990 / 3.949 | 57.2% vs 52.5% | 54.3% / 45.7% (58.2% OVER) | 0.95 (1.08) | 0.2428 vs 0.2554 | PASS |
| Headshots Maps 1-2 | blend line | 8,166 | **3.946** / 3.990 / 3.949 | 55.8% vs 51.4% | 54.2% / 45.8% (59.3% OVER) | 0.81 (1.03) | 0.2456 vs 0.2578 | PASS |
| Headshots Maps 1-2 | season line | 8,166 | **3.946** / 3.990 / 3.949 | 56.0% vs 52.9% | 54.4% / 45.6% (58.9% OVER) | 0.62 (1.01) | 0.2465 vs 0.2581 | FAIL (slope) |

## Held-out last three weeks

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER / OVER (model's OVER share) | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Map 1 | L10 line | 2,167 | **4.228** / 4.435 / 4.334 | 59.9% vs 53.1% | 52.0% / 48.0% (55.3% OVER) | 0.91 (1.03) | 0.2362 vs 0.2537 | PASS |
| Kills Map 1 | blend line | 2,167 | **4.228** / 4.435 / 4.334 | 56.9% vs 50.8% | 52.2% / 47.8% (56.4% OVER) | 0.94 (1.05) | 0.2404 vs 0.2589 | PASS |
| Kills Map 1 | season line | 2,167 | **4.228** / 4.435 / 4.334 | 57.4% vs 51.6% | 51.6% / 48.4% (56.7% OVER) | 0.89 (1.04) | 0.2419 vs 0.2615 | PASS |
| Headshots Map 1 | L10 line | 2,167 | **2.606** / 2.705 / 2.656 | 60.5% vs 54.3% | 51.8% / 48.2% (55.0% OVER) | 0.83 (1.04) | 0.2358 vs 0.2532 | PASS |
| Headshots Map 1 | blend line | 2,167 | **2.606** / 2.705 / 2.656 | 58.0% vs 52.0% | 51.7% / 48.3% (55.8% OVER) | 0.88 (0.99) | 0.2417 vs 0.2590 | PASS |
| Headshots Map 1 | season line | 2,167 | **2.606** / 2.705 / 2.656 | 56.5% vs 52.5% | 52.3% / 47.7% (55.0% OVER) | 0.97 (0.93) | 0.2441 vs 0.2621 | PASS |
| Kills Maps 1-2 | L10 line | 2,004 | **6.328** / 6.511 / 6.401 | 57.2% vs 51.2% | 52.1% / 47.9% (58.7% OVER) | 1.25 (1.38) | 0.2374 vs 0.2566 | PASS |
| Kills Maps 1-2 | blend line | 2,004 | **6.328** / 6.511 / 6.401 | 54.3% vs 48.6% | 51.8% / 48.2% (61.4% OVER) | 1.58 (1.38) | 0.2420 vs 0.2619 | FAIL (slope) |
| Kills Maps 1-2 | season line | 2,004 | **6.328** / 6.511 / 6.401 | 55.4% vs 50.3% | 51.9% / 48.0% (62.7% OVER) | 1.25 (1.37) | 0.2427 vs 0.2627 | PASS |
| Headshots Maps 1-2 | L10 line | 2,004 | **3.849** / 3.948 / 3.892 | 57.2% vs 54.6% | 51.8% / 48.2% (57.8% OVER) | 1.30 (1.35) | 0.2383 vs 0.2524 | FAIL (slope) |
| Headshots Maps 1-2 | blend line | 2,004 | **3.849** / 3.948 / 3.892 | 55.6% vs 52.5% | 51.9% / 48.1% (59.6% OVER) | 1.52 (1.43) | 0.2434 vs 0.2565 | FAIL (slope) |
| Headshots Maps 1-2 | season line | 2,004 | **3.849** / 3.948 / 3.892 | 57.2% vs 55.1% | 51.2% / 48.8% (60.0% OVER) | 1.39 (1.51) | 0.2438 vs 0.2559 | FAIL (slope) |

## Earlier out-of-sample split

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER / OVER (model's OVER share) | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Map 1 | L10 line | 3,557 | **4.378** / 4.501 / 4.454 | 60.1% vs 53.6% | 53.0% / 47.0% (54.4% OVER) | 0.84 (0.96) | 0.2378 vs 0.2542 | PASS |
| Kills Map 1 | blend line | 3,557 | **4.378** / 4.501 / 4.454 | 57.8% vs 52.2% | 53.8% / 46.2% (54.2% OVER) | 0.93 (0.95) | 0.2405 vs 0.2577 | PASS |
| Kills Map 1 | season line | 3,557 | **4.378** / 4.501 / 4.454 | 57.1% vs 52.6% | 54.1% / 45.9% (53.4% OVER) | 0.84 (0.92) | 0.2419 vs 0.2587 | PASS |
| Headshots Map 1 | L10 line | 3,557 | **2.709** / 2.790 / 2.751 | 58.5% vs 54.4% | 54.4% / 45.6% (52.1% OVER) | 1.00 (0.96) | 0.2370 vs 0.2526 | PASS |
| Headshots Map 1 | blend line | 3,557 | **2.709** / 2.790 / 2.751 | 57.6% vs 53.0% | 54.6% / 45.4% (52.3% OVER) | 0.97 (0.94) | 0.2403 vs 0.2565 | PASS |
| Headshots Map 1 | season line | 3,557 | **2.709** / 2.790 / 2.751 | 57.0% vs 54.7% | 55.8% / 44.2% (50.6% OVER) | 0.80 (0.88) | 0.2415 vs 0.2553 | PASS |
| Kills Maps 1-2 | L10 line | 3,404 | **6.441** / 6.488 / 6.420 | 56.5% vs 52.7% | 52.9% / 47.1% (60.4% OVER) | 0.88 (1.04) | 0.2438 vs 0.2541 | PASS |
| Kills Maps 1-2 | blend line | 3,404 | **6.441** / 6.488 / 6.420 | 56.1% vs 51.6% | 52.7% / 47.3% (60.3% OVER) | 0.83 (1.11) | 0.2452 vs 0.2569 | PASS |
| Kills Maps 1-2 | season line | 3,404 | **6.441** / 6.488 / 6.420 | 56.2% vs 52.4% | 52.7% / 47.3% (59.0% OVER) | 0.86 (1.10) | 0.2453 vs 0.2584 | PASS |
| Headshots Maps 1-2 | L10 line | 3,404 | **3.956** / 3.986 / 3.951 | 57.1% vs 52.5% | 53.8% / 46.2% (58.8% OVER) | 1.47 (1.27) | 0.2431 vs 0.2550 | FAIL (slope) |
| Headshots Maps 1-2 | blend line | 3,404 | **3.956** / 3.986 / 3.951 | 56.0% vs 51.8% | 53.6% / 46.4% (59.3% OVER) | 1.04 (1.27) | 0.2455 vs 0.2571 | PASS |
| Headshots Maps 1-2 | season line | 3,404 | **3.956** / 3.986 / 3.951 | 56.0% vs 53.3% | 54.1% / 45.9% (57.6% OVER) | 0.90 (1.27) | 0.2462 vs 0.2573 | PASS |

## Development period

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER / OVER (model's OVER share) | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Map 1 | L10 line | 3,215 | **4.104** / 4.293 / 4.258 | 59.5% vs 52.8% | 54.7% / 45.3% (54.3% OVER) | 0.82 (0.97) | 0.2356 vs 0.2544 | PASS |
| Kills Map 1 | blend line | 3,215 | **4.104** / 4.293 / 4.258 | 58.9% vs 51.7% | 54.4% / 45.6% (54.7% OVER) | 0.88 (0.98) | 0.2366 vs 0.2558 | PASS |
| Kills Map 1 | season line | 3,215 | **4.104** / 4.293 / 4.258 | 58.4% vs 51.5% | 54.3% / 45.7% (54.8% OVER) | 0.83 (0.93) | 0.2376 vs 0.2578 | PASS |
| Headshots Map 1 | L10 line | 3,215 | **2.599** / 2.706 / 2.689 | 60.1% vs 52.6% | 56.1% / 43.9% (52.4% OVER) | 0.97 (1.04) | 0.2351 vs 0.2569 | PASS |
| Headshots Map 1 | blend line | 3,215 | **2.599** / 2.706 / 2.689 | 59.7% vs 51.8% | 55.7% / 44.3% (53.5% OVER) | 0.87 (1.02) | 0.2368 vs 0.2587 | PASS |
| Headshots Map 1 | season line | 3,215 | **2.599** / 2.706 / 2.689 | 59.4% vs 52.3% | 56.0% / 44.0% (52.7% OVER) | 0.97 (1.04) | 0.2366 vs 0.2592 | PASS |
| Kills Maps 1-2 | L10 line | 2,758 | **6.215** / 6.282 / 6.229 | 56.7% vs 52.1% | 55.3% / 44.7% (58.7% OVER) | 0.60 (0.83) | 0.2435 vs 0.2555 | FAIL (slope) |
| Kills Maps 1-2 | blend line | 2,758 | **6.215** / 6.282 / 6.229 | 55.7% vs 50.7% | 55.0% / 45.0% (60.1% OVER) | 0.55 (0.80) | 0.2459 vs 0.2575 | FAIL (slope) |
| Kills Maps 1-2 | season line | 2,758 | **6.215** / 6.282 / 6.229 | 55.1% vs 50.9% | 54.9% / 45.1% (60.7% OVER) | 0.57 (0.80) | 0.2460 vs 0.2579 | FAIL (slope) |
| Headshots Maps 1-2 | L10 line | 2,758 | **4.003** / 4.024 / 3.988 | 57.2% vs 51.2% | 56.9% / 43.1% (57.9% OVER) | 0.53 (0.83) | 0.2459 vs 0.2581 | FAIL (slope) |
| Headshots Maps 1-2 | blend line | 2,758 | **4.003** / 4.024 / 3.988 | 55.7% vs 50.2% | 56.6% / 43.4% (58.9% OVER) | 0.58 (0.81) | 0.2473 vs 0.2598 | FAIL (slope) |
| Headshots Maps 1-2 | season line | 2,758 | **4.003** / 4.024 / 3.988 | 55.1% vs 50.7% | 57.1% / 42.9% (59.7% OVER) | 0.50 (0.77) | 0.2487 vs 0.2606 | FAIL (slope) |

MAE in bold is the model's (the published projection, the median); hit rates are the model's lean and the L10 lean on the same rows (the rows where the L10 leans; L10 ties are no lean); 'always UNDER / OVER' is the naive side at the same lines. Probabilities are the walk-forward calibrated ones (each week mapped by a fit on the 28 days before it, the production rule).

## Calibration

Raw slope of P(lean) (before any map) and the calibrated slope under v1's form (each split mapped by one fit on the 28 days before it began):

| market | line rule | raw: dev / split2 / holdout | v1-form calibrated: split2 / holdout |
|---|---|---|---|
| Kills Map 1 | L10 line | 0.96 / 0.77 / 0.69 | 0.80 / 0.94 |
| Kills Map 1 | blend line | 0.92 / 0.86 / 0.80 | 0.94 / 1.00 |
| Kills Map 1 | season line | 0.97 / 0.79 / 0.70 | 0.81 / 0.94 |
| Headshots Map 1 | L10 line | 0.89 / 0.90 / 0.74 | 1.02 / 0.87 |
| Headshots Map 1 | blend line | 0.79 / 0.85 / 0.74 | 1.08 / 0.94 |
| Headshots Map 1 | season line | 0.88 / 0.78 / 0.79 | 0.89 / 1.02 |
| Kills Maps 1-2 | L10 line | 0.56 / 0.51 / 0.73 | 0.90 / 1.35 |
| Kills Maps 1-2 | blend line | 0.50 / 0.40 / 0.75 | 0.80 / 1.75 |
| Kills Maps 1-2 | season line | 0.53 / 0.45 / 0.60 | 0.85 / 1.27 |
| Headshots Maps 1-2 | L10 line | 0.41 / 0.68 / 0.89 | 1.67 / 1.47 |
| Headshots Maps 1-2 | blend line | 0.46 / 0.52 / 0.80 | 1.13 / 1.63 |
| Headshots Maps 1-2 | season line | 0.42 / 0.39 / 0.56 | 0.93 / 1.52 |

- Kills Map 1, held out, L10 lines (bin: n / stated / hit): 50-55: 598 / 53.1 / 53.2; 55-60: 664 / 57.4 / 59.2; 60-65: 449 / 62.3 / 62.8; 65-70: 269 / 67.0 / 63.9; 70-75: 123 / 72.2 / 69.9; 75-80: 43 / 77.3 / 81.4; 80-85: 19 / 81.8 / 78.9; 85-90: 2 / 85.3 / 100.0
- Headshots Map 1, held out, L10 lines (bin: n / stated / hit): 45-50: 43 / 49.7 / 60.5; 50-55: 656 / 52.5 / 54.9; 55-60: 581 / 57.4 / 58.5; 60-65: 423 / 62.3 / 61.2; 65-70: 261 / 67.2 / 67.8; 70-75: 121 / 72.2 / 68.6; 75-80: 61 / 76.7 / 78.7; 80-85: 17 / 82.2 / 82.4; 85-90: 4 / 86.2 / 100.0
- Kills Maps 1-2, held out, L10 lines (bin: n / stated / hit): 45-50: 63 / 49.6 / 54.0; 50-55: 799 / 52.4 / 51.7; 55-60: 584 / 57.3 / 61.3; 60-65: 324 / 62.1 / 61.7; 65-70: 162 / 67.2 / 74.1; 70-75: 53 / 72.0 / 77.4; 75-80: 16 / 76.7 / 75.0; 80-85: 3 / 81.8 / 100.0
- Headshots Maps 1-2, held out, L10 lines (bin: n / stated / hit): 45-50: 273 / 49.1 / 48.0; 50-55: 718 / 52.5 / 51.0; 55-60: 504 / 57.3 / 60.3; 60-65: 296 / 62.2 / 67.9; 65-70: 134 / 67.2 / 70.9; 70-75: 63 / 72.1 / 74.6; 75-80: 13 / 76.5 / 76.9; 80-85: 3 / 82.4 / 66.7

Production map candidates (`model.CALIB`), fitted on the last 28 days of rows at each line rule:

- L10 line: Kills Map 1 a=0.0561, b=0.7445 (n 3251), Headshots Map 1 a=0.008, b=0.8878 (n 3251), Kills Maps 1-2 a=-0.07, b=0.7735 (n 3229), Headshots Maps 1-2 a=-0.147, b=0.9053 (n 3229)
- blend line: Kills Map 1 a=-0.0585, b=0.8731 (n 3251), Headshots Map 1 a=-0.0144, b=0.8563 (n 3251), Kills Maps 1-2 a=-0.0811, b=0.6931 (n 3229), Headshots Maps 1-2 a=-0.0878, b=0.7271 (n 3229)
- season line: Kills Map 1 a=-0.0099, b=0.7891 (n 3251), Headshots Map 1 a=-0.0145, b=0.8096 (n 3251), Kills Maps 1-2 a=-0.0391, b=0.6276 (n 3229), Headshots Maps 1-2 a=0.0351, b=0.5257 (n 3229)

## The fitted constants at the last refit

- League refs at the last week: `{"kpr": 0.6627904061956504, "win_ratio": 1.1094162600825903, "loss_ratio": 0.8902569953654835, "hs_pct": 0.5171399652770273, "dispersion": 1.270156828484458, "by_role": {"rifler": {"rows": 25902, "kpr": 0.6565128438281428, "win_ratio": 1.10560365389618, "loss_ratio": 0.8920203221926276}, "support": {"rows": 2682, "kpr": 0.5971720454270454, "win_ratio": 1.110254974046805, "loss_ratio": 0.8855144609013301}, "entry": {"rows": 8925, "kpr": 0.6930987961809879, "win_ratio": 1.115236850838371, "loss_ratio": 0.8852643345955332}, "star": {"rows": 847, "kpr": 0.789291217257319, "win_ratio": 1.0920822662211078, "loss_ratio": 0.8991702369647127}}, "round": {"_all": {"a": 1.40776, "b": 0.58742, "rows": 38206}, "rifler": {"a": 1.39496, "b": 0.59985, "rows": 25823}, "support": {"a": 1.40854, "b": 0.58406, "rows": 2673}, "entry": {"a": 1.44789, "b": 0.55056, "rows": 8834}, "star": {"a": 1.37163, "b": 0.`.
- Elo next-map log-loss (both teams 5+ maps): dev 0.68591 (n 853); split2 0.67483 (n 942); holdout 0.66805 (n 603).
- Scorelines, development period (observed vs model): `null`.
- Real lines (graded 11/23 shadow rows, re-priced): `{"n": 108, "model_hit": 65, "skeleton_hit": 68, "l10_n": 89, "l10_hit": 62, "by_market": {"kills_m1": {"n": 40, "model_hit": 24, "skeleton_hit": 27, "l10_n": 37, "l10_hit": 30}, "hs_m1": {"n": 39, "model_hit": 22, "skeleton_hit": 21, "l10_n": 29, "l10_hit": 14}, "kills_m12": {"n": 17, "model_hit": 13, "skeleton_hit": 13, "l10_n": 14, "l10_hit": 11}, "hs_m12": {"n": 12, "model_hit": 6, "skeleton_hit": 7, "l10_n": 9, "l10_hit": 7}}}`.
- Options: `{"structure": "v1", "use_tau": false, "use_sigma_series": false, "use_sigma_map": false, "use_frailty": false, "gamma": 0.3, "form_weight": 0.25, "use_maps": true, "disp_mult": 1.0}`.
