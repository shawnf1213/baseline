# Phase 2 — Signal 2, our own Elo, in shadow

FREEZE_LOG entry 17. Operator ruling 2026-10-14: compute overall and
surface-specific Elo for ATP and WTA ourselves from results we collect, with a
standard method and surface blending for small samples, including Challenger
and ITF players; never read Tennis Abstract's Elo pages; report the method,
starting values and history depth, and compare our top-20 to Tennis
Abstract's published lists without storing their data.

## The results corpus

| | |
|---|---|
| Source | Sofascore's per-category day schedule, the endpoint the slate already reads (`/category/{id}/scheduled-events/{date}`). Five categories: ATP (3), WTA (6), Challenger (72), ITF Men (785), ITF Women (213). The sport-level endpoint 404s on the working host. |
| What counts | Singles only (a "/" in either name, or sub-teams, is doubles). Finished with a winner: status 100 (ended), 92 (retired — played to a decision), 93 (defaulted). Walkovers (91), cancellations and postponements are not results. |
| Fields kept | event id, start time, day, category, tour pool (ATP or WTA — Challenger and ITF Men join ATP, ITF Women join WTA), tournament, round, surface from the client's own groundType resolver (same read the projections use), indoor flag, both player ids and names, winner, status, set counts, score. |
| Storage | `tennis_matches` (one row per result, immutable; a day is re-read only inside the 48-hour refresh window). |
| Fetching | Inside the backend process, through the throttled proxy client: a paced backfill (one request every ~2.5 s with jitter, never a burst, stops after 12 refusals in a row, resumable through per-day markers in the durable cache) and a daily refresh at 05:30 ET that re-reads the last two days for the five categories (10 requests) and replays the new results incrementally. Admin endpoints `GET/POST /api/admin/elo`. |
| Depth | 730 days back from 2026-10-13 (backfill started 2026-10-14 14:20 ET). One mid-October day carries about 770 finished singles results across the five categories. |

## The method

Standard tennis Elo, the FiveThirtyEight / Tennis Abstract family, with no
margin-of-victory term:

- expected score `E_a = 1 / (1 + 10^((R_b − R_a) / 400))`, update
  `R_a += K_a · (S_a − E_a)`;
- `K = 250 / (n + 5)^0.4` where `n` is that player's matches so far, so a
  debutant moves about 131 points on a result and a 200-match player about 25;
- everyone starts at 1500, whatever the tour or level — Challenger and ITF
  players are pulled to their level by results, with no level offset to tune;
- one overall rating from every match, and one rating per surface (Hard with
  indoor and outdoor together, Clay, Grass) from that surface's matches, each
  with its own K schedule;
- ATP and WTA are two independent pools in one pass.

Surface blending for small samples is applied at read time, never inside the
update: `R_used = w · R_surface + (1 − w) · R_overall` with
`w = n_surface / (n_surface + 20)`, so twenty matches on a surface puts a
player halfway between the two ratings and eighty puts them at 80 % surface.
Match win probability is the expected score between the two blended ratings.
A player with no match in the last 365 days is flagged inactive in the log.

## What the signal logs per pick (shadow, applied nowhere)

1. **Elo win probability as the model's share.** The posted blend is 70 %
   market / 30 % model (one book). The proposal keeps the market read and its
   weight exactly as posted and replaces only the model's share with the Elo
   win probability; where the posted number was model-only, the proposal is
   the Elo probability alone. Capped at ±8 points against the posted win
   probability, then the prop's own projector is re-run at that probability
   (same path as Signal 1), capped at ±8 % of the posted projection, with
   `projection_only`, `lean_only`, `p_over_only` and the raw ratings logged.
2. **Opponent strength.** The posted quality weighting ranks each opponent in
   the player's surface log by the official Sofascore rankings (1–500 per
   tour) and falls back to a tournament-tier weight for everyone else. The
   shadow fills those gaps with the opponent's Elo rank on the tour's active
   ladder (players with ten or more results and a match in the last year),
   recomputes the quality-weighted stats, and logs the match-rate lift and the
   weighted-stat differences beside the posted values. Logged only; the posted
   weighting is unchanged.

## The corpus as built (2026-10-14, backfill 14:20–18:12 ET)

| | |
|---|---|
| Fetches | 3,648 category-days, 2 refused, 3.9 hours at the 2.5-second pace |
| Unique results | 146,455 singles results, 2024-10-13 to 2026-10-14 (730 days) |
| By category | ATP 7,825 · WTA 7,795 · Challenger 22,035 · ITF Men 57,071 · ITF Women 51,729 |
| Players rated | 12,961 (ATP pool: ATP + Challenger + ITF Men; WTA pool: WTA + ITF Women) |
| Note on counts | A day page carries events from the neighbouring UTC days (the Challenger page for 10-12 held results dated 10-11, 10-12 and 10-13, and shared 72 event ids with the 10-13 page), so the per-fetch result count (309,951) double-counts; the upsert keys on event id and the 146,455 is the true corpus. |

