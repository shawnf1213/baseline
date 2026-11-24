# NCAAF player-prop model — walk-forward backtest

Model `ncaaf-2026.11.24-v1` · generated 2026-11-24 16:06 · data 2025-08-23 → 2026-11-21 (ESPN box scores, FBS v FBS games)

## Verdict per market

**Strict** = in the window: MAE below the recent average's · hit rate above the L10 lean's at all three line rules · calibration slope 0.8–1.25 and Brier no worse than the L10 rate at all three. **INTERFACE minimum** = the same at line rule (a) only. Overall = the 2025 window AND the held-out 2026 weeks; the 2026 weeks before the hold-out are the second calibration split.

| market | 2025 (Oct → Jan) | 2026 pre-holdout | 2026 held-out | overall (strict) | overall (INTERFACE min) |
|---|---|---|---|---|---|
| pass_yds | PASS · n=967 | min-PASS (slope_b) · n=276 thin | min-PASS (slope_b, slope_c) · n=448 | **FAIL** | PASS |
| rush_yds | PASS · n=2,713 | FAIL (slope_a, slope_b) · n=806 | PASS · n=1,329 | **PASS** | PASS |
| rec_yds | FAIL (slope_a, slope_b, slope_c) · n=3,951 | PASS · n=980 | min-PASS (slope_b, slope_c) · n=1,779 | **FAIL** | FAIL |
| receptions | FAIL (slope_a, slope_b, slope_c) · n=3,951 | min-PASS (slope_b) · n=980 | FAIL (slope_a, slope_b, slope_c) · n=1,779 | **FAIL** | FAIL |
| rush_rec_yds | PASS · n=1,971 | FAIL (slope_a, slope_b) · n=581 | PASS · n=970 | **PASS** | PASS |
| pass_rush_yds | PASS · n=967 | PASS · n=276 thin | min-PASS (slope_b, slope_c) · n=448 | **FAIL** | PASS |
| pass_att | PASS · n=967 | min-PASS (slope_c) · n=276 thin | FAIL (slope_a, slope_b, slope_c) · n=448 | **FAIL** | FAIL |
| pass_cmp | PASS · n=967 | min-PASS (slope_b) · n=276 thin | min-PASS (slope_b, slope_c) · n=448 | **FAIL** | PASS |
| rush_att | PASS · n=2,713 | FAIL (slope_a) · n=806 | min-PASS (slope_b) · n=1,329 | **FAIL** | PASS |
| pass_tds | PASS · n=967 | min-PASS (slope_b) · n=276 thin | FAIL (hit_a, slope_a, slope_b) · n=448 | **FAIL** | FAIL |

## 2025

Projection error (the published projection = the median):

| market | n | MAE model | MAE recent avg | MAE season avg | RMSE model | RMSE recent | share with a true L10 window |
|---|---|---|---|---|---|---|---|
| pass_yds | 967 | 68.193 | 71.278 | 70.823 | 87.170 | 91.056 | 16.2% |
| rush_yds | 2,713 | 27.987 | 29.384 | 29.150 | 39.285 | 39.482 | 15.6% |
| rec_yds | 3,951 | 24.186 | 25.605 | 25.441 | 33.270 | 33.567 | 14.4% |
| receptions | 3,951 | 1.578 | 1.631 | 1.624 | 2.071 | 2.085 | 14.4% |
| rush_rec_yds | 1,971 | 32.441 | 34.125 | 33.923 | 44.140 | 44.875 | 15.4% |
| pass_rush_yds | 967 | 72.879 | 75.974 | 75.129 | 91.885 | 96.438 | 16.2% |
| pass_att | 967 | 7.607 | 7.880 | 7.886 | 9.708 | 9.967 | 16.2% |
| pass_cmp | 967 | 5.087 | 5.234 | 5.234 | 6.541 | 6.701 | 16.2% |
| rush_att | 2,713 | 3.986 | 4.091 | 4.078 | 5.176 | 5.256 | 15.6% |
| pass_tds | 967 | 0.924 | 1.011 | 0.997 | 1.160 | 1.236 | 16.2% |

Hit rate (model on the rows where the L10 has a lean · the L10 lean · model on every row), calibration slope, Brier (model · L10 rate), by line rule:

