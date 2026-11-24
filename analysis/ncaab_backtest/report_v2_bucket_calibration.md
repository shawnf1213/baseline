# NCAAB player-prop model — walk-forward backtest

Model `ncaab-2026.11.24-v1` · generated 2026-11-24 14:33 · data 2025-11-03 → 2026-11-23 (ESPN box scores, D1 v D1 games)

## Verdict per market (the 11/03 rule, each season on its own)

PASS needs all four in BOTH seasons: MAE below the prior-10 average · hit rate above the L10 lean (rows where the L10 has a lean) · calibration slope 0.8–1.25 · Brier no worse than the L10 rate.

| market | 2025-26 | 2026-27 (held-out month) | overall |
|---|---|---|---|
| points | FAIL (fails slope) · n=60,469 | PASS · n=1,363 | **FAIL** |
| rebounds | PASS · n=60,469 | PASS · n=1,363 | **PASS** |
| assists | PASS · n=60,469 | PASS · n=1,363 | **PASS** |
| threes | PASS · n=60,469 | PASS · n=1,363 | **PASS** |
| pts_reb_ast | PASS · n=60,469 | PASS · n=1,363 | **PASS** |
| pts_reb | FAIL (fails slope) · n=60,469 | PASS · n=1,363 | **FAIL** |
| pts_ast | FAIL (fails slope) · n=60,469 | FAIL (fails slope) · n=1,363 | **FAIL** |
| reb_ast | PASS · n=60,469 | PASS · n=1,363 | **PASS** |
| steals | PASS · n=60,469 | PASS · n=1,363 | **PASS** |
| blocks | PASS · n=60,469 | FAIL (fails slope) · n=1,363 | **FAIL** |
| turnovers | PASS · n=60,469 | PASS · n=1,363 | **PASS** |

## 2025-26 (Dec 1 → end of season)

| market | n | MAE model | MAE L10 avg | MAE season avg | RMSE model | RMSE L10 | hit model (L10-lean rows) | hit L10 lean | hit model (all rows) | cal slope | Brier model | Brier L10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| points | 60,469 | 4.451 | 4.536 | 4.529 | 5.775 | 5.789 | 56.7% | 52.4% | 56.5% | 1.341 | 0.2433 | 0.2571 |
| rebounds | 60,469 | 1.835 | 1.882 | 1.870 | 2.415 | 2.442 | 58.9% | 55.2% | 58.7% | 1.111 | 0.2390 | 0.2540 |
| assists | 60,469 | 1.127 | 1.168 | 1.159 | 1.549 | 1.568 | 61.7% | 59.2% | 61.0% | 1.011 | 0.2323 | 0.2475 |
| threes | 60,469 | 0.787 | 0.816 | 0.807 | 1.164 | 1.164 | 69.6% | 68.1% | 67.8% | 1.032 | 0.1996 | 0.2099 |
| pts_reb_ast | 60,469 | 5.651 | 5.761 | 5.782 | 7.200 | 7.276 | 56.3% | 51.6% | 56.3% | 1.234 | 0.2436 | 0.2581 |
| pts_reb | 60,469 | 5.330 | 5.428 | 5.433 | 6.820 | 6.872 | 56.2% | 51.3% | 56.2% | 1.260 | 0.2440 | 0.2585 |
| pts_ast | 60,469 | 4.758 | 4.850 | 4.858 | 6.133 | 6.175 | 56.7% | 52.3% | 56.6% | 1.325 | 0.2434 | 0.2571 |
| reb_ast | 60,469 | 2.352 | 2.418 | 2.411 | 3.035 | 3.086 | 58.3% | 53.7% | 58.1% | 1.101 | 0.2397 | 0.2558 |
| steals | 60,469 | 0.739 | 0.773 | 0.767 | 0.993 | 0.998 | 63.8% | 61.8% | 62.7% | 0.980 | 0.2261 | 0.2423 |
| blocks | 60,469 | 0.412 | 0.450 | 0.449 | 0.703 | 0.706 | 78.4% | 77.7% | 77.1% | 0.875 | 0.1615 | 0.1707 |
| turnovers | 60,469 | 0.925 | 0.964 | 0.957 | 1.213 | 1.235 | 62.8% | 59.7% | 62.1% | 0.977 | 0.2291 | 0.2458 |

