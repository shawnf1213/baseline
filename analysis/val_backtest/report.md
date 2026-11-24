# Valorant model — walk-forward backtest (val-2026.11.24-v1)

Generated 2026-11-24T22:37:57+00:00 by `backend/esports/val/backtest.py` on the local bo3.gg store. Evaluated window 2026-02-02 → 2026-11-24; development period to 2026-09-28, the earlier out-of-sample split 2026-09-28 → 2026-10-27, the held-out last four weeks from 2026-10-27.

## Verdict per market (the INTERFACE bar, each market on its own)

PASS = MAE below the L10 average's, hit rate above the L10 lean's on the rows where the L10 leans, calibration slope of P(lean) in 0.8–1.25 and Brier no worse than the L10 rate — on the full walk-forward window AND the held-out four weeks AND the earlier split.

| market | L10 line (INTERFACE rule) | blend line | season line |
|---|---|---|---|
| Kills Maps 1-2 | FAIL (all ✓, split2 ✗, holdout ✗, n 749) | FAIL (all ✓, split2 ✗, holdout ✓, n 749) | **PASS** (all ✓, split2 ✓, holdout ✓, n 749) |
| Kills Map 1 | **PASS** (all ✓, split2 ✓, holdout ✓, n 782) | FAIL (all ✓, split2 ✗, holdout ✓, n 782) | FAIL (all ✓, split2 ✓, holdout ✗, n 782) |

## Decision

- **Both markets beat the members' baselines everywhere on the side and on error.** In every period (development,
  earlier split, held-out weeks) and at every proxy-line rule, the model's MAE is below the L10 average's, its lean
  beats the L10 lean on the same rows by 4–14 points, and its Brier is better than the L10 rate's.
- **What splits is the calibration slope in the two late periods, which are small** (624 rows; 749 / 782 rows — the
  October–November off-season):
  - **Kills Maps 1-2** passes every period at the **season line**. At the L10 line its slope is 1.73 in the earlier
    split (under-confident) and 0.59 in the held-out weeks (over-confident); at the blend line 1.49 in the earlier split.
  - **Kills Map 1** passes every period at the **L10 line** (the INTERFACE rule, the CS2 precedent). Its slope is 0.79
    at the blend line in the earlier split and 1.42 (under-confident) at the season line in the held-out weeks.
  - At ~700 rows a slope's standard error is ~0.2–0.25, and the misses go both ways. But 5 of the 12 late-period checks
    miss, so this is not stable enough to call a pass under the Dota 2 precedent (pass at all three line rules).
- **Against the naive side.** The model's lean is one-sided: over the full window it says OVER on only 31–35% of rows,
  and UNDER wins 53% of the time at these lines. Every row, against always-UNDER / always-OVER at the same lines (whichever side was better):

  | market | line | all weeks | earlier split | held-out weeks |
  |---|---|---|---|---|
  | Kills Maps 1-2 | L10 | 59.0% vs 53.1% | 62.2% vs 56.7% | **53.7% vs 53.4% (OVER)** |
  | Kills Maps 1-2 | blend | 58.2% vs 52.9% | 60.3% vs 56.6% | 55.5% vs 52.9% (OVER) |
  | Kills Maps 1-2 | season | 57.8% vs 53.0% | 60.3% vs 57.2% | 58.2% vs 52.5% (OVER) |
  | Kills Map 1 | L10 | 59.9% vs 53.5% | 62.0% vs 55.0% | 58.4% vs 50.1% |
  | Kills Map 1 | blend | 59.0% vs 53.4% | 61.4% vs 55.3% | 59.2% vs 51.0% (OVER) |
  | Kills Map 1 | season | 59.2% vs 53.5% | 63.3% vs 55.8% | 60.2% vs 51.8% (OVER) |

  In the held-out weeks the actuals ran high and the naive side flipped to OVER. At the L10 line, Kills Maps 1-2 then
  only tied always-OVER — the same cell whose calibration slope is 0.59.
- **`service.LIVE_MARKETS` is empty.** Nothing is shown until the lead and the operator decide (below).
- **End to end on the local store:** the service reads a year of rows in 2.4 s, builds its context in 0.9 s and prices
  a line in ~16 ms.

## What the lead must decide