| market | rule | mean line | hit model | hit L10 lean | hit model (all) | n lean | cal slope ± SE | Brier model | Brier L10 |
|---|---|---|---|---|---|---|---|---|---|
| pass_yds | a | 209.9 | 58.9% | 52.2% | 59.7% | 805 | 0.99 ± 0.13 | 0.2348 | 0.2626 |
| pass_yds | b | 208.3 | 58.0% | 51.4% | 58.8% | 810 | 0.98 ± 0.14 | 0.2366 | 0.2683 |
| pass_yds | c | 206.8 | 58.8% | 52.0% | 59.6% | 814 | 0.96 ± 0.14 | 0.2367 | 0.2714 |
| rush_yds | a | 46.7 | 59.1% | 54.7% | 58.6% | 2,313 | 0.94 ± 0.12 | 0.2382 | 0.2591 |
| rush_yds | b | 46.4 | 59.0% | 54.5% | 58.5% | 2,313 | 0.97 ± 0.15 | 0.2396 | 0.2625 |
| rush_yds | c | 46.1 | 59.2% | 55.6% | 58.6% | 2,315 | 0.96 ± 0.15 | 0.2390 | 0.2632 |
| rec_yds | a | 42.4 | 60.0% | 52.8% | 59.6% | 3,362 | 0.78 ± 0.10 | 0.2360 | 0.2596 |
| rec_yds | b | 42.2 | 60.0% | 51.9% | 59.7% | 3,362 | 0.69 ± 0.10 | 0.2375 | 0.2636 |
| rec_yds | c | 42.0 | 60.1% | 53.3% | 59.9% | 3,366 | 0.78 ± 0.10 | 0.2365 | 0.2636 |
| receptions | a | 3.5 | 60.9% | 56.2% | 60.8% | 3,443 | 0.71 ± 0.09 | 0.2346 | 0.2542 |
| receptions | b | 3.5 | 59.2% | 54.7% | 59.3% | 3,445 | 0.57 ± 0.10 | 0.2387 | 0.2599 |
| receptions | c | 3.5 | 60.6% | 56.4% | 60.4% | 3,442 | 0.72 ± 0.10 | 0.2361 | 0.2579 |
| rush_rec_yds | a | 62.7 | 59.6% | 53.5% | 59.3% | 1,700 | 0.95 ± 0.13 | 0.2358 | 0.2618 |
| rush_rec_yds | b | 62.3 | 59.3% | 53.4% | 58.9% | 1,698 | 0.98 ± 0.14 | 0.2366 | 0.2673 |
| rush_rec_yds | c | 61.9 | 58.9% | 54.1% | 58.5% | 1,693 | 0.91 ± 0.14 | 0.2383 | 0.2670 |
| pass_rush_yds | a | 233.6 | 59.8% | 50.4% | 59.2% | 808 | 1.00 ± 0.13 | 0.2358 | 0.2634 |
| pass_rush_yds | b | 231.9 | 58.8% | 51.9% | 58.4% | 810 | 0.98 ± 0.14 | 0.2373 | 0.2663 |
| pass_rush_yds | c | 230.2 | 58.6% | 52.7% | 58.7% | 809 | 0.97 ± 0.14 | 0.2377 | 0.2668 |
| pass_att | a | 28.0 | 59.4% | 49.7% | 59.7% | 815 | 1.07 ± 0.16 | 0.2396 | 0.2705 |
| pass_att | b | 27.8 | 58.1% | 50.1% | 58.5% | 817 | 1.01 ± 0.17 | 0.2416 | 0.2714 |
| pass_att | c | 27.6 | 60.1% | 49.9% | 60.2% | 820 | 1.00 ± 0.17 | 0.2401 | 0.2760 |
| pass_cmp | a | 17.8 | 59.2% | 52.0% | 59.5% | 811 | 0.87 ± 0.16 | 0.2404 | 0.2649 |
| pass_cmp | b | 17.7 | 59.0% | 51.8% | 59.2% | 809 | 0.92 ± 0.18 | 0.2403 | 0.2657 |
| pass_cmp | c | 17.6 | 60.6% | 52.8% | 60.3% | 810 | 0.90 ± 0.16 | 0.2396 | 0.2687 |
| rush_att | a | 10.3 | 58.1% | 50.0% | 58.0% | 2,293 | 0.91 ± 0.12 | 0.2411 | 0.2683 |
| rush_att | b | 10.1 | 56.2% | 48.3% | 56.4% | 2,301 | 0.86 ± 0.12 | 0.2438 | 0.2733 |
| rush_att | c | 10.1 | 56.7% | 50.3% | 56.8% | 2,302 | 0.88 ± 0.13 | 0.2435 | 0.2739 |
| pass_tds | a | 1.5 | 66.3% | 57.6% | 66.0% | 851 | 1.10 ± 0.11 | 0.2183 | 0.2587 |
| pass_tds | b | 1.5 | 66.7% | 57.8% | 66.3% | 850 | 1.17 ± 0.12 | 0.2179 | 0.2586 |
| pass_tds | c | 1.5 | 67.1% | 58.5% | 66.6% | 852 | 1.16 ± 0.12 | 0.2184 | 0.2588 |

## 2026 pre-holdout

Projection error (the published projection = the median):

| market | n | MAE model | MAE recent avg | MAE season avg | RMSE model | RMSE recent | share with a true L10 window |
|---|---|---|---|---|---|---|---|
| pass_yds | 276 | 64.295 | 68.314 | 65.991 | 78.219 | 85.602 | 64.1% |
| rush_yds | 806 | 28.245 | 30.272 | 29.994 | 39.059 | 40.507 | 63.6% |
| rec_yds | 980 | 25.083 | 25.956 | 26.511 | 35.400 | 35.189 | 61.6% |
| receptions | 980 | 1.637 | 1.688 | 1.695 | 2.189 | 2.207 | 61.6% |
| rush_rec_yds | 581 | 32.215 | 34.708 | 34.478 | 43.547 | 45.889 | 63.3% |
| pass_rush_yds | 276 | 67.879 | 74.392 | 69.817 | 84.688 | 94.364 | 64.1% |
| pass_att | 276 | 7.292 | 7.749 | 7.961 | 9.275 | 10.026 | 64.1% |
| pass_cmp | 276 | 4.895 | 5.175 | 5.292 | 6.140 | 6.608 | 64.1% |
| rush_att | 806 | 4.055 | 4.314 | 4.188 | 5.293 | 5.613 | 63.6% |
| pass_tds | 276 | 0.945 | 0.998 | 1.034 | 1.165 | 1.215 | 64.1% |

Hit rate (model on the rows where the L10 has a lean · the L10 lean · model on every row), calibration slope, Brier (model · L10 rate), by line rule:

