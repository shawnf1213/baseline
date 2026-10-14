# Phase 1 — Signal 1, market prices, in shadow

FREEZE_LOG entry 17. Built, verified and deployed 2026-10-14. **Shadow only:**
the `market` apply switch is off and, in this build, nothing applies a signal
whatever the switch says. Members see no change.

## What Signal 1 records with every tennis pick

| Step | Detail |
|---|---|
| Sources | Sofascore moneyline (the anchor's own read, de-vigged proportionally, raw decimals kept) and the FanDuel full event menu (`event-page … &tab=popular`: match betting, set betting, match total games). Both are free and already in use; The Odds API was not approved; Pinnacle's guest API was not added because its terms were never checked. |
| Capture time | At calculate time, which is board generation; `captured_at` (UTC) is logged. If Sofascore's scheduled start has passed the capture is refused and logged as missing ("match already started"). |
| Market win probability | Median of the de-vigged moneylines across the books that answered (today: two on ATP, one on WTA). |
| Proposed win probability | 0.75 × market median + 0.25 × decompressed model win probability, then capped to ±8 points of the win probability the posted projection actually used. The posted blend is 0.7 / 0.3 on one book. |
| P(3 sets) readings | Set betting: FanDuel correct-score runners, match set scores only (2-0, 2-1, 1-2, 0-2), de-vigged, P(distance). Total line: FanDuel match total → the fitted `p3_from_match_total`, logged for every prop but used only where the prop is not Total Games or Player Total Games Won (operator rule). Rule: the length model's own reading at the shadow win probability. Expected sets for the shadow projection is the median of the readings present. |
| Signal-only projection | The prop's own projector or mixture re-run on copies of the stat dicts with the shadow win probability and expected sets; the posted post-model layer (indoor, altitude, bias correction) is carried over as the posted delta; capped to ±8% of the posted projection; `lean_only`, and `p_over_only` for the mixture props. |
| Props | Fantasy Score, Player Total Games Won, Break Points Won, Aces, Total Games. Double Faults and Break Points Saved log `applies: false` (no win-probability input of their own in this phase). |
| Where it lands | `signals` block of the calculate response; `picks.signals` (new column) through the bot; stripped from the lean `/api/results/record` payload, kept under `full=1`. |
| Switches | `SIGNALS_SHADOW_COMPUTE` (default on) silences the whole layer. `GET/POST /api/admin/signals` (admin token) reads and sets the per-signal apply override in the durable cache, re-read every 20 seconds; env `SIGNAL_MARKET_ENABLED` is the default, off. |
| Caps | Win probability ±8 points, projection ±8%, confidence ±6 points, fixed in code, `capped` logged when one binds. |

## Verification — 2026-10-14, today's PrizePicks board, production environment

Method: one process per match, the projection run with the shadow layer OFF,
OFF again (control), then ON; every response key diffed except `signals`.

| Match | Prop, line | Posted: projection, lean, confidence | Books (median) | Model wp → wp used | Shadow wp (Δ pts) | P(3 sets) readings | Signal-only projection (Δ) | Lean, signal only |
|---|---|---|---|---|---|---|---|---|
| Davidovich Fokina v Gea | Fantasy Score 13.0 | 13.0, OVER, 50 | 2 (0.5262) | 0.51 → 0.5307 | 0.5299 (−0.08) | set betting 0.4158, total 22.5 → 0.2505 | 12.9 (−0.1) | — |
| Zverev v de Minaur | Fantasy Score 19.0 | 18.5, UNDER, 53 | 2 (0.6612) | 0.51 → 0.6217 | 0.6311 (+0.94) | set betting 0.4087, total 22.5 → 0.2505, rule 0.30 | 18.6 (+0.1) | UNDER |
| Tan v Stefanini | Break Points Won 3.5 | 4.0, OVER, 64 | 1 (0.3373) | 0.422 → 0.3413 | 0.3406 (−0.07) | rule only | 4.0 (0.0), p_over 0.5627 | OVER |
| Tan v Stefanini | Player Total Games Won 11.5 | 10.0, UNDER, 55 | 1 (0.3373) | 0.422 → 0.3413 | 0.3406 (−0.07) | rule 0.30 → 2.30 sets | 9.9 (−0.1), p_over 0.4415 | UNDER |
| Sakkari v Pohankova | Player Total Games Won 12.5 | 12.0, UNDER, 25 | 1 (0.6818) | 0.48 → 0.6201 | 0.6304 (+1.03) | rule 0.30 → 2.30 sets | 11.4 (−0.6), p_over 0.4214 | UNDER |
| Pohankova v Sakkari | Player Total Games Won 10.5 | 11.0, OVER, 60 | 1 (0.3182) | 0.52 → 0.3916 | 0.3793 (−1.22) | rule 0.45 → 2.45 sets | 10.9 (−0.1), p_over 0.5798 | OVER |
| Zverev v de Minaur | Aces 9.5 | 9.9, OVER, 57 | 2 (0.6547) | 0.51 → 0.6217 | 0.6263 (+0.46) | set betting 0.4098, total 0.2505, rule 0.30 (logged; the ace projector buckets sets internally) | 9.4 (−0.5) | UNDER |
| Ruud v Jodar | Aces 6.5 | 6.0, UNDER, 58 | 2 (0.4274) | 0.339 → 0.3533 | 0.3633 (+0.99) | set betting 0.4209, rule 0.30 | 6.0 (0.0) | UNDER |
| Davidovich Fokina v Gea | Total Games 22.5 (board match re-typed) | 23.6, OVER, 64 | 2 (0.5298) | 0.51 → 0.51 (posted TG anchors to the book total, not the moneyline) | 0.5326 (+2.26) | set betting 0.4135, rule 0.50 (logged; the games projector takes its own reading) | 23.6 (0.0) | OVER |
| Sakkari v Pohankova | Total Games 20.5 | 21.4, OVER, 69 | 1 (0.6818) | 0.48 → 0.48 | 0.56 (+8.0, **capped**) | rule 0.45 | 21.2 (−0.2) | OVER |

Raw inputs behind the table, as logged: Sofascore decimals Zverev/de Minaur
1.44 / 2.75 (overround 0.0581), FanDuel 1.444 / 2.88; Ruud/Jodar Sofascore 2.20
/ 1.67, FanDuel 1.658 / 2.26; Davidovich Fokina/Gea Sofascore 1.80 / 2.00,
FanDuel 2.02 / 1.82; Tan/Stefanini Sofascore 2.75 / 1.40; Sakkari/Pohankova
Sofascore 1.40 / 3.00. FanDuel set betting Zverev: 2-0 at 2.2, 2-1 at 3.5, 0-2
at 4.7, 1-2 at 5.7. FanDuel match total 22.5 at 1.847 / 1.893 (Davidovich
Fokina) and 22.5 (Zverev). FanDuel had no match-betting market for the WTA
Wuhan matches, so those ran on one book.

**Posted board unchanged.** In all eight rows the posted projection, lean and
confidence were identical with the layer off and on, and every other response
key matched except two sub-keys of `player_stats` / `opponent_stats`
(`recency_weighted_aces`, `recency_weighted_aces_per_set`), which also differ
between two consecutive OFF runs. That is pre-existing run-to-run drift in the
recency weights, not the shadow layer; the shadow re-run works on deep copies of
the stat dicts.

**Two things the signal exposed about the production model, for the record,
not changed:**

- Aces: the projector maps the win-probability gap to expected sets in buckets
  (gap > 25 points → 2.3 sets, 10–25 → 2.45). Zverev's gap crosses 25 at the
  shadow win probability, so a move of under one point steps the ace projection
  down 0.5 and flips the lean. The signal-only number is faithful to what
  production would do with that win probability; the step is the model's.
- Player Total Games Won for Sakkari moves −0.6 games for +1.03 points of win
  probability, because the shadow re-derives the combined games total at the new
  win probability, as production does.

## Limitations in this phase

- "Median across books" is a median of at most two today. A third free book
  would need its terms checked first.
- Fantasy Score: the games margin is held at the posted value (it is built from
  the posted Total Games projection). Player Total Games Won re-derives it.
- Break Points Won: set betting cannot enter the mixture; the signal moves the
  win probability only.
- Aces: the projector derives match length internally from the win probability;
  the set-betting and total-line readings are logged but not applied.
- Total Games: the games projector has no expected-sets override, so the
  set-betting reading is logged and the shadow projection uses the length
  model's own expected sets at the shadow win probability. The posted
  book-total anchor is re-applied unchanged (it is the current model, not this
  signal). Letting set betting enter the Total Games number needs an additive
  override on the projector, which this phase deliberately did not touch.
- Double Faults and Break Points Saved log `applies: false`; that path was not
  exercised on a board row today.
- Expected-sets readings use the fitted main-draw mapping for the total line.

## Phase 1b — operator follow-ups (2026-10-14, commit af1c032)

- **Set betting as expected sets, shadow only.** Both projectors take an
  additive `expected_sets_override`; the shadow block logs `set_betting_sets`
  for Aces and Total Games two ways (shadow win probability + market sets;
  current win probability + market sets). First reading: Davidovich Fokina v
  Gea Total Games, projector 2.50 sets, set betting 2.413 → 23.4 both ways
  against 23.6 posted (book anchor re-applied).
- **Known issue logged:** the ace and games projectors step expected sets at
  10 / 25 / 40-point win-probability gaps (FREEZE_LOG known issue). Unchanged.
- **Drift question answered:** the recency-weighted ace values cannot move a
  posted number; the clock cancels out of the weighted average exactly, and a
  24-hour shift changed them by at most 6e-15.
- **Match Charting Project removed** (licensing). Nothing member-facing
  changes.
- **Sofascore handedness:** present for 41 of 46 board players; the five
  without it are WTA players ranked 202 and below.
- **Break Points Won without the Tennis Abstract blend** is logged per pick as
  `bp_no_ta`; today's rows all had no TA sample, so the first real comparisons
  land in the weekly evaluation.

## Rush-yards aside (not part of this phase)

The NFL rush-yards variant sweep finished during this work (2025 season, weeks
6+, 611 rows): no variant improves MAE beyond noise (25.63–26.25 against the
25.71 baseline); a volume half-life of 3 games cuts the step-up bias from −8.5
to −4.8 yards at no MAE cost, half-life 2 removes it (−2.0) but costs 0.3 MAE
overall. No change made; an operator ruling is needed before any knob moves.
