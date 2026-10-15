# Phase 3 — Signal 3, fatigue and schedule, in shadow

FREEZE_LOG entry 17. Shadow only: computed and logged with every tennis pick
as `signals.fatigue`, applied nowhere. Apply switch `SIGNAL_FATIGUE_ENABLED`
(off) / the durable override through `/api/admin/signals`.

## What it reads

Everything comes from the match history we already hold for both players
(`all_matches`: start timestamp, tournament, sets played, and two additive
fields kept at normalisation since this phase: minutes on court from the
event's per-set durations, and the round name) plus the venue table copied
from the bot (`src/venue_tz.py`, the same city → IANA zone lookup the board
uses). No new fetches.

| Component | Definition |
|---|---|
| Previous match | tournament, date, minutes, sets, round; hours since its start |
| Rest | days since the last match, start to start |
| Minutes last 72 h | minutes on court in matches started within 72 h of this match (a known zero when there was no match; unknown when a match in the window carries no duration) |
| Load last 7 days | matches and sets started within 7 days |
| Consecutive weeks | consecutive ISO weeks, ending with this one, with at least one match |
| Last week's depth | matches played in the previous ISO week |
| Qualifying this week | matches this week whose round or tournament says qualifying |
| Time zones crossed | hours between the previous tournament's venue zone and this one's, when the previous event was a different tournament within 10 days, with how many days ago the switch happened |
| Doubles this week | not available from the singles player id (Phase 0); logged as missing, never guessed |

## The proposal (provisional weights, shadow)

A fatigue score in [0, 1] per player from the components that are known,
weighted and renormalised over the known ones:

| Component | 0 at | 1 at | Weight |
|---|---|---|---|
| minutes last 72 h | ≤ 90 min | ≥ 300 min | 0.35 |
| rest | ≥ 2 days (0.5 at 1–2 days) | < 1 day | 0.25 |
| consecutive weeks | ≤ 2 | ≥ 5 | 0.15 |
| last week's depth | ≤ 2 matches | ≥ 5 matches | 0.10 |
| qualifying this week | none | any | 0.05 |
| travel | ≤ 3 h crossed, or more than 3 days ago | ≥ 9 h within 3 days | 0.10 |

The signal moves the win probability by −8 × (score_player − score_opponent)
points, capped at ±8 like every signal, and the prop's own projector is re-run
at that probability through the shared re-projection path (capped ±8 % of
the posted projection). The weights are declared, not fitted: the weekly
evaluation on logged picks is what decides whether and how they earn their
place, and the components are logged individually so they can be re-weighted
without re-collecting anything.

## Limits

- Minutes on court exist only where Sofascore published per-set durations;
  older ITF events often lack them, in which case the 72-hour minutes are
  logged as unknown and the score falls back to the other components.
- The scheduled start comes from the same next-event read as the moneyline;
  when that read fails the signal logs "no scheduled start time".
- Doubles are not covered.

## Verification (2026-10-14, 21:15 ET, production environment, local code)

OFF / OFF control / ON in one process, every response key diffed except
`signals`: posted projection, lean and confidence identical on all three rows
(the only other differences are the recency-weight float noise and, on the
Pohankova row, the opponent-hold cache warming between the two control runs,
both pre-existing).

| Match | Prop, line | Posted | Player: minutes 72 h, rest, weeks, last week | Opponent: same | Scores (player / opponent) | Shadow wp (Δ pts) | Signal-only projection |
|---|---|---|---|---|---|---|---|
| Muchova v Shnaider | Fantasy Score 13.0 | 12.5 UNDER 51 | 172 min, 0.92 d, 4 wks, 2 matches | 170 min, 0.91 d, 1 wk, 0 | 0.487 / 0.426 | 0.5426 (−0.49) | 12.3 UNDER |
| Pohankova v Sakkari | Break Points Won 2.5 | 4.0 OVER 62 | 247 min, 1.6 d, 1 wk, 0 | 225 min, 1.78 d, 4 wks, 1 | 0.429 / 0.451 | 0.3932 (+0.18) | 4.0 OVER, p_over 0.658 |
| Muchova v Shnaider | Total Games 21.5 | 22.1 OVER 61 | as above | as above | 0.487 / 0.426 | 0.5426 (−0.49) | 22.1 OVER |

Minutes on court were present for every match in the 72-hour windows here
(WTA 1000 events carry per-set durations); Beijing → Wuhan is zero hours
crossed; doubles logged as missing on every row. Deployed 2026-10-15 06:14 ET
(backend 46522082) after the Elo calibration chain finished, so a backend
restart could not interrupt it. Live rows after the deploy: Swiatek v Krueger
(Fantasy Score 22.0, posted 21.5 UNDER 55; differential −0.141 → shadow win
probability 0.919 from 0.908, projection 21.5) and Zidansek v Steur (Break
Points Won 5.0, posted 6.0 OVER 44; differential −0.182 → 0.691 from 0.676,
projection 6.0), with the market and Elo signals on the same rows.
