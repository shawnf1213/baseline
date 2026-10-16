# Phase 6 — Signal 6, pressure and momentum, in shadow

FREEZE_LOG entry 17. Shadow only: computed and logged with every tennis pick
as `signals.pressure`, applied nowhere. Apply switch `SIGNAL_PRESSURE_ENABLED`
(off). As for every signal so far, no code path applies a signal whatever the
switch says; that path is built with the first individual approval.

Phase 0 spec: tiebreak rates, comeback rate after losing the first set,
serving-to-stay-in and serving-for-a-set results, with minimum samples;
feeds expected sets.

## Sources and terms

| Source | Used for | Fetching |
|---|---|---|
| Set scores in the match history each projection already fetches (Sofascore) | bounce-back, closing, tiebreaks | none new |
| Our results corpus (`tennis_matches`, collected for Elo) | the population baseline | none new |
| Sofascore `/event/{id}/point-by-point` | serving to stay in a set, serving for a set | existing Sofascore exposure. One call per past match, through the throttled proxy client, cached permanently per event (a finished match never changes). Fetched ONLY by the paced prefetch job, never while a projection runs. |

## What it reads, per player

Over the last 52 weeks, at most 60 matches, completed matches only (a
retirement or a walkover has no full scoreline and is skipped):

- **Bounce-back:** after losing the first set, the share of second sets won.
- **Closing:** after winning the first set, the share of second sets won.
- **Tiebreaks:** tiebreaks won of tiebreaks played.
- **Serving to stay in a set:** hold rate on service games where the
  receiver has 5 or more games and leads (4-5, 5-6, 3-5 ...).
- **Serving for a set:** hold rate on service games where the server has 5
  or more games and leads (5-4, 6-5, 5-3 ...).
- **Overall hold rate**, from the same point-by-point matches. Tiebreak games
  are left out of every serve count.

The serve figures cover the player's last 20 results in the corpus.

## Centred on the population, not on the player

Within a match, momentum is strong: the first-set winner is more often the
better player on the day, so every player wins second sets far less often
after losing the first than their overall set rate. Comparing a player with
their own set rate would read everyone as folding and shorten every match.
Each rate is therefore compared with what the population does at the same
strength.

**Set-score baseline** (`pressure_baseline`, refreshed weekly): a weighted
linear fit of each rate on set-win rate across every player in the results
corpus with 40 or more sets in two years. First fit, 2026-10-16 03:39 UTC,
150,167 results, 3,806 players:

| Rate | Fit on set-win rate x | At x = 0.50 | At x = 0.65 |
|---|---|---|---|
| Bounce-back | −0.151 + 0.900 x | 0.30 | 0.43 |
| Closing | 0.549 + 0.332 x | 0.72 | 0.76 |
| Tiebreaks | 0.235 + 0.508 x | 0.49 | 0.56 |

**Point-by-point baseline** (`pressure_pbp_baseline`, refreshed after every
prefetch): the pooled ratio of stay-in and for-the-set hold rates to the
overall hold rate across every cached match. The expected stay-in hold for a
player is their own hold rate × the pooled stay-in ratio.

**Deviation** for each component, shrunk toward the baseline:

    deviation = (successes − expected × n) / (n + K)      K = 8

and logged as missing unless the player has at least 8 opportunities. A
missing component adjusts nothing.

## The signal

    trailing score = bounce-back + ½ tiebreaks + ½ serving to stay in
    leading score  = closing     + ½ tiebreaks + ½ serving for the set

    ΔP(third set) = ½ [ s × (opponent trailing − player leading)
                      + (1 − s) × (player trailing − opponent leading) ]

`s` is the player's chance of winning a set implied by the win probability
the posted projection used (s²(3 − 2s) = p). In words: the third set happens
when the first-set loser takes the second, so it becomes likelier when the
likely first-set loser bounces back well and the likely first-set winner
closes poorly.

- **Best of three only.** Best of five logs missing in this phase.
- **Capped** at ±0.15 sets, logged when it binds.
- **Feeds expected sets only;** the win probability is untouched.
- **Signal-only projection:** Fantasy Score, Player Total Games Won, Aces and
  Total Games are re-run through the shared re-projection at their own
  expected sets and at expected sets + ΔP, and the difference is added to the
  posted number, so ΔP = 0 reproduces it exactly. Capped ±8 %.
- **Inputs only** for Break Points Won (expected sets do not enter its
  mixture), Double Faults and Break Points Saved (no expected-sets path in
  the shadow re-projection).
- The weights (½, ½), K and the minimum sample are declared, not fitted; the
  weekly evaluation decides whether any of this earns a place.

## The prefetch job