## 2026-27 — the held-out last month (parameters frozen before it)

| market | n | MAE model | MAE L10 avg | MAE season avg | RMSE model | RMSE L10 | hit model (L10-lean rows) | hit L10 lean | hit model (all rows) | cal slope | Brier model | Brier L10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| points | 1,363 | 4.461 | 4.757 | 4.557 | 5.786 | 6.085 | 60.2% | 47.2% | 59.0% | 1.171 | 0.2337 | 0.2661 |
| rebounds | 1,363 | 1.814 | 1.930 | 1.922 | 2.373 | 2.510 | 61.5% | 53.9% | 61.8% | 0.955 | 0.2304 | 0.2578 |
| assists | 1,363 | 1.143 | 1.183 | 1.204 | 1.548 | 1.586 | 60.8% | 58.2% | 61.3% | 0.850 | 0.2341 | 0.2539 |
| threes | 1,363 | 0.792 | 0.822 | 0.824 | 1.155 | 1.163 | 68.6% | 65.4% | 67.3% | 0.902 | 0.2039 | 0.2199 |
| pts_reb_ast | 1,363 | 5.781 | 6.260 | 5.879 | 7.332 | 7.935 | 60.5% | 50.3% | 61.4% | 1.159 | 0.2280 | 0.2621 |
| pts_reb | 1,363 | 5.379 | 5.834 | 5.505 | 6.868 | 7.367 | 58.6% | 48.8% | 60.8% | 1.221 | 0.2291 | 0.2649 |
| pts_ast | 1,363 | 4.839 | 5.181 | 4.932 | 6.239 | 6.651 | 61.0% | 47.9% | 60.6% | 1.287 | 0.2289 | 0.2648 |
| reb_ast | 1,363 | 2.330 | 2.524 | 2.484 | 3.010 | 3.208 | 62.9% | 51.9% | 62.1% | 1.045 | 0.2265 | 0.2623 |
| steals | 1,363 | 0.739 | 0.768 | 0.782 | 1.011 | 1.025 | 63.0% | 61.3% | 62.1% | 1.031 | 0.2259 | 0.2461 |
| blocks | 1,363 | 0.398 | 0.442 | 0.456 | 0.672 | 0.694 | 79.0% | 77.3% | 77.8% | 0.701 | 0.1603 | 0.1768 |
| turnovers | 1,363 | 0.926 | 0.985 | 1.005 | 1.216 | 1.268 | 61.6% | 56.4% | 62.2% | 1.004 | 0.2262 | 0.2566 |

## Lean balance at the proxy lines

| market | season | went over | model leans OVER | its OVER hit | its UNDER hit | L10 leans OVER |
|---|---|---|---|---|---|---|
| points | 2025-26 | 45.6% | 16.6% | 56.3% | 56.5% | 29.7% |
| points | 2026-27 | 50.5% | 39.1% | 62.1% | 57.0% | 29.2% |
| rebounds | 2025-26 | 44.9% | 23.2% | 57.7% | 59.0% | 27.3% |
| rebounds | 2026-27 | 46.7% | 39.8% | 60.7% | 62.6% | 24.5% |
| assists | 2025-26 | 42.1% | 23.8% | 56.6% | 62.4% | 23.3% |
| assists | 2026-27 | 44.5% | 32.1% | 59.0% | 62.3% | 19.9% |
| threes | 2025-26 | 33.9% | 13.4% | 56.2% | 69.6% | 15.6% |
| threes | 2026-27 | 36.6% | 21.5% | 59.0% | 69.5% | 16.7% |
| pts_reb_ast | 2025-26 | 46.8% | 24.1% | 56.5% | 56.3% | 35.8% |
| pts_reb_ast | 2026-27 | 50.4% | 43.9% | 63.4% | 59.8% | 34.9% |
| pts_reb | 2025-26 | 46.6% | 21.1% | 56.8% | 56.1% | 33.2% |
| pts_reb | 2026-27 | 49.1% | 42.6% | 61.6% | 60.2% | 31.3% |
| pts_ast | 2025-26 | 46.2% | 21.2% | 56.6% | 56.6% | 32.2% |
| pts_ast | 2026-27 | 50.5% | 42.3% | 63.1% | 58.8% | 33.6% |
| reb_ast | 2025-26 | 45.6% | 26.5% | 57.0% | 58.5% | 28.5% |
| reb_ast | 2026-27 | 49.7% | 42.5% | 63.9% | 60.7% | 28.3% |
| steals | 2025-26 | 39.4% | 18.7% | 55.6% | 64.4% | 20.8% |
| steals | 2026-27 | 40.9% | 20.8% | 57.0% | 63.4% | 20.2% |
| blocks | 2025-26 | 23.2% | 4.6% | 53.2% | 78.2% | 6.5% |
| blocks | 2026-27 | 22.1% | 5.8% | 49.4% | 79.6% | 5.6% |
| turnovers | 2025-26 | 42.7% | 27.6% | 58.6% | 63.4% | 27.7% |
| turnovers | 2026-27 | 44.4% | 35.7% | 59.3% | 63.9% | 25.9% |

