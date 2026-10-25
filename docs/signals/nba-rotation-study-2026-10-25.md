# Weekly rotations and the minutes base — replay of 2025-26, 2026-10-25

Operator, 2026-10-24: "for nba, starting now, rotations should be tracked and
updated at the end of each week, in order to sharpen minutes for projections".

Tracking is live (nba/rotation.py, FREEZE_LOG 60). This study asked whether
the weekly snapshot sharpens the minutes base. Nothing in the projection was
changed by it.

## Data

- **Who started every game of 2025-26.** stats.nba.com `leaguedashplayerstats`
  with `StarterBench=Starters` over a single date. A player plays at most one
  game a day, so this is a per-game flag. That took 164 dates, one request each,
  with no failures and 10–150 starters a date.
  - `playergamelogs` ignores the same filter: it returned all 642 rows of
    2026-27 for both `Starters` and `Bench`.
- **2024-25 by role.** Season totals for starters (1 request) against that
  season's log, giving each player's games and minutes as a starter and off
  the bench. This is the early-season prior's role.

## Method

- **Snapshots.** One per Sunday of 2025-26, 25 in all, each built from the
  games up to that day.
  - A player's role is that of at least 2 of his last 3 games.
  - His run in that role ignores a single game in the other role, such as a
    spot start or a night off the bench. Two such games in a row end it.
  - A change of role is a stint of 5 straight games in the other role just
    before the run (3 and 8 were also tried).
- **Pricing.** Every player-game in week W is priced with the snapshot that
  closed week W−1, which is the cadence production will run on. The production
  code does the pricing (`usage.player_usage` → `minutes.project`, with no
  game, injury or rest context). The term is off for the baseline and on for
  each variant.
- **Scoring.** Against the minutes actually played: 25,500 priced
  player-games, baseline MAE **4.886**. Nothing is fitted to book lines.

## Results

| Variant | Fired | MAE where it fired | Bias there (proj − actual) | Overall MAE |
|---|---|---|---|---|
| Prior: last season's minutes in the role he holds now (else dropped), early season | 5.9% | 4.936 → 4.917 | −0.21 → −0.21 | 4.886 → 4.885 |
| Long run: season-mean third → his mean in the current role, no shrink | 13.9% | 4.904 → 4.933 | −0.10 → +0.31 | 4.886 → 4.891 |
| … shrunk toward the season mean, worth 6 games | 13.8% | 4.901 → 4.890 | −0.11 → +0.12 | 4.886 → 4.885 |
| … worth 12 games | 13.6% | 4.908 → 4.891 | −0.09 → +0.08 | 4.886 → 4.884 |
| … change = 3-game stint, shrink 6 (best) | 21.2% | 4.971 → 4.956 | −0.24 → −0.09 | 4.886 → **4.883** |
| … change = 8-game stint | 9.0% | 4.971 → 4.951 | −0.16 → +0.16 | 4.886 → 4.885 |
| Prior + long run (5, shrink 6) | 18.9% | 4.907 → 4.895 | −0.09 → +0.09 | 4.886 → 4.884 |
| Clean series: spot starts and a changed role's old games out of the minutes | 35.7% | 5.164 → 5.220 | −0.29 → −0.32 | 4.886 → **4.906** |
| Spot starts / off-role nights out only | 22.4% | 5.416 → 5.465 | −0.41 → −0.76 | 4.886 → 4.898 |

The best changes are about 1 standard error. The paired differences have an
SD near 0.8 minutes, so 5,416 games give an SE of about 0.011. On that basis
none of them sharpens the minutes. Removing games makes the base worse.

## Why

- **The base already reads a role change.** Two thirds of the blend is a last
  ten decayed with a half-life of five games, and the trend term moves it
  halfway to the last three after three games 5+ minutes off. A weekly
  snapshot is no faster than that.
- **Roles revert, and spot starts carry information.** Taking a bench player's
  spot starts out of his minutes lowered the base, but he kept playing more
  (bias −0.41 → −0.76). The injuries behind a spot start tend to persist, and
  an injury fill-in starter often goes back to the bench. The games in the
  "old" role still describe him.
- **The early-season prior is worth 1 game,** so matching it to the role moves
  little (5.9% of games, −0.02 minutes).

## What the data does point at

On the games where a role changed, the model **under-projects** by about
0.1–0.4 minutes: it is slow for players gaining minutes. If anything sharpens
the minutes there, it is a faster response to the recent games (the trend
term's threshold and weight), not a weekly role label. That is a separate
change and was not tested here.

## Live from this study

- Tracking: last night's starters every morning, and the weekly snapshot each
  Monday.
- The Monday log: each team's starting five and the players whose role changed.
- No minutes term: the code for the variants above was taken back out of
  usage.py and minutes.py before the deploy.

## Scripts

All in the session scratchpad, as with the minutes study: `rot_fetch.py`
(the starters), `rot_backtest.py` (the replay, run against usage.py with the
term patch `rotation_minutes_term.patch` applied), with the data in `rot_data/`.