1. **Wiring.** `REGISTRY["val"]` names `esports.val.model`. The interface (`project`, `price_board`, `search`,
   `player_log`, `MARKETS`, `LIVE_MARKETS`, `MODEL_VERSION`, `ready`, `display_drivers`) is in
   **`esports.val.service`**, as CS2's and Dota 2's are, so the registry should be repointed there.
2. **Whether to show a market.** There are three options:
   - (a) hold both and grade the shadow log first: `service.run_shadow()` and `service.grade_pending()` exist and are
     unscheduled; re-read at ~300 graded real lines, the CS2 plan;
   - (b) ship **Kills Maps 1-2** on the season-line verdict. It is the only Valorant market Underdog posts (69–74 lines
     on 11/24), and a book's line is closest to the season average;
   - (c) ship **Kills Map 1** on the INTERFACE (L10-line) verdict. No book posted a Valorant map-1 line on 11/24, so it
     would show only on the Projections tab.

   The production confidence map (`model.CALIB`) is the season-line one in every case.
3. **The data job.**
   - Run `backfill.run(days=400)` once, or copy `esports/val/_data/val.sqlite`, then `backfill.run(days=3)` every 6 h.
     That costs 1–2 calls per match; a match bo3 has not parsed yet is re-read for 72 h without spending attempts.
   - Bind the store with `store.init()` (ESPORTS_DB_URL or the backend engine). The `val_*` tables are new.
4. **Staleness.** `service.STALE_DAYS` is 150, not Dota's 60. The off-season is ~3 months: 11/24's Kickoff-qualifier
   board was mostly EMEA players last seen in July–September. At 60 days, 22 of the 63 matched names on that board
   could not be priced; at 150, 7 cannot.
5. **Headshots stay out.** bo3's `head_shots` counts head hits, not headshot kills (19 head hits on 21 kills in the
   fixture). Whether PrizePicks' Valorant "Headshots" means the same thing was not confirmed.

## The model in brief (`backend/esports/val/`)

Kills on a map, given its scoreline, follow NB(mean = u × (A × rounds won + B × rounds lost), d), where A and B are the
player's kills per won round and per lost round. The scoreline comes from a mixture over every way a Valorant map can
end. Maps 1-2 add two maps that share a series strength and the player's form. The shown number is the median of the
mixture; the confidence is P(lean) through the calibration map.

- **Valorant's scorelines, not CS2's.** A map is first to 13. At 12-12, overtime is win-by-two with no cap, so a map
  ends 13-0…13-11, 14-12, 15-13, 16-14, … (and mirrored).
  - With a per-round chance q: 13-k has probability C(12+k, k) q^13 p^k, 12-12 has T = C(24, 12) q^12 p^12, and
    (14+j)-(12+j) has T (2qp)^j q².
  - The overtime terms sum to T (q²+p²)/(1−2qp) = T, so the set sums to 1 exactly. The table is cut after 12 overtime
    pairs, with the tail put on the last pair. Tests pin the sum and the closed-form map-win chance.
  - 11 of 5,683 development-period map scores fall outside the set (data glitches such as 18-3 and 0-1). There is no
    13-12 and no CS2-style 16-12.
- **Kills come round by round, by agent role.** Kills per won round w and per lost round l are fitted per role
  (Poisson, no intercept, trailing 180 days). At the last refit:

  | role | w (won round) | l (lost round) |
  |---|---|---|
  | duelist | 1.14 | 0.38 |
  | sentinel | 0.99 | 0.41 |
  | controller | 0.92 | 0.41 |
  | initiator | 0.87 | 0.40 |

  - A duelist wins rounds by fragging and dies first in the ones his team loses.
  - The linear form holds: on the development period, actual over expected kills is 0.99–1.02 for wins and losses
    that are close, middling, stomps or overtime.
  - Total kills per round are flat across tiers (S 6.91, A 6.88, B 6.95) and across the two teams' mean rating, so
    there is no tier or level-of-play term.
  - This is the won-map / lost-map split done at the round level: a 13-3 win and a 13-11 win are different maps for a
    fragger.
- **The role is bo3's own.** Every player-map carries `vlr_agent_role_id`, and each of the 30 agents maps to exactly one
  role in every stored player-map.
  - The agent is picked after the veto, so the upcoming role is the mix of his newest 20 maps, recency-weighted.
  - His level is measured against the role he actually played on each map.
- **Level.** His kills over what his role would score on the same rounds. It is recency-weighted (half-life 20 maps,
  newest 80) and shrunk toward 1 with 12 pseudo-maps.
