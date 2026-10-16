# NBA and NFL availability, playing-time and context signals — Phase 0

Report only; nothing built. Operator brief of 2026-10-16: availability,
playing-time and context signals for NBA and NFL plus a live news and
availability tracker shared by every sport, in shadow, each signal behind
its own off-by-default switch, logged per pick with inputs and a signal-only
projection, fixed caps, missing data means no adjustment, throttled and
cached fetching, no paid services without approval, each source's terms
checked. FREEZE_LOG entry 19. NBA first, then NFL.

This report answers two questions before anything is built: how the current
NBA and NFL projections actually work (traced in code, path:line references
in the two engine briefs this was compiled from), and which sources can feed
the new signals.

## Part 1 — How the current projections work

### NBA (`backend/nba/`)

**Inputs.** stats.nba.com `playergamelogs` and `teamgamelogs` (one call
returns the whole league's season; preseason and regular season tagged
separately; playoffs never loaded), `commonteamroster` for positions, the
ESPN injury report (names → status, team, detail), the ESPN scoreboard
(tipoff, state, spread, total, preseason flag — one date per request),
PrizePicks and Underdog feeds direct. Game logs are cached as parquet for 3
hours in season; defence, pace and positions for 24 hours; the injury report,
the scoreboard and the book feeds are never cached and there is no rate
limiter — stats.nba.com reads go through the residential proxy with port
rotation on 403/407/429.

**Player and team IDs.** Everything is matched by normalised name (accents
stripped, non-letters to spaces, jr/sr/ii/iii/iv/v dropped) against the game
log's player name; there is no alias table, no fuzzy match and no team
check. The NBA.com player id is present in the logs but is never used for
matching and never saved on a pick. "P.J." and "PJ" normalise differently.
Teams use stats.nba.com abbreviations with an ESPN translation table.

**Availability today.** The ESPN injury report feeds exactly one function:
a teammate boost when a player is OUT (only `out`, `injured`, `suspension`
count; questionable, doubtful, probable and day-to-day are ignored). The
boost is the absent players' share of team minutes times the teammate's own
share, scaled by 0.6 and clamped to [1.00, 1.18] — in practice about 1.01 to
1.02, so the cap never binds — and it multiplies every stat. **The player's
own status is never checked**: a player ruled out is priced as normal if
his line is still listed, an 11:00 pick stays in the record, and a line
that disappears from the feed raises no alert. Nothing reads starting
lineups or minutes restrictions. The only self-availability signal is days
since his last appearance (7+ days −10 confidence, 14+ days −22).

**Minutes.** `0.65 × recency-weighted mean of the last 10 appearances
(half-life 5 games) + 0.35 × season mean`, over the whole current season
(all of last season until the league has a current game). Floors: 8 games in
the window, 12 projected minutes. No starter/bench logic, no minutes cap, no
blowout or spread term, no redistribution to teammates; a back-to-back is a
×0.97 on the final stat, and its date test uses the UTC tipoff, so evening
tips are missed. Preseason uses the autumn's appearances with a 1-game floor.

**Per-stat projection.** Blended rate (same 0.65/0.35 weighting) × minutes
ratio × opponent-pace factor (shrunk 25 %, clamped 0.94–1.06) × opponent
defence factor (rank bands, ±10 %, cap ±12 %; by position when the opponent
has faced 40+ player-games at it, else team level; not pace-adjusted, so
pace is counted twice) × home/away (±1.5 % baseline, player split blended
with 10+ games each side, cap ±6 %) × teammate-out factor × back-to-back.
Props: points, rebounds, assists, 3PM, fantasy, PRA, P+R, P+A, R+A. The
published projection is the fair line (median of a fitted minutes-band
distribution) since 2026-10-12; the mean is kept as `projection_mean`.

**Confidence and gates.** Additive components: sample size (55 at 50+
games, 48 at 25+, 38 at 15+, 26 below), minutes stability (+8/0/−14),
recent form agreeing with the side (+5/−8), opponent attached (+7),
inactivity (−10/−22), teammate out (+4), back-to-back (−5), traded (−6);
bonuses capped at +15, penalties at −40; coin-flip −10 inside a per-prop
distance; an edge-based ceiling (55 at zero edge up to 89); ceilings of 65
for last-season-only, 70 for preseason, 80 for combos and fantasy. **The
arithmetic tops out at 77**, so the regular-season board (floor 60) is
nearly empty until players reach about 25 games, around early December.
Board gates: singles win probability ≥ 0.52, edge ≥ 0.10 σ, confidence ≥ 60;
combos 0.56 / 0.20 / 68; one prop per player; star from points, rebounds,
assists or 3PM only, never in preseason. There is no `model_version`
column; `NBA_ENABLED` off changes only the embed colour and a `shadow`
flag — boards post with @everyone.

