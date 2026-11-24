# League of Legends model — walk-forward backtest (lol-2026.11.24-v1)

Generated 2026-11-24T22:33:26+00:00 by `backend/esports/lol/backtest.py` on the local Leaguepedia store. Evaluated window 2025-01-12 → 2026-11-14; development period to 2026-04-01, the first out-of-sample split 2026-04-01 → 2026-07-15, the held-out split from 2026-07-15.

## Verdict per market (tier 1, the INTERFACE bar, each market on its own)

PASS = MAE below the L10 average's, hit rate above the L10 lean's on the rows where the L10 leans, calibration slope of P(lean) in 0.8–1.25 and Brier no worse than the L10 rate — on the full walk-forward window AND on both out-of-sample splits.

| market | L10 line (INTERFACE rule) | blend line | season line |
|---|---|---|---|
| Kills Maps 1-2 | FAIL (all ✓, split2 ✗, holdout ✓, n 3,397) | **PASS** (all ✓, split2 ✓, holdout ✓, n 3,397) | **PASS** (all ✓, split2 ✓, holdout ✓, n 3,397) |
| Assists Maps 1-2 | **PASS** (all ✓, split2 ✓, holdout ✓, n 3,397) | **PASS** (all ✓, split2 ✓, holdout ✓, n 3,397) | **PASS** (all ✓, split2 ✓, holdout ✓, n 3,397) |
| Deaths Maps 1-2 | **PASS** (all ✓, split2 ✓, holdout ✓, n 3,397) | FAIL (all ✓, split2 ✓, holdout ✗, n 3,397) | **PASS** (all ✓, split2 ✓, holdout ✓, n 3,397) |
| Kills Map 3 | **PASS** (all ✓, split2 ✓, holdout ✓, n 1,927) | **PASS** (all ✓, split2 ✓, holdout ✓, n 1,927) | **PASS** (all ✓, split2 ✓, holdout ✓, n 1,927) |
| Kills Map 1 | FAIL (all ✓, split2 ✗, holdout ✓, n 3,918) | **PASS** (all ✓, split2 ✓, holdout ✓, n 3,918) | **PASS** (all ✓, split2 ✓, holdout ✓, n 3,918) |

## Decision

- **Assists Maps 1-2 and Kills Map 3 pass everywhere**: the full window and both out-of-sample splits, at all three
  line rules. They go in `model.LIVE_MARKETS`.
- **Kills Maps 1-2, Deaths Maps 1-2 and Kills Map 1 are held** — the Dota 2 rule (all three line rules must pass). All
  three beat the L10 average on MAE and the L10 lean on hit rate and Brier at every rule in the full window, the
  development period and both out-of-sample splits. Each missed the calibration-slope band (0.8–1.25) in one period
  at one rule:
  - Kills Maps 1-2: 0.76 at the L10 line in the first split (0.80 / 0.84 at the blend / season lines);
  - Deaths Maps 1-2: 1.253 at the blend line held out (1.23 / 1.01 at the L10 / season lines);
  - Kills Map 1: 1.26 at the L10 line in the first split (1.17 / 1.00 at the blend / season lines).
  All three pass at the season line, which is the closest of the three to a book's line. Kills Maps 1-2 is the main
  LoL market, so whether to ship on the season-line verdict is the lead's call ("What the lead must decide").
- **The kills markets lean UNDER** on 68–88% of rows. At these proxy lines always-UNDER already hits 55–60%, so the
  honest edge for those markets is the margin over the naive side, not over the L10 lean (table below). Assists and
  deaths are not one-sided (34–39% OVER) and clear the naive side by 6.6–8.9 points.
- **Production confidence** (`model.CALIB`) uses the **season-line** map, fitted on every tier-1 walk-forward row
  (Dota 2's choice: a book's line knows the long run). The raw model is close to calibrated: the uncalibrated P(lean)
  slopes on the full window are 0.86–1.04, so the map moves stated chances only a little.
- **End to end on the local store**, the service builds its context from a year of rows in 2.0 s and prices a line in
  ~7 ms. The registry path (`src.sportmodels` → `esports.lol.model` → `service`) was exercised with `LOL_MODEL_LIVE=1`
  in a scratch process: the catalog lists the two live markets, and a held market returns `{}`.

Model hit rate on **all** rows against always-UNDER at the same lines (percentage points of margin), for the one-sided
markets:

| market | L10 line: full / held out | blend line: full / held out | season line: full / held out |
|---|---|---|---|
| Kills Maps 1-2 | 61.3 vs 55.8 (+5.5) / 61.7 vs 57.2 (+4.5) | 60.4 vs 55.4 (+5.0) / 60.5 vs 56.0 (+4.5) | 60.6 vs 55.7 (+4.9) / 60.7 vs 56.0 (+4.7) |
| Kills Map 3 | 61.6 vs 58.7 (+2.9) / 63.2 vs 60.2 (+3.0) | 59.8 vs 58.2 (+1.6) / 61.2 vs 59.3 (+1.9) | 59.3 vs 58.6 (+0.7) / 60.4 vs 59.0 (+1.4) |
| Kills Map 1 | 60.9 vs 57.5 (+3.4) / 61.3 vs 58.4 (+2.9) | 58.9 vs 57.0 (+1.9) / 58.7 vs 57.4 (+1.3) | 59.4 vs 57.4 (+2.0) / 59.9 vs 57.6 (+2.3) |

Reproduce (tables regenerate; this narrative was passed with `--notes`):
`cd backend && py -3 -m esports.lol.backfill --since 2024-06-01T00:00:00Z --scope primary --tournaments
--db sqlite:///esports/lol/_data/lol.sqlite --cache esports/lol/_data/cargo_cache`, then
`py -3 -m esports.lol.backtest --db esports/lol/_data/lol.sqlite --out ../analysis/lol_backtest --tiers 1`.

## The model in brief (`backend/esports/lol/`)

This is Dota 2's structure (the closest game: a MOBA), catered to LoL. Per game, a player's count follows

NB(mean = level × A(position, result) × (minutes / 32)^beta(position, result) × exp(kappa(position, result) × env) ×
series frailty).

- The result's probability comes from a walk-forward game Elo, and the length from a duration model.
- The mixture runs over **series strength × result × 8 equal-probability lengths × 5 frailty nodes** (NORTH_STAR
  rule 5).
