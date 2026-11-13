# iOS 1.1 — the website's UI (2026-11-13)

Operator 2026-11-13: "getting all the website UI to match the app as close as
possible not breaking anything not breaking projections etc and then ship that
update out to the app store". Decisions the same day: **FanDuel stays out of
the app** for this App Review; **TestFlight first**, App Review on the
operator's go.

## What's in it
- The 10/27 website port (`94ae927`, `dfc45dd`), never shipped before: the
  screener Board (one row per prop, L10 bars, L10/L5 hit rates, projection,
  edge, confidence, Conf · Edge · L10 % · Time sort, filters, games strip,
  sport counts), the prop page, NBA status updates, the Project tab (tennis
  parity, match context, NBA/NFL spread and moneyline).
- Since the port (`bb561ab`): Serve & return between the verdict and the bar
  chart, players' tiles side by side; a pick moved to another day's recap shows
  on that day; the Top plays strip is the website's (five compact pills under
  the "Prop Lines" header).
- From the 1.0 store build (already on trunk): Sign in with Apple, In-App
  Purchase, the 60-second preview, open email sign-up.
- Off the app by ruling: P/L and the slip "+", slow mode, hit-rate lists,
  Tennis Matchups, FanDuel.

## Build and release (2026-11-13)
- Version 1.1.0, build 17, EAS `1eba2dfa-a423-451a-97c8-2cb57b5359ca`, cut from
  branch `ios-1.1` (worktree `E:\tmp\ios-1.1`, `bb561ab`). app.json, eas.json
  and package.json are identical to the 1.0 store build (`ios-1.0-review`).
- First upload refused: "A required Apple agreement is missing or has
  expired". The operator accepted it in App Store Connect → Business; the
  re-upload went through (`eas submit --id 1eba2dfa…`), VALID in ~4 min, in
  TestFlight for the internal group "Baseline" (it has every build).
- Operator tested build 17 on TestFlight: "everythings good".
- App Store Connect, through the API (scratchpad `asc_release_11.py`):
  version 1.1 created (release AFTER_APPROVAL, as 1.0), build 17 attached,
  What's New below; description, keywords, support URL and the App Review
  information (contact, review account, 3,672-character notes) carried over
  from 1.0. Screenshots replaced (`asc_screenshots.py --replace`, 12 files).
- Submitted: review submission `65c72806-6194-4eca-ba0e-afbdafbd81f7`,
  WAITING_FOR_REVIEW. It goes live by itself once approved.

## Store screenshots
`mobile/store/screenshots/` (6.9" and 6.5", six frames, same copy and frame
as 1.0) now holds the 1.1 set, from the 1.1 web export with live data (raw
captures in `store/raw/raw`). Hero and board: NBA board; prop page: an NBA
line; NFL board; Research (tennis); Project (tennis, Serve & return above the
chart). `store_frames.mjs` ran through a Playwright stand-in for Puppeteer
(nothing downloaded).

## What's New (draft, for App Store Connect)
A new Board, built like the website:
• Every line in one list, with Baseline's number, the edge and the confidence beside each one, plus the player's last 10 results against the line.
• Sort by confidence, edge, L10 hit rate or start time; filter by game and prop.
• Tap any line for its prop page: the history chart (last 5, last 10 and more), the books' lines and the head-to-head.
• NBA status updates on the Board when an injury report touches a play.
• Project: tennis serve and return stats before the chart, ratings, market and schedule for every matchup, and NBA and NFL spreads and moneylines.
