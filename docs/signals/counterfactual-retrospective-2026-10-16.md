# Every tennis board since the signals began, replayed with each signal wired in

Operator request, 2026-10-16: run the counterfactual on every tennis board
since the signals started logging, for each signal alone and for the
combined preview; report lean changes, drops and additions, star changes,
and the graded results of whatever would have changed. Research only.
Nothing was switched on.

## What was replayed

Every board instance whose picks carry a shadow-signal block. Signals began
logging with Phase 1 on 2026-10-14; the boards before that carry none.

| Board | Posted | Signals logged at the time | Candidates scored |
|---|---|---|---|
| PrizePicks 10/14 3:00 PM (10/15 card) | 9 (⭐ Burel) | market | 31 + 7 Games Won (shadow) |
| Underdog 10/14 4:30 PM (10/15 card) | 4 (⭐ Jones) | market | 29 + 5 |
| PrizePicks 10/14 5:01 PM evening rescan | 1 (Mintegi Del Olmo) | market | the rescan evaluated one new candidate |
| PrizePicks 10/15 3:00 PM (10/16 card) | 4 (⭐ Bouzas Maneiro) | market, Elo, fatigue, weather | 20 + 6 |
| Underdog 10/15 4:30 PM (10/16 card) | 2 (no ⭐) | market, Elo, fatigue, weather | 21 + 4 |

Pressure (Phase 6, built overnight 10/15–16), motivation (Phase 7, 10/16)
and the exact combined preview exist only from today's boards; the live
tool runs on this afternoon's PrizePicks and Underdog posts and is reported
separately.

**Method.** Each scan's candidate pool was rebuilt from the bot's own log
lines, each candidate's signal-only projection and lean from the backend's
signal lines for that exact computation (matched by the posted projection,
so the Underdog warm's different lines were never mixed in), opponents from
the backend's per-match lines, and the exact per-signal P(over) from the
stored blocks of the posted picks. The selection was then replayed through
the bot's own ranking, dedupe, caps, star promotion and slip code, with the
same still-open-pick drops the bot applied that day (PrizePicks slices its
top ten before dropping; Underdog drops before slicing). The posted-numbers
replay reproduced every posted board exactly. Confidence was recomputed
only where the data allows it: the posted Break Points Won and Fantasy
Score picks, from their stored P(over) (half the change for Break Points,
the full change for Fantasy Score). Every other row keeps its posted
confidence. The "all" column adds the four projection moves together; the
exact combination is logged only from today.

## Results

| | Market | Elo | Fatigue | Weather | All four added |
|---|---|---|---|---|---|
| Boards with the signal | 5 | 2 | 2 | 2 | 2 |
| Posted picks covered | 20 | 6 | 6 | 6 | 6 |
| Candidates where the signal produced a number | 91 | 38 | 38 | 19 (outdoor rows only) | 41 |
| Posted picks that would have changed lean | **0** | **0** | **0** | **0** | **0** |
| Posted picks that would have dropped off | 0 | 0 | 0 | 0 | 0 |
| Picks that would have newly qualified | 0 | 0 | 0 | 0 | 0 |
| Star changes | 0 | **1** | 0 | 1, within rounding | **1** |
| 3x slip changes | 0 | 0 | 0 | 0 | 0 |
| Lean flips among candidates that were never posted | 6 | 6 | 0 | 1 | 5 |

**The one change, and how it graded.** On the 10/16 card, Elo alone (and
the four added together) move the ⭐ from Bouzas Maneiro's Break Points Won
OVER 5.5 to Jodar's Break Points Won UNDER 2.5: Elo has Bouzas Maneiro a 69 %
favourite where the posted blend had 82 %, which takes her confidence from
73 to about 71, and has Jodar at 57 % against Ruud rather than 64 %, which
lifts his from 72 to about 74. Break Points Won leads the card whenever it is
eligible, so the higher BP play takes the star. **Jodar's UNDER lost (5
breaks).** Bouzas Maneiro's OVER is still to be graded (Lisbon, 10/16). On the
evidence so far the one change Elo would have made hurt. Under weather alone
the two tie at 72 and Jodar leads on relative edge; that is within the
half-point rounding of the stored confidence and should not be read as a
result.