## Sanity check against Tennis Abstract's published lists (read once, nothing stored)

| | ATP | WTA |
|---|---|---|
| TA top-20 also in our top-20 | 14 of 20 | 16 of 20 |
| Spearman rank correlation over the shared players | 0.67 (14) | 0.67 (16) |
| Our top three | Sinner 2420, Alcaraz 2293, Zverev 2243 (TA order: the same) | Gauff 2213, Rybakina 2208, Swiatek 2174 (TA: Sabalenka, Rybakina, Gauff) |
| TA top-20 we do not place in ours | Auger-Aliassime, Fonseca, Ruud (our #21), Tien, Nakashima, Mensik | Bencic, Eala, Mertens, Shnaider |
| Ours that TA does not have in its top-20 | Hurkacz #11, Gea #13, Droguet #15, Harris #18, Dietrich #19 (46 matches), Tsitsipas #20 | Oktiabreva #12, Liutova #15, Korneeva #17, Mboko #19 |

**What the misses say.** The main-tour core agrees: the top six ATP names
are the same six, the WTA top eleven are all within a few places. The
disagreements are lower-tier players we rate too high — Gea, Droguet, Harris
and Dietrich on the ATP side, Oktiabreva and Liutova on the WTA side — which
is the known Elo-pool effect of starting every Challenger and ITF player at
1500: a player who wins steadily against other 1500-starters climbs, and two
years of history holds too few cross-level matches to pull them back to
their level. Clay-only lists show it more strongly (the ATP clay top-20 has
nine Challenger and ITF regulars). Two remedies exist, neither applied
because the operator asked for the standard method: a longer history (the
backfill extends with one more `--days` run), or level-aware starting values
(for example 1500 / 1350 / 1200 for tour / Challenger / ITF), which is a
modelling choice to rule on. For the signal as logged, the surface blend and
the ±8-point cap bound what any single inflated rating can do.

## Calibration (operator ruling after the Phase 2 review, 2026-10-14)

Two fixes, both applied in `src/elo/seeding.py` and the rebuild:

1. **Level-aware starting ratings, fitted from our own data.** A flat-1500
   replay of the whole corpus is run first and read two ways: the median
   rating by official-rank band (1–5, 6–10, 11–20, 21–35, 36–50, 51–75,
   76–100, 101–150, 151–200, 201–300, 301–500) among currently ranked players
   with ten or more results, interpolated on log10(rank); and the median
   rating of each debut cohort — players whose first corpus event was at tour,
   Challenger or ITF level, per pool, with twenty or more results. The seeded
   replay then starts a first-seen player from the rank curve at their
   current official ranking when their debut is within the last 365 days (we
   hold no historical rankings, and a 2026 ranking must not seed a 2021
   debut), otherwise from the level seed of their first event, otherwise
   1500. The fitted table is stored with the ratings and reused by the daily
   incremental replay for newcomers.
2. **Five years of history.** The backfill extends to 1,825 days through the
   same paced, throttled path, run as one background job outside the
   2:30–3:30 PM ET window (started the evening of 2026-10-14, long after the
   3:00 PM board post and the 4:30 PM Underdog post), followed by the seeded
   full rebuild and the market comparison.

The market comparison (`src/elo/compare.py`) matches every posted pick of the
last two weeks that carries a de-vigged market win probability to its corpus
event by name and date, replays the corpus with the seeds and records each
target event's Elo expectation before its result is applied (no look-ahead
through the match), and reports the mean signed and absolute gap, the share
of matches within 5 and over 15 points, the correlation, the biggest
disagreements, and the Brier score and log loss of Elo against the market on
the known results.

### Calibration results (chain ran 2026-10-14 21:07 ET to 2026-10-15 03:04 ET)

| | |
|---|---|
| Fetches | 5,467 new category-days, 10 refused (never twelve in a row), 5.9 hours at the 2.5-second pace; 3,648 days already held were skipped |
| Corpus | 405,601 unique singles results, 2021-10-15 to 2026-10-15: ATP 19,929 · WTA 19,376 · Challenger 50,198 · ITF Men 168,186 · ITF Women 147,912 |
| Players rated | 21,850 after the seeded two-pass rebuild; the 05:30 ET daily refresh then replayed 53 new results with the same seeds |
| Fitted level seeds | ATP tour 1999 (142 players in the cohort) · WTA tour 1970 (199) · Challenger 1803 (399) · ITF men 1553 (3,480) · ITF women 1557 (2,849) |
| Fitted rank curve | ranks 1–5: 2449 · 6–10: 2350 · 11–20: 2297 · 21–35: 2215 · 36–50: 2169 · 51–75: 2112 · 76–100: 2094 · 101–150: 2054 · 151–200: 2015 · 201–300: 1967 · 301–500: 1870 |

