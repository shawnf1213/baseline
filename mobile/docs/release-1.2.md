# iOS 1.2 — the preview needs an account; Picks for members only (2026-11-17)

Operator 2026-11-17 (FREEZE_LOG 100): "we should implement an account needing
to be made for the preview and limit it per account and device. also, if the
device/account is accessed without a subscription, the picks tab should not be
visible". Same flow as 1.1: **TestFlight first**, App Review on the operator's
go.

## What's in it
- **The preview starts after sign-in.** A signed-out tap on "Preview the app
  free · 60 seconds" goes to sign-in. The preview then starts by itself once
  the account is there.
- **One preview per account and one per iPhone.** The backend enforces it
  (`backend/src/app_preview.py`). The app shows "This account has already had
  its free preview" or "This iPhone has already had its free preview".
- **Picks for members only:**
  - the Picks tab is not in the bar without an active membership;
  - a notification or link to Picks lands on the Board;
  - the NBA "🔔 Updates" chip is not offered in the preview;
  - the backend gives a preview no posted picks either way.
- Nothing else changed since 1.1 (`bb561ab`). app.json moves to 1.2.0;
  eas.json and package.json are unchanged.

## Build
- Version 1.2.0, build 18, EAS `383b7ed5-c406-43df-9a73-78c98c35dcc8`.
- Cut from branch `ios-1.2` (worktree `E:\tmp\ios-1.2`, `1c38c5e`).
- Uploaded to App Store Connect 2026-11-17 ~20:12 ET (EAS submission
  `38a440e6`). It goes to TestFlight's internal group "Baseline".

## Submitted (2026-11-17)
Operator, after testing build 18: "everything on the app is good and can be
submitted".
- Version 1.2 created through the API (scratchpad `launch/asc_release_12.py`,
  release AFTER_APPROVAL), with build 18 attached and What's New set.
- The description, keywords, support URL, 6 + 6 screenshots and the App Review
  information carried over from 1.1.
- Review submission `b26f2f80-4b30-41a7-b709-99b7732fb24a`, WAITING_FOR_REVIEW.
  It goes live by itself on approval.
- The longer note below didn't fit the 4,000-character limit, so the short
  form went into the notes (3,672 → 3,861 characters): "NEW IN 1.2: the free
  preview starts after sign-in (the demo accounts can always open it). The
  Picks tab appears only with an active membership: use the full-access demo
  account to see it."

## For App Review
The longer form of the note:
- The free preview needs a sign-in. Use the purchase review account. App
  Review's accounts are never counted, so the preview opens every time.
- The Picks tab appears only with an active membership. Use the member review
  account, or buy the subscription in the sandbox with the purchase account.

## What's New (draft)
• The free preview now starts after you sign in or create an account. Each account and iPhone gets one 60-second preview.
• Picks are for members: the Picks tab appears once your membership is active.
