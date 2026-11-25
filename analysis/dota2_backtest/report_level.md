# Dota 2 model — walk-forward backtest: dota2-2026.11.24-v1 with the league level correction (trial, not adopted)

Generated 2026-11-25T03:19:58+00:00 by `backend/esports/dota2/backtest.py` on the local OpenDota store. Evaluated window 2026-01-20 → 2026-11-24; development period to 2026-09-29, the earlier out-of-sample split 2026-09-29 → 2026-10-27, the held-out last four weeks from 2026-10-27.

## Verdict per market (the strict bar, each market on its own)

PASS at a line rule = MAE below the L10 average's, hit rate above the L10 lean's on the rows where the L10 leans, calibration slope of P(lean) in 0.8–1.25 and Brier no worse than the L10 rate — on the full walk-forward window AND the earlier split AND the held-out four weeks. A market ships only when it passes at all three line rules.

| market | L10 line (INTERFACE rule) | blend line | season line | strict |
|---|---|---|---|---|
| Kills Maps 1-2 | **PASS** (all ✓, split2 ✓, holdout ✓, n 1,566) | **PASS** (all ✓, split2 ✓, holdout ✓, n 1,566) | **PASS** (all ✓, split2 ✓, holdout ✓, n 1,566) | **PASS** |
| Assists Maps 1-2 | FAIL (all ✓, split2 ✗, holdout ✗, n 1,566) | FAIL (all ✓, split2 ✗, holdout ✓, n 1,566) | FAIL (all ✓, split2 ✗, holdout ✗, n 1,566) | FAIL |
| Deaths Maps 1-2 | FAIL (all ✓, split2 ✓, holdout ✗, n 1,566) | FAIL (all ✓, split2 ✗, holdout ✗, n 1,566) | FAIL (all ✓, split2 ✓, holdout ✗, n 1,566) | FAIL |
| Kills Map 3 | FAIL (all ✓, split2 ✓, holdout ✗, n 667) | FAIL (all ✓, split2 ✓, holdout ✗, n 667) | FAIL (all ✓, split2 ✗, holdout ✓, n 667) | FAIL |

## The league level correction (2026-11-25): tried, NOT adopted

**This report is the trial's record.** `report.md` stays the record of the live model, `dota2-2026.11.24-v1`, as
released.

**Nothing live changes.**
- The correction is built but off by default: `stats.level_multipliers`, and the backtest options `level_window` /
  `level_alpha`.
- Its kills setting, chosen on the development period, is alpha 0. So every kills row here, Kills Maps 1-2 (live)
  and Kills Map 3, is identical to v1's.
- Kills Maps 1-2 still passes the strict bar at all three line rules in all three periods.

### The strict bar: v1 as released vs with the correction

The strict bar requires the full window, the earlier split and the held-out four weeks, at each line rule. v1's own
report read "full window + holdout" only; scored the strict way, its Deaths Maps 1-2 also fails the blend line in
split2 (slope 0.80).

| market | v1 (as released) | with the level correction |
|---|---|---|
| Kills Maps 1-2 | **PASS** at all three rules | **PASS** (identical rows) |
| Assists Maps 1-2 | FAIL at all three. Split2: MAE 7.912 against the L10 average's 7.761; slopes 0.40 / 0.56 / 0.76. Holdout slopes 0.70 / 0.94 / 0.52 | FAIL at all three. Split2: MAE 7.923 against 7.761; slopes 0.43 / 0.58 / 0.81. Holdout 0.76 / 0.92 / 0.50 |
| Deaths Maps 1-2 | FAIL at L10 and blend; season passes (holdout 0.85) | FAIL at all three (season holdout 0.79) |
| Kills Map 3 | FAIL at all three | FAIL (identical rows) |

### How it was chosen (development period only: series before 2026-09-29)