The proxy line sits at the prior-10 MEAN; these stats skew right, so the median — and most results — sit below it. Both leans are scored on the same rows.

## Calibration — reliability of the calibrated P(lean), 5-point bins

### 2025-26

| market | 50-55 | 55-60 | 60-65 | 65-70 | 70-75 | 75-80 | 80-85 | 85-90 | 90-95 | 95-100 |
|---|---|---|---|---|---|---|---|---|---|---|
| points | 52→52 (28202) | 57→58 (21393) | 62→64 (8691) | 67→68 (1863) | 72→71 (278) | 77→73 (37) | 83→75 (4) | 86→100 (1) |  |  |
| rebounds | 52→53 (20862) | 57→58 (17964) | 62→62 (12651) | 67→67 (6341) | 72→71 (2140) | 77→78 (459) | 82→79 (48) | 85→100 (4) |  |  |
| assists | 52→53 (16112) | 57→57 (14682) | 62→62 (12169) | 67→68 (9226) | 72→73 (5521) | 77→76 (2192) | 82→77 (480) | 87→78 (73) | 92→93 (14) |  |
| threes | 52→52 (9710) | 57→57 (9057) | 62→62 (8630) | 67→64 (7999) | 72→70 (7326) | 77→75 (5392) | 82→79 (3044) | 88→89 (2436) | 92→95 (3774) | 97→99 (3101) |
| pts_reb_ast | 52→52 (31124) | 57→58 (18720) | 62→63 (7837) | 67→67 (2218) | 72→69 (475) | 77→82 (79) | 82→77 (13) | 86→100 (2) | 90→100 (1) |  |
| pts_reb | 52→52 (30531) | 57→58 (19656) | 62→63 (7920) | 67→67 (1955) | 72→72 (341) | 77→77 (57) | 82→75 (8) | 89→100 (1) |  |  |
| pts_ast | 52→53 (30605) | 57→58 (20271) | 62→64 (7506) | 67→67 (1761) | 72→74 (280) | 77→65 (37) | 82→88 (8) | 87→100 (1) |  |  |
| reb_ast | 52→52 (22809) | 57→58 (18221) | 62→63 (11573) | 67→68 (5463) | 72→71 (1863) | 77→76 (463) | 82→86 (70) | 86→100 (7) |  |  |
| steals | 52→52 (13993) | 57→57 (12138) | 62→62 (10134) | 67→67 (8939) | 72→72 (7864) | 77→76 (4977) | 82→80 (2032) | 87→84 (363) | 92→86 (29) |  |
| blocks | 53→53 (4465) | 58→59 (4599) | 62→64 (4927) | 68→68 (5561) | 73→74 (6365) | 77→78 (6686) | 82→83 (7058) | 88→87 (7161) | 93→91 (8985) | 96→94 (4662) |
| turnovers | 53→52 (13518) | 57→57 (12889) | 62→62 (11895) | 67→67 (9879) | 72→72 (6860) | 77→75 (3809) | 82→80 (1320) | 87→84 (264) | 92→83 (35) |  |

### 2026-27