- **Strength.** A walk-forward map Elo: every map is a result, K 40 (60 for a team's first 10 maps).
  - Its logit is scaled by a temperature tau, refitted on the trailing 180 days; tau ran 0.62–0.88 because the ratings
    are over-confident.
  - It is never a current ranking. Next-map log-loss is 0.667 on the development period (both teams 5+ maps).
- **Series strength (the Dota 2 lesson).** On the development period, best-of-threes ended 2-0 59.9% of the time,
  against 53.3% from independent maps at the Elo chance.
  - The series' map-win chance is drawn logit-normally (sd 0.85–1.25 across the refits), centred so the single-map
    chance is unchanged.
  - Both maps of a series share the draw, which widens the maps 1-2 sum.
- **Map closeness.** Each map also gets its own strength draw around the series' (sd 1.75), fitted by the likelihood
  of the observed scorelines. One q per matchup gives far too few stomps; on the development period:

  | | overtime | mean rounds | won by 8+ |
  |---|---|---|---|
  | observed | 11.1% | 21.0 | 25.7% |
  | model | 9.5% | 20.8 | 26.7% |
  | one q per matchup | 13.2% | 21.8 | 15.3% |
- **Dispersion and frailty.** These are method of moments on walk-forward residuals given the real scorelines: NB
  variance/mean d = 1.07 inside a map, and a player frailty (variance 0.004) shared by the series' maps. Given the real
  scoreline, kills come out at 0.996 of the model's mean, so there is no mean correction.

## Data (bo3.gg, `client.py`)

- **Valorant is discipline 2, and its maps are not "games".** The CS2 paths return nothing for a Valorant match:
  `with=games` gives `games: []`, and `/games?filter[games.match_id][eq]=ID` counts 0. bo3's own front end reads
  Valorant from separate `vlr_*` resources; its public bundle maps discipline 2 to `vlr_games`.
  - `/vlr/stats/matches/{id}/players_stats`: one call returns every map with all ten players, including kills,
    deaths, assists, head / body / leg hits, first kills and deaths, trades, combat score, damage, Operator kills,
    plants, defuses, multikills, clutches, rounds, the agent and bo3's own agent-role id. The round-by-round block is
    dropped.
  - `/vlr/stats/matches/{id}/lineup`: maps each Riot account to a bo3 player. The call is skipped when every account
    in the match is already known.
- **Coverage, 2025-11-15 → 2026-11-24.**
  - 3,273 matches (S 686, A 256, B 2,274, C 57), 7,896 maps, 68,876 player-maps, 2,338 players, 505 teams.
  - 387 matches (12%) never got player rows (`parsed_status` "waiting"). Their map winners and scores still feed the
    Elo, the sweep rate and the scoreline fit, but they are never evaluated.
- **Cost.** About 4,700 calls in all, with none blocked or failed and no challenge anywhere.
  - Calls were paced per host: 0.6 s, then 1.0 s per process while the backfill ran as two processes over disjoint
    windows.
  - The client returns nothing, and the backfill stops, on the first challenge.

## Population and baselines

- **Evaluated:** finished tier S/A/B/C matches with player rows, from 2026-02-02.
- **History:** players need 10+ prior maps within 365 days and 5+ prior values of the market.
- **Cut and exclusion.** Every match is cut at its first map's start (CS2's leak), and its own rows are excluded from
  every history. Every population constant is refitted every 14 days on data that had finished 6 h before the refit.
- **Baselines.** The L10 is his last 10 values of the market; for maps 1-2 that means his last 10 maps 1+2 sums. The
  season average covers the 180 days before the cut. Maps 1-2 needs a best-of-two or longer.

## Development, disclosed

**One look at held-out weeks happened before development.**
- While the backfill was still running (newest first), the harness was smoke-tested on the partial store. That run
  covered maps from 2026-06-25 and evaluated 2026-09-01 → 11-24, which overlaps the earlier split and the held-out
  weeks.
- It showed four things:
  - the mean ran 2–3% under the actuals;
  - low level estimates beat their projections and high ones fell short;
  - underdogs' players were under-projected;
  - the maps 1-2 P(lean) was over-confident.
- Every change below was then kept only if the development period (2026-02-02 → 09-28) supported it on its own figures.
  The two later periods were scored by the final run, once.

Development-period variants, Kills Maps 1-2 at the L10 line (MAE / hit vs the L10 lean on the same rows / raw P(lean)
slope / log-loss of the calibrated P(lean) / mean projected vs 29.39 actual):