Everything else is unchanged: no posted pick on any of the five boards
would have flipped its lean under any signal, nothing would have dropped off
or entered, and no 3x would have changed. Market, fatigue and weather moved
the posted projections by at most a tenth at posted precision.

**Candidate flips that never reached a board** (listed so the counts above
can be checked; none of these rows qualified, so none has a graded result on
the record): market — Muchova FS (10/15 card), Machac TG, Martineau TG,
Kostovic TG (10/15 Underdog), Jodar FS (10/16), Salkova TG (10/16 Underdog);
Elo — Jodar FS, Kartal BP, Knutson FS (10/16), Dellien TG, Gill TG, Giunta TG
(10/16 Underdog); weather — Jodar FS.

## Caveats

- **Sample.** Five boards, two days, 20 posted picks; Elo, fatigue and
  weather on six of them; pressure, motivation and the exact combined
  preview on none. Nothing here can distinguish a helpful signal from an
  unhelpful one yet; the activation rules ask for 150 picks with data and
  four weeks.
- **Confidence held where it could not be recomputed.** A Break Points Won
  or Fantasy Score candidate that was not posted keeps its posted
  confidence, so a signal that would have lifted one of them over the 60
  floor cannot be seen in this replay. From today the exact numbers are
  logged on every candidate the pricer touches.
- **The "all" column is additive.** It cannot show interactions between
  signals; the exact combination (itself a provisional preview that
  double-counts strength) is logged from today.
- **Rounding.** Posted confidence is stored rounded, so a recomputed
  confidence carries about half a point of uncertainty; the weather star
  change sits inside it.
- **Today's boards.** The live tool runs after each post on the 10/17 card
  and adds pressure, motivation and the exact combined preview. The
  PrizePicks board moved from 3:00 PM to 5:00 PM ET today (operator,
  FREEZE_LOG 21), so its run is at 5:03 PM.

## Live runs on the 10/17 card (2026-10-16)

**Underdog, posted 4:30 PM ET, tool run 4:38 PM:** one play posted of one
qualifying — Kartal v Ostapenko Total Games OVER 21.5, projection 23.4,
confidence 74, no ⭐, no 3x (two still-open plays excluded, as the bot
does). With every signal wired in (market, Elo, fatigue, pressure on this
row): the same one play, projection 23.5, confidence 74. No lean change, no
membership change, no star or slip change. Eight candidates evaluated; the
combined preview moved seven of them, none across the bar — the largest
move Laura Samson Total Games 21.8 → 23.5 OVER (Elo −5.2 points on the
favourite), still at 67. Player Total Games Won stays in shadow on Underdog
(Davidovich Fokina UNDER 11.5, 10.0 → 9.2, confidence 57 either way).

**PrizePicks, posted 5:01 PM ET (the first board at the new time, PTGW
live):** three plays, ⭐ Chwalinska v Swiatek Break Points Won UNDER 2.5
(2.0, confidence 74), Zverev v Davidovich Fokina Fantasy Score UNDER 24.5
(20.0, 70), Kartal v Ostapenko Break Points Won OVER 4.5 (5.0, 60); no 3x
(thin pool). Player Total Games Won was evaluated for the first time since
9/26: fourteen candidates were qualifying-draw matches (Osaka, Ningbo) and
skipped by the standing qualifying rule, and the one main-draw candidate
(Davidovich Fokina UNDER 11.5) was excluded by the recent-form divergence
guard — so PTGW scored 1, qualified 0 on the first live board. The
counterfactual tool's run for this board was delayed to 6:49 PM, by which
time the matches had started and the pending-pick filter removed every
posted play from the comparison, so the exact combined replay of the 5 PM
selection is not available; the 2:55 PM research preview on the same
candidate pool had shown the same three plays under the posted numbers and
the same ⭐ under every signal (Chwalinska 74 → 76; Zverev 20.0 → 21.0,
still UNDER; Kartal BP OVER falling just under the floor, 60 → 59). The
late run still saw no lean change on any candidate it evaluated.