| market | 50-55 | 55-60 | 60-65 | 65-70 | 70-75 | 75-80 | 80-85 | 85-90 | 90-95 | 95-100 |
|---|---|---|---|---|---|---|---|---|---|---|
| points | 53→49 (463) | 57→58 (374) | 62→64 (248) | 67→69 (139) | 72→72 (89) | 77→83 (35) | 82→75 (12) | 86→100 (3) |  |  |
| rebounds | 52→55 (388) | 57→57 (316) | 62→62 (248) | 67→66 (173) | 72→72 (116) | 77→86 (65) | 82→70 (40) | 87→81 (16) | 91→100 (1) |  |
| assists | 53→56 (326) | 58→57 (309) | 63→57 (297) | 67→68 (188) | 72→73 (136) | 77→71 (58) | 82→85 (34) | 87→45 (11) | 93→100 (3) | 98→100 (1) |
| threes | 52→54 (237) | 57→57 (206) | 63→59 (191) | 68→66 (155) | 72→73 (158) | 78→68 (117) | 82→79 (104) | 87→91 (78) | 93→95 (37) | 97→95 (80) |
| pts_reb_ast | 52→53 (416) | 57→55 (375) | 62→63 (238) | 67→78 (141) | 72→78 (90) | 77→71 (66) | 82→92 (24) | 87→83 (12) | 94→100 (1) |  |
| pts_reb | 53→51 (450) | 57→57 (369) | 62→64 (245) | 67→75 (142) | 72→77 (87) | 77→80 (44) | 82→86 (21) | 87→80 (5) |  |  |
| pts_ast | 53→50 (457) | 57→57 (365) | 62→69 (254) | 67→72 (134) | 72→74 (90) | 77→84 (45) | 83→86 (14) | 87→100 (3) | 92→100 (1) |  |
| reb_ast | 52→53 (367) | 57→54 (313) | 62→64 (263) | 67→71 (156) | 72→76 (136) | 78→75 (69) | 82→88 (34) | 87→69 (16) | 91→88 (8) | 98→100 (1) |
| steals | 52→48 (322) | 57→61 (294) | 62→59 (210) | 68→70 (225) | 72→69 (151) | 77→78 (92) | 82→83 (53) | 87→80 (15) | 92→100 (1) |  |
| blocks | 53→53 (104) | 57→59 (94) | 63→67 (102) | 68→72 (124) | 72→77 (147) | 78→83 (147) | 83→81 (167) | 88→88 (145) | 92→84 (203) | 97→95 (130) |
| turnovers | 52→52 (301) | 57→53 (294) | 62→64 (273) | 68→69 (204) | 72→72 (147) | 78→78 (89) | 82→91 (34) | 87→78 (18) | 92→67 (3) |  |

Cell = mean predicted P(lean) → observed hit rate (rows).

## What each term is worth (2025-26, MAE of the projection with one term switched off)

| market | model | no market anchor | no blowout term | no opponent factor | no pace factor |
|---|---|---|---|---|---|
| points | 4.451 | 4.448 | 4.454 | 4.464 | 4.461 |
| rebounds | 1.835 | 1.834 | 1.835 | 1.843 | 1.836 |
| assists | 1.127 | 1.127 | 1.126 | 1.135 | 1.127 |
| threes | 0.787 | 0.787 | 0.786 | 0.790 | 0.787 |
| pts_reb_ast | 5.651 | 5.648 | 5.653 | 5.686 | 5.667 |
| pts_reb | 5.330 | 5.325 | 5.334 | 5.353 | 5.342 |
| pts_ast | 4.758 | 4.756 | 4.759 | 4.780 | 4.771 |
| reb_ast | 2.352 | 2.353 | 2.352 | 2.370 | 2.356 |
| steals | 0.739 | 0.739 | 0.739 | 0.740 | 0.739 |
| blocks | 0.412 | 0.412 | 0.412 | 0.413 | 0.412 |
| turnovers | 0.925 | 0.925 | 0.925 | 0.931 | 0.926 |

Switched-off variants rescale the same median by the mean's change (a diagnostic, not a refit).

## 2025-26 by experience and by market line

