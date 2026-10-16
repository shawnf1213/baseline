# Why NBA projections sit far from the line — minutes study, 2026-10-16

Operator, 2026-10-16 evening: "minute projections for nba are skewed ruining
projections, they sit way too far away from the line ... this needs to be
looked into before regular season next week, even the admin alerts arent
flipping any leans which makes no sense."

Research only. Nothing in the model was changed by this study.

## 1. The preseason board: exhibition minutes plus edge selection

The preseason path (operator ruling 2026-10-08) prices an exhibition on the
player's own preseason minutes, recency-blended, times last season's
per-minute rates.

**The minutes estimate itself is only modestly low.** Over every player-game
of this preseason with at least one earlier appearance (n=1,068):

| Last season's role | Player-games | Actual − projected minutes | MAE |
|---|---|---|---|
| Starter (28+ min) | 215 | +3.3 | 5.4 |
| Rotation (20–28) | 278 | +1.4 | 4.3 |
| Bench (<20) | 286 | +0.3 | 4.9 |
| New or thin | 289 | −0.6 | 5.6 |

Starters ramp through the preseason — 16.5, 19.7, 20.6, 22.6 and 24.2
minutes in team games 1 to 5, against 31.4 last season — and a backward
average of earlier exhibitions trails the ramp.

**The posted plays are where it goes wrong.** The board posts the rows
furthest from the line, so it selects exactly the players whose minutes are
most underestimated:

| Posted preseason plays (175; 137 graded) | |
|---|---|
| Leans | 162 UNDER, 13 OVER |
| Record | UNDER 75-50 (60 %), OVER 5-7 |
| Our minutes vs actual | 4.3 minutes low (MAE 5.5) |
| The line's implied minutes vs actual | 2.7 minutes high (MAE 5.1) |
| UNDER losses: our minutes vs actual | 7.2 minutes low |
| Median projection below the line | 28 % |

The gap widened as lines rose with the ramp: median 21.5 % on 10/8, 14–17 %
on 10/9–10/10, then 24.5, 28.7, 33.4, 37.3, 32.5 and 30.6 % from 10/11 to
10/16. The UNDERs still won because the books overestimated preseason
minutes too, but the printed number (Wiggins PRA 10.4 against 19.5) was not
a credible projection.

**The admin alerts** could not flip a lean for the same reason: with the
projection about 28 % below the line, a teammate change worth a few per cent
cannot cross it.

**A measured fix for next October.** Blending 60 % preseason minutes with
40 % of last season's minutes cut the minutes error by about 15 % and
removed the bias in both autumns: MAE 4.80 → 4.05 (bias +1.5 → −0.8) this
year, 5.09 → 4.51 (+1.6 → −0.1) last year. Tonight was the last preseason
night, so it cannot change this year's boards.

## 2. The regular-season path has no such skew

The regular-season projection reads regular-season minutes, and its errors
are centred. Replayed on last season's first 20 games per team (6,595
player-games, 2025-26, with 2024-25 as the prior season):

| Minutes estimate | Games 1–3 | Games 4–8 | Games 9–20 |
|---|---|---|---|
| Today's board (current season, 8+ games) | not priced | not priced | MAE 4.77, bias +0.5 |
| Current season only, from game 2 | 5.07 | 4.39 | 4.89 |
| Last season's last 20 games | 6.23 (bias −1.4) | 6.26 | 6.31 |
| Preseason, last 2 games | 7.63 (bias +1.6) | 7.79 | 8.06 |
| Blend: last season worth 1 game, dropped on a team change | 5.37 (bias −0.8) | 4.36 | 4.87 |

Preseason minutes are the worst predictor of regular-season minutes, and
current-season minutes are already as good as they get by games 4–8.

Zero-minute rows, which would drag the average down, are not a factor: the
regular-season logs carry 2–3 per season.

## 3. The real regular-season problem: the board will post nothing for weeks

Three gates stack:

1. **Before opening night** every player is priced on last season only and
   held back by the current-season gate.
2. **Games 1–7:** a player needs 8 current-season games before he is priced
   at all.
3. **Confidence:** the sample-size score is 26 under 15 current-season
   games, 38 at 15–24, 48 at 25+, and every other component together adds
   at most 22. The maximum is 48 under 15 games, 60 at 15–24 only with
   every bonus firing, and 68 from 25 games. The floor is 60. In practice
   nothing qualifies until about game 25, early December.

## 4. An early-season projection, backtested

Minutes as the blend above; per-minute rates from the current season shrunk
toward last season's per-minute rate, with last season worth a fitted
number of games. Same replay of last season's opening weeks:

| Stat (MAE) | Today's board, games 9–20 | Blend, games 1–3 | Blend, 4–8 | Blend, 9–20 | Prior weight |
|---|---|---|---|---|---|
| Points | 4.70 | 4.97 | 4.33 | 4.47 | 6 games |
| Rebounds | 1.94 | 1.97 | 1.83 | 1.86 | 8 games |
| Assists | 1.38 | 1.35 | 1.31 | 1.31 | 4 games |
| Threes | 0.92 | 0.91 | 0.85 | 0.86 | 8 games |

Bias is within ±0.25 everywhere. In a team's first three games the blend is
as accurate as today's model is in games 9–20, and it is more accurate than
today's model from game 4 on.

## Method notes

- Projections "as of" each game use only earlier games. The current-season
  blend is the production formula (0.65 × decayed last 10 + 0.35 × mean).
- "Implied minutes" for a posted play = our minutes × line ÷ our projection.
  It is an approximation (the book's rates are not ours).
- Nothing here is fitted to book lines: every estimate is scored against
  the minutes and stats actually recorded.
- Scripts: scratchpad `nba/minutes_study.py`, `nba/rates_study.py`,
  `nba/zero_rows.py`.
