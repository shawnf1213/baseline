# NBA rebuild — what shipped on 2026-10-16, with the evidence

Operator directive (2026-10-16): ship the NBA rebuild live, in priority
order, each piece deployed as soon as it is verified; every change under a
new NBA model version; every pick stores what the previous version would
have said. FREEZE_LOG entry 20 holds the record; this file holds the
verification detail the entry points to.

## Model versions in effect

| Tag | Change | Projection effect |
|---|---|---|
| `2026.10.12-fair-line` | published projection is the fair line (median) | base of the ladder |
| `2026.10.16-availability` | injury report re-read before every post; Out/Doubtful dropped; Questionable shown; rescan alerts | filter only |
| `2026.10.16-fixes` | back-to-back on the game's ET date; initials match; NBA.com id stored | rest state on evening tips |
| `2026.10.16-minutes` | minutes from role trend, restrictions, rest, blowout | minutes |
| `2026.10.16-market-context` | team implied total vs own scoring average | ±6 % on scoring stats |
| `2026.10.16-defence-per-poss` | defence ranked per 100 possessions | rank changes of up to 8 places |

Every qualified row is re-priced once per earlier tag (`versions.ladder()`),
and the pick's drivers carry `projection_by_version`; `projection_prev` is
the entry for the tag just before the current one.

## Three players, every input (PrizePicks research scan, 12:55 ET, 10/16 preseason slate)

Scans post nothing; the numbers are what the 3:00 PM rescan would have
priced on the same inputs.

### Tyrese Maxey — Points UNDER 14.5 (PHI, home vs the opponent on tonight's card)

| Input | Value |
|---|---|
| Minutes | 18.5 (usage blend 18.48; minutes model: no term fired — spread 4.5, no back-to-back, no role shift, not listed) |
| Market | team implied 115.0 (home, spread −4.5, total 225.5) vs 115.9 season average → ×0.996 |
| Defence | opponent allows 10.5 pts/g to guards, rank 6 of 30 per possession (rank 3 per game) → ×0.95 |
| Ladder | fair-line 10.08 · availability 10.08 · fixes 10.08 · minutes 10.08 · market 10.04 · defence 10.60 |
| Posted number | 10.60, lean UNDER, confidence 70 |

### Andrew Wiggins — PRA UNDER 19.5 (away, spread +2.5, total 234.5)

| Input | Value |
|---|---|
| Minutes | 16.8 (blend 16.84; no term fired) |
| Market | team implied 116.0 vs 120.9 season average → ×0.980 on points and threes, ×0.986 on assists, none on rebounds |
| Defence | opponent allows 10.6 pts/g to forwards, rank 3 of 30 per possession (rank 1 per game) → ×0.92 on the points component |
| Ladder | 10.95 · 10.95 · 10.95 · 10.95 · 10.79 · 10.41 |
| Posted number | 10.41, UNDER, confidence 70 |

### Derrick White — PRA UNDER 20.5 (away, spread +4.5, total 225.5)

| Input | Value |
|---|---|
| Minutes | 22.7 (blend 22.71; no term fired) |
| Market | team implied 110.5 vs 114.9 season average → ×0.981 |
| Defence | opponent allows 11.8 pts/g to guards, rank 18 of 30 per possession → ×1.00 (middle band) |
| Ladder | 14.64 · 14.64 · 14.64 · 14.64 · 14.44 · 14.15 |
| Posted number | 14.15, UNDER, confidence 70 |

## Scan-wide figures

| | Items 1–2 scan (12:15 ET) | Items 3/5/6 scan (12:55 ET) |
|---|---|---|
| Standard lines | 431 | 431 |
| Priced | 288 | 288 |
| Dropped Out/Doubtful | 0 (the 53 ruled-out players have no lines) | 0 |
| Questionable flags | 0 after the rest rule (78 before it) | 0 |
| Qualified | 51 | 53 |
| Ladder filled | 40 rows (projection_prev) | 40 rows (six tags each) |
| Rows that differ across versions | 0 (no back-to-back tonight) | 36 of 40 |
| Lean flips vs previous version | 0 | 0 |

Underdog carried 20 straight NBA lines, all for opening-night games, none
on tonight's slate — unchanged from before.

## Availability reading of the ESPN feed (131 entries, 2026-10-16)

| ESPN status | Rule | Count for the 10/16 slate |
|---|---|---|
| Out, return date after the slate (or none) | out | 23 |
| Out, return date reached | questionable (available if the detail is Rest) | 0 |
| Day-To-Day, return date after the slate | out | 30 |
| Day-To-Day, Rest, return date reached | available (a game he already sat) | 42 |
| Day-To-Day, injury, return date reached | questionable | 36 |

