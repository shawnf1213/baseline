# Dota 2 model — walk-forward backtest (dota2-2026.11.24-v1)

Generated 2026-11-24T21:10:31+00:00 by `backend/esports/dota2/backtest.py` on the local OpenDota store. Evaluated window 2026-01-20 → 2026-11-24; development period to 2026-09-29, the earlier out-of-sample split 2026-09-29 → 2026-10-27, the held-out last four weeks from 2026-10-27.

## Verdict per market (the INTERFACE bar, each market on its own)

PASS = MAE below the L10 average's, hit rate above the L10 lean's on the rows where the L10 leans, calibration slope of P(lean) in 0.8–1.25 and Brier no worse than the L10 rate — on the full walk-forward window AND on the held-out four weeks.

| market | L10 line (INTERFACE rule) | blend line | season line |
|---|---|---|---|
| Kills Maps 1-2 | **PASS** (all ✓, holdout ✓, n 1,566) | **PASS** (all ✓, holdout ✓, n 1,566) | **PASS** (all ✓, holdout ✓, n 1,566) |
| Assists Maps 1-2 | FAIL (all ✓, holdout ✗, n 1,566) | **PASS** (all ✓, holdout ✓, n 1,566) | FAIL (all ✓, holdout ✗, n 1,566) |
| Deaths Maps 1-2 | FAIL (all ✓, holdout ✗, n 1,566) | FAIL (all ✓, holdout ✗, n 1,566) | **PASS** (all ✓, holdout ✓, n 1,566) |
| Kills Map 3 | FAIL (all ✓, holdout ✗, n 667) | FAIL (all ✓, holdout ✗, n 667) | **PASS** (all ✓, holdout ✓, n 667) |

## Decision

- **Kills Maps 1-2 passes everywhere**: on the full window, the held-out four weeks, the earlier split and the
  development period, at all three line rules. It goes in `service.LIVE_MARKETS`.
- **Assists Maps 1-2, Deaths Maps 1-2 and Kills Map 3 are held.** All three win on hit rate at every line rule in every
  period, by 0.4 to 14 points, and their Brier is better than the L10 rate's everywhere.
  - What fails is the calibration slope in single months. The held-out slopes are assists 0.70 / 0.94 / 0.52, deaths
    0.72 / 0.73 / 0.85 and map 3 1.30 / 1.62 / 0.96 (L10 / blend / season lines).
  - Assists also lost on MAE in the earlier split: 7.912 against the L10 average's 7.761.
  - CS2's maps 1-2 were held for the same kind of failure (FREEZE_LOG 108). A market that is right on the side but
    not stable on the stated chance is not shown.
- **Production confidence** (`model.CALIB`) uses the **season-line** map, fitted on every walk-forward row: Kills Maps
  1-2 a = 0.0345, b = 0.604. Of the three proxy lines, a book's line is most like the season average, which knows the
  long run. That map is also the most conservative; the L10-line map would be b = 0.705. The raw model is
  over-confident for maps-1-2 sums out of sample, and the map absorbs that. The raw P(lean) slopes on the two late
  splits are Kills Maps 1-2 0.60 / 0.65 and assists 0.28 / 0.46.
- **End-to-end on the local store**, the service builds its context from a year of rows in 3.6 s and prices a line in
  ~18 ms.

Reproduce (tables regenerate; this narrative was passed with `--notes`):
`cd backend && py -3 -m esports.dota2.backfill --since 2025-10-20T00:00:00Z --db sqlite:///esports/dota2/_data/dota2.sqlite`,
then `py -3 -m esports.dota2.backtest --db esports/dota2/_data/dota2.sqlite --out ../analysis/dota2_backtest`.

## The model in brief (`backend/esports/dota2/`)

Per game, a player's count follows NB(mean = level × A(position, result) × (minutes / 34)^beta(position, result) ×
exp(kappa(position, result) × mean rating) × opponent factor × series frailty).

The result's probability comes from a walk-forward game Elo. The length comes from a duration model. The mixture runs
over **series strength × result × 8 equal-probability lengths × 5 frailty nodes** (NORTH_STAR rule 5). The shown number
is the median of the mixture; the confidence is P(lean) recalibrated walk-forward. Each term was diagnosed on the
development period (2026-01-20 → 09-28):