**Record.** `nba_picks` (book, slate_date, player, team, opponent,
prop_type, line, model_projection, lean, confidence, edge, result,
result_value, is_star, usage_window, prior_season_only, shadow, season,
preseason, generated_at, resolved_at, excluded_from_record, drivers).
Grading: a player with no row on the date while teammates have rows is VOID;
zero minutes is VOID; any minutes played are graded; identical for both
books. Record as of 2026-10-16 (all preseason, Discord-only, hidden from the
website and app; the public record endpoint returns regular season only
unless asked):

| NBA preseason, graded | W-L | Hit |
|---|---|---|
| All | 80-57 (25 void) | 58.4 % |
| Confidence 60–65 (stated avg 61.8) | 34-24 | 58.6 % |
| Confidence 70–75 (stated avg 70.0) | 46-33 | 58.2 % |
| Points | 45-29 | 60.8 % |
| PRA | 18-24 | 42.9 % |
| Rebounds / assists / 3PM | 8-1 / 6-1 / 3-2 | |

No regular-season NBA pick has been graded yet. Nothing scheduled reports
NBA calibration; the Monday log is tennis only.

**Market and news.** ESPN's spread and total are parsed and shown in
`/nbaslate` only; nothing in the projection reads them. No sportsbook odds.
No injury, lineup or news polling: the model sees injuries only when a scan
runs (11:00 board, 15:00 rescan, the 45-minute website refresh, commands).
A line monitor watches posted lines every 20 minutes for 6 hours and alerts
on moves ≥ 0.5 and ≥ 0.10 σ; nothing is re-priced.

### NFL (`backend/nfl/`)

**Inputs.** nflverse release files through the proxy: `stats_player_week`
(usage, name map, defence splits, grading), `stats_team_week` (pace and pass
rate), `snap_counts` (CSV, snap-share ratio only), `depth_charts`,
`play_by_play` (defence ratings), `pbp_participation` and `ftn_charting`
(the coverage and tendencies layer). Injuries, weekly rosters and rosters
are in the URL map but **never loaded**. Schedule and spread from the ESPN
scoreboard (today to today+8, first odds provider), nflverse `games.csv`
as fallback. PrizePicks and Underdog direct. Cache: 6 hours in season on
disk (lost on redeploy); several in-process memos never expire (depth
charts, the name→id map, coverage, ratings, games.csv), so a mid-process
depth-chart change or a newly appearing player is not seen until a restart.

**Player and team IDs.** Normalised-name equality against the weekly
stats' display name; `gsis_id` is used only to reach the depth chart,
`espn_id` only for headshots; snap counts are matched on the raw book name
without normalisation; no fuzzy match, no team disambiguation (two players
with one name would be merged). The pick stores the nflverse display name,
and grading matches on that exact string.

**Availability today.** **Nothing reads injury reports, practice status,
game-day inactives or designations.** Depth charts affect only the
prior-season-only window (already held back by the evidence gate), so an
in-season depth-chart change has no effect. A ruled-out player is priced if
his line is listed when the board scans at 22:00 ET the night before; a
pulled line raises no alert. Teammates are not adjusted: each player's
volume is his own share of a team volume mixture, shares are not normalised
across the roster, and there is no vacated-target or vacated-carry logic.
Grading: a box-score row with zero targets, carries, attempts, receptions
and yards is VOID; no row while the team played is VOID ("inactive"); the
same rule for both books. **A player who played snaps but had no touch is
VOIDed, where the books would generally grade 0** — snap counts are not
consulted at grading.

