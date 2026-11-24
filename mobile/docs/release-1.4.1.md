# iOS 1.4.1 — the Board's sorts (2026-11-24)

Operator 2026-11-24, on 1.4 (live on the App Store since 11/23), with screenshots of the CS2 Board:
"prizepicks isn't appearing as a book for cs2 on the app" and "edge chance ev etc all look the same as well".
Same flow as 1.1–1.4: **TestFlight first**, App Review only on the operator's word. FREEZE_LOG 106.

## What was wrong
- **PrizePicks on CS2 — a backend fix, already live for 1.4.** PrizePicks' full board sometimes leaves CS2 out. On 11/24 `/leagues` listed 80 CS2 projections and the full board carried none, so the CS2 Board had no PrizePicks book. The backend now asks for that league by id when the full board lacks it. Dota 2 is named "Dota2" on PrizePicks and was never mapped; it is now. No app change was needed.
- **The sorts.** On a board no sharp book prices (CS2: Bovada and the pick'em apps), every row had no fair price and no EV:
  - Edge and EV gave every row the same score, so both kept the server's order;
  - Chance fell back to L10;
  - the ring always said L10.
  So Edge, Chance and EV looked the same.

## What's in it
- **Each sort reads its own number** (`src/revamp/logic.ts`, the same code as the website's `logic.js`):
  - **Edge:** our projection against our line. Where we don't price the prop, the last-10 average against the line. Ours come first.
  - **Chance:** our confidence. Otherwise the no-vig price: the sharp books, or else the other sportsbooks (Bovada, now sent as `fair_book`). Otherwise the last-20 hit rate pulled toward 50% by ten games' weight, labelled FORM.
  - **EV:** the best price against that no-vig price.
  - **L5 to SZN:** the side's hit rate. Ties go to the bigger sample, then to the last 10.
- **The card's ring shows the number the active sort ranks by**, labelled EDGE / AVG EDGE / CONF / FAIR / NO-VIG / FORM / EV / L5–SZN. Edge and EV are green or red. The sorted window's label in the hit bars takes the sport's colour.
- **Sorts no row can answer are hidden.** For example, EV and H2H on today's Dota 2 board.
- **Beside the line:** our projection, else the no-vig price (labelled with Bovada when it is Bovada's), else the L10 average.
- **The side a card leads with** no longer follows a coin-flip price. Bovada's -120/-120 falls through to the last 10.
- **The prop page:** the ring takes the same chance and label, and EV shows against Bovada's no-vig price where no sharp book prices the line, saying so.

## Not touched
- No projection, confidence or pick logic.
- The Pro +EV feed stays sharp-only.

## Build
- Version 1.4.1; the build number auto-increments remotely from 1.4's build 20.
- Branch `ios-1.4.1`, worktree `E:\tmp\ios-1.4`.