- The shown number is the median of the mixture; the confidence is the calibrated P(lean).

Each term below quotes the development period (2025-01-01 → 2026-03-31, 3,580 tier-1 games).

- **Position is read, not inferred.** Leaguepedia records each player's role in every game (Top / Jungle / Mid / Bot /
  Support); Dota 2 had to infer it from farm. It is the main role term.
  - Kills per game on a win / a loss: bot 6.44 / 2.67, mid 4.72 / 2.20, jungle 4.18 / 2.01, top 3.63 / 1.77,
    support 0.91 / 0.51.
  - Assists: support 14.3 / 6.1, jungle 10.4 / 4.6. Deaths: support 2.40 / 4.57.
  - A player's position is the mode of his newest 30 roles. His level shrinks toward his position (8 pseudo-games,
    20-game history half-life), and his won/lost split toward his own level (12 pseudo-games).
- **Result.** The winning side kills 19.9 a game, the losing side 9.2.
- **Length, not linear.** The winner's kills hardly move with length (20.6 in games under 26 minutes, 20.9 over 38),
  while the loser's grow from 5.2 to 14.7.
  - A, beta and kappa are fitted by Poisson regression per position, stat and result, on the trailing 120 days of
    tier-1 games with a 45-day half-life.
  - In the off-season the window is widened to the newest 12,000 rows; in January the trailing 120 days hold little
    besides Worlds.
- **Level of play = the kill environment.** LoL's leagues are closed and play at different rates. Combined kills per
  minute ran LPL 0.93, LCK 0.91, LCP 0.88, LTA 0.85–0.87, LEC 0.81 and LCS 0.79, and the meta moves them (the LCK ran
  0.79 in summer 2024).
  - Dota 2's level term (the two teams' mean rating) cannot see that: inside a closed league, ratings always average
    out.
  - So the term is the two teams' **kill tempo**: combined kills per minute over each team's newest 20 games, shrunk
    toward its league's recent mean (6 pseudo-games), walk-forward (`stats.KillEnv`).
  - It is what prices an LCK side at Worlds, a transfer, or a lower-league history on the right scale. On the
    development period it improved kills and assists (MAE 2.606 → 2.600 and 5.071 → 5.057); deaths were
    indifferent.
- **Strength = game Elo with league offsets** (`stats.EloBook`), never a current ranking.
  - Within a league the ratings work as usual. Each league also carries an offset that only inter-league games move
    (First Stand, MSI, EWC, Worlds, KeSPA Cup ties), so an international game knows that one league is stronger.
  - K was chosen on the development period by next-game log-loss (K 16–48 × K_new 32–64 × league K 0–36). K 24 /
    K_new 32 / league K 12 scored 0.6457 over 3,442 games, against 0.6468 without offsets. On the 540 inter-league
    games it scored 0.6811 against 0.6924.
  - The out-of-sample log-loss was 0.6238 (split 2) and 0.6584 (held out).
  - The ratings are over-confident, so p uses a logit temperature tau, refit walk-forward (0.80 at the last refit; it
    fell to 0.55 in March 2026, after the off-season's roster changes).
- **Series strength.** Best-of-threes ended 2-0 in 59% of the development period's series.
  - The series' game-win chance is drawn logit-normally (sd sigma_p, 0.81 at the last refit, refit walk-forward from
    the sweeps), centred so the single-game chance is unchanged.
  - This widens the maps 1-2 sum and prices map 3.
- **Duration.** log(minutes) = a + b × winner's Elo edge + c × env + t × (both teams' length tempo) + e3 × decider +
  residual quantiles. It is fitted on the trailing 150 days with a 30-day half-life, because patches move game
  length.
  - Last refit: b = −0.08 (stomps are short), c = −0.27 (bloodier games end sooner), t = +0.07, e3 = +0.007, and a
    31.5-minute median.
- **Map 3 is priced conditional on being played** (books void it after a 2-0).
  - In a best-of-three, the strength nodes are re-weighted by 2p(1 − p) and the game takes the decider's length.
  - In a best-of-five, map 3 is always played. **Map 1** is one game: a best-of-one, or game 1 of any series.
- **The format** of an upcoming series is read from Leaguepedia's schedule, which the data job stores for the next 8
  days (`service.series_type_for`). Without one, a best-of-three is assumed.
- **Opponent factor: tried and dropped** (stats.OPP_GAMMA = 0). CS2 / Dota 2's factor (gamma 0.30) says that, given the
  result, a stronger opponent than usual pulls kills down and deaths up.
  - It under-projected kills and over-projected deaths wherever everybody meets strong opposition. Domestic
    best-of-fives (playoffs) came out at kills ×1.04 / deaths ×0.98 of the projection, and international events at
    kills ×1.12 / deaths ×0.95.
  - Without it, MAE improved on all five markets and Brier on four. Strength still acts through the result mixture
    and the duration model.
- **Context factors: tried and dropped.** These were separate rate factors for best-of-three deciders (which ran ~5%
  under the projection), domestic best-of-fives and inter-league games, fitted walk-forward from residuals
  (`stats.fit_context_factors`).
  - They made every market slightly worse on the development period, so they are off (`model.CTX_FACTORS` is empty).
  - The decider and international gaps are still there and are reported below.