**Snaps and role.** Sample: every regular-season game this season plus all
of last season, 4-game minimum (a rookie cannot be priced before game 4);
recency 0.5^(games back / 6) with no season discount. Snap share: the last
two games' `offense_pct` over the season mean, clipped [0.70, 1.40], damped
by half, applied to target share; when the current season has fewer than
four games the "last two" are last season's final two (a bug). Target share
is the recency-weighted nflverse share shrunk to position priors (k = 4);
carry share is derived from carries over team rushes. Routes run and
red-zone usage are not modelled (no data). Team pace switches to the
current season after one game with no blending. Week-1 role rescale is
demotion-only and applies only to prior-season-only windows; the evidence
gate passes after a single current-season game that still carries about
12 % of the weight.

**Per-stat projection.** Four props: receptions, receiving yards, rushing
yards, passing yards. Volume = team plays × pass rate through a four-scenario
game-script mixture whose weights come from the spread (margin ~ N(−spread,
13.2)); the total is effectively unused. Rates shrunk toward priors;
opponent factor from play-by-play (k = 900, clipped [0.82, 1.18]); the
coverage matchup factor is effectively 1.0 in season because the
participation file is published after the season. Tendencies (coverage
shells, blitz, box counts, play action, motion) are logged in
`drivers.tendencies` and shown nowhere. Distributions are empirical
quantile tables by volume band; the published projection is the fair line
since 2026-10-12, receptions a negative binomial.

**Confidence and gates.** Confidence is the win probability of the leaned
side, stored on a 0–1 scale, with no calibration layer. Gates: win
probability ≥ 0.52, edge ≥ 0.10 sd, scripted rows first; top 5 posted; ⭐
only at ≥ 0.80; no per-prop caps; no `model_version`. Shadow is a label.

**Record.** `nfl_picks` (book, slate_date, player, team, opponent,
prop_type, line, model_projection, lean, confidence, edge, result,
result_value, is_potd, usage_window, prior_season_only, shadow, season,
week, generated_at, resolved_at, excluded_from_record, drivers). Grading
every 2 hours for today and the two previous days only, so the nine 9/17
rows will never be revisited by the schedule; the 9/20 scanned dump of 131
rows is still inside the public tally and the website's Picks tab. Record
as of 2026-10-16, excluding both anomalies, confidence shown ×100:

| NFL, graded | W-L | Hit |
|---|---|---|
| All (114 graded, 263 pending, 7 void, 1 push) | 70-44 | 61.4 % |
| Below 60 (stated avg 56) | 19-10 | 65.5 % |
| 60–65 (62.5) | 10-4 | 71.4 % |
| 65–70 (67.1) | 8-7 | 53.3 % |
| 70–75 (72.5) | 7-6 | 53.8 % |
| 75–80 (77.4) | 13-9 | 59.1 % |
| 80–85 (82.0) | 7-4 | 63.6 % |
| 85–90 (87.7) | 4-3 | 57.1 % |
| 90+ (92.1) | 2-1 | |
| Receiving yards | 43-20 | 68.3 % |
| Receptions | 12-10 | 54.5 % |
| Rushing yards | 10-11 | 47.6 % |
| Passing yards | 5-3 | 62.5 % |
| The 9/20 dump alone (123 graded) | 57-66 | 46.3 % |

Confidence does not order outcomes: the manual harness of 2026-10-14 put the
AUC at 0.435 and the rushing-yards bias at +24 yards on 17 picks. No NFL
section exists in the Monday log.

**Market and news.** The spread sets the script weights (ESPN, first
provider); the total is unused; no team totals, moneylines or player-prop
odds; no de-vigging. The 45-minute, 7-day line refresh publishes only rows
that clear the filters. No injury, inactive or news polling. Boards post at
22:00 ET on Wednesday (Thursday game), Saturday (Sunday) and Sunday (Monday)
only, so Friday, Saturday and holiday games are never boarded.

### What this means for the new signals

- Neither sport checks the **player's own availability**, neither has a
  **news loop**, and neither keys picks to a **stable player id**. The
  shared tracker therefore starts with an id layer: NBA.com `player_id`
  (already in every game-log row) and nflverse `gsis_id` (already in every
  weekly-stats row), stored on new picks, with ESPN athlete ids beside them
  because ESPN carries the injury reports and scoreboards both engines
  already read.
- Grading needs book rules written down per sport, and the NFL grader needs
  snap counts so a player who played without a touch is graded 0, not void.
- NBA minutes has no starter/bench, restriction, blowout or redistribution
  term; NFL has no availability or redistribution at all. Those are the
  signals in the brief.
- Both sports need a `model_version` column before any signal can ever be
  switched on (rule 4 of the activation rules).