| market | rule | mean line | hit model | hit L10 lean | hit model (all) | n lean | cal slope ± SE | Brier model | Brier L10 |
|---|---|---|---|---|---|---|---|---|---|
| pass_yds | a | 198.8 | 57.8% | 48.6% | 58.0% | 185 | 0.96 ± 0.23 | 0.2373 | 0.2626 |
| pass_yds | b | 204.9 | 55.6% | 50.7% | 56.5% | 205 | 0.64 ± 0.28 | 0.2479 | 0.2679 |
| pass_yds | c | 211.0 | 58.5% | 53.9% | 59.1% | 217 | 0.85 ± 0.27 | 0.2427 | 0.2671 |
| rush_yds | a | 44.0 | 63.0% | 47.7% | 61.0% | 633 | 1.28 ± 0.19 | 0.2302 | 0.2791 |
| rush_yds | b | 45.3 | 63.0% | 50.4% | 61.7% | 643 | 1.32 ± 0.19 | 0.2320 | 0.2769 |
| rush_yds | c | 46.8 | 61.3% | 55.1% | 61.7% | 695 | 1.05 ± 0.15 | 0.2307 | 0.2695 |
| rec_yds | a | 40.5 | 58.5% | 53.8% | 58.9% | 757 | 1.21 ± 0.20 | 0.2386 | 0.2607 |
| rec_yds | b | 42.5 | 60.1% | 55.7% | 59.8% | 794 | 1.06 ± 0.22 | 0.2401 | 0.2593 |
| rec_yds | c | 44.6 | 62.0% | 58.7% | 61.3% | 832 | 0.94 ± 0.17 | 0.2358 | 0.2552 |
| receptions | a | 3.3 | 58.9% | 52.5% | 59.1% | 760 | 1.12 ± 0.16 | 0.2396 | 0.2617 |
| receptions | b | 3.5 | 58.4% | 54.3% | 58.4% | 790 | 1.27 ± 0.21 | 0.2402 | 0.2600 |
| receptions | c | 3.8 | 60.3% | 58.9% | 59.6% | 841 | 0.85 ± 0.16 | 0.2366 | 0.2554 |
| rush_rec_yds | a | 57.9 | 62.1% | 45.4% | 61.4% | 427 | 1.36 ± 0.22 | 0.2301 | 0.2760 |
| rush_rec_yds | b | 59.7 | 62.2% | 50.5% | 62.3% | 471 | 1.51 ± 0.27 | 0.2311 | 0.2725 |
| rush_rec_yds | c | 61.7 | 61.0% | 56.3% | 61.6% | 485 | 1.11 ± 0.21 | 0.2296 | 0.2627 |
| pass_rush_yds | a | 223.0 | 59.9% | 47.6% | 60.5% | 187 | 1.09 ± 0.21 | 0.2274 | 0.2629 |
| pass_rush_yds | b | 229.1 | 59.9% | 49.2% | 60.1% | 197 | 1.08 ± 0.23 | 0.2358 | 0.2740 |
| pass_rush_yds | c | 235.4 | 60.8% | 55.5% | 60.9% | 227 | 1.07 ± 0.22 | 0.2351 | 0.2712 |
| pass_att | a | 26.6 | 62.9% | 53.8% | 60.5% | 186 | 0.82 ± 0.25 | 0.2349 | 0.2513 |
| pass_att | b | 27.2 | 60.7% | 53.2% | 62.7% | 201 | 1.16 ± 0.31 | 0.2342 | 0.2570 |
| pass_att | c | 28.0 | 66.2% | 61.1% | 65.9% | 216 | 1.34 ± 0.26 | 0.2250 | 0.2396 |
| pass_cmp | a | 16.7 | 57.9% | 55.9% | 60.1% | 195 | 1.19 ± 0.27 | 0.2305 | 0.2511 |
| pass_cmp | b | 17.2 | 63.3% | 57.8% | 60.9% | 199 | 1.35 ± 0.32 | 0.2330 | 0.2517 |
| pass_cmp | c | 17.7 | 63.4% | 61.1% | 62.0% | 216 | 1.22 ± 0.27 | 0.2300 | 0.2525 |
| rush_att | a | 9.6 | 60.5% | 47.4% | 61.2% | 603 | 1.28 ± 0.16 | 0.2297 | 0.2690 |
| rush_att | b | 9.9 | 56.3% | 47.6% | 55.7% | 645 | 1.00 ± 0.25 | 0.2443 | 0.2768 |
| rush_att | c | 10.3 | 56.4% | 51.8% | 56.1% | 683 | 0.88 ± 0.20 | 0.2440 | 0.2760 |
| pass_tds | a | 1.4 | 59.9% | 53.3% | 60.5% | 227 | 0.88 ± 0.19 | 0.2315 | 0.2690 |
| pass_tds | b | 1.5 | 59.5% | 53.4% | 60.1% | 232 | 0.80 ± 0.21 | 0.2337 | 0.2686 |
| pass_tds | c | 1.6 | 61.8% | 55.8% | 62.3% | 249 | 0.85 ± 0.19 | 0.2251 | 0.2660 |

## 2026 held-out — parameters frozen before it

Projection error (the published projection = the median):

| market | n | MAE model | MAE recent avg | MAE season avg | RMSE model | RMSE recent | share with a true L10 window |
|---|---|---|---|---|---|---|---|
| pass_yds | 448 | 62.461 | 63.455 | 62.692 | 78.742 | 80.000 | 67.0% |
| rush_yds | 1,329 | 27.957 | 29.823 | 29.420 | 38.213 | 39.394 | 69.5% |
| rec_yds | 1,779 | 23.225 | 24.435 | 24.712 | 31.230 | 31.544 | 67.3% |
| receptions | 1,779 | 1.553 | 1.593 | 1.621 | 2.053 | 2.071 | 67.3% |
| rush_rec_yds | 970 | 32.460 | 34.198 | 33.911 | 43.533 | 45.098 | 70.1% |
| pass_rush_yds | 448 | 69.171 | 71.657 | 70.276 | 86.612 | 89.173 | 67.0% |
| pass_att | 448 | 7.519 | 7.678 | 7.654 | 9.625 | 9.839 | 67.0% |
| pass_cmp | 448 | 4.983 | 5.107 | 5.031 | 6.320 | 6.527 | 67.0% |
| rush_att | 1,329 | 4.017 | 4.254 | 4.205 | 5.221 | 5.486 | 69.5% |
| pass_tds | 448 | 0.883 | 0.910 | 0.918 | 1.132 | 1.157 | 67.0% |

Hit rate (model on the rows where the L10 has a lean · the L10 lean · model on every row), calibration slope, Brier (model · L10 rate), by line rule:

