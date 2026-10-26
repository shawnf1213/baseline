# NFL rework — Phase 0: what is broken and the plan (2026-10-25)

Operator, 2026-10-25: "we need a massive nfl rework"; boards held meanwhile
("Hold until the fix", FREEZE_LOG 63). This is the evidence and the proposed
rebuild, written BEFORE any model code changes. Nothing below is live.

## 1. The record (read-only; every graded row in nfl_picks, weeks 1–7)

283 graded lines, 171 of them posted (scratchpad `nfl_diag.py`,
`nfl_diag_volume.py`). Since 2026-09-21 only posted plays reach the table, so
this is mostly the posted set plus the 9/20 scan dump.

**The line beats the projection on every prop.**

| prop | n | hit | bias (proj − actual) | MAE model | MAE line | model closer |
|---|---|---|---|---|---|---|
| pass_yards | 30 | 46.7% | −18.6 | 73.9 | 69.4 | 43% |
| receiving_yards | 146 | 56.2% | −1.5 | 24.6 | 23.5 | 45% |
| receptions | 52 | 54.9% | −1.0 | 2.04 | 1.88 | 46% |
| rush_yards | 55 | 43.6% | −7.4 | 29.1 | 20.8 | 27% |

How much information our gap from the line carries: regressing
(result − line) on (projection − line) gives slope +0.12 and r +0.05 overall.
Rush yards is negative (−0.33): when we disagree with the line, the result
tends to go the other way.

**The misses are volume, not efficiency.** These are graded UNDERs whose
drivers carry the projector's own volume, compared with nflverse week stats:

| UNDERs | volume projected | volume actual | efficiency projected | efficiency actual |
|---|---|---|---|---|
| rush yards (16) | 9.1 carries | 16.6 | 4.10 ypc | 4.29 |
| pass yards (7) | 25.6 attempts | 34.0 | 7.07 ypa | 8.09 |
| receptions (18) | 5.1 targets | 6.6 | .674 catch | .686 |

The worst misses are backups promoted by injuries:

| player | volume projected | actual | line |
|---|---|---|---|
| Ollie Gordon II | 7.2 carries | 25 | 57.5 |
| Braelon Allen | 7.0 carries | 24 | 71.5 |
| Chuba Hubbard | 9.4 / 11.4 carries | 20 / 28 | — |
| Tyler Huntley | 19.2 attempts | 34 | 199.5 |
| Sam Darnold | 27.1 attempts | 51 | — |

**It grows as injuries pile up.** Mean bias by week:

| week | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|
| bias | −6.4 | −8.4 | −3.3 | −11.8 | −18.5 |

**Confidence carries no information.**

| shown | 57.5% | 62% | 67% | 72% | 77% | 85% |
|---|---|---|---|---|---|---|
| realised | 42% | 62% | 44% | 55% | 54% | 58% |

Posted record: 96-74 (56.5%), with weeks 6–7 at 17-16 and 8-13.

## 2. Why: the code (read 2026-10-25; key claims re-verified by hand)

### 2.1 Volume cannot see a role change

- Recency weights are season-blind: `0.5 ** (i/6)` across both seasons, with
  `NFL_PRIOR_SEASON_WEIGHT` = 1.0 (usage.py:72, 553-557). At week 7, last
  season still holds about 41% of the weight for a 17-game veteran.
- Injuries, inactives and teammate absences are never loaded; nothing
  redistributes a missing starter's carries or targets (client.py:214-224).
- QB attempts and RB carries are the weighted mean of every appearance, relief
  games included (usage.py:680-682). A promoted backup is therefore priced on
  backup volume.
- The 10/14 `NFL_VOLUME_HALFLIFE` knob was written for exactly the Braelon
  Allen and Hubbard cases (usage.py:75-87). It was never set.
- The depth chart changes no posted number. The demotion-only rescale touches
  only "prior season only" rows, and the board drops those
  (usage.py:218-254, 729; board.py:463-466).

### 2.2 Stars are pulled toward UNDER

- Efficiency rates are shrunk with the recency-WEIGHTED target, carry or
  attempt sum as the sample size (usage.py:565-581, 671-699). That is 2–3× the
  intended pull.
- Together with the target-share shrink, a WR1 at 0.28 share and 10.0 yards
  per target projects about 11% low.

### 2.3 Team volume

- Team volume is the raw current-season mean from the first game on, with no
  shrinkage (usage.py:775-818).
- The market total is accepted and never used (volume.py:117-118, 172).
- Opponent pace is ignored.
- Script multipliers are relative to the team's own season rates, so team
  strength is partly counted twice.

### 2.4 Defence

- Shrunk twice: once inside team ratings with k = 900 plays, then again by the
  season blend (ratings.py:53-58, 139-146, 197-229).
- The current season keeps about 5% of its signal, so the factor moves the
  number by about ±3%.