The first cut flagged 78 priced rows Questionable, 20 of them stars whose
entry was a rest day from an earlier exhibition (LeBron James, Luka Dončić,
Joel Embiid, Anthony Davis, Cooper Flagg…). The rest rule removed every one
of those; nothing on tonight's board is listed with an injury and a return
date of today.

## Item 4 — teammate history (scan 1:30 PM ET)

| | |
|---|---|
| Qualified rows with a listed-out teammate | 36 |
| History applied | 14 |
| Below sample, no adjustment (logged) | 22 |
| Rows differing somewhere along the ladder | 39 of 40 |
| Lean flips vs the previous version | 1 (Ryan Kalkbrenner Rebounds UNDER → OVER) |

| Player | Prop | Absent teammate(s) | Sample (games without / with, season) | Minutes × | Rate × | Projection |
|---|---|---|---|---|---|---|
| Deni Avdija | Points 17.5 | Shaedon Sharpe | 24 / 42, prior | 0.907 | pts 0.933 | 14.78 → 12.16 |
| Draymond Green | Rebounds 4.5 | Moody, Butler, Porzingis | 19/49, 34/34, 55/13, prior | 0.981 | reb 0.884 | 2.98 → 2.56 |
| Pascal Siakam | Rebs+Asts 9.5 | Nesmith, Furphy | 23/39, 29/33, prior | 0.935 | reb 1.072, ast 0.827 | 6.69 → 6.06 |
| Tyrese Maxey | PRA 20.5 | Simons (0 together), Bona (8/62), Hukporti (0 together) | Bona only | 1.015 | pts 1.015, reb 0.824 | 15.80 → 15.82 |
| Onyeka Okongwu | Rebs+Asts 8.5 | Veesaar (0 together), Gueye (4/70) | below sample | 1.000 | — | 5.83 → 5.82 |

## Item 7 — tracker rehearsal (1:45 PM ET, nothing posted or stored)

Seeded 131 listed players in the "far" phase (30-minute reads; first tip
7:00 PM ET). A second read with one synthetic change (Andrew Wiggins, a
posted PrizePicks play, set to Out) produced one change, one affected play
and the alert "Andrew Wiggins — Pts+Rebs+Asts 19.5 UNDER: his own status
AVAILABLE → OUT (illness)". The re-run refuses a number for a player the
report rules out. The lineup read on Heat at Magic five hours before tip
found no published lineup. Live from 1:51 PM ET.

## Item 8 — confidence (proposal; applied at 150 graded regular-season picks)

137 graded preseason picks: 60-64 hits 59 % (n=58), 70-74 hits 58 %
(n=79); PRA 18-24. Illustrative preseason fit: AUC 0.646, Brier 0.230;
coefficients evr −0.08, component total +0.55, combo −0.77, minutes cv
−1.03. Predicted 40-49 % → observed 42.9 % (n=42); predicted 60-69 % →
observed 66.3 % (n=92). The applied fit will be the regular-season one,
once 150 picks of the rebuilt engine have graded.

## Deploy timeline (ET)

| Time | Service | Build |
|---|---|---|
| 12:16 | backend | items 1–2 (columns migrated, 176 rows tagged) |
| 12:23 | bot live | items 1–2 (`2026.10.16-fixes`) |
| 13:03 / 13:09 | backend / bot live | items 3, 5, 6 (`2026.10.16-defence-per-poss`) |
| 13:28 / 13:35 | backend / bot live | item 4 (`2026.10.16-teammate-history`) |
| 13:41 / 13:51 | backend / bot live | item 7 tracker + Monday NBA section |
| 14:02 / 14:08 | backend / bot live | item 8 (`2026.10.16-confidence-fit`, gate closed) |
| 14:16 | Vercel | website footnote; apex and vercel.app aliases repointed |

The 3:00 PM rescan is the first NBA post under the rebuild; tonight's
twelve exhibitions are the tracker's first watched slate.

## Admin alerts

Channel `1560670930026627093` (`#admin-alert`), verified with one post at
12:18 ET; the bot's direct message to the application owner is the
fallback, verified with one DM at 12:05 ET. The rescan posts there when a
play posted earlier that day has a player now Out or Doubtful.

## Pinnacle

API documentation (2026-10-16): "access has been closed for the general
public since July 23rd, 2025"; by application to api@pinnacle.com with a
funded account; odds endpoints one request per two minutes per endpoint
per sport; no looping of `/odds`, `/fixture`, `/line`. The website terms
page returned 502 on two attempts. Not used; the ESPN spread and total on
the schedule row are.
