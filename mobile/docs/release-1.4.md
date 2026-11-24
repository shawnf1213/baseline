# iOS 1.4 — the revamp on the app (2026-11-23)

Operator 2026-11-23: "the new website build needs to be pushed out to the app" (the multi-book revamp,
FREEZE_LOG 104, live on the website for the owner's account). Same flow as 1.1–1.3: **TestFlight first**,
App Review only on the operator's word.

## What's in it
- **Five tabs:** Props / Games / Popular / Pro / My Picks.
- **The header:**
  - the Baseline B (the app icon's B and underline) filled with the sport's two colours, beside "BASELINE";
  - Preferences;
  - the account button. The account sheet, sign-out, delete and the subscription flows are unchanged.
- **Sport pills:** NBA, NFL, NHL, Tennis, CS2, Dota 2, LoL, Valorant, NCAAB, NCAAF, with prop counts.
  - Only the selected pill fills, in its sport's colour; the others stay neutral.
  - The first pill follows the onboarding picks.
- **Props sub-pills:** Board / Projections / Picks / Sheets / Insights / Players.
  - **Board:** every prop with every book.
    - Each card has the sport's stripe and a ring (CONF / FAIR / L10), OVER/UNDER, our BASELINE projection, every book's line, price and implied % (the best in the sport's second colour, Kalshi rungs), L5/L10/L20/H2H/SZN bars, best price and EV, My Picks +, and Open.
    - Sorts: Edge / Chance / EV / L5 / L10 / L20 / H2H / SZN / Time. Market and book filters, and search.
  - **Projections** is the 1.3 Project screen, unchanged.
  - **Picks** is the 1.3 Picks screen; members only, as before (FREEZE_LOG 100).
  - Projections and Picks show on the sports the model covers (tennis, NBA, NFL).
- **The prop page:**
  - the hero with the player's other markets, Add to My Picks;
  - **Full projection →**, which hands the prop to the Project screen pre-filled and runs it. Tennis needs the pricer's player ids;
  - the performance chart against the line (the 1.3 HitChart) and the hit windows;
  - every book with EV, the alt lines' best prices, line movement per book, what stands out, the game log.
- **Games:** moneyline, spread and total for each game across the books, with the no-vig chance.
- **Popular:** PrizePicks entries and Sleeper's crowd split on the most-played props.
- **Pro:** +EV (Sportsbooks / Pick'em legs / Exchanges / All), Arbitrage and Middles.
- **My Picks:** kept on the phone, with parlay odds and the share sheet.
- **Onboarding** on first open: sports, books, bet types, experience. Kept on the phone; Preferences reopens it.
- **Colours** (operator 11/23: "everything should not be rainbow gradient, every sport and esport should have colors matching the sport"):
  - each sport wears its own colours (`src/revamp/sportTheme.ts`, the website's table);
  - OVER/UNDER are plain green/red;
  - while the shell runs, the embedded 1.3 screens are repainted to the sport (`theme.applyAccent`);
  - the 1.3 aurora behind the welcome, sign-in and locked screens is one brand-green glow;
  - the brand and primary-button gradients are solid.
- **Book prices on the app.** The operator's instruction above lifts the earlier "FanDuel stays off the app": every book shows, the same as on the website.

## Data
The same backend routes as the website's revamp: `/api/feed/props`, `/api/books/prop`, `/api/books/feed`,
`/api/books/games` and `/api/feed/popular`.
- They are member routes.
- The app's preview pass reaches them as it reaches the board.
- Posted picks stay members only.

## Not touched
- No projection, confidence or pick logic.
- The backend and the bot.
- The 1.3 Project and Picks code, apart from exporting frame-less bodies.

## Build
- Version 1.4.0; the build number auto-increments remotely from 1.3's build 19.
- Branch `ios-1.4`, worktree `E:\tmp\ios-1.4`.
- EAS build `9157fa66-3169-40ff-8a70-d05aadf2d8e7` (build 20). FINISHED at 20:52 ET on 11/23.
- Submitted to App Store Connect (EAS submission `0af5cb4c-711c-4d6f-ac6a-cbb933752b23`); the binary uploaded. It reaches TestFlight's internal group once Apple's processing finishes.
- **No App Review submission and no 1.4 App Store version**: that waits for the operator's word.
- **Checked:**
  - `tsc --noEmit` clean.
  - The web export rendered headless against the revamp mocks (scratchpad `ios14/capture14.js`): Board, prop page, Full projection → Projections, Picks, Sheets, Games, Popular, Pro, My Picks, CS2, NHL, onboarding. No page errors.
