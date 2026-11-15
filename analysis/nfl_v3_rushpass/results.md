# NFL rushing / passing yards on v3, and the v4 candidate (2026-11-15)

## Verdict under the operator's rule: FAILS (by a tie on one data set). v4 is left gated off; v3 stays live.

The rule: ship only if hit rate is higher, projection error is lower, AND Brier and log loss are not worse. It is applied per data set, pooled across props, and never across versions.

| data set (ALL props) | n | hit v3 → v4 | MAE v3 → v4 | Brier v3 → v4 | log loss v3 → v4 | rule |
|---|---|---|---|---|---|---|
| proxy-2025 | 5601 | 0.6381 → 0.6376 (3,574 → 3,571) | 18.35 → 18.22 | 0.2207 → 0.2205 | 0.6322 → 0.6319 | **FAIL** (hit: −3 events) |
| proxy-2026 (wk 2-10) | 2711 | 0.632 → 0.633 | 18.59 → 18.43 | 0.2229 → 0.2215 | 0.6359 → 0.6326 | PASS |
| book-priced (wk 7-10, every graded priced line) | 1052 | 0.511 → 0.529 | 20.59 → 20.34 | 0.2565 → 0.2561 | 0.7072 → 0.7061 | PASS |
| book-early (wk 2-8, posted + board snapshots) | 274 | 0.533 → 0.547 | 25.47 → 25.39 | 0.2548 → 0.2545 | 0.7033 → 0.7027 | PASS |
| book-all | 1326 | 0.516 → 0.533 | 21.59 → 21.38 | 0.2562 → 0.2557 | 0.7064 → 0.7054 | PASS |

v4 is strictly walk-forward. Its table for 2025 events is fitted on 2023-24 only, and for 2026 on 2023-25.

v3 is scored with its shipped table and CAL. Those were fitted on 2024-26 v2 replays, so v3 has seen the proxy seasons.

Per prop is in `table_v3_v4.md`; every arm is in `score4_final.md`.

## What was structurally wrong, and the fix (v4 projection)

**The team-share normalisation moved every share all the way.** v3 scales each man's raw share by the factor that makes the rotation add up to the team total.

- When a starter is out, his backup's share is multiplied by up to 3x. On v3's graded rush OVER leans:
  - Devin Singletary: 4.5 trailing carries, 17.2 projected (f 2.94).
  - Tyler Allgeier: 10.0 trailing, 19.7 projected (f 2.60).
  - Rachaad White, Austin Ekeler and Corey Kiner had f 1.36-1.63.
- When a starter returns, everyone else is scaled down by the same proportion.

On the 2023-26 walk-forward with production's information, only part of the factor shows up:

- About 0.60 of the carry boost materialises (by season: 0.58 / 0.57 / 0.61 / 0.73).
- About 0.51 of the target boost materialises.
- Men scaled down take 6-9% MORE than projected.

Backs projected at 18+ carries got 0.89 of them; at 22+, 0.63. Their trailing usage was 16.4 carries, projected 19.7, actual 17.1.

Part of a vacated share goes outside the modelled rotation (call-ups, signings, fullbacks, the QB), and part of it is a returning man's ramp.

**Fix (`model2.NORM_PARTIAL`).** Each man's share = raw × (1 + a(f − 1)), with a = 0.55 for carries and 0.50 for targets.

- Least squares on 2023-24 gives 0.55 / 0.50, and the same on 2023-25.
- Projection error falls in all four seasons 2023-26 for rushing yards, receiving yards and receptions (`partial.py`).
- 2026 rushing bias goes from −2.98 to about −1.0. Calibration slopes move toward 1.
- Quarterback dropbacks keep v3's starter rule. Rates are untouched.

**Passing yards: no projection defect found, so nothing changed.**

- For projected starters, actual-on-projected slope is 0.96 ± 0.10 for yards and 0.92 ± 0.10 for attempts. Team dropbacks' log-slope is 0.90 ± 0.10.
- QB efficiency shrinkage is right: actual YPA on the shrunk own rate has slope 1.0.
- The live 42% (n 60) is within noise of the walk-forward. The pass-yard change in v4 is the probability table only.

**Yards-per-carry shrinkage (k 40 → 80-600) was tested and is not worth changing.** RB MAE is flat or worse. QB rushing improves only in slope (`shrink.py`).

## The probability layer

The **residual table was refitted** on v4's own walk-forward errors under production's information:

- the reconstructed report's rotation, participation weights and the part-way normalisation;
- v3's table came from the v2 replay that knew who played;
- 2023-26 weeks 2+, v3's band edges, 99 percentiles (`fit_dist4.py` → `backend/nfl/_ratios4.py`).