1. **Persistence.** Does the league's trailing bias predict the next week's?
   - The bias is actual over the model's mean given the real results and lengths, read from v1's walk-forward rows.
   - The score is the next week's squared log bias × 10⁴, at windows of 7–42 days and shrink alpha 0–1:

   | stat | no correction | the best correction |
   |---|---|---|
   | kills | 21.1–21.6 | none: every alpha > 0 was worse at every window, so alpha 0 |
   | assists | 19.4 | 17.7 (28 days, alpha 0.5) |
   | deaths | 16.4 | 16.0 (28 days, alpha 0.25; 15.5 at 21 days) |

   One window, 28 days, serves every stat; alpha is set per stat.
2. **The full development run with the correction showed no gain:**
   - Assists: MAE 7.873 → 7.886, hit on the same rows (L10) 59.6% → 59.5%, calibrated log-loss 0.6610 → 0.6612.
   - Deaths: MAE 3.473 → 3.474, log-loss 0.6600 → 0.6599.
   - Why: the league-wide bias moves a few percent and does not persist. Weekly kills bias swings 0.91–1.11 with no
     week-to-week carry, and the correction it predicts is noise at the row level.
3. **Not adopted on that evidence.** The full re-test above was run once, for the PASS/FAIL table the brief asked for.
   It agrees: no market improved, and Deaths' season-line holdout slope fell from 0.85 to 0.79.

### What the late-period failures are

Single-month calibration failures are the norm in this data, for every market including the live one. They already
appear in the development period. Months whose walk-forward calibrated slope falls outside 0.8–1.25 (v1, January →
September; L10 / blend / season line):

| market | months failing |
|---|---|
| Kills Maps 1-2 (live) | 6/9 / 6/9 / 4/9 |
| Assists Maps 1-2 | 4/9 / 5/9 / 6/9 |
| Deaths Maps 1-2 | 4/9 / 2/9 / 5/9 |
| Kills Map 3 | 5/9 / 5/9 / 3/9 |

Kills Maps 1-2's monthly slopes at the L10 line run from 0.60 to 1.68.

A block bootstrap by series of the late-period slopes (v1, 400 resamples; the calibrated slope):

| cell | slope | 5–95% | resamples inside 0.8–1.25 |
|---|---|---|---|
| Kills Maps 1-2, L10, split2 (196 series) | 0.834 | 0.57–1.15 | 54% |
| Kills Maps 1-2, L10, holdout (157 series) | 0.918 | 0.56–1.32 | 60% |
| Kills Maps 1-2, season, holdout | 1.096 | 0.67–1.59 | 55% |
| Assists Maps 1-2, L10, holdout | 0.702 | 0.25–1.27 | 28% |
| Assists Maps 1-2, season, holdout | 0.522 | −0.03–1.24 | 20% |
| Deaths Maps 1-2, L10, holdout | 0.721 | 0.48–1.00 | 27% |
| Kills Map 3, blend, holdout (67 series) | 1.620 | 0.81–2.48 | 16% |

**Reading.**
- The live market passed nine noisy cells; on resampling, each of its cells holds only 54–60% of the time.
- The held markets' misses are more consistent. Assists' October MAE loss to the L10 average is real: 7.912
  against 7.761, and the correction did not recover it.
- But the slope instability is a property of correlated monthly samples, not of a level drift a multiplier can fix.

### What the lead must decide

1. **Nothing changes in production from this trial.** Assists, Deaths and Kills Map 3 stay held, and Kills Maps 1-2
   stays live as released.
2. **The bar's single-period slope test.** At 150–200 series a period it cannot reliably tell a calibrated model from
   a miscalibrated one. A pooled late-period test, or a bootstrap interval that must contain 1, would separate them
   better. That is the operator's call; nothing here changes the bar.
3. **The real-line record is the stronger test for the held markets.** `service.run_shadow()` and
   `service.grade_pending()` now exist (offline tests in `tests/test_esports_dota2.py`). They are scheduled the way
   Valorant's are, as the `shadow` and `grade` entries in `src/model_jobs.py`.

### Reproduce