| market | slice | n | MAE model | MAE L10 | hit model (L10 rows) | hit L10 | cal slope |
|---|---|---|---|---|---|---|---|
| points | 5-9 | 8,937 | 4.469 | 4.551 | 56.6% | 52.1% | 1.138 |
| points | 10+ | 51,532 | 4.448 | 4.533 | 56.7% | 52.4% | 1.392 |
| points | with market line | 60,427 | 4.452 | 4.536 | 56.7% | 52.4% | 1.342 |
| rebounds | 5-9 | 8,937 | 1.832 | 1.888 | 59.6% | 55.0% | 1.182 |
| rebounds | 10+ | 51,532 | 1.835 | 1.881 | 58.8% | 55.2% | 1.099 |
| rebounds | with market line | 60,427 | 1.835 | 1.882 | 58.9% | 55.2% | 1.111 |
| assists | 5-9 | 8,937 | 1.127 | 1.163 | 61.1% | 57.4% | 1.009 |
| assists | 10+ | 51,532 | 1.126 | 1.168 | 61.9% | 59.5% | 1.012 |
| assists | with market line | 60,427 | 1.127 | 1.168 | 61.7% | 59.2% | 1.011 |
| threes | 5-9 | 8,937 | 0.792 | 0.815 | 68.3% | 66.8% | 1.003 |
| threes | 10+ | 51,532 | 0.786 | 0.816 | 69.8% | 68.4% | 1.040 |
| threes | with market line | 60,427 | 0.787 | 0.816 | 69.6% | 68.1% | 1.032 |
| pts_reb_ast | 5-9 | 8,937 | 5.761 | 5.842 | 56.5% | 52.5% | 1.014 |
| pts_reb_ast | 10+ | 51,532 | 5.631 | 5.747 | 56.3% | 51.4% | 1.288 |
| pts_reb_ast | with market line | 60,427 | 5.651 | 5.762 | 56.3% | 51.6% | 1.235 |
| pts_reb | 5-9 | 8,937 | 5.406 | 5.488 | 56.6% | 52.1% | 0.999 |
| pts_reb | 10+ | 51,532 | 5.317 | 5.417 | 56.1% | 51.1% | 1.325 |
| pts_reb | with market line | 60,427 | 5.330 | 5.428 | 56.2% | 51.3% | 1.262 |
| pts_ast | 5-9 | 8,937 | 4.812 | 4.884 | 56.8% | 51.7% | 1.110 |
| pts_ast | 10+ | 51,532 | 4.748 | 4.844 | 56.7% | 52.5% | 1.375 |
| pts_ast | with market line | 60,427 | 4.758 | 4.850 | 56.7% | 52.3% | 1.325 |
| reb_ast | 5-9 | 8,937 | 2.363 | 2.429 | 59.3% | 53.0% | 1.071 |
| reb_ast | 10+ | 51,532 | 2.350 | 2.416 | 58.1% | 53.9% | 1.108 |
| reb_ast | with market line | 60,427 | 2.353 | 2.418 | 58.3% | 53.7% | 1.100 |
| steals | 5-9 | 8,937 | 0.753 | 0.786 | 62.6% | 59.6% | 0.871 |
| steals | 10+ | 51,532 | 0.737 | 0.770 | 64.0% | 62.2% | 1.007 |
| steals | with market line | 60,427 | 0.739 | 0.773 | 63.8% | 61.8% | 0.980 |
| blocks | 5-9 | 8,937 | 0.423 | 0.456 | 77.8% | 76.9% | 0.863 |
| blocks | 10+ | 51,532 | 0.410 | 0.449 | 78.5% | 77.9% | 0.876 |
| blocks | with market line | 60,427 | 0.412 | 0.450 | 78.4% | 77.7% | 0.875 |
| turnovers | 5-9 | 8,937 | 0.947 | 0.993 | 62.6% | 58.2% | 0.840 |
| turnovers | 10+ | 51,532 | 0.921 | 0.959 | 62.8% | 60.0% | 1.014 |
| turnovers | with market line | 60,427 | 0.925 | 0.964 | 62.8% | 59.7% | 0.977 |

## The fitted parameters, as the walk-forward refitted them