The **CAL refit was tested and NOT adopted.** CAL was refitted the same way v3's was, by logit (a, b) on out-of-sample proxy-line events:

- Fitted values: receiving (−0.08, 0.96), receptions (−0.06, 0.83), rush (0.02, 0.79), pass (0.07, 0.41).
- With it, the full refit fails the rule on every data set ("v4-calrefit" in `score4_final.md`). Book-all goes hit 0.516 → 0.512, Brier 0.2562 → 0.2574.
- The refit removes most of v3's negative receiver intercepts (−0.26 / −0.22) and roughly doubles OVER leans. Book-line OVERs hit 41-49% and UNDERs 53-55%.
- v4 therefore keeps v3's CAL (`dist2.CAL`).

**The "UNDER tilt" open item: the data says keep it.** On book lines the UNDER side wins. The model's own errors would not produce that push (it comes from v3's CAL intercepts, which book outcomes support in this sample).

**Book-line over-confidence remains, especially rushing, and v4 does not fix it.** v4's rushing confidence is worse: book-all rush Brier 0.2719 → 0.2771, ECE 0.12 → 0.21.

- A probability fitted on the model's own errors cannot know how much a BOOK line adds. Proxy lines (last-four mean) are much weaker than books.
- The existing market anchor (`conf_market`, K_MARKET 0.30, fitted on book lines, in shadow) brings book-all Brier from 0.2557 to 0.2494 for v4, and from 0.2562 to 0.2496 for v3, with the same leans.
- Whether to publish it is a product decision, not in this candidate.

## Rushing and passing specifically (book-all, v3 → v4)

- **Rushing:** n 213, hit 0.474 → 0.512, MAE 24.76 → 24.71, bias −1.42 → +0.45, but Brier 0.2719 → 0.2771.
- **Passing:** n 140, hit 0.529 → 0.543, MAE unchanged, Brier 0.2514 → 0.2526.
- **Receptions and receiving yards** improve on hit, MAE, Brier and log loss on book-all and book-priced, and on MAE / Brier / log loss everywhere. The exception is book-early receptions hit, 0.593 → 0.537, on n 54.

## Code (all gated: pricing AS v3 is v3 exactly; the live default stays v3)

- **`backend/nfl/versions.py`:** adds tag `2026.11.15-nfl-v4` (key `v4_share`). `_LIVE_DEFAULT` is unchanged. `ladder()` now stops at the live build, as its docstring said, so a held tag is not on the ladder.
- **`backend/nfl/model2.py`:**
  - adds `NORM_PARTIAL`, `project_team(partial=)`, `project(v4=)` (None asks the live pin) and the v4 flag in the team-cache signature;
  - `availability.v4` is set only on v4 rows;
  - partial=False is the old arithmetic. The v3 replay of 2026 (2,954 rows) is identical before and after the change.
- **`backend/nfl/props.py`:** passes `v4=versions.applies("v4_share", version)`.
- **`backend/nfl/dist2.py`:** `p_over(..., v4=False)`. v4 reads `_ratios4.RESID_TABLE` and keeps `CAL`.
- **`backend/nfl/_ratios4.py`:** new, generated, never hand-edited.
- **`backend/tests/test_nfl_v4.py`:** new, 7 tests covering the registry, normalisation on both paths, and v3 probability to the digit and v4's table with v3's CAL.

Suite: 222 unittest tests OK, plus `test_access_unblock` 7/7 through the no-pytest runner. Smoke: `smoke.py` prices 242 of 279 pending 11/15-16 lines as v3 and as v4.

To ship: `NFL_LIVE_VERSION=2026.11.15-nfl-v4` (or move `_LIVE_DEFAULT`), then deploy both services (projshare fingerprint).

## Open

- **proxy-2025 hit:** −3 events of 5,601 is what fails the rule. Everything else on that set improves.
- **Book-line over-confidence:** needs the market anchor or a book-line calibration. That is the operator's call.
- **2026 league rushing efficiency:** RB YPC is 4.12 against 4.36-4.40 in 2024-25. The fixed 4.30 prior and last season's games lag it. Rushing bias is still about −1 yd after the fix.
- **QB rushing:** over-projected in 2025 (−6.5 yds, n 96). Not changed.
- **`prep()` name-collision merge:** e.g. Byron Murphy II. Not touched.

Scripts: `harness.py` (v3 / v4 replays with components), `diag.py`, `team_diag.py`, `carries.py`, `norm.py`, `partial.py`, `shrink.py`, `table_check.py`, `fit_dist4.py`, `score4.py`, `smoke.py`.

Scratch outputs: `D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94\scratchpad\nfl4\`. That folder holds the cache refreshed through 2026 week 10 and the h3/h4 CSVs.
