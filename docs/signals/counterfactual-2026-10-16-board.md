# What the 10/16 card would have posted with the shadow signals wired in

Operator question, 2026-10-16: "what would the 10/16 board have posted if
these factors were wired in to the projections". Research only; nothing
posted, nothing written to the record.

## The board as posted (3:00 PM ET, 2026-10-15, PrizePicks)

The scan evaluated 34 candidates (8 failed evaluation, 6 Player Total Games
Won rows excluded as that prop is shadow-only) and 9 cleared the 60 floor:
Bouzas Maneiro BP 73 and FS 63, Chwalinska DF 73, Svitolina DF 72 / FS 62 /
BP 60, Jodar BP 72, Shnaider BP 67, Kartal BP 63. Per-player dedupe kept
Bouzas Maneiro's BP and Svitolina's DF; per-match dedupe dropped Kartal (same
match as Svitolina); the one-DF cap dropped Svitolina's DF. Break Points Won
has first refusal on the ⭐, so Bouzas Maneiro led over Chwalinska at the
same 73.

| # | Play | Posted |
|---|---|---|
| ⭐ | Bouzas Maneiro Break Points Won 5.5 | 6.0 OVER, 73 |
| 2 | Chwalinska Double Faults 1.5 | 2.1 OVER, 73 |
| 3 | Jodar Break Points Won 2.5 | 2.0 UNDER, 72 |
| 4 | Shnaider Break Points Won 4.5 | 6.0 OVER, 67 |

No 3x (only Jodar cleared the 70 leg bar; Chwalinska's Double Faults needs 80).

## Method

- Every candidate's signal-only projection and lean came from the backend's
  own log lines for that scan (the 14:45 ET warm computes the rows the 15:00
  board reads from cache; rows matched by the posted projection, so the
  Underdog warm's different lines at 15:00–15:06 were not mixed in).
- The selection was replayed through the bot's own `_rank_board`,
  `_promote_star` and `_select_slip` with those numbers swapped in, once per
  signal and once with the four projection moves added together.
- Confidence: no built signal adjusts it, and the edge cap is off, so it
  holds at the posted value — except Break Points Won, whose confidence is
  half P(side). For the three posted BP picks the stored blocks carry each
  signal's P(over), so their confidence was recomputed (half the change in
  P(side), everything else held; ±0.5 from the rounding of the stored value).
  P(side) was not logged for the other FS/BP candidates, so theirs hold.

## Result: the same four plays every way; the ⭐ changes under Elo

| | Market | Elo | Fatigue | Weather | All four added |
|---|---|---|---|---|---|
| Plays on the card | same 4 | same 4 | same 4 | same 4 | same 4 |
| Order | unchanged | Jodar, Chwalinska, Bouzas Maneiro, Shnaider | unchanged | Jodar and Bouzas Maneiro tie at 72; Jodar ahead on relative edge | Jodar, Chwalinska, Bouzas Maneiro, Shnaider |
| ⭐ | Bouzas Maneiro | **Jodar** | Bouzas Maneiro | Jodar, within rounding | **Jodar** |
| 3x | none | none | none | none | none |

Why Elo moves the star: on clay Elo has Bouzas Maneiro a 69 % favourite
against Hercog where the market read 75 % and the posted blend 82 %; the
capped −8 points took her BP P(over) from 0.656 to 0.614 and her confidence
from 73 to about 71. Jodar's UNDER gained (Elo had him 57 % against Ruud, not
64 %): confidence 72 to about 74. Break Points Won leads the card whenever
it is ⭐-eligible, so the higher-ranked BP play takes the star.

No candidate below the floor would have crossed it: the signals moved
projections on Bouzas Maneiro FS (20.5 → 19.6 under Elo), Svitolina FS (12.5
→ 13.5), Jodar FS, Knutson FS and Ferro FS, and flipped Kartal BP (4.0 → 3.68,
OVER → UNDER, under Elo), Knutson FS (Elo) and Jodar FS (fatigue) — none of
them on the card, and none with a confidence lift available from the logs.

Results so far (10/16 02:00 ET): Shnaider BP lost (1 break); the other three
play later today.

## Limits

- The composition rule for "all four" here is additive on the projection
  moves. From 2026-10-16 the backend logs the exact combination per pick
  (`signals.combined`, declared rule, not an operator ruling), so future
  comparisons do not need this approximation.
- Confidence for FS/BP candidates other than the posted three is held;
  a signal that moved P(side) on one of them could in principle lift it over
  the floor. Those rows sat at 51–63.
- Pressure (Signal 6) did not exist at that scan and is not in this table.
