# iOS 1.3 — the projection on one screen, a new colourway (2026-11-22)

Operator 2026-11-21: "i would like a new build for the app, projection pages,
etc still look very plain and clumped together, if someone wanted to take a
screenshot of the full projection it would take about 2-3 screenshots /
colorway could also be much more interesting and eyecatching". Same flow as
1.1 and 1.2: **TestFlight first**, App Review on the operator's go.

## What's in it
- **The projection card** (`components/ProjectionCard.tsx`) heads every prop
  page and every projection, and fits on one phone screen. It holds:
  - who and when, and the lean as a gradient badge;
  - the prop, our number against the line, the edge, and a confidence ring in
    the lean's gradient (with P(over) on the NBA and NFL);
  - the hit rates per window and the average;
  - the last ten as bars against the line;
  - tennis: each player's first three serve & return numbers for the prop;
  - facts: tennis win probability, head-to-head (with this surface's) and
    expected sets; NBA minutes, L5 trend and the opponent's defence rank;
    NFL the defence rank and the matchup factor;
  - "Full projection →" and the BASELINE mark, so a screenshot carries the
    brand.

  It replaces the six-tile header.
- **The Project form folds** into one bar (who, prop and line, surface and
  venue, Edit) once an answer is on screen, so the card starts near the top.
- **Colourway.** Still dark, still the brand green:
  - the ground is blue-black with an aurora glow (green, cyan, violet, a little
    rose);
  - OVER runs green → cyan and UNDER rose → orange, on the card edges, the
    ring, the bars and the Board rows (a stripe and a ring round the face);
  - the market and ratings are violet, the schedule gold, the conditions sky;
  - the primary button is a gradient, and sections have a lit mark.
- **Tighter detail:**
  - serve & return's one-sided stats are lists, not a stack of tiles;
  - the style, archetype and hand are one line;
  - the duel rows are smaller;
  - the schedule shows three rows, then "Show all";
  - the NBA recent trend moved into the card's facts.
- Fix: the chart legend read "Your line line".
- No projection, confidence or selection logic touched.

## Build
- Version 1.3.0, build 19, EAS `203b6e4b-014d-4270-a260-c74932fba2c1`.
- Cut from branch `ios-1.3` (worktree `E:\tmp\ios-1.3`, `479fe5f`).
- Uploaded to App Store Connect 2026-11-22 ~10:00 ET (EAS submission
  `015f38b4`). It goes to TestFlight's internal group "Baseline".
- Design checked on the web export before building (scratchpad
  `launch/capture_13.js`, live data): the Board, a tennis prop page and its
  full projection, and an NBA prop page.

## What's New (draft)
• A new projection card: the whole projection on one screen — our number against the line, the edge and confidence, hit rates, the last ten games and the key matchup numbers. One screenshot shares it all.
• A bolder look: new colours throughout, and the Board shows each lean at a glance.
• Project tidies itself: once a projection runs, the form folds away so the answer sits at the top.