| market | rule | mean line | hit model | hit L10 lean | hit model (all) | n lean | cal slope ± SE | Brier model | Brier L10 |
|---|---|---|---|---|---|---|---|---|---|
| pass_yds | a | 192.4 | 61.6% | 50.2% | 57.8% | 307 | 0.97 ± 0.22 | 0.2391 | 0.2599 |
| pass_yds | b | 195.1 | 55.6% | 50.2% | 53.3% | 315 | 0.71 ± 0.22 | 0.2451 | 0.2624 |
| pass_yds | c | 197.8 | 54.9% | 53.5% | 53.6% | 344 | 0.75 ± 0.21 | 0.2426 | 0.2638 |
| rush_yds | a | 45.3 | 62.1% | 57.0% | 62.0% | 1,028 | 0.94 ± 0.14 | 0.2317 | 0.2519 |
| rush_yds | b | 45.5 | 62.4% | 56.1% | 62.2% | 1,045 | 0.94 ± 0.16 | 0.2330 | 0.2529 |
| rush_yds | c | 45.7 | 60.8% | 55.7% | 60.0% | 1,101 | 0.81 ± 0.14 | 0.2354 | 0.2534 |
| rec_yds | a | 42.0 | 59.4% | 56.3% | 59.4% | 1,387 | 0.86 ± 0.15 | 0.2373 | 0.2543 |
| rec_yds | b | 42.9 | 60.4% | 57.0% | 59.9% | 1,438 | 0.77 ± 0.17 | 0.2369 | 0.2536 |
| rec_yds | c | 43.8 | 61.2% | 56.7% | 60.2% | 1,511 | 0.68 ± 0.14 | 0.2371 | 0.2545 |
| receptions | a | 3.4 | 57.7% | 56.0% | 57.8% | 1,390 | 0.65 ± 0.13 | 0.2403 | 0.2531 |
| receptions | b | 3.5 | 56.9% | 56.5% | 56.9% | 1,431 | 0.38 ± 0.15 | 0.2422 | 0.2533 |
| receptions | c | 3.6 | 59.9% | 59.0% | 59.6% | 1,523 | 0.70 ± 0.17 | 0.2351 | 0.2482 |
| rush_rec_yds | a | 60.1 | 60.4% | 52.7% | 60.1% | 714 | 0.91 ± 0.14 | 0.2331 | 0.2590 |
| rush_rec_yds | b | 60.4 | 59.2% | 53.9% | 58.2% | 757 | 0.80 ± 0.14 | 0.2366 | 0.2601 |
| rush_rec_yds | c | 60.9 | 60.8% | 56.0% | 60.3% | 796 | 0.82 ± 0.14 | 0.2346 | 0.2527 |
| pass_rush_yds | a | 215.6 | 61.1% | 49.5% | 59.2% | 311 | 0.87 ± 0.19 | 0.2393 | 0.2618 |
| pass_rush_yds | b | 217.9 | 57.8% | 49.2% | 56.0% | 301 | 0.75 ± 0.20 | 0.2440 | 0.2610 |
| pass_rush_yds | c | 220.3 | 56.9% | 51.8% | 54.9% | 334 | 0.71 ± 0.19 | 0.2439 | 0.2662 |
| pass_att | a | 26.3 | 59.0% | 52.1% | 56.2% | 332 | 0.58 ± 0.20 | 0.2469 | 0.2624 |
| pass_att | b | 26.5 | 58.2% | 52.5% | 57.1% | 335 | 0.62 ± 0.22 | 0.2468 | 0.2601 |
| pass_att | c | 26.8 | 60.9% | 54.8% | 58.7% | 363 | 0.71 ± 0.22 | 0.2441 | 0.2600 |
| pass_cmp | a | 16.5 | 60.3% | 50.0% | 57.4% | 312 | 0.80 ± 0.19 | 0.2405 | 0.2623 |
| pass_cmp | b | 16.6 | 61.8% | 49.5% | 57.8% | 325 | 0.76 ± 0.22 | 0.2437 | 0.2637 |
| pass_cmp | c | 16.8 | 58.9% | 49.3% | 56.0% | 355 | 0.72 ± 0.21 | 0.2438 | 0.2709 |
| rush_att | a | 9.8 | 59.3% | 52.3% | 58.8% | 963 | 1.02 ± 0.13 | 0.2357 | 0.2597 |
| rush_att | b | 9.9 | 58.9% | 51.0% | 58.3% | 1,026 | 1.25 ± 0.17 | 0.2370 | 0.2642 |
| rush_att | c | 10.1 | 58.8% | 54.8% | 58.5% | 1,087 | 1.09 ± 0.16 | 0.2370 | 0.2591 |
| pass_tds | a | 1.4 | 59.3% | 59.3% | 60.3% | 369 | 0.76 ± 0.14 | 0.2314 | 0.2502 |
| pass_tds | b | 1.4 | 59.8% | 59.5% | 60.3% | 373 | 0.77 ± 0.17 | 0.2318 | 0.2488 |
| pass_tds | c | 1.5 | 65.1% | 64.8% | 65.0% | 392 | 1.04 ± 0.18 | 0.2144 | 0.2270 |

Line rules: (a) recent avg (L10, else L5) · (b) blend (½ recent + ½ season) · (c) season avg; each floor(x) + 0.5.

## Lean balance (line rule a)

| market | window | went over | model leans OVER | its OVER hit | its UNDER hit | L10 leans OVER |
|---|---|---|---|---|---|---|
| pass_yds | 2025 | 45.3% | 31.4% | 57.9% | 60.5% | 47.3% |
| pass_yds | 2026 pre-holdout | 56.5% | 60.9% | 61.9% | 51.9% | 57.8% |
| pass_yds | 2026 held-out | 48.9% | 51.3% | 56.5% | 59.2% | 51.8% |
| rush_yds | 2025 | 42.8% | 14.7% | 54.8% | 59.2% | 30.6% |
| rush_yds | 2026 pre-holdout | 45.7% | 34.0% | 59.9% | 61.7% | 18.5% |
| rush_yds | 2026 held-out | 40.6% | 25.7% | 55.1% | 64.4% | 20.3% |
| rec_yds | 2025 | 39.8% | 13.9% | 48.0% | 61.5% | 31.9% |
| rec_yds | 2026 pre-holdout | 45.6% | 21.2% | 60.6% | 58.4% | 17.3% |
| rec_yds | 2026 held-out | 40.8% | 18.2% | 50.3% | 61.4% | 20.5% |
| receptions | 2025 | 38.8% | 13.2% | 48.5% | 62.6% | 28.0% |
| receptions | 2026 pre-holdout | 48.9% | 34.1% | 61.7% | 57.7% | 23.6% |
| receptions | 2026 held-out | 40.8% | 26.8% | 47.3% | 61.6% | 26.2% |
| rush_rec_yds | 2025 | 42.4% | 21.5% | 53.8% | 60.8% | 31.8% |
| rush_rec_yds | 2026 pre-holdout | 46.8% | 41.0% | 60.1% | 62.4% | 19.9% |
| rush_rec_yds | 2026 held-out | 41.9% | 34.9% | 52.8% | 64.0% | 20.6% |
| pass_rush_yds | 2025 | 45.8% | 32.3% | 57.7% | 59.8% | 48.4% |
| pass_rush_yds | 2026 pre-holdout | 58.7% | 58.3% | 66.5% | 52.2% | 54.0% |
| pass_rush_yds | 2026 held-out | 48.2% | 52.5% | 57.0% | 61.5% | 58.2% |
| pass_att | 2025 | 49.1% | 37.7% | 61.6% | 58.5% | 41.7% |
| pass_att | 2026 pre-holdout | 56.9% | 68.1% | 62.8% | 55.7% | 50.5% |
| pass_att | 2026 held-out | 50.4% | 55.8% | 56.0% | 56.6% | 45.2% |
| pass_cmp | 2025 | 46.1% | 32.3% | 58.7% | 59.8% | 42.0% |
| pass_cmp | 2026 pre-holdout | 53.3% | 56.2% | 61.9% | 57.9% | 52.8% |
| pass_cmp | 2026 held-out | 50.0% | 47.1% | 57.8% | 57.0% | 42.3% |
| rush_att | 2025 | 43.9% | 26.6% | 53.7% | 59.6% | 38.3% |
| rush_att | 2026 pre-holdout | 50.7% | 51.6% | 61.5% | 60.8% | 37.3% |
| rush_att | 2026 held-out | 46.6% | 41.2% | 56.6% | 60.4% | 34.8% |
| pass_tds | 2025 | 43.1% | 23.4% | 69.5% | 64.9% | 30.2% |
| pass_tds | 2026 pre-holdout | 46.0% | 37.7% | 58.7% | 61.6% | 24.7% |
| pass_tds | 2026 held-out | 40.8% | 31.9% | 51.7% | 64.3% | 25.5% |

