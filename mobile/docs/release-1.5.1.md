# iOS 1.5.1 — PrizePicks goblins and demons (2026-11-27)

Operator 2026-11-27: "goblins and demons are being shown but not being priced they should always be priced
signifying they're goblins or demons for all sports but should not populate boards posted in discord at this time",
then "push out everything". FREEZE_LOG 120.

1.5.1 = 1.5 (build 22, live) plus the app side of FREEZE_LOG 120. Nothing else changed in `mobile/` since build 22.

## What's in it
- **Over only.** A goblin/demon card (a prop PrizePicks lists only as goblins/demons, now priced by the backend at
  that line) reads OVER only (`row.over_only`):
  - `leadSide` is over;
  - Chance is our over chance (`ours.over_chance`);
  - Edge is the projection against the line;
  - the under side answers nothing;
  - the card shows "OVER ONLY" where the side switch was.
- **Labels.** The market filter keeps the plain market name (`market_label_base`), while the card's label names
  the goblin/demon.
- **Prop page.**
  - A "Goblins & demons · PrizePicks" list (`row.specials` from `/api/books/prop`) gives each goblin/demon line
    with our projection, the model's side and the over chance.
  - A PrizePicks row with only goblins/demons reads "pick'em · goblins & demons only", not "ladder".

## Without this build
The current app already shows the backend's part: the goblin/demon line in place of "—", the label
("· 👺 Goblin" / "· 😈 Demon"), the projection, and the lean and confidence where the model's side is the over.

## Files
`src/revamp/data.ts`, `logic.ts`, `Board.tsx`, `PropCard.tsx`, `PropDetail.tsx`.

## Rejected 2026-11-30, guideline 5.1.1(v); fixed in build 24 (FREEZE_LOG 121)
App Review: "the app requires users to register with personal information to purchase In-App Purchase products
that are not account based ... revise the app to not require users to register before purchasing". Build 23's
Subscribe card sent a signed-out tap to sign-in first ("the membership belongs to your Baseline account").

Build 24:
- **No account needed to buy.** Signed out, "Start free trial" / "Subscribe monthly" opens Apple's sheet at once.
  The purchase signs the app in by itself: `lib/iap.ts claimPurchases` sends the signed transactions to
  `POST /api/iap/apple/claim`, which answers with a session for the purchase (backend kind `"iap"`, no personal
  data). "Restore purchases" does the same on any iPhone with the Apple ID.
- **An account stays optional, any time.** A purchase sign-in reads "Apple purchase" in the Account sheet, which
  offers "Create an account or sign in" (the website and Discord too). Signing in reports the Apple ID's purchases
  under the account (`syncOwned`), linking the membership to it before the paywall could show.
- A purchase sign-in whose subscription ended lands on "Your subscription has ended": subscribe again, or sign in.
- Unchanged: the free preview still needs an account (operator ruling 2026-11-17, FREEZE_LOG 100); signed in, a
  purchase still carries the account's appAccountToken.

Files: `src/lib/iap.ts`, `src/lib/auth.ts`, `src/components/AppleSubscribe.tsx`, `src/components/AccountSheet.tsx`,
`src/app/sign-in.tsx`, `src/app/locked.tsx`, `src/app/welcome.tsx` (comment).