- Confidence in both sports is uncalibrated today (NBA cannot exceed 77 and
  starves the early-season board; NFL's AUC is below 0.5), so "signal-only
  confidence" comparisons will need the same per-band test the tennis rules
  use, and the existing numbers are the baseline to beat.

## Part 2 — Candidate data sources

Survey of 2026-10-16: research only, no sign-ups, no purchases. "Verified"
means the page or endpoint was fetched read-only that day; terms are quoted
as the pages read then and are not legal advice.

### Cross-cutting

- **nflverse data is CC BY 4.0** (attribute "nflverse"); the `participation`
  and `ftn_charting` sets are CC BY-SA 4.0 with attribution to FTN Data.
- **Official routes** are enterprise-priced and sales-quoted: Sportradar
  (official NBA data; the trial is non-commercial and betting use needs
  written approval), Genius Sports (exclusive NFL official data and Next Gen
  Stats), Stats Perform. A practical mid-tier is SportsDataIO's commercial
  Leagues API (price by use case with minimum fees; its licence names
  betting analytics and modelling) and the RotoWire API (price unpublished).
- **Sources whose terms forbid automated access and/or commercial use** (the
  clauses are quoted in the survey): NBA.com, stats.nba.com and cdn.nba.com;
  NFL.com; ESPN (Disney terms: no robots, scraping or commercial use);
  PrizePicks; Underdog; FanDuel; DraftKings; Sleeper without a commercial
  licence; RotoWire's site and RSS; Action Network; Covers; SBR; Ourlads; PFF
  subscriptions (no commercial rights); Sports Reference (no automated access
  without permission). **Flag for the operator:** the product's existing
  PrizePicks, Underdog and FanDuel reads already sit under those clauses.

### NBA

| Item | Candidate sources (cost · terms · speed · ids · history) |
|---|---|
| Official injury report | **NBA injury-report PDF** (verified): free; NBA.com terms limit statistics to news or private non-commercial use and bar gambling and commercial products. Teams file by 5 p.m. local the day before and 11 a.m.–1 p.m. game day, "updated on a continual basis"; a PDF snapshot is published **every 15 minutes, 24 hours a day** at a predictable URL whether or not anything changed, so snapshots must be diffed. No ids: "Last, First" + team, mapped to NBA.com personId through the `playerindex` list. Retention about 9–10 months of files; no preseason PDFs found for 2026-10-15 (unverified whether preseason is published). Statuses: Out, Doubtful, Questionable, Probable, Available. |
| Real-time status changes and news | **ESPN injuries endpoint** (verified, 131 entries today): free, undocumented, Disney terms forbid; per-entry timestamps, `fantasyStatus` GTD/OUT/OFS, long comments that read as RotoWire wire copy; the athlete id must be parsed from the link. **RotoWire API**: price unpublished; its own guidance polls injuries every 10–15 minutes pre-game and lineups every minute before lock; site and RSS terms forbid scraping and commercial use (RotoWire is suing a prop-odds firm over exactly this). **Underdog feed** carries no NBA status today (opaque `lineup_status_id` UUIDs, no dictionary). **PrizePicks** returned a bot-detection block today and has no injury flag. **Paid wires:** Sportradar daily injuries (hourly pulls), SportsDataIO injuries at 1-minute intervals with NBA.com, Sportradar and RotoWire ids, balldontlie injuries at $9.99/month (no external ids), Fantasy Nerds $499/year. X API is pay-per-use with unverified prices. |
| Confirmed starting lineups | Rule: starters are due 30 minutes before tip. **cdn.nba.com live boxscore** (verified): carries `starter`, `status`, `notPlayingReason` per player with personId, but returned 403 eight hours before tip and 200 after the final; whether it appears inside the last 30 minutes is unverified; needs browser TLS impersonation and non-datacenter egress; NBA.com terms. **ESPN game summary**: `starter`, `didNotPlay`, reason, per-team injuries; pre-tip population unverified; Disney terms. **RotoWire lineups**: expected lineups and projected minutes, confirmed "when an official NBA source provides that information"; terms forbid scraping. **Paid:** SportsDataIO lineups every 3 minutes with a `Confirmed` flag. |
| Minutes, usage, on/off, game logs | **stats.nba.com** (what the engine uses now): free; terms bar commercial and gambling use and any regularly updated database; endpoints for usage, on/off, lineups and rotations exist; NBA.com ids. **ESPN** gamelogs and boxscores (Disney terms; ESPN ids; the core athlete record carries a Sportradar id). **balldontlie**: $0–$39.99/month tiers, terms allow commercial use, own ids only, no pre-tip lineups. Basketball-Reference forbids automated access. **Id crosswalk:** no authoritative public file; Wikidata (CC0) holds NBA.com, ESPN and Basketball-Reference ids as properties; hoopR has an ESPN↔NBA crosswalk; SportsDataIO sells `NbaDotComPlayerID`. |
| Game spreads, totals, team totals | **ESPN scoreboard odds** (verified): one provider (DraftKings), spread, total, open and current, **no team totals**, gone once final; Disney terms. **Pinnacle guest API** (verified today): NBA league 487 returns spreads, totals, **team totals** and moneylines with cutoff times and limits, free and unofficial; its terms page could not be fetched. **FanDuel / DraftKings / BetMGM direct JSON**: third-party-documented only; each book's terms forbid robots. **Kalshi and Polymarket** public series for spreads, totals and team totals (redistribution terms unverified). **The Odds API** (not approved): $0 to $249/month tiers, team totals only per event, history from 2020. No free NBA closing-line archive located. |

### NFL

| Item | Candidate sources |
|---|---|
| Injury reports and practice status | **nflverse `injuries`** (CC BY 4.0, gsis ids): daily at about 06–07 UTC, so Wednesday's practice report lands Thursday morning; fields report and practice status with the source change time; 2009–2026. **NFL.com injuries page**: no ids or timestamps; terms forbid systematic retrieval. **ESPN injuries endpoint** (800 entries today, statuses incl. Injured Reserve and game-day INACTIVE): Disney terms. **Paid:** Sportradar weekly injuries with practice status; SportsDataIO 5-minute injuries; RotoWire. |
| Game-day inactives | **ESPN game summary** (verified on 10/15 SEA@DEN): `fantasyStatus` INACTIVE entries timestamped 67–86 minutes before kickoff; Disney terms; retention untested. **nflverse** has no inactives set (`snap_counts` confirms 6–8 hours after the game). **Sleeper players file** carries injury and practice fields and a rich id set (gsis, ESPN, Sportradar, RotoWire, Yahoo, PFF) but is non-commercial without a licence and meant to be read once a day. **Paid:** SportsDataIO `DeclaredInactive` (QB/RB/WR/TE), Sportradar inactives entered 90 minutes before kickoff. |
| Snaps, routes, targets, carries, red zone | **nflverse `snap_counts`** (PFR-sourced, every 6 hours in season, `pfr_player_id`), **`pbp` + `stats_player`** (raw about 15 minutes after a game, parsed nightly, gsis ids; red zone from `yardline_100`), **`participation`** (FTN, delivered after the season; CC BY-SA), **`ftn_charting`** (motion, play action, RPO, box, blitzers; charted within 48 hours; CC BY-SA). **Per-player routes run: no free source**; PFF subscriptions confer no commercial rights; Fantasy Points Data Suite about $200/year with unverified commercial terms; FTN Data enterprise. |
| Team and player game logs | nflverse `stats_player` / `stats_team` (1999–2026, gsis); ESPN gamelogs (Disney terms, ESPN ids ↔ `players.espn_id`). |
| Depth charts | **nflverse `depth_charts`** (ESPN-sourced since 2025, daily, gsis + ESPN ids); Ourlads forbids scraping; SportsDataIO 5-minute depth charts. |
| Spreads, totals, team totals | Same book sources as NBA (Pinnacle guest API returned NFL spreads, totals, 78 team-total markets and moneylines today). **nflverse `schedules`** carries spread, total and moneylines (closing lines PFR-sourced; in-week values appear to come from DraftKings), **no team totals**, with every game id (gsis, ESPN, PFR, PFF, FTN). ESPN odds: DraftKings open and current, no team totals. |
| Stadium table | **nflverse `schedules`** gives per-game `roof` (outdoors, open, closed, dome), surface, temperature and wind, but **no coordinates**; **Wikidata** (CC0) returns the 32 home venues' coordinates (filter ended home-venue statements; take the roof flag from nflverse). ESPN's `venue.indoor` falls under Disney terms. |

### Recommended free path and what needs approval

**NBA, free path:** the official injury-report PDFs every 15 minutes
(parsed, diffed, archived from day one) with `playerindex` for names → ids;
ESPN's injuries, summary and gamelog endpoints as the status, lineup and
boxscore wire; Pinnacle's guest API for spreads, totals and team totals with
Kalshi and Polymarket as public checks; Wikidata to seed a personId ↔ ESPN ↔
Basketball-Reference table we keep ourselves. **Every one of those official
and ESPN sources sits under terms that forbid automated or commercial use,
so this is an operator decision, not a technical one.** balldontlie is the
only cheap source with permissive terms, and it lacks ids and pre-tip
lineups.

**NBA, paid (needs approval):** SportsDataIO commercial (injuries every
minute, lineups every 3 minutes with a confirmed flag, news, NBA.com ids;
price by quote); RotoWire API (quote); balldontlie $9.99 or $39.99 a month;
Fantasy Nerds $499 a year; Sportradar official (enterprise, betting use
needs written approval); X API pay-per-use for beat writers.

**NFL, free path:** the nflverse backbone (injuries daily, weekly rosters,
depth charts, snap counts every 6 hours, play-by-play and weekly stats,
schedules with lines and roof flags, `ff_playerids` and `players` for the id
crosswalk, FTN charting with attribution) plus Wikidata for coordinates.
Gaps: live news and the 90-minute inactives exist only at ESPN (Disney
terms) or Sleeper (non-commercial, once a day); routes run have no free
source.

**NFL, paid (needs approval):** a Sleeper commercial licence (richest id
crosswalk plus injury and practice fields; price unpublished); SportsDataIO
commercial (injuries, declared inactives, depth charts, news); RotoWire API;
FTN Data enterprise or Fantasy Points for in-season routes; Genius Sports or
Sportradar only if official Next Gen Stats are required.

**Unresolved:** whether the NBA publishes preseason injury PDFs; the pre-tip
window in which cdn.nba.com and ESPN expose starters; what Underdog's
lineup-status ids mean; Pinnacle's terms text; the exact NFL endpoint
behind nflverse injuries; Fantasy Points' commercial terms; X API prices.

## Decisions needed before Phase 1

1. **Sources.** Approve the free path per sport from Part 2, or name a paid
   feed to price. Nothing paid is used without a yes.
2. **Admin alert channel.** The tracker's alerts are admin-only; it needs a
   Discord channel id (or an existing admin channel) to post to.
3. **Ids on picks.** Agree to add `player_id` (NBA.com id, nflverse gsis id,
   ESPN id) and `model_version` columns to `nba_picks` and `nfl_picks` —
   additive columns, nothing posted changes.
4. **Grading rules per book.** Confirm the did-not-play rule to grade by:
   PrizePicks and Underdog void a player who does not play; a player who
   plays is graded on his stat, including 0. That changes the NFL "played
   but no touch" case from VOID to a graded 0 going forward (the record is
   not re-graded without a separate ruling).