- **Result.** A winner's kills per minute are 1.5–1.95× a loser's, by position. A loser's deaths are 1.5–2× a winner's.
  Assists are 1.85× higher in a win.
- **Length, not linear.** A stomp is kill-dense for the winner and kill-poor for the loser; a long game is close.
  - A position 1's kills on a win grow like minutes^0.45–0.55, and on a loss like minutes^1.6–1.9.
  - A position 5's kills on a win barely grow (beta ≈ 0.1).
  - A per-minute rate × duration model mispriced both tails, so A, beta and kappa are fitted by Poisson regression per
    position, stat and result. The fit is recency-weighted (45-day half-life) over the 120 days before each refit.
- **Position 1–5 from farm priority.** The order of GPM within the team splits cores (top three) from supports.
  - Where OpenDota parsed the lanes: mid is position 2, the safe-lane core 1 and the offlane core 3; the offlane
    support is 4 and the safe-lane support 5.
  - The player's position is the mode over his newest 30 games. Positions 1–2 take 26–28% of their team's kills,
    position 5 about 10%.
  - His level shrinks toward his position (8 pseudo-games), with a 20-game history half-life.
  - His won/lost split shrinks toward his own level (12 pseudo-games), so a dominant team's carry keeps his level in
    the rare loss.
- **Level of play (kappa).** Lower-level Dota is bloodier. Tier-3 ("excluded") best-of-threes run 30.8 minutes at
  1.90 kills a minute; tier 1–2 run 39.4 minutes at 1.40. The two teams' mean pre-game rating enters every curve.
  - A first version split the curves by tier instead. Players whose history was mostly tier 3 were then under-projected
    by 15–17% in tier 1–2 games. The pooled curves with the rating term removed that gradient, down to 0.98–1.03 in
    every band.
- **Strength.** A game Elo over every stored non-junk game, never a current ranking. K was chosen on the development
  period by next-game log-loss: K 16 / K_new 32 scored 0.6771, against 0.6805 at CS2's 32/48.
  - Dota results are noisy, and the young ratings were over-confident, so p uses a logit temperature tau. It is refit
    walk-forward and rose from 0.72 in January to 1.02 in November as the ratings matured.
- **Series strength.** Best-of-threes end 2-0 58.7% of the time, against 51.8% predicted by independent games at the
  calibrated p. So the series' game-win chance is drawn logit-normally (sd ≈ 0.9–1.0, refit walk-forward), centred so
  that the single-game chance is unchanged.
  - This widens the maps 1-2 sum, and it is what prices map 3. CS2's maps 1-2 failed calibration on exactly this
    independence assumption.
- **Duration.** log(minutes) = a + b × winner's Elo edge + c × mean rating + t × (both teams' recent tempo) +
  e3 × decider + residual quantiles. It is fitted on tier 1–2 games with a 30-day half-life, because pro games grew
  ~0.6 minutes a month through 2026.
  - A favourite's win is a stomp (b ≈ −0.16), stronger teams play longer (c ≈ +0.17–0.37), and some teams play long
    games (t ≈ +0.17–0.32).
  - A decider runs longer: e3 ≈ +0.05–0.09, or +5–9%.
- **Map 3 is priced conditional on being played** (books void it after a 2-0).
  - In a BO3 the strength nodes are re-weighted by P(1-1 | p) = 2p(1 − p): reaching a decider is evidence the teams
    are close. The game also takes the decider's longer length.
  - In a BO5 map 3 is always played and is priced unconditionally.
  - A Board row does not say the format. The service assumes a BO3 unless it is passed `series_type`.
- **Opponent factor.** CS2's form, exp(−γ × (R_opp − R_ref) / 400) with γ = 0.30 (deaths −0.30), is used as is,
  not tuned.
- **Dispersion and frailty.** These are method of moments on walk-forward residuals of known games: the
  within-series covariance gives the shared frailty variance, and the remainder gives the within-game NB ratio.
  - Last refit: kills d 1.56, s2 0.030; deaths d 1.00, s2 0.015; assists d 1.46, s2 0.023.
- **Heroes** are unknown before the draft and are not used.

## Data (OpenDota, `client.py`)

- **Rate limits.** The free tier allows 60 calls a minute and 3,000 a day per IP; both were read from the response
  headers on 11/24. The Board's hit windows (`src/books/dota_logs.py`) spend from the same IP, so the package keeps its
  own cap (600 a day) and the same per-host pacing.