`cd backend && py -3 -m esports.dota2.backtest --db esports/dota2/_data/dota2.sqlite --out ../analysis/dota2_backtest
--tag level --opts '{"level_window": 28, "level_alpha": {"kills": 0.0, "assists": 0.5, "deaths": 0.25}}' --notes FILE`.
Drop `--opts` for v1.

## Full walk-forward window

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 16,199 | **4.091** / 4.263 / 4.190 | 59.6% vs 52.1% | 54.4% | 0.92 (0.97) | 0.2356 vs 0.2564 | PASS |
| Kills Maps 1-2 | blend line | 16,199 | **4.091** / 4.263 / 4.190 | 57.4% vs 50.1% | 53.6% | 0.89 (0.95) | 0.2410 vs 0.2624 | PASS |
| Kills Maps 1-2 | season line | 16,199 | **4.091** / 4.263 / 4.190 | 58.0% vs 53.6% | 53.3% | 0.94 (0.98) | 0.2407 vs 0.2608 | PASS |
| Assists Maps 1-2 | L10 line | 16,199 | **7.871** / 8.154 / 7.971 | 59.3% vs 50.3% | 53.5% | 0.90 (1.00) | 0.2368 vs 0.2573 | PASS |
| Assists Maps 1-2 | blend line | 16,199 | **7.871** / 8.154 / 7.971 | 56.3% vs 48.2% | 52.8% | 0.95 (0.99) | 0.2423 vs 0.2642 | PASS |
| Assists Maps 1-2 | season line | 16,199 | **7.871** / 8.154 / 7.971 | 56.9% vs 51.8% | 52.4% | 0.89 (1.01) | 0.2430 vs 0.2641 | PASS |
| Deaths Maps 1-2 | L10 line | 16,199 | **3.478** / 3.684 / 3.615 | 60.5% vs 49.6% | 50.0% | 0.92 (0.98) | 0.2338 vs 0.2585 | PASS |
| Deaths Maps 1-2 | blend line | 16,199 | **3.478** / 3.684 / 3.615 | 58.9% vs 48.5% | 48.7% | 0.85 (0.94) | 0.2384 vs 0.2648 | PASS |
| Deaths Maps 1-2 | season line | 16,199 | **3.478** / 3.684 / 3.615 | 58.9% vs 52.1% | 47.9% | 0.82 (0.92) | 0.2390 vs 0.2641 | PASS |
| Kills Map 3 | L10 line | 6,265 | **2.782** / 2.901 / 2.824 | 58.9% vs 52.3% | 55.5% | 1.02 (0.94) | 0.2354 vs 0.2568 | PASS |
| Kills Map 3 | blend line | 6,265 | **2.782** / 2.901 / 2.824 | 56.0% vs 50.6% | 54.6% | 1.09 (0.94) | 0.2430 vs 0.2631 | PASS |
| Kills Map 3 | season line | 6,265 | **2.782** / 2.901 / 2.824 | 56.4% vs 54.1% | 54.2% | 0.92 (0.88) | 0.2438 vs 0.2615 | PASS |