- One team-level factor serves WR, TE and RB alike.
- The pass factor counts sack yards over non-sack attempts.

### 2.5 Probabilities are overconfident by construction

- The yardage distribution is each game's result divided by that player's own
  in-sample mean (distributions.py:104-121). It measures game noise around a
  KNOWN mean and contains no projection error.
- There is no calibration step.
- Ranking by this probability selects the largest disagreements with the
  line, which is where the model most likely missed news (board.py:324-333).

### 2.6 Board and posting

- There is no injury gate.
- Boards post at 22:00 the night before and never re-scan, so they never see
  game-day inactives.
- Underdog's scan drops every player PrizePicks just posted. The posted log
  has no book key (board.py:130-143, 488-499), so Underdog gets PrizePicks'
  leftovers.
- There are no caps per game or per prop.

### 2.7 Measurement

- Only posted plays are logged, and there is no `model_version`.
- backtest.py:
  - uses whole-season team rates, future weeks included (backtest.py:189);
  - runs different ratings and coverage from production;
  - scores means only: no lines, no probabilities, no hit rate;
  - never tests weeks 1–5.
- A pick's week comes from the posting process's clock, not from the game
  (store.py:85-86).
- A player who took snaps but had no touch is graded VOID, where the books
  grade 0 (recap.py:54-69).

## 3. The rebuild (proposed; mirrors the NBA rebuild, FREEZE_LOG 20/35)

### Phase 1 — Measurement first

- **Every priced line on both books, every slate**, logged with a
  `qualified` flag, `model_version`, and the previous version's projection;
  graded nightly. This is the NBA `pricedlines` pattern: a selection-free
  record per version.
- **`model_version` on nfl_picks**; every change gets a new version.
- **Backtest rebuilt to replay production exactly:**
  - no future data;
  - the same ratings and gates;
  - 2024–2025 walk-forward plus 2026 weeks 1–7;
  - scored on log loss, Brier, calibration and volume error;
  - 2026 also scored against the lines we logged.
- **Grading fixes:** the week comes from the game date, and a player who took
  a snap is graded the way the books grade him.

### Phase 2 — Availability and role (the main fix)

- **Injury status every scan** (ESPN, as the NBA reads it; nflverse practice
  reports). Out and Doubtful players are dropped.
- **Teammate absences redistribute volume.** A missing player's targets,
  carries and attempts move by measured with/without splits, shrunk (the NBA
  absences.py pattern), falling back to a depth-chart redistribution.
- **Role from the current depth chart and snap share, both directions** —
  promotions as well as demotions — for carries and QB attempts as well as
  targets.
  - A starting QB gets team dropbacks.
  - Relief appearances leave a starter's sample.
- **Last season becomes a fading prior** (the NBA early-season pattern), not
  older games at full weight. A player who changed teams has his prior
  rescaled to the new role.
- **Game-day rescan after inactives** (proposed: Sunday about 11:40 ET for the
  early games, about 15:00 ET for the late games). Only new plays post, as
  "Additional Plays", the way the NBA 3 PM rescan does.

### Phase 3 — Volume, efficiency and probability core

- **Team plays and pass rate from the market.** The spread and total give an
  implied team total, which is fitted to plays and pass rate on 2022–25
  team-games and blended with team history and opponent pace (the NBA
  market.py pattern).
- **Efficiency shrinkage on real counts.** Defence is rebuilt with a single
  shrinkage and by position group where the sample allows.
- **A predictive distribution that includes projection error:**
  - built from walk-forward actual ÷ projected, by prop and volume band;
  - a 10+ target band added.
- **Confidence = calibrated P(side)**, fitted walk-forward. The 0.52 board
  floor and the 0.80 ⭐ bar are re-set on that scale.

### Phase 4 — Board

- Each book gets its own best plays.
- Out and Doubtful players are held.
- **Role-disagreement hold.** A play whose projected volume sits far below
  what the line implies, with no availability reason found, is held, because
  it usually means the model missed news. The line is used as a gate here,
  never as an input to the number: projections stay independent of the book.
- **Caps:** two per prop per list (the tennis and NBA rule) and at most one
  play per game.

### Acceptance (pre-registered; judged on inputs and selection-free metrics, not on the W-L of touched picks)

On the production-exact backtest and on every logged 2026 line, v2 must:
- beat v1 on log loss and Brier;
- show no bias by lean or by line size (within noise);
- at least halve the volume error on games after a teammate absence;
- have calibration error under 3 points in every confidence band.

The gap to the line's MAE is reported, not gated.

## 4. Open decisions (operator)

1. Live as a new model version once acceptance passes (the NBA precedent), or
   shadow first (north-star rule 4)?
2. Target slate: TNF 10/29, or the Sunday 11/1 board (posted Saturday 10/31
   at 22:00)?
3. The game-day inactives rescan: add it?
4. The website and app NFL projections still run v1 while the boards are
   held: keep them showing, or hide them until v2?