## Calibration — reliability of the calibrated P(lean), 5-point bins (line rule b)

### 2025

| market | 50-55 | 55-60 | 60-65 | 65-70 | 70-75 | 75-80 | 80-85 | 85-90 | 90-95 | 95-100 |
|---|---|---|---|---|---|---|---|---|---|---|
| pass_yds | 52→50 (348) | 57→59 (219) | 62→63 (164) | 67→68 (125) | 72→61 (64) | 77→81 (36) | 82→80 (10) |  | 90→100 (1) |  |
| rush_yds | 53→52 (912) | 57→58 (966) | 62→67 (409) | 67→64 (218) | 72→65 (139) | 77→68 (50) | 82→91 (11) | 87→100 (7) | 92→0 (1) |  |
| rec_yds | 53→52 (1052) | 58→59 (1309) | 62→64 (900) | 67→66 (381) | 72→66 (194) | 77→73 (100) | 82→79 (14) | 87→100 (1) |  |  |
| receptions | 52→49 (944) | 58→61 (1241) | 62→62 (1000) | 67→64 (494) | 72→65 (218) | 77→65 (37) | 82→93 (15) | 85→100 (2) |  |  |
| rush_rec_yds | 52→49 (647) | 57→59 (644) | 62→67 (332) | 67→68 (192) | 72→69 (107) | 77→69 (32) | 82→82 (11) | 87→100 (5) | 92→0 (1) |  |
| pass_rush_yds | 52→51 (354) | 57→55 (263) | 62→72 (170) | 67→59 (85) | 72→70 (60) | 77→70 (27) | 83→83 (6) | 86→100 (2) |  |  |
| pass_att | 52→55 (429) | 57→59 (247) | 62→63 (165) | 67→63 (83) | 72→71 (34) | 78→67 (9) |  |  |  |  |
| pass_cmp | 52→52 (347) | 57→62 (262) | 62→63 (193) | 67→64 (108) | 72→69 (35) | 77→65 (20) | 82→50 (2) |  |  |  |
| rush_att | 52→52 (1422) | 57→58 (728) | 62→63 (337) | 67→64 (162) | 72→67 (43) | 77→89 (18) | 82→50 (2) | 88→0 (1) |  |  |
| pass_tds | 53→59 (165) | 58→59 (186) | 62→61 (194) | 67→67 (135) | 72→80 (128) | 77→75 (101) | 82→86 (44) | 87→67 (12) | 91→100 (2) |  |

### 2026 pre-holdout

| market | 50-55 | 55-60 | 60-65 | 65-70 | 70-75 | 75-80 | 80-85 | 85-90 | 90-95 | 95-100 |
|---|---|---|---|---|---|---|---|---|---|---|
| pass_yds | 52→58 (101) | 58→56 (97) | 62→55 (49) | 67→28 (18) | 71→100 (6) | 77→100 (4) |  | 86→100 (1) |  |  |
| rush_yds | 52→53 (294) | 57→61 (227) | 62→70 (142) | 67→69 (80) | 73→73 (41) | 77→69 (16) | 81→100 (5) | 86→100 (1) |  |  |
| rec_yds | 53→57 (266) | 57→60 (291) | 62→57 (244) | 67→67 (121) | 72→68 (40) | 77→62 (16) | 81→100 (2) |  |  |  |
| receptions | 52→53 (275) | 58→55 (292) | 62→61 (305) | 67→72 (68) | 73→71 (21) | 76→75 (16) | 81→67 (3) |  |  |  |
| rush_rec_yds | 52→57 (227) | 57→57 (162) | 63→70 (109) | 67→69 (45) | 72→86 (28) | 78→83 (6) | 82→100 (3) | 86→100 (1) |  |  |
| pass_rush_yds | 53→54 (92) | 58→58 (64) | 63→60 (73) | 67→68 (31) | 72→75 (8) | 78→100 (6) | 81→100 (1) | 85→100 (1) |  |  |
| pass_att | 53→61 (80) | 57→63 (89) | 63→58 (55) | 67→66 (35) | 72→77 (13) | 76→67 (3) | 81→100 (1) |  |  |  |
| pass_cmp | 52→51 (105) | 57→61 (83) | 62→70 (47) | 68→74 (27) | 73→73 (11) | 78→67 (3) |  |  |  |  |
| rush_att | 53→53 (404) | 57→51 (254) | 62→74 (104) | 67→76 (33) | 71→50 (6) | 76→33 (3) | 84→0 (1) | 86→100 (1) |  |  |
| pass_tds | 53→49 (65) | 58→62 (53) | 63→53 (58) | 68→67 (48) | 73→66 (29) | 77→79 (19) | 81→100 (4) |  |  |  |

### 2026 held-out