## Held-out last four weeks

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 1,566 | **4.079** / 4.258 / 4.140 | 60.1% vs 51.1% | 52.9% | 0.92 (1.09) | 0.2377 vs 0.2561 | PASS |
| Kills Maps 1-2 | blend line | 1,566 | **4.079** / 4.258 / 4.140 | 55.2% vs 47.9% | 51.3% | 1.11 (1.03) | 0.2440 vs 0.2662 | PASS |
| Kills Maps 1-2 | season line | 1,566 | **4.079** / 4.258 / 4.140 | 55.6% vs 50.7% | 52.3% | 1.10 (0.88) | 0.2445 vs 0.2651 | PASS |
| Assists Maps 1-2 | L10 line | 1,566 | **7.690** / 8.001 / 7.676 | 59.3% vs 50.8% | 52.9% | 0.76 (1.05) | 0.2375 vs 0.2556 | FAIL (slope) |
| Assists Maps 1-2 | blend line | 1,566 | **7.690** / 8.001 / 7.676 | 55.1% vs 47.7% | 52.9% | 0.92 (0.98) | 0.2431 vs 0.2658 | PASS |
| Assists Maps 1-2 | season line | 1,566 | **7.690** / 8.001 / 7.676 | 56.4% vs 50.5% | 53.0% | 0.50 (0.95) | 0.2441 vs 0.2690 | FAIL (slope) |
| Deaths Maps 1-2 | L10 line | 1,566 | **3.437** / 3.647 / 3.608 | 62.6% vs 48.8% | 47.5% | 0.71 (0.85) | 0.2339 vs 0.2579 | FAIL (slope) |
| Deaths Maps 1-2 | blend line | 1,566 | **3.437** / 3.647 / 3.608 | 61.5% vs 49.3% | 48.3% | 0.70 (0.87) | 0.2366 vs 0.2630 | FAIL (slope) |
| Deaths Maps 1-2 | season line | 1,566 | **3.437** / 3.647 / 3.608 | 61.2% vs 53.1% | 47.8% | 0.79 (0.91) | 0.2371 vs 0.2612 | FAIL (slope) |
| Kills Map 3 | L10 line | 667 | **2.868** / 2.966 / 2.954 | 57.6% vs 50.4% | 55.8% | 1.30 (1.09) | 0.2368 vs 0.2582 | FAIL (slope) |
| Kills Map 3 | blend line | 667 | **2.868** / 2.966 / 2.954 | 55.3% vs 51.7% | 55.8% | 1.62 (1.40) | 0.2407 vs 0.2602 | FAIL (slope) |
| Kills Map 3 | season line | 667 | **2.868** / 2.966 / 2.954 | 56.5% vs 54.7% | 55.2% | 0.96 (0.97) | 0.2439 vs 0.2582 | PASS |

## Earlier out-of-sample split

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 1,885 | **4.258** / 4.316 / 4.337 | 57.7% vs 51.8% | 54.2% | 0.83 (0.80) | 0.2405 vs 0.2575 | PASS |
| Kills Maps 1-2 | blend line | 1,885 | **4.258** / 4.316 / 4.337 | 56.9% vs 50.6% | 53.8% | 0.89 (0.90) | 0.2417 vs 0.2601 | PASS |
| Kills Maps 1-2 | season line | 1,885 | **4.258** / 4.316 / 4.337 | 58.4% vs 53.4% | 53.9% | 0.90 (0.90) | 0.2406 vs 0.2591 | PASS |
| Assists Maps 1-2 | L10 line | 1,885 | **7.923** / 7.761 / 7.833 | 58.0% vs 51.1% | 54.6% | 0.43 (0.60) | 0.2454 vs 0.2553 | FAIL (mae, slope) |
| Assists Maps 1-2 | blend line | 1,885 | **7.923** / 7.761 / 7.833 | 53.7% vs 51.7% | 54.7% | 0.58 (0.55) | 0.2474 vs 0.2572 | FAIL (mae, slope) |
| Assists Maps 1-2 | season line | 1,885 | **7.923** / 7.761 / 7.833 | 57.3% vs 56.9% | 55.9% | 0.81 (0.82) | 0.2424 vs 0.2507 | FAIL (mae) |
| Deaths Maps 1-2 | L10 line | 1,885 | **3.541** / 3.791 / 3.694 | 61.8% vs 48.7% | 53.5% | 1.01 (1.02) | 0.2298 vs 0.2592 | PASS |
| Deaths Maps 1-2 | blend line | 1,885 | **3.541** / 3.791 / 3.694 | 60.9% vs 46.4% | 52.6% | 0.72 (0.93) | 0.2356 vs 0.2659 | FAIL (slope) |
| Deaths Maps 1-2 | season line | 1,885 | **3.541** / 3.791 / 3.694 | 59.6% vs 48.7% | 52.3% | 0.91 (0.91) | 0.2364 vs 0.2699 | PASS |
| Kills Map 3 | L10 line | 772 | **2.920** / 3.094 / 2.967 | 59.5% vs 54.1% | 56.2% | 1.20 (1.16) | 0.2328 vs 0.2552 | PASS |
| Kills Map 3 | blend line | 772 | **2.920** / 3.094 / 2.967 | 56.5% vs 51.4% | 54.4% | 1.24 (1.16) | 0.2421 vs 0.2628 | PASS |
| Kills Map 3 | season line | 772 | **2.920** / 3.094 / 2.967 | 53.8% vs 52.8% | 53.8% | 1.35 (0.93) | 0.2453 vs 0.2661 | FAIL (slope) |