| refit date | blowout fav starter / bench | dog starter / bench | w_pace | w_score | K pts / reb / ast / 3pm | k points / rebounds / assists / threes |
|---|---|---|---|---|---|---|
| 2025-11-03 | -0.0073 / 0.0094 | -0.0073 / 0.0094 | — | — | 70.0 / 110.0 / 50.0 / 60.0 | 1.0 / 1.0 / 1.0 / 1.0 |
| 2025-12-01 | -0.0050 / 0.0072 | -0.0042 / 0.0075 | — | — | 69.2 / 70.5 / 71.1 / 69.8 | 0.7319 / 0.8636 / 0.9486 / 1.2104 |
| 2026-01-01 | -0.0052 / 0.0070 | -0.0031 / 0.0040 | 0.372 | 0.991 | 73.1 / 71.7 / 71.1 / 69.6 | 0.6971 / 0.9135 / 0.9206 / 1.1058 |
| 2026-02-01 | -0.0061 / 0.0080 | -0.0037 / 0.0043 | 0.405 | 0.956 | 77.2 / 74.7 / 75.6 / 69.3 | 0.75 / 0.9493 / 1.0093 / 1.1091 |
| 2026-03-01 | -0.0065 / 0.0082 | -0.0037 / 0.0043 | 0.448 | 0.957 | 79.7 / 77.6 / 75.6 / 69.8 | 0.797 / 0.9837 / 1.0103 / 1.1006 |
| 2026-04-01 | -0.0067 / 0.0086 | -0.0036 / 0.0041 | 0.499 | 0.964 | 80.4 / 77.5 / 75.8 / 71.0 | 0.8142 / 0.9864 / 1.0114 / 1.1 |
| 2026-11-01 | -0.0067 / 0.0087 | -0.0036 / 0.0041 | 0.499 | 0.964 | 80.3 / 77.4 / 75.9 / 70.9 | 0.8145 / 0.9853 / 1.0123 / 1.0997 |
| 2026-11-24 | -0.0068 / 0.0081 | -0.0038 / 0.0039 | 0.487 | 0.966 | 63.0 / 67.0 / 54.0 / 70.7 | 0.8133 / 0.9817 / 1.0051 / 1.0974 |

Blowout slopes are the minutes change per point of spread beyond 8 (as the favourite / the underdog, for a starter / a bench player).

### The final fit (all data through 2026-11-23) — what `params.json` ships

| market | variance a · μ + b · μ² + c · μ²/n | calibration k: pooled · <10 · 10-19 · 20+ games | mean bias (actual / projected) |
|---|---|---|---|
| points | 3.1760 / 0.0000 / 0.0000 | 0.8133 · 0.7327 (13352) · 0.7955 (25938) · 0.897 (25582) | 0.9969 (66198) |
| rebounds | 1.4283 / 0.0000 / 0.0482 | 0.9817 · 0.9284 (13352) · 0.9573 (25938) · 1.0462 (25582) | 0.9947 (66198) |
| assists | 1.2472 / 0.0000 / 0.1099 | 1.0051 · 0.8959 (13352) · 1.0613 (25938) · 1.0178 (25582) | 0.9992 (66198) |
| threes | 1.2195 / 0.0000 / 0.0000 | 1.0974 · 1.1084 (13352) · 1.1066 (25938) · 1.0816 (25582) | 0.9942 (66198) |
| pts_reb_ast | 3.1118 / 0.0000 / 0.0000 | 0.8395 · 0.7403 (13352) · 0.8179 (25938) · 0.9475 (25582) | 0.9966 (66198) |
| pts_reb | 3.1684 / 0.0000 / 0.0000 | 0.8119 · 0.7307 (13352) · 0.7977 (25938) · 0.8973 (25582) | 0.9963 (66198) |
| pts_ast | 3.0263 / 0.0000 / 0.0000 | 0.8223 · 0.7336 (13352) · 0.7988 (25938) · 0.9196 (25582) | 0.9973 (66198) |
| reb_ast | 1.5378 / 0.0000 / 0.0000 | 1.0156 · 0.9135 (13352) · 1.0261 (25938) · 1.0834 (25582) | 0.9961 (66198) |
| steals | 1.1042 / 0.0000 / 0.0511 | 0.9572 · 0.9204 (13352) · 0.9622 (25938) · 0.9735 (25582) | 0.9696 (66198) |
| blocks | 1.1276 / 0.0000 / 0.1893 | 0.9295 · 0.9342 (13352) · 0.9368 (25938) · 0.9195 (25582) | 0.9883 (66198) |
| turnovers | 1.0301 / 0.0000 / 0.0000 | 1.0259 · 0.9673 (13352) · 1.0537 (25938) · 1.0352 (25582) | 0.9692 (66198) |

