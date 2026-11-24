# NHL projection model — walk-forward backtest (nhl-2026.11.24-v1)

Run 2026-11-24T14:42:32 on 1,696 finished regular-season games (2025-10-07 to 2026-11-23): 61,053 skater-games and 3,577 goalie appearances. docs/models/INTERFACE.md; the protocol is in backend/nhl/backtest.py's docstring and was fixed before any result was read.

## Verdict per market

PASS needs all four criteria — MAE below the L10 average's, hit rate above the L10 lean's on the rows where the L10 leans, calibration slope 0.8–1.25, Brier no worse than the L10 over-rate's — on the full backtest AND on the held-out last month. Markets are never pooled.

- **shots: PASS**
- **goals: PASS**
- **hockey_assists: PASS**
- **hockey_points: PASS**
- **blocked_shots: PASS**
- **hits: PASS**
- **saves: PASS**

Read the verdicts with the context section: the margins are at proxy lines built from the L10 average, which flatter any model that regresses to a longer mean, and for goals and assists the model's lean at 0.5 is the naive UNDER for almost every skater — their pass is a handful of disagreements, and their value is the calibrated probability, not the lean.

## Results

### Full backtest (2025-11-15 to 2026-11-23, walk-forward)

| market | n | MAE model | MAE L10 avg | MAE season avg | hit model (same rows) | hit L10 lean | n L10 lean | cal slope | Brier model | Brier L10 | verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| shots | 48,136 | 1.008 | 1.057 | 1.042 | 62.8% | 59.4% | 36,211 | 0.98 | 0.2277 | 0.2464 | pass |
| goals | 48,136 | 0.231 | 0.273 | 0.273 | 85.0% | 84.5% | 46,619 | 0.99 | 0.1221 | 0.1332 | pass |
| hockey_assists | 48,136 | 0.362 | 0.407 | 0.408 | 77.2% | 76.3% | 44,664 | 1.02 | 0.1706 | 0.1856 | pass |
| hockey_points | 48,136 | 0.499 | 0.538 | 0.535 | 71.0% | 69.5% | 42,168 | 1.03 | 0.1994 | 0.2169 | pass |
| blocked_shots | 48,136 | 0.686 | 0.728 | 0.728 | 65.7% | 63.1% | 39,141 | 1.01 | 0.2212 | 0.2403 | pass |
| hits | 48,136 | 0.834 | 0.871 | 0.873 | 65.3% | 63.0% | 38,441 | 0.92 | 0.2228 | 0.2384 | pass |
| saves | 2,495 | 5.200 | 5.638 | 5.603 | 63.8% | 50.7% | 1,479 | 1.14 | 0.2236 | 0.2589 | pass |

### Held-out last month (2026-10-24 to 2026-11-23)

| market | n | MAE model | MAE L10 avg | MAE season avg | hit model (same rows) | hit L10 lean | n L10 lean | cal slope | Brier model | Brier L10 | verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| shots | 7,528 | 0.996 | 1.049 | 1.040 | 64.1% | 61.3% | 5,713 | 1.06 | 0.2243 | 0.2426 | pass |
| goals | 7,528 | 0.235 | 0.278 | 0.276 | 84.7% | 84.1% | 7,296 | 0.96 | 0.1240 | 0.1352 | pass |
| hockey_assists | 7,528 | 0.367 | 0.407 | 0.407 | 77.1% | 76.4% | 6,964 | 1.08 | 0.1709 | 0.1836 | pass |
| hockey_points | 7,528 | 0.503 | 0.541 | 0.536 | 71.2% | 70.0% | 6,561 | 1.08 | 0.1985 | 0.2159 | pass |
| blocked_shots | 7,528 | 0.681 | 0.729 | 0.725 | 65.6% | 63.0% | 6,085 | 1.03 | 0.2200 | 0.2406 | pass |
| hits | 7,528 | 0.865 | 0.901 | 0.902 | 64.6% | 62.2% | 5,971 | 0.96 | 0.2241 | 0.2401 | pass |
| saves | 397 | 5.034 | 5.458 | 5.458 | 67.1% | 48.6% | 216 | 1.08 | 0.2219 | 0.2606 | pass |