| variant | MAE | hit | raw slope | log-loss | mean |
|---|---|---|---|---|---|
| start: CS2 opponent factor γ 0.30, map factor, K 6, Elo 24/40 | 6.145 | 57.8% | 0.54 | 0.6751 | 28.69 |
| γ 0.15 | 6.018 | 58.6% | 0.67 | 0.6716 | 28.86 |
| **γ 0** | 5.960 | 58.7% | 0.87 | 0.6693 | 29.05 |
| γ 0, no map factor | 5.957 | 58.7% | 0.91 | 0.6687 | 29.06 |
| γ 0, no series strength | 5.964 | 58.7% | 0.85 | 0.6696 | 29.04 |
| γ 0, mean correction on | 5.967 | 58.8% | 0.85 | 0.6697 | 28.91 |
| γ 0, K 12 / K 20 | 5.955 / 5.963 | 58.9% / 58.8% | 0.82 / 0.79 | 0.6685 / 0.6687 | 29.04 / 29.02 |
| γ 0, Elo 40/60 | 5.957 | 58.6% | 0.91 | 0.6690 | 29.07 |
| γ 0, no frailty | 5.959 | 58.8% | 0.85 | 0.6691 | 29.05 |
| **v1: γ 0, no map factor, K 12, Elo 40/60** | 5.949 | 59.3% | 0.84 | 0.6678 | 29.06 |

Also tried from the starting point:
- no map-closeness draw: the mean rose to 30.07 and log-loss to 0.6770;
- the player's own won/lost-round split (12 pseudo-maps): log-loss 0.6766;
- a 40-map half-life: no change.

- **The one large effect was dropping CS2's per-round opponent penalty.** Kills here are counted per round, and the
  scoreline already gives an underdog fewer won rounds, so the penalty counted the opponent twice. It is left in the
  code at γ 0. Everything after it moved log-loss by ≤ 0.0015, so v1 takes the small consistent gains and the simpler
  model (no map pools).
- **Elo K.** It was chosen by next-map log-loss with the walk-forward temperature, over 16/32 … 40/60: 40/60 scored
  0.66724 against 0.6683 at 24/40.
- **The calibration window** was chosen on the development period: every earlier row ("all") against 28 and 56 days.
- **After the final run**, nothing in the model or the harness changed. Three things were added afterwards:
  - the drivers members see (expected rounds and kills per map on a win / loss now come from the full mixture);
  - `STALE_DAYS` 150 for production (decision 4 above; the backtest population had no recency cut);
  - the constants written into `model.FIT` / `model.CALIB`.

## Per tier (all evaluated weeks, season line; tier C's 66 / 77 rows not shown)

| market | tier | n | MAE model / L10 | hit model vs L10 lean | always UNDER |
|---|---|---|---|---|---|
| Kills Maps 1-2 | S | 4,356 | 5.838 / 6.072 | 57.0% vs 51.3% | 53.9% |
| Kills Maps 1-2 | A | 996 | 6.160 / 6.267 | 57.4% vs 55.0% | 47.7% |
| Kills Maps 1-2 | B | 11,943 | 5.967 / 6.220 | 58.7% vs 50.7% | 53.2% |
| Kills Map 1 | S | 4,374 | 4.016 / 4.223 | 59.7% vs 51.2% | 53.5% |
| Kills Map 1 | A | 1,002 | 4.203 / 4.365 | 61.1% vs 57.3% | 49.9% |
| Kills Map 1 | B | 12,361 | 4.056 / 4.249 | 58.8% vs 52.1% | 53.9% |

## The sanity pass on today's board (`name_match.py`, `name_match.json`)

- **What was read:** Underdog's Valorant board at 22:41 UTC on 11/24, through the books layer: 69 Kills Maps 1-2 lines,
  the only Valorant market Underdog posted.
- **The join:** the model's own (`schema.player_key`, the `group_key` leet fold, then team, then activity).
- **Results:**

  | | of 69 |
  |---|---|
  | names matched | 63 (91.3%) |
  | lines priced | 55 (79.7%) |
  | opponents matched to a bo3 team | 60 (87.0%) |
- **Unmatched:** ZachKappa (GIANTX), Vorwenn (WIP Esports), and team apanthe's four (apanthe, Frosty, ScooPy,
  siskoefe), a roster with no stored maps.
