# Playstyle profiles — the data each one uses and the licence on each source

Written 2026-10-14 at the operator's request, alongside the Phase 0 decision to
drop Signal 5. **Nothing was changed.** This is an inventory so the operator can
decide whether any source should be replaced.

## Summary

Three things in the product describe how a player plays. Only one of them is
built from Match Charting Project data, and that one is never rendered for a
member. Tennis Abstract is listed too, because it is the other third-party
enrichment that reaches posted numbers and the question of licence applies to it
as much as to the charting data.

| Profile | Source | Licence / terms | Reaches a posted number? | Where a member sees it |
|---|---|---|---|---|
| Match Charting Project playstyle (`player_playstyle`, `opponent_playstyle`) | `JeffSackmann/tennis_MatchChartingProject` raw CSVs on GitHub | CC BY-NC-SA 4.0 — attribution required, **non-commercial only** | No. Diagnostic field on the calculate response only. | Nowhere. Website, app and bot never render it; it does travel inside the calculate JSON. |
| Playing-style archetype (`player_archetype`: Big Server, All-Court Player, …) | Sofascore per-match statistics, aggregated by us | Sofascore terms prohibit automated access (pipeline-wide exposure, nothing new) | Yes: `classify_archetype` feeds the value-bet surface modifiers | Bot prop and player embeds, website, app |
| Serve/return profile badge (`player_serve_profile`, Entry 16) | Sofascore per-match statistics | as above | No: badge only | Bot 🎾 badge, website Projections chip, app charts |
| Tennis Abstract player data (`ta_stats`, `player_ta` / `opponent_ta`) | tennisabstract.com player pages (HTML + `jsfrags/*.js`) | **No licence, copyright or terms text anywhere on the site** (root, a player page, the Elo pages; `/about.html` is 404 — checked 2026-10-14). The underlying data is the author's, originally published CC BY-NC-SA in repositories that are now offline. Grey area, not a licence. | Yes: Aces (handedness factor), Break Points Won (conversion enrichment), recent-window surface stats into every projector | Website SurfaceAnalyzer (panel titled "Tennis Abstract — {surface} Data"), ValueBet (rank splits, handedness), PlayerDashboard (handedness); app PlayerSheet (handedness); bot player embed (handedness) |

## 1. Match Charting Project profile — exact fields

Module `backend/src/api/match_charting.py`. The CSVs are read from
`raw.githubusercontent.com` with plain `requests` (GitHub is not a blocked host,
so this does not go through the proxy), cached in process for a week, about
25 MB across five files per tour (`m` = ATP, `w` = WTA). A profile is returned
only for a player with at least 8 charted matches; everyone else is `None`.

| File | Rows read | Profile fields produced |
|---|---|---|
| `charting-{m,w}-matches.csv` | every match: Player 1 / Player 2, Pl 1 hand / Pl 2 hand | `hand`, `matches_charted` (distinct match ids), `tour` |
| `charting-{m,w}-stats-ReturnDepth.csv` | row = `Total` | `return_deep_pct`, `return_very_deep_pct`, `return_shallow_pct` (need ≥40 returnable returns) |
| `charting-{m,w}-stats-SnV.csv` | rows `SnV`, `nonSnV` | `snv_pts`, `snv_win_pct` (≥20 serve-and-volley points), `snv_rate_per_match`, `snv_pct_of_serve_pts` (≥200 serve points) |
| `charting-{m,w}-stats-NetPoints.csv` | row = `NetPoints` | `net_pts_per_match`, `net_win_pct` (≥40 net points) |
| `charting-{m,w}-stats-ShotTypes.csv` | rows `Fgs`, `Bgs`, `Total` | `forehand_share_pct` (≥200 groundstrokes), `aggression_pct` and `unforced_pct` (≥500 shots), `shots_per_match` |

