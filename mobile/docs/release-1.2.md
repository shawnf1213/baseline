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

## For App Review (when the operator says submit)
Add to the review notes:
- The free preview needs a sign-in. Use the purchase review account. App
  Review's accounts are never counted, so the preview opens every time.
- The Picks tab appears only with an active membership. Use the member review
  account, or buy the subscription in the sandbox with the purchase account.

## What's New (draft)
• The free preview now starts after you sign in or create an account. Each account and iPhone gets one 60-second preview.
• Picks are for members: the Picks tab appears once your membership is active.