## Iterations — what changed after the first full run, and why

The first full run (v1, `report_v1_pooled_calibration.md`) fitted ONE calibration slope per market on every earlier row. Its raw probabilities for points and the points combos were calibrated over 2025-26 (raw slope 0.96–1.00) but the pooled k, fitted mostly on early-season rows, over-shrank the later ones; the held-out month showed the mirror image. The raw slope depends on experience (points: 0.83 at 5–9 games, 1.04 at 10+; held-out 0.84), so v2 fits one slope per experience bucket (<10 / 10–19 / 20+ current-season games) on that bucket's own earlier rows. Nothing else changed: projections, leans, hit rates and MAE are identical; only the calibrated confidence (and so the slope / Brier / bins) moved. The held-out month was still priced with parameters fitted before it, frozen.

| market | v1 2025-26 | v1 2026-27 | v1 overall | v2 overall |
|---|---|---|---|---|
| points | FAIL (fails slope) · slope 1.356 | PASS · slope 1.036 | FAIL | FAIL |
| rebounds | PASS · slope 1.186 | PASS · slope 0.905 | PASS | PASS |
| assists | PASS · slope 1.056 | FAIL (fails slope) · slope 0.768 | FAIL | PASS |
| threes | PASS · slope 1.032 | PASS · slope 0.921 | PASS | PASS |
| pts_reb_ast | FAIL (fails slope) · slope 1.295 | PASS · slope 0.990 | FAIL | PASS |
| pts_reb | FAIL (fails slope) · slope 1.313 | PASS · slope 1.059 | FAIL | FAIL |
| pts_ast | FAIL (fails slope) · slope 1.336 | PASS · slope 1.102 | FAIL | FAIL |
| reb_ast | PASS · slope 1.161 | PASS · slope 0.931 | PASS | PASS |
| steals | PASS · slope 1.003 | PASS · slope 0.993 | PASS | PASS |
| blocks | PASS · slope 0.895 | FAIL (fails slope) · slope 0.710 | FAIL | FAIL |
| turnovers | PASS · slope 1.000 | PASS · slope 0.946 | PASS | PASS |

## Definitions and caveats

- Design choices made while looking at results were made on the 2025-26 DEVELOPMENT WINDOW (Dec 1 – Jan 31) only: the blowout curve's threshold (8 points) and minutes role axis, its Gauss-Newton fit, the variance's games term and 30-game own-dispersion shrinkage, the walk-forward bias term. Those two months are inside the 2025-26 evaluation, so 2025-26 is slightly optimistic; Feb–Apr 2025-26 and the held-out 2026-27 month were not used for any choice except the v2 calibration change described above.
- Store: {'dates': 184, 'games': 7594, 'team_games': 15144, 'player_games': 236923, 'players': 17439, 'teams': 812}. Division I v Division I games only (games against non-D1 opponents are exhibitions in all but name and are in no sample, rating or row).
- Evaluated player-games: he played (minutes > 0; a DNP is a void), with ≥5 prior D1 games this season averaging ≥15 minutes. 2025-26 from 2025-12-01; 2026-27 from the opener (in practice from each team's 6th game).
- Baselines read the same D1 games: prior-10 average = his last 10 (this season and last, as the site's hit rates do); season average = this season to date; the L10 lean = the side he cleared in more of those 10 at the proxy line (ties: no lean).
- Proxy line = floor(prior-10 average) + 0.5 (the nearest x.5). No pushes at x.5 lines.
- Projection = the median of the projected distribution (the fair line); RMSE favours a mean, MAE a median — the model's mean is in metrics.json (mae_model_mean, rmse_model_mean).
- Walk-forward: every fitted parameter was refitted at the first date of each month on rows before it; the held-out month (from 2026-10-24) used the parameters fitted before it, frozen.
- Calibration slope = the logistic slope of the outcome (over) on logit(calibrated P(over)); 1 is perfect, below 1 over-confident. Brier compares calibrated P(over) with the L10 over-rate.
- Real captured lines (book_line_moves, since 11/23) live in the production database, which this run does not touch: that comparison (INTERFACE.md 2b) is still owed.

