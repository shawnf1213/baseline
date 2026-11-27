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
