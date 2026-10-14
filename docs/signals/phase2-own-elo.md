# Phase 2 — Signal 2, our own Elo, in shadow

FREEZE_LOG entry 17. Operator ruling 2026-10-14: compute overall and
surface-specific Elo for ATP and WTA ourselves from results we collect, with a
standard method and surface blending for small samples, including Challenger
and ITF players; never read Tennis Abstract's Elo pages; report the method,
starting values and history depth, and compare our top-20 to Tennis
Abstract's published lists without storing their data.

## The results corpus

| | |
|---|---|
| Source | Sofascore's per-category day schedule, the endpoint the slate already reads (`/category/{id}/scheduled-events/{date}`). Five categories: ATP (3), WTA (6), Challenger (72), ITF Men (785), ITF Women (213). The sport-level endpoint 404s on the working host. |
| What counts | Singles only (a "/" in either name, or sub-teams, is doubles). Finished with a winner: status 100 (ended), 92 (retired — played to a decision), 93 (defaulted). Walkovers (91), cancellations and postponements are not results. |
| Fields kept | event id, start time, day, category, tour pool (ATP or WTA — Challenger and ITF Men join ATP, ITF Women join WTA), tournament, round, surface from the client's own groundType resolver (same read the projections use), indoor flag, both player ids and names, winner, status, set counts, score. |
| Storage | `tennis_matches` (one row per result, immutable; a day is re-read only inside the 48-hour refresh window). |
| Fetching | Inside the backend process, through the throttled proxy client: a paced backfill (one request every ~2.5 s with jitter, never a burst, stops after 12 refusals in a row, resumable through per-day markers in the durable cache) and a daily refresh at 05:30 ET that re-reads the last two days for the five categories (10 requests) and replays the new results incrementally. Admin endpoints `GET/POST /api/admin/elo`. |
| Depth | 730 days back from 2026-10-13 (backfill started 2026-10-14 14:20 ET). One mid-October day carries about 770 finished singles results across the five categories. |

## The method

Standard tennis Elo, the FiveThirtyEight / Tennis Abstract family, with no
margin-of-victory term:

- expected score `E_a = 1 / (1 + 10^((R_b − R_a) / 400))`, update
  `R_a += K_a · (S_a − E_a)`;
- `K = 250 / (n + 5)^0.4` where `n` is that player's matches so far, so a
  debutant moves about 131 points on a result and a 200-match player about 25;
- everyone starts at 1500, whatever the tour or level — Challenger and ITF
  players are pulled to their level by results, with no level offset to tune;
- one overall rating from every match, and one rating per surface (Hard with
  indoor and outdoor together, Clay, Grass) from that surface's matches, each
  with its own K schedule;
- ATP and WTA are two independent pools in one pass.

Surface blending for small samples is applied at read time, never inside the
update: `R_used = w · R_surface + (1 − w) · R_overall` with
`w = n_surface / (n_surface + 20)`, so twenty matches on a surface puts a
player halfway between the two ratings and eighty puts them at 80 % surface.
Match win probability is the expected score between the two blended ratings.
A player with no match in the last 365 days is flagged inactive in the log.

## What the signal logs per pick (shadow, applied nowhere)

1. **Elo win probability as the model's share.** The posted blend is 70 %
   market / 30 % model (one book). The proposal keeps the market read and its
   weight exactly as posted and replaces only the model's share with the Elo
   win probability; where the posted number was model-only, the proposal is
   the Elo probability alone. Capped at ±8 points against the posted win
   probability, then the prop's own projector is re-run at that probability
   (same path as Signal 1), capped at ±8 % of the posted projection, with
   `projection_only`, `lean_only`, `p_over_only` and the raw ratings logged.
2. **Opponent strength.** The posted quality weighting ranks each opponent in
   the player's surface log by the official Sofascore rankings (1–500 per
   tour) and falls back to a tournament-tier weight for everyone else. The
   shadow fills those gaps with the opponent's Elo rank on the tour's active
   ladder (players with ten or more results and a match in the last year),
   recomputes the quality-weighted stats, and logs the match-rate lift and the
   weighted-stat differences beside the posted values. Logged only; the posted
   weighting is unchanged.

## Verification and sanity check

Filled in below once the backfill completes and the ratings are replayed.