- **Dispersion and frailty** are method of moments on walk-forward residuals of known games (Dota 2's).
  - Last refit: kills d 1.48, s2 0.016; deaths d 1.00, s2 0.013; assists d 1.43, s2 0.008.
- **Champions** are unknown before the draft and are not used.
- **The off-season.**
  - `ready()` is true only while the newest stored **tier-1** game is at most 10 days old. The small tier-2 events
    that play on through December do not count.
  - On 11/24 the newest is the Worlds final (11/14, 10 days), so `ready()` is true today and false from 11/25 until the
    top leagues resume in January.
  - A player's last game can be months old when a season starts, so a player is priced if he played within 160 days
    (Dota 2: 60).

## Data (Leaguepedia's Cargo API, `client.py`)

- **Why not bo3.gg.** CS2's source lists LoL series (discipline 3: 14,922 finished) but parses none of them.
  - On 11/24, `filter[matches.parsed_status][eq]=done` returned 0 LoL matches against 44,030 CS2, so the filter is
    honoured.
  - The Worlds 2026 final came back with `games: []`, and `/games?filter[games.match_id]` was empty.
  - There is no per-player LoL data there.
- **Leaguepedia** (lol.fandom.com, the community wiki every LoL stats site reads) answers plain GETs with JSON.
  - No challenge was met. `src.books.http.get_json` raises `Blocked` on one, and the client then stops.
  - ScoreboardPlayers carries every player of every game (kills, deaths, assists, role, champion, gold, CS).
    ScoreboardGames carries the length, winner and team kills; MatchSchedule the format; Tournaments the league and
    level.
- **Rate limits.** Anonymous Cargo queries return at most 500 rows (a bigger `limit` is refused), and about five quick
  queries trip `{"error": {"code": "ratelimited"}}`.
  - The client paces every call (4 s, widened by half on each rate-limit up to 20 s) and backs off 30 / 60 / 120 /
    240 s.
  - It keeps a 1,500-query daily budget, and in the backfill it caches the responses of frozen windows on disk.
- **Cost.** The tier-1 backfill (2024-06-01 → 2026-11-24) took **249 queries in 54 minutes**, with 7 rate-limit
  back-offs. It stored 7,652 games, 76,520 player-games, 3,326 series, 1,341 players and 234 team rows (with
  Leaguepedia's short codes, "GEN" / "BLG", where it has one).
  - A first attempt at both tiers with a 4 s pace was stopped after 21 queries of rate-limit churn.
  - A 3-day refresh costs 4–8 queries.
- **Scope.** Every Primary tournament:
  - the regional top leagues (LCK, LPL, LEC, LCS / LTA, CBLOL, LCP, and in 2024 PCS, VCS, LJL, LLA);
  - the internationals (First Stand, MSI, EWC, Worlds, the Esports Nations Cup);
  - the preseason cups (KeSPA, Demacia).
  Showmatches are dropped (`stats.is_junk`).
  - Tier-2 leagues (LCK CL, LDL, the European regional leagues, NACL …) are supported by the client
    (`--scope secondary`) but were **not** backfilled. At ~5 queries a minute they would add another 2–3 hours, and
    books post them rarely. They are not evaluated.
- **License.** Leaguepedia's content is **CC BY-SA 3.0** (see "What the lead must decide").

## Population and baselines

- **Evaluated series.** Complete tier-1 series (best-of-one, -three, -five), the leagues books post.
  - Maps 1-2 and map 3 exist only in best-of-threes and best-of-fives; map 1 exists in every format.
  - Players need 10 prior games, plus 5 prior maps-1-2 values for the maps 1-2 markets.
- **Cut and exclusion.** Every series is cut at its first game's start (or its scheduled start when that is earlier),
  and its own games are excluded from every history (the CS2 leak).
- **The L10 baseline.**
  - Maps 1-2: the player's last 10 maps-1-2 sums. The season average is his values over the 180 days before the cut.
  - Map 3 and map 1: his last 10 single games.
- **Periods** follow LoL's calendar: splits run January–September, MSI is mid-year, Worlds is October–November, and the
  off-season starts in mid-November.
  - Development: 2025-01-01 → 2026-03-31, the 2025 season and the first 2026 split.
  - First out-of-sample split: 2026-04-01 → 07-14, split 2 and MSI.
  - Held-out split: 2026-07-15 → 11-24, split 3, playoffs and Worlds.
  - The last four weeks (Worlds' knockouts, n 123–173) are reported too, but are too thin to decide.
  - The Elo, the kill tempos and the histories warm up from 2024-06-01.

## Development, disclosed

Every structural choice was made on development-period rows only (series cut before 2026-04-01), with `--end
2026-04-01`. The two out-of-sample splits were first scored by the final run, once.

1. **Probes and a smoke run** on the warm-up data (September–November 2024, before the evaluation window): the harness
   worked. ENV_REF (0.85 kills a minute, which only sets the scale of env) was read from the 2024 tier-1 games.
2. **Elo grid** (above): K 24 / K_new 32 / league K 12.
3. **Two fixes before any development run**: the reference window widens in the off-season, and games without
   recorded kills still get an environment.
4. **Runs on the development period**, L10 lines (MAE: kills 1-2 / assists 1-2 / deaths 1-2 / kills map 3 / kills
   map 1; then Brier and hit rate):

| run | MAE | Brier | hit vs L10 lean |
|---|---|---|---|
| v0: opponent factor gamma 0.30 | 2.640 / 5.164 / 2.211 / 1.782 / 1.777 | .2334 / .2332 / .2335 / .2327 / .2328 | 61.1 / 61.6 / 59.9 / 61.0 / 61.0 |
| **v1: gamma 0 (shipped)** | **2.600 / 5.057 / 2.178 / 1.773 / 1.770** | **.2318 / .2324 / .2336 / .2317 / .2322** | **61.3 / 61.1 / 60.2 / 61.2 / 61.2** |
| v1 + context factors | 2.604 / 5.066 / 2.183 / 1.774 / 1.771 | .2320 / .2327 / .2343 / .2320 / .2323 | 61.1 / 61.0 / 59.8 / 61.0 / 61.2 |
| v1 without the kill environment | 2.606 / 5.071 / 2.176 / 1.774 / 1.771 | .2323 / .2331 / .2335 / .2317 / .2324 | 60.9 / 60.8 / 60.4 / 61.1 / 61.0 |
| v1 with a 40-game half-life | 2.601 / 5.066 / 2.176 / 1.773 / 1.772 | .2319 / .2330 / .2332 / .2314 / .2322 | 61.0 / 60.9 / 60.3 / 61.3 / 61.2 |

5. The calibration window (28 / 56 days / every earlier row) was chosen by development-period log-loss. It picked
   every earlier row.

After the final run, nothing in the model was changed. Only the constants it reports were copied into `model.py`
(DISPERSION, FRAILTY, CALIB, LIVE_MARKETS).

## What flatters these numbers

- **Proxy lines, not book lines.** No LoL book lines were graded: books post none in the off-season, and
  `book_line_moves` is in the production database, which this run does not touch.
  - L10-average lines carry the L10's noise. The blend and season lines are the closer references. Over the full
    window the model beats the L10 lean by 3–10 points of hit rate at those lines (season line alone 3–7), against
    4–10 at the L10 line.
- **The UNDER skew** (table above). The kills markets' hit rates are partly the skew of small counts at
  floor(average) + 0.5 lines. For Kills Map 3 the margin over always-UNDER is only 0.7–3.0 points.
- **Rows are not independent.** Ten players share each series, and a meta shift moves all of them together (the 2026
  season opened with kills and assists 2–6% under projection). The effective n is far below the row count.
- **The population is every player with 10+ prior games** in a complete tier-1 series.
  - A player must have played the games the market needs (substitutes are left out); books typically void such a
    line, so this is close to settlement.
  - Books post most starters in these leagues, but not all.
- **In-sample choices.** The development period's figures, and the full window's that contain them, are optimistic.
  The two later splits are the honest read.
- **Known misses the model does not fix** (L10-line rows, held out):
  - International events run hotter than projected: kills ×1.03, deaths ×1.04, assists ×1.02.
  - Domestic best-of-three deciders run cooler: Kills Map 3 ×0.93 (×0.96 over the full window).
  - The context factors that would correct both were tried and lost on the development period.
- **The Elo starts cold** on 2024-06-01, and the league offsets have learned only from EWC 2024 onward.
- **Leaguepedia game times** are sometimes rounded to the scheduled time. Same-time games never feed each other's Elo
  or kill tempo (strictly-earlier lookups), and the cut takes the earlier of the first game and the schedule.

## What the lead must decide

1. **Wiring.** `REGISTRY["lol"]` names `esports.lol.model`, which hands every interface call to
   `esports.lol.service`, so it works as it stands. It can also be repointed to the service, as CS2 and Dota 2 are.
   Still needed:
   - a data job: `backfill.run(since="2024-06-01T00:00:00Z", scope="primary")` once (~250 queries, ~1 h at the
     anonymous rate), then `backfill.run(days=3, scope="primary")` every 6 h. That is 4–8 queries, and it also stores
     the next 8 days of the schedule for the format. Never run two LoL backfills at once (one IP, one rate limit).
   - the store bound (`store.init()`: ESPORTS_DB_URL or the backend engine);
   - `LIVE_DEFAULT["lol"]` with the FREEZE_LOG entry. `tests/test_sportmodels.py::test_unbuilt_sport_is_absent`
     asserts LoL is not live and will need its sport changed.
2. **Which markets to show.** The strict rule gives Assists Maps 1-2 and Kills Map 3. Kills Maps 1-2 (the main LoL
   market), Deaths Maps 1-2 and Kills Map 1 pass at the season line and fail one calibration cell elsewhere.
3. **The license.** Leaguepedia is CC BY-SA 3.0. Showing numbers derived from it, and its per-game values in the
   player log, needs attribution ("Data: Leaguepedia, CC BY-SA 3.0") and may bring share-alike obligations for the
   derived data. The Match Charting data was removed for licensing once; this needs the operator's word before
   members see it.
4. **Tier 2** (LCK CL, LDL, the European regional leagues): it would take 2–3 hours of backfill and its own backtest
   before showing. Until then keep the job at `scope="primary"`. The service's reference curves are tier-1 only.
5. **Shadow logging.** `lol_shadow` / `store.log_shadow` exist, but no job logs or grades them.
6. **Not modelled** (possible v2 work): a rating regression at the season start for off-season roster changes (tau
   absorbs it for now), team identity across sponsor renames (a renamed team starts a new rating and tempo), and the
   international / decider gaps above.

## Full walk-forward window — tier 1

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | model OVER share / always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 17,894 | **2.606** / 2.759 / 2.744 | 61.5% vs 54.5% | 28.5% / 55.8% (one-sided: beats the naive side) | 0.89 (1.04) | 0.2320 vs 0.2531 | PASS |
| Kills Maps 1-2 | blend line | 17,894 | **2.606** / 2.759 / 2.744 | 60.9% vs 53.5% | 28.4% / 55.4% (one-sided: beats the naive side) | 0.90 (1.02) | 0.2347 vs 0.2557 | PASS |
| Kills Maps 1-2 | season line | 17,894 | **2.606** / 2.759 / 2.744 | 61.0% vs 55.4% | 27.5% / 55.7% (one-sided: beats the naive side) | 0.90 (1.02) | 0.2336 vs 0.2544 | PASS |
| Assists Maps 1-2 | L10 line | 17,894 | **4.970** / 5.283 / 5.253 | 61.4% vs 51.5% | 35.3% / 53.3% | 0.97 (1.00) | 0.2325 vs 0.2567 | PASS |
| Assists Maps 1-2 | blend line | 17,894 | **4.970** / 5.283 / 5.253 | 60.8% vs 50.9% | 34.4% / 53.3% | 0.96 (0.98) | 0.2352 vs 0.2594 | PASS |
| Assists Maps 1-2 | season line | 17,894 | **4.970** / 5.283 / 5.253 | 60.6% vs 53.5% | 34.0% / 53.6% | 0.96 (0.98) | 0.2339 vs 0.2575 | PASS |
| Deaths Maps 1-2 | L10 line | 17,894 | **2.199** / 2.329 / 2.314 | 60.2% vs 51.2% | 35.8% / 51.9% | 1.04 (1.05) | 0.2326 vs 0.2575 | PASS |
| Deaths Maps 1-2 | blend line | 17,894 | **2.199** / 2.329 / 2.314 | 59.7% vs 50.6% | 37.0% / 51.4% | 1.03 (1.02) | 0.2344 vs 0.2600 | PASS |
| Deaths Maps 1-2 | season line | 17,894 | **2.199** / 2.329 / 2.314 | 60.2% vs 52.8% | 36.8% / 51.4% | 1.00 (1.01) | 0.2333 vs 0.2587 | PASS |
| Kills Map 3 | L10 line | 10,288 | **1.768** / 1.898 / 1.842 | 61.8% vs 57.8% | 21.1% / 58.7% (one-sided: beats the naive side) | 1.05 (1.05) | 0.2305 vs 0.2486 | PASS |
| Kills Map 3 | blend line | 10,288 | **1.768** / 1.898 / 1.842 | 59.7% vs 54.9% | 18.1% / 58.2% (one-sided: beats the naive side) | 1.01 (1.00) | 0.2366 vs 0.2564 | PASS |
| Kills Map 3 | season line | 10,288 | **1.768** / 1.898 / 1.842 | 59.4% vs 56.3% | 16.9% / 58.6% (one-sided: beats the naive side) | 1.02 (0.89) | 0.2383 vs 0.2573 | PASS |
| Kills Map 1 | L10 line | 21,517 | **1.761** / 1.864 / 1.830 | 61.4% vs 57.1% | 24.3% / 57.5% (one-sided: beats the naive side) | 1.08 (1.05) | 0.2310 vs 0.2494 | PASS |
| Kills Map 1 | blend line | 21,517 | **1.761** / 1.864 / 1.830 | 59.1% vs 54.5% | 21.5% / 57.0% (one-sided: beats the naive side) | 1.01 (1.01) | 0.2373 vs 0.2567 | PASS |
| Kills Map 1 | season line | 21,517 | **1.761** / 1.864 / 1.830 | 60.0% vs 56.4% | 19.6% / 57.4% (one-sided: beats the naive side) | 0.98 (1.01) | 0.2365 vs 0.2549 | PASS |

## Held-out split (2026 split 3, playoffs, Worlds) — tier 1

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | model OVER share / always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 3,397 | **2.635** / 2.793 / 2.764 | 61.8% vs 54.0% | 31.2% / 57.2% | 0.95 (0.98) | 0.2318 vs 0.2534 | PASS |
| Kills Maps 1-2 | blend line | 3,397 | **2.635** / 2.793 / 2.764 | 61.3% vs 52.6% | 31.7% / 56.0% | 0.92 (0.98) | 0.2355 vs 0.2572 | PASS |
| Kills Maps 1-2 | season line | 3,397 | **2.635** / 2.793 / 2.764 | 61.0% vs 55.2% | 32.1% / 56.0% | 0.97 (1.02) | 0.2341 vs 0.2564 | PASS |
| Assists Maps 1-2 | L10 line | 3,397 | **4.859** / 5.199 / 5.131 | 62.0% vs 51.5% | 38.6% / 53.5% | 1.03 (1.06) | 0.2320 vs 0.2569 | PASS |
| Assists Maps 1-2 | blend line | 3,397 | **4.859** / 5.199 / 5.131 | 60.2% vs 50.2% | 38.0% / 52.9% | 1.11 (1.02) | 0.2359 vs 0.2612 | PASS |
| Assists Maps 1-2 | season line | 3,397 | **4.859** / 5.199 / 5.131 | 59.3% vs 51.5% | 37.9% / 52.3% | 0.94 (0.97) | 0.2363 vs 0.2628 | PASS |
| Deaths Maps 1-2 | L10 line | 3,397 | **2.206** / 2.376 / 2.311 | 59.7% vs 51.2% | 35.9% / 52.9% | 1.23 (1.14) | 0.2295 vs 0.2570 | PASS |
| Deaths Maps 1-2 | blend line | 3,397 | **2.206** / 2.376 / 2.311 | 58.2% vs 49.5% | 37.3% / 52.3% | 1.25 (1.08) | 0.2335 vs 0.2612 | FAIL (slope) |
| Deaths Maps 1-2 | season line | 3,397 | **2.206** / 2.376 / 2.311 | 59.3% vs 51.0% | 38.9% / 51.4% | 1.01 (1.04) | 0.2344 vs 0.2631 | PASS |
| Kills Map 3 | L10 line | 1,927 | **1.773** / 1.922 / 1.855 | 63.0% vs 59.3% | 21.8% / 60.2% (one-sided: beats the naive side) | 1.06 (1.09) | 0.2264 vs 0.2450 | PASS |
| Kills Map 3 | blend line | 1,927 | **1.773** / 1.922 / 1.855 | 60.8% vs 56.6% | 20.0% / 59.3% (one-sided: beats the naive side) | 1.06 (1.10) | 0.2338 vs 0.2522 | PASS |
| Kills Map 3 | season line | 1,927 | **1.773** / 1.922 / 1.855 | 59.5% vs 57.4% | 21.4% / 59.0% (one-sided: beats the naive side) | 1.01 (0.99) | 0.2363 vs 0.2547 | PASS |
| Kills Map 1 | L10 line | 3,918 | **1.772** / 1.881 / 1.846 | 62.1% vs 57.3% | 24.1% / 58.4% (one-sided: beats the naive side) | 1.02 (1.01) | 0.2296 vs 0.2492 | PASS |
| Kills Map 1 | blend line | 3,918 | **1.772** / 1.881 / 1.846 | 59.7% vs 54.2% | 22.4% / 57.4% (one-sided: beats the naive side) | 1.12 (1.03) | 0.2368 vs 0.2578 | PASS |
| Kills Map 1 | season line | 3,918 | **1.772** / 1.881 / 1.846 | 60.8% vs 56.5% | 22.9% / 57.6% (one-sided: beats the naive side) | 1.10 (1.07) | 0.2350 vs 0.2544 | PASS |

## First out-of-sample split (2026 split 2, MSI) — tier 1

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | model OVER share / always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 4,130 | **2.595** / 2.745 / 2.730 | 61.9% vs 55.5% | 25.3% / 56.3% (one-sided: beats the naive side) | 0.76 (1.03) | 0.2327 vs 0.2515 | FAIL (slope) |
| Kills Maps 1-2 | blend line | 4,130 | **2.595** / 2.745 / 2.730 | 60.5% vs 54.0% | 24.5% / 55.9% (one-sided: beats the naive side) | 0.80 (1.01) | 0.2361 vs 0.2550 | PASS |
| Kills Maps 1-2 | season line | 4,130 | **2.595** / 2.745 / 2.730 | 60.0% vs 55.4% | 22.8% / 56.4% (one-sided: beats the naive side) | 0.84 (1.00) | 0.2357 vs 0.2548 | PASS |
| Assists Maps 1-2 | L10 line | 4,130 | **4.845** / 5.141 / 5.122 | 61.7% vs 53.8% | 33.4% / 54.2% | 1.05 (0.98) | 0.2332 vs 0.2531 | PASS |
| Assists Maps 1-2 | blend line | 4,130 | **4.845** / 5.141 / 5.122 | 61.2% vs 52.0% | 31.1% / 54.6% | 1.07 (0.98) | 0.2361 vs 0.2582 | PASS |
| Assists Maps 1-2 | season line | 4,130 | **4.845** / 5.141 / 5.122 | 61.2% vs 55.3% | 30.1% / 55.4% | 1.15 (1.07) | 0.2331 vs 0.2547 | PASS |
| Deaths Maps 1-2 | L10 line | 4,130 | **2.247** / 2.373 / 2.359 | 60.9% vs 51.4% | 34.5% / 51.8% | 1.08 (1.17) | 0.2324 vs 0.2575 | PASS |
| Deaths Maps 1-2 | blend line | 4,130 | **2.247** / 2.373 / 2.359 | 60.4% vs 50.3% | 35.1% / 50.9% | 1.13 (1.21) | 0.2341 vs 0.2605 | PASS |
| Deaths Maps 1-2 | season line | 4,130 | **2.247** / 2.373 / 2.359 | 59.6% vs 52.1% | 33.3% / 51.3% | 1.01 (1.13) | 0.2348 vs 0.2599 | PASS |
| Kills Map 3 | L10 line | 2,023 | **1.749** / 1.869 / 1.825 | 62.6% vs 58.6% | 21.4% / 59.3% (one-sided: beats the naive side) | 0.85 (0.93) | 0.2306 vs 0.2458 | PASS |
| Kills Map 3 | blend line | 2,023 | **1.749** / 1.869 / 1.825 | 62.1% vs 56.0% | 16.5% / 59.2% (one-sided: beats the naive side) | 0.90 (1.03) | 0.2346 vs 0.2524 | PASS |
| Kills Map 3 | season line | 2,023 | **1.749** / 1.869 / 1.825 | 61.8% vs 58.1% | 12.5% / 60.1% (one-sided: beats the naive side) | 1.15 (0.98) | 0.2358 vs 0.2525 | PASS |
| Kills Map 1 | L10 line | 4,235 | **1.719** / 1.838 / 1.792 | 61.2% vs 58.1% | 24.8% / 57.2% (one-sided: beats the naive side) | 1.26 (1.14) | 0.2282 vs 0.2482 | FAIL (slope) |
| Kills Map 1 | blend line | 4,235 | **1.719** / 1.838 / 1.792 | 59.0% vs 55.1% | 19.5% / 57.6% (one-sided: beats the naive side) | 1.17 (1.06) | 0.2361 vs 0.2563 | PASS |
| Kills Map 1 | season line | 4,235 | **1.719** / 1.838 / 1.792 | 60.3% vs 57.1% | 14.8% / 58.5% (one-sided: beats the naive side) | 1.00 (0.98) | 0.2362 vs 0.2549 | PASS |

## Last four weeks (informational) — tier 1

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | model OVER share / always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 173 | **2.265** / 2.672 / 2.731 | 69.5% vs 58.5% | 10.4% / 62.4% (one-sided: beats the naive side) | 2.10 (2.40) | 0.2027 vs 0.2462 | FAIL (slope) |
| Kills Maps 1-2 | blend line | 173 | **2.265** / 2.672 / 2.731 | 70.8% vs 61.5% | 5.2% / 66.5% (one-sided: beats the naive side) | 2.02 (2.06) | 0.2040 vs 0.2393 | FAIL (slope) |
| Kills Maps 1-2 | season line | 173 | **2.265** / 2.672 / 2.731 | 70.0% vs 62.1% | 2.3% / 67.6% (one-sided: beats the naive side) | 1.76 (1.90) | 0.2018 vs 0.2401 | FAIL (slope) |
| Assists Maps 1-2 | L10 line | 173 | **4.219** / 5.379 / 5.569 | 70.6% vs 47.1% | 11.0% / 63.0% (one-sided: beats the naive side) | 2.13 (3.35) | 0.1913 vs 0.2660 | FAIL (slope) |
| Assists Maps 1-2 | blend line | 173 | **4.219** / 5.379 / 5.569 | 71.2% vs 46.6% | 5.2% / 64.2% (one-sided: beats the naive side) | 2.30 (3.60) | 0.1977 vs 0.2710 | FAIL (slope) |
| Assists Maps 1-2 | season line | 173 | **4.219** / 5.379 / 5.569 | 68.2% vs 58.7% | 2.3% / 67.0% (one-sided: beats the naive side) | 2.94 (3.18) | 0.1889 vs 0.2455 | FAIL (slope) |
| Deaths Maps 1-2 | L10 line | 173 | **2.029** / 2.186 / 2.183 | 62.9% vs 44.8% | 45.7% / 48.0% | 1.54 (1.65) | 0.2246 vs 0.2684 | FAIL (slope) |
| Deaths Maps 1-2 | blend line | 173 | **2.029** / 2.186 / 2.183 | 62.5% vs 50.8% | 39.3% / 51.4% | 2.43 (1.78) | 0.2242 vs 0.2580 | FAIL (slope) |
| Deaths Maps 1-2 | season line | 173 | **2.029** / 2.186 / 2.183 | 62.9% vs 53.8% | 36.4% / 53.2% | 2.13 (1.94) | 0.2187 vs 0.2591 | FAIL (slope) |
| Kills Map 3 | L10 line | 123 | **1.544** / 1.715 / 1.751 | 64.5% vs 55.9% | 12.2% / 62.6% (one-sided: beats the naive side) | 0.89 (0.82) | 0.2278 vs 0.2589 | PASS |
| Kills Map 3 | blend line | 123 | **1.544** / 1.715 / 1.751 | 63.2% vs 54.7% | 2.4% / 65.0% (one-sided: LOSES TO the naive side) | 0.59 (0.36) | 0.2290 vs 0.2629 | FAIL (slope) |
| Kills Map 3 | season line | 123 | **1.544** / 1.715 / 1.751 | 65.3% vs 58.4% | 1.6% / 65.8% (one-sided: beats the naive side) | 0.46 (1.13) | 0.2214 vs 0.2605 | FAIL (slope) |
| Kills Map 1 | L10 line | 173 | **1.611** / 1.734 / 1.757 | 60.3% vs 63.4% | 15.6% / 60.1% (one-sided: beats the naive side) | 1.50 (1.16) | 0.2253 vs 0.2423 | FAIL (hit, slope) |
| Kills Map 1 | blend line | 173 | **1.611** / 1.734 / 1.757 | 65.4% vs 58.8% | 4.0% / 63.6% (one-sided: beats the naive side) | 1.18 (1.55) | 0.2213 vs 0.2490 | PASS |
| Kills Map 1 | season line | 173 | **1.611** / 1.734 / 1.757 | 67.1% vs 63.6% | 2.3% / 65.9% (one-sided: beats the naive side) | 1.39 (1.68) | 0.2139 vs 0.2457 | FAIL (slope) |

## Development period — tier 1

| market | line rule | n | MAE model / L10 avg / season avg | hit: model vs L10 lean (same rows) | model OVER share / always UNDER | cal. slope P(lean) (P(over)) | Brier model vs L10 rate | bar |
|---|---|---|---|---|---|---|---|---|
| Kills Maps 1-2 | L10 line | 10,367 | **2.600** / 2.753 / 2.743 | 61.3% vs 54.2% | 28.9% / 55.2% (one-sided: beats the naive side) | 0.92 (1.06) | 0.2318 vs 0.2537 | PASS |
| Kills Maps 1-2 | blend line | 10,367 | **2.600** / 2.753 / 2.743 | 61.0% vs 53.6% | 28.8% / 55.0% (one-sided: beats the naive side) | 0.93 (1.05) | 0.2338 vs 0.2555 | PASS |
| Kills Maps 1-2 | season line | 10,367 | **2.600** / 2.753 / 2.743 | 61.4% vs 55.5% | 27.8% / 55.2% (one-sided: beats the naive side) | 0.90 (1.03) | 0.2326 vs 0.2536 | PASS |
| Assists Maps 1-2 | L10 line | 10,367 | **5.057** / 5.366 / 5.346 | 61.1% vs 50.6% | 34.9% / 52.9% | 0.93 (0.99) | 0.2324 vs 0.2581 | PASS |
| Assists Maps 1-2 | blend line | 10,367 | **5.057** / 5.366 / 5.346 | 60.8% vs 50.8% | 34.6% / 52.9% | 0.88 (0.97) | 0.2347 vs 0.2593 | PASS |
| Assists Maps 1-2 | season line | 10,367 | **5.057** / 5.366 / 5.346 | 60.8% vs 53.5% | 34.2% / 53.3% | 0.91 (0.96) | 0.2334 vs 0.2569 | PASS |
| Deaths Maps 1-2 | L10 line | 10,367 | **2.178** / 2.297 / 2.296 | 60.2% vs 51.1% | 36.3% / 51.7% | 0.97 (0.98) | 0.2336 vs 0.2576 | PASS |
| Deaths Maps 1-2 | blend line | 10,367 | **2.178** / 2.297 / 2.296 | 60.0% vs 51.1% | 37.6% / 51.4% | 0.95 (0.95) | 0.2347 vs 0.2594 | PASS |
| Deaths Maps 1-2 | season line | 10,367 | **2.178** / 2.297 / 2.296 | 60.8% vs 53.7% | 37.6% / 51.4% | 1.01 (0.98) | 0.2324 vs 0.2568 | PASS |
| Kills Map 3 | L10 line | 6,338 | **1.773** / 1.900 / 1.844 | 61.2% vs 57.1% | 20.8% / 58.1% (one-sided: beats the naive side) | 1.13 (1.08) | 0.2317 vs 0.2506 | PASS |
| Kills Map 3 | blend line | 6,338 | **1.773** / 1.900 / 1.844 | 58.6% vs 53.9% | 18.0% / 57.6% (one-sided: beats the naive side) | 1.04 (0.96) | 0.2380 vs 0.2590 | PASS |
| Kills Map 3 | season line | 6,338 | **1.773** / 1.900 / 1.844 | 58.6% vs 55.3% | 16.9% / 58.0% (one-sided: beats the naive side) | 0.98 (0.84) | 0.2397 vs 0.2597 | PASS |
| Kills Map 1 | L10 line | 13,364 | **1.770** / 1.868 / 1.838 | 61.2% vs 56.7% | 24.2% / 57.3% (one-sided: beats the naive side) | 1.03 (1.04) | 0.2322 vs 0.2499 | PASS |
| Kills Map 1 | blend line | 13,364 | **1.770** / 1.868 / 1.838 | 59.0% vs 54.4% | 21.8% / 56.6% (one-sided: beats the naive side) | 0.93 (0.99) | 0.2379 vs 0.2566 | PASS |
| Kills Map 1 | season line | 13,364 | **1.770** / 1.868 / 1.838 | 59.7% vs 56.2% | 20.2% / 57.0% (one-sided: beats the naive side) | 0.95 (1.00) | 0.2370 vs 0.2550 | PASS |

MAE in bold is the model's (the published projection, the median); hit rates are the model's lean and the L10 lean on the same rows (the rows where the L10 leans; L10 ties are no lean); 'always UNDER' is the naive side at the same lines. Probabilities are the walk-forward calibrated ones (each week mapped by a fit on earlier weeks only).

## Calibration

Window chosen on the development period only (log-loss of the walk-forward calibrated P(lean), L10 lines, tier 1, all markets): **all** (scores: {"28": 3.28846, "56": 3.28391, "all": 3.27712}).

- Kills Maps 1-2, held out, L10 lines (bin: n / stated / hit): 50-55: 863 / 52.7 / 56.4; 55-60: 865 / 57.4 / 55.7; 60-65: 719 / 62.4 / 62.3; 65-70: 512 / 67.4 / 67.4; 70-75: 293 / 72.1 / 73.4; 75-80: 110 / 77.0 / 80.0; 80-85: 32 / 81.6 / 84.4; 85-90: 3 / 86.8 / 100.0
- Assists Maps 1-2, held out, L10 lines (bin: n / stated / hit): 50-55: 866 / 52.8 / 55.2; 55-60: 885 / 57.4 / 54.8; 60-65: 740 / 62.4 / 60.9; 65-70: 480 / 67.3 / 71.3; 70-75: 299 / 72.3 / 76.9; 75-80: 105 / 77.1 / 78.1; 80-85: 19 / 81.7 / 57.9; 85-90: 2 / 88.2 / 50.0; 90-95: 1 / 91.2 / 100.0
- Deaths Maps 1-2, held out, L10 lines (bin: n / stated / hit): 45-50: 36 / 49.8 / 52.8; 50-55: 929 / 52.5 / 52.1; 55-60: 818 / 57.4 / 54.5; 60-65: 658 / 62.4 / 62.9; 65-70: 476 / 67.3 / 67.9; 70-75: 262 / 72.2 / 77.1; 75-80: 155 / 77.2 / 80.6; 80-85: 48 / 81.7 / 77.1; 85-90: 14 / 86.7 / 100.0; 90-95: 1 / 91.1 / 100.0
- Kills Map 3, held out, L10 lines (bin: n / stated / hit): 45-50: 16 / 49.9 / 62.5; 50-55: 486 / 52.5 / 53.9; 55-60: 504 / 57.4 / 59.9; 60-65: 374 / 62.5 / 62.8; 65-70: 234 / 67.3 / 69.2; 70-75: 184 / 72.4 / 76.6; 75-80: 94 / 77.5 / 81.9; 80-85: 31 / 81.7 / 80.6; 85-90: 4 / 85.7 / 75.0
- Kills Map 1, held out, L10 lines (bin: n / stated / hit): 45-50: 256 / 49.3 / 44.1; 50-55: 939 / 52.5 / 54.2; 55-60: 903 / 57.4 / 57.8; 60-65: 688 / 62.5 / 63.7; 65-70: 491 / 67.4 / 67.4; 70-75: 324 / 72.4 / 69.8; 75-80: 202 / 77.3 / 84.2; 80-85: 98 / 82.2 / 77.6; 85-90: 17 / 86.7 / 94.1

Production map candidates, fitted on the chosen window of rows at each line rule:

- L10 line: Kills Maps 1-2 a=0.0211, b=0.9209 (n 17894), Assists Maps 1-2 a=0.0264, b=0.8616 (n 17894), Deaths Maps 1-2 a=-0.0183, b=0.9884 (n 17894), Kills Map 3 a=0.0093, b=0.9435 (n 10288), Kills Map 1 a=-0.052, b=1.0387 (n 21517)
- blend line: Kills Maps 1-2 a=0.0253, b=0.8908 (n 17894), Assists Maps 1-2 a=0.0286, b=0.8235 (n 17894), Deaths Maps 1-2 a=-0.0216, b=0.9922 (n 17894), Kills Map 3 a=0.0234, b=0.9248 (n 10288), Kills Map 1 a=-0.0436, b=1.0093 (n 21517)
- season line: Kills Maps 1-2 a=0.0145, b=0.8811 (n 17894), Assists Maps 1-2 a=-0.0121, b=0.8772 (n 17894), Deaths Maps 1-2 a=-0.0277, b=0.9865 (n 17894), Kills Map 3 a=0.046, b=0.8185 (n 10288), Kills Map 1 a=-0.0206, b=0.9886 (n 21517)

## Where the projection runs high or low — full window (tier 1, L10-line rows)

actual / projected mean (n, model hit rate). Above 1: the projection ran low.

| market | all | domestic best-of-one | domestic best-of-three | domestic best-of-five | international event |
|---|---|---|---|---|---|
| Kills Maps 1-2 | 1.010 (17,894, 61.3%) | — | 1.007 (12,688, 60.9%) | 1.003 (3,856, 61.9%) | 1.058 (1,350, 62.5%) |
| Assists Maps 1-2 | 1.015 (17,894, 61.0%) | — | 1.009 (12,688, 61.2%) | 1.023 (3,856, 59.6%) | 1.047 (1,350, 63.5%) |
| Deaths Maps 1-2 | 1.007 (17,894, 60.7%) | — | 1.006 (12,688, 61.3%) | 0.995 (3,856, 57.8%) | 1.050 (1,350, 63.0%) |
| Kills Map 3 | 0.981 (10,288, 61.6%) | — | 0.962 (5,333, 61.3%) | 1.000 (3,945, 61.9%) | 1.010 (1,010, 62.4%) |
| Kills Map 1 | 0.996 (21,517, 60.9%) | 1.062 (2,368, 59.7%) | 0.990 (13,156, 60.4%) | 0.971 (3,968, 61.5%) | 1.006 (2,025, 64.0%) |

## Where the projection runs high or low — held-out split (tier 1, L10-line rows)

actual / projected mean (n, model hit rate). Above 1: the projection ran low.

| market | all | domestic best-of-one | domestic best-of-three | domestic best-of-five | international event |
|---|---|---|---|---|---|
| Kills Maps 1-2 | 0.991 (3,397, 61.7%) | — | 0.986 (2,183, 60.9%) | 0.984 (797, 61.9%) | 1.030 (417, 65.2%) |
| Assists Maps 1-2 | 1.003 (3,397, 61.3%) | — | 0.996 (2,183, 60.4%) | 1.009 (797, 60.5%) | 1.024 (417, 67.2%) |
| Deaths Maps 1-2 | 0.985 (3,397, 60.8%) | — | 0.982 (2,183, 61.4%) | 0.965 (797, 56.0%) | 1.042 (417, 66.7%) |
| Kills Map 3 | 0.963 (1,927, 63.2%) | — | 0.928 (860, 63.4%) | 0.996 (819, 63.1%) | 0.983 (248, 62.5%) |
| Kills Map 1 | 0.998 (3,918, 61.3%) | 1.526 (159, 52.2%) | 0.982 (2,202, 60.4%) | 0.962 (820, 62.1%) | 0.973 (737, 65.1%) |

## The fitted constants at the last refit

- Refit 2026-11-03T00:00:00Z: Elo temperature tau = 0.7956689180393678, series-strength sd sigma_p = 0.8077.
- Duration: {"a": 3.48161, "b": -0.07898, "c": -0.27015, "t": 0.06848, "e3": 0.00709, "median_min": 31.5, "n": 1395}.
- Dispersion d / series frailty variance s2 / residual bias: kills 1.4803 / 0.01575 / 0.9846; deaths 1.0 / 0.01261 / 0.986; assists 1.4302 / 0.00818 / 0.9866.
- Elo next-game log-loss: dev 0.64572 (n 3442); dev_inter_league 0.68109 (n 540); split2 0.62383 (n 1127); holdout 0.65842 (n 1049).
- Options: `{"half_life": 20.0, "k_level": 8.0, "k_split": 12.0, "gamma": {"kills": 0.0, "assists": 0.0, "deaths": 0.0}, "use_sigma_p": true, "use_frailty": true, "use_tau": true, "use_tempo": true, "use_lv": true, "ref_hl": 45.0, "dur_hl": 30.0, "decider": true, "ref_tiers": [1], "ctx_factors": false, "ctx_days": 365}`.