- **Matched but not priced:** 7 players last seen more than 150 days ago, and one (Gloomy) with fewer than 10 maps.
- **The lead's example names:** Crunch, Fresht, Mited, Tastyy and Theory of "Bon Bon Bum Contra" vs "505", on the
  board at 21:44 UTC, all join, with 81 / 34 / 34 / 42 / 59 stored maps.
- **La Masia** matched no team: two bo3 teams carry the name, so the opponent is priced as an average active side and
  the drivers say so.

## What flatters these numbers

- **The lines are proxies.** L10-average lines carry the L10's noise, so the blend and season lines are the closer
  references. No real book line was graded: `book_line_moves` is in the production database, which this run does not
  touch, and Valorant polling began 11/23.
- **Rows are not independent.** Ten players share each map and two maps share each match, so the effective n is far
  below the row count.
- **The late periods are small.** They fall in the off-season (624 and 749–782 rows), so their slopes are noisy. The
  held-out weeks also look like a shift: actuals ran above history, and the L10 average beat the season average there
  (MAE 6.14 vs 6.43 on maps 1-2).
- **In-sample choices and an early look.** The development period's figures are in-sample for every choice. The
  partial-data look disclosed above touched the later weeks before development.
- **The population is broader than the books'.** It is every player with 10+ maps in a parsed tier S/A/B/C match, not
  only the players books post. Matches bo3 never parsed (12%, mostly China and Game Changers events) are never scored.
- **The store starts cold on 2025-11-15.** Early-2026 ratings are young and season averages cover less than 180 days.

## Reproduce

`cd backend && py -3 -m esports.val.backfill --since 2025-11-15T00:00:00Z --db sqlite:///esports/val/_data/val.sqlite`,
then `py -3 -m esports.val.backtest --db esports/val/_data/val.sqlite --out ../analysis/val_backtest`. The tables below
regenerate; this narrative is the run's `--notes`. Then run
`py -3 ../analysis/val_backtest/name_match.py --db esports/val/_data/val.sqlite --out ../analysis/val_backtest/name_match.json`.