5. **Polling cadence.** Confirm 30 minutes until two hours before the first
   game, then 5–10 minutes until the last game starts, game days only.

## Part 3 — Proposed shared tracker (for approval before Phase 1)

- **Tables.** `availability_events` (sport, player key and ids, team, game
  id, status before → after, detail, source, source time, observed time) and
  `player_ids` (our name key ↔ NBA.com id / gsis id ↔ ESPN id).
- **Polling.** Game days only, through the existing throttled proxy path
  with durable caching: every 30 minutes until two hours before the first
  tip or kickoff, then every 5–10 minutes until the last game starts. NBA
  statuses change up to tipoff; NFL inactives post about 90 minutes before
  kickoff; tennis withdrawals and walkovers come from the same loop reading
  the Sofascore event status the bot already reads.
- **Triggers.** A status change on a player with a posted pick, or a
  teammate or opponent on the same game, re-runs the affected projections in
  shadow, logs before and after with the event that caused it, and sends an
  admin-only alert. No member post and no pick change until approval.
- **Grading.** Log whether each pick's player actually played (minutes, or
  snaps), grade did-not-play by each book's rule, and keep the raw fact so
  a rule change can be re-graded.
- **Evaluation.** NBA and NFL sections in the Monday log mirroring tennis,
  plus the tracker's own timing: minutes from status change to shadow
  recalculation.