### 2026-27 to date (out of sample for the structural constants fitted on 2025-26; the season discount was fitted on its rows before 10-24; information)

| market | n | MAE model | MAE L10 avg | MAE season avg | hit model (same rows) | hit L10 lean | n L10 lean | cal slope | Brier model | Brier L10 | verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| shots | 13,089 | 0.995 | 1.046 | 1.066 | 63.2% | 59.9% | 9,823 | 1.00 | 0.2266 | 0.2456 | pass |
| goals | 13,089 | 0.234 | 0.277 | 0.278 | 84.9% | 84.4% | 12,678 | 0.98 | 0.1225 | 0.1337 | pass |
| hockey_assists | 13,089 | 0.365 | 0.410 | 0.412 | 77.2% | 76.3% | 12,083 | 1.05 | 0.1710 | 0.1860 | pass |
| hockey_points | 13,089 | 0.503 | 0.544 | 0.547 | 71.1% | 69.7% | 11,354 | 1.07 | 0.1990 | 0.2170 | pass |
| blocked_shots | 13,089 | 0.684 | 0.727 | 0.739 | 65.6% | 63.4% | 10,672 | 1.07 | 0.2198 | 0.2389 | pass |
| hits | 13,089 | 0.869 | 0.904 | 0.933 | 64.2% | 61.6% | 10,474 | 0.98 | 0.2249 | 0.2419 | pass |
| saves | 692 | 5.002 | 5.467 | 5.724 | 66.8% | 49.5% | 400 | 1.08 | 0.2191 | 0.2604 | pass |

### 2025-26 (the window the structural constants were fitted on; information)

| market | n | MAE model | MAE L10 avg | MAE season avg | hit model (same rows) | hit L10 lean | n L10 lean | cal slope | Brier model | Brier L10 | verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| shots | 35,047 | 1.013 | 1.062 | 1.033 | 62.6% | 59.3% | 26,388 | 0.98 | 0.2281 | 0.2467 | pass |
| goals | 35,047 | 0.229 | 0.272 | 0.272 | 85.0% | 84.5% | 33,941 | 1.00 | 0.1219 | 0.1330 | pass |
| hockey_assists | 35,047 | 0.361 | 0.406 | 0.406 | 77.2% | 76.3% | 32,581 | 1.00 | 0.1705 | 0.1855 | pass |
| hockey_points | 35,047 | 0.498 | 0.536 | 0.531 | 71.0% | 69.5% | 30,814 | 1.02 | 0.1996 | 0.2169 | pass |
| blocked_shots | 35,047 | 0.687 | 0.729 | 0.723 | 65.7% | 63.0% | 28,469 | 0.99 | 0.2217 | 0.2408 | pass |
| hits | 35,047 | 0.821 | 0.859 | 0.850 | 65.6% | 63.5% | 27,967 | 0.90 | 0.2219 | 0.2371 | pass |
| saves | 1,803 | 5.276 | 5.703 | 5.556 | 62.7% | 51.2% | 1,079 | 1.17 | 0.2253 | 0.2583 | pass |

Projection = the published number, the continuous (mid-p) median of the projected distribution. Season avg = the season to date (last season's for a player's first game of a season). Hit rates are at proxy lines floor(L10 avg)+0.5; 'same rows' = the rows where the L10 leans (ties are no lean).

### Error detail (full backtest)

| market | RMSE model | RMSE L10 avg | RMSE season | MAE L10 median | RMSE of the mean | mean actual − mean projected | over rate at proxy | model OVER share | disagreements (model hit) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| shots | 1.331 | 1.369 | 1.350 | 1.048 | 1.318 | -0.013 | 43.1% | 32.7% | 8,667 (57.0%) |
| goals | 0.430 | 0.440 | 0.433 | 0.188 | 0.421 | 0.001 | 15.5% | 0.1% | 664 (66.9%) |
| hockey_assists | 0.562 | 0.570 | 0.562 | 0.313 | 0.548 | 0.003 | 23.9% | 1.4% | 2,193 (59.0%) |
| hockey_points | 0.707 | 0.717 | 0.708 | 0.465 | 0.690 | 0.004 | 31.6% | 10.2% | 4,292 (57.1%) |
| blocked_shots | 0.941 | 0.961 | 0.951 | 0.680 | 0.925 | -0.012 | 37.8% | 13.1% | 6,154 (58.2%) |
| hits | 1.172 | 1.185 | 1.179 | 0.836 | 1.152 | 0.007 | 38.9% | 19.3% | 6,181 (57.1%) |
| saves | 6.712 | 7.237 | 7.214 | 5.742 | 6.712 | 0.102 | 51.9% | 52.9% | 620 (65.6%) |