**Tennis Abstract top-20 comparison, rerun on the seeded five-year ratings
(read once, nothing stored):**

| | ATP | WTA |
|---|---|---|
| TA top-20 also in our top-20 | 17 of 20 (was 14) | 18 of 20 (was 16) |
| Spearman over the shared players | 0.754 (was 0.67) | 0.849 (was 0.67) |
| Our top six | Sinner, Alcaraz, Zverev, Djokovic, Fils, Shelton — TA's order exactly | Rybakina, Sabalenka, Gauff, Swiatek, Pegula, Muchova (TA: Sabalenka, Rybakina, Gauff, Pegula, Swiatek, Noskova) |
| TA top-20 we do not place | Tien, Nakashima, Mensik | Eala, Mertens |
| Ours that TA does not place | Hurkacz #17, Draper #19, Korda #20 | Mboko #13, Vondrousova #20 |

Every Challenger and ITF name is gone from both top-20s; the misses on both
sides are now main-tour players a few places apart.

**Elo versus the de-vigged market on the last two weeks of posted picks:**

| | |
|---|---|
| Picks with a market win probability | 106; 77 matched to a corpus event by name and date (29 unmatched: name forms or the match outside the window), 63 distinct matches |
| Mean gap, Elo minus market, picked player | −1.4 points (Elo slightly less sure of the market favourite) |
| Mean absolute gap | 5.4 points per pick; 5.7 per match; median 3.6 |
| Within 5 points / over 15 points | 62 % / 4.8 % of matches |
| Correlation of the two probabilities | 0.93 |
| Brier score on the known results | Elo 0.152, market 0.165 (lower is better) |
| Log loss on the known results | Elo 0.472, market 0.497 |

Sixty-three matches is a small sample, so the scoring edge is suggestive, not
settled; the weekly evaluation keeps accumulating it. Biggest disagreements
(market vs Elo, picked player): Zverev v Djokovic 0.73 vs 0.54 (Zverev lost),
Yastremska v Kraus 0.72 vs 0.54 (lost), Safiullin v Hijikata 0.70 vs 0.54
(won), Bergs v Kopriva 0.72 vs 0.57 (won), Djokovic v Hurkacz 0.62 vs 0.77
(lost), Andreeva v Snigur 0.84 vs 0.70 (won), Bouzkova v Zheng 0.45 vs 0.31
(lost), Khachanov v Hurkacz 0.57 vs 0.43 (lost). Elo still sits in shadow.

## Verification

Local byte-identical check (production environment, OFF / OFF control / ON in
one process, every key diffed except `signals`) on eight board rows across all
five prop families: posted projection, lean and confidence identical in every
row; the Elo signal logged `missing: no Elo for either player` because the
ratings live only in the production database (its internal host is not
reachable from a local process). The Elo-present branch runs after the posted
numbers are final, on deep copies, and only builds the log; it was exercised
live after the deploy (below).

**Live rows after the deploy (2026-10-14, 18:20 ET, production, three live
calculate calls; posted numbers unchanged from the local runs):**

| Match | Prop, line | Posted | Elo (player / opponent, surface-blended) | Elo wp | Market read, weight | Shadow wp (Δ pts) | Signal-only projection | Lean |
|---|---|---|---|---|---|---|---|---|
| Muchova v Shnaider | Fantasy Score 13.0 | 12.5 UNDER 51 | 2093 (66 hard of 95) / 1967 (72 of 112) | 0.674 | 0.500, 0.7 | 0.5521 (+0.47) | 12.6 (+0.1) | UNDER |
| Brancaccio v Lazaro Garcia | Break Points Won 4.5 | 4.0 UNDER 56 | 1728 (9 hard of 64, blend 0.31) / 1805 (42 of 91) | 0.391 | 0.392, 0.7 | 0.3903 (+8.0, **capped**; proposed 0.392) | 4.32 (+0.32; uncapped 5.0), p_over 0.511 | OVER |
| Sakkari v Pohankova | Player Total Games Won 12.5 | 12.0 UNDER 25 | — | 0.529 | 0.682, 0.7 | 0.6361 (+1.6) | 11.4 (−0.6) | UNDER |

Opponent-strength log on the same rows: Muchova's stat-rich surface log went
from 91.4 % officially ranked to 100 % with Elo filling the rest, moving the
quality-weighted aces from 3.61 to 3.58 and break-point conversion from 40.1
to 39.9; Brancaccio's from 85.7 % to 100 % with every weighted stat within
0.04 of the posted value. On main-tour and WTA boards the official rankings
already cover almost every stat-rich opponent, so the Elo fill barely moves
the weighted stats; the gap it closes is on Challenger and ITF logs, where it
will show in the weekly evaluation. The signals block is about 3 KB per pick,
well under the bot's 24 KB storage cap.