## Development period

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 12,748 | **4.068** / 4.255 / 4.175 | 59.9% vs 52.3% | 54.6% | 0.92 (0.99) | 0.2346 vs 0.2562 | PASS |
| Kills Maps 1-2 | blend line | 12,748 | **4.068** / 4.255 / 4.175 | 57.7% vs 50.3% | 53.8% | 0.86 (0.95) | 0.2405 vs 0.2622 | PASS |
| Kills Maps 1-2 | season line | 12,748 | **4.068** / 4.255 / 4.175 | 58.2% vs 53.9% | 53.3% | 0.93 (1.01) | 0.2402 vs 0.2606 | PASS |
| Assists Maps 1-2 | L10 line | 12,748 | **7.886** / 8.231 / 8.028 | 59.5% vs 50.1% | 53.4% | 0.99 (1.08) | 0.2355 vs 0.2579 | PASS |
| Assists Maps 1-2 | blend line | 12,748 | **7.886** / 8.231 / 8.028 | 56.9% vs 47.7% | 52.5% | 1.02 (1.09) | 0.2415 vs 0.2651 | PASS |
| Assists Maps 1-2 | season line | 12,748 | **7.886** / 8.231 / 8.028 | 56.9% vs 51.2% | 51.7% | 0.96 (1.06) | 0.2429 vs 0.2655 | PASS |
| Deaths Maps 1-2 | L10 line | 12,748 | **3.474** / 3.672 / 3.604 | 60.0% vs 49.8% | 49.8% | 0.94 (0.99) | 0.2344 vs 0.2585 | PASS |
| Deaths Maps 1-2 | blend line | 12,748 | **3.474** / 3.672 / 3.604 | 58.4% vs 48.7% | 48.2% | 0.89 (0.95) | 0.2391 vs 0.2649 | PASS |
| Deaths Maps 1-2 | season line | 12,748 | **3.474** / 3.672 / 3.604 | 58.6% vs 52.4% | 47.2% | 0.81 (0.92) | 0.2397 vs 0.2636 | PASS |
| Kills Map 3 | L10 line | 4,826 | **2.748** / 2.861 / 2.783 | 58.9% vs 52.3% | 55.3% | 1.00 (0.90) | 0.2356 vs 0.2569 | PASS |
| Kills Map 3 | blend line | 4,826 | **2.748** / 2.861 / 2.783 | 56.0% vs 50.4% | 54.4% | 1.05 (0.88) | 0.2435 vs 0.2635 | PASS |
| Kills Map 3 | season line | 4,826 | **2.748** / 2.861 / 2.783 | 56.8% vs 54.2% | 54.2% | 0.87 (0.88) | 0.2435 vs 0.2613 | PASS |

MAE in bold is the model's (the published projection, the median); hit rates are the model's lean and the L10 lean on the same rows (the rows where the L10 leans; L10 ties are no lean); 'always UNDER' is the naive side at the same lines. Probabilities are the walk-forward calibrated ones (each week mapped by a fit on earlier weeks only).

## Calibration

Window chosen on the development period only (log-loss of the walk-forward calibrated P(lean), L10 lines, all markets): **all** days (scores: {"28": 2.65007, "56": 2.64845, "all": 2.64516}).

