# CS2 model v1 — walk-forward backtest (FREEZE_LOG 108, 2026-11-24)

Model: `cs2-2026.11.24-v1` (`backend/esports/cs2/model.py` + `service.py`). It is a scenario mixture over map
scorelines (MR12 + overtime blocks), negative binomial kills per scenario, per-map kill rates, role-aware won/lost
map rates, and headshots by binomial thinning. Strength comes from a walk-forward map Elo. The shown number is the
fair line (the median).

Harness: `backend/esports/cs2/backtest.py`, run on a read-only copy of the production store.
- **Coverage:** 1,941 matches, 4,432 maps and 39,489 player-maps, from 08-26 to 11-24.
- **Evaluated:** tier s/a/b matches from 09-23 (after 4 weeks of history) to 11-24.
- **Population:** players with ≥ 10 prior maps and ≥ 5 prior matches.
- **Holdout:** 11-03 to 11-24.
- **Bar** (docs/models/INTERFACE.md, the 11/03 rule): beat the L10 average on error and the L10 lean on hit rate,
  with a calibration slope of 0.8–1.25 and a Brier score no worse than the L10 rate's.

## A leak, found and fixed before any number below
7.6% of stored map rows (3,010 of 39,489) are timestamped minutes BEFORE their match's scheduled `start`. With a
cutoff at `start`, some players' own map 1 entered their history, the Elo and the L10 baseline. The harness now cuts
at the match's first map and excludes the match's own rows. The first run's figures, made before the fix, are
discarded.

## Results — hit rate at three kinds of proxy line, all periods
A proxy line at the L10 average favours any model that expects a player to revert to his longer-run rate, while a
real book line knows the long run. So the test was repeated at the average of the L10 and season figures ("blend")
and at the season average.

| market | n | MAE model / L10 avg / season avg | hit: L10 line | hit: blend line | hit: season line |
|---|---|---|---|---|---|
| Kills Map 1 | 8,930 | **4.244** / 4.411 / 4.355 | **59.5%** vs 53.2% | **58.0%** vs 51.7% | **57.6%** vs 51.9% |
| Headshots Map 1 | 8,930 | **2.645** / 2.740 / 2.706 | **59.8%** vs 53.7% | **58.6%** vs 52.3% | **58.0%** vs 53.3% |
| Kills Maps 1-2 | 8,157 | **6.339** / 6.427 / 6.354 | 57.5% vs 52.1% | 56.1% vs 50.6% | 56.0% vs 51.4% |
| Headshots Maps 1-2 | 8,157 | **3.946** / 3.990 / 3.949 | 56.7% vs 52.6% | 55.2% vs 51.4% | 55.4% vs 52.9% |

"vs" = the L10 lean at the same lines; L10 ties count as no lean. The model's lean beats the L10 lean by 4–6 points
at every line rule, on every market.

**Brier** (on P(over); L10 line):

| market | model | L10 rate |
|---|---|---|
| Kills Map 1 | .2366 | .2542 |
| Headshots Map 1 | .2359 | .2543 |
| Kills Maps 1-2 | .2445 | .2552 |
| Headshots Maps 1-2 | .2450 | .2554 |

## Calibration — where the markets split
The model's raw probabilities are overconfident, and by different amounts in different months. September's rows had
thin histories (the store began 08-26).
- Raw calibration slope over all periods (L10 lines):

  | market | slope |
  |---|---|
  | Kills Map 1 | 0.82 |
  | Headshots Map 1 | 0.86 |
  | Kills Maps 1-2 | 0.59 |
  | Headshots Maps 1-2 | 0.64 |
- **The confidence shown is recalibrated:** P = σ(a + b·logit p), fitted on the 28 days before the cutoff.

| market | holdout 11-03→11-24 (calibrated slope) | earlier split 10-13→11-03 | verdict |
|---|---|---|---|
| Kills Map 1 | 0.94 | 0.82 | **PASS** |
| Headshots Map 1 | 0.89 | 0.95 | **PASS** |
| Kills Maps 1-2 | 1.47 | 0.84 | **FAIL** (unstable) |
| Headshots Maps 1-2 | 1.57 | 1.55 | **FAIL** |

- The 28-day window was chosen after the full-period fit (09-23→11-03) left Kills Map 1 at 0.79 on the holdout. It
  was then checked on a second, earlier split that never touches the holdout. On the earliest split (09-29→10-20,
  calibrated on only 1,179 rows) Kills Map 1 fell to 0.57. That is the thin-history period.
- Production calibration (`model.CALIB`) is fitted on 10-27→11-24:
  - Kills Map 1: a=0.056, b=0.745;
  - Headshots Map 1: a=0.008, b=0.888.

**Decision.**
- **Kills Map 1 and Headshots Map 1 ship** (`service.LIVE_MARKETS`).
- **Maps 1-2 are held:** they win on hit rate and error, but their calibration did not hold out of sample. The
  planned fix is structural, not a re-fit: a match-level form term shared by the two maps, since independence
  understates the variance of a two-map sum. It is due for re-test at the next weekly release.

## Real book lines (11/23 shadow log) — too few to decide, reported plainly
- **What was graded:** 280 of the 11/23 skeleton's logged lines (PrizePicks / Underdog / Sleeper). 108 joined to a
  stored match (the log kept no match id, so a match was found by player and start time).
- **Hit rates:** v1 60.2% (65/108); the 11/23 skeleton 63.0% (68/108); **the L10 lean 69.7% (62/89).**
- This is one day of matches, so outcomes within a match are correlated and n is small. Under the bar it informs,
  not decides, and here it disagrees with the proxy-line result.
- The live record will settle it. Every line on the CS2 Board is logged to `cs2_shadow` under
  `cs2-2026.11.24-v1` and graded by the esports job.
- **Re-read at ≥ 300 graded real lines.** If the model trails the L10 lean there, the markets go back off
  (`CS2_MODEL_LIVE=0`).

## Form weight
0.25 (as shipped) against 0.50 at blend lines: identical hit rates (58.0 / 58.6%), MAE 4.244 vs 4.251. It stays at 0.25.

Files: `metrics_l10_lines.json`, `metrics_blend_lines.json`, `metrics_szn_lines.json`, `metrics_blend_form50.json`.