- **The explorer.** One `/explorer?sql=` call lists a month of games (~2,500 rows).
  - Queries time out at ~15 s, and `player_matches` has no time index. Player rows are therefore read by match_id list,
    which costs 0.5 s for 3,000 rows.
  - The 13-month backfill (2025-10-20 → 2026-11-24) cost **103 calls in 4 minutes**: 21,813 games, 209,270
    player-games and 10,360 series. A 3-day refresh costs 3–5 calls.
- **Junk leagues.** Streamer shows, and in-house leagues that file dozens of games under one series id, are listed
  but never read: 886 games in 12 leagues.

## Population and baselines

- **Evaluated series.** Complete series (BO2 / BO3 / BO5) in OpenDota's premium and professional leagues, the tier 1–2
  books post lines on. Tier 3 feeds histories and ratings only.
  - Players need 10 or more prior games, plus 5 prior maps-1-2 values for the maps 1-2 markets.
- **Cut and exclusion.** Every series is cut at its first game's start, and its own games are excluded from every
  history (the CS2 leak).
- **The L10 baseline.** For maps 1-2 it is the player's last 10 maps-1-2 sums. The season average is his values over
  the 180 days before the cut.
  - For map 3 it is his last 10 **single games**. A map-3-only history is a decider history, about a third of his
    series, too thin for an L10.
  - The Board shows no hit window for map 3 today (`dota_logs` covers only maps 1-2), so members had no L10 for that
    market at all.

## Development, disclosed

Every structural choice below was made on development-period rows only (series before 2026-09-29). The earlier split
and the held-out weeks were first scored by the final run, once.

1. **First smoke run** (all-tier curves and durations, March slice): projected means 7–14% under the actuals.
   Diagnosis: tier 3 plays shorter, bloodier games.
2. **Tier-group curves and tier 1–2 durations**: still 6–7% low. Diagnosis: stronger teams play longer games, and team
   tempo matters. Mean rating and tempo were added to the duration model.
3. **First full development run**: kills maps 1-2 projected 9.69 against 10.30 actual.
   - Two causes were found. Durations lagged the 2026 trend by 2–5%, and deciders ran +9%.
   - Separately, residuals given the real lengths were still +4–5%. They were concentrated in players with tier-3-heavy
     histories (+15–17%).
   - Fixes: recency weights, the decider term and the rating term kappa.
4. **Variants** (each a full development run): history half-life 20, no level shrinkage, pooled curves, no rating
   term.
   - The pooled curves with kappa removed the history gradient: the rate bias went from 1.044 to 1.010.
   - The tier split was dropped.
5. **Last choices**:
   - Half-life 20 against 40: 20 had better MAE on every market.
   - CS2's opponent γ = 0.30 against none: γ helped deaths (MAE 3.552 → 3.485) and changed little elsewhere.
   - Duration half-life 30 against 15 days: indistinguishable, so 30 was kept.
   - The calibration window (28 days / 56 days / everything before) was chosen by development-period log-loss. It
     picked everything before.

Development-period figures, Kills Maps 1-2 at the L10 line (MAE model vs L10 average / hit vs L10 lean / P(lean)
slope / mean projected vs actual). The development runs calibrated on a 28-day window, so their slopes differ from the
final run's:

| step | MAE | hit | slope | mean |
|---|---|---|---|---|
| 3 (first full run) | 4.121 vs 4.255 | 59.2% vs 52.3% | 0.83 | 9.69 vs 10.30 |
| 4 (kappa, recency, decider; tier curves) | 4.117 | 59.4% | 0.87 | 9.56 |
| 4 (pooled curves) | 4.074 | 59.6% | 0.85 | 10.01 |
| 5 (pooled, half-life 20, γ 0.30) = **v1** | 4.068 | 59.9% | 0.86 | 10.16 |

After the final run one harness bug was fixed: the production map had been fitted on 28 days rather than on the
window the development period chose. It is now fitted on every row. Nothing in any table changed.

## What flatters these numbers

- **Proxy lines.**
  - L10-average lines carry the L10's noise. A model that regresses to a longer mean beats a noisy line by more than
    it would beat a book's. The blend and season lines are the closer references. On the full window the hit-rate
    margins are 2–7 points at the season line and 5–11 at the blend, against 7–11 at the L10 line.
  - No real book lines were graded. `book_line_moves` is in the production database, which this run does not touch,
    and Dota polling began 11/23.