- Daily at 06:45 and 12:15 ET, never inside 14:30-15:30; admin
  `POST /api/admin/pressure {"action": "prefetch"}` starts it on demand.
- Players: everyone the board pricer priced in the last 12 hours on either
  book, read from the pricer's saved store (the feeds carry names only).
- Per player, the last 20 corpus results; each event fetched once, one
  request at a time, about 3 seconds apart. A 404 or an empty payload is
  recorded as absent so it is never re-asked; a failed request is not
  recorded and is retried next run. Twelve refusals stop the run.
- One Sofascore-heavy job at a time: it refuses to start while an Elo or a
  venue job is running.
- Per-player totals are stored as `pressure_pbp:{id}` (8 days) and read at
  pick time; a player the prefetch has not covered gets the set-score
  components only.

## Every built signal at once (`signals.combined`)

Built 2026-10-16 for the operator's question "what would the board have
posted with these factors wired in". Declared composition rule, not an
operator ruling:

1. Win probability: posted + Σ (market, Elo, fatigue adjustments, each already
   capped at ±8) then capped at ±8 in total.
2. Expected sets: the market's set-betting sets for Fantasy Score and Games
   Won where available, else the projector's own sets at the combined win
   probability; plus the pressure delta (Fantasy Score, Games Won, Aces,
   Total Games).
3. Weather multipliers on aces, double faults and breaks (not when the roof
   rule logs uncertain).
4. The prop re-run at those inputs and at the posted inputs through the same
   path; the difference added to the posted number; capped ±8 %. No signal ⇒
   the posted projection exactly (verified on five rows with every signal
   forced missing).
5. `confidence_only`: Fantasy Score and Break Points Won have their
   probability base replaced and every other modifier held; the other props
   keep the posted confidence (no built signal adjusts confidence, the edge
   cap is off), with the Aces big-edge cap re-checked; Games Won not
   recomputed.

Logged per pick as `signals.combined` with `signals_in`, `signals_out` (and
why), the per-signal win-probability points, the combined win probability,
expected sets, multipliers, projection, P(over), lean and confidence. The
research scan `counterfactual_board.py` feeds these through the bot's own
`_rank_board`, `_promote_star` and `_select_slip` beside the posted numbers.

## Verification

**Local, off / on.** Three board rows with the shadow layer off, off again
as a control, then on, every key diffed except `signals` and
`match_context`. Posted projection, lean and confidence identical; the only
other differences are the time-based recency weights, which also differ
between the two off runs. The production baseline is not reachable locally,
so a stand-in baseline exercised the re-projection path end to end.

**Live (2026-10-16, after the first prefetch: 76 board players, 1,464
point-by-point reads in 78 minutes, 4 absent; pooled baseline hold 70.5 %,
serving to stay in 0.94 × hold, serving for the set 1.06 × hold over 32,450
service games).** Three matches through the live calculate:

| Match | Prop, line | Posted | Pressure inputs (player / opponent) | ΔP(third set) | Signal-only |
|---|---|---|---|---|---|
| Jodar v Ruud | Total Games 22.5 | 23.0 OVER 60, 2.30 sets | Jodar: bounce 10/22, close 28/38, TB 10/22, stay-in 17/19, for-set 18/20 (20 matches); Ruud: 6/20, 27/31, 12/26, 18/21, 15/19 | −0.012 (Ruud closes well; Jodar's serve under pressure is strong) | 22.9 OVER |
| Sakkari v Chwalinska | Fantasy Score 15.0 | 11.5 UNDER 59, 2.50 sets | Sakkari: 6/21, 20/28, 4/11, stay-in 7/10, for-set 17/23; Chwalinska: 5/15, 32/44, 7/11, 5/10, 12/21 | −0.009 | 11.5 UNDER, P(over) 0.413 → 0.413 |
| Zverev v Davidovich Fokina | Aces 11.5 | 8.4 UNDER 72, 2.30 sets | Zverev: 3/7, 35/53, TB 32/44; Davidovich Fokina: 9/19, 27/35, 19/29 (set scores only, before the prefetch) | +0.045 | 8.6 UNDER |

Posted numbers unchanged on every row; blocks 8.7–10.7 KB with the new
signal and the combined entry, under the 12 KB summary mark.

## Limits

- Bounce-back and closing rest on a player's first-set losses and wins: a
  regular tour player has about 20 to 35 of each a year, so the shrinkage is
  doing real work.
- Point-by-point covers board players only; a projection for anyone else
  uses the set-score components alone. ITF matches often have no
  point-by-point data and are recorded as absent.
- Best of five is not modelled.
- The signal moves expected sets, not who wins.