The median minimises absolute error and the mean squared error, so for the low counts (goals, assists, points) the MAE comparison favours a median and the RMSE comparison favours an average: both are shown. Against the L10 MEDIAN (the feed shows members avg10 and median10) the published projection loses on MAE wherever the 'MAE L10 median' column is below 'MAE model' — for goals, whose L10 median is 0 for nearly everyone, predicting 0 minimises absolute error. The like-for-like check of the model's information is the RMSE of its mean against the L10 average's RMSE.

### Context — information, not the pass rule (full backtest)

Proxy lines are the L10 average, so they carry the L10's noise, and a model that regresses toward a longer mean beats a noisy line by more than it would beat a book's. Two references: the naive UNDER (these lines sit above the median of a right-skewed count) and a less noisy line, floor(season-to-date average) + 0.5.

| market | over rate at proxy | always UNDER (same rows) | model (same rows) | L10 lean | season-avg line: model / L10 lean / always UNDER (n L10 lean) |
|---|---:|---:|---:|---:|---|
| shots | 43.1% | 58.1% | 62.8% | 59.4% | 61.7% / 59.1% / 57.8% (38,242) |
| goals | 15.5% | 85.0% | 85.0% | 84.5% | 85.0% / 84.5% / 85.0% (46,647) |
| hockey_assists | 23.9% | 77.1% | 77.2% | 76.3% | 77.0% / 76.1% / 76.9% (44,730) |
| hockey_points | 31.6% | 69.9% | 71.0% | 69.5% | 70.2% / 68.7% / 68.9% (42,461) |
| blocked_shots | 37.8% | 63.6% | 65.7% | 63.1% | 64.7% / 62.2% / 63.1% (40,085) |
| hits | 38.9% | 62.9% | 65.3% | 63.0% | 64.4% / 62.7% / 62.5% (40,192) |
| saves | 51.9% | 47.9% | 63.8% | 50.7% | 61.8% / 50.9% / 48.4% (1,724) |