| market | 50-55 | 55-60 | 60-65 | 65-70 | 70-75 | 75-80 | 80-85 | 85-90 | 90-95 | 95-100 |
|---|---|---|---|---|---|---|---|---|---|---|
| pass_yds | 52→48 (176) | 57→48 (130) | 62→61 (83) | 67→68 (38) | 72→67 (18) | 80→100 (1) | 80→100 (2) |  |  |  |
| rush_yds | 52→58 (419) | 57→60 (381) | 62→62 (264) | 67→66 (148) | 72→79 (75) | 77→85 (33) | 82→88 (8) | 85→0 (1) |  |  |
| rec_yds | 53→53 (532) | 57→61 (629) | 62→63 (359) | 67→64 (157) | 72→76 (63) | 78→67 (30) | 82→88 (8) | 86→100 (1) |  |  |
| receptions | 52→49 (582) | 58→58 (559) | 62→64 (420) | 67→61 (170) | 72→64 (42) | 77→60 (5) | 82→100 (1) |  |  |  |
| rush_rec_yds | 53→47 (302) | 57→58 (255) | 62→63 (185) | 67→67 (139) | 72→75 (55) | 77→78 (23) | 82→70 (10) | 86→0 (1) |  |  |
| pass_rush_yds | 53→52 (161) | 57→54 (113) | 62→52 (94) | 67→70 (47) | 72→73 (22) | 77→62 (8) | 81→100 (3) |  |  |  |
| pass_att | 52→56 (153) | 57→54 (131) | 63→57 (72) | 67→70 (67) | 72→50 (18) | 77→43 (7) |  |  |  |  |
| pass_cmp | 52→55 (172) | 57→56 (117) | 62→58 (77) | 67→69 (54) | 72→58 (24) | 76→75 (4) |  |  |  |  |
| rush_att | 52→49 (553) | 57→58 (442) | 62→75 (190) | 67→67 (83) | 72→77 (47) | 77→83 (12) | 81→50 (2) |  |  |  |
| pass_tds | 53→51 (83) | 58→46 (93) | 62→63 (92) | 67→67 (85) | 72→74 (57) | 77→72 (29) | 81→78 (9) |  |  |  |

Cell = mean predicted P(lean) → observed hit rate (rows).

## What each term is worth (2025 window, MAE with one term switched off)

| market | model | no opponent factor | no market factor | no blowout share term | no pass-rate script |
|---|---|---|---|---|---|
| pass_yds | 68.193 | 68.839 | 68.584 | 68.409 | 68.131 |
| rush_yds | 27.987 | 28.361 | 28.092 | 27.950 | 28.090 |
| rec_yds | 24.186 | 24.265 | 24.204 | 24.178 | 24.206 |
| receptions | 1.578 | 1.578 | 1.577 | 1.577 | 1.583 |
| rush_rec_yds | 32.441 | 32.878 | 32.603 | 32.379 | 32.532 |
| pass_rush_yds | 72.879 | 74.085 | 72.816 | 73.274 | 72.929 |
| pass_att | 7.607 | 7.607 | 7.607 | 7.646 | 7.679 |
| pass_cmp | 5.087 | 5.087 | 5.088 | 5.106 | 5.119 |
| rush_att | 3.986 | 3.986 | 3.986 | 3.992 | 4.004 |
| pass_tds | 0.924 | 0.926 | 0.933 | 0.924 | 0.920 |

Switched-off variants rescale the same median by the mean's change (a diagnostic, not a refit).

## By role (the role groups are fitted on their own: quarterbacks' rushing — sacks included — and backs' receiving)

| market | window | role | n | MAE model | MAE recent | hit model (b) | hit L10 (b) | slope (b) |
|---|---|---|---|---|---|---|---|---|
| rush_yds | 2025 | QB | 742 | 24.228 | 25.042 | 56.4% | 52.9% | 1.112 |
| rush_yds | 2025 | RB | 1,971 | 29.402 | 31.019 | 60.0% | 55.1% | 0.938 |
| rush_yds | 2026 pre-holdout | QB | 225 | 25.422 | 26.421 | 61.0% | 53.8% | 0.677 |
| rush_yds | 2026 pre-holdout | RB | 581 | 29.338 | 31.764 | 63.8% | 49.0% | 1.627 |
| rush_yds | 2026 held-out | QB | 359 | 25.679 | 27.435 | 61.6% | 54.4% | 1.176 |
| rush_yds | 2026 held-out | RB | 970 | 28.800 | 30.707 | 62.7% | 56.7% | 0.904 |
| rush_att | 2025 | QB | 742 | 3.435 | 3.520 | 53.4% | 46.8% | 0.272 |
| rush_att | 2025 | RB | 1,971 | 4.193 | 4.306 | 57.3% | 48.9% | 1.009 |
| rush_att | 2026 pre-holdout | QB | 225 | 3.328 | 3.634 | 54.0% | 47.7% | 1.363 |
| rush_att | 2026 pre-holdout | RB | 581 | 4.336 | 4.577 | 57.1% | 47.6% | 0.918 |
| rush_att | 2026 held-out | QB | 359 | 3.782 | 3.922 | 55.4% | 55.0% | 1.335 |
| rush_att | 2026 held-out | RB | 970 | 4.104 | 4.377 | 60.1% | 49.5% | 1.240 |
| rec_yds | 2025 | RB | 514 | 13.798 | 15.867 | 68.6% | 57.1% | 0.583 |
| rec_yds | 2025 | WR | 3,437 | 25.740 | 27.062 | 58.7% | 51.1% | 0.668 |
| rec_yds | 2026 pre-holdout | RB | 112 | 15.034 | 15.850 | 60.0% | 61.1% | 1.078 |
| rec_yds | 2026 pre-holdout | WR | 868 | 26.379 | 27.260 | 60.1% | 54.9% | 1.247 |
| rec_yds | 2026 held-out | RB | 170 | 15.287 | 17.346 | 66.0% | 61.0% | 1.021 |
| rec_yds | 2026 held-out | WR | 1,609 | 24.063 | 25.184 | 59.8% | 56.5% | 0.788 |
| receptions | 2025 | RB | 514 | 1.394 | 1.518 | 66.3% | 56.2% | 0.013 |
| receptions | 2025 | WR | 3,437 | 1.606 | 1.648 | 58.2% | 54.5% | 0.595 |
| receptions | 2026 pre-holdout | RB | 112 | 1.486 | 1.563 | 63.3% | 51.1% | 1.366 |
| receptions | 2026 pre-holdout | WR | 868 | 1.656 | 1.704 | 57.7% | 54.7% | 1.347 |
| receptions | 2026 held-out | RB | 170 | 1.530 | 1.581 | 62.1% | 60.6% | 0.621 |
| receptions | 2026 held-out | WR | 1,609 | 1.556 | 1.595 | 56.4% | 56.1% | 0.392 |

