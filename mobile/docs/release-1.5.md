# iOS 1.5 — projections for every sport; the Board's sorts (2026-11-24)

Operator 2026-11-24:
- "projection logic used in tennis nfl and nba need to be used for every sport present catered to the given sport or
  esport";
- "they should be shown to members as backtests pass";
- "prizepicks isn't appearing as a book for cs2 on the app" / "edge chance ev etc all look the same as well".

1.5 replaces 1.4.1 (build 21, on TestFlight, never submitted). It carries 1.4.1's sorts plus the new Projections.
Same flow as 1.1–1.4: **TestFlight first**, App Review only on the operator's word. FREEZE_LOG 106 / 108.

## What's in it
- **The Board's sorts** (1.4.1, `docs/release-1.4.1.md`):
  - each sort reads its own number;
  - the card's ring shows it;
  - sorts no row can answer are hidden.
- **Projections for the new sports.**
  - The Props tab's Projections sub-tab now appears on every sport whose model is live. The server's `/api/models`
    lists them, so a sport that passes its backtest later lights up with no app release.
  - Today that is CS2 (Kills Map 1, Headshots Map 1).
  - The screen (`src/revamp/ModelProject.tsx`, the website's `ModelProject.jsx`): a player with suggestions, a
    market, the line and an optional opponent go in.
  - Out come our number (the fair line), the lean, the calibrated confidence, the edge, P(over), the recent games
    against the line and the inputs the model used.
  - Tennis, NBA and NFL keep the 1.3 Project screen.
- **"Full projection →"** on a prop page of a live new-sport market hands the player, market, line and opponent to
  that screen and runs it.
- **Picks** shows only on tennis, NBA and NFL, as before.

## Data (backend, live for 1.4 already)
- The Board's `ours` on CS2 comes from the CS2 model (Kills/Headshots Map 1).
- On NBA and NFL, our projection now shows on every line the scans priced, not only on the posted plays.
- 1.4 shows these on the cards as it is. Only the Projections screen needs 1.5.

## Not touched
- No tennis, NBA or NFL projection logic.
- No Discord posting of the new sports.

## Build
- Version 1.5.0; the build number auto-increments remotely (after 1.4.1's build 21).
- Branch `ios-1.5`, worktree `E:\tmp\ios-1.4`.