- Kills Maps 1-2, held out, L10 lines (bin: n / stated / hit): 50-55: 478 / 52.8 / 51.0; 55-60: 459 / 57.3 / 56.9; 60-65: 341 / 62.4 / 66.0; 65-70: 171 / 67.2 / 66.7; 70-75: 73 / 71.9 / 72.6; 75-80: 27 / 76.6 / 81.5; 80-85: 17 / 81.6 / 41.2
- Assists Maps 1-2, held out, L10 lines (bin: n / stated / hit): 50-55: 462 / 53.0 / 53.9; 55-60: 515 / 57.3 / 56.9; 60-65: 317 / 62.2 / 66.6; 65-70: 161 / 67.1 / 73.9; 70-75: 72 / 72.5 / 68.1; 75-80: 30 / 77.1 / 43.3; 80-85: 8 / 81.8 / 75.0; 85-90: 1 / 88.4 / 100.0
- Deaths Maps 1-2, held out, L10 lines (bin: n / stated / hit): 45-50: 64 / 49.6 / 50.0; 50-55: 364 / 52.6 / 53.0; 55-60: 315 / 57.5 / 60.6; 60-65: 302 / 62.4 / 61.3; 65-70: 235 / 67.4 / 61.3; 70-75: 129 / 72.3 / 68.2; 75-80: 88 / 77.2 / 78.4; 80-85: 48 / 81.7 / 77.1; 85-90: 16 / 86.5 / 75.0; 90-95: 3 / 93.2 / 100.0; 95-100: 2 / 95.2 / 50.0
- Kills Map 3, held out, L10 lines (bin: n / stated / hit): 45-50: 81 / 49.0 / 50.6; 50-55: 196 / 52.6 / 53.1; 55-60: 164 / 57.4 / 50.6; 60-65: 125 / 62.2 / 63.2; 65-70: 56 / 67.6 / 71.4; 70-75: 38 / 71.6 / 84.2; 75-80: 4 / 76.9 / 100.0; 80-85: 2 / 83.1 / 100.0; 85-90: 1 / 86.7 / 0.0

Production map (`model.CALIB`), fitted on the last window of rows at each line rule:

- L10 line: Kills Maps 1-2 a=0.0269, b=0.7054 (n 16199), Assists Maps 1-2 a=0.0413, b=0.6205 (n 16199), Deaths Maps 1-2 a=-0.0252, b=1.0325 (n 16199), Kills Map 3 a=-0.092, b=0.8885 (n 6265)
- blend line: Kills Maps 1-2 a=-0.0116, b=0.6705 (n 16199), Assists Maps 1-2 a=-0.021, b=0.5885 (n 16199), Deaths Maps 1-2 a=0.0237, b=0.9512 (n 16199), Kills Map 3 a=-0.0945, b=0.8314 (n 6265)
- season line: Kills Maps 1-2 a=0.0345, b=0.6044 (n 16199), Assists Maps 1-2 a=0.0766, b=0.4387 (n 16199), Deaths Maps 1-2 a=0.0243, b=0.8927 (n 16199), Kills Map 3 a=-0.085, b=0.8344 (n 6265)

## The fitted constants at the last refit

- Refit 2026-11-17T00:00:00Z: Elo temperature tau = 1.0209094499516207, series-strength sd sigma_p = 0.9955.
- Duration: {"a": 3.66419, "b": -0.16579, "c": 0.16567, "t": 0.17176, "e3": 0.04622, "median_min": 40.42, "n": 2195}.
- Dispersion d / series frailty variance s2 / residual bias: kills 1.5634 / 0.02958 / 0.9904; deaths 1.0 / 0.01525 / 0.9919; assists 1.4593 / 0.02281 / 0.9781.
- Elo (K 16.0): next-game log-loss dev 0.67714 (n 10260); split2 0.6572 (n 420); holdout 0.6576 (n 408).
- Options: `{"half_life": 20.0, "k_level": 8.0, "k_split": 12.0, "gamma": {"kills": 0.3, "assists": 0.3, "deaths": -0.3}, "use_sigma_p": true, "use_frailty": true, "use_tau": true, "use_tempo": true, "use_mr": true, "tiered": false, "ref_hl": 45.0, "dur_hl": 30.0, "decider": true, "level_window": 28, "level_alpha": {"kills": 0.0, "assists": 0.5, "deaths": 0.25}}`.
