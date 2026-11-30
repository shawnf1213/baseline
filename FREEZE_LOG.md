# Model Freeze Log

Records changes shipped to the projection / confidence stack while a change
freeze was in effect, so post-freeze calibration can evaluate each one's effect
separately rather than against a moving baseline.

This file was created on 2026-07-15. No such log existed before — the freeze had
been a conversational constraint only, so entries prior to this date are not
recorded here.

---

## Freeze window: opened ~2026-07-13, still open

**Standing constraint:** do not change prop calculation formulas, qualification
thresholds, prop ceilings, court CPI values, archetype logic, or the recent-form
recalibration.

### Entry 1 — Surface-affinity differential (2026-07-15)

**The one model change shipped during the freeze window.**

Scope: the **win probability and expected sets layer**, which the standing freeze
does not cover. No prop formula, prop ceiling, CPI value or qualification
threshold was touched by this change.

**What it does.** The model compared players' raw surface stats and their overall
level, but never asked which player the surface *relatively* favours. Affinity
measures each player against **their own** all-surface baseline (win rate,
service games won, return games won deltas, weighted 50/25/25, damped by surface
sample size), so absolute level cancels out. The differential
(`player affinity − opponent affinity`) narrows the win-probability gap when the
**underdog** holds a meaningful positive affinity edge, capped at 15pp of gap,
never letting the favourite stop being the favourite. Expected sets rise from the
narrowed gap through the existing `_expected_sets_from_gap` path.

An affinity edge for the *favourite* is deliberately ignored — widening the gap on
this signal would compound the level estimate rather than correct it.

**Justification / motivating case:** Urgesi vs Jones (Rome, clay). Jones is the
better player overall but clay is her worst surface; Urgesi is lower-level but
clay is her best. The pre-change model read this as a comfortable Jones win and
projected Urgesi's games won near 5, leaning UNDER 8.5. The affinity differential
is what that read was missing.

**Knock-on (same entry):** a confidence penalty of 8–12 points on **UNDER** leans
for the **underdog's** Player Total Games Won when the affinity gap favours them
— competitive-loss scorelines (4-6 6-7) are exactly what beats those lines. OVERs
untouched.

**Deliberately NOT shipped:** home-country advantage. Real but small, and
unmeasured here; it is display-only (a HOME flag) so it can be evaluated against
the results ledger later rather than guessed at now.

**Calibration note:** this change alters win probability and expected sets for
every prop, so it moves projections board-wide. It shipped alongside the
2026-07-14 data-integrity fixes (cache-poisoning guard, deterministic event
selection, stat-rich count standardisation), which independently moved
projections. Post-freeze calibration should treat **2026-07-15 as a baseline
break** and not pool results across it. See also `picks.pre_guard`, which marks
picks scored before the cache guard shipped.

### Entry 1a — Correction to the affinity MEASUREMENT (2026-07-15)

Not a new model change: same feature, same freeze window. Entry 1's mechanism is
unchanged; what it measures was wrong.

**The bug.** Affinity compared a surface against `overall_*` — but "overall"
INCLUDES the surface being measured, so every player was partly compared against
themselves. The dilution is worst exactly where the signal matters most: a player
whose matches are mostly clay has a nearly-all-clay "overall", so their true clay
affinity all but vanishes. Every affinity was pulled toward zero, and the
differential under-fired.

**The fix (held-out baseline).** Surface S is now measured against the player's
OTHER surfaces only — clay vs hard+grass, hard vs clay+grass. The measured surface
never appears in its own reference. The pooled reference is rate-weighted SUM/SUM
over the held-out matches, so it is automatically weighted by each surface's
match count (40 hard + 6 grass produces a hard-dominated reference).

**Minimum sample guard.** Affinity requires >= 5 stat-rich matches on the surface
AND >= 8 stat-rich across the others. Below either, affinity is null, logged as
insufficient, and the differential does not fire — no adjustment from
unmeasurable affinity. Both sides of a difference need support; a baseline built
from 2 matches is not a baseline.

**Surface ranking.** Each player now carries an explicit best->worst affinity
ranking across hard/clay/grass, stored in the player data, exposed in the API and
printed in the SURFACE_AFFINITY log. One blended number hid the shape.

**Temporary instrumentation (remove after 2026-07-22).** SURFACE_AFFINITY logs the
held-out and diluted values side by side, so live data shows how often the
correction changes the picture and whether the 3.0 trigger threshold still holds
once affinities are measured honestly rather than shrunk toward zero.

**Dual-window affinity: NOT BUILDABLE (investigated 2026-07-15, not shipped).**
The plan was to blend a 52-week affinity with a career one (40/60) and flag
divergence. Both premises failed against the data:

* There is only ONE window. The `valid[:50]` stats fetch means only the ~50 most
  recent matches ever get statistics — for Jones that is 414 matches -> 50
  stat-rich spanning exactly 12.0 months. The "52-week window" and the "career
  log" are the same rows, so a blend would average a number against itself and
  the divergence flag could never fire.
* Tennis Abstract cannot supply the career side. `ta_stats.surface_stats` carries
  ace_pct / df_pct / first_in_pct / first_won_pct / second_won_pct / bp_saved_pct
  / bp_conv_pct — but NO win rate, NO service games won, NO return games won,
  i.e. none of the three affinity inputs (win rate alone is 50% of the score).
  It is also null on all surfaces for Urgesi, one of the two players in the
  motivating case, and its counts (Jones: 22/16/17 = 55) are no deeper than
  Sofascore's.

Consequence: the shipped affinity IS a 52-week figure and should be read as
recent form, not career identity. Jones's +12.93 clay affinity is measured over
one year; whether it is her career identity is NOT answerable from current data.

Raising the valid[:50] cap would create a real career window but multiplies proxy
volume on every cold fetch across every player — a deliberate infrastructure
decision (cost + rate limits; see the 2026-07-14 Decodo exhaustion and Discord
Cloudflare ban), explicitly NOT taken as a fallback inside this task.

**~~Known defect~~ — FIXED 2026-07-15 (commit 96957a5).** The differential's
affinity and the per-surface ranking disagreed (Urgesi clay: ranking -2.10,
differential -15.09) because the ranking computed both sides of every delta from
raw match records while the differential re-derived affinity from `p1_s`, whose
surface stats have been through quality-weighting — a quality-weighted surface
figure measured against a raw held-out reference.

The ranking is now the SINGLE SOURCE: main.py precomputes the measured surface's
affinity from it and `surface_affinity()` returns that value directly. Quality
weighting is excluded from affinity by design — it adjusts for OPPONENT strength,
which is exactly what affinity must not absorb, since a surface preference is a
property of the player, not of who they happened to face.

Verified live: Urgesi clay reads -2.10 in both the ranking and the differential,
Jones +12.93 in both; unit profiles unchanged (+12.00 / -13.00 / 0.00, both
sample guards fire); the asymmetric favourite-ignore rule is intact (underdog
edge narrows the gap 26.7 -> 11.7, hitting the 15pp cap; favourite edge moves it
by +0.0). Case 1 reproduces identically across two consecutive runs.

---

## Verification status (as of 2026-07-15)

The model is **NOT yet certified frozen**. A four-case end-to-end verification was
specified; only Case 1 has been run.

* **Case 1 — Urgesi vs Jones, clay, PTGW — PASSES.** Stat-rich 26/25 (both clear
  the 5/8 guards); affinity Urgesi -2.10 / Jones +12.93 from the single source;
  gap -15.03 points at the FAVOURITE so the differential correctly does not fire;
  win prob 16.9/83.1; expected sets 2.1; projection 7.9 vs line 8.5; UNDER at
  confidence 65 — below the 80 PTGW bar, so it does not qualify. Identical across
  two consecutive runs.
* **Cases 2, 3, 4 — NOT RUN.** ATP aces chain, WTA break-points chain, and the
  thin-data guard case. Most of their components (65/35 opponent ace blend, CPR
  modifier, handedness, returner-creation multiplier, 60/40 conversion blend, C8
  cap, momentum bonus) are not exposed in the API response, so verifying them
  needs log inspection or added instrumentation — not response diffs.
* **Also not run:** the modifier-budget (<=15% from base) check and the
  no-raw-count audit.
* **Already verified, do not redo:** deterministic newest-50 event selection,
  cached-event-stat merge on fetch failure, and run-to-run reproducibility — all
  passed the three-run test (Chiesa 30/26, Sakkari 33/23, Penickova 26/29,
  identical across three runs).

**Do not mark this baseline verified until Cases 2-4 pass.** The post-guard
calibration sample measures against whatever is certified here, so certifying an
unverified baseline would silently corrupt every calibration number downstream.

### Affinity measurability limit (found 2026-07-15, Case 4)

The held-out method needs BOTH >=5 stat-rich on the measured surface AND >=8
across the OTHER surfaces. But the stat-rich window is only the newest ~50
matches (valid[:50]), and mid-swing that window is dominated by ONE surface — so
the held-out reference starves and affinity returns None.

Observed: Sonego vs Collignon on clay — affinity None for BOTH players, guards
firing correctly, differential unable to fire. Urgesi (26 clay + 11 hard) and
Jones (25 clay + 21 hard + 4 grass) clear it; players whose last 50 matches are
almost all clay do not.

This is the guard working as designed (no adjustment from unmeasurable affinity),
not a bug — but it means the affinity differential is expected to be INACTIVE for
a meaningful share of a single-surface-swing board. Its real coverage is an open
question; the SURFACE_AFFINITY log line reports None vs measured per projection,
so a week of boards will quantify it.

Interacts with the valid[:50] cap: raising it would widen the held-out reference
as well as create a career window. Still an infrastructure decision, still not
taken here.

#### Known remedy for the affinity seasonal blind spot (designed, NOT built)

Parked deliberately as a post-certification follow-up so the week of
None-vs-measured coverage logging lands on a prepared decision rather than an
open question.

**The blind spot.** The held-out reference dies exactly when the signal is most
bettable: during a surface swing the newest-50 stat-rich window is nearly all one
surface, so the "other surfaces" side of every delta starves and affinity returns
None for a large share of the board (observed: Sonego vs Collignon, both None).
Clay season is precisely when surface-form edges matter most and precisely when
the current method goes dark.

**The remedy: let the REFERENCE reach further back than the projection window.**
The two do not need the same depth. The projection needs stat-rich serve/return
detail and is rightly limited to the newest-50 fetch. The reference only needs to
answer "how does this player do on their other surfaces" — and WIN RATE alone
answers that from the raw match log, which carries `won` and `surface` on every
match going back years (Jones: 414 matches vs 50 stat-rich). A win-rate-only
held-out reference drawn from the full log keeps the reference alive when the
recent window is single-surface.

**Design notes for whoever builds it:**
* Reference and measured side must stay commensurable — a win-rate-only reference
  can only be differenced against a win-rate measured value, so this likely means
  affinity degrades to its win-rate component (weight 0.50) when the serve/return
  components have no reference, rather than mixing a deep win-rate reference with
  a shallow serve/return one. Do NOT average across incommensurable bases (that
  was the Entry 1a bug in another costume).
* Flag which basis produced each affinity (full-fidelity vs win-rate-only) so the
  differential can weight or gate on it, and so the calibration can separate them.
* The deep reference is NOT quality-weighted and NOT stat-rich-gated; its own
  sample guard should be on raw match count, not stat-rich count.
* This does not need the valid[:50] cap raised — that is the point of it.

---

## DECIDED (2026-07-15): raise the stats-fetch window 50 -> 150, AFTER certification

Taken deliberately as an infrastructure decision, not as a side effect of a
modelling task — it was correctly refused twice as a fallback (once inside the
affinity work, once inside the dual-window investigation).

**Rationale.** 150 stat-rich matches is ~3 years of texture: a real career
reference for the affinity remedy, honest variance estimates, and blend layers
that finally average over genuinely different windows instead of the same 50
matches wearing different labels.

**Sequencing: PHASE 1 certification first, PHASE 2 cap second.** Certify the
current model, change the cap, re-verify, and only then does the freeze clock
start for real — one model, one window, one uninterrupted ledger.

**Guardrails agreed:**
1. Backfill through the EVENT-LEVEL cache — completed-match stats are immutable,
   so fetch only the ~100 additional events per player and never refetch what is
   cached. NOTE: this is only safe because of the 2026-07-14 fix that stopped
   caching failures as `{}` — without it, extending the window would re-poison.
2. Warm gradually — board players first on their next natural fetch, no mass
   overnight backfill. Log daily proxy call volume before/after so the Decodo
   cost is measured, not guessed.
3. Deterministic newest-N selection and every guard stay unchanged. The window
   widens; the rules governing it do not.
4. Rerun all four certification cases after the change. Record the date: a
   SECOND baseline break the calibration ledger must not pool across, same as
   2026-07-15.
5. The affinity career reference + dual-window blend become buildable on the
   wider window — build them LAST, per the recorded remedy, degrading to
   win-rate basis with the flag rather than diluting deep against shallow.

**⚠️ CORRECTION — guardrail 2 assumes a throttle that DOES NOT EXIST.**
`_search_throttle()` (min-gap under a lock) is wired ONLY into the search path.
The stats path (`_fetch_stats_parallel`) has NO throttle: up to 10 concurrent
calls through a ThreadPoolExecutor with no inter-request spacing; the only
`sleep(0.5)` is a per-event retry backoff. At 150 that is 150 unpaced calls per
cold player — the exact burst shape behind this week's Decodo exhaustion and the
Discord Cloudflare 1015 ban. **A stats-path throttle must be BUILT as part of
Phase 2, before the cap is raised.** Do not treat it as existing.

**Accepted cost:** every player's stats shift again when their window triples, so
projections/affinities/confidences all move once more and the clean post-guard
sample restarts. Accepted knowingly: better to break the baseline once more this
week than to accumulate three weeks of sample and discard it in August. Note this
interacts with CALIBRATION_MIN_SAMPLE=40 — the weekly table stays suppressed until
40 post-change picks accumulate, roughly two weeks from the cap change, not from
2026-07-15.

### Entry 2 — games_per_set: per-tour empirical fit (2026-07-15)

**A PROJECTION-FORMULA change, shipped during the freeze.** Entry 1 was scoped to
the win-prob/expected-sets layer, which the freeze does not cover. This one DOES
touch a prop formula, deliberately, because the formula was measurably wrong.

**The bug.** `games_per_set` was:
    >75 : 9.5 + (ch-75)/15 | >=65 : 8.5 + (ch-65)/10 | else max(7.5, 7.5+(ch-50)/15)
calibrated for ATP hold levels and applied to BOTH tours. ATP sits at a mean
combined hold of 79.9% where it was roughly right (+/-0.3). WTA sits at 64.5% —
where it was wrong by -0.5 to -2.3 games/set across its ENTIRE operating range.
Its low end claimed a 50%-hold set averages 7.5 games; a set is FIRST TO 6, so
6-1 is already 7.

**How it surfaced.** The 7/16 board posted four PTGW UNDERs. Book had both live
matches at a 20.5 total priced -120/-120 BOTH ways; we projected 18.9 and 18.0.
PTGW splits that combined total between the players, so every games-won projection
inherited the shortfall (Feistel 7.9 vs a book-implied 8.5). The UNDERs were still
correct — PrizePicks was hanging 10.5/11.5 against a book-implied 8.5 — but we
were right for the wrong reason, and the same bias flips us onto the WRONG side on
a tight line while showing 80% confidence.

**The fit.** 1,233 completed matches (ATP 603 / WTA 630), deduped by event. Each
match supplies both variables from itself: combined_hold from its own
service/return games, games_per_set from its own total games / sets.
    ATP: games_per_set = 5.8218 + 0.05061 * combined_hold   (R^2 0.157)
    WTA: games_per_set = 7.2399 + 0.03294 * combined_hold   (R^2 0.093)
Clamped to the observed support [8.3, 11.0]. Both live matches now land within ~1
game of the book (was -1.6 / -2.5).

**The finding that outlives the fix: R^2 is 0.09-0.16.** Combined hold explains
only ~10-15% of games-per-set variance; residual sd ~1.2 games/set => ~+/-2.8
games on a 2.3-set total. TOTAL GAMES IS INTRINSICALLY NEAR-COIN-FLIP — which is
precisely why books price it -120/-120 both ways. The 85 confidence bar on that
prop is claiming a precision the statistic cannot support, and should be revisited
against this number rather than against intuition.

**Known approximation.** x in the fit is the IN-MATCH combined hold; the model
feeds a SEASON-AVERAGE hold, which is less dispersed. Feeding a less-variable x
into a curve fitted on a more-variable one under-disperses the output slightly.
Accepted versus a curve that was simply wrong, but it is not free.

**BASELINE BREAK.** This moves EVERY Total Games and Player Total Games Won
projection up ~1-2 games. Calibration must not pool across 2026-07-15. Some
existing UNDERs weaken or flip; that is the fix working.

#### Entry 2a — Total Games confidence ceiling + calibration re-baseline (2026-07-15)

Follows directly from entry 2's R^2, and is the honest consequence of it.

**The finding forced this.** PROP_EVR_SCALE gave Total Games **1.9 — the HIGHEST
amplification of any prop**. So the prop the model explains LEAST (R^2 0.09-0.16)
was receiving the MOST generous confidence grading. Exactly backwards.

**Ceiling.** Total Games now caps at 80, same as PTGW — both are derived,
compounded stats. Residual sd ~1.2 games/set means ~+/-2.8 games on a 2.3-set
total; a 90+ confidence on a statistic we explain 15% of is a claim the data
cannot support. Books price this prop -120/-120 on BOTH sides and PrizePicks leans
on it precisely because it is intrinsically near-coin-flip.

**Bar 85 -> 80.** Forced: an 85 bar above an 80 ceiling makes the prop
unqualifiable — the degenerate ceiling==bar trap already found on PTGW. 80/80
means Total Games qualifies only when it maxes out its ceiling. Acceptable
strictness for a prop the model demonstrably predicts poorly, and consistent with
how PTGW is already treated.

**Calibration re-baseline: CALIBRATION_BASELINE_UTC = 2026-07-16T00:00:00.**
Two model breaks landed on 2026-07-15 — the data-integrity fixes (cache-poisoning
guard, deterministic event selection, stat-rich standardisation) and the
games_per_set per-tour fit plus this ceiling. A hit rate pooled across that
boundary averages two different models together, which is worse than no number.
The weekly log now counts only picks GENERATED on/after the baseline; pre_guard
remains as the historical marker of the first break. Tonight's 8:20 PM ET run is
00:20 UTC on 7/16 — the first run on the new model, and the first to count.

The clean sample therefore restarts from tonight, and the weekly table stays
suppressed until 40 post-baseline picks accumulate (~2 days at current volume).

#### Entry 2b — expected_sets exceeded its format's mathematical ceiling (2026-07-15)

Found from a user-reported 24.1 total-games projection. Not a tuning problem — the
values were outside what the format can physically produce.

**The maths.** BO3: exp_sets = 2 + P(3 sets), and P(3 sets) = 2q(1-q), which MAXES
at 0.5 when q (per-set win prob) = 0.5. So exp_sets <= 2.5, ALWAYS. BO5 at q=0.5:
P(3-0)=0.250 -> 3 sets, P(3-1)=0.375 -> 4, P(3-2)=0.375 -> 5, giving E[sets] =
4.125. So exp_sets <= 4.125, ALWAYS.

**The bug.** Even-matchup values were BO3 2.6 and BO5 4.4 — both ABOVE their
ceiling. 2.6 implies P(3 sets) = 60%; the maximum between two coin-flip players is
50%, and the measured rate across 409 WTA matches is 32.8%. The model was claiming
more sets than the format can produce.

**Fix.** BO3 even 2.6 -> 2.5, slight 2.5 -> 2.45. BO5 even 4.4 -> 4.1, slight
4.1 -> 4.0. Verified every bucket now sits inside its ceiling.

**Verification.** Even WTA at ch=61: was 9.25 x 2.60 = 24.05. Now 9.25 x 2.50 =
23.12. Measured E[TMG | even] from 409 matches = 0.5*18.00 + 0.5*28.25 = 23.13.

**This error PREDATES entry 2.** Raising games_per_set to its correct level simply
made it visible — at the old gps of 8.23 the same match produced 21.4, which
looked unremarkable. Two compensating errors were cancelling: a gps that was too
LOW and an exp_sets that was too HIGH. Fixing one exposed the other, which is the
normal way compensating errors surface, and a reminder that a projection landing
near the book is not evidence that its components are right.

**Also confirmed sound:** proj = E[gps] x E[sets] is valid here — mean(gps) x
mean(sets) = 21.27 vs actual mean TMG 21.36 across 409 matches (error -0.09), so
the independence assumption behind the multiplication holds well enough.

---

## Entry 3 — PTGW projection chain rebuild (scoped exception, 2026-07-16)

**Scope of the exception.** PTGW projection chain rebuild — a STRUCTURAL math
error (a bimodal distribution treated as a point estimate). This is the only prop
touched. Aces / Double Faults / Break Points Won / Total Games are UNCHANGED —
proven below, not asserted.

**What was wrong (audit).** Every PTGW pick on 7/16 lost (Feistel U11.5→12,
Basilashvili U11.5→15, Pellegrino U10.5→16, Faria U10.5→13). Not variance — the
market falsified the outputs. Feistel was +162 (P(win)≈36% de-vigged), and any
BO3 winner scores ≥12 games (two sets × 6), so P(over 11.5) ≥ 36% before counting
3-set losses. An 80% UNDER confidence was mathematically impossible.
The chain projected a single MEAN (`project_player_games_won`) and graded it with
EVR = |projection − line| / σ. PTGW is BIMODAL: a straight-set loss lands ~6-9
games, ANY other outcome ~12-17. The mean sits in a valley the distribution rarely
occupies, and σ is a unimodal spread — so EVR is the wrong instrument, and a "fat
edge on the mean" was a disguised moneyline bet on the straight-set-loss mode.
The two same-day boards (Feistel 9.6 vs 6.7; Sasnovich 8.3 vs 7.0) were the deploy
cache-wipe: PTGW consumes `games_combined`/`expected_sets`/`win_prob` from the
Total Games chain, and the 20:39 exp_sets deploy both changed the multiplier
mid-slate AND wiped the in-process stat-rich cache, shifting those inputs.

**The rebuild.**
- SCENARIO-MIXTURE MODEL (`ptgw_scenario_mixture` in props.py): four scenarios —
  S1 win-straights · S2 win-decider · S3 lose-decider · S4 lose-straights.
  P(over) = Σ P(scenario)·P(games > line | scenario). Confidence = 100·P(chosen
  side). "80% confidence" now literally means the side hits 80% of the time.
- EMPIRICAL FIT: constants fit from 2,028 real Sofascore matches (ATP n=995 BO3,
  WTA n=941 BO3) — Sackmann (the spec's stated source) is DEAD (repos 404 / loader
  disabled), so the substitute is the same per-match source the games_per_set fit
  used; Shawn approved it. Method recorded in scratchpad/fit_ptgw_scenarios.py.
  BO5 uses a spec-sanctioned sane fallback table (winner min 18, not 12); the GS
  BO5 sample (ATP n=92, WTA n=0) is too thin to fit.
- HARD WINNER FLOOR: a BO3 winner always wins ≥12 games (18 in BO5), so
  P(over | win-scenario)=1.0 below that line — enforcing the identity the audit
  rests on: P(over) ≥ P(win), always.
- STRUCTURAL GUARDS (model-independent): BO3 line ≥11.5 → UNDER conf ≤ 100·P(lose)
  (BO5 ≥17.5); ANY PTGW UNDER blocked when model win prob >40%; max 2 PTGW/board +
  correlated-direction flag; implied match claim required on every PTGW pick.
- EVR skipped for PTGW in confidence.py; _edge_cap, the +8 dominant bonus, and the
  affinity underdog penalty skipped for PTGW in main.py — each is the same
  bimodal-mean-vs-line comparison.
- VERIFICATION GATE: PTGW_ENABLED (default FALSE). While false, PTGW is excluded
  from the ranked board / 3x / POTD, /prop returns "under rebuild", and the new
  chain runs in SHADOW (POD_PTGW_SHADOW logs its projection). Stays false until
  Shawn reviews live shadow output and flips it.

**Freeze compliance (scope check).** Non-PTGW paths are behaviour-identical:
- props.py: edits confined to `import math`, the new mixture function, and inside
  `project_player_games_won`. project_aces / _double_faults / _break_points /
  _total_games: untouched.
- confidence.py: the ONLY change adds `prop_type != "Player Total Games Won"` to
  the EVR guard — for every non-PTGW prop that condition is True, so the block runs
  byte-identically and every other prop gets the same EVR ceiling as before.
- main.py: every shared-path edit (dominant bonus, underdog penalty, _edge_cap) is
  gated by `not _ptgw_prob_base`, which is always True for non-PTGW props →
  identical behaviour. The PTGW probability base and new response keys execute /
  appear only for PTGW.
No non-PTGW number can move.

**Verification (2026-07-16, PTGW_ENABLED still FALSE).** The four 7/16 losers,
re-run through the new chain from their logged Pick records:
  Feistel U11.5  old 80 (POSTED) L → new P(over) 0.182, conf 62 — no post
  Faria   U10.5  old 77 L         → new P(over) 0.472, conf 53 — no post
  Basil.  U11.5  old 75 L         → new P(over) 0.365, conf 63 — no post
  Pelleg. U10.5  old 79 L         → new P(over) 0.447, conf 55 — no post
All four fall to 53-63, below even the 75 blowout-under exception bar they
originally qualified under. NULL CHECK PASSES: no loser survives at the 80 bar,
and none reaches 75. No lean flipped (all were genuine underdogs) — the model
still tilts under but refuses high conviction on a bimodal coin-flip. Basilashvili
remains a directional miss (new p_under 0.635 vs an actual over) but is harmless
below the bar. The empirical fit and this backtest are reproducible in
analysis/fit_ptgw_scenarios.py (data analysis/ptgw_rows.json) and
analysis/ptgw_backtest.py. PTGW_ENABLED stays FALSE until Shawn reviews live
shadow output and flips it.

---

## Entry 4 — Board qualification policy v2 (2026-07-16)

Board qualification policy v2 — uniform 65 board floor, uniform 80 POTD threshold,
DF permanently excluded from POTD, no-POTD fallback message added. SELECTION policy
change; projection math untouched.

**What changed (selection only).**
- Board + 3x eligibility: any prop qualifies at confidence >= 65. Replaces every
  v1 per-prop bar (standard 70/75, Total Games 80, PTGW 80, blowout-UNDER 75).
- 3x slip legs must be >= 70 (one notch above the board floor).
- Pick of the Day: uniform 80 across all prop types. Double Faults is the ONLY
  prop permanently blocked from the ⭐ slot (it now populates the board + 3x
  normally — v1 excluded it from the board entirely). The old TG-90%-favourite
  star bar and the PTGW-UNDER star gate are retired: one exclusion, one entry (DF).
- No-POTD fallback: when nothing star-eligible clears 80, the ranked board still
  posts with "No Pick of the Day today — no play met the 80% bar. Board below." in
  place of the ⭐ embed. Logged as POD_NO_POTD (date + highest star-eligible conf).
- Display: a "— Volume plays (65–79%) —" divider separates the conviction tier
  (>=80) from the volume tier in the ranked board embed.
- Records: picks carry board_policy_version (existing rows backfilled v1, new v2);
  POD_V2_DIFF logs picks that qualify under v2 but were excluded under v1 for one
  week (until 2026-07-23).

**What did NOT change (verified).** All confidence computation — EVR grading,
variance caps, data-level ceilings, bonus/penalty caps, floor 25 / cap 95, cap
reasons — is byte-for-byte untouched; no file under src/calculations was modified.
Knife-edge checks, the PTGW structural guards, depth ceilings, PTGW_ENABLED (still
false), and the ranking rule (confidence DESC, edge tiebreak) all stand.

**Verification.** A representative slate run through v1 and v2 side by side:
picks ADDED by v2 (a 68 Ace, a 72 BP, a 90 DF), NONE removed, and zero confidence
values changed (confidence is an input to selection, never mutated). Star pick
moved from the 91%-fav Total Games (v1's only TG-eligible) to the highest-
confidence non-DF play (v2). The no-POTD path yielded has_star=False with the
board intact and the highest star-eligible confidence logged (DF correctly
ignored). Harness: scratchpad verify_v2_policy.py.

---

## Entry 5 — Demon prop evaluation (2026-07-16)

Demon evaluation enabled under elevated bars (85 conf / 0.9 edge), over-only,
star-blocked. SELECTION policy; projection math untouched.

**What changed (selection only).**
- Board scan no longer discards odds_type=demon; demons run through the normal
  projection chain for their prop type. Goblins remain excluded entirely. odds_type
  flows through the pipeline into Pick records (new column, default "standard");
  the results tracker / recaps / hit rates segment standard vs demon
  (record_summary.by_odds_type).
- Demon qualification (config): DEMON_MIN_CONF=85 AND DEMON_MIN_EDGE=0.9 (absolute
  edge in the prop's units). Demons are OVER-only by platform rule — a demon whose
  model edge points UNDER is discarded and logged POD_DEMON_REJECT | demon_under_
  no_play. Every below-bar demon is logged (line/proj/conf/edge) as a rejection log
  to review what the bars filter. The backend's 85+ data ceiling (both players 15+
  stat-rich) is NOT weakened — a demon at 85 implicitly rests on deep data.
- Demons are board/3x eligible when they clear their bars, but NEVER star-eligible:
  the boosted-payout structure is not part of the standard public POTD record.
- Display: a "😈 DEMON" tag on the ranked line and 3x leg, with the boosted line
  shown against its standard-line context, so a demon can never be mistaken for a
  standard prop.

**What did NOT change.** No projection, confidence, or guard math. The demon line
is graded by the same chain as any other line; demons simply face a higher bar and
an over-only rule at the SELECTION layer.

**Verification.** Unit tests: a demon OVER at conf 86 / edge 1.0 qualifies; conf 84
rejects (below 85); edge 0.5 rejects (below 0.9); an UNDER-leaning demon is
discarded as demon_under_no_play; a demon is never star-eligible; standard props
still clear the 65 floor. Because demons are graded by EVR on the boosted (higher)
line, clearing BOTH the 0.9 edge and 85 confidence requires the projection to beat
the boosted line by a real margin — most demons reject, as intended.

---

## Entry 6 — Fantasy Score prop (scenario mixture, 2026-07-16)

Fantasy Score added as a scenario-mixture prop built on the PTGW machinery. New
prop; no existing projection math changed.

**Scoring.** FS = 10 + (games_won − games_lost) + 3·(sets_won − sets_lost)
+ 0.5·(aces − double_faults). Tiebreaks count as 1 game.

**Structure (mandatory mixture).** FS is more bimodal than PTGW (a straight-set win
~20+, a straight-set loss can be negative), so a point estimate would repeat the
PTGW error. Four scenarios S1/S2/S3/S4:
- Sets won/lost EXACT per scenario. Set margins BO3 +2/+1/−1/−2 (BO5 +3/+1.5/−1.5/−3).
- Games won reuse the per-tour/format Sofascore fit (_PTGW_SCEN_FIT); games LOST
  need no separate fit — by match symmetry the player's games-lost in scenario S
  equals the OPPONENT's games-won in the mirror scenario (S1↔S4, S2↔S3), so no
  re-fetch was needed. (The spec's "fit games-lost like games-won" is satisfied by
  this exact identity rather than a redundant second fit.)
- Aces/DF per scenario scale the match ace/DF projection by that scenario's set
  count over the match's expected sets. Independence of games/aces/DF assumed
  (noted in code) — acceptable, the between-scenario spread dominates.
- FS_var per scenario = games-margin var + 0.25·(ace+DF var); ace/DF var ≈ mean.
- P(over) = Σ P(scenario)·P(FS>line|scenario). Confidence maps from P(over) like
  PTGW. FS excluded from EVR and the Aces/DF variance cap; its own ceiling
  FS_CONF_CEILING = 80.

**Gate.** FS_ENABLED default FALSE. Shadow mode: FS is computed on every board and
logged (POD_FS_SHADOW / FS_PROB_BASE) but excluded from the posted board / 3x /
POTD until Shawn reviews a week of shadow vs actuals. FS demons are structurally
impossible (ceiling 80 < DEMON_MIN_CONF 85) and logged if one would qualify.
Display shows the implied match lean, same transparency rule as PTGW.

**Verification (live 7/16 dog spots, analysis/fs_sanity.py).** The FS distribution
is bimodal in every spot — S1 (win-straights) FS ≈ 20-21 vs S4 (lose-straights)
≈ −1 to −2, a ~22-point spread. The moneyline bound HOLDS everywhere: at a low
line (every win clears FS) P(over) ≥ P(win) — Feistel 0.119 ≥ 0.072, Faria
0.394 ≥ 0.279, Pellegrino 0.371 ≥ 0.256, Basilashvili 0.332 ≥ 0.224. Note (not a
bug): the model's own win probs on these clay dogs are low (Feistel 7%), the same
input-quality signal flagged in the PTGW work — the mixture is correct given its
inputs. The resolved-match FS backtest (actual FS vs shadow projection) is PENDING
shadow accumulation — no FS shadow rows exist yet since this just deployed.

---

## Entry 7 — 7/16 recap scope correction (2026-07-16, data-only)

One-time data correction; no selection logic changed. Scaffolding = the
excluded_from_record column + /api/results/exclude endpoint (commit above).

**What was found.** The 7/16 slate had multiple board generations, but 18h dedup
meant the tracker held only ONE record per games-won bet — carrying the EARLIER
generation's projection. The 15 candidate rows: 4 belonged to the 7/15 slate
(left untouched, per Shawn), and 11 were the 7/16 slate. Of those 11, the four
games-won ranks (Feistel/Sasnovich/Pellegrino/Basilashvili) existed only as the
earlier 4-pick board (ids 174/175/176/177, proj 6.7/7.0/8.3/9.0); the canonical
projections (9.6/8.3/8.9/9.1) were never logged distinctly.

**Correction (Shawn's decision: exclude earlier + create canonical).**
- Flagged ids 174/175/176/177 excluded_from_record=1 — RETAINED in the DB with
  their earlier projections for the reproducibility audit, invisible to record/recaps.
- Created 4 canonical records ids 189/190/191/192 (proj 9.6/8.3/9.1/8.9,
  conf 80/77/75/75). The bot's normal auto-resolver graded them: Feistel L,
  Sasnovich W, Basilashvili L, Pellegrino L — matching the verified finals
  (Sasnovich W cross-checks the excluded id 175, also W).
- The other 7 canonical (ids 180/181/182/185/186/187/188) stand as the canonical 11.

**Overall correction size: ZERO.** Before 39W-38L-3P (50.6%) → after 39W-38L-3P
(50.6%). The 4 excluded and 4 created records graded identically (1W+3L each), so
swapping them left the public record unchanged; only the displayed projections and
the audit trail were corrected.

**Unresolved (reported, NOT guessed).** 5 of the 11 could not auto-resolve —
"completed match not found": Riera Total Games O19.5 (180), Kovinić Games Won O8.5
(181), Udvardy Total Games O21.5 (182), Riera BP O5.5 (186), Trevisan BP O4.5
(187) — all OVER plays. Awaiting manual finals from Shawn before the recap posts.
Resolved so far: 2W-4L (Shubladze W, Sasnovich W; Faria/Feistel/Basilashvili/
Pellegrino L). No recap posted (it would be incomplete with 5 pending).

---

## Entry 8 — Total Games anchored to Sofascore total-games market (2026-07-22)

**What.** The Total Games (match total) projection is now blended toward the
sharp book number: `blended = 0.7·book_line + 0.3·model_proj`, where `book_line`
is the de-vigged "Total games won" O/U from the match's Sofascore odds feed
(new `get_match_total_games_line` in sofascore_client.py). Weight is env-tunable
via `TG_MARKET_WEIGHT` (default 0.7). No book market -> model-only, `tg_anchored`
false. Response surfaces tg_book_line / tg_model_proj / tg_blended_proj /
tg_book_edge (blended − PrizePicks line) / tg_divergent (|model − book| > 3 games).

**Why (Shawn's explicit call: "the sofascore sportsbook odds win").** The model
systematically over/under-shoots match totals; the two-way total-games market is
sharper. Anchoring tracks the market while still voicing a model edge + a
divergence flag when the model disagrees materially.

**Tension flagged.** This is the FIRST anchor that blends the FINAL projection
toward the book, not a structural input. The PTGW/FS anchors blend the WIN
PROBABILITY (a mixture input) — consistent with "fix structural bugs with market
lines, don't fit the final number to the book." Total Games has no intermediate
win-prob→games mapping to anchor, so the only market signal for a match total is
the total line itself; hence the direct blend. Done per explicit instruction;
weight is tunable to 1.0 (pure book) or lower if calibration argues for it.

**Verified live.** Navone vs Halys (clay): book 22.5, model 23.1, blended 22.7
(model_projection = 22.7 confirmed downstream), edge +0.18 OVER, not divergent,
conf 50. De-vig sanity: over 0.485 / under 0.515, overround 7.9%.

---

## Entry 9 — Break Points Won outcome conditioning (2026-07-23)

**Scoped freeze exception — structural math error, same class as the PTGW rebuild
(Entry 3).** The 7/23 audit confirmed the BP chain has NO outcome/scenario
conditioning: C8 (`expected_sets` from win-prob GAP) is direction-blind — a 14%
underdog and an 86% favorite in the same match get the identical multiplier — and
the only asymmetry is a pro-favorite deciding-set bonus. Result: the model
projected Spiteri (14% win) for 6.1 breaks → OVER 2.5 (POTD, conf 81; actual 1),
and Rublev (heavy favorite) for 2.9 → UNDER 3.5 (actual 5). **Both leans
inverted** — the signature of missing outcome conditioning.

Shipped in two commits.

**A1 — interim guard (this commit).** No projection number changes; a SUPPRESSION
guard only. The projector (`props.py`, ex-`BP_HIGH` block) now sets `bp_suspended`
when a BP projection sits in the outcome-inversion zone:
- **lopsided** — model win prob outside 30–70% (break count ill-defined when the
  match is a near-certain win/loss for one side); or
- **contradiction** — ≥4 projected breaks at <35% win prob (≥4 breaks implies the
  player wins; internally contradictory).
`main.py` exposes `bp_suspended`; the bot (`pick_of_day.py:_rank_board`) excludes
suspended BP picks from the board (`POD_BP_SUSPENDED`), logging the reason. The
projection VALUE is untouched (block, not cap) — it still shows for research.
Interim uses the MODEL win prob; **A2 replaces it with the market-anchored blend.**
Removes the inversion zone (both Spiteri and Rublev suspend) while keeping
mid-range (30–70% win) BP live. Aces/DF/other projector chains byte-identical.

**A2 — scenario rebuild (this commit).** Extends the existing four-scenario
mixture (win-in-2 / win-in-3 / lose-in-3 / lose-in-2, currently PTGW+FS only) to
Break Points Won, fitted per tour/format from Sofascore per-match records, anchored
by the SAME FS win-prob market anchor (0.7 market / 0.3 model, `main.py:1944`).
P(over)=Σ P(scenario)·P(breaks>line|scenario); confidence maps from P(over). C1–C7
become within-scenario rate inputs; C8's role is superseded.

*Empirical scenario fit* (`analysis/fit_bp_scenarios.py`, Sofascore per-match
breaks, deduped, RET dropped, BO3) — realized breaks mean/sd by scenario, into
`props.py:_BP_SCEN_FIT`:

| tour | S1 win-in-2 | S2 win-in-3 | S3 lose-in-3 | S4 lose-in-2 | pop. mean |
|------|-------------|-------------|--------------|--------------|-----------|
| ATP (n=1013) | 2.76 / 1.36 | 3.31 / 1.71 | 1.66 / 1.42 | 0.64 / 0.97 | 2.24 |
| WTA (n=1058) | 4.73 / 1.25 | 5.90 / 1.70 | 4.32 / 2.08 | 1.86 / 1.34 | 4.24 |

The fit exposes the asymmetry directly: a WTA win-in-3 averages 5.9 breaks, a
lose-in-2 only 1.86 — the SAME player, same matchup, ~3× the breaks depending
purely on which side of the result they land. An outcome-blind level cannot
represent that.

*Parameterized winners-scale / losers-empirical hybrid.* The matchup LEVEL
(`base_scale = clamp(base_proj / pop_mean, 0.5, 2.0)`) scales the scenario means.
Win scenarios (S1,S2) take the FULL matchup scale. Loss scenarios (S3,S4) take a
DAMPED scale: `loss_scale = 1 + (base_scale − 1)·BP_LOSS_MATCHUP_WEIGHT`.
Justification (a property of the sport, not of the two audit cases): breaks-in-a-
win are matchup-driven and wide — a strong returner against a weak server piles up
breaks; breaks-in-a-loss are floor-compressed — you lost, so you broke rarely
regardless of matchup, and opponent serve quality still matters (hence damped, not
zeroed). `BP_LOSS_MATCHUP_WEIGHT` parameterizes the two candidate designs as
endpoints: 0.0 = pure population in losses, 1.0 = uniform C1–C7 scaling. The
backtest chooses; we do not tune to cases.

*Out-of-sample backtest* (`analysis/backtest_bp_loss_weight.py`). The literal
"sweep on resolved BP picks" is **not runnable** — the picks table persists only
line/projection/lean/result, NOT the mixture inputs (base_proj, anchored win prob,
tour), and match records carry no odds/ranks. Reported plainly rather than faked.
Instead: every resolved MATCH is a labelled BP situation with the ground truth the
picks lack. Conditioning on the REALIZED outcome removes the win-prob term (that
mixing is PTGW machinery, already validated), isolating the scenario-scale test the
weight governs. Per player, TRAIN half (by time) → level, TEST half → eval (no
leakage). Metric: out-of-sample loss-subset MAE of predicted vs realized breaks +
Brier/accuracy over a line grid. Win-subset is identical across w (control).

| weight | ATP loss-MAE | ATP loss-acc | WTA loss-MAE | WTA loss-acc |
|--------|--------------|--------------|--------------|--------------|
| 0.00   | 0.901 | 0.877 | 1.332 | 0.829 |
| 0.25   | 0.896 | 0.879 | 1.330 | 0.833 |
| **0.35** | **0.895** | **0.881** | **1.330** | **0.828** |
| 0.50   | 0.893 | 0.889 | 1.335 | 0.828 |
| 1.00   | 0.896 | 0.889 | 1.366 | 0.829 |

Reading (honest, weak discrimination): the sweep is **largely flat across
0.0–0.5** (ATP spread 0.008 breaks = noise; WTA spread 0.005 across 0.0–0.5). The
one **clear** signal: **uniform scaling w=1.0 is distinctly worst on WTA** (MAE
+0.036, Brier 0.120→0.123) — the data REJECTS "losses scale fully with matchup,"
confirming the damped-hybrid over the old uniform behavior. ATP weakly favors
higher w (0.50 best by 0.002); WTA favors 0.25–0.35. **Shipped `BP_LOSS_MATCHUP_
WEIGHT = 0.35`** as the single global near-optimum for both tours (WTA optimum;
ATP within 0.2% of optimum). Per-tour weights were considered and rejected — the
ATP curve is flat within noise, so the added surface isn't earned. The backtest's
role here is mainly a NEGATIVE gate (rule out uniform scaling), not a precise
optimizer; stated as such.

*Confidence + guards.* BP joins PTGW/FS on the probability base: `confidence =
100·P(side)`, EVR/`_edge_cap`/dominant-bonus skipped (all mean-vs-line instruments,
the fallacy the rebuild removes), unanchored (no market moneyline) capped at 70.
BP added to the `confidence.py` EVR-skip list. The A1 suspension is re-keyed off the
market-anchored blend (was model-only). Lean is taken from P(over), not the
median-vs-line tie.

*A3 — illustrative only, ONE confirmed case (non-certifying). Certification rests
ENTIRELY on the out-of-sample backtest sweep above; A3 is not a gate.*

Grading discipline correction (2026-07-23): the first A3 write treated Spiteri's
IN-PROGRESS numbers as final — an error. Live numbers are not results; match status
must be checked before grading. Corrected below.

- **Rublev vs Skatov — CONFIRMED inverted lean.** Original pick UNDER 3.5; he has
  5+ breaks. Breaks are MONOTONIC (can only rise), so the UNDER is settled dead
  regardless of live/final status. The pre-A2 lean was inverted — the signature of
  missing outcome conditioning. This is the single confirmed illustrative case.
  (Separately, the live A2 chain STILL reads UNDER here — base_proj 1.79, P(over
  3.5)=0.13 — so A2 does NOT correct this case either; see the base-level defect
  below. A2's value is not proven by Rublev; it rests on the sweep.)
- **Spiteri — LEAN UNDETERMINED, do not use as validation.** Her match was LIVE
  when first (wrongly) graded "actual 1"; she currently has 2 BP won vs line 2.5
  with the OVER still open. If the A2 hybrid flips her to UNDER and she CASHES the
  OVER, that is evidence AGAINST the damped-loss design, not for it. The lean is
  held open until the match is final. TWO separate critiques must not be conflated:
    · MAGNITUDE — proj 6.1 at 14% win prob, conf 81 — is **indefensible regardless
      of outcome**: ≥4 breaks implies the player is winning, which contradicts a 14%
      win prob. This internal contradiction is exactly what the A1 guard now blocks
      (`bp_contradiction`), and it stands independent of any result.
    · LEAN direction — undetermined until final.
  If Spiteri finishes with **3+ breaks in a LOSS**, report it: that directly tests
  (and would challenge) the floor-compression premise the damped-loss hybrid rests
  on. HOLD the final `BP_LOSS_MATCHUP_WEIGHT` value and the BP dedupe-tier decision
  until she is final AND the sweep is reviewed. Do NOT tune toward flipping Spiteri.

*The structural finding is a CODE FACT, unaffected by any result:* the pre-A2 BP
chain had no scenario/outcome conditioning — C8 (`expected_sets` from the win-prob
GAP) is direction-blind, and the only asymmetry was a pro-favorite deciding-set
bonus. That is true by inspection of the code, not by any match outcome.

*Separately-surfaced base-level HYPOTHESIS (one confirmed case; A2 does not address
it).* `base_proj` — the C1–C7 matchup LEVEL — may **underestimate breaks vs weak/
challenger opponents**: Rublev vs Skatov base 1.79 with 5+ realized. This is ONE
confirmed observation, not yet a proven systematic defect — do not over-read it. (A
would-be Spiteri/Mazzola control was discarded: the Sofascore record is internally
inconsistent — `won=True` with `score "6-7 3-6"`, a loss — so it can't be graded.)
A2 reshapes the level BY OUTCOME; it cannot correct a level that is itself too low.
Plausible cause: the opponent-serve-data gap (challenger opponents default to a
too-strong tour-average hold, depressing C1 opportunity). Worth investigating as the
top BP follow-up; NOT fixed here. A1 interim guard stays live throughout.

*Scope.* Aces/DF/Total Games projector chains are byte-identical (the mixture lives
only in the BP `else` branch of `main.py` + two new functions in `props.py`;
`git diff` confirms no edit to `project_aces`/`project_double_faults`).

## Entry 10 — 7/23 audit board fixes B/C/D (2026-07-23, non-projection)

Confidence-scoring, selection, and ledger fixes from the same audit as Entry 9. No
projection MATH changes — outside the freeze proper, logged here for the audit trail.

**B — EVR grade extends below ratio 0.5.** `confidence.py:_evr_grade` floored at 72
for any edge/variance ratio ≤ 0.5, so a near-zero-edge Aces/DF/Total-Games pick
graded identically to a half-σ one AND sat above the 65 bar on that floor. Anchors
now extend below 0.5 (0.0→55, 0.25→64, 0.5→72), continuous. No compensating boost.
*7/23 re-score (12 picks): 2 change, 0 disqualified* — Bejlek DF r=0.22 ceiling
72→67 (lost); Hanfmann Aces r=0.30 ceiling 72→66 (won). The three 68s were three
INDEPENDENT lattices, not a shared flat-72 artifact: Hanfmann = component sum 68
(ceiling then non-binding, now binds at 66); Halys = component sum 68 (ceiling
non-binding both ways, 0.41→69); Tagger = 100·P(over) from the FS mixture, no EVR.
Only Hanfmann was EVR-adjacent.

**C — selection.** C1: per-player dedupe is tier-aware (`_dedupe_preferred`) — the
more reliably-modelled prop TYPE represents a player unless a lower-tier prop leads
by ≥ `DEDUPE_TIER_OVERRIDE_MARGIN` (8). Tier1 BP/Aces · Tier2 Total Games/PTGW/FS ·
Tier3 DF. SELECTION ONLY (displayed confidence + global order unchanged). **BP's
Tier-1 rank is PROVISIONAL** given A3's base-level defect — flagged in-code for a
one-line demotion. C2: `FS_MAX_PER_BOARD=2`. C3: FS not star-eligible until
backtested (`POD_STAR_PROBATION_PROPS`).

*FS calibration backtest* (`analysis/backtest_fs_calibration.py`, out-of-sample,
realized FS from match components, disclosed train-win-rate proxy for the anchor):
**NULL — FS not certified.** ATP Brier 0.244 (~no-skill 0.25), WTA 0.243;
calibration NON-monotonic and overconfident — predicted-0.7–0.9 buckets realize
only 0.33–0.40 over, the 0.9–1.0 bucket 0.68/0.72; the low end is well-calibrated
(0.0–0.1 → 0.02/0.03). The model reads strong UNDERs but is overconfident on OVERs.
The proxy is cruder than the live moneyline anchor, so this UNDERSTATES live
calibration — "cannot certify," not "proven broken." **FS probation stands** (the
backtest validates C3 rather than lifting it).

**D — model_version ledger.** Every new pick stamped `MODEL_VERSION`
("2026.07.23-bp-a2"); existing rows backfilled once to "pre-a2". Calibration can now
split BP hit-rates across the A2 boundary instead of pooling incompatible models.

## Entry 11 — Aces/DF hard 80 variance ceiling RESTORED (2026-07-23)

**Scoped confidence-value change — restoring documented intent, not new philosophy.**

*Regression or by-design?* BY DESIGN, not a silent regression. Commit `143596e`
(2026-07-13) explicitly "Edge-to-variance ratio confidence ceiling (replaces flat
ace cap)" — the flat 80 cap for Aces/DF was deliberately swapped for the graduated
edge/variance grade. But that replacement left the two props unbounded at 80 (the
EVR grade tops out at 89), which the commit message did not flag as a consequence.
*Posted-pick impact: NONE.* The ledger shows 0 Aces/DF picks posted above 80 since
7/13; the real distribution tops at 78. The EVR grade kept posted picks ≤78 in
practice, so no public record or calibration input was corrupted. Today's live
board is the FIRST to surface an Aces/DF above 80 (Snigur DF 81) — caught before it
posts.

*Restoration.* A hard 80 ceiling on `Aces` and `Double Faults`, applied AFTER the
EVR grade as the final/tightest ceiling (`confidence.py`, via the `data_ceiling`
path so `finalize_confidence` enforces it on both the standalone and API paths).
Surfaced in the breakdown as `variance-capped` — "Data-quality ceiling 80 — Aces/DF
high-variance prop".

*Rationale (recorded).* Ranked order is confidence-first, so an uncapped DF can
occupy the visual #1 slot despite being Tier 3 and permanently star-blocked. The
ledger has no VALIDATED Aces/DF sample above 80, so a >80 score on these props is
unearned precision. The cap is a ceiling only — it never raises a pick, and picks
already ≤80 (the vast majority) are unaffected.

## Entry 12 — σ de-duplication: consistency variance score removed (2026-07-23)

**Scoped confidence-value change from the calibration review.** The review's
redundancy audit confirmed the ONE double-count that survived scrutiny (the anchor
double-count hypothesis was REFUTED — book P(over) ≈ EVR confidence for anchored
Total Games; they agree there is no edge). `std_dev` (last-20 σ of the prop stat)
was charged in TWO places: the consistency component (+8 low / −12 high) AND the EVR
ratio `|proj − line| / std_dev`. Same input, two penalties.

Fix: drop the consistency ±score (keep the tier LABEL for display). EVR is the
rigorous σ handler, so σ is now charged once. Affects only EVR-graded props
(Aces / Double Faults / Total Games); the P(over) props (BP/PTGW/FS) overwrite the
base total downstream, so the component never reached their displayed number.

NOT a blanket uplift: it removes the −12 high-variance over-penalty (raising erratic
picks toward their single-charge value) AND the +8 low-variance double-reward
(lowering metronomic picks). Net effect is a flattening to one σ charge, not a lift.
On the 7/23 board the two reversible fixes it sits beside (EVR-curve extension,
Aces/DF cap) moved totals by −2 / 0; this change's board effect is reported live.

Everything else in the review was left ALONE for lack of evidence: EVR low-end
anchors NOT re-fitted (n=32, all bands <40 — insufficient); no uplift/floor-raise;
scale-mismatch units noted but no slot-loss demonstrated (P-based and EVR-based
distributions overlap). Current config still has 0 resolved picks, so none of this
is calibration-validated — it is a correctness fix, per the review's mandate.

## Entry 13 — Fantasy Score games margin from holds + break points (2026-07-25)

**Scoped model change — FS on probation (not star-eligible, not posting), so safe to
iterate.** User (the capper) confirmed the PrizePicks FS SCORING formula in the code
is correct — `10 + (games won − lost) + 3·(sets won − lost) + 0.5·(aces − DF)` — and
that break points are NOT a direct term: they enter through the games won/lost
MARGIN. The defect: that margin was pulled from generic tour/scenario averages
(`_PTGW_SCEN_FIT`), so every "ATP win-in-2" got the same games figure regardless of
whether the player is a big server who bagels people or a grinder — the player's own
holds/breaks never reached FS. Aces/DF/set-outcome were already player-specific.

Fix: build the player's MATCH games margin the way a capper does —
`games_won = service_games·hold% + BP_won` (the Break-Points-Won projection for the
return half, per the user's choice), `games_lost = service_games·opp_hold% + service
games lost`; service_games ≈ half the match total. `main.py` computes it in the FS
branch (calls `project_break_points` for BP_won, reads both hold%s, total from the TG
projection) and passes `player_games_margin` into `project_fantasy_score`.
`fantasy_score_mixture` shifts every scenario's margin by the player's edge over the
win-prob-implied tour average (`fitted_margin[S] + (player_margin − Σp·fitted)`).

ADDITIVE shift, not the literal multiply the option previewed: a multiply would
amplify losses too (dominant player would *lose by more*). Additive is direction-
correct — wins by more AND loses by less — and robust near a zero margin; it also
makes the new expected match margin equal the player's actual margin. Missing inputs
→ `player_games_margin=None` → prior generic-fit behaviour (safe fallback). Verified
offline: margin +4 raises FS mean 13.6→16.3, −2 drops it to 10.3, all scenarios shift
in the correct direction. Aces/DF/sets/scenario-probabilities unchanged.

## Entry 14 — Breakability overlay on the shared 3-set split (2026-07-25)

**Scoped scenario-math change across ALL THREE mixture props (PTGW shadow, FS
probation, BP LIVE).** The 3-set probability `p3` was a function of the win-prob GAP
only, so two good-serve/BAD-return players — who can't break each other, grind every
set to a tiebreak, and split into deciders — were scored as *more likely straight
sets*, mis-weighting the exact scenarios these props live on and under-counting long
matches. Match length is a property of the MATCH, not the prop, so the fix is one
shared helper `_scenario_p3(p_sel, fit, mean_hold, tour)` that PTGW / FS / BP all call
— they cannot disagree on how long the same match runs (the user's consistency
requirement).

`mean_hold` = average service-hold fraction of the two players. Above the tour
reference (`ATP 0.80 / WTA 0.68`) → LIFT p3 (both hold → tiebreaks → more deciders);
below → trim it. Coefficient `_P3_HOLD_K=1.0`, bounded `±0.12`, then the existing
`[0.12, 0.62]` clamp. CENTRED so an average-hold match is byte-identical to the prior
gap-only behaviour — prior calibration preserved for the bulk of matchups; only the
serve/return extremes move. Uncalibrated (no resolved-pick sample ties hold strength
to 3-set rate) → treated as a structural correction, bounded, not fitted — same
posture as the rest of the mixture.

Verified offline: avg-hold == gap-only exactly; mean_hold 0.90 (two big servers)
lifts p3 0.40→0.50 (S1→S2, more win-in-3); 0.68 (two breakers) trims it to 0.28. BP
(live) shifts only slightly and direction-correct for extreme-hold matchups, unchanged
for average ones. Inputs wired in main.py (FS + BP branches read both hold%s;
project_player_games_won computes it from its stats for PTGW).

## Entry 15 — FS games margin: breakability-scaled SPREAD (2026-07-25)

**FS-only change (probation).** The user's ground truth: a 6-4 6-4 straight-set win is
20 FS (games margin +4), a 7-6 7-6 is 18 (margin +2) — the whole gap is *one break*,
and a break is only worth +2 **if it's consolidated** (held after). A break that gets
broken back is null. The fitted per-scenario margins bake in the tour-AVERAGE straight
win (~+5 ATP = ~1.25 breaks/set, blowouts pull the mean up), and Entry 13's edge shift
ADDED the player's games margin on top — so a genuine non-breaker's straight-set win
was scored ~+4 to +5 (FS ~20-21) when it should be +2 (FS 18). Measured: a zero-break
profile gave S1 = 20.1 (should be 18); the model credited phantom breaks.

Fix: decompose the per-scenario games margin into **CENTER + breakability-scaled
SHAPE**. The center is the player's own holds+breaks games edge (the Entry-13
`player_games_margin`, unchanged) — it already nets out break-backs, because
`games_lost` carries the player's service losses, so a break-then-broken-back nets ~0.
The SHAPE (each scenario's distance from the center) is sized by `bk_scale` so the
straight-set win margin lands at `~10·sets·(1 − mean_hold)`: high holds → +2 (7-6 7-6,
tiebreak-tight), average → +4 (6-4 6-4, one break a set), low holds → +8 (6-2 6-2, free
breaks). `bk_scale = clamp(target / fitted_margin[S1], 0.30, 2.0)`, `target = clamp(
10·need·(1−mean_hold), need, 5·need)`. Scaling the SHAPE (not the center) keeps the
mixture-mean margin exactly equal to the player's edge for any bk_scale — breakability
moves only the SPREAD. Same `mean_hold` signal as Entry 14, so match length and margin
width agree (grinders play long AND tight; breakers play short AND wide).

Reuses the fitted per-scenario shape and antisymmetry (S1↔S4), so S2/S3/S4 scale in
proportion; `mean_hold=None` → bk_scale 1.0 → Entry-13 behaviour (safe fallback).
Verified offline: EXACT anchors at an even match (mean_hold 0.90→S1 18.0, 0.80→20.0,
0.60→24.1). Realistic: a big-server grinder's straight-win S1 drops 23.5→20.5 (the
20.5 is 18 games/sets + 2.5 from 8 aces — a grinder's FS is the serve, not the margin);
a dominant breaker barely moves (−0.4, correct — real breakers win wide); a non-breaking
favourite's fair line −1.8; a breakable WTA match WIDENS (+1.3, correct direction).
Uncalibrated against resolved picks (FS has none) → bounded structural correction, not
a fit — same posture as the rest of the mixture; FS stays on probation.

**Same entry — aces/DF now enter at FACE VALUE.** The per-scenario ace/DF term was
scaled by set count (`ace_proj · scen_sets[s]/expected_sets`), so in the common 2-set
scenario 8 aces became ~6.7 → +2.5 net instead of the +4.0 PrizePicks actually scores
(0.5 per ace, −0.5 per double fault). That damped the ace weight in exactly the
scenario that carries the most probability, and contradicted the user's rule that the
ace projection feeds FS uncapped. Removed the scaling: `a_mu = ace_proj`, `d_mu =
df_proj` flat across all four scenarios. The mixture mean is unchanged (Σp·scale = 1
when baseline = expected_sets, so scaling only redistributed the same mean across
scenarios), but each scenario now scores aces/DF at face value — 8 aces = +4.0
everywhere. Dropped the now-dead `_FS_SCEN_SETS` table, `scen_sets`/`baseline_sets`
locals, and the ace-scaling clause; `expected_sets` stays in the signature (callers
pass it) but no longer affects FS. Verified: 8 aces → +4.0 (was +2.5), grinder S1 =
21.0 (18 games/sets + 4 aces − 1 DF), anchors unmoved.

**Same entry — physical games-margin clamp.** A set runs 6-0..7-6, so a won set is
+1..+6 games and a lost set −1..−6; for w won / l lost sets the margin must lie in
[w−6l, 6w−l]. `_FS_MARGIN_BOUNDS` hard-clamps each scenario's margin to that range
(BO3 straight-set win capped at +12 = two 6-0 sets, etc.). It never bites realistic
inputs (worst real case pgm≈8 → +10.3) but stops an absurd `player_games_margin` from
implying an impossible scoreline (pgm 12 → +13.8 now → +12.0). Belt-and-suspenders on
the user's "13 games max per set" constraint; anchors and the grinder case unmoved.

## Entry 16 — Ace/DF game-spread factor + serve/return archetype badge (2026-07-25)

**(a) Ace/DF service-volume factor (LIVE Aces + DF).** Aces/DF are serve events, so they
scale with how many SERVICE GAMES a player gets = total games ÷ 2. `project_aces`/
`project_double_faults` already scaled by expected_sets (2-vs-3-set axis) but never by
games-PER-set, so a 7-6 7-6 grind (26 games) and a 6-2 6-2 blowout (16 games) got the
same ace volume. `_game_spread_factor` fixes it, keyed on EFFECTIVE holds — each
player's hold adjusted by the OTHER's return-games-won vs tour average. That captures
the user's correction: a big server with a POOR return game does NOT break a weak
holder, so the match stays long (more aces); only a genuine returner shortens it. `eff
= own_hold − (opp_return − tour_avg_return)`, factor `1 + 1.0·(mean_eff − hold_ref)`,
centred on the tour reference (avg match unchanged), bounded ±15%, missing holds → 1.0.
Verified: two big servers w/ weak returns +15% (tiebreak-fest), return-specialist vs
weak holder −13%, average match 0%.

**(b) Serve/Return Profile classifier + badge (display only).** New
`classify_serve_return_archetype` — tour-relative. ATP: Big Server (hold AND ace above
avg), Weak Server. WTA: Elite/Strong/Average/Weak by HOLD tier (aces too noisy to
define a big server). Both: Return Specialist (high break), All-Court (serve at/above
avg AND return clearly above avg — complete players like Alcaraz), Balanced. Kept
DELIBERATELY SEPARATE from the existing playing-style `classify_archetype` (which drives
value-bet surface modifiers) — surfaced as a distinct `player_serve_profile` /
`opponent_serve_profile` field and a 🎾 badge in the bot + a colour-coded chip on the
website. No model/value impact. Verified on Isner/Bublik/Alcaraz/Schwartzman (ATP) and
Sabalenka/Pegula/returner/weak (WTA); frontend builds clean.

FS face-value aces (Entry 15) + this volume factor compose correctly: the ace
PROJECTION now reflects real serve volume (match length × games-per-set), and FS scores
that honest number at 0.5 each with no further scaling.

## Entry 17 — Seven shadow signals, PLANNED (2026-10-14)

**Status: planned, not shipped. No projection, confidence, qualification or
ranking logic changes under this entry until the operator approves a signal
individually.** Phase 0 (data-source report) is at
`docs/signals/phase0-data-sources.md`.

Scope, as directed by the operator on 2026-10-14: seven tennis signals built in
SHADOW. Each computes its effect and logs it with every pick — raw inputs, the
adjustment, and the projection with only that signal applied — while the posted
projection, confidence, rankings and qualification stay exactly as they are.

1. Market prices — margin-free win probability (median across books), expected
   sets from market win probability and set-betting prices; shadow blend 75%
   market / 25% model. A market line is never used to project the same prop;
   Total Games and Player Total Games Won take only the moneyline and set
   betting. Prices captured at board generation with the capture time logged.
2. Surface Elo (Tennis Abstract, weekly) — Elo win probability, surface blended
   with overall where the surface sample is small; Elo as the opponent-strength
   measure where the rankings lookup falls back to tournament level.
3. Fatigue and schedule — minutes on court (previous match, last 3 days), days
   since last match, consecutive weeks and last week's depth, qualifying matches
   this week, time zones crossed, doubles this week where available.
4. Weather and conditions — wind, temperature, humidity at the venue at match
   time for outdoor matches; indoor flag per tournament; altitude stays separate.
5. Serve and rally patterns (Match Charting Project) — matchup adjustment only
   when both players clear a minimum charted-match count.
6. Pressure and momentum (Sofascore point-by-point) — tiebreak rates, comeback
   rate after losing the first set, serving-to-stay-in/win-a-set results, with
   minimum samples; feeds expected sets.
7. Motivation and situation — defending champion, home country, first match
   back after 30+ days, recent retirements, qualifier in the main draw;
   confidence only.

**Standing rules for every signal:**
- Own backend on/off setting, OFF by default, read at pick time (no deploy to
  turn one on).
- Caps, enforced in code and logged when they bind: win probability ±8 points,
  projection ±8%, confidence ±6 points.
- Missing data = no adjustment, logged as missing. Never guessed.
- New fetches only through the existing throttled proxy path and durable cache.
- Each source's terms checked before collection (Phase 0); no paid service
  without operator approval.
- Weekly evaluation in the Monday calibration log, post-guard picks only, one
  section per signal, plus the approved-signals combination.

**Calibration note:** because every signal is shadow-only, this entry is NOT a
baseline break. The first baseline break will be the first individual signal
approval, which gets its own entry with the date.

### Entry 17, Phase 1 — Signal 1 (market prices) SHIPPED IN SHADOW (2026-10-14)

**Status: shadow. Deployed 2026-10-14 (commit 0794e79; backend then bot). The
`market` apply switch is OFF and, in this build, nothing applies any signal
whatever the switch says. Posted projections, confidence, qualification and
rankings are unchanged — verified byte-identical below. NOT a baseline break.**

Operator decisions recorded before this phase (2026-10-14): Signal 5 (Match
Charting Project) dropped from the build; Signal 2 is our OWN Elo from collected
results, never Tennis Abstract's pages; Signal 4 uses MET Norway with attribution
and a venue table, never Open-Meteo; Signal 7 skips points defended; caps stay at
8 / 8 / 6; The Odds API not approved, so free sources only.

What ships:
- `backend/src/signals/` — the registry: `NAMES`, `CAPS` fixed in code (win
  probability ±8 points, projection ±8 %, confidence ±6 points), `enabled(name)`
  (durable-cache override → env `SIGNAL_<NAME>_ENABLED` → off),
  `SIGNALS_SHADOW_COMPUTE` master switch for the computation itself (default
  on), `clamp_*` that report when they bind, `missing()`.
- `backend/src/signals/market.py` — the capture: Sofascore moneyline (the
  anchor's own read; raw decimals and start timestamp now returned alongside)
  plus the FULL FanDuel menu (`book_odds.markets_full_for`, `tab=popular`, its
  own cache key — `markets_for` untouched): match betting, set betting (match
  set scores only), match total games. Median of the de-vigged moneylines across
  the books that answered; proposed win probability = 0.75 market + 0.25
  decompressed model, capped against the win probability the posted projection
  actually used; refused once the scheduled start has passed; `captured_at`
  logged. The total line is logged for every prop and used only where the prop
  is not Total Games or Player Total Games Won (operator rule).
- `main.py` — a shadow block that runs AFTER the posted projection, lean and
  confidence are final, wrapped whole so no failure inside it can reach the
  response. It re-runs the prop's own projector or mixture on deep copies of the
  stat dicts at the shadow win probability: Fantasy Score mixture (games margin
  held at the posted value), Player Total Games Won (combined total re-derived),
  Break Points Won fair line + mixture (win probability only), Aces (the
  projector's own bucketed expected sets), Total Games (the posted book-total
  anchor re-applied unchanged). The posted post-model delta (indoor, altitude,
  bias correction) is carried over; the result is capped to ±8 % of the posted
  projection; `projection_only`, `lean_only`, `p_over_only`, `capped`, `current`
  and every raw input are logged. Double Faults and Break Points Saved log
  `applies: false`.
- Plumbing: `signals` in the calculate response; `picks.signals` column (own
  column, migration `ADD COLUMN IF NOT EXISTS`); bot `_signals_json` stores it;
  stripped from the lean `/api/results/record` payload (`full=1` keeps it);
  `GET/POST /api/admin/signals` (admin token) reads and flips the per-signal
  override without a deploy.

Verification (2026-10-14, today's PrizePicks board, production environment;
each match run OFF, OFF again as a control, then ON in one process, every
response key diffed except `signals`) — 10 rows over 6 matches, full table with
raw inputs in `docs/signals/phase1-market-signal.md`. Posted projection, lean
and confidence identical in all 10. The only other keys that differ are
`player_stats.recency_weighted_aces` / `_per_set`, and they differ between the
two OFF runs as well (time-based recency weights; pre-existing drift, not the
shadow layer). Largest shadow moves: Sakkari Total Games win probability +8.0
points (cap bound, logged) → projection −0.2; Zverev Aces +0.46 points → −0.5
aces because the ace projector steps expected sets at a 25-point gap; Sakkari
Player Total Games Won +1.03 points → −0.6 games.

Known limits, unchanged: the Fantasy Score games margin stays at the posted
value; Break Points Won takes the win probability only; Aces and Total Games
take the projector's own expected sets (set betting logged, not applied —
letting it in would need an additive override on the projector); "median" is
over at most two books today; FanDuel listed no market for the WTA Wuhan
matches. Phases 2–7 follow as their own addenda, each stopping for the
operator's report.

### KNOWN ISSUE — ace projector expected sets move in steps (logged 2026-10-14, operator)

`project_aces` turns the win-probability gap into expected sets through
`_expected_sets_from_gap`, which is a step function: best-of-three 2.5 sets up
to a 10-point gap, 2.45 to 25 points, 2.3 to 40, 2.1 beyond; best-of-five 4.1 /
4.0 / 3.7 / 3.3 at the same breaks. Aces scale one-for-one with expected sets,
so a sub-point change in win probability across a break moves the ace
projection about 6 % and can flip the lean. Seen live 2026-10-14: Zverev v
de Minaur, Aces 9.5, posted 9.9 OVER at a 24.3-point gap; +0.46 points of win
probability from the shadow market signal crossed 25, stepped the sets from
2.45 to 2.3 and gave 9.4 UNDER. `project_total_games` uses the same function,
so Total Games and everything built on it (Player Total Games Won, the Fantasy
Score games margin) carry the same steps.

**Operator ruling: do not change it yet.** The set-betting shadow projection
(Phase 1b below) is the test: if the market-implied expected sets win the
weekly evaluation, they replace the steps with a smooth value, under their own
entry with the date.

### Entry 17, Phase 1b — operator follow-ups (2026-10-14), shadow only

1. **Set betting into expected sets, shadow only.** `project_aces` and
   `project_total_games` take an additive `expected_sets_override` (default
   None, no production caller; clamped to the format's mathematical ceiling
   exactly as the buckets are). The shadow block logs, for Aces and Total
   Games, its own `set_betting_sets` projection two ways: shadow win
   probability + FanDuel set-betting expected sets (the whole signal), and the
   current win probability + set-betting sets (the sets change alone, which is
   what would replace the steps). Total Games re-applies the posted book-total
   anchor to both. Missing set betting is logged as missing.
2. **Match Charting Project removed** (licensing: CC BY-NC-SA, non-commercial).
   The two diagnostic response fields are gone and `src/api/match_charting.py`
   is deleted, so the CSVs are no longer loaded. They fed nothing; no
   projection, confidence or lean changes.
3. **Break Points Won ablation without the 35 % Tennis Abstract conversion
   blend**, shadow only: `project_break_points` takes an additive
   `ta_conversion_blend` flag (default True; False is the ablation and skips
   only the conversion blend — the legacy handedness split and the sample-size
   confidence nudge are untouched). The shadow block logs `bp_no_ta` per pick:
   the projector with the blend off, then the same fair line and mixture at the
   win probability the posted number used, the same post-model delta, capped
   ±8 %, with both conversion rates and both bases recorded. The weekly
   evaluation grades it against the posted number.
4. **Recency-weight drift (operator question), measured 2026-10-14:** it
   cannot change a posted projection, confidence or lean, on the same day or
   any other. `recency_weighted_aces` and `_per_set` are weighted averages
   with weights 0.5^(age/120 d) read off the wall clock; moving the clock
   scales every weight by the same factor, and a ratio of weighted sums is
   invariant to that, so the clock cancels out exactly (the only clock
   dependence is the floor on a future-dated match, which never applies to a
   played match). Measured on four board rows with main.py's clock moved
   forward 24 hours: posted projection, lean and confidence identical, every
   other response key identical, and the four weighted values changed by at
   most 6e-15 aces (floating-point summation order). The "differences" the
   byte-identical check reported were that noise rendered to full precision
   in JSON text, nothing more.
5. **Sofascore handedness (operator question), measured 2026-10-14:** the
   player payload (`/team/{id}` → `playerTeamInfo.plays`, values
   "right-handed" / "left-handed") covered 41 of the 46 distinct players on
   today's PrizePicks board (89 %). The five without it were all WTA players
   ranked 202, 207, 283, 406 and 640 (Pohankova, Mintegi Del Olmo, Steur,
   Nguyen Tan, Lollia). Every ATP player and every WTA player inside the top
   200 had it. Not wired in; this answers whether it could replace the Tennis
   Abstract handedness read.

**Phase 1b verification (2026-10-14, today's board, production environment,
OFF / OFF control / ON in one process; deployed in commit af1c032 at 14:14 ET):**
posted projection, lean and confidence identical in every row —

| Match | Prop, line | Posted | Set-betting sets → projection (shadow wp / current wp) | bp_no_ta |
|---|---|---|---|---|
| Davidovich Fokina v Gea | Total Games 22.5 | 23.6 OVER 64 | projector 2.50 sets → set betting 2.413: 23.4 / 23.4 (−0.2, anchor re-applied) | — |
| Zverev v de Minaur | Aces 9.5 | 9.9 OVER 57 | projector 2.45 → 2.3 at the shadow wp; set betting 2.41 sets: see weekly log | — |
| Pohankova v Sakkari | Break Points Won 2.5 | 4.0 OVER 62 | — | posted used no TA (0 surface matches) → identical 4.0, p_over 0.657 |
| Chwalinska v Jovic | Break Points Won 2.5 | 3.0 OVER 62 | — | identical (no TA in posted) |
| Mintegi Del Olmo v Masarova | Break Points Won 4.5 | 4.0 UNDER 57 | — | identical (no TA in posted) |
| Steur v Zidansek | Break Points Won 4.5 | 4.0 UNDER 39 | — | identical (no TA in posted) |

Two observations for the record, both pre-existing and visible in the OFF-vs-OFF
control, not caused by the shadow layer: (a) de Minaur v Zverev (Break Points
Won) produced different intermediate and posted values between two consecutive
runs when a source fetch failed in one of them (fetch time 138 s vs 17 s); (b)
Mintegi Del Olmo v Masarova changed intermediate break-point keys
(`bp_generated_quality_adj`, `bp_c1_opp_faced`) between runs as the
opponent-hold cache warmed, without moving the posted number. The ablation
has not yet met a posted number that used the Tennis Abstract blend — today's
board rows were WTA players with no TA surface sample — so its first real
comparisons land in the weekly log.

## Entry 18 — ONE shared match win probability for every prop (DATA BUG FIX, 2026-10-14)

**Status: posted-number change, operator-ordered ("this affects posted
numbers, so it comes first"). MODEL_VERSION → `2026.10.14-shared-wp`.**

**The bug.** Two props on one match used two win probabilities. Sakkari v
Pohankova, 2026-10-14: Player Total Games Won sized its scenarios on 0.62 for
Sakkari while Total Games sized its length on 0.48. Cause: each projector
estimated the match itself, and only some of them blended that estimate with
the market —

| Prop | Model read | Market blend (0.7 market / 0.3 decompressed model) | Length sized on |
|---|---|---|---|
| Fantasy Score | estimator with form + affinity | yes | blend |
| Player Total Games Won | same | yes | blend |
| Break Points Won | same | yes | blend (mixture); C8 length on the model read |
| Aces | same | yes, inside the projector | blend |
| Total Games | same | **no** | model read alone (then anchored to the book total) |
| Double Faults | same | **no** | model read alone |
| Break Points Saved | estimator **without recent form** | **no** | model read alone, and the opponent's Break Points Won it anchors to was model-only too |
| Game spread | PTGW blend, or its own blend | partly | blend |

Every prop also read the moneyline separately (up to five reads per match),
and the card showed the blend for the mixture props but the model read for
the rest.

**The fix.** `prop_calculate` now estimates the match once — the estimator
every projector already calls, with form and the surface-affinity shift —
reads the moneyline once (ignored when the next event is against somebody
else), blends exactly as the mixture props did (0.7 market + 0.3 decompressed
model; model alone when unanchored), and hands that ONE number to every
projector through an additive `p1_win_prob_override` (Total Games already had
it; Aces, Double Faults, Break Points Won and Break Points Saved gain it, the
opponent's Break Points Won inside Break Points Saved takes 1 − p). The
mixture props, the spread and the shadow layer read the same number. The
response carries `match_win_prob`, `match_win_prob_model`,
`match_win_prob_market`, `match_win_prob_anchored`, and `p1_win_prob` /
`p2_win_prob` now show it for every prop. No weights, caps, tiers or
qualification rules changed; what changed is which probability sizes Total
Games, Double Faults and Break Points Saved (the blend instead of the model
read) and that Break Points Saved now sees recent form through it.

**Before / after on the 2026-10-14 board** (51 PrizePicks rows run through
the last committed code and the fixed code in two processes about twenty
minutes apart, 20:05–20:28 ET; rows that differed were then re-run on both
trees back to back to separate the code effect from live-data drift):

| | Before | After |
|---|---|---|
| Matches showing two different win probabilities across their props | 12 of 35 | **0 of 35** |
| Total Games (19 rows) | — | 13 projections moved, mean 0.27 games, largest +1.3 (Masarova v Mintegi Del Olmo 21.8 → 23.1: the model had her at 69 %, the blend says 58 %); 1 lean flip exactly at the line (Galfi v M. Jorge 19.1 OVER → 19.0 UNDER on 19.0); confidence moved on 12 rows, mean 2.4 points |
| Fantasy Score (12 rows) | — | Medvedev v Paul 19.0 OVER → 18.5 OVER (the ace and double-fault components inside it now sized on the blend); Jovic v Chwalinska 17.0 → 20.0 UNDER — the known 40-point sets step, tripped by a one-point move in the model read between the two runs, not a new mechanism |
| Break Points Won (14 rows) | — | no projection changes once drift is removed (Jodar v Ruud and F. Jorge v Jones both reproduce identically on old and new code back to back); confidence ±5 on a few rows |
| Player Total Games Won (6 rows) | — | unchanged (it already used the blend) |
| Sakkari v Pohankova | PTGW 62.0, Total Games 48.0 | 62.0 on every prop |

Two things seen along the way, both pre-existing: a moneyline read can fail
transiently for one request (F. Jorge's break-point row ran unanchored once
at 21.9 while Jones's rows on the same match ran anchored at 86.1; minutes
later it was anchored at 13.9), so props priced in different requests can
still differ when one request's read fails; and live matches move the stats
and prices between runs, which is why the board comparison needed the
back-to-back re-runs. Today's 3:00 PM list went out on the old code; the fix
first shows on the 2026-10-15 board.

## Entry 19 — NBA and NFL availability, playing-time and context signals + a shared live news tracker (PLANNED, shadow; Phase 0 2026-10-16)

**Operator brief (2026-10-16):** build availability, playing-time and
context signals for NBA and NFL, plus a live news and availability tracker
shared by all sports (tennis uses it for withdrawals and walkovers), with
the tennis discipline: shadow mode, one backend switch per signal (off by
default), every signal logged per pick with its inputs and its signal-only
projection, fixed caps, missing data means no adjustment, all fetching
throttled and cached, no paid services without approval, every source's
terms checked, deploy rules followed, no change to any posted projection,
confidence, qualification or ranking. NBA first, then NFL; stop and report
after each phase. Phase 0 = report before building (how the current NBA and
NFL projections work and their graded records; candidate data sources with
cost, terms, update speed and id matching); the shared tracker polls on game
days on a tightening schedule, stores every status change with time and
source, re-runs affected projections in shadow with an admin-only alert,
logs whether each pick's player played and grades did-not-play by each
book's rule. Report: `docs/signals/nba-nfl-phase0.md`.

**Phase 0 findings that shape the build:** neither engine checks the
player's own availability (NBA reads the ESPN injury report only to boost
teammates of an OUT player, by about 1 %; NFL never loads injuries,
inactives or practice status); neither has a news loop; both match players
by normalised name and store no stable id on a pick; neither has a
`model_version` column (needed before any switch-on, activation rule 4);
NFL grading voids a player who played snaps without a touch, which the
books grade as 0; NBA confidence cannot exceed 77, so the regular-season
board starves until about 25 games; NFL confidence (the leaned side's win
probability) does not order outcomes (AUC 0.435 on 2026-10-14). Graded
records on 2026-10-16: NBA preseason 80-57 (58.4 %, Discord-only); NFL
70-44 (61.4 %) excluding the 9/20 scanned dump (57-66 on its own) and the
nine never-graded 9/17 rows.

### Entry 17 — RULES FOR TURNING ANY SIGNAL ON (operator, 2026-10-16)

Signal 7 approved as built; all seven tennis signals are now in shadow and
no apply path exists. Before any signal is switched on, all of the
following must hold, measured in the weekly evaluation on graded post-guard
picks and reported to the operator, who makes the call:

1. **Sample.** At least 150 graded post-guard picks where the signal had
   data, or 4 weeks of picks, whichever is LATER. Weather counts outdoor
   picks only (indoor, uncertain and missing picks do not count toward its
   150).
2. **Better on both measures.** On the same picks, the signal-only number
   must beat the current projections in hit rate AND in mean distance from
   the actual result — not just one of them.
3. **Confidence no less accurate.** With the signal applied, the picks in
   each confidence band must hit at least as close to their stated
   confidence as they did before; a signal that widens any band's gap does
   not go on.
4. **One at a time.** One signal per approval, at least one week apart, each
   switch-on a NEW model version (MODEL_VERSION bump and its own FREEZE_LOG
   entry) so results before and after are never pooled.
5. **Motivation.** Its flags fire rarely, so it needs at least 40 graded
   picks where a flag actually fired before it can be judged at all, on top
   of rule 1.

The weekly evaluation prints a readiness line per signal against rules 1,
2, 3 and 5 (rule 4 is procedural); "ready" in that line is a prompt to the
operator, never a switch.

### Entry 17, Phase 7 — Signal 7 (motivation and situation), shadow (built 2026-10-16)

**Status: shadow, applied nowhere; `SIGNAL_MOTIVATION_ENABLED` off. Method
and verification in `docs/signals/phase7-motivation.md`.** Five flags per
player: home country (the player's nationality — from the durable search
cache, else one paced read of Sofascore's /team/{id} by the 06:45/12:15 ET
prefetch job, cached forever, never at pick time — against the venue
table's country), defending champion (the corpus's Final
of the same tournament 300–430 days earlier, by the venue row's unique
tournament ids), first match back after 30+ days (match history), recent
retirement (a loss by retirement or default in the corpus within 30 days),
qualifier in the main draw (qualifying matches this week, this match not
qualifying). Points defended skipped (ruling). CONFIDENCE ONLY: declared
provisional effects by the lean's performance side — home +2/−2, defending
champion +2/−2, first match back −3/0, recent retirement −4/−2, qualifier
+1/0 — summed and capped at ±6; Total Games logs the flags with no
adjustment; projection and lean untouched. Both players' flags are logged
with the fact behind each or the reason it is missing. The weekly
evaluation grades the signal by the hit rate of the picks it would have
marked up, down or left alone and counts each flag's firings. The combined
preview adds the capped motivation points to its `confidence_only`.

### Entry 17 — operator notes on the Phase 6 approval (2026-10-16)

The operator approved Phase 6 as built; pressure stays in shadow. Three notes:

1. **The combined block is a preview only.** Summing the market, Elo and
   fatigue win-probability adjustments double-counts player strength
   (market and Elo both measure it). `signals.combined` now carries
   `provisional: true` with that note, the weekly log labels its line
   PROVISIONAL, and the sum is to be replaced by combination weights fitted
   to results once there are enough graded post-guard picks — a proposal to
   the operator, not a quiet change.
2. **PLANNED — best-of-five handling for the pressure signal**, due before
   Australian Open qualifying starts (January 2027). Today a best-of-five
   match logs `missing`; the five-set version needs P(fourth and fifth set)
   from the same components and its own cap.
3. **Jobs in the weekly log.** Every paced job records each run (requests
   actually sent, estimated payload bytes, elapsed, its own counters) in
   `job_runs`; `/api/signals/evaluation` folds the last seven days per job
   and the Monday log prints one line per job: runs, requests per day,
   estimated MB per day, the busiest day, the last run. Covered: the pressure
   point-by-point prefetch (proxy), the Elo daily refresh and backfills
   (proxy), the venue table refresh (Sofascore via proxy, Wikidata direct).

### Entry 17, Phase 6 — Signal 6 (pressure and momentum), shadow (built 2026-10-15/16)

**Status: shadow, applied nowhere; `SIGNAL_PRESSURE_ENABLED` off. Method,
baseline and verification in `docs/signals/phase6-pressure.md`.** Per player,
over 52 weeks: bounce-back after losing the first set, closing after winning
it and tiebreaks, from the set scores each projection already holds; serving
to stay in a set and serving for a set, from Sofascore point-by-point for the
player's last 20 results. Each is compared with the POPULATION at the same
strength, not with the player's own set rate, because within-match momentum
is strong: the first fit (150,167 results, 3,806 players) has a player who
wins half their sets taking the second set 30 % of the time after losing the
first and 72 % after winning it. Deviations are shrunk (K = 8) and need 8
opportunities. They propose a change in expected sets — ½ [s (opponent
trailing − player leading) + (1 − s)(player trailing − opponent leading)],
best of three only, capped ±0.15 sets — and Fantasy Score, Games Won, Aces
and Total Games are re-run at their own expected sets and at expected sets +
delta, the difference added to the posted number (capped ±8 %); Break Points
Won, Double Faults and Break Points Saved log inputs only. The win
probability is untouched. Point-by-point is fetched only by a paced job
(06:45 and 12:15 ET, board players from the pricer's saved store, ~3 s
apart, each finished match fetched once and cached permanently, absent
recorded on 404) and read from the durable cache at pick time; nothing is
fetched while a projection runs. First prefetch started 2026-10-15 23:50 ET
for 76 board players.

**Every built signal at once (`signals.combined`, shadow, 2026-10-16).** The
operator asked what the board would have posted with these factors wired in.
Each pick now also logs the number with ALL built signals applied together,
under a declared composition rule (not an operator ruling): the market, Elo
and fatigue win-probability adjustments add in points on the posted win
probability, the total capped at the same ±8; the market's set-betting sets
(Fantasy Score, Games Won) and the pressure delta set expected sets; weather's
multipliers scale aces, double faults and breaks. The prop is re-run at those
inputs and at the posted inputs through the shared re-projection and the
difference is added to the posted number, so with no signal the posted
projection returns exactly (verified: five rows with every signal forced
missing reproduced the posted projection, lean and confidence). Capped ±8 %.
`confidence_only` replaces the probability base of Fantasy Score and Break
Points Won and holds every other modifier; the other props keep the posted
confidence (no built signal adjusts confidence and the edge cap is off),
re-checking only the Aces big-edge cap; Player Total Games Won is not
recomputed. A research scan (`counterfactual_board.py`, posts nothing, writes
nothing) runs the bot's own selection on the posted numbers and on these, so
the two boards can be set side by side. Applied to nothing.

**Every board since the signals began, replayed (research,
`docs/signals/counterfactual-retrospective-2026-10-16.md`, operator request
2026-10-16).** Five board instances, 20 posted picks (market on all; Elo,
fatigue and weather on the six 10/15 picks): no posted pick would have
changed lean under any signal, nothing would have dropped off or newly
qualified, no 3x would have changed; the only change is the 10/16 ⭐ moving
to Jodar under Elo and under the additive sum, and that UNDER lost. Sample
far too small to judge anything; nothing switched on.

**The 10/16 card, replayed (research, `docs/signals/counterfactual-2026-10-16-board.md`).**
From the scan's own log lines through the bot's own selection: the same four
plays under every signal and under all four added; the order and the ⭐ move
under Elo (Jodar's Break Points Won UNDER to about 74 and Bouzas Maneiro's
OVER to about 71, so Jodar leads) and under the sum; Market and Fatigue
change nothing; Weather ties the two at 72 with Jodar ahead on relative edge
(within rounding). No 3x any way. Nothing below the floor crosses it.

### Entry 17 — operator notes on the Phase 4 approval (2026-10-15)

The operator approved Phase 4 as built; weather stays in shadow. Three notes:

1. **Retractable roofs.** At a roof venue, meaningful rain in the match
   window now logs the weather signal UNCERTAIN with no adjustment instead
   of applying outdoor conditions. Declared threshold: any hour of the window
   forecast at 0.5 mm or more, or a published rain chance of 50 % or more.
   The forecast reading gains the window's wettest hour.
2. **WTA 125 and the Elo comparisons.** The five-year WTA 125 backfill
   finished 2026-10-15 18:20 ET (1,431 day fetches, 4 refused, 10,913
   results; corpus 413,307 results, WTA 125 7,706; seeded rebuild, 21,912
   players). Tennis Abstract top-20: unchanged, ATP 17 of 20 (ρ 0.75), WTA
   18 of 20 (ρ 0.85). Elo against the market since 2026-10-01: the sample
   grew from 65 to 84 matches because 19 matches with WTA 125 players can
   now be rated. On the 65 ATP and WTA matches Elo barely moved (Brier 0.170
   → 0.171 against the market's 0.180; log loss 0.520 → 0.523 against
   0.535). On the 19 WTA 125 matches Elo trails the market (Brier 0.230 vs
   0.210, log loss 0.655 vs 0.605). Overall: Brier 0.184 vs 0.187, log loss
   0.553 vs 0.551. The comparison now carries a per-category split.
3. **Outdoor sample size.** The Monday log now has one section per signal
   and model version (coverage, hit rate posted vs signal-only, lean flips
   and who was right, mean distance to the recorded stat), served by
   `/api/signals/evaluation`; the weather line leads with its outdoor sample
   size and its indoor, uncertain and missing counts.

### Entry 17, Phase 4 — Signal 4 (weather and conditions), shadow (built 2026-10-15)

**Status: shadow, applied nowhere; `SIGNAL_WEATHER_ENABLED` off. Sources,
venue table, method and verification in `docs/signals/phase4-weather.md`.**
Forecast from MET Norway Locationforecast 2.0 (identifying User-Agent, direct
and unproxied so the identity MET asks for is not hidden, cached until
`Expires` with `If-Modified-Since`, four-decimal coordinates, far under 20
requests a second; NLOD 2.0 / CC BY 4.0, "Data from MET Norway" logged with
every reading). Venue table `tennis_venues` for every tournament with a match
in the last 400 days: board-format key, coordinates from Wikidata (CC0),
indoor flag from Sofascore groundType + INDOOR_TOURNAMENTS + "(indoor)" in
the name, groundType-only outdoor flags for Oct–Mar events above 45°N marked
for review, team events multi-venue. Indoor is a known zero; mixed or
unknown is missing. Air density from sea-level pressure so altitude stays in
ALTITUDE_TOURNAMENTS. Provisional multipliers (version 1): aces +0.5 %/°C
above 20 °C and −1.5 % per m/s of wind above 4 m/s; double faults +2 % per
m/s above 4 m/s and +0.5 %/°C below 12 °C; breaks −0.25 %/°C above 20 °C and
+1 % per m/s above 4 m/s. Applied in shadow to Aces and Double Faults (posted
× multiplier) and to Break Points Won and Fantasy Score (mixture re-run with
and without the multipliers, the difference added to the posted number),
capped ±8 %; Total Games, Player Total Games Won and Break Points Saved log
conditions only. The bot now passes the board row's scheduled start
(`start_timestamp`, read only by the shadow layer). Board rows can arrive
with an empty tournament string; the signal then reads the venue from the
Sofascore event the moneyline read identified (when it is this match).

**Venue table built 2026-10-15** (two builds; the first exposed fixes made
before anything relied on it — INDOOR_TOURNAMENTS applied to hard courts only
after its "paris" fragment flagged Roland Garros indoor; indoor flags kept per
surface because one board string can be two tournaments, e.g. Stuttgart ATP
grass and WTA indoor clay; Wikidata fetch failures retried rather than cached;
territories and constituent countries accepted). Final table: 1,639
tournament keys — tour 95/95 resolved, WTA 125 60/60, Challenger 211/212 (Soma
Bay unresolved), ITF 936/1,270 (city names in several countries left
unresolved by design); 18 outdoor flags marked for review and logged missing.
Snapshot `docs/signals/venues.csv`.

**Corpus correction (Phase 2), found building the calendar:** WTA 125
(Sofascore category 871) was never in the results corpus. Added to the corpus
and to the seeding levels ("WTA 125" → challenger level); its last 400 days
were backfilled 2026-10-15 13:26–13:47 ET with a seeded rebuild, and the rest
of its five years follows. Davis Cup, Billie Jean King Cup and United Cup
remain a stated gap.

**First posted picks with every signal (2026-10-15 15:00 ET board, all on
`2026.10.14-shared-wp`):** Bouzas Maneiro ⭐ Break Points Won (Lisbon),
Shnaider Break Points Won (Wuhan), Jodar Break Points Won (Shanghai),
Chwalinska Double Faults (Wuhan) — each stored market, Elo, fatigue and
weather (plus the Tennis Abstract ablation on the three Break Points Won
picks), 3.4–7.7 KB per block, no summary mode needed.

**Shadow-lean correction found while building Phase 4 (all signals):** the
shared re-projection read Fantasy Score's over probability under `p_over`,
but the projector returns it as `fs_p_over`, so Fantasy Score's signal-only
lean came from projection-versus-line instead of the mixture probability the
posted lean uses; and every shadow mixture lean used "above 0.5" where the
posted leans use "0.5 or above". Both fixed 2026-10-15, so a signal-only
lean now follows exactly the posted rule. Fantasy Score `lean_only` values
logged by Signals 1–3 before this fix are on the old rule and carry no
`p_over_only`; the weekly evaluation grades those rows by their signal-only
projection and ignores their lean.

### Entry 17 — signal readings shown on the website (operator, 2026-10-15)

**Display only; every signal stays in shadow and no apply switch is on.**
Asked whether the signals now move projections (they do not — only entry 18
changed posted numbers), the operator ruled: keep every signal in shadow
("None yet"), and show the in-depth numbers to every member on the website's
Projections tab, uniform with the tab's other stats and without a note that
they are not used in the pick.

What is shown: the READINGS only — each player's Elo on the surface, overall
Elo, Elo rank among active players and matches rated, the Elo win
probability, the market (de-vigged moneyline) win probability, each player's
schedule (days rest, matches and court time in the last 3 days, matches and
sets in the last 7, consecutive weeks, last match length, qualifying matches,
time zones crossed), and the venue's conditions (indoor or outdoor, roof,
temperature, wind and gusts, humidity, rain, cloud, forecast window) with the
MET Norway credit. No signal adjustment and no signal-only projection is
shown; those stay in the shadow log. Built by `backend/src/match_context.py`
into the calculate response as `match_context`, after the posted projection,
lean and confidence are final and from readings the request already took;
verified posted-identical (the only differing fields are the time-based
recency weights, which also differ between two identical runs). Elo and
schedule are shown for every prop, including Double Faults and Break Points
Saved, where the shadow signals themselves do not run.

### Entry 17 — operator notes after the Phase 3 review (2026-10-15)

The operator approved the shared win-probability fix (entry 18), the Elo
recalibration and Phase 3 as built. All signals stay in shadow; no apply
switch was turned on. Three standing rules added:

1. **Never pool across model versions.** The Monday calibration log now
   computes every figure per `model_version` (bands, monotonicity, per-prop
   table, each version gated on its own sample), so Total Games picks before
   and after `2026.10.14-shared-wp` are never averaged together. The Elo
   comparison and every signal section of the weekly evaluation split by
   model version as well.
2. **Elo vs market running line** in the Monday log: per match, cumulative
   since 2026-10-01 (the first report's window, so the series starts from
   that result and grows), Brier and log loss for both, mean and share of
   gaps, correlation, the last seven days, split by source — pick-time
   logged values (fully prospective) vs replayed (earlier picks; seeds fitted
   on the whole corpus) — and by model version. Computed Mondays after the
   05:30 ET refresh; read by the bot from `/api/signals/evaluation`.
3. **Per-pick signals block under 15 KB.** Past 12 KB the backend stores the
   full block server-side (durable cache, 4 days) and the calculate response
   carries a summary and a reference; `/api/results/log` swaps the full block
   back in, so `picks.signals` always keeps full detail. The bot's backstop cap
   is 15 KB (was 24 KB). Blocks run about 6 KB with Signals 1–3.

### Entry 17, Phase 3 — Signal 3 (fatigue and schedule), shadow (built 2026-10-14)

**Status: shadow, applied nowhere; `SIGNAL_FATIGUE_ENABLED` off. Method and
verification in `docs/signals/phase3-fatigue.md`.** Reads only the match
history already held for both players — plus two additive fields kept at
normalisation from the event payload we already fetch (minutes on court from
the per-set durations, round name) and the venue zone table copied from the
bot (`src/venue_tz.py`). No new fetches. Per player: previous match minutes
and hours since, rest days, minutes in the last 72 h (a known zero when no
match), matches and sets in the last 7 days, consecutive weeks, last week's
depth, qualifying matches this week, time zones crossed within 10 days (and
how long ago), doubles logged as missing (not available from the singles id).
Proposal: a fatigue score in [0, 1] per player from declared provisional
weights (72-hour minutes 0.35, rest 0.25, consecutive weeks 0.15, last week's
depth 0.10, qualifying 0.05, travel 0.10, renormalised over the known
components), win probability moved by −8 × (player − opponent) points, capped
±8, re-projected through the shared path, capped ±8 %. Every component is
logged so the weekly evaluation can re-weight without re-collecting. Deployed
2026-10-15 06:14 ET (backend 46522082, commit afd35a5) after the Elo
calibration chain finished (a restart would have killed it). Live after the
deploy: Swiatek v Krueger FS 22.0 posted 21.5 UNDER 55, fatigue differential
−0.141 (Krueger the more loaded) → shadow wp 0.919 from 0.908, projection
21.5; Zidansek v Steur BP 5.0 posted 6.0 OVER 44, differential −0.182 → 0.691
from 0.676, projection 6.0; the signals block is about 6 KB per pick.

### Entry 17, Phase 2 — Signal 2 (our own Elo), shadow (started 2026-10-14)

**Status: shadow, applied nowhere. Method, corpus and verification in
`docs/signals/phase2-own-elo.md`.** Operator rulings: compute Elo ourselves
from results we collect; standard method; surface blending for small
samples; include Challenger and ITF; never read Tennis Abstract's Elo pages;
compare our top-20 to theirs once, without storing their data.

- **Corpus** `tennis_matches`: Sofascore's per-category day schedule (ATP 3,
  WTA 6, Challenger 72, ITF Men 785, ITF Women 213), singles, finished with a
  winner (status 100 ended, 92 retired, 93 defaulted; walkovers, cancellations
  and postponements excluded), surface from the client's own groundType
  resolver. Fetched INSIDE the backend through the throttled proxy client: a
  paced backfill (≈2.5 s per request with jitter, 12 refusals in a row stops
  it, resumable through per-day markers) and a 05:30 ET daily refresh of the
  last two days with an incremental replay. 730 days back from 2026-10-13.
- **Method** (`backend/src/elo`): `E = 1/(1+10^((Rb−Ra)/400))`,
  `R += K·(S−E)`, `K = 250/(n+5)^0.4`, start 1500 for everyone, overall plus
  Hard / Clay / Grass ratings with their own K schedules, ATP and WTA as two
  pools, retirements count, no margin of victory. Surface blend at read time:
  `w = n_surface/(n_surface+20)`. Inactive (no match in 365 days) is flagged.
- **Signal, logged per pick as `signals.elo`:** (a) the Elo win probability
  replaces the MODEL's 30 % share of the posted blend — the market read and
  weight stay as posted; model-only picks take the Elo probability alone —
  capped ±8 points against the posted win probability, then the prop's own
  projector re-run through the shared `_reproject` path, capped ±8 %, with
  ratings, counts, blend weights and inactivity logged; (b) opponent strength:
  where the posted quality weighting fell back to the tournament tier because
  the opponent had no official ranking, the opponent's Elo rank on the tour's
  active ladder fills the gap and the quality-weighted stats are recomputed
  and logged beside the posted values (match-rate lift and per-stat deltas).
  Nothing a member sees changes.
- **Corpus as built (2026-10-14):** 146,455 unique singles results over 730
  days (ATP 7,825 · WTA 7,795 · Challenger 22,035 · ITF Men 57,071 · ITF
  Women 51,729), 12,961 players rated; 3,648 fetches, 2 refused, 3.9 h.
- **Tennis Abstract top-20 comparison (read once, nothing stored):** ATP 14
  of 20 overlap, Spearman 0.67, top three identical in order (Sinner,
  Alcaraz, Zverev); WTA 16 of 20, Spearman 0.67. The misses are lower-tier
  players we rate too high (Gea, Droguet, Harris, Dietrich; Oktiabreva,
  Liutova) — the known pool effect of a 1500 start for every Challenger and
  ITF player with two years of history. Not changed; remedies (longer history
  or level-aware starting values) are a ruling for the operator.
- **Verification:** local OFF / ON byte-identical check on eight board rows
  across all five prop families (posted projection, lean, confidence
  identical; the Elo branch logs missing locally because the ratings live
  only in the production database); live post-deploy check in
  `docs/signals/phase2-own-elo.md`. Deployed 2026-10-14 18:15 ET (commit
  47c6780), with one follow-up at 18:35 ET that counts the opponent-strength
  coverage over the stat-rich matches the weighting actually aggregates (the
  same rule as the posted coverage figure) instead of the raw log. Live rows
  after the deploy: Muchova v Shnaider FS (Elo wp 0.674 vs market 0.500,
  shadow +0.47 points, projection +0.1), Brancaccio v Lazaro Garcia BP (Elo
  0.391 vs posted 0.310, cap bound at +8 points, projection +0.32), Sakkari v
  Pohankova PTGW (Elo 0.529 vs market 0.682, shadow +1.6 points, projection
  −0.6). Posted numbers unchanged.
- **Calibration (operator ruling after the Phase 2 review; chain ran
  2026-10-14 21:07 ET to 2026-10-15 03:04 ET, shadow unchanged):** history
  extended to five years (405,601 results, 2021-10-15 → 2026-10-15; 21,850
  players) and level-aware starting ratings fitted from a flat replay (tour
  ≈ 2000 / 1970, Challenger 1803, ITF ≈ 1555; official-rank curve 2449 at
  ranks 1–5 down to 1870 at 301–500, used for debuts within 365 days).
  Tennis Abstract top-20 overlap ATP 17/20 (Spearman 0.754, top six identical
  in order), WTA 18/20 (0.849); no Challenger or ITF names remain in either
  list. Elo vs the de-vigged market on the last two weeks of posted picks (63
  matches): mean absolute gap 5.4 points, 62 % within 5, correlation 0.93,
  Brier 0.152 vs 0.165 and log loss 0.472 vs 0.497 in Elo's favour on a small
  sample. Full tables in `docs/signals/phase2-own-elo.md`.

## Entry 20 — NBA rebuild, pushed LIVE (operator, 2026-10-16)

**Operator brief (2026-10-16, verbatim rules):** the NBA Discord channels are
hidden from premium members, so the rebuild ships live with no shadow
switches, in priority order, each piece deployed as soon as it is verified.
No deploys 2:30–3:30 PM ET; every deploy must leave the tennis pipeline, the
website and the app working; each change is logged here under a new NBA
model_version; "for every change: store the projection the previous version
would have produced alongside the new one on each pick"; admin alerts go to
the operator (12:10 ET: as posts in the admin alert channel
`1560670930026627093`, the bot's direct message being the fallback). Whatever
is not verified by 2:30 PM waits until after 3:30 PM. Supersedes the
shadow-mode plan of Entry 19 for NBA; the NFL part of Entry 19 stands.

**Priority list:** 1 availability · 2 quick fixes (back-to-back on the
game's local date, initials, NBA.com player id) · 3 minutes model · 4
teammate absences from the history of games he missed · 5 market context ·
6 pace-adjusted defence · 7 live tracker with a confirmed-starters check · 8
confidence recalibration (apply at 150 graded picks) · 9 combo reporting
(PRA 18-24 in preseason). Plus an NBA section in the Monday weekly log.

### Entry 20, items 1 and 2 — SHIPPED (built 2026-10-16, 11:30–12:30 ET)

**Model versions (`backend/nba/versions.py`):** `2026.10.16-availability`
(item 1) and `2026.10.16-fixes` (item 2) follow `2026.10.12-fair-line`.
Every pick now stores `model_version`, `prev_model_version` and
`projection_prev` — the same projector run again with the newest change
switched off (`versions.applies(key, version)`), on the same inputs, for the
top 40 qualified rows of every scan. Picks that predate the column are
tagged once on migration: `pre-2026.10.12-mean` before the fair-line deploy
(commit bfdf9ed, 2026-10-12 12:07 ET; boundary 16:30 UTC), `2026.10.12-fair-line`
after. Nothing else is backfilled. Never pool across tags (operator rule,
2026-10-15).

**New columns.** `nba_picks`: model_version, prev_model_version,
projection_prev, player_id (NBA.com), availability, minutes_proj,
minutes_actual (the grader stores the minutes he actually played, so the
weekly log can read projected against actual). `nba_board`: availability,
model_version.

**Item 1 — availability (`backend/nba/availability.py`).** Source: ESPN's
injury feed, read fresh at the top of every board and rescan scan
(`client.injuries()` has no cache). The league's own report is the better
source once the regular season starts — it is not published for the
preseason and its PDF host answers 403 from this network — logged as a
follow-up. Reading of the feed, measured live 2026-10-16 (131 entries, each
with a `returnDate` = ESPN's expected return): status Out → out, unless the
return date has already arrived (then questionable, or available for a
"Rest" entry — a game he already sat); `fantasyStatus` OFS → out; Doubtful /
Questionable / Probable map one to one; Day-To-Day → out when the return
date is after the slate ("won't play Monday", back Thursday), available when
the detail is Rest and he is expected back by the slate (LeBron, Dončić,
Embiid, Davis were all rest entries from earlier exhibitions — 20 of the 78
flags the first cut would have printed), questionable otherwise; an
unfamiliar status word is shown and never drops a player. A player with no
entry is available. Matching: `client._norm_name`, then a unique same-team
last-name match with the first initial agreeing (Lu/Luguentz Dort). The
board drops Out/Doubtful before pricing and logs them (AVAILABILITY line);
Questionable rides on the row and prints on the ranked line as "❓
Questionable (detail)", in the single-prop card's caveats, in the website
table (`availability`) and on the pick. At the rescan the bot checks every
play posted earlier that day against the report the rescan just read and
posts the Out/Doubtful ones to the admin alert channel (DM fallback); the
scan has already dropped them, so the rescan board lists them as off the
board.

**Item 2 — fixes.** (a) `usage.rest_state` keys the back-to-back on the
game's America/New_York date (`client.et_date`); it keyed on the UTC date of
the ESPN tip-off, so every 8 PM ET tip counted as the next day and a second
night read as a rest day. Version-gated (`b2b_local_date`) so projection_prev
reproduces the old read. (b) `client._norm_name` removes periods and
apostrophes instead of spacing them and joins runs of single letters, so
P.J. / PJ / P J Washington, C.J. McCollum and De'Aaron Fox each key the same
on the book, the game log and the injury report; `lines._norm` now delegates
to it (it was a second copy). (c) `player_id` (NBA.com, from the game log) is
stored on every new pick and website row.

**Admin alerts (`discord-bot/bot.py`).** `_admin_alert()` posts to
ADMIN_ALERT_CHANNEL_ID (default the id above); `_dm_admin()` is the fallback
and, with ADMIN_ALERT_DM=1, a copy. The DM recipient is OWNER_DISCORD_IDS
when set, else the bot application's owner resolved through the API (no id
had to be shared). Verified 12:05 ET (one test DM delivered) and 12:18 ET
(one test post in the admin channel).

**Verification before deploy (research scans, nothing posted):** 40 local
checks (names, ET dates, version registry, 20 classification cases on the
saved feed) pass; live PrizePicks scan 12:15 ET — 431 standard lines, 288
priced on the 12-game preseason slate, 0 Out/Doubtful among priced lines
(the 53 players the feed rules out for 10/16 have no lines), 0 Questionable
after the rest rule (78 before it), 51 qualified, projection_prev filled on
40 of 51, no row differs from the previous version (no team on tonight's
slate played last night, so the back-to-back fix has nothing to change
today), player_id on every row; Underdog 19 lines, all for opening-night
games, none priced (as before). Today's ten posted PrizePicks plays
re-checked against the fresh report: none Out/Doubtful, so the 3 PM rescan
would post no alert. Deploy times and the live post-deploy check are
recorded below the item as they happen.

**Follow-ups opened by this item:** official NBA injury report (PDF) as the
primary source from opening night; website card footnote ("❓ questionable")
is in the frontend source and ships with the next Vercel deploy.

**Deployed:** backend 12:16 ET (deployment e18b31ab; startup log:
"nba_picks model_version backfill: 176 existing rows tagged", 76 of them
`pre-2026.10.12-mean` and 96 `2026.10.12-fair-line` over 60 days); bot
12:19 ET, live 12:23 ET with the banner "NBA model version 2026.10.16-fixes
(previous 2026.10.16-availability) | admin alerts -> channel
1560670930026627093, DM fallback via application owner". Tennis loops,
NFL boards and the website refresh came up in the same log. The first
posting under these versions is the 3:00 PM ET rescan.

### Entry 20, items 3, 5 and 6 — SHIPPED (built 2026-10-16, 12:30–13:10 ET)

Three projection changes, three model versions, one deploy — so every pick
records the projection under EVERY tag since the fair-line base
(`drivers.projection_by_version`, built by `versions.ladder()`), not only
the one before it, and the weekly log can attribute each step.

**Item 3 — minutes model, `2026.10.16-minutes` (`backend/nba/minutes.py`).**
The usage blend (0.65 × decayed last ten + 0.35 × season) stays as the
base; four bounded, named terms move it, each recorded in
`minutes_components` on the pick: ROLE/TREND — the last three games all on
the same side of the blend by 5+ minutes move the base halfway to their
mean (two games do not qualify); RESTRICTION — the injury report's own
words ("minutes restriction", "minute limit", "limited minutes") on a
listed player cap him at 24, and a first game back after 14+ days with no
stated cap takes ×0.85 with a 28-minute ceiling (not in preseason, where
the reference is the exhibitions); REST — a back-to-back costs a 28+-minute
player 3 % of his minutes and a 20-minute player 1.5 %, replacing the
flat 0.97 the projection put on every stat, which is no longer applied when
the model runs (so the effect cannot land twice); BLOWOUT — past 8 points
of spread a starter loses 1.2 %/pt (floor −8 %), a deep-bench player gains
0.8 %/pt (cap +5 %), rotation players fade between. Clamped to 0–40; the
12-minute floor still applies after. `minutes_proj` (the pick) and
`minutes_actual` (the grader) are now both stored, so the Monday log reads
projected against actual per term. `usage.player_usage` exposes the series
the model reads (`minutes_series`, `minutes_last3`, the two blend terms).

**Item 5 — market context, `2026.10.16-market-context`
(`backend/nba/market.py`).** Pinnacle checked 2026-10-16: its API
documentation says access "has been closed for the general public since
July 23rd, 2025", by application with a funded account, one odds request
per two minutes per endpoint; the website terms page returned 502 twice.
Not used. The ESPN spread and total already on every schedule row are. Team
implied total = total/2 − own spread/2; against the team's own points per
game (`pts_for`, now carried in the defence table) the ratio is shrunk by
half and clamped at ±6 %, weighted 1.0 on points and threes, 0.8 on fantasy,
0.7 on assists, 0 on rebounds (pace and defence already carry that). No
line, no term, and the basis says so.

**Item 6 — defence per possession, `2026.10.16-defence-per-poss`
(`backend/nba/ratings.py`).** The defence table now carries what each team
allows per 100 possessions and ranks the four allowed stats on that; the
positional table divides each team's per-game figure by its pace relative
to the league before ranking. The per-game ranks survive as `*_rank_pg`
for the previous-version re-price and the card still prints the per-game
number beside the per-100 one. Measured on the 2025-26 table: the largest
moves are eight places — Miami 22nd per game to 14th per possession (pace
106.2, 118.5 allowed per game, 111.6 per 100), the Lakers 11th to 19th
(pace 100.8), the Clippers 10th to 18th, Brooklyn 17th to 25th; Atlanta
18th to 11th, Chicago 28th to 22nd, San Antonio 8th to 3rd.

**Verification before deploy (research scans, nothing posted):** 36 local
checks pass (version ladder; role shift, two-game non-shift, restriction
cap, return factor, preseason exemption, starter and bench back-to-back,
blowout at 14 and 20 points and under 8, mid-rotation fade; implied totals
for favourite and underdog, missing line, assists weight, rebounds
excluded, the ±6 % clamp, the earlier-version switch-off). Live PrizePicks
scan 12:55 ET on the 12-game preseason slate: 431 lines, 288 priced, 53
qualified, 0 Out/Doubtful, 0 Questionable; the ladder filled on 40 rows,
36 of which differ somewhere along it; no lean flips against the previous
version. The minutes model changed no row today (every spread is under
eight points, no team on the slate played last night, no three-game role
shift on exhibition series — expected in preseason); the market term moved
scoring props by at most 2 % (Derrick White, implied 110.5 vs 114.9 season
average, ×0.981; Andrew Wiggins ×0.980); the per-possession defence moved
the most — Tyrese Maxey Points 10.04 → 10.60 (Philadelphia's opponent now
a rank-6 guard defence per possession, was rank 3 per game), Norman Powell
PRA 16.27 → 15.79 (rank 2 vs guards), Andrew Wiggins PRA 10.79 → 10.41
(rank 3 vs forwards). Three players, every input, in
`docs/signals/nba-rebuild-2026-10-16.md` once the deploy is confirmed.

**Deployed:** backend 13:03 ET (deployment 6abd2e3d, startup clean); bot
13:06 ET, live 13:09 ET with the banner "NBA model version
2026.10.16-defence-per-poss (previous 2026.10.16-market-context)".

### Entry 20, item 4 — teammate absences from history, `2026.10.16-teammate-history` (built 2026-10-16, 13:10–13:40 ET)

**What it replaces.** `usage.usage_vacuum` gave every teammate the same
damped share of a listed-OUT player's minutes (cap +18 %) with no idea who
actually inherits what. Under the new tag that term is retired: with a
sample it is replaced, below the sample there is NO adjustment and the
basis says so in the log (operator: "fall back to no adjustment and log
it"). Earlier versions keep the old term, so the ladder shows the swap.

**What is measured (`backend/nba/absences.py`).** The absent teammates are
the players the same fresh injury read rules out for the slate, through the
availability rules (a rest day last week is not an absence tonight). For
each one, over the games THIS player appeared in: his minutes with the
teammate absent (no row or zero minutes) against present, and his
per-minute rate of each stat absent against present. Current regular
season first; when it is too short (every October) the prior regular
season for the same pairing on the same team. Sample rule: at least 5
games without him and 10 with him. Each ratio is shrunk toward 1 by
n/(n+5); several absent teammates multiply; the total is clamped at ±15 %
on minutes and ±20 % on any rate. The confidence usage bonus (+4) now
fires only when a measured rate factor exceeds 1.02. Every pairing's
sample and ratios are stored on the pick (`drivers.absences`).

**Known limitation, stated:** "games without him" in the prior season
includes games before a mid-season arrival, because the log cannot tell an
early-season injury from a later trade; the 10-games-together floor and
the shrink bound it, and roster tenure (commonteamroster) is the fix if the
Monday log shows the term hurting.

**Verification before deploy:** 12 synthetic-log checks pass (absent set
through the availability rules, shrunk minutes and rate ratios, rebounds
unchanged, sample recorded, below-sample → 1.000 with the stated basis, the
earlier-version switch-off, both clamps). Live PrizePicks scan 13:30 ET: 36
qualified rows had a listed-out teammate; the history applied on 14 and 22
were held below sample and logged (Anfernee Simons, Henri Veesaar, Nic
Claxton — 0 games together); the ladder filled on 40 rows, 39 differ
somewhere along it; one lean flip against the previous version (Ryan
Kalkbrenner Rebounds UNDER → OVER). The largest moves: Deni Avdija Points
14.78 → 12.16 (Shaedon Sharpe out; in 24 games without him last season
Avdija played ×0.907 the minutes at ×0.933 the scoring rate), Draymond
Green Rebounds 2.98 → 2.56 (Moody, Butler, Porzingis out: rebound rate
×0.90 / ×0.86 / ×1.14 over 19 / 34 / 55 games), Pascal Siakam Rebs+Asts
6.69 → 6.06 (Nesmith, Furphy out), Brandon Miller Rebs+Asts 5.47 → 4.64.
The Underdog scan dropped two Kon Knueppel lines (out, hamstring) — the
first live Out/Doubtful drop on a priced player.

**Deployed:** backend 13:28 ET (deployment 910a152f, startup clean); bot
13:31 ET, live 13:35 ET with the banner "NBA model version
2026.10.16-teammate-history (previous 2026.10.16-defence-per-poss)". The
3:00 PM ET rescan is the first post under items 1–6; the 11:00 AM board
went out on the old build.

### Entry 20, item 7 — live availability tracker (built 2026-10-16, 13:30–13:45 ET) + the Monday NBA section

No model version: the tracker changes no projection at post time. It
watches the day between the board and tip-off.

**Schedule (`backend/nba/tracker.py`, bot loop `nba_tracker_loop` ticking
every 5 minutes):** on a game day the injury feed is read every 30 minutes
until two hours before the first tip-off, every 10 minutes from then until
the last tip-off, and the watch ends 30 minutes after it; no games, no
reads (about 60 reads on a full game day, one request each). The first
read after a restart seeds silently, as the line monitor does.

**A change** is a different availability classification for the slate OR a
different ESPN status word or detail, OR a player newly listed or no longer
listed. Every change is stored (`nba_status_events`: who, from what to
what, seen at, source, whether it touched a posted play, when the alert
went out, when the game tipped) through `/api/nba/tracker/events` (service
token). **An alert** goes to the admin channel when a change is a posted
play's own player, or a same-team teammate crossing the out/doubtful line
(the line the teammate-history term reads); the affected plays are
re-priced on the new report and the message carries old → new projection,
lean (flagged when it flips), minutes and confidence. **Lineups:** 30
minutes before each tip-off ESPN's game summary is read once; when it
carries starter flags, a posted player missing from the lineup, or not
among the starters while projected for 28+ minutes, is alerted; when it
carries none the check logs "no lineup published" and does nothing.

**Monday log (`backend/nba/evaluation.py`, printed under `NBA |` by the
bot's weekly task):** preseason and regular season apart, each split by
model_version, never pooled — record by prop type and by confidence band;
combos against singles and by combo type (item 9's "report combo results
by type"); OLD versus NEW on the same picks, from each pick's
projection_by_version ladder (every version's implied lean scored against
the result, and its mean distance to the recorded stat); minutes accuracy
(MAE, bias, share within 4 minutes, and by which minutes term fired) from
minutes_proj against minutes_actual; the tracker's alert timing (changes,
posted plays affected, median change-to-alert seconds, median
change-to-tip minutes). First run Monday 2026-10-19 09:30 ET.

**Verification before deploy:** 23 local checks pass (schedule phases far
/ near / idle and the due rule; diff on listed, cleared and changed
entries; affected plays for own status and for a teammate crossing the
line in either direction; alert text; the weekly section on 30 synthetic
picks including the ladder scoring old vs new and the minutes-by-term
table). Live rehearsal 13:45 ET under the bot's environment (nothing posted,
nothing stored — the store call was stubbed and the endpoint exercised with
an empty batch): the real report seeded 131 players in the "far" phase
(30-minute reads; first tip 7:00 PM ET); a second read with one synthetic
change (Andrew Wiggins, a posted PrizePicks play, set to Out) produced one
change, one affected play and this alert — "Andrew Wiggins — Pts+Rebs+Asts
19.5 UNDER: his own status AVAILABLE → OUT (illness)"; the re-run now
refuses a number for a player the report rules out ("listed OUT — off the
board") instead of printing one. The lineup read on Heat at Magic five
hours before tip found no published lineup, as expected; the real check
runs 30 minutes before tip. Backend deployed 13:41 ET (deployment
64da08dc, the events table created on startup); bot 13:47 ET, live 13:51 ET
("NBA live tracker armed ... -> admin alerts to channel 1560670930026627093",
then "seeded with 131 listed player(s) for 2026-10-16 (far phase, every
1800s)"). Tonight's twelve exhibitions (first tip 7:00 PM ET) are the first
watched slate.

**Live before the 3:00 PM ET rescan on 2026-10-16:** items 1, 2, 3, 4, 5,
6 and 7, and the Monday NBA log section. Not yet: item 8 (confidence
recalibration — proposal and the 150-pick gate follow after the 2:30–3:30
window) and the website card footnote (frontend source changed, Vercel
deploy pending). Item 9's reporting is in the Monday section; no change to
the combo bar is proposed until regular-season combos have graded.

### Entry 20, item 8 — confidence recalibration: the PROPOSAL and the gate, `2026.10.16-confidence-fit` (built 2026-10-16, 14:00–14:20 ET)

**What the record says (137 graded preseason picks on 2026-10-16):**
confidence occupies two bands and neither separates — 60-64 hits 59 %
(n=58), 70-74 hits 58 % (n=79). Points 45-29 (61 %), PRA 18-24 (43 %),
Rebounds 8-1, Assists 6-1, Threes 3-2. The additive formula's maximum is
77 (sample 55 + minutes 8 + recency 5 + opponent 7 + usage 4, bonuses
capped at +15) and the preseason ceiling pins the rest at 70; the number
measures how much data stood behind a pick, not how often such picks cash.

**The proposal (`backend/nba/calibration.py`):** confidence becomes the
fitted probability that the play cashes, on the 0-100 scale the cards
print — a ridge-regularised logistic regression of the graded result on
four inputs the pick already stores: the edge-to-variance ratio
(`evr_scaled`), the additive component total (`confidence_raw_total`, the
old number's data-quality content), whether the prop is a combo, and the
player's minutes coefficient of variation. The ceiling goes away in both
directions: a 2-sigma edge on a stable starter scores what such plays have
cashed, a knife-edge PRA scores what those have. Reported beside the
coefficients every Monday: the calibration table (predicted vs observed by
decile), Brier, log loss, AUC and the base rate.

**The gate (operator: "once there are 150 graded picks, apply it"):** the
Monday job refits on the record and stores the fit on the backend
(`/api/nba/calibration`, service token). The projector applies it only
when the fit was made on at least 150 graded REGULAR-SEASON picks of the
rebuilt engine (model versions from `2026.10.16-availability` on) — the
preseason is a different population (exhibition minutes, no recency term)
and is fitted only as an illustration, never applied. Until the gate
opens the old number posts, `confidence_raw` and the fit's inputs ride on
every pick, and the Monday log prints the proposal with its sample count
against 150. `NBA_CALIBRATION=off` disables the apply path; `force` opens
it below the gate for research. The tag `2026.10.16-confidence-fit` is in
effect only while the fit is applied, so `confidence_prev` keeps the old
number.

**The illustrative preseason fit (137 picks), for the record:** intercept
0.41; coefficients evr −0.08, component total +0.55, combo −0.77, minutes
cv −1.03; AUC 0.646, Brier 0.230, log loss 0.652, base rate 58.4 %.
Predicted 40-49 % band: 42 picks, observed 42.9 %; predicted 60-69 %: 92
picks, observed 66.3 %. In preseason the edge carries no signal and the
combo flag and minutes volatility carry it all — consistent with PRA
18-24 — which is exactly why the preseason fit is not the one that gets
applied. Local checks (13) pass: the preseason fit is never eligible, a
200-pick synthetic regular-season record with a real edge signal fits
eligible with a positive edge coefficient and a negative combo one, a
2-sigma single scores 77 against 33 for a knife-edge combo under that fit,
and the off switch holds. A research scan on the build (14:00 ET) priced
the same 54 qualified rows with every confidence unchanged (gate closed)
and no error on the missing fit (one logged 404 until the backend carried
the endpoint).

**Deployed:** backend 14:02 ET (deployment c5bb5514, startup clean); bot
14:05 ET, live 14:08 ET with the banner "NBA model version
2026.10.16-confidence-fit (previous 2026.10.16-teammate-history)". The fit
itself is first stored by the Monday 09:30 ET job on 2026-10-19 (or on
demand); nothing is applied until 150 regular-season picks have graded.

**All nine items shipped on 2026-10-16 by 14:08 ET**, every one before the
2:30–3:30 window; the 3:00 PM ET rescan is the first NBA post under the
rebuild. The Monday weekly task (scheduled 09:50 ET, 2026-10-19) was
extended to read and report the NBA section and the calibration lines.

**First watched slate (tracker, evening of 2026-10-16):** reads every 10
minutes from 5:00 PM; real changes caught included Dejounte Murray and
Dereck Lively II questionable → out (6:40 PM) and Anthony Edwards available
→ out (6:50 PM); three admin-channel alerts (5:45, 6:40, 6:50 PM) covering
7, 1 and 3 posted plays; the 30-minute lineup read found no published
lineup on ESPN for any game, as the brief allowed. One refinement shipped
the same evening (bot redeployed ~7:05 PM): an ESPN entry edit that moves
nobody across a line (a new comment, a moved return date — "available →
available", a third of the changes seen) is now stored as kind `updated`
and never alerts; `tracker.material()` decides what alerts. The backend's
copy of tracker.py (unused there) updates at its next deploy.

### Entry 20, item 10 — the early season, `2026.10.16-early-season` (operator, 2026-10-16 evening)

**Why.** The operator saw preseason projections far from the line ("they
sit way too far away from the line ... even the admin alerts arent flipping
any leans"). The study (`docs/signals/nba-minutes-study-2026-10-16.md`)
found that skew is a preseason artefact — exhibition minutes trailing the
starters' ramp, amplified because the board posts the biggest gaps (posted
plays: our minutes 4.3 low, 162 of 175 UNDER, median 28 % below the line) —
and that the regular-season path is unbiased, BUT would post nothing until
about game 25: prior-season-only rows are held, a player needs 8
current-season games, and confidence cannot reach 60 below ~25 games.
Operator ruling, same evening: "i need an immediate fix i dont want to wait
until early december to start releasing nba to the public."

**What changed (`backend/nba/usage.py` `_early_usage`, `ratings.py`,
`confidence.py`):** for a player's first 30 games of a season, when he has
10+ games last season:
- **Minutes** = (n × current-season blend + 1 × last season's full-season
  mean) / (n + 1); last season dropped for a player who changed team, who
  is therefore priced from his first game with the new team. Full-season
  mean, not the last 20: on a team's first three games it missed by 5.78 vs
  6.23 minutes (2025-26) and 4.91 vs 5.48 (2024-25).
- **Per-minute rates** = current-season rate shrunk toward last season's
  season-long rate, last season worth 6 games (points, fantasy), 8
  (rebounds, threes), 4 (assists), fitted on 2025-26's opening weeks.
- **Spread** from his last 20 games across both seasons; home/away splits
  from both seasons.
- The prior's weight fades to zero between games 20 and 30, then the
  standard path runs unchanged.
- **Team ratings** (defence, pace, team scoring for the market term): each
  team's figures are (n × this season + 10 × last season) / (n + 10) until
  30 games; the positional table reads last season until the current one
  has 15 games per team. Without this, opening week would have ranked
  defences on one game.
- **Confidence:** the sample-size score counts last season's games (faded
  with the blend), labelled "N game(s) this season + M last season"; a
  ceiling of 68 on a player's first game and 72 until 10 games; −4 for a
  team changer with under 5 games. Rookies and anyone under 10 games last
  season keep the standard rule (8 current-season games).
- Speed: `client.load` adds a normalised-name column once per frame, so a
  lookup no longer maps 26,000 names per call (the early path reads two
  seasons per projection). `_norm_name` no longer raises on a missing name.

**Verification (nothing posted):**
- Replay of 2025-26's first 20 games per team through the implemented code
  (every third player-game, 2,199): the old build priced nothing before game
  9; the new one priced 274 of 337 in games 1–3 (40 team changers held) and
  missed by 5.10 points, 2.01 rebounds, 1.40 assists, 0.95 threes; games
  4–8 4.47 / 1.81 / 1.31 / 0.87; games 9–20 4.50 / 1.90 / 1.36 / 0.85 —
  against 4.70 / 1.94 / 1.38 / 0.92 for the old build in games 9–20. Bias
  within ±0.4 everywhere.
- Opening night, 2026-10-20 (three games), on the real PrizePicks lines:
  114 lines priced, 22 team changers held; across ALL priced lines 51 OVER /
  63 UNDER, median signed gap to the line +0.7 %, typical gap 9.5 %
  (quartiles 3.2 / 9.5 / 13.9 %). 31 plays qualify at confidence 64–68 (23
  OVER, 8 UNDER — the largest disagreements, as qualifying rows always
  are). Under the previous build every one of these rows was held as
  "prior season only".
- 40 local checks and the earlier suites pass.

**Public surfaces:** regular-season NBA picks are not preseason, so from the
first regular-season board they publish to the website board, the app's
record and push notifications exactly as the code always intended for the
regular season (the Discord channels' visibility is the operator's
setting). Preseason stays Discord-only.

**Watch on the Monday log:** opening-game minutes ran ~0.6–1.1 minutes
below last season's mean in both replays (players' early rotations are
deeper); a small opener shrink is the next candidate if the live record
shows OVERs losing on minutes.

## Entry 21 — Player Total Games Won back on the PrizePicks board; board moved to 5 PM, rescan to 8 PM (operator, 2026-10-16 14:31 ET)

**Ruling (verbatim):** "can we unshadow player total games won only and
keep everything else the same for todays board — also push the board scan
to 5pm so we can backtest a little and the rescan to 8pm."

**What changed (bot environment, set 14:35 ET with --skip-deploys, bot
redeployed 14:36 ET):** `PTGW_ENABLED=true` (it had been unset, so the
code default of false held it in shadow since 2026-09-26, with the 9/29
re-enable never having reached the environment); `PICKS_GEN_HOUR=17`
(PrizePicks board 15:00 → 17:00), `PREWARM_HOUR=16` / `PREWARM_MINUTE=45`
(pre-warm 14:45 → 16:45), `EVENING_RESCAN_HOUR=20` (the daily evening
rescan 17:00 → 20:00, still max 3 plays at 60+). Nothing else moved:
Underdog posts 16:30 (pre-warm 15:45), Aces stay shadow on both books, the
prop caps, the ⭐ rules and every model switch are as they were.

**Stated assumption:** "today's board" is the PrizePicks board.
`SHADOW_PROPS_UNDERDOG=Aces,Player Total Games Won` keeps PTGW off the
Underdog list, where it graded 38.5 % (15-24) over 90 days; one env change
lifts it there too.

**Why the deploy ran inside the 14:30–15:30 window:** the window exists to
protect the 14:45 pre-warm and the 15:00 board, and the instruction was to
move exactly those. The container had to be replaced before 15:00 or the
old schedule would have posted the 3 PM board; `--force` was used for that
reason alone.

**Evidence on the record at the time (PrizePicks, A2 model):** PTGW 44-30
(59 %) over 90 days but 5-9 (36 %) over the last 30; Underdog 15-24
(38 %). The projection's correlation with the outcome is the lowest of any
prop (0.16, FREEZE_LOG 2026-09-29 note), and the book's line predicts the
outcome better than ours (MAE 3.46 vs 4.71). The 5 PM board is the first
PTGW post under the shared win probability model (`2026.10.14-shared-wp`);
its PTGW picks start that model's PTGW record from zero.

### Entry 21 — follow-up: opponent matching, and the Late Value maximum (operator, 2026-10-16 evening)

**Bug (not a model change).** The website showed Francesca Curmi Break Points
Won UNDER 5.5 at confidence 82 (Mallorca main draw, 4:00 AM ET on 10/17);
the 8 PM Late Value never saw it. The bot found a prop's opponent only by
searching his LAST name: "Ariana Geerlings Martinez" searched "martinez",
the search returned two other players, and the bot logged "skip (no
opponent match)". Basilashvili v Taro Daniel and Prozorova v Mayar Sherif
Ahmed Abdelaziz were dropped the same way. The website's pricer has always
taken the opponent from the player's scheduled match. **Fix
(`discord-bot/pick_of_day.py` `_scheduled_opponent`):** the bot now takes
the opponent of the player's scheduled match whenever the name search
finds nobody or someone else, provided the two names share a 3+-letter
token or match closely. Verified with a no-post rerun: Curmi BP UNDER 5.5
evaluates at 82 and qualifies.

**Operator, same evening:** "once this is fixed, resend out the late value
rescan with the new value rescan a maximum of 4 props." `EVENING_RESCAN_MAX=4`
set on the bot (standing, was 3); the corrected Late Value re-sent out of
schedule with `scripts/late_value_now.py` (the bot's own ranking and
filters; plays already in tonight's Late Value stay eligible so the list
can be re-sent whole; only plays not already in the record are logged).

## Entry 22 — Qualifying draws back on the tennis board (operator, 2026-10-17 09:12 ET)

**Ruling (verbatim):** "when did i rule out qualifying matches? that needs to
be lifted immediately."

**Where the skip came from.** It was never ruled on as such. On 2026-09-24
at 19:42 ET the operator replied "lets patch in a fix for this" to a
suggestion that Challenger and lower-tier matches lose badly (about 42 %).
What shipped (commit d77bb9e, 2026-09-26) was a skip of QUALIFYING DRAWS —
qualifying picks then stood 30-43 (41.1 %) — credited to the operator in
the code comment and never entered in this log. The Challenger premise was
later disproven (Challenger matches beat tour matches; the drag is the
top-30 rank band). The website's pricer never applied the skip, so
qualifying props showed there with high confidence and never reached
Discord: on 2026-10-16 the 5 PM board skipped 32 and the 8 PM Late Value 61
(Osaka 23, Ningbo 15, Brussels 12, Almaty 11 at 8 PM), Roman Safiullin's
Fantasy Score UNDER (Almaty qualifying) among them.

**Change:** `SKIP_QUALIFYING` defaults OFF in code and is set to 0 on the
bot (deployed 09:14 ET, live 09:16 ET). `SKIP_QUALIFYING=1` restores the
skip. Qualifying matches are still flagged to the backend so a Grand Slam
qualifier prices as best of three. **Verified (no-post dry run, 09:20 ET):**
0 qualifying skips; the one play qualifying on this morning's thin card is
Martin Damm Jr Fantasy Score UNDER 25.5 at 80 (Brussels qualifying).

**Also from the 10/16 review:** the recent-form check has not been a gate
since 2026-06-30 (commit 40a80bc), but its log line still said "excluding",
so Maja Chwalinska's BP UNDER 2.5 (over the line in 4 of her last 5) read
as excluded while it held the ⭐ (it lost). The wording now says "flagged
only"; making it a gate again is an operator decision. The star itself was
lost to the opponent-matching bug above (Entry 21 follow-up): Francesca
Curmi's BP at 82 would have led the card.

## Entry 23 — Break Points Won: the inputs now make sense, `2026.10.17-bp-data` (operator, 2026-10-17 evening)

**Rulings (verbatim, in order):** "also before the bot posts, look into why
jodar is posted as an under lean, when majority of books have him going
over" — "well the data needs to be looked into, jodar is one of the best
returners on tour at this moment, up and coming players recent history such
as jodar doesnt reflect his play level currently" — "fix everything now and
conduct the rescan and post after" — and, on how to judge it: "you're
comparing data to outcomes, the data needs to just make sense, even if data
makes sense it doesnt mean the play will always win."

So nothing here is justified by a win-loss record. Each change fixes an
input that contradicted the player's own numbers or the model's own
constants. The population level was then checked before deploying, so an
average player still projects where he did.

**The case.** Rafael Jodar, Break Points Won UNDER 2.5 against Alejandro
Davidovich Fokina (Shanghai, hard), the ⭐ of the 5 PM board at 71. His own
history implies 7.36 chances × 44.6% conversion ≈ 3.3 breaks a match, and he
averages 3.1 on hard (last five 3.4). The model's base was 2.03 and its
mixture mean 2.67, P(over) 0.49. Four things produced that:

1. **The opponent's serve was counted twice.** The pool was
   (0.5 × opponent's break points faced + 0.5 × Jodar's chances created) ×
   forward server factor. The forward factor (0.85 for a server holding
   over 80%) multiplied the opponent's own break points faced, which already
   *is* his serve quality. C4's own note says applying a serve adjustment on
   top of the actual bp_faced double-counts it. A strong server was
   discounted twice and a weak one inflated twice.
2. **Return quality was computed and thrown away.** The opponent's break
   points faced is a history against *average* returners. C2 (1.229 for
   Jodar, 27.1% return games won against a 20% tour average) is the fit
   built for exactly that half: actual / server-side prediction = 1.006 +
   0.646 × (returner ratio − 1), over 8,112 observations. Since 2026-09-29
   (BP_C2_STRENGTH 0) it was applied nowhere. Turning it off was right at the
   time, because it was multiplying the whole pool, including the returner's
   own creation half. It just never came back for the half it was fitted for.
3. **ATP conversion was capped at 40%.** That is below the model's own ATP
   average for this data (ATP_TOUR_AVERAGES bp_converted_pct 43.0) and below
   the 45% the same function gives a player with no conversion data. The
   cap's 50 → 45 → 40 steps were "worked backwards from known market prices",
   so the model was fitted to the book. On tonight's board 19 of 25 ATP
   players sat on the cap: all of them read as the same 40%.
4. **A coin flip published at 71.** BP confidence is 0.5 × P(side) + 0.5 ×
   the evidence composite. Jodar's composite was 91 (deep sample, recent form
   aligned) on a P(side) of 0.51. Deep data says the inputs are well
   measured, not that the side is likely. The backend already flagged it
   (`bp_knife_edge`) and nothing used the flag.

**Changes (Break Points Won mode only; Player Total Games Won, which reuses
the chain for its breaks component, is untouched, and so is every other
prop):**

- **Symmetric pool** (`BP_C1_SYMMETRIC`, default on). Each side's history
  is adjusted for the other side once: pool = 0.5 × srv × C2 + 0.5 × gen ×
  fwd. C2 is then not applied again in the base, whatever BP_C2_STRENGTH says.
  An average returner against an average server is unchanged. Jodar: 5.10 →
  6.08 chances. The log5 read of the same inputs is 6.2.
- **Relative ATP conversion** (`BP_ATP_CONV_RELATIVE`, default on). The
  player's rate relative to the tour average in our data, carried to the
  tour's real level: rate × 40 / 43, ceiling 50 (the original cap and the
  comment's elite figure). A player with no conversion data gets 40 itself.
  WTA keeps its 52 cap, which bound no average player; it is a sanity
  ceiling there, not a flattening.
- **Coin-flip zone** (`BP_KNIFE_PENALTY`, default 10). When the mixture
  itself reads 0.45 ≤ P(over) ≤ 0.55, confidence −10 and `bp_coin_flip`
  set. This is the same −10 Player Total Games Won takes in its coin-flip
  zone. Applied in the backend so the website, the app and Discord agree.
- **The component trace** multiplied by C2 twice: the trace helper already
  returns the running product, and the next line multiplied again. Since
  9/29 the breakdown showed C2 squared on a chain that applied none of it
  (1.51× for Jodar). It now multiplies by what the base applied, once.
- **Board pricer.** Saved Break Points rows priced under an older model are
  re-priced on restore instead of shown for up to two hours. Rows now carry
  `model_version`.
- `MODEL_VERSION` → `2026.10.17-bp-data`.

**Population check before deploying (tonight's board, 50 matchups, each
priced once through /api/prop/calculate under the old model, sequential;
the backend's own mixture re-run locally reproduced the published P(over)
within 0.007):**

| Tour | Matchups | Mean base, old | Mean base, new | Change |
|---|---|---|---|---|
| ATP | 25 | 2.313 | 2.370 | +2.5% |
| WTA | 25 | 4.475 | 4.386 | −2.0% |

The level holds. What moves is who is who. Weak returners facing weak
servers come down: Tallon Griekspoor (C2 0.77) 3.40 → 2.75, Laura Samson
(C2 0.80) 5.40 → 4.51, Sofia Kenin (C2 0.74) 4.23 → 3.67. Strong returners
facing strong servers go up: Jodar 2.66 → 3.11, Ilia Simakin (C2 1.33)
1.82 → 2.17. Jodar's 2.5 line moves to OVER at P(over) 0.54. That is still
the coin-flip zone, so it is flagged and cannot carry the ⭐.

**Not changed, and why.**
- **Recency.** The chance and conversion averages are opponent-quality
  weighted, not recency weighted, over the newest stat-rich matches. For
  Jodar the gap between that window and his current level is small (last five
  3.4 against a 3.1 surface average). The large gap was the model cutting his
  own numbers, which is what this entry fixes. A recency weighting would
  change every player's inputs and needs its own ruling and check.
- **The momentum term (C7)** already used the opponent's raw conversion with
  no cap. It is left as it was.
- **The WTA cap (52)** binds on a few players with very high rates. It is a
  noise ceiling and was not fitted to the market.

**Reverting:** `BP_C1_SYMMETRIC=0`, `BP_ATP_CONV_RELATIVE=0`,
`BP_KNIFE_PENALTY=0` on the backend restore each part exactly.
`BP_C2_STRENGTH` keeps its old meaning once the symmetric pool is off.

**The 10/18 board.** The 5 PM picks (ids 1641–1648) were excluded with
scripts/exclude_picks.py before this. The replacement board is posted
through the bot's own poster (scripts/tennis_board_now.py) on this model,
ahead of the 8 PM Late Value.

### Entry 23 — follow-up: Ariana Geerlings Martinez (operator, 2026-10-17 18:25 ET)

**Ruling (verbatim):** "geerling has 2 last names which may be causing
issues, geerling should be the pick of the day in this instance."

Her Break Points UNDER 4.5 against Laura Samson (Mallorca, clay) showed 76
on the website and never reached Discord. There were two causes, one behind
the other:

1. **Compound surname, player side.** The bot searched only the last word
   ("martinez"), got two other players back and logged "no player match".
   The 10/16 fix (Entry 21 follow-up) took a compound-surname OPPONENT from
   the scheduled match, but nothing covered her as the PLAYER. `_resolve`
   still tries the last word first, so every ordinary name resolves as
   before. When nothing clears the bar it widens to the full name, then to
   each other surname word; the backend pricer already searches the full
   name. Logged as "POD player resolved on a wider search".
2. **The contradiction guard was on the ATP's scale.** Once she resolved,
   the backend suspended the play as "contradiction: 4.0 breaks at win prob
   27%". The test (≥ 4 breaks for a < 35% player) is an inversion on the ATP,
   where the fitted lose-in-3 mean is 1.66. On the WTA the same fit's
   lose-in-3 mean is 4.32, so a WTA underdog breaking four times is the
   ordinary case. Its own comment says A2 "should make it unreachable", and
   that only holds for the ATP. The line is now scaled by the tour's
   population base, `bp_contradiction_line`: ATP 4.0 (unchanged), WTA 7.9,
   best of five 6.4.

With both fixed, the bot's own selection puts her on the card, and the
one-per-match rule keeps her 76 over Samson's 67 in the same match.

**Posted 18:45 ET** (scripts/tennis_board_now.py --post, the bot's own
poster). Backend deployed 18:16 and 18:35 ET, bot 18:47 ET (live 18:49,
courts refreshed: 119). Every pick is stamped `2026.10.17-bp-data`:

| id | Play | Confidence | P(side) |
|---|---|---|---|
| 1649 ⭐ | Ariana Geerlings Martinez, Break Points Won UNDER 4.5 | 76 | 0.58 |
| 1650 | Otto Virtanen, Fantasy Score UNDER 22.0 (Lyon qualifying) | 70 | 0.94 |
| 1651 | Nishesh Basavareddy, Fantasy Score UNDER 23.5 (Brussels qualifying) | 70 | 0.95 |
| 1652 | Leyre Romero Gormaz, Break Points Won OVER 3.5 | 65 | 0.62 |
| 1653 | Bianca Andreescu, Break Points Won OVER 4.5 | 63 | 0.67 |

The Baseline 3x slip is Virtanen + Basavareddy. Jodar's 2.5 now reads OVER at
50: P(over) 0.54, −10 in the coin-flip zone, and −11 from the existing
outcome-reliance rule, because the OVER rests on him winning a match he is
59% to win. So he is off the card. Alycia Parks (Double Faults 77) was
already open from an earlier list.

## Entry 24 — Lyon's October edition is indoor hard; Sofascore says clay (operator, 2026-10-18 05:05 ET)

**Report (verbatim):** "lyon open was parsed as a clay court for otto, hes
playing on an indoor hard court."

**Where "clay" came from.** Not our parsing. Sofascore publishes
groundType "Red clay" for the match itself (event 17352248, Virtanen v
Sachko, "Lyon, France, Qualifying") and for its unique tournament (id 2498,
"Lyon", tennisPoints 250). That is the May clay ATP 250's listing, kept by
the unique tournament when the 2026 edition moved to an October indoor hard
court. The schedule lookup read that field, so the keyword fallback (which
also files "lyon" as clay) was never reached. Indoor was not stated, and
"lyon" is not on the indoor list, so the match was also priced outdoors. The
court resolved to the clay "Lyon" at pace 26.

**Effect on the 10/18 board.** Otto Virtanen, Fantasy Score UNDER 22.0
(id 1650, also a leg of the Baseline 3x), was priced on that:

| Priced on | Projection | P(over 22.0) | Confidence |
|---|---|---|---|
| Clay, as posted | 14.0 UNDER | 0.07 | 70 |
| Hard | 22.0 OVER | 0.51 | 51 |

On the right surface it is a coin flip, not a play. Every Lyon prop on the
board (qualifying, and the main draw to come) was being priced on clay.

**Change (data, not the model; MODEL_VERSION unchanged).**
`constants.EDITION_GROUND_OVERRIDES` corrects a tournament edition
Sofascore files on the wrong ground. It is keyed on the unique tournament
and a date window, so Lyon from 2026-09-01 to 2026-12-31 is indoor hard and
Lyon's real clay history is untouched. An entry beats the feed, as the
Davis Cup tie override already does. Read by:
- the surface and indoor inference in the live Sofascore client, before
  groundType, so the schedule lookup now says Hard and indoor. The bot
  already passes that indoor flag on;
- the name-based indoor check (`is_indoor_court`) that the website's board
  pricer relies on, so Discord and the website agree;
- the older fallback module's surface guess;
- the board pricer's restore, so saved Lyon rows priced on clay are
  re-priced, not shown.

The court has no measured pace for its indoor hard setup, so it prices at
the generic hard pace (36) plus the indoor adjustment, the same treatment as
any unlisted indoor venue. No pace number is invented.

## Entry 25 — Audit, part 1: plays that never reached Discord, and grading (operator, 2026-10-18 05:25 ET)

**Ruling (verbatim):** "there have been far too many bugs that surfaced
overnight, look for everything, bad code writing, anything that goes against
tennis logic etc, we have been on a decline the last few days its
unacceptable."

Six read-only reviews covered surfaces and courts, Break Points, the games
props and Fantasy Score, Aces, Double Faults and confidence, the bot's
selection and posting, and grading and caching. They returned about 80
findings. This entry is the selection and grading half. Entry 26 is the model.
What was not changed is listed at the end of Entry 26.

**Selection — already-posted plays held the caps (bot, deployed 05:58 ET).**
Every list ranked, deduped and capped the full board, and only then dropped
plays already posted or open. Those plays took the per-player, per-match and
per-prop slots on the way through.
- The 10/17 8 PM Late Value scored 26 qualifiers. The 2-per-prop cap kept
  Virtanen's and Basavareddy's Fantasy Scores (already posted) and Parks'
  Double Faults (already open). It dropped 12 Fantasy Scores and 3 Double
  Faults, including Roman Safiullin U23.5 at 70, then logged "0 of 0
  candidate(s)" and posted nothing.
- The 18:45 board lost Kamilla Rakhimova's Double Faults (74) the same way.
- Replayed locally through the real `_rank_board`: the old order gives an
  empty Late Value. The new order gives Rakhimova DF, Safiullin FS and Herbert
  FS, with Double Faults held to one.

Open and posted plays now leave before the dedupe and caps
(`_rank_board(exclude=, exclude_matches=)`, `is_open_play`,
`_open_play_filters`), on every list: the board, the Underdog board, the
Late Value, the second wave and the extension. The old after-the-fact
filters stay as backstops, on the same keys.
- **Opponent-aware keys.** An open pick on today's match no longer hides the
  same prop on the player's next round. A rain-delayed match keeps its
  opponent and stays blocked.
- **One play per match across the day's lists.** This is what the
  one-per-match rule already did by accident.
- **Book precedence restored (`CROSS_BOOK_BLOCKS_PRIZEPICKS`, default off).**
  The open-play rule ignored the book. It was written when PrizePicks posted
  first, so it only ever stopped Underdog repeating a PrizePicks play. Since
  10/16 Underdog posts at 16:30 and PrizePicks at 17:00, and the rule stripped
  the PrizePicks board of whatever Underdog had posted half an hour earlier
  (Parks DF 77 on 10/17). PrizePicks lists are no longer blocked by Underdog
  plays. Underdog lists are still blocked by both books. Setting it to 1
  restores the old behaviour. **Operator decision:** say if the same play
  should NOT appear on both books' boards.

**Names.** A name resolved only if 0.75 × full-name similarity + 0.25 ×
last-word similarity reached 0.80. These all failed:

| PrizePicks name | Sofascore name |
|---|---|
| Martin Damm | Martin Damm Jr |
| Zhang Zhizhen | Zhizhen Zhang |
| Mayar Sherif | Mayar Sherif Ahmed Abdelaziz |
| Roberto Bautista | Roberto Bautista Agut |

When every word of the shorter name, two or more words with suffixes dropped,
appears in the longer one, it now matches. "Xinyu Wang" v "Aoran Wang" still
fails. The scheduled-opponent check needs a shared SURNAME word: a shared
first name ("Alexander Bublik" v "Alexander Shevchenko") or a particle no
longer passes, and the ratio fallback needs 0.85.

**Other selection fixes.**
- `_rank_board` returned a bare None when the board could not be read. Every
  caller unpacks two values, so a failed PrizePicks fetch became an empty
  board, and the bot publicly posted "No qualifying plays today — nothing
  cleared our 60% board floor". It now returns `(None, False)`, nothing is
  posted, and the admin channel is told.
- The recap waits for the 3x legs too, per the 10/15 rule that recaps wait
  for every pick. A recap posted with a leg unsettled dropped the slip, and
  the duplicate guard never let it post again.
- The bot's PTGW coin-flip rule defers to the backend's `ptgw_coin_flip` flag
  when it is present (Entry 26).

**Grading (backend; the bot sends the pick's timestamp).**
- **Wrong match.** The grader took the newest finished match in the last 3
  days whose opponent shared a SURNAME, with no link to the pick's date.
  Probes: Etcheverry v F. Cerundolo graded W off a match v J.M. Cerundolo two
  days earlier; a Finals round-robin rematch graded before the final. Now the
  match must start after the pick was made (3h slack, `generated_at`), and
  the opponent must be the same person: same words, or same surname AND first
  initial.
- **Retirement with no stats.** The early-finish flag was set only when
  Sofascore had stats, so a no-stats retirement graded as a finished match.
  Total Games UNDER 21.5 was a W on 12 games at 6-3 2-1 retired; PrizePicks
  DNPs it. The flag is now set on every record from the status code and the
  score shape, and the grader also reads it from the score line of records
  cached before this.
- **Winner.** The winner is now Sofascore's winnerCode, not the set count. A
  player who retires while ahead on sets used to be marked the winner.
- **Fantasy Score retirements.** The old code called a retiree's score
  final. PrizePicks credits the remaining games to the winner, which
  adds -1 per game and -3 per set to the retiree. The partial score is
  therefore a bound: the winner ends at least that high, the retiree at most.
  A pick is graded only where that bound settles it; otherwise NEEDS REVIEW.
- **Void name test.** The walkover check matched a substring, so "li" (Ann
  Li) inside "kalinskaya" voided an unplayed pick. It now matches whole words.
- **Slam qualifying Fantasy Score.** It was scored as best of five (a 2-0 win
  as 3 sets won and −1 lost). It is now best of three.

Verified with network-free regression tests (`grade_fix_test.py` and
`bot_selection_test.py` in the session scratchpad). Every check passes.

## Entry 26 — Audit, part 2: the model (`2026.10.18-audit`, operator 2026-10-18)

Same ruling as Entry 25. Each change below is an env knob, so the previous
behaviour comes back without a code change.

**Break Points Won.**
- **C7 momentum leaves the mixture input (`BP_MIX_WITH_MOMENTUM`, default
  off).** The mixture scales base / `_BP_BASE_POP`, and that population figure
  is REAL breaks per match, break-backs included. C1 × C3 (chances ×
  conversion) is already real breaks. The 8/5 change added C7 (20–28% of the
  opponent's breaks) on top, which counted break-backs twice. Measured on 79
  live matchups (10/17):

  | Tour | Average scale with C7 | Average scale without C7 |
  |---|---|---|
  | ATP | 1.36 | 1.13 |
  | WTA | 1.25 | 1.10 |

  An exactly average player was being priced as a strong breaker, which
  matches the graded record's model mean running above actual. C7 stays in
  the payload for the breakdown.
- **Indoor and H2H now reach the probability.** Indoor ×0.96 and the H2H
  multiplier used to scale only the PUBLISHED fair line, after the mixture.
  P(over), the lean and the confidence never saw them: an indoor fair line of
  4.6 against a 4.5 line displayed 4.4 and still leaned OVER. They now apply
  to the mixture input, and the display step skips them so they are not
  applied twice.
- **The server half's returner factor uses the CAREER rate
  (`BP_C2_SERVER_CAREER`, default on).** FREEZE_LOG 23 applied the full C2
  to the opponent's break points faced. C2 compares a SURFACE return rate with
  an ALL-SURFACE tour average, and the server half is already the opponent's
  surface history, so clay counted twice: an exactly average ATP returner read
  1.169 on clay, +8.5% on the pool, and 0.752 on grass. The server half now
  takes only the fitted tour-relative piece (K 0.646, bounds 0.75–1.35),
  measured on the returner's career return-games-won.
- **Tennis Abstract's `bp_conv_pct` is gone.** It was 100 − the player's own
  break points SAVED on serve, which is the opponent's conversion on his
  serve, not his return conversion. It fed 35% of C3, 40% of the blended
  conversion and two fallbacks, so big servers were marked down for serving
  well. It is now None at every source.
- **The composite is held to its DATA ceiling before the 50/50 blend.** Only
  the 95 was applied, so a shallow (84), fallback (75) or thin (65) composite
  entered at full strength.
- **The coin-flip penalty is tapered.** The FREEZE_LOG 23 step put 10 points
  between P(side) 0.550 and 0.551. It is now the full −10 within 0.02 of 0.50,
  linear to 0 at 0.07 (`coin_flip_penalty`).

**Fantasy Score — a divergent play is held below the board floor
(`FS_DIVERGENT_CONF_CAP` 55).** When the model and the book disagree on the
OUTCOME BAND, the guard writes "verify inputs" and calls the large P(over)
"presumed model error". It then capped at 70, the board floor's +10 and
exactly the 3x floor. On 10/18 it was right: Virtanen's FS U22.0 diverged
because Lyon was priced as clay (Entry 24), and the 70 put it on the board
and in the 3x. The no-moneyline cap (70) is a separate rule and is
unchanged. Fantasy Score's break-points term also now gets the match's
shared win probability (`_mwp`, FREEZE_LOG 18). It was the one call left on
the model's own read.

**Player Total Games Won.**
- **Its scenario probabilities no longer take their 3-set LEVEL from the
  Total Games projection (`PTGW_P3_FROM_TOTAL`, default off).** Inverting a
  mismatch's total against the population two-set mean drove both three-set
  legs to the 0.12 floor. At ATP p 0.80, P(over 12.5) went from 0.568 to
  0.479 and the lean flipped. That projection also carries the input faults
  below. Fantasy Score and Break Points never coupled, so one match now has
  one set of scenario probabilities.
- **The coin-flip rule moves to the backend as a flag only.** PTGW confidence
  IS 100·P(side). The rebuild log says "80% now literally means the side hits
  80% of the time", so a coin flip already scores about 50. The bot's extra
  −10 on |rounded fair line − line| ≤ 0.7 docked 70% sides and spared 50%
  ones, and the website never ran it. `ptgw_coin_flip` is reported and the
  bot defers to it.

**Total Games — the request's resolved pace.** It looked up COURT_CPR with
the raw court string. Any venue named differently from the table ("Lisbon,
Portugal", most clay Challengers and WTA 125s) fell to the neutral 35 and lost
the slow-clay +0.4 games/set, while Aces and Break Points on the same request
used 26. It now takes `cpr_override` from the request, or resolves with the
surface rule and generic surface pace. This also sets match length for PTGW
and Fantasy Score.

**Total Games — the hold measure the fit was built on
(`TG_HOLD_GAMES_INPUT`, default on).** `_GPS_FIT` was fitted on the in-match
combined HOLD: service GAMES won, ATP mean 79.9%, WTA 64.5%. It was fed
first-serve POINTS won (about 72–75) and, at 70% weight, Tennis Abstract
service POINTS won (about 0.64). Every match read as low-hold. ATP came out
at 9.31–9.62 games a set where the right input gives 9.87, which is 0.6–1.3
games a match short. It is now Sofascore's `service_games_won_pct`, with
points converted by the iid game model when that is missing. Synthetic check
at an even ATP match: 23.3 → 24.2 total games, 9.5 → 9.9 a set; WTA 22.8 →
22.9. Player Total Games Won's displayed number is rescaled onto this total,
so it moves with it. That is how the 72% favourite Dino Prizmic displayed
"10.0 OVER 12.5" between the two deploys.

**Website pricer.**
- It checks that the scheduled opponent is the row's opponent. The context
  is cached for 2h, so right after a match it priced the next round against
  the opponent just beaten.
- It takes the scheduled match's own tournament before the slate join, which
  can hand a player a namesake's event.
- It sends Sofascore's indoor flag, as the bot does. The website priced
  Brest, Bergamo, Helsinki, Metz and similar events outdoors.
- Saved rows from an older MODEL_VERSION are re-priced for every prop, not
  just Break Points.

## Entry 27 — Audit, part 3: data plumbing (operator, 2026-10-18; data fixes, MODEL_VERSION unchanged)

Same ruling as Entry 25.

- **Moneyline cache, per opponent.** `opponent_matches` was cached from the
  first caller's opponent, so one /prop against the wrong opponent cached
  False and every board projection for that player lost its market anchor for
  the hour. The event's real opponent is cached and the match is recomputed on
  every call.
- **H2H surface filter on the event's ground type.** It used the tournament
  NAME keyword guess, which is wrong for hundreds of real venues (Queen's is
  "London, Great Britain", Guadalajara WTA is hard). A hard-court H2H took in
  grass and clay meetings, and H2H carries 35% of Total Games, 30% of Double
  Faults and 20% of Aces.
- **Surface keywords match whole words.** "halle" is inside "challenger", and
  grass is checked first, so every Challenger without a ground type read as
  GRASS. "rio" matched Centurion, "lima" Limassol, "porto" Portorož, "fes"
  "professional". Fixed in both the live client and the older fallback module.
- **Court names.**
  - "French Open, Paris, France" resolves to Roland Garros (it was generic
    clay 26 and outside GRAND_SLAMS, so ATP main draws priced best of three).
  - The Tour Finals in Turin and Riyadh resolve to their pace keys (they fell
    to generic 36).
  - A wildcard or playoff event is no longer resolved to the Slam it is named
    after.
  - A canonical court key filed under another surface falls to the generic
    surface pace instead of skipping the surface rule.
- **Projection cache key.** It now includes the player ranks, which feed the
  win probability, and `debug`, so a member can never be served a cached
  answer carrying the admin-only component trace.
- **The grader resolves compound surnames.** `features.resolve_player`
  searched only the last word, the bot's old bug (Entry 23). The 10/18 star,
  Ariana Geerlings Martinez BP U4.5 (id 1649), returned "player not resolved"
  and would never have graded itself. It now searches the last word first,
  then the full name and the other surname words, and accepts the same words
  in any order.
- **The resolver stops refetching matches that have not been played.** Every
  pending pick on a match still to come forced a full-career Sofascore refetch
  on every 2-hour pass, several rows per player. That is the burst pattern
  behind the 403 waves. When the player's scheduled match against that
  opponent has not started, or started under 2h ago (the hourly-cached
  schedule says so), it now returns "match not finished yet" without
  refetching.
- **Website pricer name lookup.** It no longer takes the first search hit when
  no name matches exactly ("Zhang Zhizhen" took an unrelated WTA id). It
  needs the same words, or the same surname and first initial. A failed lookup
  is retried after 6h, not held for 7 days.

### Audit 10/18 — open items (not changed)

**Need an operator ruling** (each contradicts tennis logic or the data, but is
a documented rule or a product choice):
1. **PTGW structural guards.** Guard 1 caps an UNDER at P(lose) for lines of
   11.5 and above. Guard 2 blocks ANY UNDER for a player over 40% to win. Both
   rest on "a BO3 winner wins at least 12 games", which only settles an 11.5
   line. On 12.5 and above, a 6-4 6-3 winner is UNDER. On 10/18, Guard 2 forced
   seven 12.5 UNDERs to 25 and Guard 1 held three below their probability
   (Bertola 77 → 71). Recommended: apply both only at the winner's-floor line
   (11.5 best of three, 17.5 best of five).
2. **BP outcome-reliance penalty.** It docks nearly every OVER (−9 to −12) and
   never an UNDER, because breaks naturally rise when a player wins.
   Recommended: remove it for Break Points Won or make it symmetric. (It never
   fires for PTGW: it reads `bp_over_contrib`.)
3. **Cross-book precedence** (`CROSS_BOOK_BLOCKS_PRIZEPICKS`, Entry 25).
   Should the same play be allowed on both books' boards?
4. **Raducanu.** She has been hard-coded out of every PrizePicks list since
   6/28 (`_POD_EXCLUDE`), with no FREEZE_LOG ruling. The comment says star
   only, and it is not applied on Underdog. Keep, narrow or remove?
5. **Bias correction** (`database.prop_bias`).
   - It measures against the CORRECTED projection, so it settles at half the
     true bias.
   - It pools model versions, against the 10/15 rule.
   - It is measured only on posted picks, which are selected for edge, so
     regression to the mean overstates the bias.
   - Fixing only the first point would double Double Faults' correction to the
     2.5 clamp.
   Recommended: recalibrate on every priced board row, per version.
6. **No-moneyline win probability.** It uses the raw (compressed) model. The
   decompression fit behind the alternative is 10 matches.
7. **Break Points Saved ranks savers backwards.** Saves grow as save% / (1 −
   save%), and the chain it starts from is the old non-BP-mode one. It is not
   on today's boards. Shadow it until rebuilt?
8. **BP ⭐ floor 65 against the board floor 60** leaves a 60–64 band of plays
   that are on the card but barred from the ⭐.
9. **Underdog picks are graded on PrizePicks' retirement rules.** The grader
   receives no book.

**Deferred** (real, ranked roughly by live impact):
- **Break Points.** `TOUR_AVG_BY_SURFACE` break points faced run about 50% high
  and set C1's floor and small-sample target. The forward factor and the
  quality weights use ATP hold cut-offs for the WTA too, stacking up to 1.31.
  The best-of-five base population needs a refit (3.2 against 3.68).
  `_count_sf` cuts the low-scale tail. The low-volume penalty is on the ATP
  scale.
- **Fantasy Score.**
  - A negative games margin pushes the straight-sets win to +2, and the
    favourite floor has a cliff at 0.70.
  - The breakability scale targets +4.0 against a fitted 5.38.
  - The break term still runs on the old non-BP chain.
  - Aces and DF are at full value in every scenario.
  - The display is the median.
- **PTGW.** The straight-sets winner's games use a Normal; the exact
  three-point law is needed for 12.5 and pushes.
- **Aces and Double Faults** (Aces shadow-only).
  - Surface is counted up to three times.
  - The per-set aces-conceded path is dead.
  - The game-spread factor double-counts hold.
  - H2H counts meetings with no stat and mixes best-of-five.
  - Best-of-five Tennis Abstract DF points are per set.
  - WTA sets per match is 2.20 in one place and 2.30 elsewhere.
  - The ace big-edge cap is the same for both tours.
- **Venues.** Davis Cup indoor ties price outdoors. Bogotá, Quito and
  Querétaro altitude are missing. The "this event" blend has no date window.
  The live ST pace lookup drops surface and tour.
- **Website and iOS** (not the website pricer, which is fixed). The Project
  tabs send no indoor or qualifying flag. project.js takes the court from the
  slate join. The court pickers lack the fall venues. The tab auto-runs before
  the surface check lands.
- **Bot.**
  - The 80+ multi-prop exception can hand the ⭐ to a weaker BP.
  - Caps run after the one-per-match pass.
  - The 3x is logged before it is sent.
  - The next-match lookup has no retry.
  - The Underdog PTGW shadow is never logged.
  - The line monitor drops 3x legs and compares UTC with ET dates.
  - Several code defaults (board 22:00, floor 65, PTGW off, Underdog shadow
    set) would silently take over if a Railway variable were lost.
- **Grading.** 3x slips are grouped by UTC date while the recap uses the ET
  slate date.

## Entry 28 — Audit, part 4: what did not make sense is fixed (`2026.10.18-audit`, operator 2026-10-18 07:07 ET)

> "if it doesn't make sense to everything i taught you fix it"

Applied to every open ruling and deferred finding in Entry 27. Each was judged
on the operator's rules, not on wins and losses:
- the inputs must make sense;
- tennis logic;
- a projection is never fitted to the book;
- no population filter without the operator's words;
- never pool across model versions;
- mirror the existing pattern.

Most model changes are env knobs, so the old behaviour comes back without a
code change. MODEL_VERSION stays `2026.10.18-audit`. Nothing was logged under
it before these shipped, so today's 16:30 Underdog and 17:00 PrizePicks boards
are its first picks.

Deploys:
- backend 107a909f, live 11:52 ET;
- bot 53c931fb, 11:56 ET;
- website baseline-b36gc53pw, 12:12 ET (baselineev.com, www and
  baselineev.vercel.app repointed by hand);
- bot 2c77b700, 12:34 ET (the Raducanu restore, item 4).

No-post dry run at 12:20 ET, on a Sunday-midday board with 17 props scored:
one play (Krueger Double Faults OVER 4.5, confidence 74), no ⭐, no 3x. The
thin-slate rule fired. The Monday card fills in before the boards.

**Entry 27's rulings, settled.**
1. **The Player Total Games Won guards are line-aware.** Both rest on "a
   best-of-three winner wins at least 12 games" (18 in best of five). That
   settles every line BELOW the floor (11.5, 10.5, 9.5) and none above it: on
   12.5 a 6-4 6-3 winner finishes UNDER. Both guards now apply only below the
   winner's floor. They used to run on 11.5 and up, where they are false for
   every line but 11.5, and skip 10.5 and 9.5, where they are strongest.
2. **The outcome-reliance penalty is off** (`OUTCOME_RELIANCE_ENABLED`).
   Breaks and games won rise when a player wins, so an OVER's share of
   P(over) from the win scenarios always runs ahead of P(win), and an UNDER's
   never does. Every Break Points OVER took −9 to −12 and every UNDER 0. The
   mixture already weights each scenario by the win probability, so the
   penalty counted it twice.
3. **Cross-book precedence stays as Entry 25 left it:** each book's board
   stands on its own. PrizePicks was losing its best plays because Underdog
   had posted them first. `CROSS_BOOK_BLOCKS_PRIZEPICKS` restores the
   blocking.
4. **Raducanu stays excluded, as requested.** The 6/28 commit (037deff) says
   "Raducanu is excluded per request". That is an operator decision, not a
   defect. This batch's first bot deploy emptied the list and moved the check
   to the ⭐; that was reverted at 12:34 ET. She is off the PrizePicks list,
   and Underdog is untouched, exactly as since 6/28. The scope is still the
   operator's to rule (open item 1 below).
5. **Bias correction, per model version and on the raw projection**
   (`PROP_BIAS_SAME_VERSION`).
   - The 10/15 rule applies: a correction measured on another model's picks
     is not a fact about this one.
   - The error is measured against the raw projection: the stored value
     minus the correction applied at the time. It no longer settles at half
     the bias.
   - Live effect: no prop is corrected until it has 25 graded picks under
     `2026.10.18-audit`. The pooled rule would have added +0.48 to Total
     Games and +0.45 to Double Faults (Aces is shadow).
   - Nearly all of that history is `2026.07.23-bp-a2` (Total Games 257 of
     262, Double Faults 133 of 135). That is the model whose Total Games
     hold-unit mismatch Entry 26 fixed.
   - The number is mostly selection. The error flips sign with the lean:
     picks are chosen where the projection is far from the line, and the
     actuals regress toward it.

     | Prop | OVER picks, actual − projection | UNDER picks | Pooled |
     |---|---|---|---|
     | Aces | −2.81 (90) | +2.05 (22) | −1.85 |
     | Total Games | −1.23 (172) | +3.75 (90) | +0.48 |
     | Double Faults | −0.94 (78) | +2.35 (57) | +0.45 |

     When the new version reaches 25, its estimate will carry the same
     selection (open item 2 below).
6. **Win-probability decompression is off** (`WINPROB_DECOMPRESS`, default 0).
   - Refit on 311 matches, the model-on-market line is 0.178 + 0.610 ×
     market (R² 0.60).
   - Inverting that line is the wrong correction. Regressing a noisy reading
     on the market shrinks the slope by the noise, and dividing by the slope
     puts the noise back in.
   - The right question is what a model reading implies. That is the other
     regression: market = 0.050 + 0.988 × model, a slope of 1, so the model
     is already on the market's scale.
   - The decompression turned 0.60 into 0.736 (the data says 0.644) and 0.70
     into 0.952 (0.742). It pushed every mixture prop further from a coin
     flip than the evidence supports.
   - With no moneyline, the raw model is therefore the right input.
7. **The Break Points Saved anchor uses the C1–C6 base** (`BPS_ANCHOR_BASE`).
   - The full chain added C7, which counts break-backs twice, and the C8
     format scale. Break Points Saved scales by expected sets itself, so
     match length counted twice too.
   - Every anchor error is multiplied by save/(1 − save), about 2.6 for a 72%
     saver. That is how a server whose own history is 2.9 saves projected
     5.7.
   - The save law itself is not rebuilt (open, below).
8. **The Break Points ⭐ floor of 65 against the board floor of 60 is
   consistent; no change.** The ⭐ is the headline, so its bars sit above the
   list floor (the Pick of the Day bar is 80; Break Points has its own ⭐
   floor of 65). Both values are now the code defaults too.
9. **Underdog picks grade on Underdog's rules.** The grader receives the book.
   On Underdog, a market that does not reach its natural end is VOID unless it
   was already decided. PrizePicks' rules are unchanged. Sources: Underdog's
   "Pick'em Scoring - Tennis"
   (help.underdogsports.com/en/articles/11071477-pick-em-scoring-tennis) and
   "Pick'em Scoring"
   (help.underdogsports.com/en/collections/15347112-pick-em-scoring).

**Deferred items fixed.**
- **Break Points.**
  - **Tour break points faced per match, rescaled.**
    - ATP 9.8/8.2/7.1 → 6.3/5.3/4.6 (clay/hard/grass).
    - WTA 10.4/9.1/7.8 → 8.0/7.0/6.0.

    The old figures ran about 50% above the model's own all-surface constant
    (ATP 5.5, WTA 7.2). They set C1's floor and the target thin samples are
    pulled toward, so a big server facing 3.2 a match was floored to 4.1. The
    surface ratios are kept, and a 60/30/10 hard/clay/grass mix averages the
    constant.
  - **Server-quality cut-offs are tour-relative:** ATP 80/65 as before, WTA
    68/53. On the ATP cut-offs nearly every WTA server read as weak (×1.10
    chances, quality weight 0.7).
  - **Hold, rank and tiebreak rate count as one signal.** They are three
    proxies for the same server quality and compounded to as much as ×1.31 or
    ×0.70. Together they now stay inside the hold signal's own range,
    0.85–1.10.
  - **Best-of-five base population 3.68** (was 3.2). That is the
    probability-weighted mean of the refitted best-of-five buckets, the same
    definition as best of three's 2.01 / 3.96.
  - **Scenario sd scales with √(matchup scale)** (`BP_SD_SQRT_SCALE`),
    because a count's variance scales with its mean. Linear scaling collapsed
    a low-scale matchup to a near-binomial: at base 1.0, a straight-sets win
    allowed at most 2 breaks, and P(3 or more) came out 1e-16 against about
    5%.
  - **The low-volume penalty counts the chances behind the conversion rate**
    (chances per match × matches, flagged under 50). It used to test chances
    per match (< 3), which is not a sample size: 40 matches at 2.8 is 112
    chances.
- **Fantasy Score.**
  - **The margin floor applies to any favourite** (`FS_MARGIN_FLOOR_MIN_WP`
    0.50, was 0.70). The 0.70 gate made a cliff: a win probability of 0.69
    published P(under 22) 0.920, and 0.70 published 0.749.
  - **The breakability scale is relative to the tour's reference hold**
    (`FS_BK_RELATIVE`). An average ATP match keeps the fitted straight-sets
    margin of 5.38. It used to be shrunk 26% to +4.0, which tilted ATP
    favourites UNDER.
- **Player Total Games Won: the straight-sets winner is priced on the real
  values** (`PTGW_S1_DISCRETE`).
  - A best-of-three straight-sets winner takes 12, 13 or 14 games.
  - The Normal(12.53, 0.63) put P(over 12.5) at 0.519, where the same moments
    on those three values give 0.456. It also read a 12.0 line as 0.80 over
    when 0.544 of it pushes.
  - Pushes are priced out: `p_push` is reported, and P(over) is conditioned
    on a settled result.
- **Aces and Double Faults.**
  - WTA sets per match is 2.30 everywhere. The ace and Double Faults
    denominators used 2.20, about 4% high.
  - Head-to-head counts each stat on its own meetings. A meeting with no ace
    figure used to divide the ace sum.
  - Head-to-head leaves out best-of-five meetings. They ran about 35 games
    and were blended into best-of-three projections.
- **Venues.**
  - Davis Cup ties read the tie's own indoor flag.
  - The "this event" blend uses the last 14 days, not the calendar year: the
    May clay Lyon counted as October's indoor Lyon.
  - The live ST pace lookup only matches entries on the request's surface.
    "Stuttgart WTA" was taking the grass event's pace.
- **A projection is never negative after the bias correction.** A WTA clay
  ace projection of 1.3 with a −2.0 correction published −0.7.
- **Website.**
  - The Projections tab sends the bot's venue flags: indoor only when true,
    qualifying read from the tournament string. It also sends the scheduled
    start.
  - A board tap waits for the scheduled-match check before it auto-runs, and
    an answer is shown only under the question it answered.
  - Board and player pricing (project.js) now:
    - takes the scheduled match's tournament before the slate's;
    - sends indoor and the start;
    - drops the scheduled match when its opponent is not the row's, using the
      pricer's `_same_player` rule;
    - no longer takes the first search hit when no name matches (the same fix
      as the pricer's in Entry 27).
  - Harness 57/57. Each new check fails when the old line is put back.
- **Bot.**
  - One-per-match and the prop caps now run in ONE walk:
    - a capped play no longer claims its match;
    - two plays on one match are settled by the per-player tier rule (the 80+
      multi-prop exception could hand the ⭐ to a weaker Break Points play);
    - a freed slot goes to the best capped play whose match is still open.
  - Logging and monitoring:
    - the 3x is logged only after it is sent;
    - the next-match lookup retries once;
    - Underdog's shadow props are logged, as "underdog-shadow";
    - each run publishes its own shadow list;
    - the line monitor includes 3x legs and compares ET card dates;
    - EVAL_FAILED is printed only for real exceptions.
  - The code defaults now equal production, so a lost Railway variable cannot
    silently change the card:
    - PrizePicks board 17:00, pre-warm 16:45;
    - Underdog board 16:30, pre-warm 15:45;
    - board floor 60, maximum 10 plays;
    - PTGW on;
    - Underdog shadow props Aces and PTGW;
    - Late Value daily, 4 plays, 60 and up.

**Open after Entry 28.**

Need the operator:
1. **Raducanu's scope.** She is off the PrizePicks list as requested on 6/28;
   Underdog is untouched. Keep it as is, narrow it to the ⭐, extend it to
   Underdog, or lift it?
2. **Calibrate the bias correction on an unselected sample.** Grade every
   priced board row, per version, instead of only the posted picks (see the
   table above).

Deferred. Each item is real, but needs a measurement or data, or only matters
later:
- **Head-to-head at the Slams. Fix before Australian Open qualifying in
  January.** Leaving out best-of-five meetings is right for every board match
  until then, but a best-of-five projection needs those meetings. The H2H
  fetch runs before the match format is set; pass the format to it.
- **The game-spread factor counts the player's own hold twice:** once in their
  per-set ace and Double Faults history, and again against the tour
  reference. Centre it on the player's typical match. The effect is about ±5%
  (roughly 0.2 Double Faults) and cannot move a side.
- **Aces (shadow only).**
  - Surface is counted up to three times.
  - The per-set aces-conceded path is dead.
  - The big-edge cap is the same for both tours.
- **Double Faults at the Slams.** Best-of-five Tennis Abstract DF figures are
  per set.
- **Fantasy Score.**
  - A negative games margin pushes the straight-sets win to +2.
  - The break term still runs on the old non-BP chain.
  - Aces and Double Faults stay at full value, per the operator's ruling.
- **Break Points Saved.** Saves grow as save/(1 − save). The anchor is fixed;
  the law is not rebuilt. Underdog only.
- **Altitude.** Bogotá, Quito and Querétaro are missing; this needs data.
- **The iOS Projections tab** is not yet mirrored to the website's rules.
- **Grading.** 3x slips are grouped by the UTC date they were logged, while
  the recap uses the ET slate date. The two agree for the 17:00 board; group
  by ET date.
- **Names with "Ł"** (Łukasz) miss both the pricer's and the website's name
  rule. The bot's fuzzy resolver handles them.

## Entry 29 — Aces rebuilt on every match with statistics; Slam and spread fixes; bias from every priced play (`2026.10.18-aces`, operator 2026-10-18)

Operator rulings on Entry 28's open items, 2026-10-18 afternoon:
> "bias correction should come from every priced play"
> "leave raducanu off lists"
> "fix slam and spread errors"
> "aces need a big fix, they're still under projecting at most times, causing
> fantasy score projections to be off, altitude if that needs a fix then fix
> it, mostly look into players average aces and their opponents aces allowed
> as well as return depth, someone like medvedev returns basically all the way
> at the back wall and rarely gives up aces unless the server is a strong
> server like zverev or ben shelton, and even they still may not reach their
> serve averages against him"
> "bo5 projections can use bo3 h2h meetings, the extra set(s) just need to be
> accounted for the bo5"
> "this needs to go live and be deployed before the 5pm board"

Deploys: a read-only stat-corpus export (12:56 ET, no model change), then
backend 30e71ffb (14:24 ET) and bot adc39533 (14:30 ET).

**Raducanu.** Left off the PrizePicks lists as she has been since 6/28. The
operator later called her "not a pressing issue", so the exclusion was not
extended to Underdog in this batch.

**Aces, measured on every match with statistics.**
- **The sample.** `/api/admin/stat_corpus` (service token, read-only) joins
  the results corpus to the match statistics the pipeline already caches
  durably. It never makes a Sofascore request. That gives 101,033 matches with
  statistics since January 2024, and 117,601 server-side records completed
  normally.
- **The method.** Walk-forward: every feature uses only matches before the one
  being predicted. Fit on 2025-01 to 2026-03 (42,956 board-level records:
  ATP, WTA, Challenger, WTA 125). Score on 2026-04 to 2026-10 (23,593 records
  the fit never saw).
- **What the chain was doing.** It was replayed on the same records (the
  Sofascore path, actual sets as the length):
  - The returner barely moved it. The opponent factor was (aces conceded per
    match ÷ tour) ^ 0.30, clamped ±22%.

    | Returner quintile | Actual | Chain |
    |---|---|---|
    | Fewest aces allowed | 2.79 | 3.60 |
    | 2nd | 3.37 | 3.70 |
    | 3rd | 3.99 | 4.00 |
    | 4th | 4.32 | 3.86 |
    | Most aces allowed | 5.10 | 3.85 |

  - Big servers were pulled down. In the top two server quintiles, actual
    6.35 / 5.12 against the chain's 5.95 / 4.88. ACE_CALIB_SHRINK (0.839,
    fitted on 91 POSTED picks) shrank every projection toward the tour mean.
  - Surface was counted twice. A surface-specific rate was multiplied again by
    clay ×0.82 / grass ×1.13: clay under, grass over.
  - The −1.9 bias correction on top (posted-pick selection, Entry 28)
    published every ace projection about 1.9 below the outcome. That is the
    "under projecting at most times".
- **The model** (`src/ace_ratings.py`, `main._rated_aces`):
  - The server's aces per service game on the surface. Decayed with a 365-day
    half-life, shrunk toward the player's all-surface rate × the tour's surface
    ratio, which is in turn shrunk toward the tour mean.
  - × the match's expected service games: Total Games / 2, the same length
    every prop uses. This replaces expected-sets buckets × the game-spread
    factor.
  - × the returner's aces allowed. This is the sum of aces conceded over the
    sum of what each server would normally have hit (the server's own rate ×
    that match's service points), shrunk toward 1. It is return position made
    measurable:

    | Returner | Aces allowed (× a server's usual) |
    |---|---|
    | Daniil Medvedev | 0.57 (0.55 on hard) |
    | Coco Gauff | 0.53 |
    | Carlos Alcaraz | 0.61 |
    | Iga Swiatek | 0.74 |
    | Alex de Minaur | 0.75 |
    | Jannik Sinner | 0.79 |
    | Novak Djokovic | 1.10 |
  - The returner's exponent is 0.884 − 0.237 × ln(server strength), so a big
    server loses less of his rate to a good returner but still loses some.
    Shelton v Medvedev: 8.4 aces against an average returner → 5.1. Zverev v
    Medvedev: about 9.3 → 5.7.
  - × court pace: +7.7% per 10 ST points above the surface baseline (the chain
    used 18%).
  - × altitude: +9.4% per 1,000 m, from the venue table's elevation. Every
    venue on record is covered, not only Madrid, Gstaad and Kitzbühel at a
    fixed 2.5–5%. Bogotá is +27%, Mexico City +23%, Quito +31%.
  - × indoor: +11.6% (the chain used +6.5%, indoor hard only).
  - Small surface and tour residuals (clay +3.7%, grass −5.8%, WTA +1.3%).
- **Fitted coefficients** (Poisson, all board records 2025-01 to 2026-10,
  n = 66,519):

  | Term | Coefficient |
  |---|---|
  | const | +0.0013 |
  | returner | +0.884 |
  | returner × strength | −0.237 |
  | strength | −0.060 |
  | pace (per 10) | +0.0766 |
  | elevation (per km) | +0.0942 |
  | indoor | +0.1094 |
  | clay | +0.0367 |
  | grass | −0.0594 |
  | WTA | +0.0129 |
- **Holdout.** Poisson deviance 1.626 against the chain's 1.918. MAE 1.85
  against 2.03. Bias +0.04 aces, slope 1.06. By segment, bias stays within
  about ±0.2 aces: ATP, WTA, Challenger, WTA 125, hard, clay, best of five,
  altitude and indoor. Grass ran 0.4 under on the fit-period coefficient; the
  final fit on all months raises it.
- **What goes.** The chain's opponent factor, ACE_CALIB_SHRINK, the second
  surface factor, the CPR factor, the hand factor (unmeasured, ±20%), the
  matchup-stack cap and the game-spread factor are all replaced. The H2H blend
  stays, sample-gated (20% at five or more meetings), on the per-set H2H below.
  main.py no longer applies its own indoor ×1.065 and altitude steps to a
  rated projection.
- **Fallback.** The old chain still runs for its display fields and is the
  fallback when the ratings table is missing (`ACE_MODEL=legacy` forces it).
- **Ratings refresh.** Rebuilt at startup when missing or older than 36 hours,
  then daily at 06:15 ET, after the 05:30 corpus refresh. A full replay takes
  about 1 second of CPU plus the cache read.
- **Verified locally.** The module reproduces the study exactly: the largest
  returner-factor difference is 0.0003. Unit checks covered Medvedev and
  Shelton, Bogotá +27%, indoor +11.6%, length scaling, the H2H gate, the
  fallbacks and an unknown player.
- **Fantasy Score takes the Aces prop's own number.** That is the rated
  projection on Fantasy Score's own anchored Total Games length, plus the Aces
  bias correction when one exists. It used to read the chain's aces before
  indoor, altitude or correction, so one player in one match had two ace
  numbers.
- **The ace big-edge guard is tour-relative:** 5 aces ATP, 2.5 WTA. At a flat
  5 it could never fire on a WTA play.

**Slam errors.**
- **H2H counts every meeting per set and scales to this match's expected
  sets,** in either format. That is the operator's rule ("bo5 projections can
  use bo3 h2h meetings, the extra set(s) just need to be accounted for").
  Entry 28 had dropped best-of-five meetings instead, which suited best of
  three and was wrong for a Slam.
- **A set has the same service points in either format.** The per-point
  Tennis Abstract rates (Double Faults, and the old ace chain) used the
  best-of-five per-match denominator. A Slam set got 23.5 service points
  instead of about 34, so best-of-five Double Faults ran about 30% low and the
  old ace chain about 16% low.

**Spread error.** `_game_spread_factor` multiplies a per-match rate that is the
player's OWN history, so it already carries their own hold and return. It now
measures this match against the player's typical match, which leaves only this
opponent's deviations. A 90%-hold server against an average opponent now
reads 1.00 instead of 1.05, and a 70% holder 1.00 instead of 0.90
(`SPREAD_OWN_HOLD_ONCE`). This touches Double Faults and the legacy ace
fallback.

**Bias correction from every priced play** (`src/priced_plays.py`).
- **What is recorded.** Every board pricing: the bot's evaluation and the
  website pricer, sending `priced_play`. Each is one row per (match, player,
  prop), holding the raw projection before correction and the match's event
  id. Only the last pre-match price is kept.
- **Grading.** At 06:45 and 13:15 ET, from the corpus result and the cached
  statistics, with the pick grader's own value rules (`_history_value`).
  Retirements are voided.
- **The bias.** `prop_bias` is now mean(actual − raw) over graded priced plays
  of the CURRENT model version: Aces, Total Games and Double Faults, at least
  50 per prop, clamped at 2.5 (`PROP_BIAS_SOURCE=picks` restores the
  posted-pick measure). Until enough plays grade, the correction is zero.
- **The memo.** It now holds an empty answer too, so an empty bias is no
  longer re-scanned on every projection.
- **Research dry runs record nothing** (`PRICED_PLAY_FLAG`), per the 7/26
  no-post / no-DB rule.

**Live verification, 2026-10-18 14:30–14:50 ET.**
- **Ratings built in production:** 108,895 matches, 6,510 players, 95.8 s.
  The lookups match the study (Shelton 0.730 aces per service game, Medvedev
  0.55, Gauff 0.49).
- **No-post dry run** (records nothing): 5 ranked plays, ⭐ Boulter Break
  Points OVER 4.5 at 78. Every Fantasy Score row was priced, with no failures.
- **The pricer race.** Rows the website pricer priced in the three minutes
  before the ratings finished building fell back to the old chain and sat in
  the 30-minute projection cache. Backend d03da27b (14:41 ET) adds
  `fs_ace_rated` to every Fantasy Score response, so the ace model behind each
  number is visible. After it, every row checked runs `rated_v1`. Examples:
  - Samsonova FS: aces 2.80 → 3.03 (Tagger allows 0.83).
  - Krueger FS: aces 5.79 (Tjen allows 1.22).
  - Boulter Aces 3.5: 2.0 (Sakatsume allows 0.75).
  - Cirstea FS: aces 1.8. Han Shi allows 0.35, and that reading is real.
    Servers hit 0, 0, 0, 1, 2, 3, 0, 1, 1, 1, 1, 0, 0 and 0 aces against her
    in her last fourteen WTA and WTA 125 matches.
- **Watch:** the share of server sides recorded at 0 aces by level — ATP
  5.5%, Challenger 13%, ITF Men 20%, WTA 22%, WTA 125 34%, ITF Women 42%. The
  fit is calibrated by level on the holdout (WTA 125 bias −0.07), but an
  ITF-heavy player's rating carries that data quality.

## Entry 30 — Ace ratings on opponent quality, both sides; Aces back on the boards (`2026.10.18-aces-oq`, operator 2026-10-18)

> "opponents quality should be looked at as well, obviously an itf player will
> not face as many aces as if they were facing a tour level player whether atp
> or wta"
> "deploy before the 5pm board"
> "make sure that aces are able to populate the board as well, they were
> disabled at one point"

**What Entry 29 left open.** The returner factor was already measured against
each server's own expected aces. The server rate was not adjusted at all: it
was raw aces per service game. A player whose history ran against ITF
returners carried a rate that does not hold against tour returners, and every
returner's expectation inherited it.

**The zeros are genuine.** A match where both sides show 0 aces AND 0 double
faults is rare at every level (0.0–0.4%). The real ITF data gap is missing
totals: 69% of ITF women's and 79% of ITF men's matches have no service-point
totals. Those matches never entered the ratings.

**The joint replay** (`src/ace_ratings.replay`, ratings key `ace_ratings_v2`):
- Each service game a server plays counts as the RETURNER's factor at the
  time, so the server's rate is aces against an AVERAGE returner.
- Each returner's expectation is the server's rate on that same scale × the
  games.
- Both are updated together, match by match, so ITF, Challenger, WTA 125 and
  tour players sit on one scale.

**Holdout** (same walk-forward split, Poisson deviance, the Entry 29 ratings
against the joint ratings):

| Segment | Entry 29 | Joint |
|---|---|---|
| All board levels | 1.6280 | 1.6193 |
| ATP | 1.6605 | 1.6501 |
| WTA | 1.5454 | 1.5423 |
| Challenger | 1.6730 | 1.6638 |
| WTA 125 | 1.5287 | 1.5160 |
| Either side's history over half ITF | 1.6123 | 1.5998 |

MAE 1.850 → 1.840. Bias on ITF-heavy servers −0.13 → −0.08.

**No level terms.** Separate level terms (Challenger −4.4%, WTA 125 −6.9% in
the fit window) did not hold out of sample: holdout bias by level stayed within
±0.2 aces without them. So none were added; the tournament string cannot carry
level reliably anyway (FREEZE_LOG, rank-band memory).

**Final coefficients** (all months, n = 66,652):

| Term | Coefficient |
|---|---|
| const | −0.0189 |
| returner | +0.900 |
| returner × strength | −0.229 |
| strength | −0.055 |
| pace (per 10) | +0.0692 |
| elevation (per km) | +0.0987 |
| indoor | +0.1077 |
| clay | +0.0431 |
| grass | −0.0845 |
| WTA | −0.003 |

The startup build now waits 15 s instead of 90 s, so fewer early projections
fall back.

**Deploys.** Backend 4e76b870 (14:58 ET). Ratings v2 built at 15:01 ET:
108,895 matches, 6,491 players, 99 s. Live lookups after the build:

| Matchup | Server rate (aces per service game) | Returner allows (× usual) |
|---|---|---|
| Shelton v Medvedev | 0.758 | 0.58 |
| Rybakina v Gauff | 0.724 | 0.48 |
| Rybakina v Han Shi | 0.724 | 0.34 |

Fresh live projections all run `rated_v1`. Example: Samsonova FS aces 3.28,
Krueger 5.48, Boulter Aces 1.9 against a 3.5 line.

**Aces back on both boards.**
- Code defaults: `SHADOW_PROPS` empty; `SHADOW_PROPS_UNDERDOG` is "Player Total
  Games Won" only (PTGW stays shadow on Underdog, FREEZE_LOG 21).
- Bot Railway variables, set with `--skip-deploys`:
  - `SHADOW_PROPS=-` — Railway refuses an empty value, and the parser reads
    "-" as empty;
  - `SHADOW_PROPS_UNDERDOG=Player Total Games Won`.
- Bot 9bb7b3f8 (15:10 ET).
- This supersedes the 10/11 ruling "remove aces from posting on lists".
- Aces stay out of the 3x (`SLIP_PROP_EXCLUDED`), which this ruling did not
  touch. The ⭐ has no Aces exclusion, and Aces use the uniform board floor
  (60).
- Neither book listed any Aces line at 15:15 ET: PrizePicks had 106 rows (FS,
  BP, DF, PTGW, TG), Underdog 21. Today's board can only carry Aces if a book
  posts them.
- Bot tests: 38 / 48 / 21 OK. Two fixtures that used Aces as their shadow
  example were updated to the new defaults.

## Entry 31 — Fantasy Score's divergence cap removed (`2026.10.18-fs`, operator 2026-10-18 evening)

> "fantasy score confidence has dropped drastically why is that"
> "explain divergance cap, for example, lines around 14 have a +4 edge with 55
> confidence. taking an over at 14 means someone merely has to win the match"
> "a 21 line someone can still clear in 3 sets if that player tends to
> generate a lot of aces with a low double fault count"

**Why confidence dropped.** Measured on 14 of today's Fantasy Score rows
(live backend, debug trace).
- **The cause is the divergence cap.** FREEZE_LOG 26 had moved it from 70 to
  55, below the 60 board floor.
- **Five of the 14 rows are "divergent".** Three of them carry 65–82% on
  their side and showed 55:

  | Play | Probability of its side |
  |---|---|
  | Sakellaridis UNDER 21.0 | 0.82 |
  | Bouzkova UNDER 20.5 | 0.79 |
  | Eala UNDER 20.5 | 0.65 |

  Two rows cleared 60 against five under the old cap. In the last 30 days, 16
  of 51 posted Fantasy Score picks sat at exactly 70, the old divergence and
  no-moneyline cap.
- **The win-probability change is not the cause.** Dropping the decompression
  (FREEZE_LOG 28) was neutral on these rows: mean confidence 58.5 either way.
  Krueger would have read 61 against 57, Cirstea 57 against 61.

**What the cap did, and why it was wrong.**
- **The probability is already exact.** Confidence is the mixture probability:
  Σ P(scenario) × P(score clears the line | scenario), over win 2-0, win 2-1,
  lose 1-2 and lose 0-2. Each scenario's score carries the player's projected
  aces and double faults.
- **The cap used labels.** It labelled the line and the fair line (the 50/50
  point) with the scenario whose MEAN is nearest, and capped when the labels
  differed.
- **It fired between two winning scenarios** (2-0 against 2-1), though the
  match outcome is the same.
- **It ignored that scenarios overlap.** The operator's 21 line can be cleared
  in a three-set win by a big server with few double faults, and the
  probability already counts that route; the label did not.
- **The 14-line example.** An OVER at 14 mostly needs a win, and the
  probability is the win chance plus a small loss tail. The "+4 edge" is the
  fair line of a two-humped score landing in the win hump: Sasnovich read 18.0
  at 53% at 15:12, then 9.0 and UNDER 55% once her win probability slipped
  from about 0.50 to 0.45. Her 55 was the honest probability, not the cap.

**Change.**
- `FS_DIVERGENT_CONF_CAP` defaults to 100 (no cap). Setting 55 or 70 restores
  one.
- The divergence flag and note are still reported.
- The no-moneyline cap (70) and the ceiling (80) still apply.
- The shadow-signal copy of the confidence uses the same caps.

**Effect on today's rows:**

| Play | Before | After |
|---|---|---|
| Sakellaridis UNDER 21.0 | 55 | 70 (no-moneyline cap) |
| Bouzkova UNDER 20.5 | 55 | 70 (no-moneyline cap) |
| Eala UNDER 20.5 | 55 | 65 |

**Deploy.** 17:20 ET, after the 5 PM board, so it applies from the 8 PM Late
Value. The 4:30 and 5:00 boards ran under `2026.10.18-aces-oq` with the cap
at 55.

**Open.**
- **Fantasy Score's displayed edge** (fair line − line) is misleading when the
  player is near 50/50: the fair line jumps between the win and loss humps.
  The board's edge-based tie-breaks and the 3x's 0.60σ edge floor read that
  edge. For this prop the probability should drive them.
- **Calibration check.** Every Fantasy Score priced play is graded from
  tomorrow (FREEZE_LOG 29), so its probability calibration can be checked
  against outcomes on an unselected sample.

## Entry 32 — Double Faults rebuilt from the serve level, in SHADOW (`df-serve-1`, operator 2026-10-19)

> "Double Faults over-trust a player's long-run average (Krueger was projected
> 5.7, OVER 4.5, while her last matches went 1, 3, 2). Rebuild Double Faults
> from the serve-level data, not from per-match totals or career averages. ...
> Ship it in shadow as a new model version. Fix the forward test now ... Make
> it live only if it wins on that test. Free data only, no Match Charting, no
> burst fetching, data must make sense, never pool model versions."

**Raw material.** The stored match statistics (FREEZE_LOG 29's corpus, cached
durably, never fetched again). Per side: first serves landed and attempted,
second serves, double faults and service games. The decomposition is exact:
- double faults = second serves attempted − landed on 99.98% of lines;
- second serves = first-serve misses on 99.62%.

**Data rules (part of the model).**
- **Small mismatches are kept.** Second serves = first-serve misses.
  Sofascore's own second-serve total disagrees by 1–3 on about 1% of WTA
  lines; the exact-match check had dropped two of Krueger's last five matches
  (Zhang 2, Tararudee 3).
- **Impossible lines are excluded.** Rules: more double faults than second
  serves; half or more of 8+ second serves double-faulted; or no second-serve
  point won of 6+. This is 0.9% of WTA and 1.3% of WTA 125 lines. Krueger v
  Preston on 10/10 read 87.9% first serves and 10 double faults from 12
  seconds, with BOTH players on 0% of second-serve points.

**Model:** service points × (1 − first-serve %) × double-fault rate per second
serve.
- **Recency, from the data.** One-step-ahead likelihood on 46,843
  board-level records (2025-01 to 2026-03) chooses both settings, and both
  optima are interior. Recent form matters on a three-to-four-month memory,
  not a career average, but shrinkage is strong:

  | Rate | Half-life | Shrunk by |
  |---|---|---|
  | First-serve % | 90 days | 400 service points |
  | Second-serve miss rate | 120 days | 160 second serves |

- **Returner and conditions** (Poisson, every match). Returner second-serve
  pressure is measured against each server's own expectation:

  | Term | Coefficient |
  |---|---|
  | Returner second-serve pressure | +0.136 |
  | Returner first-serve effect | +0.191 |
  | Indoor | −0.150 |
  | Elevation (per km) | +0.107 |
  | Grass | +0.067 |
  | Pace (per 10) | −0.040 |
  | Clay | ~0 |
  | WTA | −0.014 |

  Rating returners jointly with servers added nothing here, unlike aces, so
  the ratings are per side.
- **Length and price.** Expected service points = Total Games / 2 × the
  server's points per service game (the same match length as every prop).
  The count is a negative binomial with alpha 0.162, and P(over) is reported.

**Walk-forward holdout** (2026-04 to 2026-10, 24,552 board-level records,
every match, never posted picks). Count log-likelihood / ranked Brier:

| Model | Length known | Pre-match length |
|---|---|---|
| **New serve-level** | **−1.987 / 0.130** | **−2.092 / 0.146** |
| Season average | −2.043 / 0.133 | −2.146 / 0.150 |
| Last-5 average | −2.062 / 0.137 | −2.165 / 0.155 |
| Current chain (Sofascore path) | −2.146 / 0.143 | −2.202 / 0.152 |

The current chain is WORSE than a plain season average. The last-5 average is
worse than the season average too: recent form alone is noise. The gain comes
from the estimated memory with shrinkage.

**Krueger.**
- **First-serve %.** Two of her last three matches had 85% and 78% first
  serves in, against her 67%. That left 9 and 10 second serves, so few
  double-fault chances.
- **Second-serve misses.** 10–22% in those three matches, against her usual
  21%.
- **So the run is mostly fewer second serves.** Short bursts like this mostly
  do not persist across players, which is why the estimated memory moves her
  modestly.
- **How likely the run was.** 1, 3, 2 has about a 1 in 43 chance at the posted
  5.7 and about 1 in 21 under the new model.
- **What the new model said.** About 4.7, with roughly 47% to go over 4.5 — a
  coin flip, not the 74-confidence OVER that was posted.

**Shipped in shadow (backend cb0dfaca, 03:33 ET).**
- **The module.** `src/df_ratings.py` replays the corpus at startup and daily
  at 06:25 ET. It never fetches.
- **Verified.** It reproduces the study exactly: Krueger's three pre-match
  states agree to 0.000003.
- **On every Double Faults pricing** it writes `df_shadow` (mean, P(over the
  line), first-serve %, miss rate, expected second serves, returner terms).
  The priced-play row stores `shadow_model`, `shadow_mean` and
  `shadow_p_over`, plus the FIRST pricing's line and both numbers. NO posted
  number moves.
- **Endpoint.** `/api/admin/df_shadow` (status, lookup,
  `forward_test=true`).

**Forward test, pre-registered now** (`df_ratings.forward_test`, written before
any result):
- **Sample:** every graded Double Faults priced play (both books, bot and
  website), match start 2026-10-19 to 11-02 ET.
- **Scores:** (1) count log-likelihood, with the old model at NB alpha 0.217
  (the chain's fitted dispersion) and the new at 0.162; (2) Brier score of
  P(over the posted line). Calibration by deciles is reported for both.
- **Check, never a target:** the share of line moves each model's first number
  anticipated.
- **Decision:** the new model goes live only if it beats the posted chain on
  BOTH (1) and (2) over at least 100 graded plays. Under 100 by 11/02, the
  window extends once by a week.
- **Versions:** reported per posted model_version, never pooled.

### Entry 20, item 9 — combos (2026-10-16)

Reported by type in the Monday NBA section (combos against singles and by
PRA / PR / PA / RA), per model version, preseason apart from regular
season. PRA's preseason 18-24 is an exhibition result on exhibition
minutes; the combo bar (p ≥ 0.56, edge ≥ 0.20 sd, confidence ≥ 68) is not
changed until regular-season combos have graded, and the fitted confidence
above already carries a combo term.

## Entry 33 — Confidence as the chance a play hits, edge as value against break-even, in SHADOW (operator 2026-10-19)

> "Break Points and Player Total Games Won plays show a ±0.5 edge and 68–78
> confidence when their real chance is 55–61%, and hits feel like luck. Make
> confidence mean the chance a play hits, and edge mean value against
> break-even. ... Fit a walk-forward calibration map (isotonic or logistic)
> from raw P(side) to realized hit rate on unselected priced plays, per prop.
> Keep the evidence score as a separate minimum-data requirement, not part of
> the number. ... Fix a forward test now ... Show both numbers in shadow until
> it passes. Free data only, never pool model versions, data must make sense,
> never fit to the book."

**What the posted numbers meant.**
- **Break Points confidence** = ½ P(side) + ½ the evidence composite (sample
  size, H2H, recency, source agreement). The composite says how well the
  inputs are measured, not how likely the side is.
- **Fantasy Score and PTGW confidence** = 100 × the mixture's P(side), with
  caps and guard penalties.
- **The edge shown** is median − line. On a .5 line it is ±0.5 by
  construction and says nothing about value.

**Measured — the posted picks** (the SELECTED subset; 2026.07.23-bp-a2, the
only version with a sample). Break Points stored `bp_p_over`. Fantasy Score and
PTGW stored no probability, so their confidence (= P(side); cap values left
out) stands in:

| Prop | n | Shown | P(side) | Hit (95% CI) |
|---|---|---|---|---|
| Break Points Won | 179 | 70.8 | 64.0 | 54.2 (46.9–61.3) |
| Fantasy Score | 76 | 69.2 | 69.2 | 53.9 (42.8–64.7) |
| Player Total Games Won | 113 | 70.3 | 70.3 | 52.2 (43.1–61.2) |

- **Break-even.** It is 57.7% per leg, and none of the three cleared it.
- **Break Points' 16.6-point gap.** The evidence blend accounts for +6.8 and
  P(side) above the hit rate for +9.8.
- **Brier decomposition (reliability / resolution).**

  | Prop | Reliability | Resolution |
  |---|---|---|
  | Break Points Won | 0.028 | 0.008 |
  | Fantasy Score | 0.074 | 0.057 |
  | Player Total Games Won | 0.072 | 0.037 |

  Break Points' resolution is near zero: among posted plays, a higher P(side)
  did not hit more often.
- **What the posted picks cannot split.** The +9.8 is miscalibration and
  selection together. Only unselected plays can separate them. The
  priced-play log (FREEZE_LOG 29) began 10/18, and the first 16 mixture plays
  graded 10/19 at 06:45 ET.

**The board's volume chose the method.** A day carries about 30 PTGW, 7
Fantasy Score and 1–5 Break Points lines, so two weeks is about 400 / 100 / 30
graded plays. An isotonic map needs hundreds per prop before its steps mean
anything; it was built first and would never have switched on for Break
Points.

**The map: Platt scaling of the model's own P(over).**
- **Form.** logit P(over) = c + b × logit(raw P(over)), with the prior
  c ~ N(0, 0.25²) and b ~ N(1, 0.5²). The prior is centred on the identity, so
  the map is the model's own number until graded plays move it.
- **Scope.** Per prop and per model version, fitted on UNSELECTED graded
  priced plays (posted plays are left out).
- **Why P(over), not P(side).** A directional bias then moves OVER and UNDER
  leans in opposite directions.
- **Prior widths, chosen by simulation** at the board's sample sizes: 12
  plausible miscalibrations × 60 replications. RMSE of P(over) against the
  truth, in points:

  | n | Raw number | b sd 0.25 | **b sd 0.5 (chosen)** | b sd 1.0 | Flat |
  |---|---|---|---|---|---|
  | 30 | 6.07 | 6.00 | **5.78** | 7.11 | 12.93 |
  | 60 | 6.07 | 5.71 | **5.35** | 6.10 | 8.91 |
  | 120 | 6.07 | 5.01 | **4.58** | 4.97 | 6.27 |
  | 250 | 6.07 | 4.00 | **3.63** | 3.80 | 4.27 |
  | 500 | 6.07 | 3.09 | **2.82** | 2.87 | 3.09 |

- **Refits.** A prop is fitted from its 30th graded play. Maps refit at 07:05
  and 13:35 ET, after each grading, on everything graded so far. This is
  walk-forward: what has graded calibrates what is priced next.

**Shadow numbers on every BP / PTGW / FS pricing.** They are in the API's
`conf_shadow` and stored on the priced-play row. NOTHING posted moves.
- **`p_side_raw`** — the mixture's P(lean side), with no evidence blend.
- **`shadow_conf`** — 100 × the mapped P(side): the confidence that means the
  chance it hits.
- **`ev_pts`** — 100 × (mapped P(side) − the format's break-even).
  - Standard lines: 0.5774, the two-pick power play at 3x on both books.
  - Demons: the payout is boosted per pick and is not on the board feed, so
    the play is held to the standard bar, flagged, and left out of the
    break-even test.
  - Every priced play now records its `odds_type`.
- **`evidence_ok`** — the minimum-data requirement, kept OUT of the number:
  the confidence engine's data ceiling ≥ 75 (not tour-average or very thin).
- **Live on 10/19 (identity map, no fit yet).**

  | Play | Posted | Shadow | EV |
  |---|---|---|---|
  | Hanfmann Break Points O1.5 | 73 | 57.0 | −0.8 |
  | Michelsen Fantasy Score U23.0 | 71 | 71.2 | +13.5 |
  | Mmoh PTGW U11.5 | 53 | 52.6 | −5.2 |

**Endpoint: `/api/admin/calibration`.**
- **Status** — the default.
- **`measure=true`** — steps 1–2 on every graded priced play: reliability
  curve, log loss, Brier decomposition, with the unselected and posted plays
  apart. Once there are 30 unselected and 10 posted plays, it splits the gap
  three ways:
  - **Evidence blend and caps:** shown − P(side).
  - **Miscalibration:** P(side) − m(P(side)), where m is the map of the
    unselected plays.
  - **Selection:** m(P(side)) − hit.
- **`board=true`** — upcoming plays with both numbers, EV first.
- **`forward_test=true`** and **`fit=true`.**

**Forward test, pre-registered now** (`calibration.forward_test`, written
before any result):
- **Sample.**
  - Every graded priced play of the three props: both books, bot and
    website, match start 2026-10-20 to 11-02 ET, pushes excluded.
  - Per model version, never pooled.
  - The three props are scored TOGETHER per version, because it is one board
    and Break Points alone prices 1–5 lines a day. Each prop is reported on
    its own.
  - Only plays priced with a fitted map count. Earlier plays are reported as
    the raw read.
- **Test A — calibration of the shadow confidence.**
  - Bands: 50–55, 55–60, 60–65, 65–70 and 70+.
  - Every band with ≥ 30 plays must have its mean stated probability inside
    the FAMILY-WISE 95% Wilson interval of its hit rate (Bonferroni over the
    tested bands).
  - At least two bands must be tested.
  - Why family-wise: with a plain 95% interval on each of 4–5 bands, a
    perfectly calibrated number fails about one time in five.
  - The posted confidence's bands are reported beside it.
- **Test B — break-even.**
  - The set: standard-line plays meeting the data requirement with EV > 0.
    This is what the EV floor admits; the EV ranking picks the board from it
    on the calibrated number itself, so the map's promise carries to whatever
    it picks.
  - The bar: at least 100 plays, a hit rate above 57.74%, and their mean
    stated probability inside the 95% Wilson interval. That is, they clear
    break-even by the predicted margin.
  - Reported beside it:
    - the like-for-like shadow board (each day's posted mixture slots
      refilled by EV, one per match, two per prop);
    - the board actually posted, predicted against realized margin.
- **Decision.**
  - Both tests pass for a version → its mixture props move to the shadow
    numbers (calibrated confidence, EV ranking and floor). A prop whose own
    tested band fails Test A is the exception and stays in shadow.
  - Under-sampled at 11/02 → extended once, to 11/09.
  - Still under-sampled then → reported, and nothing moves.

**Unchanged.**
- Posted confidence, ranking, floors and caps.
- The bot, the website and Discord.
- MODEL_VERSION stays 2026.10.18-fs, because no posted number moves.

**Deploys.** All three are backend.

| Deploy | Time (ET) | Change |
|---|---|---|
| 7cb6e095 | 05:59 | the shadow |
| 7efb23f6 | 07:44 | `odds_type` on every priced play |
| 39abdfa7 | 08:23 | the logistic map and the family-wise test |

## Entry 34 — Break Points' match-up level trusted only as far as its data, in SHADOW (`bp-rel-1`, operator 2026-10-19)

> "why isnt confidence based on strength of the data and numbers supporting
> the projection?" — then "yes" to building the projection's own uncertainty
> (sample size, recency, how well the sources agree) into it, in shadow, with
> the forward test checking it. Mid-build: "with an EV model it should be the
> opposite" — more confident the further a number sits from the line.

**Measured first.** The study is walk-forward on the stored match statistics:
- **Sample:** 67,890 board-level returner-matches; fit on 2025-01 to 2026-03,
  holdout 2026-04 to 10-18.
- **What it replays:** the live chain's core level. That is 0.5 × the server's
  break points faced + 0.5 × the returner's chances created, each with the
  chain's step shrinkage, × the returner's conversion.
- **Scoring:** the live scenario law, on the realised scenario, so only the
  level and its spread differ between the models.

**Findings.**
- **The spread was not the problem.** The scenario law already carries the
  whole population's spread.
- **The level is.** It is used at full strength, yet most of its distance from
  average is noise. The chain's own step shrinkage stops at 10 matches.

  Measured share that is real (Poisson slope by sample-size bin):

  | Surface matches (fewer side) | ≤2 | 3–5 | 6–9 | 10–15 | 16–24 | 25–50 |
  |---|---|---|---|---|---|---|
  | ATP | 0.19 | 0.25 | 0.39 | 0.33 | 0.32 | 0.46 |
  | WTA | 0.05 | 0.23 | 0.37 | 0.31 | 0.38 | 0.64 |

- **Part of the distance is real structure: surface and tour level.** Realised
  level against the scenario fits:

  | Cell | Realised level |
  |---|---|
  | ATP tour, hard | −11% |
  | ATP Challenger, hard | +8% |
  | ATP tour, clay | −5% |
  | ATP Challenger, clay | +16% |
  | ATP grass | −22 to −23% |
  | WTA (every cell) | within ±13% |

  Shrinking toward one tour-wide centre treated that structure as noise, and
  the implied true spread then grew with sample size. That was the
  misspecification signal.
- **Rejected refinements.** Source agreement (the server-side and
  returner-side estimates disagreeing) added nothing out of sample. A
  heavy-tailed prior found no separate group of extreme players: for ATP the
  two components merged, and for WTA extreme estimates keep barely more.

**Holdout scores.** Calibration error is measured at a line that knows only
surface and level.

| Model | Log score | RPS | Calibration error |
|---|---|---|---|
| Live plug-in | −1.6989 | 0.7578 | 4.68 pts |
| One tour-wide centre | −1.6805 | — | — |
| Cell centre, normal prior, population spread | −1.6791 | 0.7458 | 3.71 |
| **Cell centre, per-side data, coherent spread (shipped)** | **−1.6749** | **0.7460** | **3.60** |
| Cell centre, heavy-tailed prior | −1.6750 | 0.7457 | 3.65 |

**On the EV question.**
- **The ordering holds.** Far-from-line plays do hit more often: where the
  live model said 70%+, the side hit 70.7%, against about 52% for the plays it
  rated 55–60.
- **The size does not.** It stated 77.9, projecting 4.39 breaks where they
  averaged 4.02.
- **The shipped model under-states that subset** against a surface-and-level
  line (63.4).
- **Against a book line the correction is closer to right.** The book prices
  the real part of a player's record, so what remains of a big disagreement is
  mostly our noise: posted BP far plays hit 48%.
- **The calibration layer (FREEZE_LOG 33)** learns the rest from graded
  book-line plays.

**The model (`src/bp_reliability.py`).**
- **Reliability.** R = 1 / (1 + 5.67 / n_server + 24.52 / n_returner), counting
  each side's surface matches. At 5 matches a side R is 0.14; at 10, 0.25; at
  25, 0.45; at 40, 0.57. The returner's record — conversion and chance
  creation — is the noisy half.
- **Level.** log level ~ N(c + R (x − c), (1 − R) τ²), with τ² = 0.0043 (ATP)
  and 0.0233 (WTA).
- **Centre c.** It comes from the cell: tour × surface × level, the level from
  `props._match_level`. Best-of-five uses 0, because its fit is the Slams' own.
- **Per scenario.** The fitted mean and the live dispersion rule are kept. The
  between-match-up share μ²τ² is taken out of the variance and returned by
  integrating over the level (9-point Gauss–Hermite).
- **Identity check.** With R = 1 and τ² = 0 it reproduces the live mixture
  exactly (tested).
- **Sample-size cap.** The live count is the CAREER surface record
  (`blended_stats`: `surface_matches` = `ss_career_matches`), while the
  estimate is a tiered blend: career 25%, three-year 35%, last 20 25%,
  last 5 15%. The study measured surface matches inside the last 50, so the
  count is capped at 50. Past that is extrapolation the evidence does not
  cover: under those weights an 80-match career's effective sample is about 42.
- **Live behaviour.** Thin data now pulls a level toward its cell's real
  centre. On ATP tour-level hard courts that leans the shadow UNDER. The
  board's regulars have 46–80 career surface matches, so R is about 0.61–0.62
  and their numbers move a little. The large corrections land on thin data.
- **Live on 10/19** (standard lines on board match-ups, mechanics check):

  | Play | P(side) live → shadow | EV |
  |---|---|---|
  | Ann Li U4.5 (level 0.82 → 0.89) | 0.666 → 0.590 | +8.9 → +1.3 |
  | Putintseva U4.5 | 0.728 → 0.711 | — |
  | Kukushkin U2.5 | 0.735 → 0.729 | — |

**Shadow fields. Nothing posted moves.**
- **`raw_result.bp_rel_shadow`:** P(over), mean, level live → shadow,
  reliability, centre, cell, and both sample sizes.
- **`conf_shadow`:** `p_side_rel`, `p_side_cal_rel`, `shadow_conf_rel`,
  `ev_pts_rel`, `map_n_rel` and `rel_reliability`, all stored on the priced
  play.
- **Calibration map.** It has its own: "Break Points Won|rel", fitted 07:05 and
  13:35 ET like the others.

**Forward test, pre-registered now** (`calibration._paired_rel`):
- **Sample.** Every graded Break Points priced play carrying both numbers,
  match start 2026-10-20 to 11-02 ET, pushes excluded, per model version.
- **Test.** Paired, on the same plays: the reliability-weighted P(side) must
  beat the raw P(side) on BOTH log loss and Brier score, over at least 50
  plays.
- **Decision.** If it wins, it becomes the input of Break Points' calibrated
  shadow number. That is still shadow: the posted number moves only under
  FREEZE_LOG 33's test.
  - Under 50 plays at 11/02 → extended once, to 11/16.
  - Still under 50 then → reported with its intervals, and nothing moves.

**Not built, and why.**
- **Player Total Games Won.** Its per-scenario game distributions are
  population-wide, and its probability is set by the win and decider
  probabilities. Those enter close to linearly, so integrating their
  uncertainty barely moves P(over).
- **Fantasy Score.** Its player-specific aces already come from the shrunk ace
  ratings (FREEZE_LOG 29/30).
- **For both,** the error is in the scenario probabilities, which is what the
  FREEZE_LOG 33 calibration targets.

**Unchanged.** Everything posted. MODEL_VERSION stays 2026.10.18-fs.

**Deploys.** Both are backend.

| Deploy | Time (ET) | Change |
|---|---|---|
| 826e7a44 | 10:16 | the shadow |
| 27bb0583 | 10:25 | the 50-match cap |

## Entry 35 — NBA: every priced line graded nightly; the board and rescan in the tennis/NFL shape (operator 2026-10-19)

> "grade every priced line nightly, but the formatting of the rescan and
> initial post for nba does not match tennis or nfl at all in discord"

**Every priced line, graded.**
- **Why.** NBA graded only POSTED picks. `nba_board` held every priced line,
  but it was replaced each run and never graded. So the item-8 confidence fit
  (gated at 150 picks) would have learned from the selected few — the
  contamination tennis moved away from in FREEZE_LOG 29 and 33.
- **Recording.** The scheduled scans hand every priced row, before any filter,
  to `/api/nba/priced`, each with whether it cleared the bar:
  - the 11:00 board;
  - the 15:00 rescan;
  - the 45-minute website refresh.

  A research scan records nothing.
- **Storage.** The backend (`src/nba_priced.py`) keeps the LATEST pricing
  before tip-off per (slate, book, player, prop), with the first pricing beside
  it, in the durable cache: `nbapp:`, 120 days. A started game's line is
  refused. A settled line is never reopened.
- **Grading.** The bot's resolve loop (every 3 hours) settles pending lines
  with `nba.recap.settle`, the posted record's own rules:
  - W / L / PUSH on the row's own lean;
  - a DNP is a VOID — no row while the team's box is published, or zero
    minutes;
  - combos sum their parts.

  `resolve()` itself is unchanged; `settle()` reproduces its rules (tested).
- **Read.** `/api/admin/nba_priced`, per model version and never pooled:
  - bias and MAE against the projection's mean;
  - the lean's hit rate by confidence band;
  - cleared-the-bar against not;
  - posted against unposted;
  - P(side) against the hit rate.
- **First data.** Opening night, 10/20.

**The board and rescan, in the tennis/NFL shape.**

| | Before | Now |
|---|---|---|
| Board message | One embed, no content | ONE `@everyone` message (tennis `_post_daily_picks`, NFL `_nfl_post_board`) |
| ⭐ | Marked inside the list | Its own embed, "⭐ NBA PICK OF THE DAY — M/D": player — prop, the play behind its lean dot, Proj · Edge · Conf, the matchup, one Key Stats line (minutes, opponent defence rank vs the position, team total, games). The board follows from #2. |
| No ⭐ earned | — | The board from #1 under tennis's no-POTD line |
| Title | "🏀 M/D PrizePicks NBA Board" | "🏀 M/D PrizePicks Board" |
| Rescan | The whole board again, titled "· 3pm Rescan", with 🆕 and a public "off the board" list | Tennis's Additional Plays: ONLY the plays not already posted, from #1, no ⭐, titled "🏀 Additional Plays" / "🏀 Underdog Additional Plays", one `@everyone` |

- **Dropped plays.** Earlier plays that fall off are logged, not announced. A
  posted player now Out/Doubtful still reaches the operator.
- **Line watch.** It now covers the morning board at its POSTED lines plus the
  additions. Before, the rescan replaced it with the whole current board.

**Unchanged.**
- Selection, confidence and caps.
- The record's rules and the recap.
- The NBA model_version (2026.10.16-early-season), because no projection
  moved.

**Deploys.**

| Service | Deploy | Time (ET) |
|---|---|---|
| Backend | 0e3655b0 | 12:53 |
| Bot | adae6947 | 12:57 |


## Entry 36 — A member's own P/L: the slip on the boards and the P/L tab (operator 2026-10-19)

**The ask.** Operator, 2026-10-19: "I also want a tab that allows users to
track their P/L based on the plays they take using the optimizer on the
website".

**What a member does.**
1. Taps **+** on any play on the Boards (tennis, NBA, NFL — Top plays and every
   prop row). It goes on the slip at the model's side; the member can flip the
   side and correct the line to what they actually took.
2. Opens the slip (the dock above the nav), picks the book and Power / Flex
   (Single for one leg), enters the stake and the payout their app shows, and
   logs the entry. The multiplier is prefilled from the usual table (Power
   2-6: 3 / 6 / 10 / 20 / 37.5x, Flex 3-6: 3 / 6 / 10 / 25x, Single 1.91x) and
   the slip says to use the app's own number. Baseline places nothing.
3. Reads the **P/L** tab (seventh tab, last so no tab moves): net P/L, ROI,
   record, staked, open; the cumulative curve by entry in the order played;
   by book and by sport; the entries, review first.

**Grading — from what Baseline already grades, nothing fetched for it.**
- Tennis: the priced play (FREEZE_LOG 29) for that player and prop nearest
  the leg's start, within 48 hours.
- NBA: the nightly priced-line grades (FREEZE_LOG 35) for either book, then
  the posted record.
- NFL: the posted record only. Unposted NFL lines are graded nowhere, so the
  member marks those legs.
- A leg grades at the MEMBER'S line and side: W / L / PUSH on the line, VOID
  when the player did not play.

**Settlement.**
- Any lost leg loses a Power or Single entry.
- Every leg won pays stake × multiplier.
- Anything the books pay from a table goes to REVIEW for the member's own
  payout: a void or push inside the entry, or a flex that missed a leg.
- A member's own settlement always wins over the grader's, until they reopen
  it.

**Privacy.**
- Table `pl_entries`, keyed on the session identity (`discord:<id>` /
  `email:<address>`).
- Readable and writable only by that identity, behind the member gate
  (`/api/pl/*` is premium).
- Erased with the account (`delete_account`).

**Unchanged.**
- Every model, every selection rule, the posted record and Discord.
- Nothing a member logs feeds any calibration, bias or evaluation.
- The NBA and tennis model versions are untouched.


## Entry 37 — NBA grader reads fresh box scores (data bug fix, 2026-10-21)

**What happened.** The opening-night (10/20) NBA recaps did not post.
- The posted-pick grader runs every 3 hours. It read the game logs through
  `client.load`, whose current-season cache also lasts 3 hours.
- So each pass read the copy its own previous pass had fetched. The 1:00 AM
  pass graded against the 10:00 PM copy, which held one of the night's three
  games. All 16 picks stayed pending and both books' recaps were held.
- Four seconds later the priced-line grader fetched a fresh copy with all
  three games.

**Fix.**
- `client.load(..., max_age=)` refuses a current-season copy older than
  `max_age`.
- `recap.resolve` and `recap.load_frame` pass `GRADE_MAX_AGE`: 600 seconds,
  env `NBA_GRADE_MAX_AGE`. `load_frame` is what `nba.pricedlines.grade` reads.
- One fetch still serves both graders in a pass.

**Unchanged.** Pricing, the board, the website and every model keep the
3-hour cache. Only the graders read fresh. No grading rule changed.

**Verified.**
- A dry run against production (no writes) graded all 16 picks.
- Tested: the default path still reuses an 11-minute-old copy; the grader
  refuses it; a finished season stays memoised.


## Entry 38 — NBA points by shot type, LIVE (`2026.10.21-points-by-shot`); defence table covers all 30 teams; NBA recaps to the book channels; readable "built from" panel (operator 2026-10-21)

**Operator words (2026-10-21).**
- Points model: "yes build it, but live not shadow". This follows the NBA
  standing rule from 10/16 ("NBA rebuild, pushed live"): live as a new model
  version, with the previous version's projection stored on every pick.
- Recaps: "the nba recaps need to be posted to the prizepicks and underdog
  channels as preseason did not the track record channel".
- Panel: "the what the number is built from isnt clear, it shows flat numbers
  rather than for example '1st' or opponent ranked 13th against this
  position etc".

**1. Points by shot type (nba/shots.py, LIVE as `2026.10.21-points-by-shot`).**
- Points = 2 × two-pointers made + 3 × threes made + free throws made.
  Made = attempts × make rate.
- **Attempts.** Per minute, with the same recency blend and early-season
  prior as every rate (prior weight in games: twos 6, threes 8, free throws
  6). Scaled by projected minutes, pace, and the opponent's attempts allowed
  of that type per 100 possessions (the 10/03 rank bands, team-level). Then
  the terms that moved points before: venue, rest, teammates out and the
  market total. Threes take the threes versions of the last two.
- **Make rates.** The player's own makes and attempts this season plus last
  season, under a beta prior toward the league. Prior weight in attempts:
  twos 72, threes 281, free throws 25 (method of moments on 2025-26 player
  totals).
- **Opponent make rate.** Two-point % takes the opponent's two-point %
  allowed, with the two-point total held inside ±12%. No opponent
  three-point % allowed: it worsened the walk-forward.
- **Distribution, computed exactly** (matches a 400k-draw simulation to
  0.08pp):
  - Minutes vary by the measured actual-vs-projected spread for the minutes
    band (2024-26). That spread pulls toward the middle: a 12-20 minute
    projection plays about 0.7 more, a 34+ one about 0.7 fewer.
  - Two-point makes are negative binomial, threes Poisson, free throws come
    in trips of two.
  - A small usage shock is shared by all three attempt types.
- **Scope.**
  - The points prop and the 3PM prop take their probability, fair line and
    lean from this distribution.
  - Combos (PRA, P+R, P+A) take the new points mean as their points
    component; their shape is unchanged.
  - Fantasy Score is untouched.
  - Confidence still reads the player's measured sigma.
- **Measured before shipping** (analysis/nba_points_by_shot/). Walk-forward
  on 2025-26 with the live module, parameters fitted on 2024-25 only (14,019
  player-games, at least 10 earlier games, at least 45 days into the season,
  12+ projected minutes). Lines = k × the last-10 median, k 0.8-1.2:

  | | old (pooled table) | new |
  |---|---|---|
  | Points Brier | 0.23193 | 0.22901 |
  | Points log loss | 0.65763 | 0.65006 |
  | Average P(over) − hit rate | 1.24pp | 0.60pp |
  | Points MAE (mean) | 4.845 | 4.824 |
  | 3PM Brier (median −1 / 0 / +1) | 0.2215 / 0.2216 / 0.1413 | 0.2179 / 0.2190 / 0.1400 |
  | Early season, games 1-9: Brier | 0.23155 | 0.23058 |

  - Better in every shot-mix tercile (low threes, mid, high threes).
  - The gain is the per-player shape: the pooled table on the new mean
    scores 0.23198.
  - Centring the minutes spread would cost Brier 0.2290 → 0.2294 and triple
    the average P(over) error (0.6 → 1.8pp), so it is not centred.
- **Today's slate** (research scan, no post or DB, same inputs both
  versions):
  - Points projections +0.19 on average over 106 lines; 11 leans flip.
  - 3PM −0.14 over 15 lines; 1 flip.
  - Combos about 0; roughly 10 flips each.
  - Checked by hand: Zion Williamson vs IND 22.3 → 23.2 (IND allows the
    2nd-most twos and the 4th-most free throws). Anthony Edwards at MIA
    29.9 → 29.1 (MIA allows the 4th-fewest free throws).
- **Flagged, not changed.** The minutes projection itself carries the pull
  toward the middle for every stat (rebounds, assists, fantasy). It is the
  operator's call whether to correct it.

**2. Data bug fix: the defence table covered only the teams that had played.**
- After opening night `ratings.defense_table` held the six teams with a game.
- The other 24 were "unknown opponent": no defence, pace or market term.
  This hit Brandon Miller vs BKN on the website.
- The six were ranked 1-6 "of 30", so every one counted as an elite defence
  (−5% to −10%).
- **Fix.** Every team from last season is in the table; a team with no game
  yet is n = 0 in the stated early-season rule, i.e. last season's figure.
  Not version-gated: both the current and previous version read the
  corrected table, so projection_prev isolates the points change.

**3. NBA recaps go to each book's NBA channel (bot).**
- Regular season keeps the RECAP_MIN_RATE floor (0) and the phone push;
  preseason has neither.
- A day already announced in the track-record channel under the old rule
  (10/20) is re-posted to its book channel without a second push.
- The old messages stay; Claude does not delete Discord messages.

**4. Website "What the number is built from" (ProjectionsTab, NBA).**
- Sentences instead of raw numbers:
  - minutes and rotation;
  - the opponent's pace as "the 3rd-slowest";
  - teammates out;
  - per stat: form (per game, per minute × minutes);
  - points: shots, make rates (raw and shrunk, with the sample), and points
    from twos, threes and free throws;
  - the defence: "BKN allow the 3rd-fewest threes … (×0.92)", or for the
    other stats "allow the 15th-fewest rebounds to forwards per 100
    possessions (15th of 30) — the middle ten, no change";
  - venue with both averages and game counts;
  - the game total.
- Rank 1 = allows the least, said on the card.
- The header reads "@ BKN" for an away game; it said "vs" for every game.

**Unchanged.**
- Tennis and NFL.
- Selection, caps and the board shape.
- Confidence mechanics and the posted record's rules.


## Entry 39 — The free look works again: the preview clock is public and its window carries a pass (operator 2026-10-21)

**Operator words (2026-10-21).** "the see todays board option is not bringing
me to see the full board"

**What was wrong.**
- Since the member gate was switched on, `/api/preview/status` sat under the
  restricted prefix `/api/preview/`, grouped with the support-only reset. The
  landing page's request for the visitor's clock was refused (401), the
  website fell back to the landing page, and the button looked dead.
- Even with the clock reachable, every member route answers an anonymous
  visitor 401, so the free look would have opened onto an empty app.

**Fix.**
- `/api/preview/status` is public. `/api/preview/reset` stays restricted (and
  token-checked in its handler).
- While the visitor's window is open, the status answer carries a pass: its
  expiry plus an HMAC over it with `APP_SESSION_SECRET`, expiring when the
  window does. The website sends it as `X-Preview-Pass` on every backend call.
- `gate.preview_pass_ok` accepts it on member routes only, never on
  restricted ones, with no database read. A pass dated more than one window
  ahead is refused.
- The window itself is unchanged: 60 s, once per address
  (`PREVIEW_WINDOW_SECONDS`, `PREVIEW_RESET_HOURS` = 0).

**Website (same day).**
- A visitor without an account sees a Free trial button where a member has
  the account button, on phone and desktop.
- It starts the same weekly checkout as the landing page, so the 9/21
  one-trial rule (billing.py) still decides who is handed the trial link.
- The preview bar no longer pins over the app's header; the countdown rides
  in the button.

**Unchanged.** Who counts as a member, enforcement, the restricted routes,
billing and trial rules, and every model.

**Verified.** Scratch gate tests: status public, reset restricted, a fresh
pass goes through on member routes and is refused on restricted ones;
expired, forged and far-future passes refused; members and signed-in
non-members unchanged.

**Deploy.** Backend waits on Railway's platform-wide deploy pause; the website
shipped 10/21.


## Entry 40 — Each scenario's games move with the mismatch (`2026.10.21-margin`): Fantasy Score, Player Total Games Won, game spread (operator 2026-10-21)

**Operator words (2026-10-21).** On Tomáš Machač UNDER 24.5 Fantasy Score
(proj 23.5, 63%), who won 6-2 6-0: "machac was going against an 18 year old
whos hardcourt and indoor hard court elo do not compare to machac in the
slightest. machac 6-2, 6-0'd him. some lower ranked players are seen as far
too good by the model than they actually are, causing fantasy score overs
that sit around 18-20 or even these 'high lines' being looked at improperly".
Ruling on the fix: "Live, new version".

**What was wrong.**
- The win probability was right: shared 0.939 (market 0.954, model 0.904);
  our Elo 0.963.
- Every scenario's games came from ONE pooled mean per tour. A 94% favourite's
  straight-sets win was scored at the tour-average margin, +5.38 on the ATP
  (a 6-4 6-3), the same as a coin flip's. Fair line 23.4, so UNDER 24.5.
- The player's own holds-plus-breaks center could not lift it: it was floored
  at the win-probability-weighted tour margin in 23 of 23 Fantasy Score
  pricings at p ≥ 0.65.
- The mirror image: underdogs' Fantasy Score and games won came out high. A
  heavy underdog's straight-sets loss was priced at the average 7.15 games.
- This is the long-standing residual in the project notes since Fantasy Score
  went live (entry 6): favourites' fair line sitting 2-4 below the book line,
  read then as a games-per-scenario fit question.

**Evidence, without leakage.**
- Our Elo was replayed over all 415,298 corpus results in time order, using
  level seeds only (no current-ranking look-ahead). Each match was read at the
  ratings before its result.
- Sample: 93,067 completed best-of-three tour and Challenger matches with
  legal set scores. Both players had 20+ rated matches, and the replay's first
  year was left out.

  | ATP straight sets, winner's pre-match q | loser games | margin |
  |---|---|---|
  | 0.40-0.50 | 7.04 | +5.48 |
  | 0.70-0.80 | 6.38 | +6.02 |
  | 0.90-0.95 | 5.13 | +7.10 |
  | 0.95+ | 4.31 | +7.85 |

- WTA has the same shape (+6.10 to +9.07).
- The loser-games slope is −0.42 ATP / −0.48 WTA per unit of logit(q), about
  20 standard errors. The straight-sets loser also bends at the extremes
  (significant curvature).
- Tour-level matches reproduce the pooled table to 0.05 games: ATP
  straight-sets loser 7.11 vs 7.15, three-set loser 13.71 vs 13.74; WTA 5.98
  vs 5.99.

**Fix.**
- `props.scenario_games(p, tour, format)` gives both sides' games in each
  scenario at the match's win probability. Winner and loser games in a
  straight-sets match (W2/L2) or a three-setter (W3/L3) are the pooled table
  value moved along the fitted curve in logit(q). The curve is anchored on
  the tour-level population, so an average tour matchup is unchanged.
- For the selected player at p: S1 is W2(p)/L2(p), S2 is W3(p)/L3(p), S3 is
  L3(1−p)/W3(1−p), S4 is L2(1−p)/W2(1−p).
- Player Total Games Won, Fantasy Score and the game spread all read it, so
  one match has one scoreline.
- Best of five keeps the pooled Slam table. `PTGW_SCEN_BY_WP=0` restores the
  flat table exactly.
- Fitted to how matches play out, never to a book line.
- Elo is a noisier read of the true probability than the market-anchored one
  the props use. That flattens a fitted slope, so this errs toward the old
  flat table.

**Effect** (aces 5.5, DF 2.1, hold 0.75).
- ATP Fantasy Score fair line: p 0.94 22.6 → 24.1; 0.85 22.1 → 22.8; 0.50
  unchanged; 0.15 1.3 → 0.6; 0.06 0.8 → −0.7.
- Player Total Games Won P(over 8.5) at p 0.06: 0.402 → 0.254.
- A heavy favourite's P(over 12.5 games) falls (p 0.94: 0.515 → 0.358).
  Measured: winners at q 0.95+ take 12.16 games, against 12.53 on average —
  more 6-x 6-y with no tiebreak.
- Machač on his posted inputs: fair line 23.4 → 24.9, P(over 24.5) 0.367 →
  0.539, so no UNDER. Nurlanuly's games won P(over 6.5) 0.678 → 0.445; he
  won 2.

**Unchanged.**
- Every other prop.
- Win probabilities and the scenario probabilities (p3).
- The player center and its favourite floor.
- Confidence mechanics, caps and the board.
- The breakability spread (bk_scale) still widens or narrows the shape around
  the center. It now does so around the mismatch-dependent shape; the two
  overlap a little in a lopsided match, which is accepted and noted.

**The version bump.**
- `2026.10.21-margin` is model-wide, so nothing on either side is pooled
  with the other.
- Bias correction is per version. The only live one, Total Games −0.209,
  pauses until 50 priced plays are graded under the new version.
- The calibrated-confidence shadow maps are per version. Break Points Won,
  Player Total Games Won and Fantasy Score refit after 30 graded plays each
  (shadow only).

**Verified.** With `PTGW_SCEN_BY_WP=0`, 20,080 of 20,080 mixture outputs are
identical to the committed code (PTGW, Fantasy Score and the game spread;
ATP/WTA/ITF; best of three and five). Best of five is identical with it on.

**Not changed (separate findings).**
- The model part of the win probability gives lower-ranked sides 0.06-0.12
  more than the market, and Elo agrees with the market. At its 0.3 weight
  that is about 2 points of p. It belongs to the Elo signal program and its
  activation rules.
- The holds-plus-breaks center takes its break term from the Break Points Won
  chain rather than the opponent's hold. It is inert for favourites while the
  floor binds.
- Challenger straight-sets losers take about 0.5 fewer games than tour-level
  ones at the same q. The table is tour-level, and that level effect is not
  changed here.

Analysis: `analysis/scenario_wp/` (margin_replay.py runs under `railway run`
on the Postgres service, read-only; fit_margin_wp.py and fit_margin_wp2.py
fit it).


## Entry 41 — NBA recaps back to the track-record channel with @everyone; posted once, durably (operator 2026-10-21)

**Operator words (2026-10-21).** "move nba recaps to post in the track record
with @everyone ping"; "also nba recaps just posted again and it seems they're
stuck in a loop"; "do not post the 10/20 recap again once moved to the track
record".

**The repeat, explained.**
- The 10/20 recaps posted at 2:49 AM ET (the move to the book channels,
  entry 38, item 3) and again at 8:49 AM ET, each with a phone push.
- Both were right after a bot restart. Between restarts the three-hourly pass
  skipped them correctly.
- The only guard was finding the recap in the channel. At 8:49 each NBA board
  channel held one message, the new recap: the earlier one was no longer in
  the channel, so the guard read "not posted" and the recap went out again.
- Each deletion could cost one repost and push. It was not a timed loop.

**Fix.**
- Regular-season NBA recaps post to the track-record channel with @everyone
  and the phone push, beside tennis and NFL. This reverses entry 38, item 3.
- A durable posted mark per slate and book lives on the backend
  (`/api/nba/recap/mark`, bot only, restricted prefix). It is checked before
  posting and written after. The channel read stays as a second guard.
- `NBA_RECAP_SINCE` (default 2026-10-21) is the first slate the rule posts.
  Nothing earlier, the 10/20 recap included, posts again.
- A recap already in the book channel (posted under the morning's rule by a
  bot not yet on this code) is marked and not posted a second time.
- Preseason recaps keep their rule (book channel, no ping, no push). The
  season has started, so it is dormant.

**Unchanged.** Grading, the readiness hold, the floor (RECAP_MIN_RATE=0) and
the recap's contents. The old messages stay; Claude does not delete Discord
messages.


## Entry 42 — Break Points Won reads the head-to-head: in the level, and by direction in the confidence (operator 2026-10-21)

**Operator words (2026-10-21).** On Leylah Fernandez U4.5 Break Points Won, posted
two days running at 80, tonight against Ekaterina Alexandrova: "their h2h she
has only gone under that line once, look into this as i dont like the way the
bot is reading that matchup". Of the options tested on this match: "option 3
seems to make the most sense".

**What was wrong** (live inputs, reproduced exactly offline: P(over 4.5)
0.3335, fair line 4.0, confidence 80.3).
- The head-to-head was DIAGNOSTIC ONLY for the projection. Her break points
  won against Alexandrova (4.62 per meeting at this match's length, 5 meetings,
  all hard) sat beside a 3.56 level built from season rates and moved nothing.
- Yet the confidence composite gave +15 for "H2H data exists on this
  surface", whichever way the meetings pointed. Break Points Won's confidence
  is 0.5 × P(side) + 0.5 × composite, so that term was worth 7.5 points of the
  posted number on a play the meetings contradicted.

**Fix (BP_H2H_ON, default on; 0 restores the old read).**
- The head-to-head level is blended into the mixture's outcome-blind input,
  sample-gated as aces are (`props._h2h_weight`: 20% at five or more meetings
  with statistics, 15% at four, 10% at three).
- The composite's H2H term for Break Points Won is replaced by
  `props.h2h_directional`: the share of meetings that landed on the lean's
  side of tonight's line, from +15 (all agree) to −15 (all contradict),
  scaled by the number of decided meetings like the blends. A meeting exactly
  on a whole-number line counts for neither side. Under three decided
  meetings it scores 0: existence alone earns nothing.
- `get_h2h_stat_avg` returns each meeting's own count (`bp_counts`) from the
  statistics it already reads; no new requests.

**This match.** Level 3.56 → 3.77; P(over 4.5) 0.334 → 0.371 (still UNDER);
H2H term +15 → −9 ("1 of 5 meetings on the UNDER side of 4.5"); composite
94 → 70; posted 80 → 67. Volume tier, not 80, never the ⭐.

**Tested, not changed.**
- Blending the head-to-head three-set rate (3 of 5) into the decider
  probability at the same weight moves this match's P(over) 0.371 → 0.387,
  posted 67 → 66. Match length is not what makes it an UNDER; the season-rate
  level is. Not built.
- The same "+15 for existing" is in the shared tennis composite for every
  other prop. Not changed here; the ruling was for Break Points Won.

**Version.** Rides `2026.10.21-margin` (entry 40), not yet deployed, so no
pick exists under it without this change.


## Entry 43 — NBA confidence uncapped, with the calibrated chance of hitting in shadow; last season's minutes discounted as the early-season prior (`2026.10.22-prior-minutes`, `2026.10.22-uncapped`; operator 2026-10-22)

**Operator words (2026-10-22).** "one thing that needs to change is that 68%
confidence cap, nba confidence needs to be calibrated accordingly, subs arent
gonna understand why the cap exists the way we do"; on holding the 11:00 board:
"theres 2 1/2 hours before 11 why cant it be fixed befkre then"; on the first
build, which posted the calibrated hit chance (52-64 on today's slate): "the
point isnt to tank the confidence numbers, i just want true confidence to show
and have a disbersment of confidence numbers such as nfl and tennis".

**What the graded lines said.**
- Every priced line, graded (entry 35), `2026.10.21-points-by-shot` (the 10/21
  slate): 839 W/L, the model's side hit **47.3%** while its stated P(side)
  averaged **0.62**. Every prop ran high (actual - projection: points -2.3,
  PRA -3.2, Fantasy -3.3). `2026.10.16-early-season` (10/20): 51.1% of 350.
- The stored website boards (qualified rows only), joined to the box scores:
  10/21 projected **+3.3 minutes** per player (median +2.9, 68.5% of players
  over-projected; 9 of 18 teams by 2+). 75% of plays leaned OVER and the
  OVERs hit 42.6%; the UNDERs 66.7%. 10/20 (3 games) was on target.
- History (two transitions, same-team players with 15+ min and 10+ games last
  season): games 1-10 ran **0.959 / 0.949 x last season's minutes**
  (2024-25 / 2025-26, n = 218 / 221); opening night 2.1 minutes below on the
  mean; team changers 0.90. Per-minute RATES did not fall (points 1.02,
  rebounds 1.00, assists 1.00). The early-season prior was last season's
  full-season minutes, undiscounted.

**Fix 1 — `2026.10.22-prior-minutes`.** The early-season minutes prior is last
season's full-season mean x `PRIOR_MINUTES_RATIO` 0.954 (env
NBA_PRIOR_MINUTES_RATIO). Rates unchanged. Team changers still drop the prior.
The opener's extra drop is not modelled apart: the prior's weight halves after
one game and by 10/22 all but two teams had played. On the 10/20-10/21 board
lines re-priced as of tip-off (345 lines, 10 games; the re-price reproduces the
stored projections, median ratio 1.0002), the leans hit 53.6% (61% OVER)
against 51.6% on the previous build and 49.6% as posted.

**Fix 2 — `2026.10.22-uncapped`.** The early-season ceilings (68 on a player's
first game, 72 until 10 games) no longer cap the posted confidence
(`calculate_confidence(early_cap=False)`). The number is the framework's own,
as tennis and NFL post theirs: the additive evidence score held to the
edge-to-variance grade, the variance/sample caps and the per-prop ceilings
(combos and Fantasy 80, threes 88). The ceilings only ever lowered a number
above them, so the same plays clear MIN_CONF 60 / COMBO_MIN_CONF 68. The board
ranks by it, then edge in sd. `confidence_prev` keeps the capped number.

**In shadow: the calibrated chance of hitting** (`conf_shadow` on every row and
pick, never posted): logit(P_hit) = k x logit(P_side), pushes taken out first,
P_side the model's own probability of its lean.
- k is fitted per model version on that version's graded priced lines
  (`src/nba_priced.slope_fits`, MAP, prior N(0.36, 0.15^2), served as "slopes"
  on `/api/nba/calibration`, with the OVER / UNDER hit rate beside it); a
  version's own k is used once it has 150 graded lines, else 0.36. Never
  pooled across versions.
- 0.36 is the fit on the 345 re-priced lines (game-bootstrap 90% interval
  -0.02 to 0.82). Log loss there: raw P_side 0.707 (worse than a coin flip,
  0.693), calibrated 0.686. At k = 0.36 a P_side of 0.60 / 0.70 / 0.80 / 0.90
  reads 54 / 58 / 62 / 69.

**Today's slate on this build** (research scan, ~09:55 ET, nothing posted or
recorded): 170 PrizePicks lines priced, leans **51% OVER / 49% UNDER**, median
projection +1.2% over the line (the 8:11 stored board, qualified rows only,
read 93% OVER at +20.5%). 21 qualify; posted confidence 61-77 (61 x2, 64, 65
x4, 69, 70 x4, 71 x4, 73 x2, 75 x2, 77), where the capped build showed 68s and
72s.

**Watched, not fitted — and stronger than first written.** The qualified
plays still lean OVER (86% today): they are the lines furthest below the model,
where the book often knows a minutes limit or a role change. On the
10/20-10/21 re-price (qualified rows only) an OVER term in the calibration
fitted -0.43 (game-bootstrap 90% -0.92 to -0.09), and the 10/20 qualified rows
split the other way (OVER 55.6%, UNDER 46.7%, n = 57). But ALL priced lines,
graded, split OVER-weak on BOTH nights (the slope fit's own report after
deploy): `2026.10.16-early-season` OVER 43.8% of 178 / UNDER 58.5% of 171;
`2026.10.21-points-by-shot` OVER 42.7% of 550 / UNDER 55.6% of 286. Those
versions projected minutes undiscounted (fix 1 lowers early-season projections
~4.6% on a player's first game, less after it); whether an OVER lean is still
weak on this build is the first thing the per-version report shows. Not fitted
into the posted number: the operator's ruling is the framework's own number.

**Unchanged.** Selection (probability, edge and confidence bars), projections
other than early-season minutes, the record, grading.


## Entry 44 — NBA: /nbaslate removed, /nbaspread and /nbamoneyline added, /nbaprop stops fetching per call; tennis Underdog board off (operator 2026-10-22)

**Operator words (2026-10-22).** "/nbaslate needs to be removed as a useable
command that will eat away at proxy usage"; "/spread the way tennis is setup
needs to be available"; "also a /moneyline needs to be present for NBA";
"also shut down underdog posting in discord, their lines carry no value at
all", then "shutdown underdog posting only for tennis i wasn’t specific
enough".

**Commands.**
- `/nbaslate` is gone: it fetched ESPN's scoreboard on every use.
- `/nbaspread team opponent spread [venue]` and `/nbamoneyline team opponent
  [odds] [venue]`, built from the team model in `nba/games.py`: points scored
  and allowed per 100 possessions crossed at the pace both teams play, last
  season blended in until 30 team games (ratings.py's 10-game prior), home
  court, margin Normal over whole points (whole-number spreads push). Fitted
  walk-forward on 2025-26 (1,225 games): HCA +1.75, sd 14.58, shrink 0.914;
  margin MAE 11.46, P(win) Brier 0.2064 / log loss 0.6012 out of fold (home
  court alone 0.2489 / 0.6909); cover calibration at ±3 / ±6 within 2 points.
  `analysis/nba_team_games/walkforward.py`.
- Neither command fetches anything: team logs come from the cache the board
  keeps warm; the venue defaults to the schedule the bot already holds
  (`client.upcoming_cached`, then the tracker's slate), else neutral, and the
  card says which. The cards carry "Team ratings only — tonight's injury
  report, rest and recent trades are not in this number."
- `/nbaprop` reads the held schedule first and fetches only when it has no
  game for the player's team; its injury report is reused for 10 minutes
  (`NBAPROP_INJ_TTL`). It used to make 4-8 proxied requests per call.
- The how-to card's text lists /nbaspread and /nbamoneyline in /nbaslate's
  place. The card already posted in the channel is not edited by this entry.

**Tennis Underdog off.** `TENNIS_UNDERDOG_ENABLED` (code default off) stops the
4:30 PM tennis Underdog board, its startup post and top-up at the one choke
point (`_post_underdog_board`), and the 3:45 PM pre-warm. NBA and NFL Underdog
boards are untouched. Underdog plays already posted still grade and recap.


## Entry 45 — NBA and NFL projections shared between the website and Discord; proxy reads held (operator 2026-10-22)

**Operator words (2026-10-22).** "is there a way so that if a projection is ran
on the website or discord they cache into one another? for all sports? this
speeds up projection time and reduces proxy usage".

**Tennis already did.** Discord and the website both price tennis through the
backend's /api/prop/calculate, whose 30-minute cache (`_PROJ_CACHE`) is keyed
on the fields both send (player/opponent ids, prop, line, tour, surface, court,
qualifying, indoor, spread). The bot's board pricer and the website's board
rows send the same payload (FREEZE_LOG 28), so either answers the other. The
backend is one uvicorn worker, so that is one cache. Unchanged.

**NBA and NFL did not.** The bot computes them in its own container (board
scans, /nbaprop, /nflprop) and the website in the backend's; neither kept the
answer, and each read its own schedule, injury report and lines through the
proxy:
- /nbaprop: the whole PrizePicks NBA board (for team and position), the ESPN
  schedule and the injury report on every call;
- /nflprop: the whole PrizePicks NFL board and nine ESPN schedule days on every
  call;
- the website's /api/nba/project: the schedule and the injury report on every
  request; /api/nfl/project: nine schedule days on every request.

**Built (`backend/projshare.py`).**
- One store in the backend process, read and written by the backend's own
  /api/nba/project and /api/nfl/project and, over GET/POST /api/projshare
  (service token), by the bot.
- Every scheduled bot scan writes every line it priced: the NBA 11:00 board,
  15:00 rescan and 45-minute website refresh (all priced rows), the NFL board
  and its website refresh. /nbaprop and /nflprop read before computing and
  write what they compute (under the typed name and the game log's name).
- Key: sport | code fingerprint | player | prop | line | opponent | game date
  (ET). The line in the key means a moved line re-prices (tennis's rule). The
  fingerprint is a hash of the sport package's source, so the bot and the
  backend share only while they run identical code — nothing crosses a deploy.
  The book is not in the key (the projection does not depend on it).
- 50-minute life (`PROJ_SHARED_TTL`; the NBA website board re-prices every 45),
  3,000 entries (~6 KB each). A failure, an error or a skipped row is never
  stored.
- Checked on today's slate: 60 of 60 board-row keys equal the key a request for
  the same player, prop and line builds from the schedule.

**Proxy reads held.** /nbaprop and /nflprop reuse the book's board and the NBA
injury report for 10 minutes (`NBAPROP_INJ_TTL`); the website's NBA projection
reuses the held schedule and a 10-minute injury report (`NBA_INJ_SHARED_TTL`);
`nfl.client.upcoming_week` is memoised 10 minutes (`NFL_SCHEDULE_TTL`) for every
caller, and a memoised copy drops any game that has kicked off. The scheduled
NBA board and rescan still read the injury report fresh before posting.

**Unchanged.** Every model, every number, the boards and the record.


## Entry 46 — Slow mode: one manual website projection per member every 2 minutes; prop-card shortcuts exempt (operator 2026-10-22)

**Operator words (2026-10-22).** "there needs to be a 2 minute slow mode
cooldown for website projections being ran manually by users not when
clicking on the prop card shortcut".

**What counts.** Only the Projections tab's Run button (tennis, NBA, NFL forms).
A prop card opens the same form pre-filled and runs it through the auto-run
path, which never checks or starts the wait; the board pricer, the prop page
and every bot call never touch it.

**Website** (`frontend/src/mobile/slowmode.js`). The button shows
"Slow mode · m:ss" and is disabled until the window ends, with one line under
it ("one projection every 2 minutes; prop cards open without waiting"). The
clock lives in localStorage, so a reload or a second tab does not reset it. A
request that FAILS clears it (a failure costs no wait); the server's own 429
restarts it from Retry-After.

**Backend** (`main.py _slow_mode_check`, on /api/prop/calculate,
/api/nba/project, /api/nfl/project). A request marked X-Proj-Manual: 1 starts
its member's window — the signed-in identity, else the address — and a second
marked request inside it gets 429 with Retry-After and a readable message.
Unmarked requests (card shortcuts, the board, the bot), service and admin
requests are never held. `PROJ_SLOW_MODE_S` (default 120; 0 turns it off).
Tested: first marked run passes, second is 429 Retry-After 120, a card
shortcut inside the window passes, another visitor passes.


## Entry 47 — The NBA board posted ten OVERs: two confidence reads favoured OVER by construction (`2026.10.22-recency`, `2026.10.22-fair-edge`; operator 2026-10-22)

**Operator words (2026-10-22).** "the prizepicks board posted all overs, look
into this and then repost the prizepicks nba board"; "exclude all of the
prizepicks plays logged just now".

**What happened.** The 11:00 PrizePicks board posted ten OVERs (ids 226-235,
⭐ Harden). Today's 168 priced lines leaned 82 OVER / 86 UNDER, but 58 OVERs
cleared the bar against 8 UNDERs, and the board ranks by confidence.

**Cause 1 — "recent form" was last season.** The confidence scores +5 when
recent form agrees with the lean and -8 when it does not. The early-season
form window is the player's last 20 games across two seasons — in October,
last season — and this autumn's lines sit below last season's averages, so it
gave +5 to 74 of 82 OVER leans and -8 to 43 of 86 UNDERs: a 13-point swing on
the ranked number. **Fix (`2026.10.22-recency`):** early season, the read
compares THIS season's games (`stats_current`) with the line and scores 0
until `RECENCY_MIN_CURRENT` (3) games this season.

**Cause 2 — the edge was graded from the mean.** The lean, the published
projection and edge_sd use the fair line (the median); the confidence's
edge-to-variance grade, coin-flip check and lean used the mean. These stats
skew up, so the mean sat further above an OVER's line and closer to an
UNDER's. **Fix (`2026.10.22-fair-edge`):** graded from the fair line.

**Today's slate, both fixes** (research scan, nothing posted or recorded):
qualified 39 OVER / 27 UNDER (was 58 / 8); median confidence OVER 64, UNDER 59
(was 69 / 56); top ten 7 OVER / 3 UNDER. What remains is the model's own read:
49 OVERs at P(side) 0.60+ against 30 UNDERs.

**Record.** The ten 11:00 PrizePicks picks (ids 226-235) are excluded
(operator); the Underdog board (236-237) stands. The board is reposted on this
build and the repost's picks are the record.


## Entry 48 — A break-point line at 0.5 never holds the ⭐ (operator 2026-10-22)

**Operator words (2026-10-22).** "for todays tennis board, make sure any
breakpoint lines at 0.5 are excluded from being a pick of the day"; on forcing
the deploy inside the 15:30-17:15 window: "Force it now".

**Change (`pick_of_day._star_eligible`).** Any "Break Points" prop with a line
at or below `STAR_BP_MIN_LINE` (0.5) is not ⭐-eligible. It still ranks on the
board and in the 3x. Every ⭐ path (the BP-preferred pick, the promotion and the
excluded-player fallback) goes through `_star_eligible`.

**Deploy.** Forced inside the window at ~15:50 ET, operator's order. Tennis
Underdog is off since entry 44, so nothing ran between 15:30 and the 16:45 warm.

**Raised the same hour, ruling: fix the model, leave the board.** James
Duckworth OVER 0.5 Break Points Won vs Stefanos Tsitsipas (Almaty, indoor hard)
priced at confidence 76 on P(over) 0.61 — the data-quality half (84) carries it.
His returner inputs come from Challenger-level opposition: return games won
+36.8% vs the tour average (Tsitsipas +5.3%) and break points generated 6.50 a
match quality-adjusted (tour 5.3), so C1 reads 4.60 opportunities against a
server who faces 3.94 on hard. Operator: "i would never consider taking that
player at all, and if i did it wouldnt be over"; ruling "Leave him; just fix the
model". The returner-side opponent-quality fix is to be built and measured as a
new model version for the operator's OK.


## Entry 49 — Aces and double faults from the point level; Fantasy Score takes their full distribution (`2026.10.22-ace-points`; operator 2026-10-22)

**Operator words (2026-10-22).** "Tennis fantasy score is underrating big
servers, especially on indoor hard courts ... Fix how we project aces and how
they feed fantasy score, and push it live. No shadow mode. We have a full
season of tennis data to prove it on before deploying" (the full STEP 1-3 spec
is in the session); "if it loses anywhere specific ... still ship the parts that
win and tell me exactly where it lost".

**Stored scoring rule (quoted, `features._fantasy_score`, PrizePicks — the only
book we price tennis Fantasy Score for; no Underdog tennis fantasy market is
mapped):** FS = 10 + (games won − games lost) + 3·(sets won − sets lost) +
0.5·aces − 0.5·double faults. No match-win or tiebreak bonus; best of five only
in the men's Grand Slam main draw.

**What the current model was** (`src/ace_ratings`, FREEZE_LOG 29/30): aces per
SERVICE GAME, decayed (half-life 365 days), shrunk with a fixed 63-game prior,
× the projected Total Games ÷ 2, × the returner's aces-allowed factor, pace,
altitude, indoor (+11%), surface and tour; Poisson spread inside Fantasy Score.

**What the full-season replay found** (analysis/ace_points: 101,033 matches
2024-01..2026-10-18 from the stat corpus; every number from before its match;
88,936 board-level server records; fitted 2024-07..2025-12, scored on the 36,956
records of 2026):
- The current model did NOT badly under-project big servers on average: top
  10% of servers 7.80 projected vs 8.20 actual (−5%); indoor hard top 25% 8.52
  vs 8.49 (level). Its weakness was the SHAPE: a Poisson spread is too thin for
  ace counts (dispersion r ≈ 5.7 ATP / 4.4 WTA), so its over/under calls on big
  servers were worst exactly where the operator saw it — indoor hard top 25%:
  59.3% hit.
- Fantasy Score in the replay is well calibrated by favourite strength (within
  ±0.4) and on high lines (lines 22-26: model P(over) 0.41, actual 0.42). Aces
  move Fantasy Score by half a point each; the ace changes here move it ~0.1 —
  the high-line UNDER leans on today's board are the scoreline, not the aces.
  The live record's FS 41% (83 graded, 2026.10.18-fs, real lines) is not
  reproduced on synthetic lines; reading its graded rows is the next step.

**The new model (`src/ace_points`, frozen from analysis/ace_points/params_final.json):**
1. Aces per SERVICE POINT, decayed (half-life 180 days, chosen on the
   validation window), at three levels — all surfaces, surface, indoor/outdoor
   hard — each shrunk by the service points behind it: all-surface toward the
   tour rate at 50 pseudo-points (a proven server is barely pulled), surface and
   indoor/outdoor toward the level above at 1,600 / 3,200 (short surface samples
   are mostly noise). Strengths fitted on the validation window.
2. Returner aces allowed per return point against each server's expectation,
   joint scale (FREEZE_LOG 30), shrunk at 50 expected aces.
3. The event's own ace factor (aces there vs expectation, 2-year half-life,
   shrunk at 25), plus indoor, altitude, surface, strength × surface terms.
4. × EXPECTED SERVICE POINTS: expected games from the scenario construction at
   the shared win probability, × the server's points per service game and the
   returner's, hold and return strength, best of five.
5. Negative binomial (r ATP 5.66 / WTA 4.39); Fantasy Score takes the mean AND
   the variance. Double faults the same way per second serve (r ≈ 6.0), and they
   feed Fantasy Score.
Coefficients fitted with recent records weighted (half-life 180 days).

**2026 holdout, shipped configuration (lean = projection mean vs the
trailing-ten line, production's rule):**

| | aces actual / current / new | MAE cur → new | hit cur → new | Brier cur → new |
|---|---|---|---|---|
| all (36,956) | 3.95 / 4.01 / 3.93 | 2.086 → 2.044 | 64.3% → 65.7% | 0.2175 → 0.2092 |
| top 25% servers | 6.83 / 6.65 / 6.59 | 2.940 → 2.885 | 65.9% → 68.1% | 0.2127 → 0.2040 |
| top 10% | 8.20 / 7.80 / 7.75 | 3.316 → 3.258 | 67.2% → 69.0% | 0.2096 → 0.2022 |
| indoor hard | 5.46 / 5.64 / 5.43 | 2.627 → 2.566 | 59.9% → 62.2% | 0.2392 → 0.2247 |
| indoor hard top 25% | 8.49 / 8.52 / 8.24 | 3.463 → 3.339 | 59.3% → 64.7% | 0.2389 → 0.2209 |
| outdoor hard | 4.54 / 4.62 / 4.61 | 2.287 → 2.230 | 63.5% → 65.1% | 0.2225 → 0.2118 |
| clay | 2.87 / 2.98 / 2.89 | 1.736 → 1.706 | 65.3% → 66.7% | 0.2108 → 0.2037 |
| grass | 5.52 / 5.22 / 4.82 | 2.504 → 2.507 | 66.5% → 67.0% | 0.2087 → 0.2128 |

Fantasy Score, both models through the same scenario construction: MAE 8.502 →
8.502, hit 64.1% → 64.0%, Brier 0.2198 → 0.2198 — no measurable change.

**Where it lost — grass, which stays on the ace ratings.** Distance and Brier
worse (2.507 vs 2.504, 0.2128 vs 0.2087) and the mean 13% low (4.82 vs 5.52):
the grass season is five weeks a year, so its surface level and event factors
are thin. Also stated: both models stay ~5% under the very top servers on
average (top 10%: 7.75 / 7.80 vs 8.20).

**Not changed.** The posted Double Faults prop (its df-serve forward test runs
to 11/02); the new double faults feed Fantasy Score only. The level adjustment
across every prop (operator, same evening) is a separate rebuild.

**Verified.** The production replay reproduces the study's sums and rates
exactly on sample 2026 records (analysis/ace_points/verify_production.py).
Built at startup and daily 06:20 ET; until built, aces fall back to the ratings.

## Entry 50 — The match win probability's model share is the level-calibrated Elo (`2026.10.22-level-wp`; operator 2026-10-22)

**Operator words (2026-10-22).** "Our tennis projections treat a player's stats
the same no matter what level they were earned at ... use Elo as the strength
measure, recalibrated across levels ... backtest new vs current ... ship what
wins live (no shadow) and report where it loses" (full spec in the session);
"move forward with the fixed plan leave rescans off for now". The plan
reported to the operator: the cross-level win probability first (it drives
Fantasy Score, games won, total games and breaks), then each stat translated
by level, one prop at a time, each its own model version.

**What production used.** `_mwp` = 0.7 × de-vigged market + 0.3 × the model
share, or the model share alone with no moneyline (FREEZE_LOG 18). The model
share was `props._estimate_win_prob`: ranking 40% / win rate 25% / serve-return
dominance 25% / form 10%, a fixed tier gap for strength of schedule, surface
affinity. Our own Elo (src/elo, FREEZE_LOG 17) was shadow-only.

**What the measurement found** (analysis/level/; the WHOLE results corpus,
415,618 results 2021-10..2026-10, pulled read-only through the stat-corpus
export's new results mode; replayed with the production Elo code, which
reproduces the stored ratings to a median 4 Elo points, 2.7 for players with
50+ matches):
- Raw Elo is calibrated within a level but not across: 2026 (74,687 completed
  matches) — ATP tour v Challenger 57.3% predicted / 62.0% actual, tour v ITF
  68.8 / 73.0, Challenger v ITF 62.4 / 64.8; WTA tour v 125 55.4 / 60.2, tour v
  ITF 61.5 / 65.7. Same-level matchups calibrate.
- On the 274 posted-pick matches that logged it (record of 10/21, model_wp),
  the old model share scored log loss 0.6202 alone against 0.5751 for raw
  Elo, and its 0.3 share left the production blend WORSE than the market
  alone: 0.5718 v 0.5623.

**The fix (`src/elo/levels.py`).** A player's level = mean level of his/her
matches in the previous 365 days (ATP/WTA 2, Challenger / WTA 125 1, ITF 0).
logit p = a·x + c·x·Lmax + b·tanh(dL), x = logit(raw Elo, surface-blended),
dL = level difference, Lmax = the higher level; per tour, no intercept
(symmetric). Refitted DAILY 06:40 ET on the last 365 days of completed
matches, each probability taken before its result in a full seeded replay
whose end state also supplies the pick-time ratings (one pass for both — and
it includes results the incremental Elo refresh skips when they land after
its timestamp watermark). Monotone by construction: a `dL·|dL|` form fitted
marginally better (ATP 0.5761 v 0.5763) but turned negative past dL ≈ 1.5 — a
tour regular marked DOWN against an equally rated ITF player — and was
rejected. Latest fit (offline, same code): ATP a 1.159, c −0.187, b 0.484;
WTA 1.218, −0.115, 0.339 — slope 1.16 at ITF level, 0.79 at tour level; at
equal Elo the level gap adds +0.21 / +0.35 / +0.44 logit at dL 0.5 / 1 / 2.

**2026 holdout (monthly refits on the trailing 365 days — what the daily
refit does; a fixed 2022-25 fit over-corrected and was rejected):**

| | raw Elo | calibrated | actual |
|---|---|---|---|
| log loss ATP / WTA | 0.5792 / 0.5681 | 0.5763 / 0.5649 | |
| ATP tour v Challenger (1,635) | 57.3% · 0.6292 | 61.4% · 0.6221 | 62.0% |
| ATP tour v ITF (267) | 68.8% · 0.5712 | 73.9% · 0.5602 | 73.0% |
| ATP tour v tour (1,726) | 0.6309 | 0.6296 | |
| WTA tour v 125 (462) | 55.4% · 0.6051 | 59.3% · 0.6005 | 60.2% |
| WTA tour v ITF (1,489) | 61.5% · 0.5733 | 67.3% · 0.5694 | 65.7% |
| WTA tour v tour (1,989) | 0.6080 | 0.6083 | |

Every favourite band within about a point of its actual. Posted-pick matches
(274; 266 with a market read): calibrated share alone 0.5690 (old 0.6202);
blend 0.5718 → 0.5623; the 96 cross-level ones 0.5502 → 0.5401; version
2026.07.23-bp-a2 (232) 0.5681 → 0.5554.

**The props on it** (analysis/level/props_level_check.py: the ace study's
36,956 server records of 2026, shipped aces/double faults, the production
scenario construction, only the win probability changed, no market — live
effect ≈ 0.3 of this):

| | FS mean raw → cal (actual) | FS hit | FS Brier | PTGW bias |
|---|---|---|---|---|
| ATP all | | 64.9 → 65.5% | 0.2167 → 0.2152 | −0.16 → −0.14 |
| ATP tour v Challenger | 13.06 → 14.03 (14.30) | 63.1 → 65.1% | 0.2229 → 0.2194 | +0.29 → +0.05 |
| ATP Challenger v tour | 9.51 → 8.54 (8.56) | 64.4 → 66.3% | 0.2177 → 0.2153 | −0.17 → +0.07 |
| WTA all | | 65.3 → 65.6% | 0.2130 → 0.2118 | −0.02 → +0.05 |
| WTA tour v 125 | 10.52 → 11.51 (12.02) | 62.0 → 62.4% | 0.2200 → 0.2181 | +0.42 → +0.19 |
| WTA 125 v tour | 7.73 → 6.74 (6.22) | 64.8 → 65.9% | 0.2146 → 0.2115 | −0.32 → −0.01 |

**Where it loses.** ATP tour v tour Fantasy Score distance 9.02 → 9.14 (hit
63.5 → 64.0% and Brier 0.2215 → 0.2212 both improve: the tour-level slope
pulls the median toward the middle); WTA 125 v 125 FS hit 67.5 → 66.7% (232
records); Total Games bias in ATP ITF v tour +0.21 → +0.46 (235) and WTA
overall −0.05 → +0.10; WTA tour v tour log loss 0.6080 → 0.6083 (flat).

**Wiring.** main.py's shared win probability: the estimator still runs (its
number is logged and returned as `match_win_prob_estimator`); when both
players are in the package the model share becomes the calibrated Elo
(`match_win_prob_model_source` = "elo_level"), else it stays the estimator.
Every consumer of the model share (FS, PTGW, BP, Total Games, Aces' length,
the game spread, the shadow layer) reads the one number, so they move
together. Returned beside it: raw Elo, each side's 365-day level. Market
weight unchanged (0.7). Signal 2's shadow (raw Elo replacing the model share)
now compares raw Elo with the calibrated share. `LEVEL_WP=0` restores the
estimator. Status / lookup / rebuild: `GET /api/admin/elo_levels`.

**Model version** `2026.10.22-level-wp` (per-version bias and calibration
maps start over, as every version does).

## Entry 51 — ATP Break Points Won's matchup level from opponent-adjusted break rates (`2026.10.22-bp-points`; operator 2026-10-22)

**Operator words (2026-10-22).** The level program (Entry 50): "a player's stats
... weighted by the level of the opponents they were earned against ...
backtest new vs current ... ship what wins live (no shadow) and report where it
loses"; "move forward with the fixed plan". Break Points Won was 7 of the 10
plays on the 10/22 board, and the motivating case is one (James Duckworth BPW
OVER 0.5 at 76 against Stefanos Tsitsipas, indoor hard — FREEZE_LOG 48).

**What production does.** `props.project_break_points` C1-C6: the opponent's
break points faced per match × the returner's conversion × serve-quality gates,
from per-player Sofascore averages that are not adjusted for the opponents they
came against (its own comment: "return rates are not opponent-adjusted (a
Challenger returner faces weaker serves)"); the level then scales the four
scenario means of `bp_scenario_mixture` at the shared win probability.

**The rebuild (analysis/bp_points/, `src/bp_points.py`).** Unit = the RETURN
GAME (a converted break point ends the game; breaks = the server's break
points faced − saved). A walk-forward replay of the stat corpus (97,582
matches, 116,860 returner records) keeps per player and level (all / surface /
indoor-outdoor hard), decayed at a 365-day half-life: the returner's breaks
over what his/her servers would have conceded to an average returner, the
server's breaks conceded over what his/her returners would have broken — one
scale from ITF to tour. Shrinkage 30 / 300 / 300 (chosen on 2025 H2); breaks
per return game = exp(w·[1, log returner, log server, log tour rate on the
surface/court, WTA]), Poisson on 2024-07..2025-12: w = −0.6087, 1.0235,
1.0733, 0.5684, 0.2196. The mixture's level = base_pop × rate / tour-level rate.

**2026 holdout (36,936 records).** Break-rate accuracy (actual return games):
deviance 1.327 (raw-rate method, production's approach replicated on the same
data) → 1.281, MAE 1.439 → 1.405 breaks, better in every matchup cell; ATP tour
v Challenger mixture mean 2.52 → 2.64 (actual 2.68). Through the production
mixture at the level-calibrated win probability, against trailing-10 lines, the
two TIE (hit 65.0% / 65.0%, Brier 0.2161 / 0.2162): the mixture already
conditions breaks on the outcome through the win probability.

**Against production's own numbers** (the 153 posted BPW picks that logged
`bp_base_proj` / `bp_p_over` / `p_sel`, 2026-09..10-18; same p_sel, line and
mixture, only the level differs; production chose these plays, which flatters
the comparison against it): production Brier 0.273 / log loss 0.747 (it said
64% for the posted side; the side won 53%) vs 0.253 / 0.704.
- ATP (59): 0.281 → **0.221** (raw-rate 0.224). SHIPPED.
- WTA (94): 0.269 → **0.274** — LOST (raw-rate 0.262; on the 2026 replay WTA
  raw-rate also edges it). WTA keeps the chain.

**Rejected.** Explicit level terms on top of the adjusted rates (each side's
365-day level, the gap, the event level): best at the rate level for ATP
cross-level matchups but worse through the mixture (2026 Brier 0.2184 v
0.2162; posted 0.258) — they count the level gap the win probability already
carries. Re-fitting the mixture's scale exponent and loss weight: no gain
worth a second change.

**Where it loses.** WTA (above). On the 2026 replay the adjusted rate is
slightly behind the raw-rate method on tour v tour (ATP Brier 0.2008 → 0.2019,
same-level means within 0.07 breaks) while ahead cross-level (ATP tour v
Challenger 0.2235 → 0.2211).

**The motivating case.** Duckworth returning v Tsitsipas, indoor hard, his win
probability 0.26: Tsitsipas's server factor 0.52 (half the average break rate
conceded), Duckworth's returner factor 0.98; level 1.12, P(OVER 0.5) 0.549 —
below the 57.74% break-even; production priced it 0.58-0.61.

**Wiring.** main.py's Break Points Won branch: for ATP, when both players
have statistics, the level is `bp_points.matchup(...)["base"]`; the chain still
runs and is returned as `bp_chain_base` with the new inputs under `bp_points`;
the indoor ×0.96 is not applied on top (the rate is indoor-specific) and the
display step's indoor factor stays off; the head-to-head multiplier and blend
(FREEZE_LOG 42) still apply. Built at startup when missing or stale, then daily
06:30 ET; until built, the chain stands. `BP_POINTS=0` restores the chain.
Status / one matchup: `GET /api/admin/bp_points`. Verified: the production
replay reproduces the study's sums exactly and its rate to 3e-4
(analysis/bp_points/verify_production.py).

## Entry 52 — Aces by level: a level correction on the point-level ace rate, refitted daily (`2026.10.22-ace-levels`; operator 2026-10-22)

**Operator words (2026-10-22).** "keep fixing aces by level" (after the first
pass was reported tested and not shipped).

**What was wrong.** The point-level model (Entry 49) puts every server and
returner on one ITF-to-tour scale, but on 2026 its averages still ran by level
(ATP, shipped model): tour server v tour returner 6.82 projected / 7.09 actual,
v Challenger returner 5.60 / 6.09, v ITF 5.06 / 5.66; Challenger server v tour
returner 5.57 / 5.42; ITF server v Challenger returner 3.83 / 3.61.

**First pass, rejected** (analysis/ace_points/level_terms.py): L_srv, L_ret and
tanh(L_srv − L_ret) inside the 2024-07..2025-12 rate fit — fixed tour v
Challenger but overshot the reverse cells, overall hit 66.1% → 65.8%.

**What the residuals said.** An ADDITIVE drift, not a gap: tour servers run
~5-6% high against every returner level, each step down in the returner's
level adds ~3-4%; and, as with the Elo (Entry 50), a fixed early fit over-
corrects because the joint scale matures — so the correction is REFITTED.

**The fix (`src/ace_points.py`).** rate × exp(c + a·L_server + b·L_returner),
per tour, L = the mean level of the player's matches in the previous 365 days
(src/elo/levels; ATP/WTA 2, Challenger / WTA 125 1, ITF 0). Refitted at every
daily build on the last 365 days of board-level matches: Poisson, exposure =
the actual service points × the shipped rate (so match length stays the
shipped model's), on the records where both levels are known; pricing reads a
missing level as tour. The build's own replay supplies the pre-match rates
(one `_rate` function for the build and pricing); the levels come from every
result, not only the matches with statistics. Latest window (the 365 days
before October, offline): ATP c −0.013, a +0.113, b −0.095; WTA +0.003, +0.068,
−0.060 (study: −0.018 / 0.115 / −0.094; −0.001 / 0.069 / −0.059).

**2026 holdout** (analysis/ace_points/level_forms.py, monthly refits on the
trailing 365 days — what the daily refit does):

| ATP cell (server v returner) | actual | shipped | corrected |
|---|---|---|---|
| tour v tour (3,386) | 7.09 | 6.82 | 6.97 |
| tour v Challenger (1,584) | 6.09 | 5.60 | 6.07 |
| Challenger v tour (1,581) | 5.42 | 5.57 | 5.30 |
| tour v ITF (233) | 5.66 | 5.06 | 5.90 |
| ITF v tour (210) | 3.84 | 4.46 | 3.90 |
| ITF v Challenger (2,955) | 3.61 | 3.83 | 3.60 |

Brier at the trailing-ten line ATP 0.2083 → 0.2078, WTA 0.2115 → 0.2113; log
loss ATP 0.6023 → 0.6012. Fantasy Score (analysis/level/props_level_check_k2.py,
same win probability, only the aces changed): MAE better in nearly every cell
(ATP all 8.604 → 8.588; ATP tour v Challenger 8.758 → 8.703, its mean 14.03 →
14.26 against 14.30 actual); hit and Brier unchanged.

**Where it does not win.** The board-posted kind of play — projection 10%+
off the line, lean mean-vs-line — hits the same: ATP 69.2% → 69.2% (19,126),
WTA 67.7% → 67.6%. Inside that, tour v Challenger 72.3% → 71.7% (1,268) and
WTA tour v Challenger 77.0% → 76.0% (379), Challenger v ITF 69.2% → 68.1%,
against Challenger v tour 69.7% → 70.7% and ITF v Challenger 68.9% → 70.2%.
The reason (analysis/ace_points/tail_check.py): the shortfall sits in the
TAIL — a tour server's median is right (tour v Challenger: actual median 5.0,
projected 5.1) but 12+ ace nights come more often (11.9% v 10.2%) — so a
correct mean pushes more plays near the line to OVER, which the skew does not
reward under a mean-vs-line lean. A spread by matchup level was fitted and
added nothing (≤ 0.001 Brier).

**Not changed — the operator's call.** Taking the ace lean from the negative
binomial P(over) (the median rule Fantasy Score, games won and break points
use) lifts all-play hit ATP 65.9% → 66.9%, WTA 65.2% → 66.0% with this
correction (posted-like plays unchanged), but it needs the displayed
projection to become the median rather than the average, which would read
lower for big servers.

**Wiring.** `project()` returns `level_factor`, `server_level`,
`returner_level`; the correction and its fit stats are in the stored table
(`level_corr`) and `GET /api/admin/ace_points`. Fantasy Score takes the
corrected aces through the same projection. Grass stays on the ace ratings
(Entry 49). `ACE_LEVEL_CORR=0` restores the shipped rate.

## Entry 53 — Aces on the first-serve basis; the Aces prop stops adding the old indoor/altitude boosts on top (`2026.10.22-ace-first-serve`; operator 2026-10-22)

**Operator words (2026-10-22).** "big servers shoukdnt be displaying lower
unless circumstances allow it" / "aces are how many aces a player can generate
per point on average and per game average and per set on a given surface based
on 1st serves in" / "the opponent whos returner stats affect the aces depend on
how many aces that player allows per point per game and per set based on 1st
serves returned" / "the scaling calibration per tour gives more context to
these numbers". (Answering the option, reported with Entry 52, of showing the
negative-binomial median: DECLINED — the projection stays the average.)

**The model (`src/ace_points._rate_fs`, frozen from
analysis/ace_points/params_first_serve.json; study fit_fs.py).** Aces per
service point = the server's first-serve-in % (surface, shrunk at 300 /
1,200 / 2,400 service points toward the tour's) × aces per FIRST SERVE IN
(server, joint ITF-to-tour scale, shrunk at 30 / 1,200 / 1,200 first serves)
× the returner's aces allowed per FIRST SERVE FACED (joint, 50) × the event's
first-serve ace factor (25) × the study's terms (indoor, altitude, surface,
strength interactions) × the per-tour level calibration of Entry 52, refitted
on this basis at every daily build. Match aces = that rate × expected service
points (unchanged); the output also carries the same rate per service game
and per set, the first-serve %, aces per first serve in (the server's own, the
tour's, this match's) and the returner's aces allowed per first serve.
Fitted: the first-serve % enters at exponent 1 − 0.219 — servers who land
more first serves ace slightly less per first serve in. Negative binomial r
ATP 5.58 / WTA 4.41.

**2026 holdout: a tie with the per-point basis** (both with the rolling level
calibration): ATP MAE 2.305 → 2.306, hit 65.8% → 65.9%, posted-like plays
69.2% → 69.1%, Brier 0.2078 → 0.2080; WTA identical to three decimals; every
surface, server-strength and matchup cell within ±0.006 hit / ±0.002 Brier
(per-point a touch ahead on ATP indoor hard posted-like plays 65.7% v 65.1%,
first-serve ahead on WTA indoor hard and grass). Shipped because it is the
operator's definition at no cost in accuracy, and its parts are the ones the
operator reasons with. Production reproduces the study's first-serve %, aces per first
serve in, returner factors and rate to 2e-5 (analysis/ace_points/verify_fs.py).

**Bug fixed (since Entry 49, 17:00 ET 2026-10-22).** The Aces prop applies the
old indoor-hard +6.5% and altitude boosts unless the ace number came from a
model that carries them; the check matched only "rated_v1", so the point-level
model (which fits indoor and altitude itself) took both a second time on hard
and clay, and the Aces shadow signals re-ran the old chain instead of the
posted model. Now any "ace_points*" model counts. Fantasy Score was never
affected (it takes the model's number directly); no posted ace play was on
the 10/22 board.

**Wiring.** `ACE_FIRST_SERVE=0` prices on the per-point basis again;
Fantasy Score keeps taking the point model's spread and double faults under
either name.

## Entry 54 — The per-tour ace calibration takes the server's strength (`2026.10.22-ace-strength`; operator 2026-10-22)

**Operator words (2026-10-22).** "big servers shoukdnt be displaying lower
unless circumstances allow it" / "the scaling calibration per tour gives more
context to these numbers".

**What the holdout showed** (analysis/ace_points/strength_calib.py, 2026, the
first-serve basis with the Entry 52 level calibration): the biggest servers
still ran short — WTA top 3% by aces per first serve in 6.27 actual / 5.69
projected (−9%), top 10% 4.85 / 4.66; ATP top 3% 10.85 / 10.48, top 10%
9.06 / 8.88 — while everyone else sat on their actuals.

**The change.** The same daily per-tour calibration, refitted on the last 365
days, gains the server's strength — log(the server's aces per first serve in
÷ the tour's) — and its top end, max(0, strength): exp(c + a·L_srv + b·L_ret
+ s1·strength + s2·max(0, strength)). Latest window (offline, production
code): ATP s1 −0.027, s2 +0.060; WTA −0.050, +0.124 (study −0.027 / +0.057,
−0.049 / +0.123) — a lift above the tour average only.

| 2026 | actual | before | after |
|---|---|---|---|
| WTA top 3% (318) | 6.27 | 5.69 · hit 67.6% · Brier 0.2150 | 5.87 · 70.1% · 0.2129 |
| WTA top 10% (1,059) | 4.85 | 4.66 · 69.0% · 0.2048 | 4.76 · 69.7% · 0.2041 |
| ATP top 3% (724) | 10.85 | 10.48 · 69.3% · 0.1981 | 10.55 · 69.5% · 0.1977 |
| ATP all (24,127) | 4.78 | 4.78 · 65.9% · 0.2080 | 4.78 · 65.9% · 0.2081 |
| WTA all (10,583) | 2.39 | 2.35 · 65.2% · 0.2114 | 2.35 · 65.3% · 0.2113 |

**Where it loses.** WTA top 3% posted-like plays 74.4% → 73.4% (≈250);
ATP bottom half MAE 1.753 → 1.757. The biggest servers remain a little short
(WTA top 3% −6%, ATP −3%).

## Entry 55 — Service games from breaks: both players' hold rates set the server's service games (`2026.10.22-ace-breaks`; operator 2026-10-22)

**Operator words (2026-10-22).** "now the amount of service games a playeer
will have per set also depends on how many times they will break their
opponent" / "low breaks in a set is more service games for both players means
more chances for aces".

**What was missing.** The ace model's length (Entry 49): expected service games
from the scenario construction at the shared win probability, then expected
service points from the server's points per game, the server's serve points
won and the returner's return points won — never the RETURNER'S OWN HOLD or
the server's own breaking. On 2026 the server's actual service points ran
~4.5% higher against the strongest-serving fifth of opponents than against
the weakest, relative to the projection (ATP 0.973 → 1.018 actual/projected
across opponent-serve quintiles; WTA 1.015 → 1.035;
analysis/ace_points/length_check.py).

**The model (`src/ace_points`, study length_markov.py, fitted 2024-07..2025-12).**
Each side's point-win probability on serve = its serve points won against the
other's return points won (odds-ratio against the tour); a game's hold
probability from it; a set as a chain of games with alternating serve (the
6-6 tie-break a game but not a service game) → the server's service games PER
SET; × the expected sets of the shared win probability. Expected service
points then take, beside the shipped inputs, the opponent's OWN serve points
won (+0.363: a better holder means longer sets) and the server's OWN return
points won (−0.187: a server who breaks more ends sets sooner), and the
break model's service games (+0.265 on its ratio to the scenario games).
Production reproduces the study's holds, service games and service points
exactly (analysis/ace_points/verify_fs.py). The projection carries each
side's hold, service games per set, games per set and the expected service
games from breaks; aces per service game now divide by those.

**2026 holdout** (aces = the live first-serve rate × its calibration, only the
length changed): service-point log error ATP 0.3027 → 0.3024, WTA 0.3141 →
0.3138; actual/projected across opponent-serve quintiles ATP 0.973…1.018 →
0.981…1.006, WTA 1.015…1.035 → 1.023…1.026. Aces, ATP big server v big
server (3,015): mean 7.64 → 7.72 (actual 7.78), Brier 0.2002 → 0.2000; v a
big-serving opponent (6,876): 5.86 → 5.93 (5.93); v a weak-serving opponent
(407): 3.41 → 3.35 (3.27). Overall unchanged (ATP Brier 0.2081, WTA 0.2114).

**Where it loses.** Distance to the actual count in the big-server cells is a
hair worse (ATP big v big MAE 3.168 → 3.177; v big-serving opponent 2.647 →
2.654) and their mean-vs-line hit rates dip ~0.2 points: the means come up to
actual, and with right-skewed counts that calls a few more near-the-line
OVERs. `ACE_LEN_BREAKS=0` restores the Entry 49 length.

## Entry 56 — NBA recaps carry the monthly ⭐ Pick of the Day tracker, tennis's format (operator 2026-10-22)

**Operator words (2026-10-22).** "for nba track record make sure there is a
monthly pick of the day tracker that starts with todays prizepicks and
underdog pick of the days / same format as tennis tracker".

**Change (`nba/recap.build_recap_embed`).** The NBA recap's "📋 Record" block
now reads like tennis's (bot.daily_recap_embed): "Today: X/Y cashed", then
"⭐ Pick of the Day: ✅/❌ player" (that slate's starred pick, `is_star`), then
"⭐ {Month} POTD: a/b cashed (rate)" — that BOOK's starred picks in the
calendar month up to the slate, cashed = W + PUSH over what played, VOID out
of both sides, regular season only, excluded rows out. Counted from
`NBA_POTD_SINCE` = 2026-10-22, the first live stars: PrizePicks Nikola Jokić
Rebounds UNDER 12.5, Underdog Aaron Gordon 3-Pointers OVER 1.5. Preseason
recaps carry no tracker. Nothing else in the recap or the record changes.

## Entry 57 — NBA recaps out within minutes of the last final, by 1 AM on a normal slate (operator 2026-10-24)

**Operator words (2026-10-24, 00:34 ET).** "make sure nba recaps go out no
later than 1am start polling now for pending plays and final box scores once
all are graded for both books, post" — to the track-record channel.

**Change (`bot.nba_resolve_loop`).** The loop ran every three hours, so a slate
whose last game went final at 00:40 could wait until 03:00 for its recap. It
now ticks every `NBA_RESOLVE_FAST_MINUTES` (5). Inside 22:00–03:00 ET, any tick
on which a posted pick is still pending (one `nba.store.pending` read) runs the
same grader (`nba.recap.resolve`, published box scores only — a game in
progress cannot grade) and then `_maybe_post_nba_recap`, which posts a book's
recap to #track-record with @everyone the moment none of that book's picks is
pending, under the same durable posted mark. Outside the window, and for the
every-priced-line grading, the three-hour rhythm (`NBA_RESOLVE_EVERY_HOURS`) is
unchanged. Nothing about grading, the record or the recap's contents changes.

**Tonight (10/23 slate).** Polled from 00:38 ET with the bot's own grader and
poster (scratchpad nba_recap_poll.py, 5-minute passes, 240 s box-score cache);
both books' recaps post when neither has a pending pick. The bot deploy waits
until they are up, so two posters never race on one @everyone.

**Addendum — ESPN finals when stats.nba.com lags (same night, `nba/recap.resolve`).**
At 00:56 ET LAC–LAL, POR–SAC and GSW–MEM had all gone final and ESPN had
every box score, but stats.nba.com's season game logs (the grader's only
source) carried none of them, so seven picks and both recaps sat (operator:
"those games have already finished"). For a date where a pending pick's team
has no rows in the logs yet, the grader now reads the games ESPN marks FINAL
(`status.type.completed`) from its game summary into the same row shape — for
the teams the logs lack only. Same rules after that: absent from a final box
score (ESPN `didNotPlay`) or zero minutes → VOID. Fantasy score uses NBA's
formula (PTS + 1.2·REB + 1.5·AST + 3·STL + 3·BLK − TOV), checked equal to
NBA_FANTASY_PTS on 400 logged rows (max difference 0.0). Dry run on the 10/23
slate: 62 ESPN rows (GSW, HOU, MEM, POR, SAC, SAS), all 7 pending picks graded.
The nba package changed, so both services deploy.

## Entry 58 — 🔗 Pairing replaces the Baseline 3x after the tennis and NBA boards (operator 2026-10-24)

**Operator words (2026-10-24).** "subscribers are having a hard time pairing /
instead of the 3x, along with the boards that post for tennis and NBA, can you
instead create another post after the board that sends out called 'pairing' /
the idea of pairing a list is usually mix and matching the top 4-6 plays that
have the most value". Format: "just ready made pairs without a 3 pick,
strictly 2 pick pairs". Tracking: "Don't track it".

**Change (bot).** After each tennis board — PrizePicks (`_post_daily_picks`)
and Underdog full boards (not the top-up) — and each NBA morning board, both
books (not the rescan's Additional Plays, not a preseason slate), a separate
"🔗 Pairing" post: the board's own plays in board order, one per match / game,
up to 6. Tennis legs must also clear the leg bar the 3x used (70; per-prop
floors, Double Faults 80; no Aces or Total Games; the 0.6σ edge floor). Then
ready-made 2-pick pairs: 1+2, 3+4, 5+6; a same-prop pair swaps a leg with the
next pair where that mixes both; an odd last play pairs with the best play of
a different prop type (else #1). Fewer than two plays: no post. No @everyone
(the board it follows pinged). Never logged, graded or recapped.

**The 3x stops.** The Baseline 3x no longer posts or logs. The recap's 3x
section disappears with it (it is omitted on days without a slip); the 3x
record already in the backend stays as history. The board, its ⭐, the record
and grading are unchanged.

**Addendum — the post is the pairs only (same day, 11:15 ET).** Operator, of the
first NBA Pairing post: "it should list the pairs not list out the top 6 plays
and then pairs under this is too clunky and not whst i want / fix it then resend
it". `pairing_embed` now renders one field per pair ("Pair 1", "Pair 2", …),
each with its two legs on one line apiece — side, player, play, confidence — and
nothing else: no numbered play list, no "1 + 2" references, no projections or
opponents. Selection and pairing rules are unchanged. Today's two NBA Pairing
posts were resent in the new layout (same pairs, rebuilt from the boards as
posted); the original posts stay in the channels for the operator to remove.

## Entry 59 — Spread and Moneyline modes for the NFL and NBA on the website's Projections tab (operator 2026-10-24)

**Operator words (2026-10-24).** "on the website, nfl and nba do not have a
moneyline or spread subtab". Asked which numbers, the operator chose "NBA
model + NFL market".

**Change (website + backend, no model change).** The NFL and NBA screens of
the Projections tab get Prop / Spread / Moneyline, as tennis has Prop /
Spread / Match. Prop is the existing builder, untouched.
- NBA: our team model, the numbers /nbaspread and /nbamoneyline print —
  `nba.games.project` through the same helpers (`cover`, `fair_american`),
  verified equal to the Discord embeds on BKN–CLE (−4.5: 11% / 89%; −3: 12% /
  86% / 1% push; win 18%, fair +463). Two clubs, a venue (default: the meeting
  on the schedule the backend already holds, fetched only when it holds none;
  else neutral), the spread or the book's American odds (implied chance with
  its margin, edge in points — /nbamoneyline's "Against" field). "Where it
  comes from": offence/defence per 100 and pace with ranks, home court, this
  season's games and last season's weight. The injury note is carried over.
- NFL: the market's own spread and total, as /nflspread and /nflgame read
  them (`nfl.queries.spread_cover` / `game_outcome`), labelled on every card as
  a reading aid, not an edge. One club; the opponent, kick-off and market line
  come off the week's schedule.
- One run answers both modes: `POST /api/nba/game` and `POST /api/nfl/game`
  return the cover chance at every half point (NBA ±40, NFL ±30, 0 excepted,
  as /nbaspread refuses 0), so another spread, the moneyline, or (NBA) the same
  game from the other bench reads off the answer already on screen — exact,
  since the margin distribution is symmetric. `GET /api/nba/slate` /
  `/api/nfl/slate` feed the pickers (clubs + games not yet started).
- The Run button is a manual projection: slow mode (Entry 46) applies.
- `core.odds.fair_american` added (the NFL card's fair price; the same rule as
  `nba.games.fair_american`). The nba and nfl packages are unchanged, so only
  the backend deployed; no projshare key moved.

## Entry 60 — NBA rotations tracked nightly and updated weekly; the minutes are not changed by them (operator 2026-10-24)

**Operator words (2026-10-24).** "for nba, starting now, rotations should be
tracked and updated at the end of each week, in order to sharpen minutes for
projections".

**Tracking (live).** `nba/rotation.py`. stats.nba.com `leaguedashplayerstats`
with `StarterBench=Starters` over one date gives everyone who started that day
— a per-game starter flag, one request per game date (the game logs carry no
starter column, and `playergamelogs` ignores the filter). The bot's
`nba_rotation_loop` runs at 05:40 and 09:40 ET:
- Every morning it records the previous night's starters on the backend
  (`/api/nba/rotation/starters`). A date counts as done only when its starters
  cover every team in that day's team log, so a read taken while box scores
  are still lagging is retried on the next pass.
- On Mondays it builds the snapshot of the week just closed (Monday–Sunday)
  and stores it (`/api/nba/rotation`, with history per week). Per player: role
  (starter or bench, from at least 2 of the last 3 games), since when, games
  and minutes in the role, the stint before it, spot games, and last season's
  minutes in that role. Per team: the starting five and the bench.
- The Monday log prints each team's starting five and the players whose role
  changed. Railway logs only; nothing posts.
- Started on 10/25 with this season's starters so far and a first snapshot as
  of 10/24. The first weekly update is Monday 10/26 (the week ending 10/25).
  The routes sit behind the machines-only gate.

**Minutes: tested, not applied.** The replay of all of 2025-26 used the real
per-game starters at this weekly cadence: 164 dates, 25 snapshots, 25,500
priced player-games, baseline minutes MAE 4.886.
- **Best variants.** The long-run third of the blend set to his minutes in a
  changed role (shrunk, 3-game change) scored 4.883. Last season's prior
  matched to the current role scored 4.885 overall (4.936 → 4.917 on the 5.9%
  of games it touches).
- **Removing games makes it worse.** Taking spot starts and a changed role's
  old games out of the minutes scored 4.906.
- **Verdict.** None of these sharpens the minutes base beyond noise (SE about
  0.011), so the minutes model is unchanged and there is no new model version.
- Full table and method: docs/signals/nba-rotation-study-2026-10-25.md. On
  role-change games the model under-projects by about 0.1–0.4 minutes; a
  faster trend response is the lead that study points to. It is untested and
  not ruled on.

The nba package changed (a new module), so both services deploy.

## Entry 61 — Tennis board back to 3 PM; tennis Pairing built the same way as the NBA's (operator 2026-10-25)

**Operator words (2026-10-25).** "push the tennis board scan back to 3pm,
make sure slips are setup the same way as nba as well".

**Schedule (bot environment, set 14:2x ET with --skip-deploys, bot redeployed
14:25 ET).** `PICKS_GEN_HOUR=15` (the PrizePicks tennis board 17:00 → 15:00)
and `PREWARM_HOUR=14` (pre-warm 16:45 → 14:45). The code defaults move with
them, so code defaults still equal production (Entry 28). The startup log
confirms: "POTD trigger scheduled at 15:00", "Cache pre-warm scheduled at
14:45". Nothing else moved:
- The evening Late Value rescan stays at 20:00 (moved there with the board in
  Entry 21; not asked to move back).
- The NBA boards stay at 11:00 and 15:00.
- The Underdog tennis board stays off (operator, 2026-10-22, per the bot's
  own startup line).

**Slips.** "Slips" is read as the 🔗 Pairing post (Entry 58), the ready-made
2-pick slips. The NBA's are the board's plays in board order, one per game, up
to 6. Tennis also made every leg clear the old 3x bar: confidence 70, Double
Faults 80, no Aces or Total Games, Tier 3 barred, and the 0.6σ edge floor. So
tennis pairs skipped board plays the NBA rule would have used. `_tennis_pairing`
now uses the NBA rule: board order, one per match, up to 6, no extra bar. The
pairing itself (1+2, 3+4, 5+6, the same-prop swap, the odd play's mate) and
the layout are unchanged.

**Deploy window.** It follows the board: `scripts/railway_deploy.py` refuses
14:30–15:30 ET (tennis warm 14:45, tennis board and NBA rescan 15:00). It was
15:30–17:15 while the board posted at 17:00.

## Entry 62 — The free trial is card first: returning cards get a $5 week, prepaid and fingerprint-less cards get no trial; source and pick views recorded (operator 2026-10-25)

**Operator words (2026-10-25).** "Card first." "Block repeat-card trials, but
instead of the plain 'already used' message, offer returning cards a first
week for $5, then $10/week (or straight to $30 monthly). Track how many take
it. We'll revisit after 4 weeks." "No fingerprint → no trial; can still
subscribe." "Require Discord OAuth link to start a trial; one trial per Discord
account." "Add UTM parameters to all checkout links and store source on each
trial/subscription." "Log an event every time a member views a pick (site, app,
Discord command)." "Add tests for each rule." "Go ahead with the first deploy."

**The evidence (read-only Stripe, Aug 25 – Oct 25).** 154 trials came from 82
cards plus 7 Cash App buyers. Per card, 30% converted (per trial, 22%).
- Repeat cards (32 cards, 92 trials) converted 40% and brought $375 of the $571.
- Prepaid cards converted 1 of 15.
- 66 of the 82 cards were Apple Pay.

**The flow** (src/trials.py rules, src/billing.py Stripe side):
- The weekly "free trial" button needs a session from Discord's own sign-in
  (`trials.oauth_discord_id`; OAuth sessions now carry "o": 1).
- Stripe Checkout runs in SETUP mode (`currency=usd`,
  `customer_creation=always`) and saves the card without charging.
- Back on the site (`?trial_setup=`), `/api/billing/trial/decide` reads
  `card.fingerprint` / `card.funding` / `card.wallet.type`, or
  `cashapp.buyer_id`, and applies, in order:
  1. no fingerprint → no trial;
  2. a card ever on a trial or subscription → the returning offer, no trial
     ($5 first week via coupon `baseline-returning-5`, or $30 monthly);
  3. the Discord account already had a subscription → no trial;
  4. prepaid → no trial;
  5. the 2026-09-21 email / IP / device signals → no trial;
  6. otherwise the 3-day trial starts on that card.
- Every other outcome shows its own message with one-tap Subscribe buttons that
  charge the saved card (`/api/billing/trial/accept`). A card needing
  authentication or declined gets Stripe's invoice page.
- Subscriptions carry idempotency keys per checkout.
- Every decision and what was taken is in `trial_decisions`
  (`GET /api/admin/billing/trials`: returning5 offered vs taken).

**The trial gate's memory.**
- Postgres `payment_identities`: card fingerprints and Cash App buyer ids, with
  trial and subscription counts, paid flag, funding and wallet. Idempotent per
  subscription.
- Every new subscription teaches it its card through the webhook (any checkout
  path); paid invoices mark it paid.
- Backfilled from all of Stripe's history at deploy: 99 identities (92 cards,
  7 Cash App), 95 with a trial, 35 with two or more, 30 paid, 16 prepaid.

**Other doors.**
- The weekly Payment Link (which carried the trial) is no longer handed out.
- `/api/billing/checkout` sells at full price (the site sends `full_price`).
- An older client asking for "weekly" — the iOS app's "Weekly · free trial" —
  is sent to the website's trial page (`?subscribe=trial`) instead of being
  charged.
- `?subscribe=weekly|monthly` links go straight to full-price checkout (for the
  restart email).

**Source.** The site keeps the first tagged visit (utm_* / ref), else the
referring site, for 30 days (`utils/attribution.js`). It is sent with every
checkout and stored on the Stripe subscription (metadata source / utm) and in
`subscriptions.source / utm / trial_offer` (new columns). Labels: the
utm_source, else ref, else x / discord / whop / search … from the referrer,
else direct.

**Pick views.** `member_events`, kept 180 days, keyed on the session's
identity (nothing for a visitor without one):
- Site: the prop pages, once per pick per 10 minutes.
- Discord: every completed slash command (bot, batched each minute,
  service token).
- App: with its next build.
- Summary: `GET /api/admin/events`.

**Copy.** The Landing card said the trial was "a full week of boards"; it is 3
days, then $10 a week. Corrected, and it now says the trial starts from a
Discord sign-in. The paywall says the same.

**Tests.** `backend/tests/test_trial_gate.py` — 36 (each rule, identity
extraction, the OAuth check, source labelling, and start → decide → accept
against a fake Stripe). Run: `cd backend && python -m unittest discover -s tests`.

## Entry 63 — NFL Discord boards held until the rebuilt model ships (operator 2026-10-25)

**Operator words (2026-10-25).** "we need a massive nfl rework", then, asked
whether to hold the boards while it is rebuilt: "Hold until the fix".

**The evidence (read-only, every graded row in nfl_picks, weeks 1–7, 283
lines, 171 of them posted).**
- The books' own line was closer to the result than our projection on every
  prop. Mean absolute error, model vs line: receiving yards 24.6 vs 23.5,
  receptions 2.04 vs 1.88, rush yards 29.1 vs 20.8, pass yards 73.9 vs 69.4.
  The projection was the closer of the two on 42% of lines (rush yards 27%).
- Our distance from the line carried almost no information: regressing
  (result − line) on (projection − line) gives slope +0.12, r +0.05; rush
  yards points the wrong way (−0.33).
- The misses are VOLUME, not efficiency. On graded UNDERs with drivers:
  rush yards projected 9.1 carries vs 16.6 actual (yards per carry 4.10 vs
  4.29); pass yards 25.6 attempts vs 34.0; receptions 5.1 targets vs 6.6.
  Worst cases are backups promoted by an injury: Ollie Gordon II 7.2 carries
  projected → 25, Braelon Allen 7.0 → 24, Chuba Hubbard 9.4 → 20 and
  11.4 → 28, Tyler Huntley 19.2 attempts → 34, Sam Darnold 27.1 → 51.
- It grows through the season as injuries accumulate: mean bias
  (projection − result) −6.4 in week 3, −8.4, −3.3, −11.8, −18.5 in week 7.
- Confidence is not calibrated: shown 57.5% → 42% realised, 67% → 44%,
  72% → 55%, 77% → 54%, 85% → 58%.
- Posted record: 96-74 (56.5%), weeks 6–7 at 17-16 and 8-13.
- Since 2026-09-21 only POSTED plays reach nfl_picks, so there is no
  selection-free record a fix can be measured on.

**The change.** `NFL_BOARDS_ENABLED` (bot, default false) gates
`nfl_daily_boards` only: on an eve night it logs "NFL board: HELD" and posts
nothing. Everything else keeps running — grading and recaps of the plays
already posted, the line watch, the website board refresh, /nflprop.
`NFL_TASKS_ENABLED` was not used because it would have stopped the recaps
with it. The default is the production state; the rebuilt model turns the
boards back on in the same deploy that ships it.

## Entry 64 — NFL model v2 LIVE (2026.10.26-nfl-v2): opportunity share x efficiency with availability; calibrated probability; every priced line graded; game-day rescans; boards back on (operator 2026-10-25)

**Operator words (2026-10-25).** "we need a massive nfl rework". On the plan
(docs/signals/nfl-rework-phase0-2026-10-25.md): "Live as a new version",
"it should be ready immediately for the next slate", the game-day inactives
rescan "Yes, add it", the website NFL projections "Keep showing".

**Model (nfl/model2.py, nfl/availability.py, nfl/dist2.py, nfl/_ratios2.py).**
- Volume is a SHARE of the team's opportunities — targets, carries,
  dropbacks — not the player's own past per-game volume. Each past game
  counts by recency (half-life 3 games, a prior-season game x0.35) and again
  by how closely its line-up matches this week's: x0.30 per key teammate whose
  in-or-out differs. Shares of every active player are then normalised within
  the team (targets 0.99, the backs' measured share of carries, quarterbacks:
  the starter takes 0.972 of dropbacks — measured per team-game 2024-26).
- Availability: ESPN's injury report, read fresh (Out, IR, suspension and
  DOUBTFUL are out); the rotation is who played the team's last two games,
  plus anyone back on the report with history there.
- A game a player left early (under half his usual snap share) counts x0.25
  of a game (Saquon Barkley's week-4 2026 exit).
- Rates keep a long memory (half-life 10) and are shrunk on their EFFECTIVE
  count (Kish) — v1 shrank them on recency-weighted counts, 2-3x its own k.
- Team volume is de-scripted (each past game divided by what its own spread
  predicted), shrunk to the league, then re-scripted once by this game's spread.
- Defence: the blended ratings through the last completed week (unchanged).
- The probability comes from the walk-forward distribution of actual / v2's
  OWN projection (projection error included), per-prop logit calibration
  (intercept + slope), and `conf_market` = 0.5 + 0.30 x (P - 0.5) beside it.
  The PUBLISHED confidence is the calibrated model probability — the
  framework's own number, as the NBA's (FREEZE_LOG 43: never compressed to the
  hit rate); `conf_market` rides in the record.

**Board (nfl/board.py, bot.py).**
- Floors on the calibrated scale: website 0.55, Discord 0.60, ⭐ 0.68.
- Holds: QUESTIONABLE players wait for the game-day rescan; an UNDER whose line
  is 1.6x our fair line or more (role disagreement); receptions on lines of 2.5
  or lower (the one segment calibrated overconfident: 57.5% shown, 53.2% hit).
- Caps on the Discord list: 2 per prop, 2 per team (one per game would empty
  every TNF/MNF board, which are one game).
- Underdog picks its own best plays — the posted log is now per book.
- Game-day rescans 11:40 / 15:10 / 18:55 ET, each for the games kicking off
  within 100 minutes (after their inactives): new plays only, "🏈 Additional
  Plays", no ⭐ — or the board itself when nothing was posted for that slate.
  It reads the record as well as the container's posted file, so a deploy
  between the eve board and a rescan cannot re-post the board.
- `NFL_BOARDS_ENABLED` default back to true in this deploy (FREEZE_LOG 63).

**Measurement (nfl/pricedlines.py, src/nfl_priced.py, nfl/versions.py).**
Every priced line on both books is recorded (qualified or not, with the hold
reason) and graded nightly by the posted record's rules; summary per
model_version at /api/admin/nfl_priced. nfl_picks gains `model_version`. Every
row carries v1's projection on the same line (`projection_prev`,
drivers.projection_by_version). A pick's week now comes from its game, not the
posting clock (store.game_season_week).

**Acceptance — the pre-registered bar, reported as measured (2026-10-26).**
Operator, shown this scorecard: "Ship v2 live".
- PASS: beats v1 on the 278 graded 2026 BOOK lines — Brier 0.257 vs 0.283,
  log loss 0.709 vs 0.776 (rush yards 0.260 vs 0.340).
- PASS: beats v1 on the production-exact replay (2025-26, 7,195
  board-relevant player-games, v1 rebuilt as production ran it) — Brier
  0.2267 vs 0.2296, log loss 0.6451 vs 0.6515. Not every cell: receivers
  2025 tie (v1's ratio table was fitted on 2023-25, in sample) and 2026 pass
  yards is slightly worse (n=166). Mean error: pass yards 64.6 -> 57.0, rush
  26.4 -> 25.3, receiving 23.7 -> 23.5, receptions equal.
- PASS: no bias by lean — every prop within 2.5 points OVER and UNDER after
  the per-prop calibration (a slope alone left OVERs 4.6 points overconfident).
- MARGINAL: calibration — every band within 3.1 points (bar: 3).
- PARTIAL: line size — receptions on lines of 2.5 or lower are 4 points
  overconfident (now held from the board); rush yards on lines under 40 are
  5.5 points UNDER-confident (the safe direction).
- FAIL as written: "halve the volume error after a teammate absence". Broad
  (any key teammate in/out changed): targets -1.6%, carries -7.8%, attempts
  -11.7%. A starter newly out: carries -23% with v1's bias -4.8 -> +0.1;
  attempts -0.3% with v1's bias -6.2 -> -1.1. v2 removes the systematic
  undercount that produced the losing UNDERs; the remaining error is
  game-to-game noise the volume model cannot remove.

## Entry 65 — Tennis `2026.10.26-fs-scenario`: scenario games follow the players' level; Fantasy Score's double faults are returner-aware and follow the scoreline (operator 2026-10-26)

**Operator words (2026-10-26).** On Alexandra Eala UNDER 22.5 Fantasy Score
(proj 21.0, 68%), who beat Mika Stojsavljević (WTA #411, wildcard) 6-1 6-2:
"fantasy score still not entirely fixed, eala is too good of a player ... to be
forced into double faults by this low caliber player, and to not have a huge
game differential, even if the confidence is low this should always be an over
lean not an under". Then: "it was a main tour event but a low tier one, eala
was playing a challenger opponent"; "Fix the inputs, then ship"; "Switch FS
now" (the returner-aware double-fault model); "i dont want this shipped out
until that match lean flips to an over"; and, shown that it does not flip,
"ship anyway dont stop until deploy i approve all changes".

**What was measured.**
- *Margins.* On 93,067 replayed best-of-three results (FREEZE_LOG 40's leak-free
  Elo) with both players' 365-day levels (the level program's records): the
  pooled win-probability cells are right at tour level (straight-sets margin
  within ±0.2 games for ATP and WTA) and for tour-v-Challenger matches (WTA
  -0.04), too narrow between lower-level players (ATP straight sets:
  Challenger v Challenger loser games -0.39, ITF v ITF -0.77) and slightly
  too wide tour-v-tour (+0.15 to +0.23). Eala's exact bucket (WTA tour-level
  favourite 88-100% v Challenger/ITF level): actual straight-sets margin 7.78,
  fitted 7.77 — her margin was priced right.
- *Double faults by scenario.* 107,825 player-matches from the stored match
  statistics (read through /api/admin/stat_corpus), each against the player's
  own leave-one-out rate per service game: straight-sets win x0.886 WTA /
  x0.902 ATP, decider win x0.958 / x0.912, decider loss x1.023 / x1.033,
  straight-sets loss x1.139 / x1.152 — on top of each scenario's service games
  (per match a straight-sets win carries x0.75 of a player's average). A
  player's own version does not persist (correlation of the straight-sets
  ratio between 2024-25H1 and 2025H2-26: WTA 0.14, ATP 0.03), so the tour's
  multipliers apply to everyone. Aces per service game rise in a straight-sets
  win (x1.22 / x1.16) by about what the shorter match removes (per match x1.03
  / x0.99), so aces stay at face value as ruled earlier. Eala's own high
  double-fault days (6, 7, 5, 7) were all three-set losses, against opponents
  she was 31%-75% to beat; her straight-sets matches averaged 1.0.
- *The match itself, directly.* 132 real matches of Eala's type (WTA
  tour-level favourite at Elo 84-92% v a Challenger/ITF-level opponent, tour
  events), actual Fantasy Score with real aces and double faults: OVER 22.5 in
  43.9% (favourites averaging 3+ double faults: 41.9%).

**The change.**
- `props.scenario_games(levels=(player, opponent))`: the LOSER's games in each
  scenario move by b0 + b1·dm + b2·dm·logit(q), dm = 2 − mean of the two
  365-day levels, q the scenario winner's probability (best of three only;
  holdout from 2025-07: worst group bias ATP 0.77 -> 0.11, WTA 0.35 -> 0.12).
  Fantasy Score, Player Total Games Won and the game spread all pass the
  levels (main.py `_level_pair`, src/elo/levels.level_of), so the three props
  still read one scoreline. `SCEN_LEVEL_ADJ=0` turns it off.
- Fantasy Score's double faults: the returner-aware `df-serve-1` mean on the
  match's own length with its negative-binomial variance (the posted Double
  Faults prop keeps its chain until its 11/02 test), split by scenario in the
  mixture — rate x scenario service games x the multiplier (`df_svc` = Total
  Games / 2, the service games the count was built on).
- The calibrated Fantasy Score confidence stays in SHADOW: on the version the
  boards ran (n = 42 unselected plays, 52.4% hit at 54.1% stated) the map is
  near the identity and would have shown Eala at ~70%, not lower.
- MODEL_VERSION -> `2026.10.26-fs-scenario`. No bias correction was live on
  the old version (none had 50 graded plays), so nothing else moves; the
  calibration shadow maps start again from the identity (FREEZE_LOG 33).

**Eala's line, honestly.** P(OVER 22.5) at the priced 85.9% win probability:
32.9% before, 38.4% after (41.7% at 88%) — matching the 42-44% the real matches
show. It still leans UNDER, at about 60% rather than 68%; the operator shipped
it knowing that.

**Verification.** 6,056 outputs of every changed function compared against
the deployed props.py with the new arguments absent: 0 different (byte
identical); 86 unit tests (11 new: tests/test_fs_scenario.py); a live
before/after snapshot of 13 board lines (Total Games and Break Points must not
move; Fantasy Score and Player Total Games Won do).

## Entry 66 — NFL: the game-day rescans are removed; a one-off board at 11:00 ET today (operator 2026-10-26)

**Operator words (2026-10-26).** "nfl needs a one off scan scheduled for 11am
today, no rescans for nfl that doesn't exist".

**The change (discord-bot/bot.py, backend/nfl/board.py, nfl/post.py).**
- The game-day rescans of entry 64 (11:40 / 15:10 / 18:55 ET, "🏈 Additional
  Plays") are gone: the `nfl_gameday_rescan` loop and its startup,
  `NFL_RESCAN_TIMES` / `NFL_RESCAN_LEAD_MIN`, the rescan path in
  `_nfl_post_board`, `scan_board(kickoff_before=)` and
  `nfl.post.additional_title`. One Discord board per slate, the eve board.
- The questionable hold stays, so a questionable player is now never posted
  on Discord (nothing posts after the inactives). The website board still
  lists him. His teammates are priced as if he plays — only Out, IR,
  Doubtful and suspended take a player out.
- `NFL_ONEOFF_AT` = "YYYY-MM-DD HH:MM" ET (bot env) posts that day's board
  once, on both books, through the eve board's own path: the same floors,
  holds, caps and ⭐ bar. A time already past is ignored, so a restart cannot
  repeat it, and it starts once per process. Set to "2026-10-26 11:00" for
  today's MNF board. The eve board for it was held on 10/25 (entry 63), so
  nothing has posted for this slate.
- No model change. The NFL version stays 2026.10.26-nfl-v2.

## Entry 67 — Tennis, NBA, NFL: a ⭐ Pick of the Day slip and one more 2-pick slip, nothing else, until the operator flips it back (operator 2026-10-26)

**Operator words (2026-10-26, ~20:55 ET).** "forget this, from here on until say
to flip back, all i want posted for every sport, excluding mlb, is a pick of
the day signified as so and a pair posted as a slip", then: "it should be two
posts actually, one slip containing the pick of the day and a pair, and then
another slip with 2 plays not including the pick of the day". The opponent
defensive rebounding question asked just before was dropped by the same
message: no model change.

**The change (discord-bot/bot.py, `POTD_PAIR_ONLY`, default on).**
- Each tennis / NBA / NFL board is two posts:
  1. @everyone: the ⭐ play, marked, and the best play from another match or
     game.
  2. No ping: the next pair, without the ⭐ play.
- Each slip is headed just "Tennis 10/26" / "NBA 10/26" / "NFL 10/26". No book
  line and no title words (operator, after the test-channel preview: "the header
  for all sports should just be ie: 'Tennis 10/26', 'NBA 10/26'").
- The board's two slips share ONE @everyone, on the first slip.
- The rescans stay, as one more slip each (operator: "there should only be one
  @everyone ping, then there should still be a rescan but instead it is
  another slip", then "the rescans should have a ping"):
  - the NBA 3 PM rescan and the tennis Late Value each post the best pair not
    already shown that day (players / plays and, for tennis, matches);
  - each rescan slip carries its own @everyone and is graded;
  - NFL has no rescan (entry 66).
- Plays already shown are excluded through the record (logged plays) and the
  bot's in-process memory of today's slips (18 h), so a restart does not
  repeat them.
- Both are built the Pairing way: board order, one per match or game across
  both slips. On a one-game NFL slate (TNF/MNF) they are one per player.
- No ⭐ earned → one post: the no-POTD line and the best pair.
- EVERY SLIP PLAY IS GRADED WITH THE ⭐ (operator: "slips should be graded
  along with the pick of the day"). Each play is logged to the record like the
  board plays it replaces: tennis group "potd" with the ⭐ flagged; the Late
  Value slip "evening-rescan"; NBA/NFL `log_board` with the ⭐ player. The
  recaps carry them all, leg by leg. This replaces, for these slips, entry
  58's "Pairing is never tracked".
- Nothing else posts automatically:
  - no board list and no Pairing list;
  - no added-plays list (the rescans post their one slip instead);
  - no line alerts (the tennis monitor still records closing lines);
  - no daily slate post.
- Unchanged: recaps, MLB, the website and the app.
- Flip back: `POTD_PAIR_ONLY=0` on the bot, or the default back to false.

## Entry 68 — The slips are the four strongest plays of the full scan, the ⭐ one of them (operator 2026-10-26, ~23:20 ET)

**Operator words.** I had offered a ⭐-only option after the slip math
(⭐ ≈ 67.6%, next-best board plays 53.1%). Reply: "i don't want only pick
of the days posted, when slips are posted a full scan should be done and the 4
strongest plays, one being the potd, should be the slips".

**The change (discord-bot/bot.py, `potd_slips` / `slip_legs`).**
- The four legs are the ⭐ and the next three plays of the full scan, in the
  scan's own ranking. No re-sort.
  - Tennis: the board order (`_rank_key`, confidence first, BP Won first
    refusal on the ⭐).
  - NBA: `scan_board` order, from ALL qualified rows rather than the
    NBA_MAX_PLAYS cut.
  - NFL: the ranked rows.
- Slip 1 is [⭐, #2] with the @everyone. Slip 2 is [#3, #4], no ping.
- The Pairing same-prop swap is gone from the slips. It could pass over the
  #3/#4 play to avoid two of one prop; on the 10/24 NBA PrizePicks board it
  would have.
- Kept as before:
  - one play per match / game across both slips (one per player on a
    one-game NFL slate), so no two legs contradict or correlate;
  - the board's standing prop caps (two per prop, Double Faults one, BP Won
    exempt). These are applied inside the tennis scan.
- No ⭐ earned → TWO slips from the four strongest ([#1, #2] with the no-POTD
  line, then [#3, #4]). This replaces entry 67's single no-⭐ slip; on 10/25
  tennis that would have posted Droguet + Fritz, then Mpetshi Perricard +
  Fernandez.
- Rescans (the NBA 3 PM and the tennis Late Value): one slip, the two
  strongest new plays of the full rescan, one per match / game, no swap. The
  Late Value keeps its own order (70+ confidence, sorted by room).
- Phone push text now says what actually posted ("Two 2-pick slips …" on a
  no-⭐ board).
- Everything else in entry 67 stands: grading, pings, headers, suppression.

## Entry 69 — NBA minutes: teammate absences from THIS season only, the trend reads the last two games, this season's role sets the early-season prior; rosters, roles and minutes rebuilt every morning (operator 2026-10-27)

**Operator words.** After the read-only minutes investigation (report in the
session scratchpad, `minutes/minutes_report.md`): "fix everything now and i
want it live, i also want all rosters, roles, and minutes for every team this
season found and inputted, use this seasons games only as much as possible
before falling back to old data".

**Model version.** Three tags, one per change, so `projection_by_version`
shows each: `2026.10.27-absences-this-season`, `2026.10.27-trend-last2`,
`2026.10.27-role-prior` (MODEL_VERSION). Every earlier tag re-prices exactly
as before.

**1. Teammate absences read this season only (`nba/absences.py`).**
- The pairing sample rule is unchanged (5 games without, 10 with, shrunk
  n/(n+5), clamped ±15% minutes / ±20% rates), but it is met from the CURRENT
  regular season or not at all. Below it: no adjustment, logged, which is the
  operator's 10/16 rule ("fall back to no adjustment and log it", entry 20
  item 4). The prior-season fallback was a build choice on 10/16, not a
  ruling.
- Why. Replayed selection-free (production `_pairing`/`_ratios`, absences
  approximated from the box scores) on the opening weeks of three seasons,
  minutes MAE where a pairing applied, without → with the fallback:
  2026-27 5.026 → 5.356 (n=432), 2025-26 4.655 → 4.857 (n=2,074), 2024-25
  4.637 → 5.025 (n=1,818). Bias +0.42 → +1.40 / −0.47 → +0.43 / −0.54 →
  +0.65. Right direction 52-55%, at the clamp ~⅓ of the time. Per-minute
  points / rebounds / assists 1-5% worse every season. Charlotte 10/26: last
  season's games without LaMelo Ball put Diabaté at −15% and Kalkbrenner at
  +15%; they played 35 and 13.
- Every shrink/clamp variant (K 5/20/50, ±15%/±5%) sat between production
  and no factor; none beat no factor on 2026-27.
- The cache key now carries the version, so the board's previous-tag
  re-price cannot read this tag's result.
- It switches itself back on as pairings reach the sample this season
  (mid-November on).

**2. The trend term reads the last two games (`nba/minutes.py`).**
- Both of the last two games 5+ minutes off the blend on the same side →
  move halfway to their average (was: all of the last three).
- Why ("use this seasons games only as much as possible"). Replayed on every
  game of 2024-25 and 2025-26 (production base with the faded prior, the
  standard blend after game 30): better in all 14 game-number buckets, by
  0.008-0.072 minutes (most 2-4 SE), bias nearer zero in 12 of 14. Opening
  weeks: 4.723 → 4.695 and 4.736 → 4.709; 2026-27 so far unchanged (it does
  not fire yet).

**3. This season's role sets the early-season prior (`nba/usage.py`).**
- When a player's role THIS season (starter or bench, from his starts
  through last night) differs from last season's, the prior is last season's
  minutes in the role he holds now (10+ games in it), else no prior — the
  team-changer rule. Same role: unchanged. Live scans only (a dated re-run
  does not read the snapshot).
- Why. The one use of the rotation snapshot that helped in the 10/25 replay
  of 2025-26 with the real starters (`docs/signals/nba-rotation-study-
  2026-10-25.md`): fired on 5.9% of player-games, MAE there 4.936 → 4.917.
  Taking spot starts or a changed role's old games out of the minutes was
  worse (4.906 vs 4.886) and stays out.
- The pick carries `minutes_role` (role, prior role, since, starts, what the
  prior did).

**4. Rosters, roles and minutes rebuilt every morning (`nba/rotation.py`,
bot `nba_rotation_loop`).**
- The snapshot was built weekly (entry 60). It is now rebuilt and stored at
  both morning passes (05:40, 09:40 ET) as of LAST NIGHT, and once at bot
  start-up when the stored one is older. Each player: team, role, games,
  starts, this season's mean and last-3 minutes, last game, last season's
  role and minutes in this role. Each team: games, starters and bench in
  minutes order.
- Every team's roster prints in the Railway log each morning
  (`NBA ROSTERS | ...`); the starting fives / role changes still print on
  Mondays.

**What was tested and NOT shipped, with numbers (same replays).**
- Using this season only for the base (dropping last season once he has
  played) is WORSE in all three seasons: 4.723 → 4.769, 4.736 → 4.775,
  4.878 → 4.968; prior worth 0.5 game is a wash; worth 2-4 games is worse.
  One or two games are too noisy alone, so last season stays worth one game
  in the base, fading out over games 20-30 — "as much as possible" is where
  the error is lowest.
- Down-weighting blowout games in the base: ≤ 0.02 min, worse on 2026-27,
  +0.3 to +0.5 bias on starters.

**Recording.** Every priced line (graded nightly) now also stores
`minutes_base`, `minutes_components`, `minutes_absence_factor`,
`minutes_role` and `minutes_prev`, so the minutes error with and without each
term can be read per version from the priced lines.

**Pre-registered read (one week, by 2026-11-03).** On graded priced lines of
the new version vs the previous version's re-priced minutes: minutes MAE no
worse on lines with a listed-out teammate (n ≥ 300), and overall. Never judged
by W-L.

**Verification before deploy.** 20 synthetic checks (scratchpad
`minutes/verify69.py`): below this season's sample → 1.000 with the stated
basis; the previous tag still reads last season; the cache split by version;
this season's own sample applies; the two-game trend fires / does not fire on
the right series; the role prior replaces, drops, or leaves the prior on
changed / thin / same / missing / failing reads; dated re-runs untouched; the
priced row fields; the snapshot's roster, roles, minutes and team games.

**Next, ordered by the operator 2026-10-27** ("that build is going to be done
immediately"): the OPPONENT's injuries on every prop — a missing defender who
guards the player, and the game-script / blowout effect of a missing star on
both teams' minutes.

## Entry 70 — NBA: the opponent's injuries on every prop — a missing defender at his position lifts his per-minute stats; the blowout term refitted on real spreads carries a missing star into both teams' minutes (operator 2026-10-27)

**Operator words.** "its important to track opposing team injuries for a prop
as well, star offensive player out against a good defense can lead to
blowouts reducing minutes on both sides of the ball, opposing team injury can
make an offensive player stats inflate if the person guarding them is a strong
defender and they're out ... these are just two examples do you understand
what im saying" — then, when I said it would follow the minutes release:
"that build is going to be done immediately you dont decide what gets built
when i do".

**Model version.** Two tags after entry 69's: `2026.10.27-blowout-fit`,
`2026.10.27-opponent-absences` (MODEL_VERSION).

**1. The blowout term, fitted (`nba/minutes.py`).**
- Data: ESPN's pre-game spread for 2,519 of 2,521 regular-season games of
  2024-25, 2025-26 and 2026-27 to date (the core odds API keeps the pre-game
  line; the scoreboard drops it). Base = production minutes before this term
  (faded prior, the two-game trend), every player-game.
- Starters really lose minutes in lopsided games, less than the hand-set term
  said: at |spread| 14+ they played 0.943 of base (term: 0.921); the bench
  gained more (1.069 vs 1.050). Least squares: beyond 8 points, starters
  −0.73% a point (was −1.2%), floor −8% unchanged; bench +0.94% a point (was
  +0.8%), cap +8% (was +5%); rotation players faded between, as before.
- Error, old → fitted: 4.803 → 4.790, 4.727 → 4.722, 4.730 → 4.723 (all
  player-games, three seasons); on |spread| > 8 games 4.822 → 4.787, 4.784 →
  4.769, 4.670 → 4.647. A threshold of 6 was also fitted and lost to 8 in all
  three seasons.
- The operator's first example. A missing star moves the spread, and the
  spread now moves both teams' minutes by the measured amounts. Within a
  spread band, a missing 28+ minute regular moved starters' minutes only ~1%
  beyond what the spread said (own star out: +2.5% in close games — the
  teammate side, entry 69), so no second minutes term was added.

**2. The opponent's missing defenders (`nba/opponents.py`, new).**
- Replayed on 35,347 player-games of 2024-25 and 2025-26 (10+ games of his
  own, 12+ minutes): with the opponent missing a regular AT HIS POSITION (G/F/C,
  the defence-vs-position groups), points per minute +4.0%, assists +4.2%,
  threes +4.2%, rebounds +1.9% against the opponent missing nobody; two or
  more at his position +5.7% / +6.6% / +7.3% / +2.8%; missing someone
  elsewhere only +1.4% points. A missing centre the most (opposing centres
  +10.7% points per minute).
- Relative to his own base games: delta = the opponent's regulars at his
  position listed Out/Doubtful tonight − the same count over his games this
  season (weighted like the base). Factor = 1 + beta × delta, clamped ±10%;
  beta per stat = the SMALLER of the two seasons' fits (points 1.5%, rebounds
  0.9%, assists 1.1%, threes 1.3% per missing regular); fantasy points take
  the three in proportion to his own scoring.
- Why the smaller beta. Fitted on 2024-25 and scored on 2025-26, all four
  stats improved (points −3.7 SE); fitted on 2025-26 (larger betas) and scored
  on 2024-25 it over-corrected slightly. At the smaller betas: 2025-26 points
  / rebounds / assists / threes MAE −3.7 / −1.9 / −2.0 / −0.9 SE; 2024-25
  points −0.5 SE, the other three within 1 SE; and in BOTH seasons the
  under-projection in games where the opponent was missing defenders at his
  position shrank (points −0.49 → −0.13 and −0.76 → −0.41 a game).
- This season first. A regular is 20+ minutes over 3+ of the team's games
  THIS season before tonight, so a player out since opening night (already
  absent in every game this season) counts for no one. The base count reads
  this season's games only: last season's late-season absence rate is not
  imported (same-team players' per-minute points in a season's first ten games
  ran 1.02× last season's).
- Not done: "a strong defender" by individual defensive quality — the replay
  measures the position match and the regular's minutes (20-28 and 28+ moved
  the same); matchup data (who guards whom, stats.nba.com) is the refinement.

**Recording.** Each pick: `opponent_absences` (who is out at his position,
tonight vs his games' usual, the factors, the basis) and per-stat
`opponent_absence_factor` in the drivers; each priced line:
`opp_absent_delta`, `opp_absent_out`.

**Verification before deploy.** 17 synthetic checks (scratchpad
`minutes/verify70.py`) — the fitted slopes, floor, cap and the old tag's
re-price; the opponent factor on a regular at his position, not at another
position, not on a Questionable, not on a 2-game player, smaller when his
games already met the absence, off for an earlier tag / no opponent / a dated
re-run / a failing read; the priced row. Entry 69's 20 checks still pass.
Live research scan (PrizePicks, 296 priced, nothing posted or recorded): the
fitted blowout term on 146 rows (Tatum at an 11.5 spread −0.82 minutes, was
about −1.4); the opponent factor on 8 rows today (early season: few out
tonight have 3+ games this season).

## Entry 71 — iOS: Apple In-App Purchase for the membership, the Gambling age rating, a 60-second preview (App Review 2026-10-27; operator 2026-10-27)

**App Review (version 1.0, build 10, rejected 2026-10-27).**
- 2.3.6: "you must select 'Yes' for 'Gambling'".
- 3.1.1: "The app accesses digital content purchased outside the app, such as
  Subscriptions, but that content isn't available to purchase using In-App
  Purchase." The reviewer's screenshot was the welcome screen's Subscribe card
  (Stripe in the browser).

**Operator answers (2026-10-27).** Download Apple's root certificate: yes. An
Apple subscriber gets the Discord role: "Yes, full membership". Prices: "Same
as website". Set Gambling via the API: yes. Then: "continue on with needed
apple fixes"; "there should be a preview of the app as well that lasts 60
seconds, people want to see what they're buying before they buy it".

**Done.**
- Age rating: `gambling: true` on BaselineEV's declaration (ASC API, 200).
- App Store Connect: group "Baseline Membership" — `com.baselineev.app.weekly`
  ($10.00 US / $14.00 CA, 3-day free trial) and `com.baselineev.app.monthly`
  ($30.00 / $40.00); the app is sold in the US and Canada only. App Store
  Server Notifications V2 (production + sandbox) point at
  `/api/iap/apple/notifications`.
- Backend (`src/apple_iap.py`, 5ce216f): StoreKit 2 transactions and
  notifications verified against Apple Root CA - G3 (pinned SHA-256
  63343ABF…E9179, `src/certs/`); recorded in `subscriptions` as
  `apple:<originalTransactionId>` (customer "apple" / "apple-sandbox"), so
  has_access, the gate and the role sync need no second path; an older
  transaction never shortens a period; refunds cancel at once; sandbox
  purchases unlock the app for 24 h and never reach the role sync. Access
  answers say source/reason "apple"; the portal hands Apple subscribers to the
  App Store. 18 offline checks with a stand-in CA (`verify_iap.py`).
- A second review sign-in with NO membership (`APP_REVIEWER_PURCHASE_EMAIL`
  / `_CODE`, 16 chars, in Railway and mobile/.secrets) so the reviewer reaches
  the paywall and can buy; the member review account is unchanged.
- App (5ce216f, 8cd8e91, 093c883): expo-iap 6.1.1; Subscribe-with-Apple card
  on welcome and locked (StoreKit's own prices/periods/trial, Restore, the
  auto-renew terms, Terms of Use + Privacy links); an app-wide purchase sync
  that finishes a transaction only after the backend has it; the Stripe card
  stays US-only as "Or subscribe on the web"; the account sheet labels
  "Subscription (App Store)" and opens Apple's subscription settings.
- The 60-second preview: the website's free look (server clock + signed pass)
  on the phone, keyed by a keychain install id (`x-app-device`) instead of the
  address so carrier-NAT phones and App Review devices do not share one
  minute; a countdown bar over the tabs with Subscribe; back to the paywall
  when it ends. Production's `PREVIEW_WINDOW_SECONDS` was 120 against the 9/13
  ruling and entry 39 ("60 s"); set to 60 (website too). The 24-hour reopen
  (`PREVIEW_RESET_HOURS=24`) is unchanged.
- Review notes rewritten (3,516 chars: what changed, account A, account B and
  how to buy, features, services) and the description's "bought on
  baselineev.com" replaced by a Membership paragraph with the Terms and
  Privacy links.

**Still needed before resubmitting.** The operator's Paid Apps Agreement
(App Store Connect → Business; nothing can be sold or reviewed without it); a
review screenshot on each subscription (from build 11 on TestFlight); the
subscriptions attached to the version; then Submit.

## Entry 72 — Open email sign-up: any address gets a sign-in code (operator 2026-10-27)

**Operator words.** Asked whether to let anyone create an account in the app
with just their email (new users could only sign up through Discord, a 4.8
risk now that the membership is sold in the app): "Yes, open email sign-up".

**Change (946680c).** `magic_link.request_link` sends the link and code to any
valid address (was: a live subscription or the review address); the account
it creates has no membership and lands on the paywall. Bounds: one email a
minute and 6 a day per address, 12 an hour per requesting IP;
`EMAIL_OPEN_SIGNUP=0` restores members-only. The response stays identical
either way. App copy: "Sign in or create an account", "Continue with email",
"Your email — New here? The code creates your account." The website's email
sign-in uses the same endpoint, so it opens there too. Review notes updated
to the new button names. Build 11 (EAS 9746284a) was cancelled before
finishing so the reviewed build carries this copy; the rebuild is EAS
cdd059e2.

## Entry 73 — The tennis board pricer priced nothing from 10/22 to 10/27; fixed (operator report 2026-10-27)

**Operator words.** "tennis fetching is slow on the website, and not fetching
at all on the app currently".

**Cause.** Slow mode (522163d, 2026-10-22) gave `prop_calculate` a second
required argument, the web request, to read its X-Proj-Manual header. The
backend board pricer (`src/board_pricer.py`) calls that endpoint function
in-process and kept passing the PropRequest alone, so every row raised
TypeError, was filed as a transient failure and retried every pass — the live
board reported `last_pass_failed` = every row, `priced` 0. The app reads only
backend-priced tennis rows, so it showed no tennis projections; the website
fell back to pricing each row itself (~40 s each through the proxy).
Side effect: the board's priced plays (FREEZE_LOG 29, the bias-correction
sample) were not recorded from these pricings for those five days.

**Fix (4aede2d).** The pricer passes a bare internal request (no X-Proj-Manual
header, so slow mode lets it through as before 10/22); a failing row is now
logged and kept on the pricer status (`last_error`) instead of only in the
row record. Verified live 13:27 ET: rows pricing again (7 PrizePicks, 8
Underdog four minutes into the first pass), no error. Model unchanged.

## Entry 74 — Build 12 pulled from review; the review build fixes "/ day", sign-in-then-purchase and non-member sign-in (operator 2026-10-27)

**What the operator's TestFlight test of build 12 showed.** The weekly plan
read "$10.00 / day" (StoreKit reports a week as 7 days; the card printed the
unit alone); "Sign in to subscribe" stopped at the sign-in screen; and a
verified non-member email got "no active subscription" — /magic/verify and
/magic/code still refused non-members although request_link sent them a code
(so App Review's purchase account B could not have signed in either). The
operator had resubmitted build 12 without the subscriptions attached (both
MISSING_METADATA, no review screenshot).

**Operator answers.** "Pull it and resubmit fixed (Recommended)"; "Sign in,
then straight to Apple (Recommended)". Build 12's submission was cancelled
through the API (CANCELING).

**Fixes.**
- Backend (6f771a2): with open sign-up on, both sign-in endpoints issue a
  session for any verified address; members-only again with
  EMAIL_OPEN_SIGNUP=0. Live 13:50 ET.
- App (8db6439): the period comes from StoreKit's unit AND count (7 days =
  week); a signed-out tap remembers the plan (10 minutes) and opens Apple's
  purchase sheet once signed in, never for an account that is already a
  member; the signed-out buttons carry the plan's label.
- The review build is cut from build 12's code on branch `ios-1.0-review`
  (worktree E:\tmp\ios-release: e63738d + the card fix + the web-checkout
  note), WITHOUT the UI port, which stays on TestFlight (build 14, 94ae927).

**To resubmit.** TestFlight test of the review build → a screenshot of the
Subscribe card on each subscription → attach both subscriptions to version
1.0 → Submit for Review.

## Entry 75 — Tennis: the board posts when there is a board — hourly from 15:00, at the first look with 3+ Break Points Won lines or 4 plays from different matches (operator 2026-10-27)

**Operator words.** "the tennis board is not very full for matches tonight,
instead of giving a definitive time, can you instead poll the board every hour
and until at least 3 break point props are up or enough of value there is post
the slips". For today: "Hold today's 3 PM post (Recommended)" — the 15:00
board was held (TENNIS_HOLD_DATES=2026-10-27, bot restart 14:28) and today's
slips post at the first hourly look that qualifies once this is live.

**What changed (bot only; the model, the scan and the selection are untouched).**
- `tennis_board_poll` looks at :00 every hour from PICKS_GEN_HOUR (15:00)
  through TENNIS_POLL_LAST_HOUR (22:00) ET. Each look runs the full scan, as
  the fixed-time trigger did, and posts the ⭐ slip + slip (FREEZE_LOG 67/68)
  at the first look where PrizePicks lists TENNIS_GATE_BP (3) or more Break
  Points Won lines (standard lines, one per player) OR the scan has
  TENNIS_GATE_PLAYS (4) or more qualifying plays from different matches.
  "Enough of value" is read as enough for both two-leg slips. Below both,
  nothing posts and nothing is said; the next hour looks again. The 22:00 look
  posts what there is, as the fixed time did (the no-play notice when nothing
  qualifies), so a day is never silent.
- One post per card: the duplicate guard (slate dates, 2026-08-03) ends the
  polling once the card's plays are in the record, and an in-process marker set
  when the gate opens covers a failed record read and a send that fails
  part-way — one attempt per card, like the fixed-time trigger.
- `daily_picks_generate` (the fixed 15:00 post) stands down while
  TENNIS_BOARD_POLL is on (except on ONEOFF_SCHED_DATE).
- The Late Value (20:00) runs only after the day's slips have posted; while the
  poll is still waiting it posts nothing.
- Nothing from the poll goes to #admin-alert (NBA-only), including an
  unreadable board at the last look; its state is in the bot log
  ("tennis board poll: …").
- The gate counts Break Points Won on the board the scan itself parsed
  (`pick_of_day.LAST_BOARD_PROPS`), so a look costs one PrizePicks fetch.
- Settings: TENNIS_BOARD_POLL=1 (0 = the single fixed-time post again),
  TENNIS_POLL_LAST_HOUR=22, TENNIS_GATE_BP=3, TENNIS_GATE_PLAYS=4.

**Verified offline** (the real bot module, the scan stubbed): waits on an
unreadable board, on 2 BP lines + 3 plays, and on 5 plays from 3 matches;
posts on 3 BP lines and on 4 plays from 4 matches; stops after one post with
every record read failing; the 15:00 trigger stands down; the Late Value waits
for the slips; looks at 15:00–22:00 America/New_York. At 14:45 ET the board
listed 31 standard tennis lines over 18 matches, 3 of them Break Points Won.

**Deploy.** TENNIS_HOLD_DATES set back to 2026-10-22 (--skip-deploys), then
the bot deployed at 15:31 ET (bdfd503f, after the no-deploy window). The
startup log at 15:36 reads "TENNIS BOARD POLL ON … hourly 15:00-22:00 ET";
the first look is 16:00, so today's slips post from 16:00 at the earliest.
First live look, 16:00: the board had grown to 9 Break Points Won lines and
9 qualifying plays from different matches (3 BP lines at 14:45), so it posted
at 16:01 — ⭐ Ugo Humbert Break Points Won + the second slip, 2 legs each.

## Entry 76 — Recaps show the day's slips while the boards post slips — NBA, tennis and NFL, ⭐ tracker kept (operator 2026-10-27)

**Operator words.** "send the results as the slip pairing, but keeping the
pick of the day tracking"; "3pm rescan slip should just read slip 3"; "if a
refund is one leg and the other leg misses it is a lost slip"; "yes until lists
go out again this is how i want recaps to look for all 3 sports".

**What changed (recaps only; picks, grading and the record are untouched).**
- While POTD_PAIR_ONLY is on, the NBA, tennis and NFL recaps list the slips —
  "⭐ Slip", "Slip 2", "Slip 3" (a rescan's or the Late Value's slip is just
  the next number; "Slip 1" leads when no ⭐ was earned) — each with its legs
  and a slip result: ✅ CASHED, ❌ MISSED, ↩️ REFUNDED, ⚪ PUSH (⏳ LIVE appears
  only in previews; a recap posts once every pick has settled). The 📋 Record
  block reads "Slips: x/y cashed", then "Picks: x/y cashed", then the ⭐ Pick
  of the Day and the month's ⭐ record. NFL gains the two ⭐ lines (it had
  none). When lists return, the old layout returns.
- Slip grading: any missed leg loses the slip, even beside a refunded leg
  (operator 10/27); otherwise a live leg holds it, a VOID leg refunds it
  (operator 10/15), all pushes push it, and the rest cashed (a pushed leg drops
  out). Refunded and pushed slips count on neither side of "Slips".
- The records keep no slip column, so slips are rebuilt from the logging
  order: a posting run logs its slip plays together and in slip order (⭐
  first — bot._slip_plays), so a run is the rows logged within 2 minutes of
  each other and its slips are consecutive pairs; pairs never cross runs.
  Limits: a re-run that dedupes a leg (the 18-hour duplicate guard) or a
  failed log can shift a run's pairs; days before 10/26 were lists and do not
  pair.
- NFL slip recaps read each book's rows straight from the NFL record, which
  has held exactly the slip plays since 10/26. Reading the plays back from the
  board channel stopped at the newest board message — with slips, the second
  slip — and would have dropped the ⭐ slip.
- Shared code: backend/slipview.py (groups, result, record_line), used by
  nba/recap.build_recap_embed(as_slips=…) and the bot's daily_recap_embed and
  nfl_recap_embed (as_slips=POTD_PAIR_ONLY).

**Verified.** All 12 slip-result combinations; grouping for board + Late
Value, a lone ⭐ and a day with no ⭐; dry renders from the live records for
NBA 10/27, tennis 10/27 and 10/28 and NFL 10/26; previews posted to the test
channel 1564444694778478722 (nobody pinged, nothing marked). The old-layout
recaps for tennis 10/27 and NFL 10/26 had already posted, so no list day
re-posts in the new layout (NFL looks back 3 days).

**Deploy.** Bot 0df9362b at 01:28 ET (live 01:33), backend 89741e22 at 01:33
(live 01:36, keeping the nba code fingerprint equal for projshare). First live
recaps: the 10/27 NBA recaps at 02:03 ET, in the slip view — PrizePicks and
Underdog each Slips 2/3 (both ⭐ slips missed on Towns), Picks 5/6, both ⭐s
cashed (Castle, Clingan).

## Entry 77 — NBA: a missing teammate priced by a league-wide fit when the player's own games cannot say — every regular out tonight, back, joined or gone since last season, against the player's base games (operator 2026-10-28)

**Operator words.** I showed the operator that both 10/28 ⭐ plays were
Minnesota UNDERs with Anthony Edwards out and the teammate term at ×1.000, and
proposed a posting guard. The operator answered "yes build the guard and make
it live", then, before it was built: "instead of a guard can you create the
projection calibration for such situations in the future". No guard was built.

**Model version.** `2026.10.28-absence-fit` (MODEL_VERSION). Every earlier tag
re-prices exactly as before.

**What was wrong.**
- `nba/absences.py` reads a missing teammate from this season's games without
  him: 5 of those, and 10 with him. So all October it reads nothing. Entry 69
  retired last season's pairing because it made projections worse.
- McDaniels points U 17.5: Edwards listed out, 0 games without him, ×1.000.
  Posted 13.41; the 10/22 model said 17.06. Dosunmu points U 16.5: posted
  13.03; the 10/22 model said 15.91.
- The only term that reacted was the market term. It cut both players 1.5% for
  Minnesota's lower implied total.

**What changed.**
1. `nba/teammates.py` (new): one league-wide fit, applied to every regular
   teammate the pairing cannot price.
   - Change against his base games: delta = (out tonight ? 1 : 0) − his base
     games' share without that regular.
   - Base games are weighted as the base weights them: this season blended,
     last season at the prior's own weight (minutes 1 game, rates 6 / 8 / 4 / 8
     games, fading over games 20–30).
   - A regular out tonight lifts him. A regular back after missing his recent
     games, or one who joined since last season, lowers him.
   - A regular of his team last season who is gone lifts him. This counts from
     his third game.
   - Rates: 1 + b_same·X_same + b_other·X_other + b_gone·X_gone, clamped
     ±15%. X = Σ delta × that regular's share of the team's stat.
   - Coefficients (the smaller of the two seasons' fits, same / other position
     group / gone):

     | Stat | same | other | gone |
     |---|---|---|---|
     | points | .303 | .302 | .269 |
     | rebounds | .003 | .075 | 0 |
     | assists | .281 | .221 | .294 |
     | threes | .127 | .110 | .173 |

   - Minutes: += Σ delta × the regular's minutes × a slope per minute missed
     (starter / bench): same position .037 / .087, other .012 / .046, gone
     .045 / .058. Clamped ±15%, never past 40, none on a restriction.
   - The shot model: threes take the threes factor. Two-point attempts and free
     throws take the factor that brings his points total to the points factor.
   - Fantasy points: the points, rebounds and assists factors at 1 / 1.2 / 1.5.
     Steals, blocks and turnovers are unchanged.
   - Regular:
     - 20+ minutes over 3+ of the team's games this season; or
     - while he has under 3 games for the team: 20+ minutes over 20+ games for
       it last season (his last team then), not since seen for another team,
       and in its box scores this season or on its injury report tonight.
   - Gone: last season's regulars of his team(s) then, who are not a regular
     here and have not played for this team this season.
2. `nba/absences.py`: the pairing is unchanged. It still prices a teammate
   whose this-season sample is met. Every other teammate goes through the fit,
   and the two multiply under the same clamps.
3. `nba/props.py`:
   - Passes the usage, position, projected minutes and restriction to the term.
   - Feeds the shot model its points factor.
   - The "usage up" confidence bonus (+4) no longer lifts an UNDER under this
     tag.
4. `nba/pricedlines.py`: each priced line stores `absence_fit` (the minutes and
   rate factors, and who moved them).

**Why: the replay.** Every player-game of 2024-25, 2025-26 and 2026-27 to date
(43,960). Selection-free; nothing is fitted to any line.
- The base carries the production blowout term (real pre-game spreads) and the
  market term (real implied totals), so the fit is net of both.
- Absences come from the box scores.
- Scripts: scratchpad `minutes/team_build3.py`, `team_fit3.py`,
  `team_eval3.py`.

Full-projection error, base → with the term:

| | 2024-25 | 2025-26 | 2026-27 to date |
|---|---|---|---|
| points, all | 4.93 → 4.83 (bias −0.23 → −0.15) | 4.85 → 4.77 (−0.20 → −0.14) | 4.85 → 4.82 (n=904) |
| points, 24+ min | 5.48 → 5.40 | 5.42 → 5.35 | 5.31 → 5.32 |
| points, star out | 5.29 → 5.12 (bias −1.72 → −0.69) | 5.06 → 4.93 (−1.55 → −0.52) | 4.79 → 4.89 (n=62, bias −0.23 → +0.62) |
| points, star back | 4.68 → 4.56 | 4.64 → 4.50 | 4.48 → 4.32 |
| minutes, all | 4.83 → 4.64 | 4.77 → 4.60 | 4.86 → 4.83 |

- Assists, rebounds and threes improve overall too.
- Fitted on one season and scored on the other: the same gains (points 4.85 →
  4.77 and 4.93 → 4.83; star out 5.06 → 4.93 and 5.29 → 5.11).

**Tested and not shipped.**
- Only teammates out tonight: the intercept was −4.5%. Applying the slope alone
  lifted points +0.5 a game; worse overall.
- Arrivals without departures: the same error in 2024-25 and 2025-26, but it
  pulled every rebuilt roster down (the 10/28 board's qualified rows: median
  −3.3%; Jaylen Brown −15%).
- Departures from opening night: 2026-27 worse (4.890 against 4.823). New
  regulars cannot qualify before 3 games, so departures alone lifted the
  opening week.

**What it says about 10/28 (research re-scan, nothing posted).**
- McDaniels points U 17.5: 13.41 → 14.73, confidence 75 → 71.
- Dosunmu points U 16.5: 13.03 → 15.01, confidence 75 → 65.
- Both stay UNDER. Last season McDaniels scored 27% more per minute without
  Edwards (16 games), far above the league's average redistribution. The fit
  prices the league's.
- Edwards out lifts both. Arrivals since last season lower them: Dosunmu,
  Kuminga, Ball, Shannon. Departures lift them: Randle, Reid.

**Open.**
- 2026-27's star-out games (n=62): the base was not under-projecting them, and
  the term overshoots (+0.62). Within noise (0.8 SE); the read below decides.
- The pairing, once its sample is met (mid-November on), multiplies its ratio
  on a base that may already carry the absence. Not changed here. A replay is
  owed before pairings start to apply.
- 2026-27's base over-projects points: +0.94 a game on the replay's 904
  player-games. The opening-week item, separate.

**Pre-registered read (by 2026-11-04).** Graded priced lines of this tag, with
the term's stored factors divided back out:
- points, rebounds and assists MAE and bias where the term moved the
  projection 2%+ (n ≥ 300), and overall;
- star-out lines apart.
Never judged by W-L.

**Verification before deploy.**
- 38 synthetic checks (scratchpad `minutes/verify77.py`):
  - the hand-computed McDaniels case;
  - out, back, joined and gone;
  - a traded-away regular, a player seen elsewhere, a listed one;
  - departures from game 3;
  - the skip, the clamps, the restriction and the 40-minute ceiling;
  - starter against bench, position groups, the standard path;
  - the shot-model points factor and fantasy;
  - the absences wrapper (skip, products, clamps), and the previous tag
    unchanged.
- Live research scan of the 10/28 PrizePicks board: 892 lines priced, no
  errors, every row carrying the fitted block. The qualified rows' change
  against the previous tag: median −1.2%, mean −0.25%.

**Deploy.**
- Backend a20768e1 at 17:52 ET.
- Bot fcdbf527 at 17:58 ET. Its 17:00 tennis poll had already logged the card
  as posted, so the restart could not interrupt a post.
- Live check on the backend (the website's path), tag
  2026.10.28-absence-fit:
  - McDaniels points 17.5 → 14.59 UNDER (confidence 68).
  - Dosunmu 16.5 → 14.96 UNDER (confidence 58).
- Today's posted slips were priced on the previous tag and stand as posted.
- The first board on this tag is the 10/29 11:00 NBA board.

## Entry 78 — NBA: position defence fitted on top of the team-level read, one position per player on every book, head-to-head tested and logged in shadow (operator 2026-10-31)

**Operator words.**
- "nba slips keep going 1/2 and there hasnt been a slip cashed on underdog for
  nba in days"
- "i think h2h performance a player has against a team and position defense
  are not actually factored into the projection, they simply exist for end
  user show and they need to factor into projection"
- "payton pritchadd under fantasy was a prop at high confidence for a list and
  based on h2h and weak perimeter defense, he always always puts up pretty
  good numbers against the bulls"
- "im referring to h2h player performance like pritarchds stats vs the bulls
  h2h regardless of team hes played on"
- On his minutes: "he just comes off the bench as a 6th man"; "bench players
  get minutes not all but most of them".

**Model version.** `2026.10.31-matchup` (MODEL_VERSION). Every earlier tag
re-prices exactly as before.

**What was wrong.**
- Head-to-head was display only: nothing in the pricing path read a player's
  past games against tonight's opponent.
- Position defence was in, but broken in four ways:
  - `ratings.opponent_factor` REPLACED the team-level rank with a positional
    one whenever the row carried a position, and through the first month it
    read last season's positional table outright (`DVP_CURRENT_MIN_GAMES`).
    Pritchard Fantasy U 28.5 on 10/30 took ×0.955 for "rank 7 of 30 vs G"
    from 2025-26, while the current team-level read had Chicago 26th (×1.06).
  - Only rows carrying a position took it. Since 10/26, 49 of 49 PrizePicks
    stat cells were positional and 10 of 56 Underdog cells were: Underdog rows
    carry no position, and the roster reader fails on the bot. One player in
    one game was priced against two different defences.
  - Points and threes on the shot model took no positional term at all.
  - It was a rank band, never fitted: ranks 11–20 moved nothing, the
    extremes ±10%.
- Most of the Pritchard miss was minutes: 26.0 projected, 34.8 played. He led
  Boston in minutes in a 14-point win against a −14.5 spread.

**What changed.**
1. `nba/matchup.py` (new): what the opponent allows HIS position beyond what it
   allows everyone. D = P / T per opponent, position group (G/F/C) and stat;
   factor 1 + β(D − 1), clamped ±5%.
   - E per player-game: his to-date per-minute rate that season, blended with
     his previous-season rate (worth 300 minutes) or his group's league rate
     (150), × the minutes he played.
   - T: Σ actual / Σ E over every player-game against the opponent this
     season, blended with last season's at 10 team games
     (`ratings.PRIOR_TEAM_GAMES`). P: the same over his group. Pace and the
     defence's general level cancel in P / T.
   - β, the smaller season's fit net of the team-level read: points .176,
     rebounds .056, assists .212, threes 0 (the seasons disagree on sign).
   - Fantasy weights the three by his own mix, as `nba/teammates.py` does. On
     the shot model, two-point attempts and free throws carry what the threes
     do not.
2. `opponent_factor` is always team-level under the tag. The positional rank
   no longer replaces it; the position term multiplies it.
3. Positions come from the roster reader, else the shipped snapshot
   (`nba/positions_snapshot.json`: 707 players, from the same reader through
   the stats proxy on 10/27), else the board's own listing. That is the
   source the table files every opposing player under. Board-first let the
   books disagree: PrizePicks lists LeBron James at F, the rosters at C.
4. Head-to-head in shadow: his meetings with the opponent this season and
   last, whatever team he was on, as a raw ratio and shrunk at 8 meetings.
   Logged on every priced line and shown in the basis, at weight 0.
5. Priced lines store `position_defence` (factors, position, H2H). The output
   key is not `matchup`, because board rows carry that key as the game string
   the posts and the site print.

**Replay** (scratchpad `minutes/matchup_build.py`, `matchup_fit.py`,
`matchup_eval.py`, `matchup_raw_h2h.py`, `matchup_ship.py`).
- Every player-game of 2024-25 and 2025-26 (43,960 rows). The base is the
  shipped absence-fit projection; the team-level ratio T is the control in
  both arms.
- Team-level read: β .52 / .66 points, .79 / .98 rebounds, .77 / .71 assists,
  .49 / .62 threes. Held-out error gains of up to 8 standard errors.
  Production already carries a team-level term; unchanged.
- Position deviation: positive in both seasons for points (.18 / .41),
  rebounds (.07 / .06) and assists (.33 / .21); threes −.03 / +.29.
  - Held-out error is neutral (points 4.820 → 4.820 and 4.764 → 4.763).
  - At the extremes it is right: in the tenth of player-games whose position
    the opponent allows most, points bias −4.0% → −3.0% (2024-25) and
    −3.2% → −2.3% (2025-26).
- Head-to-head, the operator's definition (his output against that team over
  his norm, every season, whatever team he was on):
  - raw and alone, a small positive coefficient (points .03 / .10, rebounds
    .08 / .09, assists .03 / .05);
  - raw beside the team-level read: points −.02 / +.04, rebounds +.02 / .00,
    assists −.08 / −.04, threes −.01 / −.01. What raw H2H carries is the
    opponent's defence, which the projection already reads;
  - net of the defence it is never positive in both seasons, and the bias is
    flat across H2H tenths (3+ meetings) in both seasons.
  - So it is logged, not applied.
- Tested and NOT shipped: the blowout term by role (started 2 of the last 3,
  2025-26 per-game starters; `minutes/blow_role.py`) instead of by minutes.
  - Bench players on 12–20 minutes gain +1.06% a point beyond 8.
  - Bench players on 24–28 minutes go −0.13% a point, and on 28+ −0.82%.
  - The role version is worse overall (+7.8 SE) and for bench players on 24+
    minutes (4.68 → 4.80). The minutes-based term stays.

**Live research scan, 10/31 boards, before deploy.**
- PrizePicks: 469 priced, position on all 469, the term applied on 314,
  team-level defence on every row. Qualified rows against the previous tag:
  median −0.2%, 10th to 90th percentile −4.5% to +0.8%. One lean flips.
- Underdog: 173 priced, position on 173, applied on 115. Median 0.0%, 10th to
  90th percentile −1.1% to +0.7%.
- All 173 players on both boards take the same position and factors.
- 27 synthetic checks pass (`minutes/verify_matchup.py`).

**Pritchard 10/30 under this tag, estimated.** The team-level read replaces
last season's guard rank (×0.955 → ×1.06), and D(CHI, G) points 0.979 gives
×0.996. Fantasy about 21.7 → 24 against 28.5: still UNDER. The H2H reading:
11 meetings, +14% over his norm, in shadow.

**Open.**
- The team-level rank band itself (±10% at the extremes) is not fitted. The
  fitted strength of T suggests about ±5% at two standard deviations. Not
  changed here.
- Pre-registered read by 2026-11-14, on graded priced lines of this tag:
  - error and bias with the position factors divided back out, on all lines
    and where a factor moved 1% or more;
  - whether the shadow H2H reading predicts the residual on live lines
    (n ≥ 500).
  - Never judged by W-L.

**Deploy.**
- Backend `83479c38` at 09:16 ET, then the bot `29fc7839` at 09:18 ET.
  The bot logged "NBA model version 2026.10.31-matchup (previous
  2026.10.28-absence-fit)" and built the tables: 30 opponents, 13,118
  player-vs-team meeting pairs.
- The halted billing work-in-progress (10/29) was set aside in a git stash
  for both uploads, so neither shipped it.
- Live check on the backend (the website's path): Gilgeous-Alexander
  assists, Mitchell fantasy and James rebounds all read team-level defence
  and carry the position block and the shadow H2H.
- The first board on this tag is today's (10/31) 11:00 NBA board.

## Entry 79 — One slip a day for every sport: the ⭐ and a partner that clears the bar, the ⭐ alone when none does (operator 2026-11-02)

**Operator words.** "change all sports to one slip a day, if there is a potd
and there isn't a pair that clears the threshold, post only the potd"

**What it replaces.** Entries 67 and 68: each tennis / NBA / NFL board posted
two slips from the four strongest plays of the full scan — [⭐, #2] under
@everyone and [#3, #4] — and the NBA 3 PM rescan and the tennis Late Value
each posted one more slip.

**What changed** (`discord-bot/bot.py`, switch `ONE_SLIP_A_DAY`, code default
on; it acts only while POTD_PAIR_ONLY is on).
- Every board (tennis, NBA per book, NFL per book) posts ONE slip:
  - ⭐ earned: the ⭐ and its partner. The partner is the strongest other play
    of the full scan that cleared the board's own bar (the plays the board
    qualifies), one per match / game (one per player on a one-game NFL
    slate). The partner never comes from the ⭐'s own match / game.
  - ⭐ earned, no such partner: the ⭐ alone, as a one-leg ⭐ card under the
    @everyone.
  - No ⭐ earned: the two strongest plays, with the no-POTD line; with fewer
    than two, nothing posts.
- `potd_slips` returns the first slip only; the second is always empty.
- NBA 3 PM rescan: no slip when the book already posted one for that slate
  (`_nba_posted_before`, which reads the record after a restart). It still
  publishes the priced lines and the website table, and still runs the
  availability check of the posted plays. It posts the day's slip only when
  the morning board posted nothing for that book.
- Tennis Late Value, the extension scan and any manual additional-plays call
  (all of `_post_second_wave`): nothing posts once the day's tennis slip is
  up (`_tennis_card_posted`, record-backed). The bot carries
  `SECOND_SCANS_ENABLED=false`, so the Late Value was not posting anyway;
  this keeps it from making a second slip if that is ever switched back on.
- Unchanged: every slip play is graded and the ⭐ tracked; the recaps rebuild
  slips as consecutive pairs within one posting run (`backend/slipview.py`),
  so a ⭐ posted alone grades as a one-leg "⭐ Slip". No lists, line alerts or
  slate posts. MLB is untouched (out of season, and outside entry 67's
  ruling). The website and the app are unchanged.
- ONE_SLIP_A_DAY=0 restores entry 68's two slips and the rescan slips.

**Verification.** 7 offline checks (scratchpad `verify_one_slip.py`, the two
functions lifted from `bot.py`): ⭐ + partner from another game; ⭐ alone when
nothing else clears the bar or the only other play shares its game; no ⭐ →
the two strongest or nothing; switch off → the old [⭐, #2] + [#3, #4].
`bot.py` compiles.

**Deploy.** Bot `4bc90303` at 01:47 ET. At 01:48 it logged "POTD_PAIR_ONLY +
ONE_SLIP_A_DAY ON (operator 2026-11-02)". The backend is unchanged. The first
boards under the rule are today's (11/02): the NBA 11:00 board, the tennis
poll from 15:00, and the next NFL eve board.

## Entry 80 — At most two slips a day for every sport; no Aces or Double Faults on a tennis slip (operator 2026-11-02)

**Operator words.** "aces and double faults need to be removed from tennis
slips" / "instead of 1 slip make all sports maximum 2 slips"

**What it replaces.** Entry 79's one slip a day (switch `ONE_SLIP_A_DAY`,
removed). Entry 79's ⭐-alone rule stands: "if there is a potd and there isn't
a pair that clears the threshold, post only the potd".

**What changed — two slips** (`discord-bot/bot.py`, `MAX_SLIPS_A_DAY`, code
default 2; acts only while POTD_PAIR_ONLY is on).
- Every board (tennis, NBA per book, NFL per book) posts at most two slips,
  entry 68's shape:
  - the ⭐ slip under @everyone: the ⭐ and the strongest other play of the
    full scan that cleared the board's bar, one per match / game (one per
    player on a one-game NFL slate); the ⭐ alone when no such play exists;
  - slip 2 (no ping): the next two strongest, one per match / game, when
    there are two more;
  - no ⭐ earned: the four strongest as two slips, the no-POTD line on the
    first; fewer than two plays, nothing.
- NBA 3 PM rescan and tennis Late Value (all of `_post_second_wave`): one slip
  only while the book's day has fewer than two. The count is the day's posted
  slip plays halved, rounded up (a ⭐ alone counts as one slip), read from the
  record (`_nba_posted_before`; `_tennis_slips_up`, new), so a restart does not
  reset it. A two-slip board means no rescan slip; a one-slip or ⭐-alone board
  leaves room for one. The bot still carries `SECOND_SCANS_ENABLED=false`, so
  the Late Value does not post at all.
- `MAX_SLIPS_A_DAY=1` is entry 79's one slip a day; `3` lets each rescan add a
  third slip as before 11/02 (entries 67/68).

**What changed — no Aces or Double Faults on a tennis slip**
(`TENNIS_SLIP_EXCLUDE_PROPS`, code default "Aces,Double Faults"; `"-"` clears
it; acts only while POTD_PAIR_ONLY is on).
- The tennis scans that build slips (the board and the Late Value) pass these
  props to `pick_of_day._rank_board` as `drop_props` (new parameter, also on
  `generate_ranked_and_slip`). They leave the pool where the shadow props do,
  before the per-player and per-match dedupes and the prop caps, so the same
  player's or match's next play takes the slot, and the ⭐ is chosen without
  them. Logged as `POD_DROP_PROP`.
- The hourly poll's gate (entry 75) counts these remaining plays: 3+ BP Won
  lines or 4 slip-eligible plays from different matches.
- Not logged as picks. Every line is still recorded and graded by the
  priced-play log (entry 29), so prop bias and the DF forward test keep their
  data.
- Lists are untouched: with POTD_PAIR_ONLY=0 the boards carry Aces and Double
  Faults again (the 10/18 ruling).
- `scripts/tennis_board_now.py`: the dry run uses the same drop and prints the
  two slips it would post.

**Unchanged.** Every slip play is graded and the ⭐ tracked; the recaps rebuild
the slips from the logging order (`backend/slipview.py`). No lists, line
alerts or slate posts. NBA and NFL props are unchanged by the drop. MLB is
untouched. The website and the app are unchanged.

**Verification.** Scratchpad `verify_two_slips.py`, 22 checks, 0 failures.
- `potd_slips` / `_slips_in` lifted from `bot.py`: two slips; the ⭐ alone;
  one slip when only three plays qualify; caps 1 / 2 / 3; the rescan room in
  every reachable state.
- The real `generate_ranked_and_slip` on a fake board: with the drop, no Aces
  / DF in the pool, legs or ⭐; a player's BP Won takes back the slot his Aces
  held; a match's Fantasy Score takes back the slot the opponent's DF held.
  Without the drop, the board is as before.
- Read-only `_tennis_slips_up()` against the live record (scratchpad
  `slips_up_live.py`): the 11/02 card's four plays from the 11/01 board count
  as 2. That board's ⭐ slip carried Claire Liu Double Faults; under this
  entry it could not.

**Deploy.** Bot `d3f7c079` at 07:22 ET. At 07:25 it logged "POTD_PAIR_ONLY ON,
AT MOST 2 SLIP(S) A DAY per book (operator 2026-11-02) … tennis slips carry no
Aces or Double Faults". The backend is unchanged. The first boards under the
rule are today's (11/02): the NBA 11:00 board (the 15:00 rescan then has no
room when it posted two), the tennis poll from 15:00 for the 11/03 card, and
the next NFL eve board.

## Entry 81 — FanDuel tennis plays: moneyline, To Win At Least 1 Set and the game spread, posted daily at 17:00 ET; the game spread's three-set level no longer comes from the Total Games projection (operator 2026-11-02)

**Operator words.** "i want to start posting moneylines too, since fanduel can
be fetched can we limit it to tennis covering to win a set and spreads" / bar:
"EV +5%, -250 to +250" / "i want this to be ready to post by 5pm tonight, you
have the test channel where it can be sent" / on the three-set finding below:
"make the fix now".

**Exception to North Star rule 4, by the operator's order.** A new market
ships posting, not in shadow. Every priced side is still logged and graded, so
the shadow record exists alongside the posts from day one.

**What posts** (`discord-bot/bot.py` `fanduel_plays_post`, `book_board.py`).
- 17:00 ET daily (`FANDUEL_POST_HOUR/MINUTE`), tennis channel, no ping, one
  embed "Tennis 11/3 · FanDuel", one line per play: player, bet, FanDuel's
  price, our chance, EV.
- The next card's matches on the PrizePicks tennis board, each priced once
  through `pick_of_day._evaluate` (same player resolution, scheduled-opponent
  rule and card-date filter as the board) with `book_markets` on and
  `priced_play` off.
- The bar: EV >= +5% at FanDuel's own price, American -250 to +250, the match's
  market win probability present (anchored), a Sofascore event to grade it
  on. One side per match (its best EV), strongest EV first, at most 3
  (`FANDUEL_MIN_EV`, `FANDUEL_MIN/MAX_AMERICAN`, `FANDUEL_MAX_PLAYS`).
- `FANDUEL_MARKETS` (default all three) names which markets may post;
  `FANDUEL_PLAYS_ENABLED=0` posts nothing and keeps the selection in the log.
- A card posts once (in-process, then the log's posted plays since noon the
  day before). AUTOPOST_ENABLED, TENNIS_HOLD_DATES and POD_SKIP_DATE apply.

**Pricing** (`backend/main.py` `_price_book_markets`, `src/book_plays.py`,
`src/api/book_odds.match_markets`). FanDuel's full menu (`tab=popular`):
MATCH_BETTING, PLAYER_A/B_TO_WIN_AT_LEAST_1_SET (Yes sides post) and
MAIN_MATCH_GAME_HANDICAP (the handicap is in the runner name; half-game lines
only). FanDuel prices no set spread; +1.5 sets is the win-a-set Yes. Every side
reads the match's ONE set of scenario probabilities at the shared win
probability (entry 18): moneyline S1+S2, win a set 1-S4 (opponent 1-S1), game
spread `game_spread_mixture` at FanDuel's handicap. FanDuel's two-way price
de-vigged proportionally gives the fair probability beside ours; EV = p x
decimal - 1. In-play or closed markets and started events are skipped; the
event is the closest to our scheduled start within 18 h.

**The log.** Every priced side, before the match, in the durable cache under
`bk:` (one row per match x market x side; first pricing kept beside the latest;
`book_version` fd-2). The bot flags what it selected and posted, freezing the
posted price. Graded from the corpus at 06:50 and 13:20 ET: retired /
defaulted is void, except a set already won settles To Win A Set. Units at 1
stake. `/api/admin/book_plays` (record by version: Brier ours vs FanDuel's
fair, the bar's subset, the posted plays), `/mark`, `/posted`.

**The fix (data bug, FREEZE_LOG 26's rule).** The first preview (14:00 ET, the
11/03 card, 42 matches on FanDuel) put our three-set chance at the 0.12 floor
for every 72%+ favourite (11 of 23 matches checked) where FanDuel's win-a-set
prices said ~0.30-0.35, and at ~0.50-0.56 for even matches where they said
~0.39-0.40. Cause: `props.match_scenario_probs` (written 10/09, the website's
game spread) still passed the Total Games projection into
`ptgw_scenario_mixture`, which inverts it as if it were the MEAN match length
— but that projection is 70% the book's total LINE, a median. Entry 26 removed
exactly this coupling from Player Total Games Won ("drove BOTH three-set legs
to the 0.12 floor"); Fantasy Score and Break Points never had it; this path was
missed. It now follows `PTGW_P3_FROM_TOTAL` (default off) like PTGW, so the
spread and the FanDuel markets read the outcome-fitted gap/hold construction
the props already use (offline: 79% WTA 0.165 -> 0.232, 75% ATP 0.185 ->
0.278, even matches ~0.41). The market was the diagnostic, not the target.
No posted prop moves (the board never passes a spread); the website's game
spread cover chances do. No MODEL_VERSION bump: no prop's number changes.

**Held, 2026-11-02 16:10 ET (operator: "don't post live at 5pm today first figure
out why the 3pm tennis scan released nothing").** `FANDUEL_PLAYS_ENABLED=0` set on
the bot (Railway env, `--skip-deploys`) and the bot redeployed (`682121d5`, 16:10 ET,
logged "FANDUEL PLAYS SHADOW (not posted)"). The 17:00 job prices and logs; it posts
nothing until the operator says otherwise. Earlier deploys: backend `90ddaedc`
(13:51) and `0ea83b59` (the three-set fix, 14:13), bot `36c22a62` (14:13).

**Why the 15:00 tennis poll posted nothing.** PrizePicks returned 429 Too Many
Requests to the bot's board fetch at 15:00:00 ("board unavailable — waiting"); the
16:00 poll read the board and posted the slips at 16:02 (⭐ Moise Kouame BP Won).
The NBA and NFL line refreshes run every 45 minutes counted from the bot's START, so
the 14:13 restart (this entry's bot deploy) put them at 14:59:05 and 14:59:13; at
15:00:00 the NBA 3 PM rescan and the tennis poll both fetched the same
`projections?per_page=1000`, the fourth request in a minute, and both got 429. The
tennis fetch does not retry, so the miss cost the hour. The 14:45 pre-warm had read
the board and found 10 qualifying plays. Not a model or gate fault.

## Entry 82 — The 11/03 overnight release: NFL back on v1; NFL "did not play" from snap counts; one shared PrizePicks fetch; slips only from proven confidence bands, everything else a single; NBA confidence calibrated; NBA/NFL closing lines (operator 2026-11-02)

**Operator words.** "Full investigation and fixes. Plays post again in about 12
hours. Everything must be fixed, tested, and deployed by 10:00 AM ET" / "RULE
FOR EVERY FIX: backtest it against the current live version on the same
historical data. It ships only if it's better (hit rate and projection error)
and calibration isn't worse" / then, on the slip design: "i want this applied
to all slips, i dont want nba posts excluded".

**1. NFL live posting: off v2, onto the fixed v2 (`2026.11.03-nfl-v3`)**
(`nfl/versions.py` LIVE_VERSION; NFL_LIVE_VERSION names any tag).
`index(None)` reads the pin, so project(), applies() and every stamp follow it
on the boards, the website and the priced-line log. Why v2 came off: it
projected starters 15-36% under the line on every posted play (Chase
receiving yards 56.8 vs 81.5), leaned UNDER about 90% of the time, and its top
confidence bands hit 21-40%. The pin went to v1 first, as ordered. The fixed
build then beat v1 on the same games (see "Investigations"), so the release
ships v3 as live. Rollback to v1: `scripts/rollback.sh nfl-v3`.

**2. NFL grader: "did not play" from snap counts** (`nfl/recap.py`
snap_participation / regrade_voids, `nfl/pricedlines.py` settle /
regrade_voids, `src/nfl_priced.py` voids + apply_grades(reopen_voids),
`/api/nfl/priced/voids`, `/api/nfl/priced/regrade`; `NFL_SNAP_GRADING=0` =
the old rule). nflverse's weekly stats carry no row for a player who took the
field and recorded nothing, and the grader voided him. A snap of any kind that
week now means he played and his missing stat is 0. Snap counts publish a day
or two after the games, so voids are re-read every resolve pass (21 days) and
settled when the player turns out to have played — posted picks and priced
lines. Found by the 20-pick spot-check (Cade Otton, 57 of 60 snaps, receptions
UNDER 3.5 voided on both books). Regrade run 2026-11-02 23:00 ET: 19 posted
voids checked, 13 regraded (10 OVER losses that had been hidden, 3 UNDER
wins), 6 true inactives stay void. Corrected posted record (excluding the 9/17
and 9/20 anomaly rows): v1 93-68 -> 93-74 (55.7%), v2 7-11 -> 9-11, all
102-85 (54.5%). The priced-line voids regrade on the first resolve pass after
this deploy.

**3. One shared PrizePicks fetch** (`backend/core/prizepicks.py`; tennis
pick_of_day._fetch_board, nba/lines.py, nfl/lines.py). One request per
process at a time (lock), cached PP_BOARD_TTL=180 s, a 429 / 403 / 5xx /
timeout retried at 30, 60, 120 s (Retry-After honoured), and the last good
board (< 30 min) served when every retry fails — a run prices on a board
minutes old instead of nothing. `PP_SHARED=0` = the old per-caller fetch.
The NBA and NFL website refreshes run at fixed :20 and :50 ET instead of
every 45 minutes from start (`PP_FIXED_TIMERS=0` = old). Offline: 10
concurrent callers -> 1 request; 429, 429, 200 -> board; all refused -> stale
board; nothing cached -> None; 404 -> no retry. Why: the 11/02 15:00 tennis
poll and 29 NBA board runs since 10/26 priced nothing on a 429. PrizePicks'
Terms of Service (updated 2026-10-19), section 16(l), prohibit "any robot,
spider, or other automatic device, process, or means" to access the Site or
App, and sections 3 / 4(a) license personal, non-commercial use only —
reported to the operator; the fetch is unchanged in kind, only in volume.

**4. Slips only from proven confidence bands; everything else a single**
(bot.py slip_bands / leg_ok / split_board / _post_slips_and_singles /
singles_embed; slipview.is_single / singles; the three recaps;
`SLIP_BAND_RULE=0` = the old slips). One rule for tennis, NBA and NFL: the
board's four strongest plays (one per match / game); a leg qualifies when its
5-point confidence band (80+ together; NFL probability as a percentage) has
hit >= SLIP_BAND_MIN_HIT 0.60 over >= SLIP_BAND_MIN_N 30 graded posted picks
of that sport, both books, all versions (the operator's definition: "per
sport", "historically in the graded record"). Qualifying legs pair into at
most MAX_SLIPS_A_DAY slips; every other play posts in one "Singles" post,
labelled lower confidence; no qualifying leg -> no slip, the Singles post
carries the ping. The ⭐ follows the same rule — shown only when its own band
qualifies. Rescans (NBA 3 PM, tennis Late Value) post a slip only from two
qualifying legs. Singles are logged as pick_group "single" (tennis) or
drivers.post_kind "single" (NBA / NFL) and recapped in their own field.
Bands that qualify at deploy: tennis none (best 70-74 57.6% of 238), NBA none
(70-74 57.0% of 107), NFL 60-64 (61.2% of 49 before the regrade).
Backtest on the posted boards since 10/26, bands as of each day: no posted
leg in any sport was in a qualifying band, so the rule posts no slip — actual
slips cashed tennis 4/11, NBA 10/34, NFL 1/7; as singles the same plays went
13-10, 37-30, 6-8. A posting rule the operator specified, applied as written.

*AMENDED 2026-11-03 ~01:00 ET (operator, on the dry run): "the header name
shouldnt say single, it should just post in the previous board format that
existed before".*
- **The board post.** The plays that are not slip legs now post in each sport's
  own board embed: tennis's ranked board, "🏀 M/D PrizePicks Board", "🏈 M/D
  PrizePicks Board". The ⭐ card comes first when the ⭐ is among them.
- **The text.** The board's old no-⭐ line is back ("No Pick of the Day today
  ... Board below."), and so is the old push text ("{sport} board is up ...
  tap to see the board"). There is no "Singles" title and no lower-confidence
  note.
- **The code.** bot.board_post builds the live post and the dry run alike, from
  tennis_board_embeds, nba_board_embeds and nfl_board_embeds.
- **The recaps** label those plays "Today's Picks", as they always labelled the
  board.
- **Internally** they stay tagged single (pick_group / drivers.post_kind), so
  no recap pairs them into a slip.
- **Confidence still differs between books** when the books post different
  lines (Zay Flowers OVER 42.5 = 64% on PrizePicks, OVER 45.5 = 62% on
  Underdog). That is correct: each book's play is priced on its own line.

*AMENDED 2026-11-03 ~06:00 ET (operator): "potd gating shouldnt change,
zverev would be the potd here".*
- **The ⭐ keeps its own gating** (tennis has_star, NBA pick_star, NFL
  NFL_POTD_MIN_PROB). The band rule only decides whether the ⭐ may be a slip
  leg.
- **A ⭐ that is not a slip leg** posts as it always did: its card first, then
  the board from #2, under a plain @everyone, ahead of any slip.
- **The case.** The dry run's Zverev, UNDER 2.5 BP Won at 76% (band 75-79,
  47%), had been hidden; he is the ⭐ again.

*AMENDED 2026-11-03 ~06:00 ET (operator): "moise kouame and fokina match was
cancelled, the slip posted with cerundolo was a refund and should be graded as
such".*
- **The slip.** The 11/02 ⭐ slip was Kouame BP Won U1.5 (#1771, graded VOID
  at 05:33 ET) with Cerundolo BP Won U2.5 (#1772, still to play).
- **The rule.** slipview.result now settles a slip by whichever leg decided it
  first:
  - a VOID refunds the slip the moment it lands, even with the other leg still
    to play;
  - a miss that landed BEFORE the void still loses it (the 10/27 ruling);
  - without timestamps (NBA/NFL rows carry none) a miss beside a void loses, as
    before.
- **History.** Of the two tennis slips with a void leg since 10/25, neither
  changes: Dart W + Fernandez VOID was already refunded.
- **Shipped.** Bot afe827a3, live 05:59 ET (commit d437007), bot only:
  slipview is not in the projshare fingerprint.

*AMENDED 2026-11-03 ~21:00 ET (operator), on a mock in the test channel:
"subscribers still want slips"; "For subscribers to get slips daily, the slip
legs have to come from the top four plays, as before ... top four plays";
"list first".*
- **The band rule is OFF** (`SLIP_BAND_RULE` default 0). Slips come from the
  board's top four plays again: the ⭐ + #2 and #3 + #4, one per match / game,
  at most MAX_SLIPS_A_DAY. `SLIP_BAND_RULE=1` brings the gate back for the
  legs.
- **Every board posts its LIST first,** under the @everyone: the ⭐ card, then
  the board, up to MAX_RANKED_PLAYS (tennis) / NBA_MAX_PLAYS / NFL_MAX_PLAYS.
  It uses the board embed each sport posted before 10/26. The slips follow,
  unpinged.
- **Tennis runs two passes.** The list comes from a pass with every prop,
  Aces and Double Faults included (10/18). The ⭐ and the slip legs come from
  the slips' pass without them, dropped before the dedupes (FREEZE_LOG 80).
  The ⭐ replaces its own copy on the list.
- **Every posted play is logged and graded.** Slip legs are logged in slip
  order. The rest of the list is logged as pick_group / post_kind "single", so
  the recaps show "⭐ Slip", "Slip 2" and "Today's Picks".
  - The repeat guard remembers the whole list, so the rescans never re-post a
    listed play.
- **Backtest route.** Read-only `GET /api/admin/nba_priced/rows?version=`
  (service / admin token) returns the graded NBA priced lines with trimmed
  fields. It is for the calibrated re-ranking backtest.
- **Bot path.** bot.board_post / _post_list_and_slips / pair_slips /
  _slip_legs_for.
- **Tests.** 7 offline checks (list first, ⭐ slip and slip 2, no-⭐ board,
  sender order, Aces kept on the list, ⭐ not duplicated, push text).
- **Checked live.** The 11/02 ⭐ slip now reads REFUNDED. The tennis dry run
  posts "⭐ PICK OF THE DAY — 11/4" (Zverev) over the "🎾 11/4 PrizePicks
  Board".

**5. NBA confidence calibrated** (`2026.11.03-calibrated`; nba/props.py,
board.py, store.py, calibration.py; `NBA_CONF_CALIBRATED=0` = framework
number). The posted and recorded confidence is the calibrated chance of
hitting — sigmoid(k x logit(P(side))), k fitted per version on graded priced
lines, until now `conf_shadow` — and the framework number, kept as
`confidence_framework`, still sets the bar and the order (the map is
monotone, so the same plays are chosen: hit rate and projection error
unchanged by construction). A new version without its own fit uses the
newest earlier version's (2026.10.31-matchup: k 0.312 on 1,320 lines, raw
mean P(side) 57.4% against a 52.7% hit rate) rather than the hand-set 0.36.
NBA posts are NOT excluded (operator): they follow rule 4 like every sport.

**6. NBA and NFL closing lines** (nba_picks / nfl_picks `closing_line`,
`closing_line_at`; database.observe_closing_lines;
`/api/{nba|nfl}/results/observe-lines`; bot _observe_closing_lines after
every website refresh; `CLOSING_LINES=0` = off). Each refresh writes each
book's current line onto that book's PENDING posted picks of today and later;
the books pull a line at tip-off / kickoff, so the last write is the close.

**Rollback.** `scripts/rollback.sh <change>` — nfl-v3 (to v1), nfl-v2, nfl-snap-grading,
slip-band-rule, nba-calibrated, pp-shared-fetch, pp-fixed-timers,
closing-lines (+ the investigations' switches below): sets the env switch
with --skip-deploys and redeploys the affected service(s) through deploy.sh.
**Dry run.** `scripts/dryrun_all.py` — every sport's real scan, slip rule and
post builders, posted to the TEST channel 1564444694778478722 only (operator
2026-11-03: "run the dry run to #admin-alert / it needs to post here
1564444694778478722"); `--print` posts nothing.
**Cadence from here (operator):** one model release per sport per week at
most, each backtested first.

**Investigations under the backtest rule.**

*Tennis count-prop OVERs — WTA Break Points Won SHIPPED (`2026.11.03-bp-elastic`,
props.bp_scenario_mixture `bp-elastic-1`; `BP_SCEN_ELASTIC=0` = old mixture,
`BP_SCEN_ELASTIC_TOURS` default WTA).* Cause (lead "scenario games / inputs"):
the mixture took each scenario's break count as the fitted table x an ASSUMED
scale — the full matchup level in a win, 0.35 of it in a loss, nothing for the
win probability inside a scenario. Measured walk-forward on ~14k tour-level
player-matches per tour (fit before 2026-07-01): WTA level elasticity 0.55 /
0.58 in the wins and 0.78 / 1.17 in the losses, a bigger favourite breaks a
little LESS inside every scenario (-0.085 to -0.102 per logit, all 16 period x
scenario cells), and the WTA table sits 1-10% high — so a strong-returning
favourite (the OVER lean) was inflated most (level 1.34 straight-sets win:
live 6.36 breaks, realised 5.16, fit 5.19). The bias predates 10/12 (posted
OVERs projected +1.37 above the actual before it); softer lines had hidden it.
Out of sample, live -> fix: priced plays 10/18-11/02 n=86 hit 48.2 -> 54.2%,
fair-line error +0.22 -> +0.14, MAE 1.41 -> 1.37, Brier 0.2449 -> 0.2379 (WTA
n=47: 44.4 -> 55.6%, Brier 0.2530 -> 0.2403); posted picks 09/01-11/02 n=127
55.1 -> 59.1%, error +0.33 -> +0.06, MAE 1.39 -> 1.26, Brier 0.2546 -> 0.2469;
corpus WTA 07/01-11/02 n=2,162 63.7 -> 64.8%, error +0.258 -> +0.006, MAE 1.596
-> 1.556, Brier 0.2243 -> 0.2208. Disclosed exceptions: the corpus's last 16
days alone (n=341) hit 65.1 -> 63.3% with error / MAE / Brier still better;
some by-lean subsets are worse, but they compare different rows (the fix moves
borderline OVERs to UNDER). With the switch off the code is identical to the
old file on 3,528 test inputs; ATP is unchanged with it on.
NOT shipped (no variant beat live on every criterion): ATP Break Points Won
(hit up on priced plays but Brier worse 0.2351 -> 0.2513, posted hit 56.9 ->
49.0%), Aces (no level bias on the 24 unselected plays, error -0.09), Double
Faults (OVER and UNDER both ~48%; a carried bias and the df-serve-1 shadow
were both worse). Leads that did not hold: the bias reset (production applied
0.000 to every graded play, and a carried correction made DF worse), line
levels (83 of 88 plays kept their first line), stale or defaulted inputs (0
fallbacks across 165 posted BP picks). The `bp-rel-1` shadow is worse than
live (Brier 0.2476 vs 0.2425) and must be re-baselined on the new WTA P(side).
The version bump would have zeroed the per-version bias of every prop, so
priced_plays.bias now carries the newest earlier version's value per prop
until the new version has its own (`PRICED_BIAS_CARRY`): Total Games keeps its
+0.766 exactly (verified on the logged plays), Aces / DF stay uncorrected as
before.

*NFL v2 volume step — fixed v2 SHIPPED as `2026.11.03-nfl-v3` (model2 change
key `v2_fix`; props.project passes applies("v2_fix", version), so pricing AS
v2 is production's v2 exactly: 18 of 18 pending lines identical, 16 of them
moved by v3).*
- **Cause.** The acceptance replay priced each week with the men who actually
  played. Production's rotation is a guess (the last two games, minus OUT,
  plus anyone the report lists), and v2 treated that guess as certain twice:
  1. The team's targets and carries were shared over men who would not play.
     Board-relevant targets came out 3.0-5.1% low (2025 / 2026) against 0.4-2.9%
     in the replay, and 5-8% low with no report.
  2. Each listed-active key teammate cut a game to x0.30, so shares rested on
     1-3 games, and the board selected the noisiest gaps.
  - Ruled out: team volume, rates, the prior-season blend and the left-early
    weight. Over all 464 priced lines the mean was only a few percent low; the
    15-36% gaps are the board choosing its biggest disagreements.
  - Tonight's MNF lines reproduce production to the cent.
- **Fix.**
  1. Each man's share is normalised on his fitted probability of playing
     (PLAY_P, 2024-25, share-weighted), with a small entrant reserve.
  2. Shares use a 10-game half-life with the teammate-context cut off.
  - Part 1 alone failed the rule (2026 hit .614 vs v1 .624); part 2 earns
    the pass.
- **Backtest: v1 -> v2 as live -> v3, pooled over props, on identical events.**

  | set | n | hit | MAE | Brier | log loss |
  |---|---|---|---|---|---|
  | proxy 2025 | 5,429 | .622 / .625 / .636 | 19.17 / 18.24 / 18.24 | .2283 / .2253 / .2221 | .6482 / .6432 / .6353 |
  | proxy 2026 | 2,184 | .624 / .615 / .629 | 19.80 / 19.43 / 19.22 | .2309 / .2318 / .2253 | .6555 / .6581 / .6420 |
  | book 2026 | 308 | .477 / .545 / .536 | 26.54 / 24.26 / 24.11 | .2893 / .2566 / .2565 | .7888 / .7070 / .7069 |

- **Disclosed exceptions.**
  - Receptions miss on hit rate on 2026 proxy lines (.624 vs .633), and are
    worse on book MAE (2.09 vs 2.08).
  - Receiving yards tie on hit rate on book lines and are worse on MAE (25.38
    vs 25.35).
  - The 2026 pooled hit edge (+0.5 points, 95% CI -1.6 to +2.3) is not
    significant. Brier and MAE gains hold in both seasons.
  - The book lines are mostly v1's own selections, which favours v3.
- **Not changed.**
  - Every model is still over-confident in the 60-70% bands on book lines
    (v3: 60-65% shown -> 46.5% hit, n 86).
  - The UNDER tilt comes from the probability layer (`_ratios2` / `dist2.CAL`).
    The next step is refitting it on v3, or publishing the shadow `conf_market`
    (book Brier .2565 -> .2494).
  - Found, left: `prep()` merges two players' histories when their names
    collide.
- **Files.** Commits 15a2587 + c319959 (`analysis/nfl_v2_fix/`). The
  verification is `verify_versions.py`.

**Deploy record (2026-11-03 ET).** Entries 82 and 83 went out together.
- *Backend 4fae60cd, live 00:29 (commit 6279c58).* Live checks:
  - the revoke list is 0 and the grant list 12;
  - `/api/nfl/priced/voids`, `/api/admin/book_plays` and `/api/nba/calibration`
    answer 200;
  - no startup errors.
  - It replaced 049cea3a (00:25, the same release without NFL v3).
- *Bot 43533abc, live 00:33.* The startup reads "Subscription role sync ...
  GRANT-ONLY", and FanDuel is still in shadow.
  - The env overrides are only FANDUEL_PLAYS_ENABLED=0 (bot) and
    SUB_REVOKE_GRACE_DAYS=0 (backend); every other switch runs on its code
    default.
  - The startup banner for the band rule (log text only) is committed and
    goes out with the next bot deploy.
- *INCIDENT, 00:13-00:25.* Setting SUB_REVOKE_GRACE_DAYS without
  --skip-deploys made Railway rebuild the backend (4b10492a) from OLD source,
  from before late October.
  - The evidence: the routes above returned 404, the subscribers debug had only
    ready/rows/sample, and the revoke list was 57 because the old code ignores
    the grace setting.
  - For about 9 minutes the website and app ran that old code.
  - The bot removed nobody in that window (no sync line). Its first cycle on
    the fixed backend was +3 roles, the past_due members.
  - Rule restated in the deploy memory: never let a variable change redeploy.
- *The board-format amendment.* Backend a43bf489 went live at 00:58, carrying
  only the nba/recap.py label. It went out so the projshare NBA fingerprint
  would match the bot's. Bot 82f63359 went live at 05:33 (commit 198c294).
  - The laptop slept from 00:58 to 05:29, so the bot deploy came then.
  - The Elo job runs on the backend, which was left alone at 05:30.
  - The startup reads "SLIP BAND RULE ON ... every other board play posts in
    the board's own format", and the refreshes run "at :20 and :50 ET".
  - The 00:50 refresh was the first live use of the shared fetch: NFL read the
    PrizePicks board at 00:50:00 and NBA reused it 7 s later, with no 429.
  - Closing lines need a pending NBA/NFL pick on a current slate. There was
    none overnight (no NBA games on 11/03, the MNF picks are 11/02's), so the
    first writes come after the next boards post.

## Entry 83 — Premium access: nothing automatic takes it away — the role sync only grants, past_due keeps access, a failed Discord lookup uses the last answer (operator 2026-11-03)

**Operator words.** "a side task, users keep reporting they're being kicked in
an out of the premium from both whop and stripe access, remove all blocks at
this time; we will cirlce back for a free trial spam workaround another time".

**What was flipping people.** Three automatic paths, each costing access
that came back minutes later:
- *The role sync fought Whop.* The bot removed the premium role from every
  Discord id whose Stripe record had lapsed in the last 14 days (26 ids on
  11/03). The same role is granted by Whop's bot and by hand, and the sync can
  only see Stripe. So a member who took a Stripe trial and then paid through
  Whop lost the role, Whop gave it back, and the next cycle took it again. The
  bot log shows it, e.g. 11/01: -1 at 06:43, +1 at 06:46, -1 again at 07:46.
- *past_due cost access at once.* One declined charge removed the role and
  the app access until Stripe's retry went through (8 past_due rows on 11/03).
  A late `invoice.payment_failed` landing after the recovery did the same to a
  member whose payment had already gone through.
- *The website/app check failed closed.* A Discord 429 or timeout on the role
  lookup answered "no access", and the gate held that refusal for 60 s. The
  website and the app re-ask `/api/auth/me` every time the tab or app comes back
  into view, so a member was dropped to the paywall and let back in on the
  next look. The lookups burst after a board's @everyone, which is when Discord
  rate-limits them. A Stripe subscriber in the server got the refusal too: the
  Stripe check never ran after a failed lookup.

**What changed.**
1. *Role sync is grant-only* (bot.py `SUB_SYNC_REVOKE`, default 0). Nobody
   loses the role to the sync; grants are unchanged. The startup line says
   GRANT-ONLY. The second guard is the backend env `SUB_REVOKE_GRACE_DAYS=0`,
   set 2026-11-03 00:13 ET as the immediate stop. That redeploy reran the
   running image (0ea83b59 -> 4b10492a) with nothing else changed, and it
   emptied the revoke list before any code shipped. It stays, so the old bot
   still running during the batched deploy cannot remove anyone either. The
   lapsed records the trial-spam follow-up starts from are still listed in
   `/api/billing/subscribers` debug.lapsed.
2. *past_due entitles* (billing.ACTIVE_STATUSES / database.ENTITLED_STATUSES,
   one switch `PAST_DUE_ACCESS`, default 1). It applies to the website/app
   entitlement, the grant list, find_subscription's choice of row and the
   subscriber list. Access ends when Stripe cancels after its retries.
3. *A failed Discord lookup uses the last answer* (discord_auth
   `ROLE_LAST_KNOWN`, default 1). The order is this process's last answer
   however old, then a durable last-known record, then the Stripe check as
   before. The durable record is `role_last_known:<id>` in the cache table, kept
   14 days and written when the answer changes or every 6 h. It survives
   restarts and is shared by replicas. A 429 also pauses lookups for Discord's
   Retry-After (1-60 s) instead of adding to the burst. Only someone with no
   answer on record and no Stripe subscription is still refused, and the gate
   now holds that refusal for 5 s, not 60. A real role removal (a lookup that
   succeeds without the role) is respected as before.

**Not changed.**
- The trial gate (FREEZE_LOG 62: card first, one per card / Discord, prepaid
  and fingerprint-less cards get no trial) decides who gets a FREE TRIAL. It
  never takes access away from anyone, so it is not one of the paths above.
- The premium gate itself stays on: non-members still see the paywall.
- Whop's own bot still removes the role when a Whop membership ends; we do
  not control that.

The trial-spam consequence the operator accepted: a trial that ends unpaid
keeps the Discord role, since nothing removes it now. Fixing that is the
follow-up.

**Tests.** `backend/tests/test_access_unblock.py`, 7/7: a rate-limited member
keeps access and nothing is sent inside Retry-After; after a restart the
durable record decides; a real removal is respected; never-seen + unreachable
is refused unless Stripe-active; ROLE_LAST_KNOWN=0 is the old fail-closed
check; past_due on/off; the gate's 5 s vs 60 s hold.
`tests/test_trial_gate.py` 36/36 unchanged. A simulated bot sync with a fake
guild: SUB_SYNC_REVOKE=0 grants 1 and removes 0; =1 removes the 2 lapsed again.

**Rollback** (`scripts/rollback.sh`):
- `role-removal` (SUB_SYNC_REVOKE=1 on the bot + SUB_REVOKE_GRACE_DAYS=14 on the backend; both services)
- `past-due-strict` (PAST_DUE_ACCESS=0, backend)
- `role-fail-closed` (ROLE_LAST_KNOWN=0, backend)

Shipped in the same batched deploy as entry 82.

## Entry 84 — /prop, /match and /spread price a scheduled match at its own venue when no tournament is picked (operator 2026-11-03)

**Operator words.** "it was a user error, they didnt input the surface, some
users could miss this step so instead if a match is fetched and it matches up
with a scheduled match it should fetch the surface the same way the bot does
when it scans the board".

**The case.** A member asked /prop for Fritz vs Molčan Break Points Won 2.5
with the tournament left as None. The command priced a generic court
("Generic surface · ST 36"): 3.0, OVER, 60%. The board priced the scheduled
venue, Paris indoor, a quick court: 2.0, UNDER, 68%. Re-sent both ways
against the live backend, the court was the only difference.

**The change** (bot.schedule_fill). When the tournament is None, the commands
read both players' next scheduled match with the board's own lookup
(/api/player/next-match). If one is against the other, the request takes
exactly the board's fields:
- the tournament as the court;
- its surface;
- qualifying from its name;
- indoor when Sofascore says True (the backend's list otherwise);
- the start time.

The card then shows the tournament. A tournament the member picks still
stands. A matchup that isn't scheduled, or a lookup that fails, prices as
before.

**Checked.**
- Fritz vs Molčan now sends "Paris, France" + indoor + start and gets 2.0,
  UNDER, 68%, the board's number.
- 5 offline checks pass: a scheduled match fills the fields; other matchups
  are untouched; an explicit tournament is respected; the opponent's feed and
  a name match are used, qualifying is read from the name, and indoor None
  defers; a failure leaves the request alone.

## Entry 85 — FanDuel's line and prices beside our lines: the website's boards and the projection commands; everything else built 11/03 ships dark (operator 2026-11-04)

**Operator words.** "the fanduel odds for where props can be fetched need to
be shown to end users as well" (11/03); "i dont see fanduel lines anywhere on
the website, they should appear on the closed card as well"; "deploy this to
the website and discord as well when using projections only live at this
time"; "add it to lists and slips too but send these to test channel first".

**Display only.** Nothing here feeds a projection, a confidence, a pick, a
slip or a record. FanDuel's line is shown beside ours where FanDuel lists the
same prop; where it does not, nothing is drawn.

**The data** (backend `src/fanduel_props.py`, `GET /api/fanduel/props?sport=`;
built 11/03, 52 tests). FanDuel's public API, NJ host, curl_cffi, no
User-Agent override; cached in-process ~7 min per read; a member route, the
bot reads it with the service token. Coverage measured 11/03: NBA 87% of our
lines, NFL 58%, tennis 60%. FanDuel has no Break Points or Double Faults
markets, so tennis shows Total Games and Aces only.

**The row shown for one of our lines** — one rule in three places (website
`frontend/src/mobile/fanduel.js`, bot `discord-bot/fanduel_view.py`,
Matchups `matchups._fd_pick`):
- FanDuel's MAIN line when it has one, its own number even when ours differs;
- no main line (tennis aces; a bench player FanDuel only ladders): the rung
  nearest our line, only within 1.0 of it — "25+ points +1800" beside an 8.5
  line is a real price that says nothing about ours. Ties: two-sided first,
  then nearest even money;
- names without accents, periods or Jr./Sr./II-IV; first initial + surname
  only when exactly one FanDuel player fits.
The price on our side reads bold.

**Live in this release.**
- Website: the board's closed card (its headline play), every prop row of the
  open card, Top Plays, and the desktop Screener rows (wide and narrow) — NBA,
  NFL and tennis. One shared read per sport, held 4 minutes.
- Discord: /prop (tennis Total Games, Aces), /nbaprop and /nflprop add a
  "💵 FanDuel" field. The reply never waits more than 6 s for FanDuel (a cold
  read finishes in the background for the next ask) and the read never holds
  one of the five backend command slots. `FD_PROJ=0` turns it off.

**Shipped dark (the operator has not released them).**
- Tennis Matchups (bot `TENNIS_MATCHUPS` unset = off; the website view has no
  way in — its switch is not rendered, to fix when it ships).
- Hit rates (website `HITRATES_ON = false`; backend `/api/hitrate*` unused;
  `discord-bot/hitrates.py` not wired).
- The Discord lists and slips do not carry FanDuel yet: test-channel mock
  first, then the operator's word.

**Checked.**
- 18 matching cases on FanDuel's saved responses pass on the website matcher;
  the bot module gives the same 18 answers; the Matchups rule agrees on all 8
  tennis cases.
- The bot's read: a slow cold read answers in 1 s without the field; a second
  ask while it is in flight starts no second read; after it lands the answer
  is cached; a prop FanDuel never lists reads nothing; a failing backend
  answers None at once.
- Website build passes; bot compiles.

**Deployed 2026-11-04** (one at a time, through `scripts/deploy.sh`; outside
every no-deploy window; the NBA recap poller re-checks the channel, so the bot
restart cannot double-post a recap):
- backend `3437e2ff` at 01:09 ET. Live check with the service token at 01:18:
  `/api/fanduel/props` served tennis 334 rows (87 events), NBA 1,228 (14),
  NFL 190 (15), all `available`. Tonight's boards through the website matcher:
  NBA 146 of 160 lines carry a FanDuel price (132 at our exact line), NFL 142
  of 208 (107 exact; most misses are later-week games FanDuel has not posted).
- bot `784bf810` at 01:19 ET; slash commands synced 01:22:46, no errors.
- website: Vercel `baseline-d2ceo7syi`, `assets/index-BO0xYvS3.js`, aliased to
  baselineev.com, www.baselineev.com and baselineev.vercel.app (all three
  verified serving it). The bundle carries the FanDuel reader and labels; the
  hit-rate chip is absent.
- Rollback: redeploy the previous builds (website `baseline-59n7zjbzg`), or
  `FD_PROJ=0` on the bot (`--skip-deploys`, then `deploy.sh bot`) to drop the
  Discord field alone.

## Entry 86 — NBA priced lines record what the board ranks by: confidence_framework, edge_sd served, and the calibrated %'s inputs (operator 2026-11-04)

**Operator words.** "Do this task here: 'Log framework confidence on NBA priced
lines'" (the follow-up raised by the 11/04 calibrated-ranking backtest).

**The gap.** Since 2026.11.03-calibrated, `confidence` on every NBA line is
the calibrated chance members see; the board still qualifies and ranks by
`confidence_framework`, then `edge_sd` (`nba.board._passes` / `_rank_key`).
The priced-line record (`nba/pricedlines._row`) never carried
`confidence_framework`, and its export (`src/nba_priced.ROW_KEYS`) dropped
`edge_sd` — so `/api/admin/nba_priced/rows` could not rebuild the live
ranking on any 11.03 line, and the backtest's caveat 1 said so.

**The change. Logged only: nothing the board reads changes.**
- `nba/pricedlines._row` adds `confidence_framework`, `p_under`, `p_push`, and
  the calibration it was shown with: `conf_k` (the slope) and `p_hit` (the
  unrounded calibrated chance). With them the shown % is exactly
  `calibrated_p(p_side, p_push, conf_k)`.
- `src/nba_priced.ROW_KEYS` serves those and `edge_sd`. `edge_sd` has been
  stored on every row since the record began (10/19), so it now serves for
  every past line. The other fields arrive with the next pricing; older lines
  simply lack them (nothing is invented). The store keeps the latest pre-tip
  pricing, so any scan after the deploy fills today's lines too.
- No MODEL_VERSION change.

**Checked.** `tests/test_nba_priced.py`, 10 tests:
- every field the row carried before is byte-identical to the deployed code's
  output on the same fixture;
- the scan rows are never modified (the board posts exactly what it did);
- stored and served through a JSON round trip;
- a line stored in the old shape now serves its `edge_sd`;
- a served row gives the same `_rank_key` and `_passes` as the scan row, and
  the posted order is rebuilt exactly; without the framework number it would
  not be;
- the shown % is reproducible from the row.
Backend suite 177/177.

**Ships with:** backend/nba changes move the projshare fingerprint, so the
backend and the bot deploy together (one at a time, `scripts/deploy.sh`).

## Entry 87 — The tennis board's duplicate guard counts every board pick, so a restart cannot post a card twice (operator 2026-11-04)

**Operator words.** "you ran a second board at 10pm, this means plays for
thursday and wednesday are on that board".

**What happened (11/03).** 15:00 ET: the board posted for the 11/04 card under
the band rule — ⭐ Nuno Borges and 3 more, 0 slips, all four logged
`pick_group "single"`. Every later poll said "already posted". 21:05 ET: the
release deploy (bot `889fda89`) restarted the bot, clearing the in-memory
`_TENNIS_POLL_POSTED`. 22:00 ET: the last poll asked `_tennis_card_posted()`,
which looked in the record for `"potd"` picks only, found none, and — the
last poll posts ungated — posted a second board: ⭐ Alexandra Shubladze, a
list of 7 and 2 slips (Shubladze + Tjen, Fritz + Medvedev), ids 1779-1785.
By 22:00 PrizePicks had Thursday's Hong Kong lines up, so two of its plays
are Thursday matches (Shubladze vs Pridankina and Eala vs Valentová, Thu 11/05
01:00 ET) while all seven are dated 11/04 (a pick's date is its generation
time, `_slate_date_of`). Wednesday's recap waits on them.

**The fix** (`_tennis_card_posted`). Every pick a board logs counts —
`_TENNIS_BOARD_GROUPS = ("potd", "single")` — and a board pick later
excluded from the record still counts (it was posted). The Late Value's "has
the board posted?" check is the same function, so it now also sees a
singles-only board (it skipped those days before).

**Checked** on the real 11/03 record, old guard vs new: 22:00 after the
restart False -> True; the same with the board excluded False -> True; today's
15:00 poll for the 11/05 card with both boards in the record False -> False
(posts, correctly); no board False -> False; a Late Value pick alone False ->
False.

Not deployed with this entry; it ships with the next bot deploy.

## Entry 88 — A tennis pick can be moved onto another day's recap; the 11/3 22:00 board's Thursday plays recap with 11/5 (operator 2026-11-04)

**Operator words.** "Move the whole ⭐ slip (Shubladze + Tjen) and Eala to
Thursday … Wednesday's recap shows Fritz + Medvedev plus the singles, and can
post Wednesday night. Thursday's recap shows last night's ⭐ slip, which
settles Thursday anyway, alongside today's board. this option".

**Why the whole slip.** The recap rebuilds a day's slips by pairing that day's
slip legs in posting order (slipview.groups). Moving Shubladze alone would
have paired Tjen + Fritz and left Medvedev alone on 11/4, and shown Shubladze
as a one-leg slip on 11/5. The ⭐ slip moves as a unit.

**The change.**
- Record: `picks.slate_override` (nullable; its own migration transaction,
  first, so the column exists even if a later migration statement fails),
  served as `slate_date` only on a moved pick. `POST /api/results/slate`
  {ids, slate_date | null} sets or clears it (admin token, gate-restricted).
  `scripts/set_pick_date.py`. Nothing is deleted; results are untouched.
- Bot: `_recap_date_of` reads it — daily_recap_embed, _post_recap_for and
  _maybe_post_ready_recap only. Posting keeps `_slate_date_of` (the duplicate
  guard, the day's slip count, the open-play filter, the POTD trigger, the
  second wave, the Underdog board), so a moved pick never makes a card look
  posted. A slip led by a ⭐ reads "⭐ Slip" wherever it falls; a moved-in
  slip reads "· from the M/D board".
- Website: `slateDateOf` reads it, so the Picks tab and the recap agree.
- Backend `_slate_date_of` (the ⭐ month record) reads it too.

**Checked.**
- `tests/test_pick_slate.py` (5, real database layer on SQLite): unmoved
  picks carry no slate_date; move and clear; nothing else on the pick changes;
  a malformed date is refused; the backend date rule reads the move.
- Backend suite 182/182.
- On the live record, print-only: 11/4 becomes Slip 1 Fritz + Medvedev and the
  singles (⭐ Borges, Zverev, Rinderknech, Fils, Falkowska, Djokovic); 11/5
  shows "⭐ Slip · from the 11/3 board" Shubladze + Tjen and Eala; today's
  15:00 poll still sees the 11/5 card as unposted.

**Applied** after the deploy: ids 1779 (Shubladze ⭐), 1780 (Tjen), 1784
(Eala) -> 2026-11-05. Undo: `scripts/set_pick_date.py --clear 1779 1780 1784`.

Also in this deploy: `.railwayignore` keeps `/.claude/` (agent worktrees) and
`/content/` (video output) out of the bot upload — neither is read by either
service; C: had run out of space (0.4 GB free after clearing).

**Deployed 2026-11-04 — entries 86, 87, 88 and FanDuel on the lists/slips
(entry 85, operator: "Now, FanDuel lists on")**, one at a time through
`scripts/deploy.sh`:
- 02:13 the first attempt failed before anything shipped: C: was full (0 GB),
  so the Railway CLI could not save its refreshed login and answered
  "Unauthorized". The operator cleared space; the login refreshed by itself.
- `FD_ON_BOARDS=1` set on the bot with `--skip-deploys` (no build triggered).
- backend `1766cd5f` 02:32 ET, live 02:35: `/api/results/slate` answers 401
  "admin token required" to the service token; `/api/results/record` loads
  (1,055 PrizePicks + 369 Underdog picks — the new column is fine);
  `/api/admin/nba_priced/rows` serves `edge_sd` on 2,741 of 2,741 10.31 rows.
- bot `6b75ac04` 02:35 ET (smaller upload: `.railwayignore`): slash commands
  synced 02:36; "FANDUEL LINES … projection commands ON; lists, ⭐ cards and
  slip legs ON"; no errors.
- website `baseline-23hd05gqf` (`assets/index-CULHuBwu.js`) aliased to
  baselineev.com, www.baselineev.com and baselineev.vercel.app; all three
  verified serving it.
- Then `scripts/set_pick_date.py 2026-11-05 1779 1780 1784` -> updated 3. The
  live record serves slate_date 2026-11-05 on exactly those three; rebuilt
  from it, 11/4's recap is Slip 1 Fritz + Medvedev and the singles, 11/5's is
  "⭐ Slip · from the 11/3 board" Shubladze + Tjen and Eala, and today's 15:00
  poll still sees the 11/5 card as unposted.

## Entry 89 — The NBA recaps show the slips that posted; the record's drivers are never cut mid-document (operator 2026-11-07)

*Operator, 2026-11-07, on the 11/6 recaps: "nba recaps posting slips that did
not post only 2 slips for nba post at this time".*

**What happened.** The NBA board posts its LIST (up to 10 plays), then at most
two slips from the top four (entry 82). Every play is logged; the list-only
plays carry `drivers.post_kind = "single"`, which is how slipview keeps them
out of the slips. nba/store.py sliced the drivers JSON at 4,000 characters,
and since the absences block joined it (10/29) the slice cut nearly every row
mid-document: 125 of 142 NBA rows since 10/28, every list-only row from
11/4 on. The tag was in the text but the document did not parse, so the
11/4-11/7 recaps paired the whole list into five "slips" (11/6 PrizePicks
read "Slips 3/5"; two slips posted). Tennis (pick_group column) and NFL
(nfl/store._drivers_json, never cut) were not affected; the website does not
read the tag.

**The fix.**
- `slipview.is_single` reads a document that does not parse by its text:
  `"post_kind": "single"`, written by json.dumps exactly so, ~1,700
  characters in, inside the kept part on every row. That fixes the reading of
  every row already logged, tonight's 11/7 included.
- `nba/store._drivers_json` writes the drivers whole (the column is
  unbounded); over `DRIVERS_MAX` 16,000 it sheds absences, then
  projection_by_version, then per_stat (named in `_shed`), and as a last
  resort keeps the scalars with `_truncated`. It always parses. `post_kind`
  now leads the document.
- Rows logged before this keep their cut tails (mostly the absences block):
  that part is gone.

**Checked.**
- `tests/test_nba_recap_singles.py` (10): cut documents read by the tag; the
  11/6 PrizePicks record rebuilds as ⭐ Slip + Slip 2 + six singles, Slips
  2/2; drivers always parse, shed only past the cap; log_board writes the tag
  first. Related suites (nba_priced, pick_slate, nfl_priced) 54/54.
- On the live record, print-only, the new code builds: 11/6 PrizePicks ⭐
  Slip Queta + SGA (cashed), Slip 2 Keldon Johnson + Jaylen Brown (cashed),
  Today's Picks the other six, Slips 2/2, Picks 7/10; 11/6 Underdog ⭐ Slip
  Okongwu + Brown (missed), Slip 2 LaMelo Ball + Coby White (cashed), Slips
  1/2; 11/7 Underdog ⭐ Slip Towns + Nembhard, Slip 2 Avdija + Jalen Johnson
  — the slips as posted. 11/5 posted one slip a book (one per game) and reads
  so.
- The posted 11/4-11/6 recaps stand as posted (no message is deleted).

**Deploy.** nba/store.py is in the projshare fingerprint, so backend and bot
both, one at a time.

**Deployed 2026-11-07**, one at a time through `scripts/deploy.sh`:
- backend `270e6a5a` 12:40 ET, live 12:43: NBA record, tennis record and
  /api/sports answer 200.
- bot `22d017aa` 12:43 ET, live 12:45: slash commands synced; "FANDUEL LINES
  … ON"; NBA boards 11:00, rescan 15:00, resolver and recaps armed with the
  durable posted mark; the catch-up skipped every recap already posted
  (nothing re-posted); no errors.
- Tonight's 11/7 NBA recaps are the first built this way.

## Entry 90 — Sign in with Apple in the iOS app (App Review guideline 4.8, 2026-11-07) — LOCAL, NOT DEPLOYED

*App Review rejected version 1.0 under Guideline 4.8 (Login Services): the
app uses a third-party login (Discord) but offers no equivalent login that
limits data collection to name and email, lets users keep their email
private, and does no ad tracking. Sign in with Apple meets all three; the
email-code sign-in cannot keep the address private.*

**The app** (both trees: the review line `E:\tmp\ios-release` /
`ios-1.0-review`, and this branch):
- Apple's own "Continue with Apple" button heads the sign-in screen, white on
  the dark ground, the same size as the others, shown where iOS supports it.
- It asks for the email scope only, never the name. A closed sheet is not an
  error.
- `expo-apple-authentication ~57.0.2`, `ios.usesAppleSignIn`. The build
  carries `com.apple.developer.applesignin` beside push (expo config
  introspection).

**The backend** — `POST /api/auth/apple`, `src/apple_signin.py`:
- Verifies Apple's RS256 identity token against appleid.apple.com/auth/keys:
  issuer, audience com.baselineev.app, expiry (2-minute skew), a subject, and
  the nonce when one is sent.
- Each token signs in once.
- Answers with the SAME email session the email code mints. Access, In-App
  Purchase linking (app_email), push, P/L and account deletion therefore need
  no new branch.
- The first address seen for an Apple user is kept (`siwa_sub`), so later
  sign-ins land on the same account.
- Hide My Email relay addresses work; /api/auth/me names them "Apple ID".
- Account deletion revokes Apple's tokens (guideline 5.1.1(v)) once a Sign in
  with Apple key is set (`APPLE_SIWA_KEY_ID`, `APPLE_SIWA_PRIVATE_KEY`).
  Sign-in exchanges the authorization code for a refresh token (`siwa_rt`);
  deletion revokes it. Every siwa_* entry for the address is forgotten either
  way (`database.cache_delete`, new).

**Signing.** `scripts/apple_credentials.py --siwa-profile` turns on the App ID's
Sign in with Apple capability (primary App ID). It issues a new App Store
profile for the SAME certificate credentials.json names (dist_5393CB85…), and
refuses a profile without the entitlement.

**Privacy page.** Sign in with Apple, what Apple shares, and Apple as a provider.

**Checked.**
- `tests/test_apple_signin.py` (21), against a stand-in Apple key:
  - refused tokens: wrong app, issuer, expiry, future iat, key, kid, alg,
    tampering; the nonce;
  - one use per token; the kept address; relay addresses;
  - the code exchange's ES256 client secret, which verifies;
  - revocation with and without a key;
  - the endpoint, and deletion revoking for email sessions only.
- Backend suite 213/213. Both app trees typecheck.

**Waiting on the operator.**
- The Apple capability + profile (ASC API).
- Backend and website deploys.
- EAS build 16 from the review line, and its upload.
- The Sign in with Apple key.
- The resubmission.

**Shipped 2026-11-07 (operator: "yes" to the capability, backend, website and build 16):**
- 13:2x: Sign in with Apple turned on for com.baselineev.app (ASC API,
  primary App ID). New App Store profile "Baseline App Store SIWA
  2026-11-07" for the same certificate, carrying
  com.apple.developer.applesignin; copied into both .secrets folders (the old
  profile kept as .bak).
- `APPLE_SIWA_KEY_ID` set on the backend with `--skip-deploys` (the Key ID is
  not secret). The private key is the operator's to set; Claude does not
  enter keys.
- backend `ac279a7f` 13:31 ET, live 13:34. POST /api/auth/apple answers 400
  to an empty body and 401 to a forged token; /api/auth/me and the summary
  are unchanged. The config endpoint (`8023a36`) goes out with the redeploy
  that loads the key.
- website `baseline-ayo6pf4ef`, aliased to baselineev.com, www and
  baselineev.vercel.app: the privacy page is updated on all three. The main
  bundle is unchanged (Vercel rebuilt index-CULHuBwu.js, byte for byte the
  11/04 build).
- iOS build 16, EAS `9fddd119`, from the review line `a426160`, signed with
  the new profile. Submitted to App Store Connect (submission `5ead22c6`),
  VALID 13:52, attached to version 1.0 (REJECTED -> awaiting the operator's
  Add for Review + Submit).
- The operator set `APPLE_SIWA_PRIVATE_KEY` (key 4V3RZ4W9ZS) with
  `--skip-deploys`. backend `38300de8` 14:01 ET, live 14:03:
  `/api/auth/apple/config` answers revocation_ready true, key_loads true
  (presence only, no value). Account deletion now revokes Apple's tokens.

## Entry 91 — iOS 1.1: the app on the website's UI; 1.0 live on the App Store (operator 2026-11-13)

**1.0 is live.** BaselineEV 1.0 (build 16, the review line `a426160`) went on
sale 2026-11-13 08:00Z: https://apps.apple.com/us/app/baselineev/id6819564801.

**Operator words.** "what comes next is getting all the app UI to match the
website as close as possible not breaking anything not breaking projections etc
and then ship that update out to the app store". Same day: FanDuel stays out
of the app for this review; TestFlight first; after testing build 17,
"everythings good".

**The change** (trunk `bb561ab`, app only; no backend, no website):
- The 10/27 website port (`94ae927`, `dfc45dd`) ships for the first time: the
  screener Board, the prop page, NBA status updates, the Project tab.
- Project: Serve & return between the verdict tiles and the bar chart, the
  players' tiles side by side (website `8dc8136`).
- Picks: a moved pick shows on its moved day (record `slate_date`, Entry 88).
- Board: the website's Top plays strip (five compact pills under the
  "Prop Lines" header).
- Off the app by ruling: P/L and the slip "+", slow mode, hit-rate lists,
  Tennis Matchups, FanDuel. No projection, confidence or ranking logic touched.

**Checked.** tsc clean. The web export on every tab with live data: no page
errors, no failed API calls. Side by side with baselineev.com at phone size.
The operator tested build 17 on TestFlight.

**Shipped.**
- Build 17 (1.1.0), EAS `1eba2dfa`, from branch `ios-1.1`. app.json, eas.json
  and package.json are identical to 1.0's.
- The first upload was refused for an expired Apple agreement; the operator
  accepted it and the re-upload went through.
- App Store Connect (API): version 1.1 with release type AFTER_APPROVAL, build
  17, What's New, new screenshots (`mobile/store/screenshots`). The App Review
  information carried over from 1.0.
- Submitted: review submission `65c72806`, WAITING_FOR_REVIEW. Details are in
  `mobile/docs/release-1.1.md`.

## Entry 92 — NBA: the three pre-registered reads; the gap to the line investigated, nothing passes; NFL v4 (rushing / receiving shares part-way) built and HELD behind the pin (operator 2026-11-14)

**Operator words.** "where are we at with pefecting nba and nfl based on
recently gathered player data", then, on the three next steps proposed (run the
NBA reads; NBA: close the gap to the line, starting with the OVERs; NFL:
rushing and passing yards, refit the probability on v3): "do steps 1-3".

**No model release.** Nothing shipped to either sport. Nothing deployed, no
env var changed. Under the standing rule (Entry 82: better hit rate AND
projection error, calibration not worse, on the same data) no candidate passed.

**Data.** Every priced NBA and NFL line, dumped read-only from the backend's
Postgres through its public proxy in a READ ONLY session (`nbapp:` 25,165 rows,
`nflpp:` 1,697, 2026-11-15 04:54 ET); this season's NBA game logs through 11/14
(one GET through the production client and proxy, into the scratchpad); ESPN
pre-game spreads and totals for the 174 NBA games of 10/22-11/14. Per model
version, never pooled. Write-ups: `analysis/nba_reads_1114/SUMMARY.md`,
`analysis/nfl_v3_rushpass/results.md`.

**Step 1 — the NBA reads.**
- Entry 69 (minutes, due 11/03). Live (11.03) minutes MAE 4.42, bias +0.40;
  with a listed-out teammate 4.63. The teammate minutes factor helps on every
  version (with − without −0.13 [−0.19, −0.08] on 11.03). Blowout neutral.
  The back-to-back minutes cut makes minutes worse (+0.05 / +0.22 / +0.15 on
  11.03 / 10.31 / 10.28; in the 2024-25 and 2025-26 replays players who play
  the second night play MORE minutes against the projection than on rest
  nights, and their per-minute rates do not fall). As pre-registered the read
  cannot be run: `minutes_prev` is only the previous TAG's minutes, on
  qualified rows, so the 10/27 terms cannot be separated from stored rows.
- Entry 77 (the league-wide teammate term, due 11/04): **keep.** On 11.03, lines
  it moved 2%+: MAE −0.078 [−0.114, −0.040] (points −0.117, rebounds −0.040,
  assists −0.033); star-out bias +0.65 without it, +0.15 with it. 10.28 points
  −0.140; 10.31 neutral.
- Entry 78 (position defence and H2H, due 11/14): position term **keep**
  (tiny, neutral: −0.015 [−0.035, +0.002]). H2H **stays at weight 0**: slope
  of the residual on log(shrunk H2H) −0.10 (SE 0.16), n 2,653 (bar n ≥ 500).
  Post-hoc, 5+ meetings: +1.76 (SE 0.53), n 150 — watch; re-read at n ≥ 500.
- The pairing double count (owed before pairings apply): no pairing has priced
  a line yet (the 5-without / 10-with sample needs ~15 games). It starts about
  now; the replay is still owed (coherent form: ratio / (1 − s + s × ratio), s
  the base's weighted share of games without him).

**Step 2 — the gap to the line, NBA.** The book's line beats our projection on
every prop (live MAE 4.59 vs 4.70); the outcome follows only 25% of our gap to
the line (points 0.14, rebounds 0.42, assists 0.44, fantasy 0.02). OVER leans
48.3% vs UNDER 53.8% on every line, but 53.5% vs 54.5% among lines that cleared
the board; the fair line is the median (50.3% of results below it). Tested on
three seasons of walk-forward replays and on the graded book lines: the base
constants (no b2b cut, minutes 0.80 / half-life 3, rates half-life 10), each
alone, an asymmetric trend, fitted weights for pace / defence / market / home,
the home split dropped, defence at half strength, the teammate term ×1.3.
History favours the base constants slightly in all three seasons; on the book
lines every candidate is within noise and none beats live on both live-model
blocks (11.03 and 10.31). Table in SUMMARY.md. Not changed.

**Step 3 — NFL, `2026.11.15-nfl-v4`, HELD (tagged, priceable on request, NOT
live).** v3's team-share normalisation hands ALL of a vacated share to the men
already in the rotation (Singletary 4.5 trailing carries → 17.2 projected);
only ~0.60 of a carry boost and ~0.51 of a target boost materialise on
2023-26. v4: a man keeps 0.55 of his carry factor and 0.50 of his target
factor (least squares on 2023-24, held on 2023-25), and the residual table
refitted on v4's own walk-forward errors (`_ratios4`); CAL kept (a CAL refit
failed everywhere and doubled OVER leans that book lines do not support).
Passing yards: no projection defect found. Verdict (pooled across props per
data set): proxy-2026, book-priced, book-early, book-all PASS; proxy-2025 FAILS
on hit by 3 of 5,601 (0.6381 → 0.6376) with MAE, Brier and log loss better.
Rushing on book lines: hit 0.474 → 0.512, MAE 24.76 → 24.71, but Brier
0.2719 → 0.2771. Shipping it is the operator's call (`NFL_LIVE_VERSION=
2026.11.15-nfl-v4`, then both services). The shadow market anchor
(`conf_market`) would cut book-all Brier to ~0.249 on either build — also his
call.

**Code (gated, live behaviour unchanged).** `backend/nfl/versions.py` (tag
`v4_share`, `_LIVE_DEFAULT` still v3; `ladder()` stops at the live build),
`model2.py` (`NORM_PARTIAL`, `project_team(partial=)`, `project(v4=)`),
`props.py`, `dist2.py` (`p_over(v4=)`), new `_ratios4.py`,
`tests/test_nfl_v4.py`. Pricing as v3 reproduces the v3 replay of 2026 (2,954
rows) exactly. Backend suite 222/222. The nfl package source changed, so the
next deploy is BOTH services (projshare fingerprint).

## Entry 93 — NFL v4 LIVE; NBA `2026.11.15-role-flux`: a player whose role is in flux tonight is scored as rotation risk (operator 2026-11-15)

**Operator words.** On Entry 92's two calls: "carry out step 1 not step 2" —
ship NFL v4 over the proxy-2025 tie; do NOT publish the market-anchored NFL
confidence. Then: "figure out the information we lack compared to books, nba
posting is currently hidden from discord members i did that myself manually, i
want this fixed before games today"; "injuries cant be the only gap between us
and the market"; "the nba change should go out before the board posts".

**NFL.** `nfl/versions._LIVE_DEFAULT` = `2026.11.15-nfl-v4` (Entry 92's build:
shares normalised part-way, its own residual table, v3's CAL). Rollback:
`scripts/rollback.sh nfl-v4` (NFL_LIVE_VERSION=2026.11.03-nfl-v3). `conf_market`
stays in shadow.

**What the market knows that we do not** (`analysis/nba_reads_1114/gap_info.md`,
live-model lines 10/31-11/14, read-only dumps):
- THE ROTATION. A player who started while usually coming off the bench played
  +6.3 minutes against the projection (stat +2.88; UNDER leans 42%); a usual
  starter sent to the bench -4.0 (OVER leans 39%, UNDER 71%). The book's line sat
  +1.13 / -0.82 off our number on those lines: it knew.
- LATE NEWS. The first lean (what an early post takes) hit 56.9% when the line
  later moved toward it and 45.1% when it moved against; the move predicts the
  result beyond our LAST projection (slope +0.48, SE 0.08). At the moment of
  pricing the move so far does NOT predict (the line already carries it).
- UNLISTED ABSENCES. A regular teammate missing tonight but not out on our
  report (stored teammate term) on 16% of lines; minutes +1.9. (The stored list
  is truncated at six names, so this over-counts.)
- These inputs explain ~17% of the book's edge (the outcome follows 78% of the
  book's disagreement with us, 65% with them beside it). The rest is better
  minutes and usage information than a box score gives.

**The change, NBA (calibration, not a guard — operator 10/28).** ROLE FLUX from
what production knows before the game: a bench player (under 30% starts, 3+
games, rotation snapshot) with a usual starter (70%+) OUT tonight (injury report
or teammate term), or a fill-in starter (the snapshot's role "starter" — 2 of
his last 3 — under 70% of the season) with a usual starter BACK. Such a player's
minutes score as volatile in the framework confidence (minutes stability
-14, the existing rotation-risk score). Projection, P(side), the calibrated %
and the edge do not move; the bar and the order read the framework number.
`nba/props.role_flux`, `confidence.py` (usage["role_flux"]), the priced line
records `role_flux`. Switch `NBA_ROLE_FLUX` (default on); rollback
`scripts/rollback.sh nba-role-flux`. A new version uses 11.03's fitted
calibration slope until it has 150 graded lines, so the shown % is unchanged.

**Backtest** (board re-applied to the stored lines: the bar, one prop per
player, the order; `roleflux_backtest.py`): 10.31 qualified 51.1 → 52.5%, top-10
list 60.3 → 66.7%, slip pool (top four) 56.5 → 60.9%; 11.03 qualified 54.6 →
55.0%, top-10 56.1 → 56.6%, top four 56.8 → 58.0%. Top-10 rows it removed went
18-27 (40%). Projection error unchanged by construction; calibration of the
shown % unchanged.

**Checked.** `tests/test_nba_role_flux.py` (10): promotion from the teammate
term and from the report alone, demotion, a usual starter and a bench mate are
not flux, thin samples, no snapshot, junk input never raises; the confidence
component moves and nothing else in the breakdown; the version tag; NFL's
default. `test_nba_priced` (the new field), `test_nfl_priced` / `test_nfl_v4`
(v4 live). Backend suite 232/232. Offline smoke: a bench player with a usual
starter out prices with framework confidence 75 → 53 and the role label; no
snapshot, unchanged.

**Deploy** both services (nba and nfl packages changed: projshare
fingerprint), backend then bot, before the 11:00 NBA board.

## Entry 94 — NBA posts in WAVES before each group of tip-offs; ONE ⭐ per book per day (operator 2026-11-15)

**Operator words.** On Entry 93's finding (the injury news lands in the last
hour before tip, after our last pricing): "if wave posting covers the most edges
for injury timing lets try that but only one potd should be posted for the
entire day". Start: "Today, fresh" — this morning's 11:00 board (posted into the
NBA channels the operator had hidden) is excluded from the record (ids 661-680,
`scripts/exclude_picks.py nba ...`; the messages stay where they are; `--undo`
restores them) and today's waves post the full shape.

**The shape** (`discord-bot/nba_waves.py`, pure; `bot.nba_wave_boards`, every 5
minutes):
- Waves: the slate's games sorted by tip-off; a wave is the first remaining game
  and every game within NBA_WAVE_SPAN_MIN (60) of it; fixed once per slate from
  the full day's schedule. Each wave posts NBA_WAVE_LEAD_MIN (40) minutes before
  its first tip, from a fresh scan (fresh injury report, fresh lines), and only
  its games' plays — players not already shown today — up to NBA_MAX_PLAYS,
  under the header "🏀 NBA · <book> · <tip window>" (never the No-POTD line).
- ONE ⭐ per book per day: the wave with the most games (ties: the earlier) may
  post it; when it has no ⭐-grade play a later wave may; an earlier wave never
  does. Counted from the record (is_star), so a restart cannot post a second.
- Slips: at most MAX_SLIPS_A_DAY (2) per book per day across the waves, each from
  its wave's top four, one per game; counted from the record's slip legs.
- Logged like the board (slip legs, then the list's other plays as singles); the
  website table gets every scan. From NBA_WAVES_FROM (2026-11-15) the 11:00 board
  and the 3 PM rescan stand down (the rescan's availability DM goes with it:
  each wave already prices from the report of that moment).
- Switches: NBA_WAVES (default on), NBA_WAVES_FROM, NBA_WAVE_LEAD_MIN,
  NBA_WAVE_SPAN_MIN. NBA_WAVES=0 restores the 11:00 board and the rescan.

**Dry run** (`scripts/dryrun_all.py --print --sports nbawaves`, today's real
slate, nothing posted or logged): 4 waves — 1 PM (1 game, posts 12:20), 4-5 PM
(3, 15:20, the ⭐ wave), 6-7 PM (3, 17:20), 8-9 PM (2, 19:20); ⭐ Sion James
(rebounds OVER 3.5) on both books in wave 2 only; slips 1 + 1 (the day's cap);
wave 1 (one game) no slip.

**Checked.** `tests/test_nba_waves.py` (7): Sunday's real schedule groups 1 / 3 /
3 / 2 with the ⭐ wave second; a weekday 5 / 2; junk and exhibitions left out;
the posting window and no repeat; one ⭐ (before / at / after the ⭐ wave, never a
second); the slip cap from the record or this process. Backend suite 239/239.
The bot imports and compiles locally.

**Deploy.** The bot only (no backend/nba or backend/nfl change: the projshare
fingerprint is unchanged).

## Entry 95 — NBA waves post as SLIPS, at most two a wave (operator 2026-11-15)

**Operator words.** After wave 2 posted: "i want waves going forward to be
posted in slips, with a max of 2 slips per wave". Then, on the dry run: "dry runs
need to post to this channel 1564444694778478722".

**The shape** (NBA_WAVE_SLIPS, default on; `nba_waves.wave_slips`):
- Each wave posts its slips and nothing else — no list — up to NBA_WAVE_MAX_SLIPS
  (2), from its own top four legs, one per game (Entry 68's four strongest). A
  2-3 game wave makes one slip, four games or more make two, a one-game wave
  posts nothing (logged: "no slip (a slip needs plays from two of the wave's
  games)").
- The day's slip cap (MAX_SLIPS_A_DAY) no longer applies to waves; every other
  sport keeps it.
- One ⭐ per book per day stands (Entry 94): it leads its wave's first slip, or
  posts alone as its card when no other game of the wave has a play (Entry 79's
  ⭐-alone rule; logged as a single with the ⭐ flag).
- NBA_WAVE_SLIPS=0 brings back Entry 94's list per wave with the day's cap.

**Restart guard** (`nba_waves.already_posted`). With two slips a wave and no day
cap, a restart inside a wave's window could post the wave twice. A wave whose
games already hold this book's plays in the record (each team plays once a day)
is not posted again.

**Recap label** (`backend/slipview.groups`). A slip led by the ⭐ reads "⭐ Slip"
wherever it falls in the day. Waves can put another wave's slips before it;
before waves the ⭐ only ever led the day's first slip, so nothing else changes.

**Dry run** (`scripts/dryrun_all.py --clean --record --sports nbawaves`, posted
to the test channel 1564444694778478722; `--record`, new, reads today's record
read-only so the mock shows the remaining live waves). Waves 3 (6-7 PM, 3 games)
and 4 (8-9 PM, 2 games): one slip per book each, no list, no ⭐ (posted in wave
2). PrizePicks: Mitchell Robinson PRA OVER 10.5 + Alperen Sengun PRA OVER 36.5;
Ryan Rollins assists UNDER 4.5 + Ajay Mitchell assists UNDER 3.5. Underdog:
Mitchell Robinson PRA OVER 10.5 + Alperen Sengun Fantasy OVER 44.75; the same
Rollins + Mitchell pair.

**Checked.** `tests/test_nba_waves.py` 13 (new: pairs capped at two; 3, 2, 1
and no legs; the cap setting; a wave's teams from the scan; the record on its
games / another wave's / empty / no scan; "⭐ Slip" after another wave's slip).
Backend suite 245/245.

**Deploy.** The bot only (17:06 ET, deployment 4d604c23), before wave 3's
17:20 window. No backend/nba or backend/nfl change: the projshare fingerprint is
unchanged. slipview.py also sits in the backend service; it reaches the website
with the next backend deploy.

## Entry 96 — the NBA schedule walk starts on the EASTERN date (defect, 2026-11-15)

**What happened.** Wave 4 (8 PM ATL @ MIL, 9 PM OKC @ SAC) opened at 19:24 ET
and posted nothing on either book: "no slip (a slip needs plays from two of the
wave's games)". The scan beneath it read "slate 2026-11-15 (+0d) -> 0 of 29
upcoming game(s) … no games on 2026-11-15 — nothing to price. The next tip-off
is 2026-11-16." The 17:02 dry run (Entry 95) had found a slip in the same two
games (Ryan Rollins assists UNDER 4.5 + Ajay Mitchell assists UNDER 3.5).

**Cause.** `nba.client.upcoming()` walked ESPN's scoreboard one day at a time
from `date.today()`. Railway runs on UTC, so from 7 PM ET (8 PM in summer)
`date.today()` is already tomorrow: the walk skipped tonight's scoreboard, which
ESPN files by ET date, and every game tipping from 8 PM ET on was missing from
the slate. Wave planning was unaffected (it asks for the slate's own date), so
the wave opened, then its scan found no games.

**Not new, newly visible.** Every NBA scan after 7 PM ET has had it: the
45-minute website refresh priced nothing in the evening and the website kept its
last rows. The availability tracker (`nba_tracker_loop`) reads the same
`upcoming()`, so it watched no game from 7 PM ET either: the posted plays of the
8 PM and later games got no lineup or injury checks before tip. Before waves no NBA post ran after 7 PM ET, so nothing posted ever
needed a late game. With waves, every group tipping from 8 PM ET (the West
Coast games) would have posted nothing, every night.

**Fix.** The walk starts on today's ET date (`et_date(now)`, the helper from
the 10/16 back-to-back fix). Nothing else changes: the same days are fetched,
the same pre-game filter applies.

**Checked.** `tests/test_nba_upcoming_et.py` 4, on a UTC server clock: 00:24
UTC 11/16 reads 11/15 then 11/16; the afternoon is unchanged; the summer offset;
tonight's 8 and 9 PM games reach the slate and a game in progress does not.
Three of the four fail on the old code. Backend suite 249/249.

**Deploy.** Bot 19:45 ET (deployment 6ced7a93), inside wave 4's window (it
closes at the 8 PM tip; a restart clears the in-process "done" mark and
`already_posted` finds nothing of wave 4 in the record). backend/nba/client.py
moves the projshare fingerprint, so the backend followed at 20:01 (deployment
2528f083), after wave 4 had posted, with no Elo job running.

**Wave 4, retried at 19:47.** The scan read "2 of 27 upcoming game(s)" and
each book posted one slip, no list, no ⭐ (record ids 713-716, all slip legs).
PrizePicks: Onyeka Okongwu Fantasy OVER 31 + Ajay Mitchell assists UNDER 3.5.
Underdog: Ajay Mitchell assists UNDER 3.5 + Onyeka Okongwu threes OVER 1.5.

**Same walk, not fixed here.** `nfl.client._upcoming_week` starts from
`date.today()` too, so the evening NFL board loses that night's game from 7 PM
ET (Sunday and Monday night). Raised with the operator; fixed in Entry 97.

## Entry 97 — the NFL schedule walk starts on the EASTERN date (operator 2026-11-15)

**Operator words.** "yes", to: NFL has the same date bug; from 7 PM ET the
evening NFL board drops that night's game; the fix is the same one line and
redeploys both services.

**What happened on 11/15.** At 18:50 ET the NFL website board carried Sunday
night's game (PrizePicks 12 rows, Underdog 11, dated 11/15). At 19:20 ET the
11/15 rows were gone and the board showed 11/16 and 11/22 instead ("14 of 15
upcoming game(s)" became "13 of 14"): the 8:20 PM game left the board an hour
before kickoff. Monday and Thursday night games lose 7 PM to kickoff the same
way.

**Cause and fix.** `nfl.client._upcoming_week` walked ESPN's scoreboard from
`date.today()`, the UTC date on Railway (Entry 96's defect). New
`_et_today()` (America/New_York, EST fallback like `nba.client.et_date`) starts
the walk, and the nflverse games.csv fallback's window with it.

**Not changed** (raised, not ruled on):
- `current_season` / `current_week` also read `date.today()`. The week turns
  over at 7 PM ET Wednesday instead of midnight. No game or post falls in those
  five hours.
- The games.csv fallback writes kickoff as the ET clock time with no zone, and
  `_not_kicked_off` reads it as UTC, so a memoised fallback drops a game about
  five hours early. Dormant: ESPN answered all day (no "ESPN unavailable" since
  the 19:45 start).

**Checked.** `tests/test_nfl_upcoming_et.py` 5, on a UTC server clock: Sunday
19:20 ET reads 11/15 then 11/16; the afternoon is unchanged; the summer offset;
Sunday night's game stays and a finished one does not; the fallback window
starts 11/15. Four of the five fail on the old code. Backend suite 254/254.

**Deploy.** Bot 20:18 ET (deployment d704b711), then the backend 20:21
(2f14493b) for the projshare fingerprint. No Elo job was running. The restart
posted nothing: every 11/15 wave was past its tip, the tennis card was already
up, and the recaps skipped or held. Sunday night's game had kicked off at 20:20,
so the first evening to show the fix is Monday's 8:15 PM game, from 7 PM ET.

## Entry 98 — tennis slip legs come from the POSTED LIST (operator 2026-11-16)

**Operator words.** "carlos u 8.5 aces was the #1 play on the board / the slip
posted alcaraz U fantasy, while the aces line hit, the fantasy was nowhere on
the board and that slip shouldnt exist at all, if anything his aces shouldve
been in the slip"

**What happened.** The 11/16 card, posted 11/15 15:00 ET, no ⭐. The list:
Alcaraz UNDER 8.5 Aces (71%), Herrero Linana OVER 11.5 Games Won (61%), Labrana
UNDER 11.5 Games Won (60%), Basilashvili OVER 23 Fantasy Score (60%). The
slips: Herrero Linana + Labrana, then Basilashvili + Alcaraz UNDER 24.5 Fantasy
Score — a play the list never showed.

**Cause.** Since the list-first board (Entry 82, 11/03) the list is a second
pass with every prop, while the ⭐ and the legs came from the slips' pass, which
drops Aces and Double Faults before the per-player and per-match dedupes (Entry
80). With Alcaraz's Aces gone from that pass, his next play took his match and
became the fourth leg. The record from 11/03 to 11/16 has it once: of every
match carrying a logged slip leg or list play, only Alcaraz's carries two.

**Fix.** The legs are the posted list's own plays: the ⭐, then the list in
order, one per match, Aces and Double Faults skipped, four in all; nothing off
the list takes a skipped play's place. `bot.tennis_board_list` and
`bot.tennis_slip_legs` build it for `_tennis_potd_slip`, `scripts/dryrun_all.py`
and `scripts/tennis_board_now.py` alike. On 11/16 that is one slip, Herrero
Linana + Labrana; Alcaraz's Aces and Basilashvili post on the list only.

**Not changed** (raised, not ruled on):
- Aces and Double Faults stay off slips (Entry 80). "if anything his aces
  shouldve been in the slip" is put to the operator. `TENNIS_SLIP_EXCLUDE_PROPS=-`
  would allow them: 11/16 would then have been Alcaraz Aces + Herrero Linana,
  and Labrana + Basilashvili.
- The ⭐ still comes from the slips' pass, so it is never an Ace or Double
  Fault, and it heads the list.
- The hourly poll's gate still counts the slips' pass ("4 plays from different
  matches"). A board can clear the gate with fewer than four slip-eligible list
  plays and post one slip; 11/16 would have.
- The posted 11/16 slips stay in the record as posted.

**Checked.** `tests/test_tennis_slip_legs.py` 6:
- the 11/16 shape gives one slip and no leg off the list;
- a skipped Ace or Double Fault is filled by the next list play;
- the ⭐ leads and its match gives no second leg;
- the list's cut bounds the legs;
- with the exclusion cleared, the legs are the list's top four.

The old code on the 11/16 inputs reproduces the posted slips exactly. Backend
suite 260/260. Dry run to the test channel at 10:03 ET (`dryrun_all.py --sports
tennis --clean`): the morning board had one list play (Medvedev Aces, list only)
and no slip. That runs clean on the live board but doesn't tell old from new.

**Deploy.** Bot only, 10:09 ET (deployment ce7ba4e6, SUCCESS 10:11). No
backend nba/nfl file changed, so the projshare fingerprint holds. The restart
posted nothing (the tennis poll opens at 15:00; no NBA wave was due). The 11/17
card at 15:00 today is the first board on the new legs.

## Entry 99 — Aces and Double Faults back on tennis slips; Double Faults never the ⭐ (operator 2026-11-16)

**Operator words.** Entry 98's question was: keep Aces and Double Faults off
slips, or allow them now that the legs come from the board? Allowing them also
lets an Aces play hold the ⭐ again at 80+. Answer: "yes this switch is fine".
Then he was told that under the 9/13 ruling ("any prop may hold the ⭐") a
Double Faults play at 80+ could hold the ⭐ too: "double faults should never
hold a potd".

**What changes.**
- `TENNIS_SLIP_EXCLUDE_PROPS` code default changes from "Aces,Double Faults" to
  "-" (nothing excluded; Railway leaves it unset). The tennis board is one pass
  again, every prop. The list and the slips both come from it, and the legs are
  the list's top four, one per match (Entry 98's helpers). The caps are
  unchanged: 2 per prop (Break Points Won exempt), one Double Faults per list.
- `pick_of_day.POD_STAR_EXCLUDE_PROPS` = {"Double Faults"} (it was emptied on
  9/13). A Double Faults play can't hold the ⭐ on either book, but it still
  posts on the list and as a slip leg. On a board with no ⭐, the 7/23 headline
  guard keeps it off the top of the list. Aces may hold the ⭐ at 80+.
- On the 11/16 board this gives Alcaraz Aces + Herrero Linana, then Labrana +
  Basilashvili.

**Rollback.** Set `TENNIS_SLIP_EXCLUDE_PROPS="Aces,Double Faults"` with
`--skip-deploys`, then run `deploy.sh`. That restores Entry 80's exclusion, with
Entry 98's legs still taken from the list.

**Checked.** `tests/test_tennis_slip_legs.py` now has 11 tests. New:
- the code default excludes nothing;
- Aces and Double Faults are legs by default;
- Double Faults is never ⭐-eligible, even at 95; Aces is eligible at 80 but
  not at 79;
- a Double Faults play at the top passes the ⭐ to the next eligible play;
- Double Faults alone gives no ⭐, doesn't lead the list, and is still a leg.

Backend suite 265/265. Dry run to the test channel at 11:00 ET (`dryrun_all.py
--sports tennis --clean`): one pass, with no list pass and no prop dropped. The
Medvedev Aces line is now in the scan (1 qualified play, against 0 on the 10:03
run). No ⭐ (63), a list of 1, no slip.

**Deploy.** Bot only, 13:12 ET (deployment 1b7c3a1b, up at 13:13). Outside the
tests, no backend file changed. Its log shows no errors, and the restart posted
nothing. The 11/17 card (today's 15:00 poll) is the first board with Aces and
Double Faults on slips.

## Entry 100 — the app's free preview: an account first, one per account and per iPhone, no Picks (operator 2026-11-17)

**Operator words.** "the free preview on the app app doesnt seem to have a
limit per device, we should implement an account needing to be made for the
preview and limit it per account and device. also, if the device/account is
accessed without a subscription, the picks tab should not be visible"

**What it was.** The app's 60-second look (operator 10/27) ran on an anonymous
clock keyed by the install id the app keeps in the keychain (`x-app-device`).
`PREVIEW_RESET_HOURS=24` on Railway reopened it a day after it started, so
every phone got a fresh minute every day, with no account. The pass it carried
opened every member route, including the posted picks.

**What changes (backend, `src/app_preview.py`).** For a request that carries
`x-app-device`:
- **No account, no preview.** `/api/preview/status` answers 401
  `sign_in_required` without a Bearer session.
- **One preview per account and one per device.** The account's clock and
  the phone's clock are claimed together (`database.preview_claim`) and share
  one window, from the earliest start.
  - A second account on a phone that has had its preview is refused
    (`device_used`). So is an account that has had its preview, on another
    phone (`account_used`).
  - A refusal starts no clock.
  - It's once ever by default. `APP_PREVIEW_RESET_HOURS` (default 0) reopens
    both clocks that many hours after they started, if once ever is too
    strict.
  - It fails closed: with no database, nothing is granted.
- **No picks.** The pass is bound to the account (`gate.preview_pass_app`,
  `exp.tag.sig`) and honoured only beside that account's own session.
  - On the posted-picks routes (`/api/results/record`,
    `/api/nfl/results/record`, `/api/nba/results/record`, `/api/nba/updates`)
    the gate answers with that route's empty shape plus `members_only: true`.
    It's a 200, so 1.1's Picks tab draws its empty state rather than an error.
  - Everything else (boards, projections, research) opens as before.
- **App Review's accounts are never counted** (`APP_REVIEWER_EMAILS`,
  `APP_REVIEWER_DISCORD_IDS`, `APP_REVIEWER_PURCHASE_EMAIL`). Every reviewer,
  on every review device, gets the same 60 seconds a new account gets.
- **Clock keys** are salted hashes: `app2a:` for the account, `app2d:` for
  the device. These are new keys, so every account and phone starts fresh
  under the new rules.
- **Account deletion** removes the account's clock. The device's clock stays
  (it carries no identity), so that phone's preview stays spent.
- **`POST /api/preview/reset`** (BILLING_SYNC_TOKEN) also takes `email`,
  `discord_id` and/or `device` to clear those app clocks, for support and
  testing.

**Not changed.**
- The website's free look: anonymous, keyed by address, `PREVIEW_RESET_HOURS`
  24, and its pass still opens the picks. Asked; no ruling.
- The 60-second window (`PREVIEW_WINDOW_SECONDS`).
- Members.

**The app (1.2.0, `mobile/`).**
- **Before sign-in.** The preview button sends a signed-out visitor to
  sign-in first. The preview then starts by itself once the account is there,
  the way a plan tapped before sign-in opens Apple's sheet.
- **Messages:**
  - "This account has already had its free preview."
  - "This iPhone has already had its free preview."
  - "Sign in or create a free account to start your preview."
- **The Picks tab** is not in the bar unless the membership is active.
  `picks.tsx` sends anyone else (a notification, a link) to the Board.
- **The NBA "🔔 Updates" chip**, which is written about posted plays, is not
  offered in the preview.

**Live 1.1, once the backend is deployed and until 1.2 is out:**
- A signed-out tap on the preview gets 1.1's "not available right now" line.
- Signed in, the limits apply.
- The Picks tab still shows, but it's empty, and so is the NBA Updates feed.
  The NFL/NBA board shows no ⭐.

**Rollback.** Set `APP_PREVIEW_ACCOUNT=0` with `--skip-deploys`, then run
`deploy.sh backend`. That puts the app back on the anonymous per-install
clock with a full pass.

**Checked.** `tests/test_app_preview.py`, 30 tests:
- **The rule:** shared window, which clock closed it, once ever, the reset
  knob.
- **The store, on SQLite:** per account and per phone, a refusal starts no
  clock, forget, deletion takes the account clock only, fails closed.
- **The passes:** bound to the account; expired, early or altered passes
  refused; the website's pass unchanged.
- **The middleware:** the four picks routes give the members-only shape;
  everything else opens; website passes and members still get the picks.
- **The endpoint:** 401 without a session, a bound pass with one, reviewers
  never counted, and the website and the off switch stay on the old clock.

Backend suite 295/295. App `tsc --noEmit` clean.

**Deploy.** Backend only, 17:54 ET (deployment b26cced1, SUCCESS). Since the
last backend deploy, nothing else in `backend/` had changed apart from a test
file. No Elo job was running (next daily run 05:30 ET).

**Live check** (scratchpad `preview_live_check.py`, run under `railway run`
on the backend, as a throwaway example.com identity and a random install id),
all pass:
- No session: 401 `sign_in_required`.
- Signed in: granted, 60 s, 3-part pass, `picks: false`.
- With the pass:
  - the four picks routes give 200 `members_only` with 0 rows;
  - `/api/slate/today` opens;
  - with another account's session it's refused (403).
- Not a member and no pass: refused (403).
- After 65 s:
  - the same account on the same phone: `account_used`;
  - a new account on that phone: `device_used`.
- Cleanup through `/api/preview/reset` cleared both test clocks.

The website's free look on the live backend still gives a 2-part pass that
opens the full record (1,102 picks). This machine's address clock was reset
afterwards.

**App.** 1.2.0, build 18 (EAS 383b7ed5, branch `ios-1.2` = `1c38c5e`,
worktree `E:\tmp\ios-1.2`). Finished at 20:10 ET and uploaded to App Store
Connect at ~20:12 (EAS submission 38a440e6) for TestFlight. App Store review
waits for the operator's word. Notes and the What's New draft are in
`mobile/docs/release-1.2.md`.

**Submitted for App Review.** Operator 2026-11-17, after testing build 18:
"everything on the app is good and can be submitted". Through the API
(scratchpad `launch/asc_release_12.py`):
- version 1.2 created (release AFTER_APPROVAL, like 1.0 and 1.1), with build
  18 attached and What's New set;
- the description, keywords, support URL, 6 + 6 screenshots and the App
  Review information carried over from 1.1;
- one line added to the review notes (3,672 → 3,861 characters): the preview
  starts after sign-in, the demo accounts can always open it, and Picks
  appears only with an active membership.

Review submission `b26f2f80-4b30-41a7-b709-99b7732fb24a`, WAITING_FOR_REVIEW.
It goes live by itself on approval. The weekly subscription's own submission
(11eb26b3) is separate.

## Entry 101 — the website's free look follows the app's rules (operator 2026-11-17)

**Operator words.** Asked whether the website's free look should follow the
app's rules (Entry 100): "website should follow same format as well yes".

**What it was.** Anonymous, keyed by the request's address, reopened 24 hours
after it started (`PREVIEW_RESET_HOURS=24`). It started by itself on every
load for a signed-in visitor without a membership. The pass opened every
member route, Picks included.

**What changes.**
- **Backend.** A website request (no `x-app-device`) goes through the same
  account path as the app (`main._app_preview_status`, `src/app_preview.py`):
  - an account first (401 `sign_in_required`);
  - the account's clock and the browser's clock claimed together, once ever;
  - an account-bound pass that gets the members-only empty shape on the
    posted-picks routes.
  - The browser's id is a random UUID the site keeps in localStorage, sent as
    `x-web-device`.
  - No device id, no preview (400 `device_required`). That is a website
    bundle from before this; a reload fetches the new one.
  - The account clock is one account across the website and the iPhone.
  - `WEB_PREVIEW_ACCOUNT=0` restores the old anonymous per-address look for
    the website alone. `APP_PREVIEW_ACCOUNT` still covers only the app.
- **Website:**
  - "See today's board" from a signed-out visitor opens a sign-in step:
    Discord, or a link to any email address (open sign-up). The look starts by
    itself when they're back signed in (localStorage intent, 10 minutes).
  - A signed-in visitor without a membership no longer gets the look on
    arrival. The paywall has the button instead, with the used, ended and
    reload messages.
  - Picks is not in the bottom bar or the sidebar for non-members, and Picks
    falls back to Props.
  - The NBA "🔔 Updates" chip is not offered in the look.
  - The landing page says the look takes a free account, once per account and
    device.

**Not changed.**
- The 60-second window.
- Members.
- The trial flow.
- The website still has no Sign in with Apple; that is app-only.

**Checked.**
- `tests/test_app_preview.py` now has 32 tests. New: the website on the same
  rules (one account across the website and the iPhone, the browser as a
  device), no device id means 401 or 400 with no clock, and each switch brings
  back its own old clock.
- Backend suite 297/297. `vite build` clean.

**Deploy.**
- **Website first,** so the old site's preview kept working until the new
  site was up: Vercel `baseline-du56a786q`, aliased to baselineev.com,
  www.baselineev.com and baselineev.vercel.app, all three serving
  `index-C4qDFYeM.js`. The new markers are live in the main bundle and in
  `constants-C7I4tN5o.js` (the browser id). Nothing else in `frontend/` had
  changed since the 11/07 deploy.
- **Then the backend,** 01:50 ET (deployment 79bb981b, SUCCESS 01:53). No Elo
  job was running, and the last NBA wave had posted at 21:55.

**Live check** (scratchpad `preview_web_live_check.py`, throwaway example.com
identities), all pass:
- the website signed out: 401;
- signed in with no browser id: 400 `device_required`;
- signed in with a browser id: granted, 3-part pass, `picks: false`;
- the pass on `/api/results/record`: members-only and empty;
- the pass on `/api/slate/today`: opens;
- after 65 s, the same account on an iPhone: `account_used`;
- after 65 s, a new account in the same browser: `device_used`;
- cleanup cleared both test clocks.

The iPhone check (`preview_live_check.py`) passes again on this deploy.

## Entry 102 — iOS 1.3: the projection on one screen, a new colourway (operator 2026-11-21)

**Operator words.** "i would like a new build for the app, projection pages,
etc still look very plain and clumped together, if someone wanted to take a
screenshot of the full projection it would take about 2-3 screenshots /
colorway could also be much more interesting and eyecatching"

**What changes (app only, `mobile/`, 1.3.0).**
- **The projection card** (`components/ProjectionCard.tsx`) heads every prop
  page and projection and fits on one phone screen. It holds:
  - our number against the line, the edge and a confidence ring;
  - the hit rates per window and the last ten as bars against the line;
  - tennis: each player's key serve & return numbers;
  - framing facts;
  - the BASELINE mark.

  It replaces the six-tile header.
- **The Project form folds** into one bar once an answer is shown.
- **New colourway**, the app's own (`theme.ts`; the website keeps its
  palette):
  - blue-black ground with an aurora glow;
  - OVER green → cyan and UNDER rose → orange gradients;
  - violet for the market and ratings;
  - Board rows carry a lean stripe and ring.

  Still dark, still the brand green (memory: the app stays dark).
- **Tighter detail sections** (serve & return lists, one-line tags, smaller
  duel rows, schedule "Show all"). The legend fix ("Your line line").
- **Not touched:** any projection, confidence, qualification or ranking
  logic; the backend; the bot; the website.

**Checked.** `tsc --noEmit` clean. Design checked on the web export with live
data (scratchpad `launch/capture_13.js`). The full tennis projection, under
the folded bar, fits one 6.9" screen.

**Build.** 1.3.0 build 19, EAS 203b6e4b, branch `ios-1.3` = `479fe5f`, for
TestFlight. App Store review waits for his word. Notes and the What's New
draft are in `mobile/docs/release-1.3.md`.

**1.2 is live** (App Store 1.2 READY_FOR_SALE, build 18): the account-first
preview (Entries 100/101) is in the store app.

**TestFlight.** Build 19 finished at 09:57 ET and was uploaded to App Store
Connect (EAS submission 015f38b4). It goes to the internal group "Baseline"
once Apple's processing finishes.

**Submitted for App Review.** Operator 2026-11-22, after testing build 19:
"app can be submitted".
- Version 1.3 created through the API (scratchpad `launch/asc_release_13.py`,
  release AFTER_APPROVAL), with build 19 attached and What's New set.
- The review notes are unchanged: the preview and Picks line from 1.2 still
  holds.
- New store screenshots in the 1.3 look:
  - raw captures of the 1.3 web export (scratchpad
    `launch/capture_store13.js`);
  - `store_frames.mjs` now draws the blue-black ground with
    green/cyan/violet light and green → cyan headlines;
  - the projection frame reads "Whole read / one screen".
  - 6 + 6 uploaded with `asc_screenshots.py --replace`.
- Review submission `c1b458c2-134e-493e-b06e-bfd05ab1e613`,
  WAITING_FOR_REVIEW. It goes live by itself on approval.

## Entry 103 — the website takes the app's 1.3 look (operator 2026-11-22)

**Operator words.** After testing iOS 1.3: "app can be submitted the website
still looks the same".

**What changes (website only, `frontend/`).**
- **The projection card** (`mobile/ProjectionCard.jsx`) is the app's card on
  the website. It shows:
  - who and when, and the lean badge;
  - our number against the line, the edge, and a confidence ring in the
    lean's gradient (with P(over));
  - the hit rates and the last ten as bars against the line;
  - tennis key serve & return numbers and the facts;
  - "Full projection →" and the BASELINE mark.

  It heads the NBA/NFL prop page, the tennis prop page and the Projections
  tab's tennis result, replacing the six-tile header. The NBA recent-trend
  panel moved into the card's facts.
- **Projections tab:**
  - the matchup form folds into one bar (QueryBar) once an answer is shown;
  - serve & return one-sided stats as lists, and tags on one line;
  - schedule shows three rows, then "Show all";
  - sections have their own colours (violet market/ratings, gold schedule,
    sky conditions), with gradient duel bars;
  - the read is its own section.
- **Colourway:**
  - `theme.js` tokens and the `G` gradients now match `mobile/src/theme.ts`;
  - the `index.css` ground is the aurora (blue-black, green/cyan/violet/rose);
  - Board rows carry a lean stripe and ring, and panels are on the new card
    colour;
  - the landing page uses the same ground, glow and green → cyan → violet
    headline.
- **Not touched:** projection, confidence or selection logic; the backend; the
  bot; the app.

**Checked.** `vite build` clean. Lint shows no undefined names (the only
findings are the pre-existing hook-rule errors and an old regex escape).

**Deploy.** Vercel `baseline-pr6bbr2m1`, aliased to baselineev.com,
www.baselineev.com and baselineev.vercel.app. All three serve
`index-BZA4Q7Wv.js` with the new card, fold and section text, and
`index-zOpfKpnT.css` with the new ground. Since the 11/18 deploy, nothing else
in `frontend/` had changed.

## Entry 104 — the revamp starts: every book, hit rates, esports (operator 2026-11-23)

**Operator words.** He shared two screen recordings of the Props Edge app, then said: "this is the direction baseline needs to go and i want to start immediately. i also want to begin on adding in esports as well which the screen recordings cover. they also cover multiple books since licensing is not needed, if they can be fetched any way that is absolutely fine, bookies are public to anyone over the designated age range for their given state. the screen recording covers many other things that will be needed for this baseline revamp"

**The plan** is `docs/revamp/PLAN.md`. It has four parts:
- what the recordings show, as Baseline's own design;
- the book probe;
- the esports source probe;
- the five tracks and their order.

**Books: what answered on 11/23** (one or two read-only GETs each):
- **With player props:** PrizePicks, Underdog, Sleeper, FanDuel, DraftKings (nash API), Pinnacle, BetRivers (Kambi), Bovada, Kalshi.
- **Blocked, skipped:** Caesars (Akamai) and ParlayPlay (captcha).
- **Later:** BetMGM, Fanatics, ESPN BET, Hard Rock, Novig, ProphetX, Polymarket.
- **Rules:**
  - No bot challenge is ever solved: `src/books/http.py` raises `Blocked` and the book is skipped.
  - The house client is curl_cffi `chrome124`, with the User-Agent never overridden.
  - Every book's terms forbid automation; the operator accepted that risk in his words above.

**Built (local; deploy recorded below when it happens):**
- **Books layer, `backend/src/books/`:**
  - `schema.py`: one `Offer` row per book line (canonical sport and market keys, American prices) and `GameLine`.
  - An adapter per book.
  - `aggregate.py` merges per (sport, player, market):
    - the consensus line;
    - the no-vig fair price from the sharp books (Pinnacle weighted double, `core.odds.devig_two_way`, rule 6);
    - best prices, plus EV at the consensus line only;
    - books with a better line;
    - arbitrage, middles, and game lines.
  - `store.py` keeps `book_line_moves`, one row per change of a book's main line or price (14 days).
  - `jobs.py` holds the 4-minute single-flight cache and the `BOOKS_POLL` poller (**default off**).
  - `feed.py` joins:
    - our projection, read-only, from the NBA/NFL published boards and the tennis `board_pricer` prices;
    - hit windows L5/L10/L20/H2H/SZN at the consensus line: NBA/NFL from `nba/nfl.hitrate` readers (nothing in nba/ or nfl/ edited, so the projshare fingerprint does not move), tennis from the hit-rate board (cache-only), CS2 from the bo3.gg store, NHL from the NHL's own API (`nhl_logs.py`), Dota 2 from OpenDota (`dota_logs.py`).
      - Dota series are the player's tournament games back to back; maps 1+2 are the first two.
      - 45 of the night's 53 Underdog Dota players matched a pro by name.
  - `popular.py` reads PrizePicks `trending_count` and Sleeper `pick_stats`.
- **Routes** (member routes, gate PREMIUM):
  - `/api/books/props`, `/api/books/prop` (with line movement), `/api/books/feed` (EV / arbitrage / middles), `/api/books/games`, `/api/books/status`;
  - `/api/feed/props`, `/api/feed/popular`, `/api/esports/status`.
- **Esports, `backend/esports/`** (rule 4: SHADOW; `ESPORTS_ENABLED` posting switch stays off):
  - `cs2/` client, store (`cs2_matches`, `cs2_maps`, `cs2_player_maps`, `cs2_players`, `cs2_teams`, `cs2_shadow`), backfill, stats (per-map KPR, vs-team, opponent factor from rank, role proxy, map pool), lines (book names joined to bo3 players), and the kills/HS model (a scenario mixture over map scorelines).
  - `jobs.py` (`ESPORTS_JOBS`, default on): a 90-day backfill of tiers s/a/b that resumes after restarts, a 2-day refresh every 6 h, a shadow log every 30 min, and grading.
  - Nothing posts.
- **Website, `frontend/src/revamp/`** (a lazy chunk, not precached):
  - sport pills with CS2 / Dota 2 / LoL / Valorant;
  - Projections / Sheets / Insights / Players;
  - Props / Games / Popular / Pro / My Picks;
  - the prop card (every book, best price, our number, hit bars);
  - the prop page (chart against the line, every book, alternates, line movement, what stands out, game log);
  - onboarding (sports, books, bet types, experience);
  - My Picks (share, CSV).
- **Who sees the revamp.** Only accounts that `/api/auth/me` returns `features: ["revamp"]` for:
  - the owner's Discord accounts (`BILLING_OWNER_DISCORD_IDS`; `REVAMP_OWNERS=0` turns that off);
  - `REVAMP_ACCOUNTS`.

  **Everyone else gets the current site unchanged** and never downloads the chunk. A named account can press "Classic".
- **Not touched:**
  - tennis projections, the board, posting or records;
  - the bot;
  - the iOS app (it still carries no book prices: the operator decides when).

**Rulings made while building (11/23):**
- **Arbitrage and middles use sportsbooks only:** Pinnacle, DraftKings, FanDuel, BetRivers, Bovada.
  - The first live NBA pass found 24 "arbs". Nearly all paired an Underdog leg (a pick'em leg can't be bet alone) or a thin Kalshi ask (it pays a fee) with a sportsbook price.
  - Sportsbooks only: 1.
  - +EV rows carry the book's kind. The Pro screen opens on sportsbooks; pick'em legs and exchanges sit behind their own chips.
- **Fantasy scores never merge across apps.** Each app scores them its own way: one player was 39.5 on PrizePicks, 35.0 on Underdog and 35.5 on Sleeper. A fantasy line is its own row (`fantasy:<book>`). Our fantasy projection joins only its own app's row, and hit windows are drawn only for the PrizePicks formula.
- **Esports handles fold for merging** ("dev1ce" = "device"), the same leet fold the CS2 name join uses.
- **DraftKings** answers only the house client. A plain request gets Akamai's "Access Denied". No challenge is solved; if one appears, the book drops out by itself (`IMPERSONATE` in `draftkings.py`).
- **Ladder books.** A ladder-only book (Kalshi) shows its "N+" rung at the consensus line on the card.
- **Lighter payloads.** Feed rows carry no alternates and no per-game list; the prop page reads its full row from `/api/books/prop`.

**Every sport in its own colours (operator 11/23, mid-build).** His words: "everything should not be rainbow gradient, every sport and esport should have colors matching the sport so tennis has accents of green nba has accents of yellow and blue red and white because of the nba logo, nfl same thing accents of brown, cs2 accents of blue and orange because of the logo etc".
- The revamp now takes its colours from one table, `frontend/src/revamp/sportTheme.js`:
  - tennis: court green, ball yellow;
  - NBA: blue, red, white, yellow;
  - NFL: navy, football brown, red;
  - NHL: ice, silver;
  - CS2: orange, blue;
  - Dota 2: red;
  - LoL: gold, teal;
  - Valorant: red, off-white;
  - NCAA: blue.
- How it is applied:
  - The sport on screen leads: pills, card stripe, ring, buttons, market label.
  - Its second colour marks the best price, the ★ for a better line, and the logo's split.
  - A sport pill wears its own colour.
  - OVER / UNDER are plain green / red on every sport.
  - No gradient sweeps anywhere in the revamp.
- The classic site and the 1.3 app keep the aurora until the revamp replaces them.
- Review shots (rendered from the live pass) are in `docs/revamp/shots/`.

**Live pass 11/23 ~18:15 ET (laptop):**

| Sport | Lines | Time | Props | Books |
|---|---|---|---|---|
| NBA | 27,557 | 16.5 s | 1,855 | all nine |
| NHL | 6,802 | 14.5 s | 1,219 | eight (FanDuel's adapter is NBA/NFL/tennis) |
| CS2 | 634 | 17.7 s | 207 | PrizePicks, Underdog, Sleeper, Bovada |

- NBA detail: 1,087 props priced by 4+ books, 1,014 with a sharp fair price.
- NHL detail: hit windows from the NHL API (McDavid's 26 games read).

**Checked.**
- Backend:
  - `tests/test_books_aggregate` 29, `tests/test_books_adapters` and `tests/test_esports_cs2` 38 pass;
  - the existing preview, hit-rate, FanDuel, trial and access suites pass (149).
- Frontend:
  - `vite build` clean; revamp files lint clean;
  - the revamp chunk is left out of the PWA precache.
- A headless render of the built site (mocked API from the live pass; phone 390×844 and desktop 1440×900) drew onboarding, the feed, the prop page, Sheets, Insights, Pro, Games, Popular, My Picks, CS2 and NHL.
  - No page errors.
  - It caught a Popular overflow, empty chips for ladder books, and an empty ring with no fair price. All three are fixed.

**Deploy 11/23 (dark for everyone but the owner).**
- **Backend:** Railway deploy `5f2e7dc5` at 19:25 ET, between the 19:20 and 19:50 NBA waves; SUCCESS at 19:28.
  - Env set first with `--skip-deploys`: `BOOKS_POLL=1`, `BOOKS_POLL_S=600`, `BOOKS_POLL_SPORTS=nba,nfl,nhl,cs2,dota2`. The poller reads every book for those sports every 10 min and records line moves.
  - `ESPORTS_JOBS` is on by code default: the CS2 backfill and the shadow log, never posting.
- **Live check** (service token under `railway run`):
  - `/api/books/status` reports the poller on.
  - `/api/feed/props?sport=nba`: HTTP 200, 16.8 s cold, 400 rows; our projection joined, hit windows on 204.
  - Eight books answered from Railway.
  - **DraftKings refuses Railway's datacenter address** (Akamai "Access Denied", HTTP 403), though it answered the house client from a home connection. It is skipped in production; no workaround. Routing it through the paid residential proxy would cost Decodo bandwidth, so that is the operator's call.
  - `/api/esports/status`: started.
- **Website:** Vercel `baseline-20pya2hhw`, aliased to baselineev.com, www.baselineev.com and baselineev.vercel.app. All three serve `index-K7niHMYB.js`.
  - The revamp chunk `RevampApp-jvQG-maU.js` is fetched only for a named account and is not in the service worker's precache.
  - A normal member renders the classic site unchanged (headless check: no revamp chunk loaded, no "New Baseline" button, no page errors).
- **Follow-up, 19:31:** the feed's first cut was "the first 400 by start time", which left most of the ~1,800-prop slate out of its sorts. It is now ranked before the cut: our priced props, then the best value, then the most books. It also reports `total`. This went out with the next backend deploy (below).

**The operator on the live revamp (11/23 ~19:40).** First: "neither of my discord accounts show the updated website". Minutes later he sent a screenshot of the revamp working on his phone (the tennis prop page in tennis green) and said "full projection and projection subtab is now missing". The first message was most likely the PWA's first load after the deploy, still serving the old bundle; the new service worker then reloads the page. Restored the same evening:
- **Sub-tabs are now Board | Projections | Picks | Sheets | Insights | Players.**
  - Projections is the classic projection tool (`mobile/ProjectionsTab.jsx`, unchanged).
  - Picks is the classic posted-picks tab (`mobile/PicksTab.jsx`, unchanged), with its record, slate and NBA/NFL boards read the first time it opens.
- **"Full projection →" on every tennis/NBA/NFL prop page** hands the prop to the tool, the way the classic projection card did (`logic.toPrefill`).
  - NBA and NFL auto-run on the player's name.
  - Tennis auto-runs when the pricer's player ids came through: `feed._tennis_ours` now carries `player_id`, `opponent_id`, `tour`, `surface` and `court`.
- **The embedded classic screens take the sport's colours too.** While the revamp is mounted, `theme.applyAccent()` repaints the 1.3 accent tokens in place: sweeps become one colour, OVER/UNDER plain green/red. `resetAccent()` restores them on "Classic". Nobody else's site calls either.
- **Website:** Vercel `baseline-1zgoxhvjz` on all three hostnames (`index-Df1zR0d_.js`, `RevampApp-BQ0berGP.js`).
- **Backend:** the tennis ids and the ranked feed went out with the next backend deploy, after the 20:00 Late Value.

**20:24 crash and the fix.**
- **What happened.** The operator's phone showed "Baseline App crashed — 'text/html' is not a valid JavaScript MIME type for module script …/RevampApp-BQ0berGP.js".
  - The 11/23 build had left the revamp chunk out of the PWA precache. A page the service worker served from cache (an older index) then asked the network for a chunk that a later deploy had replaced, and Vercel answered index.html.
- **Fixed** (Vercel `baseline-fiidk66kp`):
  - the chunk is precached with its index again;
  - a lazy chunk that fails to load asks the service worker for the new build and reloads once (30 s guard);
  - Retry on a chunk crash reloads the page instead of re-rendering the same failed import.
- **The same evening** (also on the website):
  - only the selected sport pill takes its colour;
  - the logo is the Baseline B (the app icon's B and underline) filled with the sport's two colours.
- **Backend `f8d6c4bb`** (20:16 ET, after the Late Value): the ranked feed, the tennis ids, and game lines for tennis (Pinnacle Sets/Games pairs plus Bovada "Match") and every esport.
  - Live check: tennis 137 games, Dota 2 9, CS2 12; NBA feed 400 of 1,598 ranked; tennis feed with the pricer's ids on all 30 priced rows.
  - CS2 backfill: 1,432 matches and 30,087 player-map rows in the store by 20:25.

## Entry 105 — iOS 1.4: the revamp on the app (operator 2026-11-23)

**Operator words.** "the new website build needs to be pushed out to the app". At 20:09 the same evening he also reported that 1.3 had just been approved ("it just got approved"). 1.3 was set to release AFTER_APPROVAL, so it went live by itself.

**What 1.4 is** (branch `ios-1.4`, worktree `E:\tmp\ios-1.4`, merged into the working branch as `b2f3446`): the revamp of Entry 104, in React Native, on the same routes.
- Tabs: Props / Games / Popular / Pro / My Picks.
- Header: the Baseline B in the sport's two colours (a vector trace of the app icon with an SVG gradient; no new native module), Preferences, and the existing account sheet.
- Sport pills: only the selected one coloured. Sub-tabs: Board / Projections / Picks / Sheets / Insights / Players. Projections and Picks are the existing Project and Picks screens; Picks stays members-only (Entry 100).
- The prop page has "Full projection →" into Project. Games, Popular, Pro, My Picks (stored on the phone, with the share sheet) and onboarding are all there.
- Sport colours throughout; OVER/UNDER plain.
  - The embedded classic screens are repainted while the shell shows. A few single-colour cyan/violet labels in Project keep their 1.3 colour; they are read once at load.
  - The 1.3 multicolour glow on welcome, sign-in and locked is now one green glow.
- **Book prices are on the app.** The operator's instruction lifts the old "FanDuel stays off the app" rule. That puts sportsbook prices in front of App Review at the next submission.

**Checked.**
- `npx tsc --noEmit` clean.
- A headless render of the web export, with the API mocked from the 11/23 live pass, drew every screen with no page errors.

**Build.**
- 1.4.0 build 20, EAS `9157fa66-3169-40ff-8a70-d05aadf2d8e7` (20:52 ET); uploaded by EAS submission `0af5cb4c`.
- It goes to TestFlight's internal group once Apple's processing finishes.
- **Not** submitted for App Review: no 1.4 App Store version and no new store screenshots yet. That waits for the operator's word after testing.

**1.4 submitted for App Review (operator 11/23: "everything looks right").**
- Version 1.4 created (scratchpad `launch/asc_release_14.py`, release AFTER_APPROVAL) with build 20 and What's New.
- One line added to the review notes (3,998 of 4,000 characters): prices are shown for research only; no wagering, no funds, no links to place a bet.
- New store screenshots, 6 + 6: raw captures of the 1.4 web export with live data (`launch/capture_store14.js`). `store_frames.mjs` now frames each shot in its sport's colours with no rainbow (commit `ed1359d` on `ios-1.4`).
- Submission `64a9119f-6ca5-4edf-88bb-b58515e86757`, WAITING_FOR_REVIEW. On approval every app user gets the revamp, while the website still shows it only to named accounts.

**Desktop, operator 21:00:** "everything is clumped together on the website for desktop, its rendering slow and a lot laggier than the current version present to users / more space should be taken up and render optimization should be considered".
- **Space:**
  - the desktop main runs to 2,400 px with 40 px gutters;
  - cards at least 540 px wide (two roomy columns at 1920) with more padding and larger type;
  - every book's chip visible (wrapping instead of a scroll row);
  - full hit-rate bars.
- **Render:**
  - the sticky header and the nav no longer use backdrop blur (the classic site dropped it for the same reason);
  - cards are flat, with a thin sport ring instead of a blurred glow;
  - `content-visibility: auto`, so off-screen cards are skipped;
  - PropCard is memoised, so typing in search or picking a prop no longer re-renders every card.
- **Server:**
  - `/api/books/*` and the feed are served stale-while-revalidate: a board up to 30 min old answers at once while it refreshes behind (it used to make the reader wait ~15 s once the 4-minute cache ran out);
  - after the deploy, production answered the NBA feed in 0.64 s warm (4.6 s on the first read after the restart).
- **Deploys:**
  - backend `2321cfdd` (21:27, after the 21:20 wave);
  - website `baseline-px7zoodml` on all three hostnames.

**The Board takes the current site's format (operator 21:40).** His words: "the new website should use the board format of the current one shown to users, with the new information update, the blocks are not appealing, information is also hard to read slightly".
- `revamp/BoardTable.jsx` is the classic Screener (`mobile/Screener.jsx`): one dense row per prop, sortable columns, a pager of 30, and the round "+" for My Picks.
- New columns:
  - Best (price, book, EV);
  - Books (count and line range);
  - Fair (no-vig);
  - L5 / L10 / L20 / H2H / SZN. At 1500 px and up all of them show; narrower desktops drop Fair, L20, H2H and SZN.
- Phone: the screener's two-line rows with best price, books, fair, L10 bars and L5/L10/L20.
- The line shown is ours where the model priced the prop (its projection, edge and confidence belong to it), otherwise the books' consensus. A best price at another number names that number.
- Popular uses the same rows, with the crowd under the matchup.
- The feed rows carry `hits.v10` (the last ten values) for the bars.
- Deploys: backend `b39fb2ab`; website `baseline-do6j5zuhq`. Production feed: 0.6 s, bars on 311 of 400 NBA rows.

**Tennis on the Board (operator 21:55).** His words: "tennis is having issues pulling in L10 szn averages on the surface for the match being projected".
- **Cause.** Tennis windows came from the hit-rate board (`src/hitrate`), which covers only Aces, Total Games and Double Faults and matched no rows.
- **Fix.** `feed._tennis_windows` reads the prop page's own source: `features.get_player_stats_by_surface` (cached by the pricer) with each match valued by `features._history_value`, the resolver's function.
  - L5/L10/L20 on the match's surface, H2H against the opponent (`features._same_opponent`), SZN as this calendar year.
  - Counted at our line.
  - Every tennis prop the page scores: Aces, DF, BP Won, Total Games, Games Won, Fantasy (PrizePicks formula).
  - Rows the pricer has not resolved carry no windows (no player id), the same rows that carry no projection.
- Each row's windows now say the line they were counted at (`hits.at`). A best price names the consensus number when it differs from the row's.
- **Deploys:** backend `614f8bd2`; website `baseline-81oha4kxk`.
- **Production:** all 28 priced tennis rows with windows. Example: Samson Total Games 18.5, Clay: L5 60%, L10 60%, SZN 62% of 58.

## Entry 106 — PrizePicks on CS2, and Board sorts that each read their own number (operator 2026-11-24)

**The report (10:31 ET, three screenshots of the CS2 Board on the 1.4 app):** "prizepicks isn't appearing as a book for cs2 on the app" and "edge chance ev etc all look the same as well". 1.4 has been on the App Store since 11/23 (READY_FOR_SALE, build 20).

**PrizePicks on CS2 — cause and fix (backend; reaches 1.4 as it is).**
- **Cause.** PrizePicks' full board (`projections?per_page=1000`, the ONE shared fetch, FREEZE_LOG 82) leaves CS2 out at times. At 10:35, `/leagues` listed CS2 (id 265) with 80 projections and the full board's 30,625 projections had none; `projections?league_id=265` returned all 80. An hour later the full board carried CS2 again. When it was missing, the CS2 Board had no PrizePicks book.
- `core.prizepicks.league_board(id)` asks for one league:
  - it uses the same lock as `board()`, so PrizePicks still gets one request at a time;
  - it keeps its own 5-minute cache per league (`PP_LEAGUE_TTL`);
  - it makes ONE attempt with a 15 s timeout (`PP_LEAGUE_TIMEOUT`), so it never sleeps on backoff while holding the lock the tennis poll waits on;
  - on failure it serves the last good copy, up to `PP_STALE_MAX`.
  - `board()` is unchanged; tennis never calls `league_board`.
- `books.prizepicks` calls it only for an esports sport (`cs2` 265, `dota2` 174, `lol` 121, `val` 159) whose league is missing from the full board.
- **Dota 2 was never mapped:** PrizePicks names the league "Dota2". It is now mapped, and single-map lines ("MAP 3 Kills") are their own markets (`kills_m2/m3`, `hs_m2/m3`).

**Why the sorts looked the same.**
- On CS2 no sharp book prices the props. The books there are Bovada and the pick'em apps, so every row had `fair` = null and `ev` = {}.
- **Edge:** with no projection it fell back to EV. EV was empty, so every row scored -50.
- **EV:** every row scored -1.
- **Chance:** fell back to the L10 hit rate.
- So Edge and EV kept the server's order, Chance was the L10 sort, and the app's ring said "L10" whatever was chosen.

**What changed.**
- **Backend `aggregate.group`:**
  - **`fair_book`:** where no sharp book prices the line two-way, the other sportsbooks' proportional no-vig (Bovada; `SOFT` = SPORTSBOOKS − SHARP), with `from`.
  - **`ev_book`:** EV against `fair_book`.
  - `fair`, `ev` and the Pro +EV feed (`best_ev`) are unchanged and stay sharp-only.
- **Sorts** (`frontend/src/revamp/logic.js` and `mobile/src/revamp/logic.ts`, the same code):
  - **Edge:** our projection against our line. Where we don't price the prop, the last-10 average against the line the windows were read at (`hits.at`). Signed toward the side as a share of the line; ours first.
  - **Chance:** our confidence (1 − conf for the other side). Otherwise the no-vig price (sharp, else `fair_book`). Otherwise the side's last-20 hit rate pulled toward 50% by ten games' weight, (k + 5) / (n + 10), labelled FORM: "a guide, not a model".
  - **EV:** the best price for the side against that no-vig price.
  - **L5 to SZN:** the side's hit rate. Ties go to the bigger sample, then to L10.
  - Rows a sort can't answer go last, in their order. A sort no row can answer is not offered.
- **Lead side:** our lean, then a no-vig price that leans at least 0.5 points, then L10 (not 50), then the L10 average against the line. A coin-flip price (Bovada's −120/−120) no longer picks the side.
- **Website:**
  - The Edge column shows the L10 average's gap, dimmed and labelled "L10 AVG", where we don't price the prop.
  - The Conf column is now "Chance": our confidence as before, or the no-vig / FORM chance dimmed with its source.
  - Fair shows Bovada's no-vig dimmed with a tooltip.
  - The phone rows show the active sort's number where we have no projection.
  - The prop page's ring and EV read the same chance and `ev_book`, and say whose no-vig it is.
- **App 1.4.1:** the card's ring shows the active sort's number and label; Edge and EV in green/red; the sorted window highlighted in the hit bars.

**Checks.**
- Backend tests: 104 pass in `test_books_adapters`, `test_books_aggregate` and `test_esports_cs2`. New tests:
  - the league fallback, including the board down and both down;
  - "Dota2" and MAP 3;
  - `league_board` cache, stale copy and none;
  - `fair_book` / `ev_book`, with sharp-only `fair`, `ev` and `best_ev`.
- Sort check on the saved live CS2 board (Underdog + Kills Map 1, the screenshots' filters): each sort leads with a different player.
  - Edge: Brollan +25% AVG EDGE.
  - Chance: s1n FORM.
  - EV: MartinezSa.
  - L20: susp.
  - H2H: GIZMY.
  - NBA: ours first on Edge.
  - Dota 2: EV and H2H not offered.
- **1.4.1 web export, rendered headless against the live CS2 feed:**
  - no page errors;
  - PrizePicks and Sleeper pills;
  - Edge "+32% AVG EDGE / L10 AVG 8.6", EV "+1.9% / BOVADA NO-VIG 53.8%";
  - every sort with a different leader.

**Deploys.**
- **Backend `24800f89`** (11:13 ET).
  - Production CS2: 182 rows, with PrizePicks 160, Sleeper 151, Underdog 152 and Bovada 60; `fair_book` on 52.
  - Dota 2: PrizePicks 20 (was 0).
  - NBA unchanged (`fair` 376, `fair_book` 0).
- **Website:** `baseline-b1b1wt5tx` on all three hostnames (`index-BLCTdTsb.js`).
- **iOS 1.4.1:** version bump only (build number remote), branch `ios-1.4.1` in worktree `E:\tmp\ios-1.4`, EAS build-and-submit to TestFlight. **No App Review submission without the operator's word.**
- The 1.4 store-screenshot commit (`ed1359d`) was merged back into the working branch (store assets only).

## Entry 107 — the revamp live for every member; projection models for every sport (operator 2026-11-24)

**The operator's words (11/24, afternoon).**
- First: "do all these new sports and esports have projection logic behind them, they have no projection tab, and the logic that provides the lean seems to only come from L5, L10, etc, projection logic used in tennis nfl and nba need to be used for every sport present catered to the given sport or esport".
- Then, asked whether new models ship in shadow (NORTH_STAR rule 4) or to members: "they should be shown to members as backtests pass, also the new website can go out live to members as 1.4 has been approved".

**The answer he was given.**
- Only tennis, NBA and NFL have projection models.
- CS2's model (`esports/cs2/model.py`, 11/23) logs in shadow only.
- NHL, Dota 2, LoL, Valorant, NCAAB and NCAAF have none. Their Board lean is the no-vig price (sharp, else Bovada since FREEZE_LOG 106) or the L10 hit rate, and they have no Projections tab.
- On NBA, `feed.ours` shows our projection only on the published board's plays (9 of 400 rows on the 11/24 page), not on every line the model prices.

**The website revamp is live for every member.**
- `_account_features(session, access)` gives "revamp" to any account whose access is active. That covers owner, premium role, Stripe or Apple subscription, last-known role, and the reviewer.
- `REVAMP_MEMBERS=0` rolls back to the FREEZE_LOG 104 list: the owner + `REVAMP_ACCOUNTS`.
- A free-preview visitor is not active and gets no features: the classic preview, unchanged (AuthGate passes `features` only for members).
- Members can step back with "Classic".
- **`/api/feed/props` is cached for everyone.** The feed is the same for every reader, so one computation per (sport, market, limit) serves all of them for `FEED_CACHE_S` (90 s). Concurrent cold readers wait for the one in flight. `FEED_CACHE_S=0` turns it off.
  - Production after the deploy: CS2 5.0 s cold, then 0.54 s; NBA 2.2 s, then 0.69 s.
- Tests: 68 books tests pass, among them `AccountFeatures`: every member; preview not; owner always; `REVAMP_MEMBERS=0` rolls back.
- **Deploy:** backend `d82868b4` (12:43 ET). No website change was needed: the frontend already renders the revamp for any member the server names.

**The projection program — his decision, recorded as a scoped override of NORTH_STAR rule 4.**
- Every sport on the Board gets a model in the tennis/NBA/NFL mould, catered to the sport. It is shown to members (the Board's projection, lean and confidence, plus a Projections tab) **as each one passes its backtest**.
- Discord posting for these sports was not asked for and is not part of this.
- **Order:** CS2 → NHL → NCAAB → NCAAF → Dota 2 → Valorant → LoL.
- **Each model mirrors an existing one:**
  - NCAAB copies `nba/props.py` (minutes × per-minute rate × pace × opponent, fair line = median, calibrated confidence).
  - NCAAF copies the NFL model.
  - NHL: time on ice × per-60 rate × opponent.
  - Esports copy `esports/cs2` (a scenario mixture over map scorelines / series length, rule 5).
- **The release bar is the 11/03 rule** ("ships only if it's better (hit rate and projection error) and calibration isn't worse"), measured against what members saw on that sport before: the L10 lean and the L10 average.
  - It runs walk-forward on the same historical games: each game is projected from earlier data only.
  - Real captured lines are used where they exist (`book_line_moves` since 11/23); otherwise a proxy line.
  - Null results are reported plainly. At most one model release per sport per week, with `model_version` on every row.

## Entry 108 — CS2 model v1 live (Kills / Headshots Map 1); our number on every priced NBA / NFL line; Projections for the new sports (operator 2026-11-24)

The first model released under FREEZE_LOG 107 ("shown to members as backtests pass"). The order: CS2 → NHL → NCAAB → NCAAF → Dota 2 → Valorant → LoL. NHL and NCAAB are being built in parallel (worktree agents); the rest follow.

**The registry (`src/sportmodels.py`).**
- One place where the new sports' models plug in, with the interface in `docs/models/INTERFACE.md`: `project`, `price_board`, `search`, `player_log`, `MARKETS`, `LIVE_MARKETS`, `MODEL_VERSION`.
- **Live per sport:** `LIVE_DEFAULT` holds the shipped state, a code change made with the release. `<SPORT>_MODEL_LIVE=0/1` overrides it; that is the rollback, set with `--skip-deploys`.
- **Live per market:** a market that failed its backtest stays off while the rest of its sport ships.
- Every call runs in its own error boundary and degrades to "no projection", never an error.
- **Routes:**
  - `GET /api/models` — the catalog the Projections tab reads, so a sport lights up with no app release;
  - `GET /api/models/{sport}/search` and `/player`;
  - `POST /api/models/{sport}/project`, in slow mode like the other manual runs;
  - `GET /api/models/status` (service token).

**CS2 v1 (`cs2-2026.11.24-v1`).**
- The 11/23 model, with:
  - **strength from a walk-forward map Elo** (`stats.EloBook`), not bo3's rank: that is today's rank and leaks the future into any backtest;
  - **numpy NB pmfs**, pinned to `core.odds.nb_pmf` by test;
  - **the fair line (the median) as the shown number**, so the lean and the edge agree with it by construction (pinned on half and whole lines);
  - **calibrated confidence** (`model.CALIB`).
- `service.py` is the shared interface over the store: a context rebuilt at most every 10 minutes, player resolution through `lines.resolve`, and `{}` on anything it cannot price.
- **The shadow job now logs through the same path,** so `cs2_shadow` under this version is exactly what members see, graded per version. The 11/23 skeleton rows stay under their own version.
- **Backtest** (`esports/cs2/backtest.py`; `analysis/cs2_backtest/report.md` with metrics):
  - Walk-forward on a read-only copy of the production store: tier s/a/b matches 09-23→11-24; players with ≥ 10 prior maps.
  - **A look-ahead leak was found in the harness and fixed before any number was kept.** 7.6% of map rows (3,010 of 39,489) are timestamped before their match's `start`. The cutoff is now the match's first map, and the match's own rows are excluded.
  - **Results:** the model beats the L10 lean by 4–6 points and the L10 average on MAE, on every market, at three proxy-line rules (L10 average, L10/season blend, season average).
    - Kills Map 1: 59.5 / 58.0 / 57.6% against 53.2 / 51.7 / 51.9%; MAE 4.244 against 4.411.
    - Headshots Map 1: 59.8 / 58.6 / 58.0% against 53.7 / 52.3 / 53.3%; MAE 2.645 against 2.740.
    - Brier better everywhere.
  - **Calibration split the markets.** Calibrated on the 28 days before the cutoff:
    - Kills Map 1: slope 0.94 on the 11-03→11-24 holdout, 0.82 on 10-13→11-03.
    - Headshots Map 1: 0.89 and 0.95.
    - **Maps 1-2 failed:** 1.47 and 1.57 on the holdout.
    - The 28-day window was chosen after the full-period fit left Kills Map 1 at 0.79, then checked on the earlier split. On the thin-history split (09-29→10-20) Kills Map 1 fell to 0.57. All of this is recorded in the report.
  - **Form weight:** 0.25 and 0.50 are identical, so it stays 0.25.
- **Released:** `LIVE_MARKETS = ("kills_m1", "hs_m1")`, with production calibration fitted on 10-27→11-24:
  - Kills Map 1: a 0.0561, b 0.7445;
  - Headshots Map 1: a 0.0080, b 0.8878.
- **Held:** Maps 1-2. They win on hit rate and error, but their calibration did not hold out of sample. The fix is structural (a match-level form term shared by the two maps); it is re-tested at the next weekly release.
- **Against books' real lines, reported plainly.**
  - Of the 11/23 skeleton's 280 graded lines, 108 joined a stored match.
  - Hit rates: v1 60.2%, the skeleton 63.0%, **the L10 lean 69.7% (62/89)**.
  - This is one day of correlated matches, so it informs and does not decide. It does disagree with the proxy lines.
  - **Re-read at ≥ 300 graded real lines under this version.** If the model trails the L10 lean there, `CS2_MODEL_LIVE=0`.
- Sanity on today's real board (read-only store copy): 101 of 102 Map 1 lines priced in 1.9 s, after a 2.0 s context build.

**NBA and NFL: our number on every priced line** (`feed._priced_ours`).
- The Board showed our projection only on the published plays: 9 of 400 NBA rows on 11/24. The scans price every line and store it (`nbapp:` / `nflpp:`).
  - NBA has 414 lines today.
  - NFL rows use `prop_type` / `model_projection` / `kickoff`, which the reader handles.
- The Board now shows the live model's projection, lean and calibrated confidence on all of them. The published row wins where both exist.
- Read only. Nothing about posting changes. `conf_market` (NFL shadow) is never read.

**Website and app.**
- The Projections sub-tab appears on every sport whose model is live (`ModelProject.jsx` / `ModelProject.tsx`). Picks appears only on tennis, NBA and NFL; on CS2 the website used to fall back to tennis.
- **"Full projection →"** on a live new-sport market's prop page runs it on the Projections screen.
- **Checks:**
  - Headless renders against the real service's output:
    - the CS2 Board with our number (FL1T Headshots Map 1, 8.1 against 6.5, +1.6, chance 67);
    - the Projections screen for Brollan Kills Map 1 at 14.5: fair line 15.7, OVER, confidence 58, edge +1.1, P(over) 58%, recent games, inputs.
  - Both website layouts and the 1.5 app export rendered with 0 page errors.
  - Backend: 116 tests pass (new: `ModelV1`, `Service`, `PricedOurs`).
- **iOS 1.5** (version 1.5.0, branch `ios-1.5`) carries this and 1.4.1's sorts. It replaces 1.4.1, which was never submitted. It goes to TestFlight; App Review only on the operator's word.

**Deploys (11/24).**
- **Backend `3fb8511d` (14:08 ET).** Production after the rollover:
  - `/api/models` lists CS2 (Kills Map 1, Headshots Map 1, `cs2-2026.11.24-v1`).
  - The CS2 feed carries our number on 116 of 202 rows (Kills Map 1 75, Headshots Map 1 41). Example: Brollan Kills Map 1 at 14.5: 15.65, OVER, 58, +1.15.
  - **NBA shows our number on 289 of 400 feed rows (it was 9).**
  - NFL on 241 of 400.
  - `/api/models/cs2/project`: dev1ce Kills Map 1 at 15.5 → 16.27, OVER, 56, P(over) .557, 20 games.
- **Backend `bd3be67d` (14:11).** The NFL store keeps `confidence` as a probability (0.7671); the Board reads 0–100. Fixed in `_priced_ours`.
- **Website:** `baseline-dp3sfts2r` on all three hostnames (`index-CDBJuoZ9.js`).
- **Backend deploy at 14:18 ET.** `/api/feed/props` became stale-while-revalidate. Past `FEED_CACHE_S`, a copy younger than `FEED_STALE_S` (30 min) answers at once and refreshes behind it; only the first read after a restart waits.
  - An NFL feed's cold computation is 37–58 s, which is where hit windows are spent. Before 11/24 every reader paid it.
  - After the rollover, the first (cold) reads were CS2 3.2 s, NBA 4.0 s and NFL 37 s. NFL confidence now reads 76.7, where it read 0.7671.

## Entry 109 — NHL and NCAAB models live (operator 2026-11-24, FREEZE_LOG 107's program)

Both were built and backtested by worktree agents against `docs/models/INTERFACE.md`, then reviewed, merged, wired and sanity-checked here. Full reports: `analysis/nhl_backtest/report.md` and `analysis/ncaab_backtest/report.md` (with v1/v2 history).

**NHL (`nhl-2026.11.24-v1`).**
- **The model:** time on ice × per-60 rate × opponent × home, mirroring `nba/props.py`.
  - Rates and shooting % are shrunk toward the player's ice-time band.
  - Last season's rates are discounted at a new season.
  - Goals = shots × shooting %; points = goals + assists.
  - Saves = expected shots against × save %, with a 5.5% chance the start is cut short.
  - NB distributions; the fair line is the median; confidence is calibrated.
  - The home-rink scorer bias for hits and blocks was tested and rejected: it doesn't persist across halves of a season.
- **Backtest** (1,696 games, walk-forward): all seven markets pass the bar on the full period and the held-out month.

  | market | n | MAE (model / L10) | hit (model / L10) | cal slope |
  |---|---|---|---|---|
  | Shots | 48,136 | 1.008 / 1.057 | 62.8% / 59.4% | 0.98 |
  | Hits | 48,136 | 0.834 / 0.871 | 65.3% / 63.0% | 0.92 |
  | Blocked shots | 48,136 | 0.686 / 0.728 | 65.7% / 63.1% | 1.01 |
  | Saves | 2,495 | 5.20 / 5.64 | 63.8% / 50.7% | 1.14 |
  | Goals | 48,136 | — | 85.0% / 84.5% | — |
  | Assists | 48,136 | — | 77.2% / 76.3% | — |
  | Points | 48,136 | — | 71.0% / 69.5% | — |
- **Real captured lines** (`book_line_moves`, the 11/23 slate onward; several books per player-game, so the effective n is smaller):

  | market | n | model | L10 lean |
  |---|---|---|---|
  | Shots | 461 | 57.7% | 47.3% |
  | Hits | 41 | 65.9% | 37.5% |
  | Blocked shots | 83 | 59.0% | 37.9% |
  | Saves | 40 | 42.5% | 54.8% |
  | Points | 384 | 56.5% | 61.3% |
  | Assists | 462 | 72.1% | 72.8% |
  | Goals | 355 | 84.2% | 82.9% |
- **Released:** `LIVE_MARKETS = shots, blocked_shots, hits, saves`.
  - Saves ships despite its real-line read: about 10 goalie-games, against 2,495 in the backtest. Watched.
- **Held:**
  - **Goals:** the lean is UNDER for nearly every skater and hits exactly what always-UNDER hits (85.0 vs 85.0).
  - **Assists and points:** elite playmakers run about 8% above projection, because there's no power-play time in the data (MacKinnon projects 1.17 points against a 1.5 average). Points also trailed the L10 lean on real lines. They come back once power-play time is modelled.
- **Disclosed by the agent:**
  - Three bias fixes (ice-time-band shrinkage, shooting-% band, season discount) were added after it first saw the held-out month. Each was fitted only on earlier data, and no verdict changed.
  - Two duplicate-name pairs (two Elias Petterssons on VAN, two Matt Murrays) are left unpriced.
- **Sanity:** today's real NHL board (morning page): 58 of 58 live-market rows priced in 2.6 s.

**NCAAB (`ncaab-2026.11.24-v1`).**
- **The model:** minutes × per-minute rate × pace × opponent × market, mirroring `nba/props.py`.
  - A blowout minutes curve fitted on the DraftKings spread.
  - Opponent-adjusted team ratings, measured against each player's own schedule.
  - The game total and spread blended into pace and team points (rule 6).
  - Points-type markets use their measured error shape; the NB was twice too skewed.
  - Confidence calibrated per market and per experience bucket.
- **Backtest** on ESPN box scores (7,572 games, 236,923 player lines; walk-forward from 12/1/2025, params refitted monthly):
  - 10 of 11 markets pass in 2025-26 (n = 60,469 each) and in the 2026-27 held-out month (n = 1,363).
  - 2025-26 margins: +2 to +6 points of hit rate, 1.5–3.5% on MAE.
    - Points: 57.1% vs 52.4%; MAE 4.442 vs 4.536.
    - PRA: 57.0% vs 51.6%.
  - **Blocks fails** (calibration 0.70 on the held-out month) and is not shown.
- **Disclosed by the agent:**
  - The method changed twice after full results were seen (v1 → v3, all kept). The changes were diagnosed on 2025-26; nothing was fitted on the held-out month.
  - The held-out margins are inflated because November's L10 reaches into last season.
  - `params.json` is the final fit on all data.
  - No real lines exist yet: the books poller doesn't poll NCAAB.
- **Sanity:** today's real NCAAB board (400 rows of 1,485): 400 of 400 priced in 5.1 s, every name matched.

**Wiring (both).**
- **`src/sportmodels.py`:**
  - `shown()` = live AND the package's `ready()`, which requires its store's newest finished game to be at most 10 days old. Production's first backfill walks the seasons oldest-first, so nothing stale is ever shown; the check also hides a sport out of season or if its job stops.
  - Live markets come from a `LIVE_MARKETS` tuple or a `live_markets()` function.
  - Labels come from `LABEL` / `LABELS` / the books layer.
  - **Members see a curated, labelled, formatted list of each model's inputs** ("Time on ice (projected) 24 min", "Save % (shrunk) 88.8%", "Pace (possessions / 40) 73.5"). It is built server-side, so iOS 1.5 shows it without a release; the full set stays under `drivers_raw`.
  - The Board's pricing budget rose to 25 s (the feed's `ours` timeout to 40 s): a full NCAAB slate is ~1,500 rows.
- **`src/model_jobs.py`** (started from `main.py`, `MODEL_JOBS=0` off, `<SPORT>_JOBS=0` per sport):
  - NHL: the deep backfill (~1,700 games, ~15 min), then the last 3 days every 6 h.
  - NCAAB: two seasons (~7,500 games, ~35 min at ESPN's 3.8/s), then 3 days plus today's and tomorrow's boards (the DraftKings lines) every 6 h.
- **`backend/.railwayignore`:** local model stores (`*/_data/`, `*.sqlite`) never upload. Nothing tracked matches.
- **Tests:** 185 pass, including new `test_sportmodels`, `test_nhl` (34) and `test_ncaab` (30).

**Deploy:** backend `0d3cf2e3` (15:31 ET, after the no-deploy window).
- 15:37 production:
  - CS2 live and ready (116 rows with our number).
  - NHL and NCAAB live but not yet ready, correctly hidden: the NHL deep backfill was running (no errors) and NCAAB queued behind it.
  - The catalog listed CS2 only, as designed.
- **15:57.** The NHL deep backfill finished: 1,696 games stored in 764 s, 0 failed. NHL turned ready and joined the catalog.
  - The direct projection: McDavid Shots at 2.5 vs VGK → 3.02, OVER, 61, with the curated inputs.
  - The feed after its background refresh: 178 of 400 NHL rows with our number (Shots 137, Blocked Shots 21, Hits 18, Saves 2).
  - The NCAAB deep backfill followed.

## Entry 110 — NCAAF model live on Rush Yards and Rush+Rec Yards (operator 2026-11-24, FREEZE_LOG 107's program)

Built and backtested by a worktree agent against `docs/models/INTERFACE.md`, then reviewed, merged and wired here. Full report: `analysis/ncaaf_backtest/report.md`.

**The model (`ncaaf-2026.11.24-v1`), mirroring the NFL's:**
- Volume × share × efficiency on ESPN box scores (1,780 games; 1,776 with a pre-game line).
- **Team plays:** opponent-adjusted tempo, blended with the market total.
- **Pass rate:** re-scripted with the spread (the `nfl/volume.py` scenario mixture, college parameters).
- **Shares:** with a blowout curve.
- **Efficiency:** shrunk, then scaled by defence and the implied team total. Pace and defence clamped separately.
- **Combos:** sums of the components.
- **Distribution:** a measured residual shape. The fair line is the median; confidence is calibrated.

**Backtest:** held-out weeks 10/25–11/21 with parameters frozen before them, plus the 2025 window.
- **Strict pass** (all three proxy-line rules, both windows): **Rush Yards** and **Rush+Rec Yards**.

  | market | n | MAE (model / L10) | hit (model / L10 lean) | cal slope |
  |---|---|---|---|---|
  | Rush Yards | 1,329 | 27.96 / 29.82 | 62.1% / 57.0% | 0.94 |
  | Rush+Rec Yards | 970 | 32.5 / 34.2 | 60.4% / 52.7% | 0.91 |

- **Passed at the L10-average line only:** pass_yds, pass_rush_yds, pass_cmp, rush_att. Their slopes at the fairer lines ran 0.71–0.76 (±0.2 at n = 448). Held.
- **Failed:** receptions, pass_att, pass_tds, and the receiving markets. ESPN omits a receiver with no stats, so his zero games vanish ("the invisible zero") and receiving OVERs are overstated.
- **Disclosed by the agent:** 2025 was its development window (9 logged design changes), so 2025 is in-sample for design. The 2026 weeks were scored once after the design was fixed.

**Today's real board (11/24, read here).**
- 52 of 55 Rush Yards lines priced: 37 UNDER, 15 OVER; the projection sits a median 14.9% below the line.
- Against the players' 2026 games, the books' lines sit +2.8% above their season mean and +7.3% above their median, while our projection sits −4.5% below the median.
  - About 7 points of the gap is the right skew the backtest validated: a line near the mean favours the UNDER for a median model.
  - About 4.5 points is the model's own matchup view, aggressive on some backs (J'Koby Williams: season average 109.5, projected 81.5 vs TCU).
- **No real CFB lines exist to grade yet:** the books poller did not poll college. `BOOKS_POLL_SPORTS` now adds `cbb,cfb` so NCAAB and NCAAF lines are captured. **Re-read both against real lines at ≥ 300 graded each;** `NCAAF_MODEL_LIVE=0` / `NCAAB_MODEL_LIVE=0` if they trail the L10 lean.

**Wiring:**
- `LIVE_DEFAULT["cfb"]`.
- **NCAAF data job:** two seasons (~2,900 requests, ~15 min), then 4 days plus the coming boards every 6 h. Out of season (after mid-January) `ready()` hides it.
- **Model jobs now skip the deep pass when a sport's store is already current** (its `ready()`), so a redeploy only refreshes instead of re-walking seasons.
- **Tests:** 218 pass, including `test_ncaaf` (33).

## Entry 111 — Dota 2 model live on Kills Maps 1-2 (operator 2026-11-24, FREEZE_LOG 107's program)

Built and backtested by a worktree agent (mirroring `esports/cs2`), reviewed, merged and wired here. Full report: `analysis/dota2_backtest/report.md`.

**The model (`dota2-2026.11.24-v1`).** Per game, kills follow a negative binomial with mean = level × A(position, result) × (minutes/34)^β × exp(κ·mean team rating) × opponent factor × frailty.
- **Win/loss split:** winners kill 1.5–1.95× more per minute.
- **Non-linear length per position.** A carry on a loss grows ~min^1.6–1.9; a position 5 on a win barely grows.
- **Position 1–5** from GPM order, refined by lane; the player's mode over his last 30 games.
- **Strength:** a walk-forward game Elo.
- **Series correlation:** BO3s end 2-0 58.7% of the time against 51.8% if independent. Each series draws its own win chance (logit-normal), widening the maps 1-2 sum — the independence that sank CS2's maps 1-2.
- **Duration:** from the Elo edge, the teams' level and tempo; deciders run longer.
- **Map 3:** priced given that it is played.
- **Heroes:** not used (unknown before the draft).
- The fair line is the median; confidence uses the season-line calibration (the most conservative map).

**Backtest** (OpenDota: 21,813 games, 209,270 player-games, 10,360 series over 13 months; development period 01-20→09-28, then two later splits):
- **Kills Maps 1-2 passes everywhere:** the full window, the 09-29→10-27 split and the held-out 10-27→11-24, at all three line rules.
  - Full window (n 16,199): MAE 4.091 against 4.263 (L10) and 4.190 (season).
  - Full window hit, model against the L10 lean: 59.6/52.1 (L10 line), 57.4/50.1 (blend), 58.0/53.6 (season).
  - Calibration slopes 0.92 / 0.89 / 0.94.
  - Held-out hit 60.1/51.1, 55.2/47.9 and 55.6/50.7, with slopes 0.92 / 1.11 / 1.10.
  - It beats always-UNDER: the model leans OVER 15–46% of the time.
- **Held:** Assists, Deaths and Kills Map 3. They win on hit rate in every period but fail calibration in single months; the held-out Assists slope was 0.70 / 0.94 / 0.52. They get a structural fix (a short-window level correction for meta shifts) before re-test.
- **Disclosed by the agent:**
  - Development-period figures are optimistic.
  - Rows share series, so single months are noisy.
  - A harness bug was fixed after the final run (the production calibration map had been fitted on 28 days, not the chosen window); no table changed.
- **Real book lines not graded:** the harness has no `book_line_moves` reader. Dota lines are captured since 11/23 (the poller covers dota2). Owed.

**Sanity on today's real Dota 2 board** (local store copy): ready; 8 of 9 Kills Maps 1-2 rows priced in 3.6 s (context build included).
- Curated inputs read cleanly ("Position 2 (mid)", "Kills per game on a win 11.3", "Team win chance per game 42.2%", "Chance of a map 3 39.9%").
- Two players (86 and Kiseki) shared a median of 15.25 by coincidence (means 16.18 and 16.27).

**Wiring.**
- `REGISTRY["dota2"]` → `esports.dota2.service`; `LIVE_DEFAULT["dota2"]`.
- The model data job: `backfill.run(days=400)` once (~100 OpenDota calls; the package batches by match id and keeps its own daily cap under the free tier's 3,000/day), then 3 days every 6 h.
- The `dota2_shadow` table exists but nothing logs or grades it yet. That is the follow-up for Dota 2's live record (the `esports/jobs.py` pattern).
- **Tests:** 259 pass, including `test_esports_dota2` (41).
- **16:33.** The NCAAB deep backfill finished in production: 7,572 games in 2,054 s, 0 failed. NCAAB turned ready and joined the catalog; the feed showed 400 of 400 NCAAB rows with our number.
- **Backend `4eef7c0e` (16:33).** NCAAF (FREEZE_LOG 110) and Dota 2 (FREEZE_LOG 111) went out, and `BOOKS_POLL_SPORTS` (now including `cbb,cfb`) took effect. Their deep backfills run after boot; NHL and NCAAB, already current, only refresh.
- **17:00. NCAAF turned ready:** its deep backfill stored 1,780 games in 775 s with 0 failed, and the feed shows 122 of 400 NCAAF rows with our number (Rush Yards 99, Rush+Rec 23). NHL and NCAAB only refreshed, as designed.
- **Dota 2 did not turn ready: a Postgres-only bug.**
  - OpenDota match ids (~8.6e9) overflow Postgres `INTEGER` (int4). Every production game insert failed; the log showed "dota2 store upsert games failed … autoflush", and the tables held 0 games, 131 leagues and 5,790 players.
  - The backtest ran on SQLite, whose integers are 64-bit, so it never showed.
  - **Fix:** match, account and player ids are `BigInteger`. `store.init` widens the columns the first deploy created in place (`ALTER … TYPE BIGINT`, lossless; checked before applying, a no-op afterwards). A test pins the types.
  - The other new stores are within int4: NHL game ids ~2.03e9; ESPN ids ~4e8.
- **Model jobs now keep each package's whole report** (Dota 2's names its own counters) **and re-run the resumable deep pass for a sport that is still not ready,** instead of only the 3-day refresh.
- **Backend `d2b75d13` (17:03).**
- **17:25. Dota 2 turned ready.**
  - The deep backfill after the fix: 21,710 games listed, 0 list errors, 84 player calls, 208,240 player rows, 20,824 games loaded, 10,310 series rebuilt, 495 s.
  - The catalog now lists CS2, NHL, NCAAB, NCAAF and Dota 2.
  - The Dota feed shows our number on 8 of its 9 Kills Maps 1-2 rows (18 rows on the board).

## Entry 112 — LoL model built, NOT live: Leaguepedia's licence needs the operator's word (2026-11-24)

Built and backtested by a worktree agent (`backend/esports/lol/`, `lol-2026.11.24-v1`; report `analysis/lol_backtest/report.md`). It is merged **inert**: not in `LIVE_DEFAULT`, no data job.

**Why it is not live.**
- **bo3.gg has no per-player LoL stats.** It lists 14,922 finished LoL matches, but `parsed_status=done` returns 0 and the Worlds 2026 final has `games: []`.
- **The model is built on Leaguepedia's Cargo API, licensed CC BY-SA 3.0.** Showing members numbers derived from it, and its per-game values in the player log, needs attribution and may carry share-alike obligations.
- Match Charting data was removed for licensing once (memory: `match-charting-playstyle-data`). So this waits for the operator.
- **No rush:** books post no LoL lines in the off-season (0 on 11/24), and `ready()` turns false from 11/25 until the January season.

**The model:**
- Dota 2's structure: per-game NB with position read from Leaguepedia's recorded role, a win/loss split, a non-linear game length, a kill-tempo level-of-play term, a walk-forward game Elo plus per-league offsets, series correlation, map 3 priced given it is played, and a season-line calibration.
- The CS2/Dota opponent factor was dropped: it hurt MAE on every market at internationals.

**Backtest** (tier 1, 2024-06 → 2026-11: 7,652 games, 76,520 player-games, 3,326 series; Leaguepedia at about 250 queries per hour anonymous):
- **Strict passes** (all three line rules, full window and both out-of-sample splits): Assists Maps 1-2 and Kills Map 3.
- **Pass at the season line but miss the slope band in one cell:** Kills Maps 1-2, Deaths Maps 1-2, Kills Map 1.
- Full window at the L10 line, model against the L10 lean:

  | market | hit | MAE (model / L10) |
  |---|---|---|
  | Kills Maps 1-2 | 61.5% / 54.5% | 2.606 / 2.759 |
  | Assists Maps 1-2 | 61.4% / 51.5% | 4.970 / 5.283 |
  | Deaths Maps 1-2 | 60.2% / 51.2% | — |
  | Kills Map 3 | 61.8% / 57.8% | — |
  | Kills Map 1 | 61.4% / 57.1% | — |
- **The kills markets lean UNDER on 68–88% of rows.** Against always-UNDER the margin is +4.5 to +5.5 for Kills Maps 1-2 but only +0.7 to +3.0 for Map 3.

**Owed if the operator approves the source:**
- Attribution on the surfaces that show it.
- The data job: a one-time backfill of ~250 queries (~1 h), then 3 days every 6 h; never two at once.
- The live-market choice: the strict two, or the season-line passes too.
- Tests: 307 pass with LoL merged.

## Entry 113 — Valorant model built, NOT shown: no market cleared the strict bar; real-line grading starts (2026-11-24)

Built and backtested by a worktree agent (`backend/esports/val/`, `val-2026.11.24-v1`; report `analysis/val_backtest/report.md`).

**Data:** bo3.gg's Valorant lives under `/vlr/` paths (`/vlr/stats/matches/{id}/players_stats`: every map, all ten players, kills/deaths/assists/ACS/ADR/agent/role; `/vlr/stats/matches/{id}/lineup`), not CS2's.
- 3,273 matches, 7,896 maps and 68,876 player-maps (2025-11-15 → 2026-11-24).
- About 4,700 calls with none blocked and no challenge.
- The agent disclosed running two backfill processes over disjoint windows, each paced at 1.0 s.

**The model:**
- Valorant's own scorelines: first to 13, then win-by-two overtime with no cap.
- Kills counted per won and lost round, by the agent role bo3 reports (duelist 1.14 / 0.38 per won / lost round … initiator 0.87 / 0.40).
- Level shrunk toward the role's average.
- Walk-forward map Elo; a series-strength draw (BO3s end 2-0 59.9% of the time against 53.3% if independent); a per-map closeness draw (without it, 15% stomps against 26% observed).
- NB plus a shared player frailty.
- CS2's opponent factor was dropped because it double-counted the opponent: the maps 1-2 raw calibration slope went from 0.54 to 0.87.

**Backtest:** both markets beat the L10 average on MAE, the L10 lean on hit rate (+7 to +9 points over the full window; 4–14 points late) and the L10 rate on Brier, in every period at every line rule. Neither passes the calibration slope at all three line rules:

| market | L10 line slope (full / split / holdout) | blend line | season line | result |
|---|---|---|---|---|
| Kills Maps 1-2 | 0.98 / 1.73 / 0.59 | 0.97 / 1.49 / 0.92 | 0.97 / 1.19 / 0.92 | passes at the season line only |
| Kills Map 1 | — | — | — | passes at the L10 line only (not posted by any book) |

- In the November holdout at the L10 line, Kills Maps 1-2 only tied always-OVER (53.7 vs 53.4).

**Decision:**
- **Held**, under the same strict rule as CS2's maps 1-2 and NCAAF's QB markets. Picking the passing line rule after the fact would be post hoc.
- **The store stays current** (model data job: 400 days once, then 3 days every 6 h).
- **Every Underdog Valorant line is projected and logged** to `val_shadow` every 30 minutes and graded after each refresh (`service.run_shadow` / `grade_pending`, now scheduled by `model_jobs`).
- **Revisit at ~300 graded real lines:** ship Kills Maps 1-2 if it beats the L10 lean there with calibration in band.

**Name join on 11/24's real Underdog board:**
- 63 of 69 Kills Maps 1-2 names matched (91.3%), and 55 priced.
- Unmatched: a new roster (apanthe), ZachKappa and Vorwenn.

**Tests:** 355 pass.
- **Backend `d84ac8ef` (17:48).** At 17:58 all five live sports were live and ready, and the catalog listed CS2, NHL, NCAAB, NCAAF and Dota 2.
  - Feed rows with our number: NHL 206/400, NCAAB 400/400, CS2 116/202, NCAAF 126/400, Dota 2 8/18.
  - Valorant and LoL are not live (0 Valorant rows priced, as designed).
  - The Valorant data job's 400-day backfill runs behind them; its shadow logging starts once that store is current.

## Entry 114 — ATP Break Points Won by level: a rolling level calibration and the loser keeps the match level (`2026.11.24-bp-level`; operator 2026-11-24)

**Operator words (2026-11-24).** "its time to lock in on esports and challenger data for tennis / the last few boards for challenger seem to be cutting it close or completely wrong projections ... the main one being low challenger ranked players being compared to higher rasnked challenger players / its end of the year tennis so of course more volitile but we need to excel in this area to stand out when main tour is over for the year"; "use the 11/24 posted prizepick tennis plays as examples from today for testing". Standing rule for level work (Entry 50/51): "ship what wins live (no shadow) and report where it loses".

**What the boards showed.** Posted picks with both players ranked over 100 (ranks stored since 9/25): 31-43.
- Total Games 9-18 (OVERs).
- Break Points Won 16-16 (OVERs 8-13, of which underdog OVERs 2-7; UNDERs 8-3).
- Fantasy Score 2-4, Double Faults 0-3.
- Most of the "Challenger-level" BP picks were WTA 125s, not men's Challengers.

**What is wrong, measured (unselected).**
1. **Break Points Won, the ATP rate (src/bp_points), level gap.** On the walk-forward replay (2026, 36,120 returner records), actual / predicted breaks ran:
   - 0.83 when the returner's 365-day level is 0.6+ below the server's;
   - 0.97 at similar levels;
   - 1.10 when it is 0.6+ above (the same at Challenger and tour events);
   - 1.23 for servers with fewer than 60 return games of data.
   The factors are shrunk toward the all-level average, so a thin-data low-level opponent reads as average. This is the operator's hypothesis, at the rate.
2. **The mixture over-turns it.** After `bp_scenario_mixture` conditions on the (level-calibrated) win probability, at men's Challengers:
   - favourites came out slightly HIGH (actual / mixture 0.97-0.98);
   - underdogs ~12% LOW (1.12; n ≈ 5,200).
   The ATP table damps a loser's scale to 35% of its distance from 1. That damping is meant for matchup quality, but at Challengers most of the distance is the LEVEL (Challenger matches break ~16% more than tour matches for both players).
3. **The season.** At men's Challengers, actual / predicted breaks were 1.07-1.14 every September-January (2025-09 1.144, 10 1.103, 11 1.097, 2026-01 1.084; 2026-07..10 1.043-1.071) and 0.86-0.92 every February-June. The rate's population scale is all-time, so it cannot follow the end-of-year Challenger environment.
4. **Total Games is NOT a level problem.**
   - The raw combined hold Total Games feeds was 77.4% at men's Challengers against 76.9% actual (opponent-adjusted: 76.9%). That is ≤ 0.7 pp in any level-gap cell, about 0.1 games.
   - Its lean hits ~50% on every priced line at every level (tour 49.5%, Challenger 50.7%; 88% of Challenger leans OVER). It is the mean-against-the-median issue already open (the TG P(over) lean and dropping the +0.55 bias are separate operator decisions).
   - Not changed here.
5. **WTA 125 Break Points Won is miscalibrated on real lines.** On the live version's graded priced plays at 125 events (n=26) it said P(over) 0.486; the over-rate was 0.192. WTA tour is calibrated (0.494 v 0.487 across versions). See "Not changed".

**The change (ATP Break Points Won only).**
- **Rolling level calibration (`src/bp_points`).**
  - Each daily build also keeps every player's 365-day level (tour 2 / Challenger 1 / ITF 0, from the same matches the replay reads).
  - Per match-level band (the mean of the two players' levels: < 0.75, 0.75-1.25, 1.25-1.75, ≥ 1.75), it keeps breaks over the rate's own PRE-MATCH prediction for the 60 days before the build, shrunk with 200 pseudo-breaks.
  - `matchup()` multiplies the rate by its band's factor (best of three only) and returns the match level.
  - At the first v2 build (local corpus to 11/24) the factors are: ITF-heavy 1.045, Challenger 1.034, upper Challenger 0.988, tour 0.935.
- **Level split (`props.bp_scenario_mixture`, ATP table, best of three).**
  - The scale splits into the match level `ls = exp(0.1519 (2 − L))` (Poisson, 2024-07..2025-12 ATP replay records) and the matchup `m = scale / ls`.
  - win × scale; loss × ls (1 + 0.35 (m − 1)).
  - At level 2, ls = 1 and nothing moves.
- **Switches:** `BP_LEVEL_CAL=0` and `BP_LEVEL_SPLIT=0` restore each half. WTA, best of five and every other prop are byte-unchanged (tests). The cache key moves to `bp_points_v2`; v1 is read (uncalibrated, no split) until the first v2 build.

**Backtest — walk-forward replay, 2026 ATP best-of-three, calibrated win probability, trailing-10 lines** (live → this):

| cell | n | hit | Brier | log loss | mixture mean (actual) |
|---|---|---|---|---|---|
| all | 23,621 | 64.8 → 65.3% | 0.2173 → 0.2157 | 0.6232 → 0.6194 | 2.39 → 2.38 (2.43) |
| Challenger events | 17,753 | 64.0 → 64.6% | 0.2206 → 0.2188 | 0.6309 → 0.6267 | 2.47 → 2.48 (2.54) |
| tour events | 5,868 | 67.2 → 67.3% | 0.2074 → 0.2062 | 0.5999 → 0.5972 | 2.13 → 2.07 (2.12) |
| Challenger underdogs (p < 0.40) | 5,488 | 66.5 → 67.2% | 0.2117 → 0.2100 | 0.6121 → 0.6079 | 1.64 → 1.69 (1.93) |
| Challenger favourites (p > 0.60) | 6,175 | 64.9 → 65.6% | 0.2168 → 0.2144 | 0.6226 → 0.6170 | 3.28 → 3.23 (3.11) |

- Challengers improve in every month from July to October (Brier 0.2280 → 0.2267, 0.2250 → 0.2223, 0.2271 → 0.2225, 0.2131 → 0.2100).
- Robust: windows of 30 / 60 / 90 days and shrinkage of 100 / 200 / 400 all beat live in every cell above. 60 / 200 was chosen up front, not the best (30 days was marginally better).
- Each half alone was weaker: the calibration alone (Challenger Brier 0.2199), the split alone (0.2197).
- Rejected: the unused ATP elastic constants (Challenger Brier 0.2260 — fitted at tour level, they under-read Challenger favourites 2.66 v 3.11), and a refit of the scenario means on all levels with the level split (trained 2026 H1, it lost on H2: H1's breaks ran 17-20% below H2's, the season again).

**Real lines, split by model version** (every graded ATP BP priced play, selection-free, the live level rebuilt walk-forward through 11/24; same p, line and outcome; live → this):
- **Live `2026.11.03-bp-elastic`, n=36:** hit 69.4 → 75.0%, Brier 0.2169 → 0.2105, log loss 0.6249 → 0.6115, fair-line error −0.17 → −0.11, MAE 0.83 → 0.78.
- **`2026.10.26-fs-scenario`, n=23:** hit 60.9 → 69.6%, Brier 0.2330 → 0.2241, MAE 0.91 → 0.83.
- **Posted ATP BP on the live version, n=12:** hit 66.7 → 66.7%, Brier 0.2118 → 0.2000.
- Across every version (79 priced plays) the mean P(over) is 0.443 → 0.422, against an over-rate of 0.329.
- Three posted leans flip, all of them losses: Medvedev OVER 2.5, Berrettini OVER 1.5, Kukushkin OVER 0.5.

**Where it does not win / what is thin.**
- Only 2 graded priced plays were men's Challengers: PrizePicks rarely prices ATP Challenger BP before the Australian swing. The Challenger evidence is the 17,753-record replay.
- Tour-level BP moves DOWN (band ≥ 1.75 factor 0.935 at build). That matches the real lines (live P(over) 0.445 against a tour over-rate of 0.325) but means fewer tour BP OVERs.
- In the replay, Challenger favourites are still ~4% high and underdogs ~12% low after the change: the mixture's favourite/underdog spread remains too wide.

**Today's posted plays (examples, the live inputs read back).**
- **Schoolkate (#145) v Ellis (#408), BP UNDER 2.5, the ⭐ (lost, 3 breaks).**
  - Ellis's server factor was 0.69, an "elite server" read built largely on ITF M25 matches (Ellis: 21 ITF / 35 Challenger since 10/2025).
  - Live level 1.64, P(under) 64.2% → this change 60.2% (level 1.74, ×1.06 calibration; match level 0.96, loser scale ×1.171). Still an UNDER, less confident.
- **Dellavedova (#227) v Moriya (#440), BP UNDER 3.5.**
  - Dellavedova's ranking is mostly ITF: 102-24 at ITF against 10-17 at Challengers; his 365-day level is 0.18 against Moriya's 0.84.
  - P(under) 64.0% → 59.6%.
- **Shepp v Bouzige, Fantasy Score OVER 16.0** (FS is not touched by this change).

**Not changed (the operator's call).**
- **WTA Break Points Won** stays on the C1-C6 chain. The opponent-adjusted rate × the same calibration beat the chain on WTA 125 priced plays (live version, n=26: hit 53.8 → 61.5%, Brier 0.2448 → 0.2290), but it LOST on WTA's live version overall (n=66: hit 56.1 → 54.5%, Brier 0.2423 → 0.2499) and on tour-level WTA. A 125-only switch on 26 plays would not clear the bar. The level split inside the WTA elastic mixture tested worse everywhere.
- **The WTA 125 BP miscalibration** (P(over) 0.486 v 0.192) argues for keeping WTA 125 BP OVERs off the board. That is a population filter, so it needs the operator's word.
- **Total Games at Challengers:** the TG P(over) lean and the +0.55 bias are the open items; level is not the cause.

**Verification.**
- Production's `Replay` reproduces the backtest's calibration sums exactly per band (analysis 1.0448 / 1.03383 / 0.98817 / 0.93482 = production).
- 11 new tests (`tests/test_bp_level.py`); the backend suite is 663 tests, OK.
- Study scripts: `analysis/bp_level/` (README there).

## Entry 115 — Esports lock-in: CS2 v2 built and held DARK; Dota 2's real-line record wired; Dota 2 level correction not adopted (2026-11-24)

**Operator words (2026-11-24).** "its time to lock in on esports and challenger data for tennis". Built by a worktree agent (commit 04e570d, merged 62e16cf); reviewed, verified and wired here. Nothing members see changes.

**CS2 v2 (`cs2-2026.11.25-v2`) — DARK (`CS2_STRUCTURE` defaults to `v1`).**
- **What changed** (each on development-period evidence only, maps before 10-13):
  - kills per WON and per LOST round by role, normalised to the player's own won-round share (actual / expected 0.99-1.02 in every scoreline bucket; v1's map-level form 0.86-1.14);
  - the Elo map chance tau-scaled (over-confident Elo, tau ≈ 0.56-0.74; next-map log loss 0.6901 → 0.6859);
  - a series-strength draw (best-of-threes end 2-0 59.1% against 50.5% if independent);
  - a per-map closeness draw (stomps 24.2% modelled = 24.2% observed; v1 10%. v1's single round chance gave 23.0 rounds a map against 21.6, why v1 runs +6.8% high on Kills Map 1);
  - a tiny shared form term (variance 0.003);
  - no per-round opponent penalty (with it the Kills Maps 1-2 raw slope was 0.60, without 0.99).
- **The strict bar, calibrated slope, all / split2 / holdout.** MAE, hit and Brier beat the L10 baselines in every cell; only slopes fail:

| market | v2 | v1 (same harness) |
|---|---|---|
| Kills Map 1 | FAIL (L10 holdout 0.798) | PASS |
| Headshots Map 1 | PASS | PASS |
| Kills Maps 1-2 | FAIL (season 0.65 / 1.48) | FAIL |
| Headshots Maps 1-2 | FAIL (blend 0.76; season 0.67 / 1.26) | FAIL |

- Maps 1-2 now pass at the L10 line (Kills also at blend): raw full-window slope Kills 0.59 → 0.93, HS 0.64 → 0.83.
- v2 is better than v1 on MAE, Brier and log loss in all 36 cells and on hit in 31 (0.6-1.4 points worse in five holdout cells). On real lines (108 graded from 11/23, one day) both hit 65/108; the L10 lean hit 62/89.
- Under the bar v2 cannot replace v1 (one Kills Map 1 cell short by 0.002), so it is held. Switching is `CS2_STRUCTURE=v2`: it removes v1's +6.8% / +5.4% high bias, OVER leans fall from 53-59% to 33-38% of rows, and confidence goes through CALIB_V2.
- **Live v1 verified unchanged:** 160 projections (40 players × 4 markets) from f3c03eb's and 04e570d's code on the same store copy, 0 differences. The context build costs +0.8 s (1.7 → 2.5 s, once per 10 minutes) for v2's tau / series-sd refit.
- **Its real-line record starts now:** the esports job logs v2 beside v1 on every book line every 30 minutes (`model.run_shadow_v2`; cs2_shadow is unique per model version, never pooled). Shown nowhere.

**Dota 2 real-line record (wired).** `service.run_shadow` logs every Dota line (live and held markets) to `dota2_shadow` every 30 minutes, and `service.grade_pending` grades from the store after each refresh:
- the series nearest the book's start (−3 h / +12 h);
- Maps 1-2 once games 1-2 are stored;
- Map 3 off game 3, or VOID once a 2-0 series is complete;
- unknown series stay pending.

Both run from `src/model_jobs.py` (the Valorant pattern).

**Dota 2 level correction — tried, NOT adopted.** A league-wide trailing-28-day level multiplier: the past week's bias did not predict the next week's for kills, and on assists / deaths it brought no gain (assists MAE 7.873 → 7.886). Dota stays on v1. Kills Maps 1-2 still passes everywhere; Assists, Deaths and Kills Map 3 still fail. The failures are not level drift: single months already fail the slope range in development, the live market included (6 of 9 months at the L10 line).

**For the operator — the bar itself.** Single-period slope checks on ~150-230 matches are largely luck. Resampling whole matches:
- CS2 v2's failing 0.798 has a 5-95% range of 0.59-1.03; v1's passing 0.906 on the same cell has 0.64-1.21;
- the live Dota market's holdout cells land inside the bar only 55-60% of the time.

A pooled or interval-based test is the operator's call; the bar is unchanged.

**Tests:** 677 pass (CS2 57, Dota 2 46 among them).

## Entry 116 — Challenger v Challenger, detected by the players: its own Break Points Won calibration, in qualifying rounds too (`2026.11.24-bp-level`, same release as 114; operator 2026-11-24)

**Operator words (2026-11-24).** "i want challenger vs challenger matches for end of the year to be calibrated specifically for challenger vs challenger matchups when detected even during qualifying rounds for main tour tournaments".

**Detection (by the players, never the event).** A match is CHALLENGER v CHALLENGER when both players' 365-day level is below 1.5 with at least 5 matches each.
- The level is tour 2 / Challenger 1 / ITF 0, read from EVERY completed result (the level-calibrated Elo's source; 114's build read only matches with statistics).
- A qualifying round at a tour event between two Challenger-level players is one; a tour player against a local wildcard is not.
- On the graded priced plays since 10/18, 1,270 of 2,885 lines are C-v-C. Of those, 179 were at tour events (qualifying and the like); 193 lines at Challenger / 125 events were not C-v-C.
- The request cannot tell a tour event from a Challenger: it carries only the court string, and Challengers have qualifying rounds too. The players are the robust signal.

**ATP Break Points Won (changed, refining 114 before it ships).** The rolling 60-day calibration's cells are now:
- "cvc" for every C-v-C match;
- the mean-level band for every other match.

Walk-forward 2026 replay, ATP best of three, calibrated win probability, trailing-10 lines (live → this):

| cell | n | hit | Brier |
|---|---|---|---|
| all | 23,315 | 64.7 → 65.1% | 0.2175 → 0.2157 |
| C-v-C (by the players) | 17,050 | 63.7 → 64.3% | 0.2213 → 0.2194 |
| C-v-C at Challenger events | 15,536 | 63.6 → 64.2% | 0.2218 → 0.2197 |
| C-v-C at tour events (qualifying etc.) | 1,514 | 65.0 → 65.4% | 0.2161 → 0.2163 |
| not C-v-C at Challenger events | 1,925 | 65.7 → 66.3% | 0.2131 → 0.2118 |
| not C-v-C at tour events | 4,340 | 67.9 → 67.9% | 0.2044 → 0.2030 |
| C-v-C Aug-Oct (end of year) | 4,823 | 63.4 → 64.1% | 0.2233 → 0.2200 |

- Against 114's bands: equal or better everywhere (all 0.2159 → 0.2157; C-v-C 0.2196 → 0.2194), except C-v-C at tour events (0.2159 → 0.2163), which is within noise.
- **Known limit:** C-v-C at tour events still projects ~7% short in every variant (actual 2.49 v mixture 2.32). Their matches break like Challenger ones; the cause is not found. It needs an event flag the request does not carry.
- Factors at the first build (60 days to 11/24): C-v-C 1.037; tour player v sub-tour player (mean band 0.75-1.25) 1.077; band 1.25-1.75 0.968; tour v tour 0.935.
- Production's Replay reproduces the study's sums exactly per cell (C-v-C: 10,739 breaks / 10,353.21 predicted / 3,966 records).
- Today's posted plays are both detected C-v-C: Schoolkate v Ellis P(over 2.5) 0.378 → 0.406; Dellavedova v Moriya P(over 3.5) 0.384 → 0.415.

**Tried and NOT changed.**
- **An outcome-based C-v-C calibration for the other props** (Platt on P(over) for the mixture props, a gap-logistic for Total Games; fitted walk-forward on C-v-C priced plays of the same version, trailing 45 days, the calibration.py priors). On the live version:
  - Total Games n=639: lean hit 49.0 → 44.0%.
  - Fantasy Score n=75: 52.0 → 49.3%, Brier 0.2461 → 0.2503.
  - Games won n=34: 41.2 → 47.1%.
  - Women's BP n=6.
  It fails the bar. Total Games at C-v-C has no edge to calibrate into: its lean is a coin (49% on 639 lines) and the posted C-v-C TG OVERs went 9-18. The honest options are the open TG decisions (lean by P(over); the +0.55 bias) or keeping C-v-C TG off the board — a population filter, the operator's word.
- **Women's Break Points Won, C-v-C only** (the opponent-adjusted rate × a WTA C-v-C cell, the live elastic mixture). On the live version (n=27, over-rate 0.296): chain hit 48.1% / Brier 0.2435 → 51.9% / 0.2572 (worse Brier). On 10.26 (n=8) it was better. Both bases say P(over) ≈ 0.51-0.53 against 0.30. Too few lines and inconsistent, so the chain stays. The WTA 125 guard remains the operator's call.

**Tests:** 14 in `tests/test_bp_level.py` (C-v-C cell rules, a tour-event qualifier detected as C-v-C, results without statistics counting for levels only); the backend suite is 680, OK. Scripts: `analysis/bp_level/` (bp_cvc_test.py, cvc_cal_test.py, realline_wta_cvc.py, verify_cvc.py).

## Entry 117 — CS2 on v2, the best-performing version (`cs2-2026.11.25-v2`); the release deployed (operator 2026-11-24)

**Operator words (2026-11-24).** "deploy, skip step 2, find a different fix for step 3 that keeps total games on the board, cs2 should be on the best performing version, what licensing would i need for LOL and ios 1.5 can go out".

**CS2.**
- `esports/cs2/service.py` now prices with v2 by default. `CS2_STRUCTURE=v1` restores v1.
- **Why v2 is the best performer:**
  - Against v1 on the same walk-forward harness (FREEZE_LOG 115), v2 is better on MAE, Brier and log loss in all 36 cells and on hit rate in 31.
  - It removes v1's +6.8% / +5.4% high bias on Kills / Headshots Map 1.
  - On the 108 real lines graded from 11/23 the two tie (65/108).
  - Under the strict bar v2 misses one Kills Map 1 cell by 0.002 where v1 passes. The operator chose the better performer; this entry records that.
- **Live markets are unchanged:** Kills Map 1 and Headshots Map 1. Maps 1-2 stay held: they still fail at the season line under v2.
- **What members see:**
  - Projections drop (the high bias goes).
  - OVER leans fall from 53-59% of lines to 33-38%.
  - Confidence goes through CALIB_V2.
  - "What the model used" shows v2's labelled list.
- **v1 keeps a shadow record:** the esports job logs the structure that is not live (now v1) beside the live one every 30 minutes. cs2_shadow is unique per model version, never pooled. The 300-graded-line real-line re-read now compares v2 (live) against v1 and the L10 lean.

**Step 2 (the WTA 125 Break Points OVER guard): skipped**, by the operator's word.

**The deploy.**
- Tennis `2026.11.24-bp-level` (FREEZE_LOG 114 + 116).
- The esports wiring (FREEZE_LOG 115).
- CS2 v2 (this entry).

Its verification is recorded below once it is checked.

**Deploy verified (FREEZE_LOG 114-117), 2026-11-24 23:35 ET.**
- Railway deployment `d9c59f7e` SUCCESS.
- `bp_points` v2 built in production: 237,677 ATP results (levels), 65,327 with statistics, 6,634 players with a level.
- Calibration factors at the build: Challenger v Challenger 1.051; tour v sub-tour (mean band 0.75-1.25) 1.088; ITF-heavy band 1.060; band 1.25-1.75 0.988; tour v tour 0.953.
- Schoolkate v Ellis and Dellavedova v Moriya are both detected Challenger v Challenger; their levels move 1.64 → 1.73 and 2.47 → 2.60.
- CS2 serves `cs2-2026.11.25-v2`.
- iOS 1.5 (build 22) submitted for App Review: submission `82ad5d8d-1668-4959-a8da-96fd8a346dff`, WAITING_FOR_REVIEW, release AFTER_APPROVAL. Version 1.5 created with What's New; 1.4's 6 + 6 screenshots carried over; review notes unchanged.

## Entry 118 — Total Games stays on the Board; the market is its only edge, so it is logged against the sharp books (forward test, operator 2026-11-24)

**Operator words (2026-11-24).** "find a different fix for step 3 that keeps total games on the board".

**Where Total Games is.**
- It is on the website / app Board: every line with our projection, lean and confidence (board_pricer → feed `_tennis_ours`).
- It has NOT been a posted pick since 2026-09-11 (`pick_of_day._POD_EXCLUDE_PROPS`: "the BOOK's line is a closer predictor than ours", out of sample 33-41).
- Underdog's TG picks ended in October with the Underdog tennis board. The Challenger 9-18 in the study above is those older posts.

**Every fix tested on the live version's 953 graded TG lines (walk-forward, per version): all 49-51%.**
- The mean-v-line lean (50.0%, OVER on 89%).
- No bias correction (49.4%).
- A median-aware P(over) from the model's own error distribution: 49.8% overall, per tour 48.8%, per tour × Challenger-v-Challenger 49.2%. Its P(side) ≥ 0.60 subset hits 50.8% (n=313), so its probabilities are overconfident (Brier 0.2579, worse than a coin).
- The players' recent match lengths (lean 50.3%), three-set shares and tiebreak rates: no pattern.
- Previous versions agree within noise.

**Why.** PrizePicks' Total Games line IS the sharp total. On 11/24's pending TG lines, 15 of 30 matched a Pinnacle match total (games board); on all 15 PrizePicks posted Pinnacle's number or half a game off it, at a Pinnacle no-vig P(over) of 0.47-0.52. Our projection sat above the line on every one: the three-set tail lifts a mean over the median line.

**The fix that keeps it on the Board: measure the market, not the mean.** `src/tg_market.py` (forward test, shown nowhere, nothing posted moves):
- Every 20 minutes it refreshes the tennis game lines (Pinnacle double-weighted, DraftKings, FanDuel, BetRivers no-vig at the consensus total).
- It stores, for every pending TG priced play starting within 36 h, the sharp total and the no-vig P(over) moved to PrizePicks' line (normal law, sd 4.5 games) under `tgsharp:{event}:{player}`. It is never written onto the priced-play row.
- Graded with the priced plays. The question it answers: when PrizePicks' line lags the sharp total, does the sharp side clear the 57.74% two-pick break-even?
- If it does at a usable volume, TG returns to the pick board on the sharp side, and the Board's TG chance becomes the sharp read beside our projection.
- `TG_SHARP_LOG=0` turns it off. Status: `GET /api/admin/tg_market`.

**Not changed (operator's call).** The Board's TG lean and confidence still come from the mean-v-line framework: OVER on ~89% of lines, shown at 60-80 against a 50% record. An honest display (~50%, balanced leans) is the open choice. It does not pass "hit rate better" (it ties), so it was not shipped without his word.

**Tests:** 3 (`tests/test_tg_market.py`); the backend suite passes. Probes: `analysis/bp_level/` (tg_fix_test.py, tg_feature_scan.py).

**Deployed 2026-11-24 23:26 ET** (Railway `c9135671`, SUCCESS). First logger run: 186 tennis games on the sharp board, 35 pending TG priced plays, 15 matched and logged under `tgsharp:`.

## Entry 119 — Women's Challenger v Challenger Break Points Won on the opponent-adjusted break rate (built DARK, `BP_WTA_CVC`; operator 2026-11-27)

**Operator words (2026-11-27).** "womens low tier challenger break points needs to be looked at and calibrated, these were all lines posted on the app not all of them are finished but they can be used as a reference". The reference was a four-pick entry from the WTA 125 in Buenos Aires: Erjavec OVER 4.5 (DNP), Lepchenko UNDER 3.5 (4 breaks by the third set), Maristany UNDER 5.5, Herrero Linana OVER 4.

**What the real lines show (graded WTA Break Points Won priced plays, each version on its own).**
- At WTA 125 events the live P(over) sits at 0.48-0.50 at every event while the results swing by event:
  - Colina (clay, `2026.11.03-bp-elastic`, n=17): 18% over, 3.24 breaks against a 4.41 line.
  - Buenos Aires (clay, `2026.11.24-bp-level`, n=10): 80% over, 6.40 breaks against a 4.50 line.
- Live hit rate at 125s: 44-52% per version.
- The confidence shown on these lines averages 68-71. The model's own P(side) is 59-64%, and the lines won 44-52%. Calibrated confidence remains the FREEZE_LOG 33 shadow program; this entry does not touch it.

**Diagnosis: the women's chain measures low-tier players against the TOUR.**
- The live WTA level is the C1-C6 chain (`props.project_break_points`; the WTA kept it in FREEZE_LOG 51). Its returner factor is `1 + 0.646 (career return games won / 32 - 1)`, and its forward factor reads the opponent's hold against 68% and "ranked outside 100" as weak.
- Both players' histories at a 125 were earned against 125/ITF-level opposition. The corpus has 125-level return games won at 39.3% (clay 41.9%) against 34.75% at tour level.
- So an average 125 returner reads about x1.15 and a good one up to the 1.35 cap, while the opponent's break points faced already reflect the same level.
- Replayed walk-forward on the stat corpus (2025-07..2026-11, women's Challenger v Challenger, 8,594 player-matches, Elo win probability):
  - Actual / the chain's mixture mean by its returner factor: 1.033 (< 1.00), 1.016, 0.980, **0.923 (>= 1.25)**.
  - The opponent-adjusted rate across the same groups: 0.958-1.029.
- On average the chain is only ~2% high at C-v-C (0.982); the fault is the SPREAD. Strong-looking low-tier returners are over-read and weak ones under-read.
- The replay matches the live inputs: on 118 posted WTA BP picks, the stored base correlates 0.77 with the replay. Recent C-v-C picks match closely, e.g. Zolotareva 5.93 v 6.00, Romero Gormaz 5.34 v 5.44, Trevisan 5.32 v 5.39.
- The opponent-adjusted rate (`src/bp_points`) is calibrated at women's C-v-C on its own: actual / predicted breaks 0.987 per return game, 1.011 per match through the mixture. By surface at WTA 125 events: hard 0.975, clay 1.039 per match. Between-event variation is ~4.7% (sd).

**The test (2026, walk-forward, women's C-v-C, 5,521 player-matches; the same Elo win probability and trailing-10 line for both).**

| | live chain (replayed) | opponent-adjusted |
|---|---|---|
| hit | 62.9% | **65.7%** |
| Brier | 0.2263 | **0.2177** |
| mean absolute error (breaks) | 1.702 | **1.649** |
| correlation with actual breaks | 0.276 | **0.379** |

- Ahead in all eleven months of 2026, on both hit and Brier.
- At WTA 125 events: 62.8 -> 64.7%. In tour-event qualifying: 63.1 -> 67.8%. Sep-Nov: 63.7 -> 66.2%.
- Mixed matches at WTA 125 events also favour it (61.0 -> 64.5%, n=882). They were not switched: not named, and detected by the players only.
- **Calibration.**
  - Pooled ECE 2026: live 0.016, opponent-adjusted 0.030. That pooled figure hides two live errors that cancel.
  - Favourite returners: 60.5% realised over; live 55.5%, adjusted 55.4% (the same shortfall in both).
  - Underdog returners: 45.5% realised; live 48.7% (high), adjusted **45.9%**.
  - 2025: pooled ECE live 0.024, adjusted 0.020.
  - So calibration is no worse where it can be compared fairly, and better for underdogs.
- **Tested and NOT adopted** (each fitted on 2025, scored on 2026):
  - The rolling 60-day calibration cell (hit 65.6%, Brier 0.2182).
  - An in-event conditions factor (65.8%, 0.2181).
  - A fixed factor (0.999).
  - The elastic mixture's level split (a = 0.05: 66.0%, 0.2165; ECE unchanged).
  - A x1.04 win-scenario factor for C-v-C favourites (65.9%, 0.2164; halves the favourite shortfall, ECE unchanged). This is the next candidate, one change at a time.
- **Real lines** (graded priced plays, C-v-C detected, per version): live v adjusted.
  - `2026.10.26-fs-scenario` n=8: hit 37.5 v 75.0%, Brier 0.2221 v 0.1900.
  - `2026.11.03-bp-elastic` n=28: hit 46.4 v 50.0%, Brier 0.2592 v 0.2639.
  - `2026.11.24-bp-level` n=8 (Buenos Aires): hit 37.5 v 37.5%, Brier 0.2810 v 0.3363.
  - Too few, and event-clustered, to decide anything. Buenos Aires is running +17% above the players' break records (Lepchenko v Costoulas 17 breaks in 34 games). That is conditions, and no level fix forecasts it; both models leaned UNDER on those lines.

**What was built (`src/bp_points`, switch `BP_WTA_CVC`, default OFF = DARK).**
- **Build.** While on, the build replays WTA rows too (`BUILD_TOURS`).
  - Women's players live in their own namespace (`"WTA:<id>"`). The source reuses 48 player ids across tours (e.g. ITF Women rows carrying an id also found in men's rows).
  - The calibration cells are the men's alone.
  - Verified on the real corpus through 11/27: the men's package (JR, JS, POP, LV, CAL, CAL_SUMS) is identical with and without the women's rows. Size 1.39 -> 2.62 MB; build ~2x.
- **matchup().** For `tour="WTA"` it returns the opponent-adjusted level only when both players' 365-day levels are below 1.5 with 5+ matches each (FREEZE_LOG 116's detection, so qualifying rounds count) and the match is best of three; no level calibration (`level_cal` 1.0). Every other WTA match returns None, so the chain stands.
- **Fallback.** A package built without the women (the first minutes after the switch is turned on) also leaves the chain. `_stale()` rebuilds at startup when the switch is on and the package lacks the WTA.
- **Unchanged.** `main.py` (comment only), the WTA elastic mixture, Player Total Games Won, every ATP number, and every other WTA match. With the switch off nothing moves at all.
- **Production code = research.** This week's Buenos Aires lines through production `matchup()` reproduce the study.
  - Lepchenko UNDER 3.5 (live P(over) 0.498, fair 3.0) reads OVER 0.586, fair 4.0.
  - Herrero Linana OVER 4: 0.608 -> 0.507.
  - Maristany UNDER 5.5 on 11/23 (posted at 87, P(over) 0.174) reads 0.453.

**Tests:** `tests/test_bp_wta_cvc.py` (10): off by default, the C-v-C read without the men's cells, every other women's match keeps the chain, the men's package and matchup identical, a shared id stays apart, the startup rebuild rule. Backend suite: 693 tests pass. Research scripts: `analysis/wta_cvc/`.

**Release: awaiting the operator's word.**
- Turning it on = `BP_WTA_CVC` default "1" plus a MODEL_VERSION bump (the record splits by version), deployed through `scripts/deploy.sh`.
- Under the one-model-release-per-sport-per-week rule (FREEZE_LOG 82), the earliest is 12/01 (the last tennis release was 11/24 23:11 ET), unless he says ship now.
- Rollback: `BP_WTA_CVC=0`.

**RELEASED 2026-11-27 16:12 ET** (operator: "ship it now", overriding the one-release-per-week rule; the last tennis release was 11/24). `BP_WTA_CVC` defaults on, MODEL_VERSION `2026.11.27-wta-cvc` (commit 52ebbaf), Railway `f11e516f` SUCCESS.
- **Package.** Rebuilt at startup with the women's rows by 16:15 ET (the `_stale()` rule): 121,498 matches with statistics, 412,980 results, 25,599 returners, 11,285 player levels.
- **Men's numbers.** The rate before calibration is unchanged: Alvarez Valdes v Nefve 0.2834 before and after.
  - The men's Challenger-v-Challenger cell read 1.0495 at the 06:30 build and 1.0491 at the 16:15 one. That is today's finished men's matches and a 60-day window ending ten hours later, not the women's rows, which the corpus check showed cannot reach the men's cells.
  - Cells 0, 1 and 3 are identical.
- **Production what-ifs** (`/api/prop/calculate`, nothing recorded):
  - Lepchenko v Samson: the adjusted level 4.03 against the chain's 4.38 (`bp_points.wta_cvc` true, cell cvc, no calibration).
  - Herrero Linana v Riera: 4.59 against the chain's 6.47.
  - Sierra v Monnet (mixed level): the chain, as designed.
  - Alvarez Valdes v Nefve (ATP): the men's path unchanged.
- **Record.** No Break Points Won line had been priced on the new version when checked (9 rows on it, none BP), so no row carries the chain from the minutes before the rebuild.
- **Rollback:** `BP_WTA_CVC=0` (set with `--skip-deploys`, then deploy) or `scripts/rollback.sh`.
- **Real-line read:** at ~300 graded women's C-v-C lines on `2026.11.27-wta-cvc`, against the earlier versions' records, never pooled.

---

## Entry 120 — PrizePicks goblins and demons priced on the Board, labelled, kept out of Discord (operator 2026-11-27)

**Operator words (2026-11-27, with a screenshot of the app's tennis Board).** "goblins and demons are being shown but not being priced they should always be priced signifying they're goblins or demons for all sports but should not populate boards posted in discord at this time". The screenshot shows Sweeny, Schoolkate and Jodar Break Points Won cards with "—" for the line and no price.

**What was wrong (live Board, 11/27 ~18:00 ET).**
- The books layer keeps a PrizePicks goblin (easier line, pays less) or demon (harder line, pays more) as an alternate of the PrizePicks entry; only a standard line is its main line.
- When PrizePicks lists only goblins/demons for a prop and no other book has a main line, the card's consensus line is None: it shows "—", and no model prices it (every sport's pricing reads the card's line).
- Cards like this, out of the cards members get:

  | Sport | Cards | Of these, "—" |
  |---|---|---|
  | Tennis | 33 | 7 |
  | NHL | 400 | 81 |
  | NFL | 400 | 7 |
  | NBA, NCAAB, NCAAF | 400 each | 0 (ranked below the 400 cut) |

- Across whole boards, goblin/demon lines: NBA ~7,900, NCAAF ~5,800, NFL ~4,200, NCAAB ~1,800, NHL ~1,300, tennis 11.
- Where another book sets the line, the PrizePicks goblins/demons appear only in the prop page's alternates, unpriced.

**The rule.** Goblins and demons are played MORE only (FREEZE_LOG 5: demons are "over-only by platform rule"; goblins are the same on PrizePicks). Their price is our chance of the OVER at their own line.

**What changed (display only; nothing recorded).**
- **Cards with no main line at any book** (`src/books/specials.py`, called from `feed.cards`):
  - **The line.** The card takes a PrizePicks goblin/demon line: the highest goblin, else the lowest demon. These are the lines nearest PrizePicks' own missing standard.
  - **The label.** It is named on the card ("Break Points Won · 👺 Goblin" / "· 😈 Demon"), and `kind`, `over_only` and `market_label_base` are set. The PrizePicks chip shows the line with "goblin"/"demon", which the app already prints.
  - **The price.** The card is priced by our model at that line.
  - **The same cards, in the same order of choice.** The feed's ranking and 400-card cut run first, as before; only the cards members already got gain a line and a price. The goblin/demon cards are listed first in the response, because the app names each market filter after the last card of that market.
- **What the card's price shows.**
  - The projection, always.
  - The lean, the confidence and the edge only when the model's side is the OVER. A demon the model has under shows its projection and no tag, so no card offers an unplayable UNDER as a play.
  - `over_chance` (the Board's chance of the over, read like every other line: confidence on the lean side, 1 − it on the other), `p_over` (the model's raw P(over)) and `model_lean` ride along.
- **The prop page** (`/api/books/prop`): `specials` lists every goblin/demon line of the prop with our price at its own line.
- **How each sport prices a line:**
  - **Tennis.** The board pricer's new goblin/demon pass. `live_board.live_specials` comes from the same PrizePicks request as the standard rows. Rows are priced after the standard pass, through the same endpoint function, with `priced_play=False`, into their own table `_priced_sp` (persisted under `board_pricer:specials:v1`). `BOARD_PRICER_SPECIALS=0` turns the pass off.
  - **NBA / NFL.** The model's `project()` at the line, with the schedule the backend holds and the injury report the Projections route shares (one schedule refresh at most per 30 minutes when none is held). Players listed Out/Doubtful and lines with no game are not priced, as on the bot's board. NFL confidence is board-identical (`_win_prob`). Results are memoised 20 minutes and shared through projshare like any website projection.
  - **NHL, NCAAB, NCAAF, CS2, Dota 2.** `sportmodels.price_board` at the line, live markets only.
  - Markets without a model (e.g. NBA steals/blocks, NHL goals, NCAAF anytime TD) show the line, the label and the hit rates, unpriced. These are the same markets that are unpriced at standard lines.
- **The website** (deployed with this entry) and **the app** (code in `mobile/src/revamp`, ships with the next build on the operator's word):
  - **On the Board:** a goblin/demon card reads OVER only. The side is fixed to over, Chance is our over chance and Edge is the projection against the line. The card shows "OVER ONLY" in place of the side switch, and the market filters keep the plain market name.
  - **On the prop page:** a "Goblins & demons · PrizePicks" list with each line's projection, the model's side and the over chance.
  - **The app today:** the current app (no release) shows the label, the line, the projection and, where the model likes the over, its lean and confidence.

**Isolation (operator: "should not populate boards posted in discord at this time").**
- **Discord code untouched.** No bot code changed. The bot parses its own PrizePicks boards and drops goblins/demons before anything is priced (`pick_of_day._parse_board`; `nba/lines.py`, `nfl/lines.py`, `mlb/lines.py`). It reads neither the Board feed, `live_board`, the board pricer nor `specials`.
- **Nothing recorded.** Nothing is written to the priced-play record, the bias correction, the NBA/NFL priced stores (`nbapp:`/`nflpp:`), the calibration or the books layer's line moves. The cached books board is never mutated; cards are copies.
- **Tennis is sacred.**
  - **Standard rows identical.** The standard tennis rows from a live PrizePicks board (11/27 18:40 ET) parsed by the committed `live_board` and the new one are identical: 9 rows. The same board carries 11 goblin/demon rows, the books layer's count.
  - **Standard pricing unchanged.** `price_row`'s defaults are the standard path unchanged: `priced_play=True`, `_priced`, no new fields; tested.

**Tests.** `tests/test_goblins_demons.py` (14) covers:
- the standard rows unchanged, the goblins/demons in their own list, and one request serving both;
- a goblin never a priced play and never in `_priced`, the standard row as before, and merge;
- the lines and the card line, the cached group never touched, and the over-only presentation;
- tennis read from the pricer, and a new sport priced at the goblin line;
- the prop page list, the "—" card becoming the priced goblin with hit windows at its line, and standard cards unchanged.

Backend suite: 707 pass. The website builds and lints; the app type-checks.

**RELEASED 2026-11-27** (operator: "push out everything").
- **Website** ~18:55 ET (Vercel `baseline-nq49axkec`). `baselineev.com` and `baselineev.vercel.app` repointed by hand; all three domains serve the same build, with the new strings in the revamp bundle.
- **Backend:**
  - `d90f9e01` 18:55 ET, between NBA waves.
  - `8cfda9af` 19:14. The first NBA/NFL prop pages after `d90f9e01` timed out: a cold NBA/NFL model ran inside the request (20-30 s limits) and cost the NFL prop page its card. NBA/NFL goblin/demon lines are now priced by ONE background worker and never in a request; the prop page waits up to 8 s for its own lines.
  - `8d2b0b7b` 19:20. **The chance shown is the model's own P(over) at the line.**
    - The first build read it off the shown confidence.
    - The NBA's confidence is sigmoid(k · logit p) with k ~0.18, fitted at the market's median. It made Kel'el Ware's demon 13.5 rebounds (projection 6.26, raw P(over) 0.06) a 38% over.
    - The tennis confidence is the edge-capped framework number, not a probability.
    - The OVER lean shows when that P(over) is at least 0.5.
- **iOS 1.5.1 build 23** (EAS `7bf7f345`, the app side; nothing else changed in `mobile/` since build 22): VALID on App Store Connect at 19:12. Submitted for App Review (`c8dab53f-9ddf-48b2-93e2-d360b908bd6f`, WAITING_FOR_REVIEW, release AFTER_APPROVAL).
- **Production read on `8d2b0b7b`** (19:22-19:28 ET):
  - **Board pricer:** 11 goblin/demon rows priced (restored after the restart), 0 failed.
  - **Tennis Board:** 46 cards, 0 "—"; 7 goblin/demon cards, all priced with the model's own P(over).
    - Schoolkate Break Points Won 👺 2.5: projection 3.0, OVER 57.
    - Jodar Games Won 👺 12.5: 13.0, OVER 53.
    - Sweeny Break Points Won 👺 2.5: 2.0, over 44%, so no lean shown.
    - The demons: 29-39% over.
  - **NHL:** 115 goblin/demon cards in the 400, all priced, 98 showing the over (mostly Shots goblins).
    - Goblins sit above the standard lines on Chance. On `d90f9e01`, 17 of the top 20 were goblins (conf median 63 against 56).
    - That is a ranking question for the operator: a goblin pays less, so a higher chance is not a better play.
  - **NFL:** Tre' Harris Receptions 👺 1.5 is priced: 2.64, OVER 59. Its prop page lists the demons at 2.5 (46%), 3.5 (35%) and 5.5 (18%).
  - **NBA:** no goblin/demon card in the 400 (ranked below the cut, as before). Kel'el Ware Rebounds prop page: goblins 4.5 / 5.5 / 6.5 at 69 / 58 / 48% over, demons 9.5 / 13.5 at 23 / 6%.
  - **Discord:** nothing posted or recorded changed. The bot's 18:53 ET NBA read still logs "skipped 6888 non-standard (demon/goblin) line(s)".
- **The app until 1.5.1 is approved:** a market with ONLY goblin/demon cards names its filter after the last of them (tennis Games Won reads "Games Won · 😈 Demon" and also holds goblins). The website and 1.5.1 use `market_label_base`.
- **Machine note:** Node v24.15.0 here cannot inflate vercel.com's gzip ("invalid literal/lengths set"; Python decodes the same bytes). The Vercel and EAS CLIs ran with `NODE_OPTIONS=--require scripts/node-identity-encoding.cjs`.

## Entry 121 — Subscribing in the iPhone app needs no account (App Review rejection of 1.5.1, guideline 5.1.1(v); 2026-11-30)

**Operator words (2026-11-30, with a screenshot of App Review's message).** "1.5.1 review issue". Apple's message, guideline 5.1.1(v) (Legal - Data Collection and Storage): "We noticed that the app requires users to register with personal information to purchase In-App Purchase products that are not account based. ... please revise the app to not require users to register before purchasing In-App Purchase products that are not account based. You may explain to the user that registering will enable them to access the purchased content from any of their supported devices and provide them a way to register at any time". It also says forcing registration to make a subscription available on all of a user's devices is "not appropriate". 1.5.1 = the goblins/demons release (Entry 120), submission `c8dab53f`, now UNRESOLVED_ISSUES; version 1.5.1 REJECTED.

**What was wrong.** Since 2026-10-27 the Subscribe card sent a signed-out tap to sign-in first ("the membership belongs to your Baseline account"; operator then: "Sign in, then straight to Apple"), and the review notes said "a sign-in comes before the purchase". Earlier reviewers passed it; this one did not.

**What changed.**
- **Backend (deploy `f62ce156`, 2026-11-30 13:12 ET, commit `51c47ef`).**
  - `POST /api/iap/apple/claim` (public; 30 per address per 10 minutes): the Apple-signed StoreKit 2 transactions of a purchase or a Restore Purchases made with no session are verified (the same certificate-chain check) and recorded with no member link (`apple_iap.claim`). The purchase that grants access now is named, and the answer is a session for the purchase itself: kind `"iap"`, subject = the original transaction id, no personal data. Nothing active: no session, reason `ended` / `not_verified`.
  - Its entitlement is the subscriptions row `apple:<id>` under has_access's own rule (`billing.row_access`, factored out of `has_access`): `discord_auth.access_for_purchase`, reported as `guest: true`, username "Apple purchase", never owner.
  - The new kind is handled wherever a session kind is: `/api/auth/me` and `/recheck` (`discord_auth.access_for_session`), the member gate, push, P/L and the preview clock (`iap:<id>`), `/api/iap/apple/verify`, the billing portal (the App Store), and account deletion (its push devices, P/L entries and preview clock go; Apple's billing row stays, so Restore Purchases still works; the note says the App Store subscription is not cancelled).
  - Signing in to an account later links the purchase as before: the app reports its purchases under the account through `/api/iap/apple/verify`, which writes the account onto the row (website and Discord role). A row already linked keeps its link (the upsert never blanks one).
  - Tests: `tests/test_iap_no_account.py` (15); full suite 723 OK.
  - Checked live: the claim route answers a fake transaction with `not_verified` (200); an `iap` session for a purchase that doesn't exist reads `authenticated, not active, guest, "Apple purchase"` on `/api/auth/me` and `/recheck`, gets 403 "membership required" on a member route, and the portal sends it to the App Store; signed-out `/api/auth/me` is unchanged. (That check also asked `/api/iap/apple/token` once, which left one cache entry for the made-up purchase; it expires on its own.)
- **App 1.5.1 build 25 (EAS `4c2c8d7b`; commits `e331b27`, `a79f933`; build 24 `9903efa7` was cancelled for the second commit).**
  - Signed out, "Start free trial" / "Subscribe monthly" opens Apple's sheet at once. The purchase signs the app in (`lib/iap.ts claimPurchases`) from the card, from AppleSync's app-wide listener (an unfinished transaction is delivered again next launch) and from Restore Purchases.
  - Signed in AS a purchase, a purchase, a restore and the once-per-launch report re-claim (a new subscription after an ended one becomes the sign-in).
  - An account stays optional, any time: the Account sheet offers a purchase sign-in "Create an account or sign in"; every sign-in that isn't a member yet first reports the Apple ID's purchases under the account (`syncOwned`), so a subscription bought here comes with it. AppleSync now reports once per launch AND per identity.
  - An ended purchase sign-in reads "Your subscription has ended" (subscribe again, or sign in).
  - Unchanged: the free preview still needs an account (operator ruling 2026-11-17, Entry 100); a signed-in purchase still carries the account's appAccountToken.
- **App Review notes** (3,998 → 3,984 characters): the header now explains the change ("NEW IN 1.5.1 ... buying no longer needs an account or any personal information ..."), and paragraph 3 makes Account B optional (to test buying while signed in). The demo-account passages were kept verbatim by the script (`launch/asc_release_151b.py`), never printed.

**Not changed, flagged.** The free 60-second preview still requires an account (Entry 100). It is a free sample of member content behind registration; a reviewer could raise 5.1.1(v) against it too. It stays until the operator rules otherwise.

**RESUBMITTED 2026-11-30 14:12 ET.**
- Build 25 was uploaded through EAS submission `b47cc939` and was VALID on App Store Connect at ~14:12 ET; it is also in TestFlight's internal group.
- Applied with `launch/asc_release_151b.py --submit`:
  - build 25 attached to 1.5.1;
  - What's New gained "Subscribe without an account ...";
  - the review notes were rewritten (3,984 characters, and the "a sign-in comes before the purchase" line is gone);
  - the rejected submission item was marked resolved;
  - the same submission `c8dab53f` was resubmitted.
- State: WAITING_FOR_REVIEW (submitted 19:12:52Z). Release stays AFTER_APPROVAL, so 1.5.1 goes live by itself on approval.
