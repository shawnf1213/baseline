# NBA rebuild — what is live before the 3:00 PM ET rescan (2026-10-16)

Both services (backend and bot) run the same `backend/nba` code; the bot
restarted on the final build at 1:51 PM ET. The 11:00 AM boards went out on
the old build; the 3:00 PM rescan is the first post under the rebuild.

| # | Item | Status | Model version | Deployed (bot live) |
|---|---|---|---|---|
| 1 | Availability: fresh injury read before every post, Out/Doubtful dropped, Questionable on the card, rescan alert for posted players now Out/Doubtful | **LIVE** | `2026.10.16-availability` | 12:23 PM |
| 2 | Quick fixes: back-to-back on the game's ET date, P.J./PJ initials, NBA.com player id on every pick | **LIVE** | `2026.10.16-fixes` | 12:23 PM |
| 3 | Minutes model: role trend, injury-report restrictions, rest, blowout risk from the spread; projected vs actual minutes stored | **LIVE** | `2026.10.16-minutes` | 1:09 PM |
| 4 | Teammate absences from the player's own games without him (sample rule, shrink, clamps); flat boost retired | **LIVE** | `2026.10.16-teammate-history` | 1:35 PM |
| 5 | Market context: team implied total from the ESPN spread and total (Pinnacle closed to the public, not used) | **LIVE** | `2026.10.16-market-context` | 1:09 PM |
| 6 | Defence ranked per 100 possessions (pace no longer counted twice) | **LIVE** | `2026.10.16-defence-per-poss` | 1:09 PM |
| 7 | Live tracker: 30-min reads on game days, 10-min inside two hours of tip, every change stored, affected posted plays re-priced, admin alerts; lineup check 30 min before tip | **LIVE** (first watched slate tonight) | no projection change | 1:51 PM |
| 8 | Confidence recalibration fitted to graded results, applied at 150 graded picks | **not yet** — proposal and the gate ship after the 2:30–3:30 window | — | — |
| 9 | Combo results by type | **in the Monday log** (no bar change proposed until regular-season combos grade) | — | — |
| — | Monday NBA log section: record by prop and band, old vs new per version, minutes accuracy, tracker timing, preseason/regular split | **LIVE** (first run Monday 9:30 AM ET) | — | 1:51 PM |

**Admin alerts** post to `#admin-alert` (`1560670930026627093`); the DM to
you is the fallback. One test post and one test DM went out at 12:18 and
12:05 PM.

**Every pick now stores** `model_version`, the previous version's
projection (`projection_prev`) and the whole per-version ladder in its
drivers, the NBA.com `player_id`, the injury-report word, and projected
minutes (actual minutes are filled by the grader).

**What today's slate shows** (research scans, nothing posted): 431
PrizePicks lines, 288 priced, 0 Out/Doubtful among priced players (the 53
players the feed rules out have no lines), 0 Questionable after the
rest-day rule; the per-possession defence moved Tyrese Maxey Points 10.04
→ 10.60 and Norman Powell PRA 16.27 → 15.79; teammate history moved Deni
Avdija Points 14.78 → 12.16 (Shaedon Sharpe out) and Draymond Green
Rebounds 2.98 → 2.56; the minutes model fired on nothing (every spread
under eight, no back-to-back tonight); one lean flip against the previous
version (Ryan Kalkbrenner Rebounds UNDER → OVER). Underdog: 37 lines, two
Kon Knueppel lines dropped as Out (hamstring), nothing priced on tonight's
slate (as before).

**Not deployed:** the website card footnote ("❓ questionable") is in the
frontend source and needs a Vercel deploy.

Full detail: `FREEZE_LOG.md` entry 20 and
`docs/signals/nba-rebuild-2026-10-16.md`.