## The fitted parameters, as the walk-forward refitted them (every 4th refit)

| refit | script σ · pass-rate mult win big / close / lose close / big | w_pace | w_score | elasticity ypa / ypc | share blowout fav starter (ds / cs / rs) | k pass_yds / rush_yds / rec_yds |
|---|---|---|---|---|---|---|
| 2025-08-23 | 16.0 · 0.86 / 0.96 / 1.04 / 1.12 | — | — | — / — | -0.006 / -0.006 / -0.006 | 1.0 / 1.0 / 1.0 |
| 2025-09-18 | 16.0 · 0.86 / 0.96 / 1.04 / 1.12 | — | — | — / — | -0.006 / -0.006 / -0.006 | 1.0 / 1.0 / 1.0 |
| 2025-10-14 | 15.29 · 0.929 / 0.95 / 1.061 / 1.058 | 0.151 | 1.0 | 0.372 / 0.529 | -0.00286 / -0.00813 / -0.0002 | 1.0 / 0.7296 / 0.5782 |
| 2025-11-11 | 15.11 · 0.91 / 0.948 / 1.066 / 1.072 | 0.16 | 1.0 | 0.358 / 0.464 | -0.00307 / -0.00925 / -0.00188 | 0.8897 / 0.8899 / 0.7901 |
| 2025-12-13 | 15.08 · 0.899 / 0.942 / 1.075 / 1.08 | 0.154 | 1.0 | 0.343 / 0.455 | -0.00371 / -0.00903 / -0.00208 | 0.897 / 0.9735 / 0.967 |
| 2026-01-08 | 15.02 · 0.898 / 0.942 / 1.075 / 1.08 | 0.158 | 1.0 | 0.334 / 0.444 | -0.00386 / -0.0091 / -0.00207 | 0.8868 / 0.9579 / 0.9716 |
| 2026-09-07 | 15.03 · 0.897 / 0.942 / 1.076 / 1.081 | 0.158 | 1.0 | 0.335 / 0.444 | -0.00392 / -0.0092 / -0.00213 | 0.8899 / 0.9492 / 0.9771 |
| 2026-10-06 | 14.97 · 0.907 / 0.939 / 1.076 / 1.075 | 0.137 | 1.0 | 0.347 / 0.437 | -0.00414 / -0.00796 / -0.00414 | 0.8844 / 0.9436 / 0.9791 |
| 2026-11-22 | 14.97 · 0.889 / 0.94 / 1.082 / 1.082 | 0.139 | 1.0 | 0.338 / 0.43 | -0.00375 / -0.00798 / -0.00303 | 0.7885 / 1.0572 / 0.9867 |

### The final fit (all data through 2026-11-21) — what `params.json` ships

| market | variance a · μ + b · μ² + c · μ²/n | calibration k (rows) | mean bias (rows) | shape bands |
|---|---|---|---|---|
| pass_yds | 0.0500 / 0.0000 / 0.0355 / 6601.8363 | 0.7885 (3990) | 1.0 (1698) | 3 |
| rush_yds | 13.6947 / 0.0747 / 0.1485 / 493.5176 | 1.0572 (8176) | 1.0488 (3536) | 4 |
| rec_yds | 19.0963 / 0.0219 / 0.1698 / 169.3695 | 0.9867 (13328) | 1.0186 (5942) | 4 |
| receptions | 1.1931 / 0.0000 / 0.0450 / 0.0000 | 0.9697 (7736) | 1.0205 (5942) | 4 |
| rush_rec_yds | 12.9781 / 0.0873 / 0.0000 / 631.4853 | 1.0106 (8263) | 1.0485 (3536) | 4 |
| pass_rush_yds | 0.0500 / 0.0000 / 0.0000 / 7821.1133 | 0.8839 (3982) | 0.9968 (1698) | 3 |
| pass_att | 0.0500 / 0.0000 / 0.0411 / 85.5414 | 0.9638 (3296) | 1.014 (1698) | 3 |
| pass_cmp | 0.0500 / 0.0000 / 0.0104 / 39.8697 | 0.9338 (3020) | 1.0051 (1698) | 3 |
| rush_att | 1.4004 / 0.0000 / 0.0914 / 12.1671 | 1.1665 (6177) | 1.0281 (3536) | 4 |
| pass_tds | 0.9316 / 0.0000 / 0.0000 / 0.0000 | 1.0251 (1990) | 1.013 (1698) | NB |

Rate shrinkage K (final): {'cmp': {'all': 151.0, 'QB': 151.0}, 'ypa': {'all': 146.6, 'QB': 146.6}, 'tdr': {'all': 243.6, 'QB': 243.6}, 'ypc': {'all': 108.7, 'QB': 29.5, 'RB': 141.8}, 'ypr': {'all': 29.4, 'WR': 21.7, 'RB': 59.7}}. Script (final): {'n': 3004, 'sigma': 14.97, 'pr': {'win_big': 0.889, 'win_close': 0.94, 'lose_close': 1.082, 'lose_big': 1.082}, 'plays': {'win_big': 1.008, 'win_close': 1.013, 'lose_close': 1.009, 'lose_big': 0.963}}. Market (final): {'w_pace': 0.139, 'w_score': 1.0, 'elastic': {'cmp': 0.141, 'ypa': 0.338, 'tdr': 0.979, 'ypc': 0.43, 'ypr': 0.196}, 'n': 2650}.

## Development log — every change, made on the 2025 window before any 2026 row was scored