Saves against a starts-only L10 (full backtest; members' L10 counts relief outings, which drag their line down): MAE model 5.200 vs starts-only L10 average 5.574; at floor(starts-only L10)+0.5 the model hit 62.8% vs the starts-only L10 lean 48.9% (n 1,477).

Saves against a starts-only L10 (held-out month; members' L10 counts relief outings, which drag their line down): MAE model 5.034 vs starts-only L10 average 5.279; at floor(starts-only L10)+0.5 the model hit 61.7% vs the starts-only L10 lean 45.8% (n 214).

### Coherence: the mean by producer tier (full backtest)

Within tiers of the player's own season-to-date average: mean projected → mean actual (actual / projected). A shrinkage target that is too coarse drags stars down and depth players up.

| market | bottom 40% | middle 40% | top 20% (80–95th) | top 5% |
|---|---|---|---|---|
| shots | 1.021 → 1.001 (0.98) | 1.644 → 1.631 (0.99) | 2.377 → 2.360 (0.99) | 3.035 → 3.080 (1.01) |
| goals | 0.087 → 0.085 (0.98) | 0.180 → 0.186 (1.03) | 0.311 → 0.312 (1.00) | 0.409 → 0.394 (0.96) |
| hockey_assists | 0.180 → 0.180 (1.00) | 0.300 → 0.296 (0.99) | 0.475 → 0.484 (1.02) | 0.654 → 0.710 (1.08) |
| hockey_points | 0.267 → 0.256 (0.96) | 0.479 → 0.482 (1.01) | 0.775 → 0.811 (1.05) | 1.068 → 1.102 (1.03) |
| blocked_shots | 0.429 → 0.419 (0.98) | 0.783 → 0.772 (0.99) | 1.456 → 1.431 (0.98) | 1.849 → 1.862 (1.01) |
| hits | 0.489 → 0.486 (0.99) | 1.180 → 1.175 (1.00) | 2.104 → 2.149 (1.02) | 3.176 → 3.254 (1.02) |
| saves | 22.841 → 23.106 (1.01) | 24.332 → 24.381 (1.00) | 25.132 → 24.552 (0.98) | 25.197 → 25.296 (1.00) |

### Reliability, held-out month (calibrated P(lean), 5-point bins: n / stated / hit)

- shots: 50-55: 1650 / 52.5 / 52.7; 55-60: 1597 / 57.5 / 58.4; 60-65: 1531 / 62.5 / 63.9; 65-70: 1234 / 67.3 / 67.4; 70-75: 836 / 72.3 / 75.1; 75-80: 467 / 77.1 / 78.6; 80-85: 178 / 81.9 / 80.3; 85-90: 33 / 86.7 / 87.9; 90-95: 2 / 91.3 / 100.0
- goals: 50-55: 25 / 53.1 / 56.0; 55-60: 79 / 58.0 / 58.2; 60-65: 191 / 62.7 / 61.3; 65-70: 341 / 67.8 / 69.8; 70-75: 626 / 72.6 / 71.2; 75-80: 955 / 77.6 / 77.7; 80-85: 1222 / 82.6 / 82.3; 85-90: 1459 / 87.5 / 87.8; 90-95: 1851 / 92.7 / 92.5; 95-100: 779 / 96.0 / 95.3
- hockey_assists: 50-55: 318 / 52.5 / 54.4; 55-60: 351 / 57.5 / 49.0; 60-65: 457 / 62.8 / 60.0; 65-70: 686 / 67.5 / 68.4; 70-75: 1005 / 72.8 / 71.2; 75-80: 1515 / 77.5 / 78.9; 80-85: 1507 / 82.5 / 82.0; 85-90: 1362 / 87.4 / 87.2; 90-95: 323 / 91.4 / 91.6; 95-100: 4 / 96.1 / 50.0
- hockey_points: 50-55: 824 / 52.6 / 50.5; 55-60: 795 / 57.5 / 59.7; 60-65: 883 / 62.6 / 60.8; 65-70: 1087 / 67.6 / 67.5; 70-75: 1164 / 72.5 / 74.3; 75-80: 1231 / 77.6 / 76.7; 80-85: 1097 / 82.4 / 82.8; 85-90: 404 / 86.4 / 87.6; 90-95: 41 / 92.2 / 87.8; 95-100: 2 / 95.6 / 100.0
- blocked_shots: 50-55: 890 / 52.6 / 52.2; 55-60: 1325 / 57.7 / 55.0; 60-65: 1638 / 62.5 / 63.9; 65-70: 1669 / 67.4 / 67.3; 70-75: 1108 / 72.2 / 71.8; 75-80: 540 / 77.2 / 79.3; 80-85: 243 / 82.3 / 80.2; 85-90: 102 / 87.2 / 91.2; 90-95: 13 / 91.2 / 92.3
- hits: 50-55: 1391 / 52.6 / 51.1; 55-60: 1540 / 57.5 / 57.7; 60-65: 1386 / 62.4 / 60.6; 65-70: 1165 / 67.4 / 68.8; 70-75: 1047 / 72.3 / 72.3; 75-80: 615 / 77.3 / 73.5; 80-85: 284 / 81.9 / 84.9; 85-90: 69 / 86.7 / 75.4; 90-95: 31 / 92.3 / 83.9
- saves: 50-55: 89 / 52.5 / 56.2; 55-60: 96 / 57.7 / 66.7; 60-65: 59 / 62.1 / 52.5; 65-70: 57 / 67.1 / 66.7; 70-75: 53 / 72.6 / 75.5; 75-80: 26 / 77.2 / 73.1; 80-85: 12 / 82.7 / 91.7; 85-90: 1 / 89.9 / 100.0; 90-95: 4 / 91.6 / 100.0

### Reliability, full backtest

- shots: 50-55: 10669 / 52.5 / 52.4; 55-60: 10558 / 57.5 / 57.5; 60-65: 9597 / 62.5 / 62.0; 65-70: 7661 / 67.4 / 67.1; 70-75: 5395 / 72.3 / 72.5; 75-80: 2997 / 77.1 / 77.6; 80-85: 1039 / 81.9 / 82.3; 85-90: 213 / 86.7 / 83.6; 90-95: 7 / 91.1 / 100.0
- goals: 50-55: 132 / 52.8 / 51.5; 55-60: 389 / 58.3 / 55.3; 60-65: 1330 / 62.8 / 62.1; 65-70: 2465 / 67.8 / 69.0; 70-75: 4083 / 72.6 / 72.7; 75-80: 5548 / 77.7 / 77.5; 80-85: 7426 / 82.6 / 82.2; 85-90: 9534 / 87.6 / 87.4; 90-95: 12425 / 92.6 / 92.9; 95-100: 4804 / 96.2 / 95.9
- hockey_assists: 50-55: 1598 / 52.6 / 51.3; 55-60: 2379 / 57.7 / 56.5; 60-65: 3622 / 62.6 / 61.0; 65-70: 4652 / 67.6 / 67.5; 70-75: 6480 / 72.7 / 72.8; 75-80: 8845 / 77.6 / 78.2; 80-85: 10228 / 82.5 / 82.6; 85-90: 7751 / 87.4 / 87.0; 90-95: 2566 / 91.4 / 90.6; 95-100: 15 / 95.7 / 80.0
- hockey_points: 50-55: 5442 / 52.5 / 52.0; 55-60: 5581 / 57.5 / 57.5; 60-65: 5772 / 62.5 / 63.0; 65-70: 6470 / 67.6 / 68.3; 70-75: 7501 / 72.5 / 73.1; 75-80: 7765 / 77.5 / 78.2; 80-85: 7169 / 82.3 / 82.2; 85-90: 2226 / 86.5 / 86.0; 90-95: 208 / 91.6 / 88.5; 95-100: 2 / 95.6 / 100.0
- blocked_shots: 50-55: 6427 / 52.6 / 52.7; 55-60: 8737 / 57.6 / 57.4; 60-65: 10514 / 62.5 / 62.4; 65-70: 10374 / 67.4 / 68.2; 70-75: 6945 / 72.2 / 71.8; 75-80: 2817 / 77.1 / 77.7; 80-85: 1418 / 82.5 / 81.8; 85-90: 815 / 87.0 / 88.2; 90-95: 89 / 91.0 / 94.4
- hits: 50-55: 8735 / 52.5 / 53.5; 55-60: 9247 / 57.5 / 57.0; 60-65: 8654 / 62.5 / 61.6; 65-70: 7571 / 67.4 / 66.8; 70-75: 6241 / 72.4 / 71.2; 75-80: 4225 / 77.3 / 75.6; 80-85: 2439 / 82.2 / 81.2; 85-90: 755 / 86.9 / 82.5; 90-95: 241 / 92.3 / 91.7; 95-100: 28 / 95.7 / 85.7
- saves: 50-55: 679 / 52.6 / 51.4; 55-60: 592 / 57.5 / 63.5; 60-65: 462 / 62.3 / 60.0; 65-70: 319 / 67.4 / 71.5; 70-75: 214 / 72.4 / 78.5; 75-80: 136 / 77.2 / 82.4; 80-85: 67 / 82.5 / 77.6; 85-90: 15 / 87.6 / 80.0; 90-95: 11 / 91.9 / 90.9

## Real captured lines

Not graded in this run: book_line_moves is on the production results database (polling began 11/23, so at most one NHL slate overlaps the store). `py -3 -m nhl.backtest --lines-db URL` grades them; at that n they inform, not decide.

## The model's fitted constants

Structural (2025-26 rows): TOI half-life 4 games; opponent half-life 20 team games. Season-boundary discount 0.7 (last season's rate sums are multiplied by it at a player's first game of a new season; fitted on the 5,561 2026-27 skater rows before the held-out month — the only earlier rows that cross a season boundary; relative deviance gain by discount: {'1.0': 0.0, '0.7': 0.002024, '0.5': 0.000334, '0.3': -0.009685}).

- shots: rate half-life None games, shrinkage 240 min toward his role band (recent TOI), opponent k 5.0, home on
- hits: rate half-life 20 games, shrinkage 30 min toward his role band (recent TOI), opponent k 10.0, home on, arena factor off
- blocked_shots: rate half-life 40 games, shrinkage 240 min toward his role band (recent TOI), opponent k 10.0, home off, arena factor off
- hockey_assists: rate half-life None games, shrinkage 960 min toward his role band (recent TOI), opponent k 20.0, home on
- goals: shooting % half-life None games, shrinkage 200 shots toward his role band, finishing opponent k 80.0
- hockey_points: goals + assists; own-spread weight k None games
- saves: team half-life None, team / opponent k 10.0, save % half-life 40, save % shrinkage 500 shots, home on

Dispersion and calibration slope by block (each fitted on earlier rows only):

- shots: burn-in: d=1.138 k=1.0; 2025-11-15: d=1.138 k=1.005; 2025-12-01: d=1.13 k=1.011; 2026-01-01: d=1.135 k=0.985; 2026-02-01: d=1.133 k=0.983; 2026-03-01: d=1.131 k=0.977; 2026-04-01: d=1.115 k=0.988; 2026-05-01: d=1.114 k=0.984; 2026-10-24: d=1.112 k=0.978
- goals: burn-in: d=1.015 k=1.0; 2025-11-15: d=1.015 k=0.989; 2025-12-01: d=1.009 k=1.001; 2026-01-01: d=1.0 k=0.996; 2026-02-01: d=1.015 k=0.99; 2026-03-01: d=1.012 k=0.99; 2026-04-01: d=1.003 k=0.992; 2026-05-01: d=1.007 k=0.991; 2026-10-24: d=1.009 k=0.995
- hockey_assists: burn-in: d=1.005 k=1.0; 2025-11-15: d=1.005 k=0.995; 2025-12-01: d=1.007 k=1.014; 2026-01-01: d=1.022 k=1.014; 2026-02-01: d=1.016 k=1.001; 2026-03-01: d=1.014 k=1.005; 2026-04-01: d=1.011 k=1.007; 2026-05-01: d=1.008 k=1.002; 2026-10-24: d=1.008 k=1.003
- hockey_points: burn-in: d=1.016 k=1.0; 2025-11-15: d=1.016 k=0.97; 2025-12-01: d=1.009 k=1.003; 2026-01-01: d=1.013 k=0.994; 2026-02-01: d=1.018 k=0.988; 2026-03-01: d=1.017 k=0.995; 2026-04-01: d=1.014 k=1.002; 2026-05-01: d=1.014 k=0.999; 2026-10-24: d=1.014 k=1.002
- blocked_shots: burn-in: d=1.118 k=1.0; 2025-11-15: d=1.118 k=1.029; 2025-12-01: d=1.104 k=1.002; 2026-01-01: d=1.105 k=1.007; 2026-02-01: d=1.088 k=1.002; 2026-03-01: d=1.089 k=1.008; 2026-04-01: d=1.088 k=1.024; 2026-05-01: d=1.085 k=1.02; 2026-10-24: d=1.081 k=1.021
- hits: burn-in: d=1.251 k=1.0; 2025-11-15: d=1.251 k=1.148; 2025-12-01: d=1.209 k=1.071; 2026-01-01: d=1.173 k=1.008; 2026-02-01: d=1.164 k=0.995; 2026-03-01: d=1.162 k=0.995; 2026-04-01: d=1.157 k=0.972; 2026-05-01: d=1.161 k=0.982; 2026-10-24: d=1.165 k=0.974
- saves: burn-in: d=1.705 k=1.0; 2025-11-15: d=1.705 k=0.604; 2025-12-01: d=1.669 k=0.748; 2026-01-01: d=1.595 k=0.844; 2026-02-01: d=1.573 k=0.978; 2026-03-01: d=1.547 k=0.985; 2026-04-01: d=1.554 k=0.97; 2026-05-01: d=1.56 k=1.0; 2026-10-24: d=1.529 k=1.015

## Checks

- Arena factor persistence, hits: Oct–Dec 2025 vs Jan–Apr 2026 log-factor correlation -0.08 over 32 arenas (spread sd 0.021 / 0.018).
- Arena factor persistence, blocks: Oct–Dec 2025 vs Jan–Apr 2026 log-factor correlation -0.03 over 32 arenas (spread sd 0.021 / 0.021).
- hits arena factor on the 2025-26 rows (walk-forward factors): best deviance off 1.163537 vs on 1.16412 → not used.
- blocked_shots arena factor on the 2025-26 rows (walk-forward factors): best deviance off 1.092756 vs on 1.092898 → not used.
- shots home factor (venue-off fit): deviance off 1.235334 vs on 1.234703.
- hits home factor (venue-off fit): deviance off 1.163955 vs on 1.163537.
- blocked_shots home factor (venue-off fit): deviance off 1.092756 vs on 1.092764.
- hockey_assists home factor (venue-off fit): deviance off 0.785619 vs on 0.785549.
- saves (2025-26 rows): deviance 2.094282 with the fitted blend; 2.095539 with the league save % in place of his own; 2.266154 with league shots and save % (no team, opponent or goalie term). The shots-against terms carry the market; his own save % adds little.
- Production path: 767 held-out projections re-run through model.project() on a State rebuilt from the store (2026-10-24, 2026-11-08, 2026-11-23): 0 mismatches.

## Development notes (disclosed, because the held-out month was seen more than once)

The first run shrank every per-60 rate toward one F/D mean and passed all seven markets on every window. Its coherence table (2025-26 rows) showed the mean dragged toward the middle — points 8 % under for the 80–95th percentile of producers and 14 % over for the bottom 40 %; MacKinnon projected 1.13 points a game against a 1.5 average. Three structural changes followed, each motivated and fitted on rows BEFORE the held-out month, never on it: (1) the role-band shrinkage target for the per-60 rates, (2) the same for shooting %, both chosen per market by 2025-26 deviance; (3) the season-boundary discount, fitted on the 2026-27 rows before 10-24 because 2025-26 holds no season boundary. Every intermediate version also passed every criterion on the held-out month, so no verdict was moved by a change; the changes reduced the tier bias and nudged every error and hit rate in the model's favour by small margins. NOT FIXED: elite playmakers remain the least-fitted group — the top 5 % of assist producers run about 8 % above projection (coherence table), and MacKinnon still projects 1.17 points against DAL (assists shrunk toward the 20–22-minute band's 1.88 per 60 by 960 minutes, a 0.89 opponent factor, a TOI dip). The data has no power-play time, the role signal that would separate him from other 21-minute forwards.

## Scope and caveats

- Starter uncertainty (goalies), scratches and injuries are out of scope for the projection: the backtest scores games the player actually played, the population a posted prop settles on.
- Book lines: proxy lines only (see above). A book's line is far less noisy than an L10 average, so the hit-rate margins here are an upper bound on what the lean is worth against real lines; the probabilities (calibration, Brier) are the part that transfers.
- Goals and assists at 0.5: the model leans UNDER for almost every skater (see 'model OVER share'), as the probabilities say it should; their pass is the margin of a few disagreements. What those markets offer a member is the calibrated probability against the book's price, not the lean.
- Two seasons of data. The structural constants were fitted on 2025-26 and frozen, the season discount on the 2026-27 rows before 10-24; the held-out month is out of sample for every constant.
- Coherence, held-out month: the 80–95th percentile of producers (by season-to-date average, which in late October rests on 8–20 games) ran above projection on assists and points (see metrics.json tier_bias.holdout). The same tier on 2025-26 is within 5 %. Not tuned on; worth re-reading at the next monthly refit.
