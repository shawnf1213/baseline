# NBA, 2026-11-14/15: the three reads and the step-2 investigation

Operator 2026-11-14: "do steps 1-3" — (1) run the three pre-registered NBA reads,
(2) NBA: close the gap to the line, starting with the OVERs, (3) NFL rushing and
passing yards (separate folder, analysis/nfl_v3_rushpass).

Data: every priced NBA line, dumped read-only from the backend's Postgres
(`nbapp:` rows, 25,165, fetched 2026-11-15 04:54 ET through the public proxy in a
READ ONLY session); this season's game logs through 11/14 through the
production client and proxy (one GET); ESPN pre-game spreads and totals for the
174 games of 10/22-11/14 (`odds.json`). Every number below is per model version,
never pooled; projection error is read one row per player/prop/slate. Nothing
was posted, deployed or written anywhere but this folder and the scratchpad.

## Step 1 — the three reads (details: results.md, out_reads.txt)

**READ 1 (FREEZE_LOG 69, due 11/03), minutes.** Live (11.03) minutes MAE 4.42,
bias +0.40 (n 1,158 player-slates); with a listed-out teammate 4.63 (+0.60).
- The teammate minutes factor helps on every version: with − without −0.13
  [−0.19, −0.08] on 11.03, −0.12 on 10.31 and on 10.28.
- Blowout term: neutral (+0.001). Role trend: n 41, inconclusive.
- The back-to-back minutes cut makes minutes worse: +0.05 [−0.05, +0.15] on
  11.03, +0.22 [+0.05, +0.39] on 10.31, +0.15 on 10.28; in the 2024-25 / 2025-26
  replays players who play the second night play MORE minutes against the
  projection than on rest nights (1.090 vs 1.058, 1.082 vs 1.053), and their
  per-minute rates do not fall. See step 2 for why it still is not changed.
- As pre-registered ("vs the previous version's re-priced minutes") the read
  cannot be run: `minutes_prev` is the previous TAG's minutes and is stored on
  qualified rows only, so it isolates only the newest tag of each build (26 rows
  on 10.28: 5.13 vs 5.47). trend-last2, absences-this-season and role-prior
  cannot be separated from the stored rows.

**READ 2 (FREEZE_LOG 77, due 11/04), the league-wide teammate term. KEEP.**
On the live version, lines it moved 2%+: MAE with − without −0.078 [−0.114,
−0.040] (n 1,617; points −0.117, rebounds −0.040, assists −0.033, all CIs
below 0). Star-out lines: bias +0.65 without the term, +0.15 with it. On 10.28
points −0.140 [−0.267, −0.007]; on 10.31 neutral overall (assists +0.06
[−0.002, +0.122]). The term looks UNDER-sized (outcome slope on its factor
1.29-1.41 on 11.03), but a ×1.3 version only passes on 11.03 and 10.28 and
fails on 10.31 — not changed.

**READ 3 (FREEZE_LOG 78, due 11/14), position defence and head-to-head.**
- Position term: roughly neutral and tiny (moved 1%+ on 260 of 3,642 live
  lines; with − without −0.015 [−0.035, +0.002]; 10.31 +0.028 [−0.023,
  +0.084]). KEEP as is.
- H2H (shadow, weight 0): no signal on live lines — slope of the residual on
  log(shrunk H2H) −0.10 (SE 0.16), n 2,653 (pre-registered n ≥ 500); 10.31
  +0.26 (SE 0.29), n 760. STAYS AT WEIGHT 0. Post-hoc, meetings ≥ 5: slope
  +1.76 (SE 0.53), n 150 — below the n ≥ 500 bar and a cut chosen after
  looking; watch, re-read at n ≥ 500 deep-meeting lines.

**The pairing double count (owed before pairings apply).** No pairing has
priced a single line yet (0 of every 11.03 row through the 11/15 pricing): the
5-without / 10-with sample cannot be met before a player's ~15th game. It starts
about now. The replay is still owed; see "Open".

## Step 2 — the gap to the line and the OVERs (details: out_over.txt, out_terms.txt, out_fit.txt, out_variants.txt, out_team.txt, out_book*.txt)

**Where the gap is.** Live, one row per player/prop/slate (n 7,333): the line
is closer to the result than our projection on every prop (MAE 4.59 vs 4.70).
The outcome's distance from the line follows only 25% of our projection's
distance from it (slope 0.25, SE 0.05; points 0.14, rebounds 0.42, assists
0.44, fantasy 0.02, PRA 0.08, PR 0.03): most of our disagreement with the book
is noise, which is why the calibrated confidence sits near 52%.

**The OVERs.** Live: OVER leans 48.3%, UNDER 53.8% on every line — but among
lines that cleared the board, 53.5% vs 54.5%. The fair line is the median (live:
50.3% of results below it). OVER leans miss by more in the rate than in the
minutes (log parts −0.21 vs −0.04), the signature of regression on a noisy
lean; the books' lines run slightly above the median, which favours UNDERs on
every line. 10/31-11/02 (10.31 tag) was a cluster where everything ran high
(54.9% of results below the fair line; OVER 40%).

**What was tested, and why none ships (operator rule: better hit AND better error,
calibration not worse, on the same data).**
| candidate | history (3 seasons) | book lines 11.03 | book lines 10.31 |
|---|---|---|---|
| C: no b2b cut, minutes 0.80/3-game half-life, rates 10-game half-life | minutes and points better all 3 seasons (−0.02..−0.04 min, −0.01 pts) | hit +0.45, MAE −0.005 (CI incl. 0), Brier = | hit −1.4, MAE +0.009 |
| A: no b2b cut only | minutes better all 3 | MAE +0.002, hit +0.02 | worse |
| B: A + minutes 0.80/3 | minutes better all 3 | MAE −0.001, hit −0.06 | worse |
| E: A + rates 10-game half-life | points better all 3 | MAE +0.000, hit +0.17 | worse |
| asymmetric trend (follow rises, not falls) | worse than live all 3 | — | — |
| fitted weights for pace / defence / market / home (fit < 11/08) | — | test 11/08-14: hit −0.8, Brier worse | — |
| home split dropped (league baseline only) | — | train MAE −0.020 (sig.); test MAE +0.009, hit −0.4 | — |
| defence at half strength | — | test: MAE −0.005, hit −0.1 | — |
| teammate term ×1.3 | — | hit +0.41, MAE −0.005, Brier −0.0003 | hit −0.6, MAE +0.006 |

Everything is within noise on 2-3 weeks of book lines; nothing beats live on both
live-model blocks. **No NBA model release from step 2.** The structural facts
worth keeping:
- The back-to-back minutes cut is not supported by minutes or rates (replays), but
  removing it does not improve the stat projections on book lines.
- The player's own home/away split (60% weight) carries no measurable signal
  (fitted weight ~0 on every stat, all slates) but dropping it did not hold up
  out of sample.
- The recency constants (0.65 / half-life 5, hand-set) are near their optimum.

## Open
- Pairing double count: from about now a sample-met pairing multiplies its ratio
  onto a base that already carries the absence. The coherent form is the fitted
  term's own: factor = ratio / (1 − s + s × ratio), s = the base's weighted share
  of games without him. Needs a replay before it applies widely.
- Re-read H2H on n ≥ 500 lines with 5+ meetings.
- Per-prop calibration slopes (points/fantasy/PR carry far less than rebounds/
  assists) — a confidence change, not a projection change; not built.