## Full walk-forward window

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER / OVER (model's OVER share) | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 17,361 | **5.947** / 6.186 / 6.142 | 59.3% vs 50.8% | 53.1% / 46.9% (33.5% OVER) | 0.98 (1.04) | 0.2378 vs 0.2572 | PASS |
| Kills Maps 1-2 | blend line | 17,361 | **5.947** / 6.186 / 6.142 | 58.5% vs 49.8% | 52.9% / 47.1% (32.0% OVER) | 0.97 (1.02) | 0.2401 vs 0.2600 | PASS |
| Kills Maps 1-2 | season line | 17,361 | **5.947** / 6.186 / 6.142 | 58.2% vs 51.1% | 53.0% / 47.0% (30.9% OVER) | 0.97 (1.01) | 0.2401 vs 0.2597 | PASS |
| Kills Map 1 | L10 line | 17,814 | **4.055** / 4.249 / 4.221 | 60.2% vs 51.2% | 53.5% / 46.5% (34.9% OVER) | 0.92 (0.98) | 0.2357 vs 0.2564 | PASS |
| Kills Map 1 | blend line | 17,814 | **4.055** / 4.249 / 4.221 | 59.1% vs 50.3% | 53.4% / 46.6% (33.6% OVER) | 0.90 (0.98) | 0.2380 vs 0.2589 | PASS |
| Kills Map 1 | season line | 17,814 | **4.055** / 4.249 / 4.221 | 59.2% vs 52.2% | 53.5% / 46.5% (32.2% OVER) | 0.85 (0.98) | 0.2380 vs 0.2580 | PASS |

## Held-out last four weeks

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER / OVER (model's OVER share) | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 749 | **6.083** / 6.144 / 6.429 | 57.5% vs 49.3% | 46.6% / 53.4% (44.2% OVER) | 0.59 (0.50) | 0.2503 vs 0.2564 | FAIL (slope) |
| Kills Maps 1-2 | blend line | 749 | **6.083** / 6.144 / 6.429 | 57.2% vs 53.1% | 47.1% / 52.9% (44.5% OVER) | 0.92 (0.76) | 0.2444 vs 0.2524 | PASS |
| Kills Maps 1-2 | season line | 749 | **6.083** / 6.144 / 6.429 | 62.2% vs 57.0% | 47.5% / 52.5% (41.1% OVER) | 0.92 (0.90) | 0.2376 vs 0.2438 | PASS |
| Kills Map 1 | L10 line | 782 | **4.157** / 4.308 / 4.457 | 59.0% vs 48.2% | 50.1% / 49.9% (41.0% OVER) | 1.10 (0.96) | 0.2373 vs 0.2615 | PASS |
| Kills Map 1 | blend line | 782 | **4.157** / 4.308 / 4.457 | 58.8% vs 50.8% | 49.0% / 51.0% (42.7% OVER) | 1.09 (1.01) | 0.2353 vs 0.2595 | PASS |
| Kills Map 1 | season line | 782 | **4.157** / 4.308 / 4.457 | 61.1% vs 55.4% | 48.2% / 51.8% (42.7% OVER) | 1.42 (1.12) | 0.2286 vs 0.2500 | FAIL (slope) |

## Earlier out-of-sample split

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER / OVER (model's OVER share) | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 624 | **5.740** / 6.156 / 6.048 | 61.9% vs 51.7% | 56.7% / 43.3% (30.4% OVER) | 1.73 (1.50) | 0.2281 vs 0.2572 | FAIL (slope) |
| Kills Maps 1-2 | blend line | 624 | **5.740** / 6.156 / 6.048 | 59.8% vs 49.4% | 56.6% / 43.4% (26.4% OVER) | 1.49 (1.35) | 0.2353 vs 0.2654 | FAIL (slope) |
| Kills Maps 1-2 | season line | 624 | **5.740** / 6.156 / 6.048 | 60.6% vs 52.9% | 57.2% / 42.8% (23.6% OVER) | 1.19 (1.22) | 0.2359 vs 0.2640 | PASS |
| Kills Map 1 | L10 line | 624 | **3.648** / 3.901 / 3.858 | 60.1% vs 47.0% | 55.0% / 45.0% (31.7% OVER) | 1.12 (1.25) | 0.2314 vs 0.2592 | PASS |
| Kills Map 1 | blend line | 624 | **3.648** / 3.901 / 3.858 | 60.1% vs 46.0% | 55.3% / 44.7% (30.8% OVER) | 0.79 (1.15) | 0.2360 vs 0.2627 | FAIL (slope) |
| Kills Map 1 | season line | 624 | **3.648** / 3.901 / 3.858 | 61.9% vs 52.0% | 55.8% / 44.2% (29.6% OVER) | 0.92 (1.40) | 0.2323 vs 0.2560 | PASS |

## Development period

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | always UNDER / OVER (model's OVER share) | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 15,988 | **5.949** / 6.189 / 6.132 | 59.3% vs 50.8% | 53.3% / 46.7% (33.1% OVER) | 0.98 (1.05) | 0.2376 vs 0.2573 | PASS |
| Kills Maps 1-2 | blend line | 15,988 | **5.949** / 6.189 / 6.132 | 58.5% vs 49.7% | 53.1% / 46.9% (31.6% OVER) | 0.96 (1.03) | 0.2400 vs 0.2602 | PASS |
| Kills Maps 1-2 | season line | 15,988 | **5.949** / 6.189 / 6.132 | 57.9% vs 50.8% | 53.1% / 46.9% (30.7% OVER) | 0.98 (1.01) | 0.2404 vs 0.2603 | PASS |
| Kills Map 1 | L10 line | 16,408 | **4.066** / 4.260 / 4.224 | 60.3% vs 51.4% | 53.6% / 46.4% (34.8% OVER) | 0.90 (0.97) | 0.2358 vs 0.2560 | PASS |
| Kills Map 1 | blend line | 16,408 | **4.066** / 4.260 / 4.224 | 59.0% vs 50.4% | 53.5% / 46.5% (33.3% OVER) | 0.89 (0.97) | 0.2382 vs 0.2587 | PASS |
| Kills Map 1 | season line | 16,408 | **4.066** / 4.260 / 4.224 | 59.0% vs 52.0% | 53.7% / 46.3% (31.8% OVER) | 0.82 (0.95) | 0.2387 vs 0.2585 | PASS |

MAE in bold is the model's (the published projection, the median); hit rates are the model's lean and the L10 lean on the same rows (the rows where the L10 leans; L10 ties are no lean); 'always UNDER / OVER' is the naive side at the same lines. Probabilities are the walk-forward calibrated ones (each week mapped by a fit on earlier weeks only).

## Calibration

Window chosen on the development period only (log-loss of the walk-forward calibrated P(lean), L10 lines, both markets): **all** (scores: {"28": 1.33091, "56": 1.33071, "all": 1.33043}).

- Kills Maps 1-2, held out, season lines (bin: n / stated / hit): 45-50: 24 / 49.8 / 45.8; 50-55: 223 / 52.4 / 56.1; 55-60: 189 / 57.4 / 50.8; 60-65: 151 / 62.4 / 62.9; 65-70: 81 / 67.4 / 54.3; 70-75: 40 / 72.1 / 70.0; 75-80: 14 / 77.4 / 92.9; 80-85: 14 / 82.3 / 92.9; 85-90: 9 / 87.0 / 88.9; 90-95: 3 / 93.2 / 66.7; 95-100: 1 / 99.6 / 100.0
- Kills Maps 1-2, earlier split, season lines (bin: n / stated / hit): 45-50: 17 / 49.8 / 76.5; 50-55: 226 / 52.4 / 55.8; 55-60: 195 / 57.2 / 54.4; 60-65: 115 / 62.2 / 66.1; 65-70: 51 / 67.1 / 74.5; 70-75: 11 / 71.6 / 90.9; 75-80: 7 / 76.8 / 71.4; 80-85: 1 / 83.3 / 100.0; 85-90: 1 / 85.3 / 100.0
- Kills Map 1, held out, season lines (bin: n / stated / hit): 50-55: 188 / 53.1 / 47.9; 55-60: 223 / 57.4 / 54.3; 60-65: 171 / 62.4 / 63.7; 65-70: 92 / 67.2 / 75.0; 70-75: 53 / 72.1 / 69.8; 75-80: 30 / 77.1 / 73.3; 80-85: 14 / 81.9 / 85.7; 85-90: 2 / 88.3 / 100.0; 90-95: 5 / 92.7 / 100.0; 95-100: 4 / 97.4 / 100.0
- Kills Map 1, earlier split, season lines (bin: n / stated / hit): 50-55: 200 / 53.2 / 61.5; 55-60: 211 / 57.4 / 58.3; 60-65: 136 / 62.5 / 66.9; 65-70: 52 / 66.6 / 71.2; 70-75: 13 / 72.5 / 76.9; 75-80: 11 / 76.6 / 90.9; 80-85: 1 / 80.8 / 100.0

Production map candidates (`model.CALIB`), fitted on the chosen window of rows at each line rule:

- L10 line: Kills Maps 1-2 a=0.0049, b=0.8437 (n 17361), Kills Map 1 a=0.0195, b=0.8661 (n 17814)
- blend line: Kills Maps 1-2 a=0.0104, b=0.7967 (n 17361), Kills Map 1 a=0.0158, b=0.857 (n 17814)
- season line: Kills Maps 1-2 a=-0.0182, b=0.829 (n 17361), Kills Map 1 a=0.0403, b=0.8181 (n 17814)

## The fitted constants at the last refit

- Refit 2026-11-23T00:00:00Z: Elo temperature tau = 0.6409, series-strength sd = 1.0711, map-closeness sd = 1.75, NB dispersion d = 1.0741, shared frailty variance s2 = 0.00398 (residual bias 0.9958).
- Kills per won / lost round by role: duelist 1.13792 / 0.38435 (n 7695); initiator 0.87227 / 0.39979 (n 5369); controller 0.91784 / 0.40977 (n 6643); sentinel 0.99291 / 0.41427 (n 4437).
- Elo next-map log-loss (both teams 5+ maps): dev 0.66676 (n 5185); split2 0.67096 (n 183); holdout 0.63745 (n 298).
- Scorelines, development period (observed vs model): `{"n": 5683, "observed": {"ot_share": 0.1105, "mean_rounds": 20.999, "stomp_share": 0.2567}, "model": {"ot_share": 0.095, "mean_rounds": 20.812, "stomp_share": 0.2674}, "model_no_closeness_draw": {"ot_share": 0.132, "mean_rounds": 21.831, "stomp_share": 0.1534}}`.
- Options: `{"gamma": 0.0, "use_maps": false, "use_sigma_series": true, "use_sigma_map": true, "use_frailty": true, "use_tau": true, "use_bias": false, "half_life": 20.0, "k_level": 12.0, "k_map": 10.0, "k_split": null, "elo_k": 40.0, "elo_k_new": 60.0}`.