- **Rows are not independent.** Ten players share each series, and a period's meta shift moves all of them together:
  early October 2026 ran 5% under projection on assists. The effective n is far below the row count, and a single
  month's slope is noisy. Map 3's held-out slope rests on 667 rows.
- **The population is every player with 10+ games** in a complete tier 1–2 series, not only the players books
  price. Complete series only: a series missing a game is not scored.
- **In-sample choices.** The structural choices were made on the development period, so its figures (and the full
  window's, which contains it) are optimistic. The two later periods are the honest read.
- **The junk-league flag** uses league game counts over the whole store. It defines the population, not any input.
- **The Elo starts cold** on 2025-10-20. Ratings in early 2026 are young (tau 0.72), and so are the mean ratings
  kappa reads.

## What the lead must decide

1. **Wiring.** `REGISTRY["dota2"]` names `esports.dota2.model`; the interface is in **`esports.dota2.service`** (as
   CS2's). Two things are still needed:
   - a data job: `backfill.run(days=400)` once, then `backfill.run(days=3)` every 6 h;
   - the store bound (`store.init()`, ESPORTS_DB_URL or the backend engine).
2. **Whether to show Kills Maps 1-2** (`LIVE_DEFAULT`), and whether the held markets should wait for a structural fix
   rather than a re-fit. The likely fix is a short-window level correction for meta shifts.
3. **Shadow logging.** `dota2_shadow` and `log_shadow` exist, but no job grades them yet. CS2's `esports/jobs.py`
   pattern would.

## Full walk-forward window

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 16,199 | **4.091** / 4.263 / 4.190 | 59.6% vs 52.1% | 54.4% | 0.92 (0.97) | 0.2356 vs 0.2564 | PASS |
| Kills Maps 1-2 | blend line | 16,199 | **4.091** / 4.263 / 4.190 | 57.4% vs 50.1% | 53.6% | 0.89 (0.95) | 0.2410 vs 0.2624 | PASS |
| Kills Maps 1-2 | season line | 16,199 | **4.091** / 4.263 / 4.190 | 58.0% vs 53.6% | 53.3% | 0.94 (0.98) | 0.2407 vs 0.2608 | PASS |
| Assists Maps 1-2 | L10 line | 16,199 | **7.859** / 8.154 / 7.971 | 59.4% vs 50.3% | 53.5% | 0.86 (0.97) | 0.2368 vs 0.2573 | PASS |
| Assists Maps 1-2 | blend line | 16,199 | **7.859** / 8.154 / 7.971 | 56.6% vs 48.2% | 52.8% | 0.90 (0.96) | 0.2422 vs 0.2642 | PASS |
| Assists Maps 1-2 | season line | 16,199 | **7.859** / 8.154 / 7.971 | 56.9% vs 51.8% | 52.4% | 0.88 (0.98) | 0.2428 vs 0.2641 | PASS |
| Deaths Maps 1-2 | L10 line | 16,199 | **3.477** / 3.684 / 3.615 | 60.4% vs 49.6% | 50.0% | 0.92 (0.96) | 0.2338 vs 0.2585 | PASS |
| Deaths Maps 1-2 | blend line | 16,199 | **3.477** / 3.684 / 3.615 | 59.1% vs 48.5% | 48.7% | 0.88 (0.94) | 0.2384 vs 0.2648 | PASS |
| Deaths Maps 1-2 | season line | 16,199 | **3.477** / 3.684 / 3.615 | 59.3% vs 52.1% | 47.9% | 0.83 (0.92) | 0.2390 vs 0.2641 | PASS |
| Kills Map 3 | L10 line | 6,265 | **2.782** / 2.901 / 2.824 | 58.9% vs 52.3% | 55.5% | 1.02 (0.94) | 0.2354 vs 0.2568 | PASS |
| Kills Map 3 | blend line | 6,265 | **2.782** / 2.901 / 2.824 | 56.0% vs 50.6% | 54.6% | 1.09 (0.94) | 0.2430 vs 0.2631 | PASS |
| Kills Map 3 | season line | 6,265 | **2.782** / 2.901 / 2.824 | 56.4% vs 54.1% | 54.2% | 0.92 (0.88) | 0.2438 vs 0.2615 | PASS |

## Held-out last four weeks

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 1,566 | **4.079** / 4.258 / 4.140 | 60.1% vs 51.1% | 52.9% | 0.92 (1.09) | 0.2377 vs 0.2561 | PASS |
| Kills Maps 1-2 | blend line | 1,566 | **4.079** / 4.258 / 4.140 | 55.2% vs 47.9% | 51.3% | 1.11 (1.03) | 0.2440 vs 0.2662 | PASS |
| Kills Maps 1-2 | season line | 1,566 | **4.079** / 4.258 / 4.140 | 55.6% vs 50.7% | 52.3% | 1.10 (0.88) | 0.2445 vs 0.2651 | PASS |
| Assists Maps 1-2 | L10 line | 1,566 | **7.682** / 8.001 / 7.676 | 59.5% vs 50.8% | 52.9% | 0.70 (1.02) | 0.2374 vs 0.2556 | FAIL (slope) |
| Assists Maps 1-2 | blend line | 1,566 | **7.682** / 8.001 / 7.676 | 55.5% vs 47.7% | 52.9% | 0.94 (0.96) | 0.2431 vs 0.2658 | PASS |
| Assists Maps 1-2 | season line | 1,566 | **7.682** / 8.001 / 7.676 | 56.6% vs 50.5% | 53.0% | 0.52 (0.91) | 0.2441 vs 0.2690 | FAIL (slope) |
| Deaths Maps 1-2 | L10 line | 1,566 | **3.436** / 3.647 / 3.608 | 62.8% vs 48.8% | 47.5% | 0.72 (0.85) | 0.2338 vs 0.2579 | FAIL (slope) |
| Deaths Maps 1-2 | blend line | 1,566 | **3.436** / 3.647 / 3.608 | 61.6% vs 49.3% | 48.3% | 0.73 (0.87) | 0.2365 vs 0.2630 | FAIL (slope) |
| Deaths Maps 1-2 | season line | 1,566 | **3.436** / 3.647 / 3.608 | 61.2% vs 53.1% | 47.8% | 0.85 (0.91) | 0.2370 vs 0.2612 | PASS |
| Kills Map 3 | L10 line | 667 | **2.868** / 2.966 / 2.954 | 57.6% vs 50.4% | 55.8% | 1.30 (1.09) | 0.2368 vs 0.2582 | FAIL (slope) |
| Kills Map 3 | blend line | 667 | **2.868** / 2.966 / 2.954 | 55.3% vs 51.7% | 55.8% | 1.62 (1.40) | 0.2407 vs 0.2602 | FAIL (slope) |
| Kills Map 3 | season line | 667 | **2.868** / 2.966 / 2.954 | 56.5% vs 54.7% | 55.2% | 0.96 (0.97) | 0.2439 vs 0.2582 | PASS |

## Earlier out-of-sample split

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 1,885 | **4.258** / 4.316 / 4.337 | 57.7% vs 51.8% | 54.2% | 0.83 (0.80) | 0.2405 vs 0.2575 | PASS |
| Kills Maps 1-2 | blend line | 1,885 | **4.258** / 4.316 / 4.337 | 56.9% vs 50.6% | 53.8% | 0.89 (0.90) | 0.2417 vs 0.2601 | PASS |
| Kills Maps 1-2 | season line | 1,885 | **4.258** / 4.316 / 4.337 | 58.4% vs 53.4% | 53.9% | 0.90 (0.90) | 0.2406 vs 0.2591 | PASS |
| Assists Maps 1-2 | L10 line | 1,885 | **7.912** / 7.761 / 7.833 | 57.9% vs 51.1% | 54.6% | 0.40 (0.59) | 0.2454 vs 0.2553 | FAIL (mae, slope) |
| Assists Maps 1-2 | blend line | 1,885 | **7.912** / 7.761 / 7.833 | 54.2% vs 51.7% | 54.7% | 0.56 (0.56) | 0.2474 vs 0.2572 | FAIL (mae, slope) |
| Assists Maps 1-2 | season line | 1,885 | **7.912** / 7.761 / 7.833 | 57.3% vs 56.9% | 55.9% | 0.76 (0.81) | 0.2425 vs 0.2507 | FAIL (mae, slope) |
| Deaths Maps 1-2 | L10 line | 1,885 | **3.540** / 3.791 / 3.694 | 61.8% vs 48.7% | 53.5% | 1.03 (1.01) | 0.2297 vs 0.2592 | PASS |
| Deaths Maps 1-2 | blend line | 1,885 | **3.540** / 3.791 / 3.694 | 60.6% vs 46.4% | 52.6% | 0.80 (0.93) | 0.2355 vs 0.2659 | FAIL (slope) |
| Deaths Maps 1-2 | season line | 1,885 | **3.540** / 3.791 / 3.694 | 59.6% vs 48.7% | 52.3% | 0.97 (0.92) | 0.2364 vs 0.2699 | PASS |
| Kills Map 3 | L10 line | 772 | **2.920** / 3.094 / 2.967 | 59.5% vs 54.1% | 56.2% | 1.20 (1.16) | 0.2328 vs 0.2552 | PASS |
| Kills Map 3 | blend line | 772 | **2.920** / 3.094 / 2.967 | 56.5% vs 51.4% | 54.4% | 1.24 (1.16) | 0.2421 vs 0.2628 | PASS |
| Kills Map 3 | season line | 772 | **2.920** / 3.094 / 2.967 | 53.8% vs 52.8% | 53.8% | 1.35 (0.93) | 0.2453 vs 0.2661 | FAIL (slope) |

## Development period

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 12,748 | **4.068** / 4.255 / 4.175 | 59.9% vs 52.3% | 54.6% | 0.92 (0.99) | 0.2346 vs 0.2562 | PASS |
| Kills Maps 1-2 | blend line | 12,748 | **4.068** / 4.255 / 4.175 | 57.7% vs 50.3% | 53.8% | 0.86 (0.95) | 0.2405 vs 0.2622 | PASS |
| Kills Maps 1-2 | season line | 12,748 | **4.068** / 4.255 / 4.175 | 58.2% vs 53.9% | 53.3% | 0.93 (1.01) | 0.2402 vs 0.2606 | PASS |
| Assists Maps 1-2 | L10 line | 12,748 | **7.873** / 8.231 / 8.028 | 59.6% vs 50.1% | 53.4% | 0.94 (1.05) | 0.2354 vs 0.2579 | PASS |
| Assists Maps 1-2 | blend line | 12,748 | **7.873** / 8.231 / 8.028 | 57.1% vs 47.7% | 52.5% | 0.95 (1.05) | 0.2414 vs 0.2651 | PASS |
| Assists Maps 1-2 | season line | 12,748 | **7.873** / 8.231 / 8.028 | 56.9% vs 51.2% | 51.7% | 0.96 (1.03) | 0.2427 vs 0.2655 | PASS |
| Deaths Maps 1-2 | L10 line | 12,748 | **3.473** / 3.672 / 3.604 | 59.9% vs 49.8% | 49.8% | 0.93 (0.97) | 0.2344 vs 0.2585 | PASS |
| Deaths Maps 1-2 | blend line | 12,748 | **3.473** / 3.672 / 3.604 | 58.6% vs 48.7% | 48.2% | 0.92 (0.95) | 0.2390 vs 0.2649 | PASS |
| Deaths Maps 1-2 | season line | 12,748 | **3.473** / 3.672 / 3.604 | 59.0% vs 52.4% | 47.2% | 0.81 (0.92) | 0.2396 vs 0.2636 | PASS |
| Kills Map 3 | L10 line | 4,826 | **2.748** / 2.861 / 2.783 | 58.9% vs 52.3% | 55.3% | 1.00 (0.90) | 0.2356 vs 0.2569 | PASS |
| Kills Map 3 | blend line | 4,826 | **2.748** / 2.861 / 2.783 | 56.0% vs 50.4% | 54.4% | 1.05 (0.88) | 0.2435 vs 0.2635 | PASS |
| Kills Map 3 | season line | 4,826 | **2.748** / 2.861 / 2.783 | 56.8% vs 54.2% | 54.2% | 0.87 (0.88) | 0.2435 vs 0.2613 | PASS |

MAE in bold is the model's (the published projection, the median); hit rates are the model's lean and the L10 lean on the same rows (the rows where the L10 leans; L10 ties are no lean); 'always UNDER' is the naive side at the same lines. Probabilities are the walk-forward calibrated ones (each week mapped by a fit on earlier weeks only).

## Calibration

Window chosen on the development period only (log-loss of the walk-forward calibrated P(lean), L10 lines, all markets): **all** days (scores: {"28": 2.64989, "56": 2.6484, "all": 2.64504}).

- Kills Maps 1-2, held out, L10 lines (bin: n / stated / hit): 50-55: 478 / 52.8 / 51.0; 55-60: 459 / 57.3 / 56.9; 60-65: 341 / 62.4 / 66.0; 65-70: 171 / 67.2 / 66.7; 70-75: 73 / 71.9 / 72.6; 75-80: 27 / 76.6 / 81.5; 80-85: 17 / 81.6 / 41.2
- Assists Maps 1-2, held out, L10 lines (bin: n / stated / hit): 50-55: 478 / 53.0 / 54.0; 55-60: 504 / 57.4 / 57.1; 60-65: 309 / 62.2 / 67.3; 65-70: 163 / 67.1 / 74.2; 70-75: 69 / 72.5 / 66.7; 75-80: 33 / 77.0 / 51.5; 80-85: 9 / 81.8 / 66.7; 85-90: 1 / 88.6 / 100.0
- Deaths Maps 1-2, held out, L10 lines (bin: n / stated / hit): 45-50: 60 / 49.5 / 48.3; 50-55: 370 / 52.5 / 53.8; 55-60: 315 / 57.5 / 60.0; 60-65: 298 / 62.4 / 61.1; 65-70: 234 / 67.4 / 60.7; 70-75: 132 / 72.3 / 68.9; 75-80: 88 / 77.2 / 78.4; 80-85: 48 / 81.8 / 77.1; 85-90: 15 / 86.3 / 73.3; 90-95: 4 / 92.5 / 100.0; 95-100: 2 / 95.2 / 50.0
- Kills Map 3, held out, L10 lines (bin: n / stated / hit): 45-50: 81 / 49.0 / 50.6; 50-55: 196 / 52.6 / 53.1; 55-60: 164 / 57.4 / 50.6; 60-65: 125 / 62.2 / 63.2; 65-70: 56 / 67.6 / 71.4; 70-75: 38 / 71.6 / 84.2; 75-80: 4 / 76.9 / 100.0; 80-85: 2 / 83.1 / 100.0; 85-90: 1 / 86.7 / 0.0

Production map (`model.CALIB`), fitted on the last window of rows at each line rule:

- L10 line: Kills Maps 1-2 a=0.0269, b=0.7054 (n 16199), Assists Maps 1-2 a=0.0375, b=0.6384 (n 16199), Deaths Maps 1-2 a=-0.028, b=1.0401 (n 16199), Kills Map 3 a=-0.092, b=0.8885 (n 6265)
- blend line: Kills Maps 1-2 a=-0.0116, b=0.6705 (n 16199), Assists Maps 1-2 a=0.0082, b=0.5668 (n 16199), Deaths Maps 1-2 a=0.0281, b=0.9452 (n 16199), Kills Map 3 a=-0.0945, b=0.8314 (n 6265)
- season line: Kills Maps 1-2 a=0.0345, b=0.6044 (n 16199), Assists Maps 1-2 a=0.068, b=0.4613 (n 16199), Deaths Maps 1-2 a=0.0478, b=0.8543 (n 16199), Kills Map 3 a=-0.085, b=0.8344 (n 6265)

## The fitted constants at the last refit

- Refit 2026-11-17T00:00:00Z: Elo temperature tau = 1.0209094499516207, series-strength sd sigma_p = 0.9955.
- Duration: {"a": 3.66419, "b": -0.16579, "c": 0.16567, "t": 0.17176, "e3": 0.04622, "median_min": 40.42, "n": 2195}.
- Dispersion d / series frailty variance s2 / residual bias: kills 1.5634 / 0.02958 / 0.9904; deaths 1.0 / 0.01525 / 0.9919; assists 1.4593 / 0.02281 / 0.9781.
- Elo (K 16.0): next-game log-loss dev 0.67714 (n 10260); split2 0.6572 (n 420); holdout 0.6576 (n 408).
- Options: `{"half_life": 20.0, "k_level": 8.0, "k_split": 12.0, "gamma": {"kills": 0.3, "assists": 0.3, "deaths": -0.3}, "use_sigma_p": true, "use_frailty": true, "use_tau": true, "use_tempo": true, "use_mr": true, "tiered": false, "ref_hl": 45.0, "dur_hl": 30.0, "decider": true}`.