`describe()` turns those into a one-line style read ("deep returner, comes
forward …"). Consumers: `main.py` `_mcp_style()` → the `player_playstyle` and
`opponent_playstyle` fields of `/api/prop/calculate`, marked DIAGNOSTIC ONLY in
the handler. No projection, confidence, qualification or ranking code reads
them. The bot does not copy them into `model_inputs` (no `playstyle` reference
anywhere in `discord-bot/`), and the website and app do not render them (no
reference in `frontend/src` or `mobile/src`).

**Licence.** The repository README: "licensed under a Creative Commons
Attribution-NonCommercial-ShareAlike 4.0 International License" and
"Attribution is required. Non-commercial use only." Baseline is a paid product
and displays no attribution, because nothing is displayed. The data does leave
the backend inside a response that paying members' browsers and phones receive,
so "internal only" is not quite accurate as things stand. Coverage, for the
decision: 1,734 players charted, median 2 matches, top-100 deep, Challenger and
ITF empty; 7 of 10 players on the 2026-10-14 slate had a profile at the 8-match
gate.

## 2. Tennis Abstract — exact fields

Module `backend/src/api/tennis_abstract.py`. Player pages are fetched with
`curl_cffi` through the Decodo proxy, cached in process for 24 hours, with a
12-second timeout on the player-stats route and 30 seconds on the projection
route; a failure degrades to "no TA data" and the Sofascore tiers fill in.

Fields read: `handedness`; `surface_stats` per surface (matches, ace %, double
fault %, first-serve in %, first-serve won %, second-serve won %, break points
saved %, break points converted %) for the career and the recent windows (52
weeks, then 2 years); `handedness_splits` vs left / vs right (ace %, break
points saved %, first-serve won %, matches); `rank_splits` (win rate against
top 10, 11–50, 51+); and the match log (date, tournament, surface, round, rank,
opponent rank, score, A%, DF%, 1stIn, 1st%, 2nd%, BPSvd).

Where it reaches a posted number:

- **Aces** — both players' handedness plus the vs-left / vs-right ace split set
  the handedness factor, clamped to [0.85, 1.20] (`props.py` L3, around line 697).
- **Break Points Won** — the TA surface conversion rate enters at 35% weight when
  the TA surface sample is at least 5 matches (`props.py` component 3, around
  line 4209).
- **Every projector** receives `player_ta` / `opponent_ta`, the recent-window
  surface stats built by `build_props_ta_view`, for fallbacks such as aces
  against per match.
- **Player stats path** — `blended_stats.py` (around line 165) converts the TA
  recent window into a blended tier for the Prop Projection tab.

Note for the reader of the response: `player_ta_matches` and
`opponent_ta_matches` are Sofascore stat-rich match counts despite the name
(`main.py` note near line 5790), not Tennis Abstract.

Where a member sees it: website SurfaceAnalyzer (a panel titled "Tennis
Abstract — {surface} Data (N matches)", which is the one place the source is
credited), ValueBet (rank splits, handedness), PlayerDashboard (handedness); app
PlayerSheet (handedness); bot player embed (handedness).

**Licence.** None stated. The site root, a player page and the Elo report pages
carry no copyright line, no licence, no terms of use, and no "all rights
reserved"; `/about.html` returns 404 (checked 2026-10-14). The author's match
datasets, from which the pages are generated, were published under CC BY-NC-SA
and those repositories are gone. So there is neither a permission nor a stated
prohibition for a commercial reader of the pages; it is a grey area and this
report does not resolve it.

## 3. Sofascore-derived archetype and serve profile

`classify_archetype` (`backend/src/calculations/archetypes.py`) reads aces per
match, first-serve points won, return first-serve points won, break points
converted and net points won from our Sofascore aggregates and compares them to
tour averages. `classify_serve_return_archetype` (FREEZE_LOG Entry 16) reads
the same Sofascore serve and return rates. Both are our own derivations.
Sofascore's terms prohibit automated access; that exposure belongs to the whole
pipeline and is not specific to these two profiles.

## If a source is replaced (nothing done)

1. **Match Charting Project** — either obtain the author's written permission
   for commercial use with attribution, or remove the two diagnostic fields from
   the calculate response so no MCP-derived number leaves the backend. Removal
   changes no projection and needs no calibration entry.
2. **Tennis Abstract** — handedness may be obtainable from Sofascore's team
   payload (to be verified before relying on it), and the recent-window surface
   rates from Sofascore's own per-surface statistics (already truncated by the
   50-event stats cap). Replacing the break-point conversion enrichment or the
   ace handedness factor would change projections, so it would need its own
   FREEZE_LOG entry and an operator ruling, and it would not be shadow work.
3. **Sofascore** — no action within this report.