1. **Share shrinkage** — a fringe share prior worth one game (the NFL's, built for 17-game seasons) pulled every evaluated player's share 7-12% below his own while the team volume was unbiased to 1% (quarterbacks' attempt share 0.908 -> 0.796, actual 0.911). Now: the role's mean share worth 0.3 game.
2. **Role groups** — quarterbacks' rushing (sacks included) and backs' rushing shared one variance, shape and calibration; the quarterbacks' calibration slope read 0.13 against the backs' 0.92, and backs' receiving ran 15% above outcomes. Now each group (rush|qb, receiving|rb) has its own variance, shape, bias and calibration.
3. **Recent form** — team completions regressed on the model and the last three games: 0.69 x model + 0.30 x recent. Now team pass attempts, rushes and completions, and each share kind per role, are blended toward their recent values by weights fitted walk-forward (fitted 0.11-0.26 for team volume; receivers' share blend fitted to ~0).
4. **Rate shrinkage per role** — one method-of-moments K for yards per carry pooled over roles (~109 carries, set by the backs) dragged scramblers toward the quarterback mean. Now K per role (quarterbacks ~20 carries).
5. **Distribution** — a noise floor d in the variance function (a pocket passer's sack-and-scramble noise does not shrink with his mean); one shape band per 500 rows (one band had put scramblers' median 24% under their mean); receptions moved to the measured shape because of the invisible zero (receivers projected for 2-3 catches show a 0 in 6% of rows against the negative binomial's 14%).
6. **Negative yards** — the shape lumped negative yards at 0, so P(over -1.5) was exactly 1 for pocket passers with a negative recent average — the main cause of the quarterbacks' rushing miscalibration. Negative outcomes are now carried; proxy lines are floored at 0.5 (no book posts lower).
7. **Own-history blend** — regressed on the projection and the player's own averages, outcomes put no weight on the averages for backs' rushing (0.99 x projection) but real weight for receivers' catches (0.32 / 0.31 / 0.19) and quarterbacks' completions. Now each component is blended toward his recent and season averages by weights fitted walk-forward per market and role group; combos sum the blended components.
8. **Distribution population** — variance and shape fitted on the priced population once it has 600 rows (the relaxed rows had made receivers' shape too symmetric: median 13% high, mean right).
9. **Calibration per lean side** — receivers' OVER leans claimed ~55% and hit 47-51% while their UNDER leans were calibrated (the nfl/dist2.py finding); one slope per side (weak prior) keeps the projection-lean agreement. It did not repair the receivers: their OVER leans hit under 50%, which no confidence map can fix.

The 2025 window is therefore in-sample for these design choices (slightly optimistic). Every fitted parameter was still fitted walk-forward; the 2026 weeks (pre-holdout and held-out) were scored once the design was fixed, and nothing changed after.

## Full runs

- **v1 = this model** — report_v1_pooled_calibration.md / metrics_v1_pooled_calibration.json are byte copies of the FIRST full run (the first time any 2026 row was scored). Nothing in the model changed after it; this report adds only the calibration slopes' bootstrap standard errors, so every number and verdict matches. The 'pooled_calibration' in the file names is a naming slip: that run already used one slope per lean side.

| market | v1 overall (strict · min) | this run (strict · min) |
|---|---|---|
| pass_yds | FAIL · PASS | **FAIL** · PASS |
| rush_yds | PASS · PASS | **PASS** · PASS |
| rec_yds | FAIL · FAIL | **FAIL** · FAIL |
| receptions | FAIL · FAIL | **FAIL** · FAIL |
| rush_rec_yds | PASS · PASS | **PASS** · PASS |
| pass_rush_yds | FAIL · PASS | **FAIL** · PASS |
| pass_att | FAIL · FAIL | **FAIL** · FAIL |
| pass_cmp | FAIL · PASS | **FAIL** · PASS |
| rush_att | FAIL · PASS | **FAIL** · PASS |
| pass_tds | FAIL · FAIL | **FAIL** · FAIL |

## Definitions and caveats

- FBS v FBS games only: games against FCS opponents are in no sample, rating, team volume or row.
- Evaluated player-games: he appeared in the game's box (any category; absent = a void, like a DNP), with ≥4 prior FBS games this season and the market's volume floor per game over them: ≥10 pass attempts (pass_yds, pass_att, pass_cmp, pass_tds, pass_rush_yds), ≥5 carries (rush_yds, rush_att; rush_rec_yds for non-quarterbacks), ≥2 receptions (rec_yds, receptions). Windows: 2025 from 2025-10-01 (September is logged for the fits only); 2026 pre-holdout to 2026-10-24; 2026 held-out from 2026-10-25.
- THE INVISIBLE ZERO flatters every receiving number here: ESPN's box lists a receiver only when he caught something (or did something else), so a game he played and caught nothing is neither in his sample nor an evaluation row. Model and baselines are scored on the same rows, so the comparison is fair; the absolute hit rates and the OVER side are flattered for a book line, which settles that game at 0.
- Baselines read the same FBS games: the recent average = the last 10 games (this season and last) when he has ten, else the last 5 (4 at four games) — college players seldom have ten; the share of rows with a true L10 window is in each table. Season average = this season to date.
- Proxy lines = floor(x) + 0.5 at three rules (no pushes). No real captured college lines exist in this worktree (book_line_moves is in the production database): the INTERFACE 2b comparison is still owed.
- Projection = the median of the projected distribution (the fair line); MAE favours a median, RMSE a mean — the model's mean is in metrics.json (mae_model_mean, rmse_model_mean).
- Walk-forward: every fitted parameter was refitted on the first game date of each week on rows before it; the held-out weeks used the parameters fitted before them, frozen.
- Calibration slope = the logistic slope of the outcome (over) on logit(calibrated P(over)); 1 is perfect, below 1 over-confident. The calibration map was fitted on the evaluated rows at all three line rules pooled (a row whose lines coincide counts once). Brier compares calibrated P(over) with the L10 over-rate.
- Lines: 2026 games carry ESPN's DraftKings line (pickcenter); 2025 games' pickcenter is empty, so their line is the core API's pre-game ESPN BET line (the in-game 'Live Odds' provider is never read).
- Out of scope: quarterback injuries and depth changes (books post only active players; a promoted backup is priced on his backup share until his starts enter the sample).
- Calibration slopes carry a bootstrap standard error (100 resamples of the window's rows). At a few hundred rows — the quarterback markets in the held-out weeks have 448 — it is ±0.2-0.3, so the 0.8-1.25 band is decided by sampling noise as much as by the model there; the 2026 pre-holdout split runs under-confident (slopes > 1) where the held-out weeks run over-confident, and slopes by games-played bucket show no consistent pattern to model.
- FBS membership is per game, from the conference ids ESPN's board carries that season. Two programs ESPN listed on the 2025 FBS board under FCS conference ids (12-13 games each) are treated as FCS that season.
- Confidence is calibrated with one slope per lean side (model.calibration_k); the lean and the projection never move. The own-history blend and the recent-form blends are fitted walk-forward like every other parameter (see the development log).
- Store: {'dates': 251, 'games': 1780, 'team_games': 3560, 'player_games': 123358, 'players': 18330, 'teams': 244}.

