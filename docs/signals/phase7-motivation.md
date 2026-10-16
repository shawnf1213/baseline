# Phase 7 — Signal 7, motivation and situation, in shadow

FREEZE_LOG entry 17. Shadow only: computed and logged with every tennis pick
as `signals.motivation`, applied nowhere. Apply switch
`SIGNAL_MOTIVATION_ENABLED` (off); as for every signal so far, no code path
applies a signal whatever the switch says.

Phase 0 spec: defending champion, home country, first match back after 30+
days, recent retirements, qualifier in the main draw; confidence only.
Points defended are skipped (operator ruling, 2026-10-14).

## Sources: nothing new is fetched

| Flag | Read from |
|---|---|
| Home country | The player's country against the venue table's country for the tournament, compared as ISO alpha-2 (the IOC code table the search already uses converts alpha-3). Nationality: the durable search cache first (the board resolves every player through search, and those rows carry the country), else one read of Sofascore's `/team/{id}` made by the paced prefetch job at 06:45 and 12:15 ET and cached forever. Never fetched at pick time; the event payload the moneyline read uses carries no country (checked 2026-10-16). |
| Defending champion | The results corpus: the Final of the same tournament (the venue row's Sofascore unique-tournament ids) played 300 to 430 days before this match, won by the player. |
| First match back | 30 or more days since the player's previous match, from the match history the projection fetched. |
| Recent retirement | A loss by retirement or default (Sofascore status 92 / 93) in the corpus within the last 30 days. |
| Qualifier in the main draw | Qualifying matches this week in the match history, and this match is not itself a qualifying match. |

Every flag is logged for both players with the fact behind it, or the
reason it is missing. Only the player's flags adjust anything.

## The signal

Confidence only. The sign follows the lean: a lean that needs the player to
perform (OVER on Aces, Break Points Won, Fantasy Score, Player Total Games
Won, Break Points Saved; UNDER on Double Faults) is performance-positive,
the opposite lean performance-negative; Total Games has no side and logs the
flags with no adjustment.

| Flag | Performance-positive lean | Performance-negative lean |
|---|---|---|
| Home country | +2 | −2 |
| Defending champion | +2 | −2 |
| First match back (30+ days) | −3 | 0 |
| Recent retirement | −4 | −2 |
| Qualifier in the main draw | +1 | 0 |

Declared and provisional. Summed, capped at ±6 confidence points (the
program cap, logged when it binds); `confidence_only` is the posted
confidence plus the capped sum, rounded as the posted number is. The
projection and lean are untouched. The weekly evaluation grades the signal
by the hit rate of the picks it would have marked up, down or left alone,
and counts how often each flag fired.

The combined preview (`signals.combined`, provisional) adds the capped
motivation points to its `confidence_only`.

## Verification

Filled in below after the local and live checks.
