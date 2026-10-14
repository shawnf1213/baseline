# Seven shadow signals — Phase 0: data source report

Date: 2026-10-14. Status: **report only, nothing built.** Every signal ships
in shadow behind its own off-by-default backend flag (FREEZE_LOG entry 17).
Nothing in this phase touched a projection, a confidence, a qualification
or a ranking.

How to read the coverage numbers: today's slate (Tuesday 2026-10-14) is five
main-tour matches, so the live measurements below are a floor on sample size,
not a survey. Where a wider measurement exists from earlier probes it is
cited with its date. Terms-of-use notes are what the source's page says
today; none of this is legal advice.

## What the existing odds layer already provides

| Piece | What it does today |
|---|---|
| `get_match_moneyline_prob` (sofascore_client) | De-vigged (proportional) moneyline win probability from Sofascore's `/event/{id}/odds/1/all`, keyed by event id so it needs no name matching. Falls back to FanDuel when Sofascore has no upcoming event (since 2026-08-31). Consumed at `WINPROB_MARKET_WEIGHT = 0.7` by the Break Points, Fantasy Score and Games Won mixtures and the ace path. One book, no median, no capture timestamp stored. |
| `book_odds.py` (FanDuel, direct, curl_cffi) | Board of ~86 tennis events, one featured market each; `markets_for` reads one event's market set. Set betting, total games and game handicaps exist behind `tab=popular`, which the running code does not pass. |
| `GET /api/odds/coverage` | Shared-secret probe: walks up to N slate matches on FanDuel and counts market names (ace, break, total-games presence). Read-only, not scheduled. |
| `GET /api/odds/markets` | Shared-secret probe: enumerates every Sofascore odds market for one event. |
| Pinnacle guest API, Bovada | Probed 2026-08-26 (sets, games, moneyline; no props); not in code. |

Nothing odds-related is persisted. Signal 1 therefore has to add the capture
record (price, book, time) before any blend can be measured.

## Signal 1 — Market prices

| | |
|---|---|
| Sources | Sofascore odds (existing), FanDuel (existing client), Pinnacle guest API (probed, free), The Odds API (aggregator, paid) |
| Cost | Sofascore, FanDuel, Pinnacle: no fee. The Odds API: free tier 500 credits/month, then $30 (20K), $59 (100K), $119 (5M), $249 (15M) per month; tennis sport keys are per tournament so credits burn fast (2026-07 research). |
| Terms | Sofascore and FanDuel terms prohibit automated access; the whole pipeline already carries that exposure. The Odds API permits commercial display of odds and derived values, forbids redistribution as a raw feed, no attribution required. Pinnacle's guest-API terms not checked. |
| Freshness | Live pre-match prices. Rule: capture at board generation (the 2:45 PM ET warm and the 3 PM post), never after a match starts, and log the capture time. |
| ID matching | Sofascore: event id, exact. FanDuel and Pinnacle: surname pair join (doubles skipped). The Odds API: names, main tour only. |
| Coverage | Sofascore moneyline measured 100% on main tour and ITF on 2026-07-29, then collapsed to 1 in 8 on 2026-08-31 when the next-event lookup failed; FanDuel fallback covers that. FanDuel full menu (2026-08-30, 110 events, main draw plus ITF and Challenger): moneyline ~100%, **set betting present on main-draw events**, **match total games 82%**, per-player aces 5%, break points 0%. The Odds API: Grand Slams, 1000s "and more"; no Challenger or ITF keys. |
| Median across books | Only The Odds API returns several books per match; the free sources give one book each. Without the paid feed, "median" is the median of at most three (Sofascore, FanDuel, Pinnacle) on main tour and one on ITF. |
| Rule compliance | "Never use a market line to project the same prop" is implementable: the capture record will store, per prop, which inputs were allowed (moneyline and set betting only for Total Games and Games Won). |

**Decision needed:** whether to subscribe to The Odds API ($59/month tier is the realistic one) for multi-book medians on main tour, or run Signal 1 on the three free sources.

## Signal 2 — Surface Elo ratings

| | |
|---|---|
| Source | Tennis Abstract reports: `atp_elo_ratings.html`, `wta_elo_ratings.html` |
| Cost | Free, no API; two static pages. |
| Terms | No copyright, license or terms text on either page. The datasets they are computed from were published CC BY-NC-SA (non-commercial) and those repositories are gone. A commercial product reading a personal site's tables is a grey area; flagged, not resolved. |
| Freshness | "Updated weekly(ish)": ATP last update 2026-10-05, WTA 2026-10-12 as of today. Cache weekly; treat a page older than 14 days as missing. |
| Content | Overall Elo plus hElo, cElo, gElo, which Tennis Abstract already blends from overall and surface-only results; peak Elo and month; official rank. No surface sample sizes, so our own small-sample blend would use Sofascore per-surface match counts. |
| ID matching | By name against our resolver. Today's slate: 10 of 10 players matched. The list includes only players with 10+ tour, tour-qualifying, Challenger or ITF $50K+ matches in the last 52 weeks, so ITF $15K/$25K players will mostly be absent. |
| Coverage | ATP 550 players, WTA 519. Main tour: effectively complete. Challenger: high. ITF: partial by construction. |
| Opponent-quality fallback | The current lookup falls back to tournament level when a Sofascore ranking is missing; the Elo table gives a second rating for exactly those players. The match-rate lift will be logged per board. |

## Signal 3 — Fatigue and schedule

| | |
|---|---|
| Source | Sofascore, data already collected plus one field. |
| Minutes on court | `event.time.period1..N` are per-set durations in seconds on the event payload (verified today on a Wimbledon match: 3893 + 3810 + 2886 + 2982 s). Our cached snapshots must be checked for whether `time` is kept; if not, it is one field on the existing event fetch, not a new call. |
| Days since last match, consecutive weeks, depth last week, first match back | All derivable from `all_matches` dates and tournament names already in the cache. |
| Qualifying matches this week | Round detection already exists (`"qualif"` in the round/tournament blob). |
| Time zones crossed | `discord-bot/venue_tz.py` already derives the venue's IANA zone from the Sofascore event name; the previous tournament's zone comes from the same table. Reuse, do not re-derive. |
| Doubles this week | Not available from the singles player id: Sofascore files doubles under a pair id. Would need a name search inside the tournament's doubles events, one call per player per week. Partial coverage; logged as missing when absent. |
| Terms, cost | Existing Sofascore exposure, no new fetches except doubles. |

## Signal 4 — Weather and conditions

| | |
|---|---|
| Open-Meteo | Free tier is **non-commercial only**: "You may only use the free API services for non-commercial purposes"; subscriptions and ads count as commercial. Paid API plans (Standard 1M calls/month and up) permit commercial use; the pricing page does not publish the fee (billed through the customer portal). Data CC BY 4.0. |
| MET Norway Locationforecast | Free, data CC BY 4.0 with attribution, identifying User-Agent required, caching required (respect `Expires`), under 20 requests/second. Commercial use is not addressed on the terms page; CC BY 4.0 itself permits it with attribution. Global coverage. |
| NWS api.weather.gov | Free, US venues only. |
| Venue coordinates | None in the repo. `constants.py` has tournament names, an `INDOOR_TOURNAMENTS` fragment list and `ALTITUDE_TOURNAMENTS`; `venue_tz.py` resolves city to time zone but not to coordinates. A one-time city-to-coordinates table (~150 venues) is required; Nominatim allows light use with attribution for building it once. |
| Indoor flag | `INDOOR_TOURNAMENTS` exists and is incomplete; retractable-roof events (the Slams, Madrid, Shanghai) need a per-event decision. |
| Match time | Scheduled `startTimestamp` from Sofascore, converted to venue local time; forecast taken at board generation, 12 to 30 hours ahead of play. |
| Altitude | Stays in `ALTITUDE_TOURNAMENTS`; the weather signal reads temperature, wind and humidity only. |
| Coverage | Every outdoor match whose venue has coordinates. |

**Decision needed:** Open-Meteo paid plan, or MET Norway with attribution. I would not run Open-Meteo's free tier on a subscription product.

## Signal 5 — Match Charting Project

| | |
|---|---|
| Source | `JeffSackmann/tennis_MatchChartingProject` raw CSVs (existing `match_charting.py`, weekly cache, ~25 MB). Files for this signal: ServeDirection, ServeBasics, Rally (rally-length buckets with points won), ReturnOutcomes, ShotDirection, KeyPoints. |
| Cost | Free. |
| Terms | README: "licensed under a Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International License" and "Attribution is required. Non-commercial use only." **This is a blocker for a paid product as written.** The existing playstyle profiles carry the same exposure. Options: ask the author for permission, or keep MCP-derived output internal and never shown. |
| Freshness | Rows land within days of a charted match; files refresh roughly every 100 matches. |
| ID matching | By name, existing fuzzy match in the module. |
| Coverage | Bimodal: 1,734 players, median 2 charted matches, top 100 deep, Challenger and ITF empty (2026-08-18). Today's slate at the module's 8-match gate: 7 of 10 players have a profile, **2 of 5 matches have both**. Expect roughly a third of main-tour matches and almost no Challenger or ITF matches to qualify. |

**Decision needed:** permission from the author or an internal-only use; without one of those this signal should not be built.

## Signal 6 — Pressure and momentum

| | |
|---|---|
| Source | Sofascore. Set scores already cached give tiebreak counts and comeback-after-losing-set-one. **Point-by-point exists**: `/event/{id}/point-by-point` returns sets, games and points with `pointDescription` and point types (verified today), which is what "serving to stay in or win a set" needs. |
| Cost | Free; one call per past match per player, cached durably. A 30-match slate with a 20-match window is up to 1,200 calls on first load, then only new finished matches (about two per player per week). Must backfill gradually through the throttled proxy. |
| Terms | Existing Sofascore exposure. |
| Freshness | Final once a match ends. |
| ID matching | Event id, exact. |
| Coverage | Main tour and Challenger: point data present. ITF: often absent; logged as missing. Tiebreak and comeback rates from set scores: every match in the cache. |

## Signal 7 — Motivation and situation

| | |
|---|---|
| Nationality | Sofascore team payload `country.alpha3` (already read for Davis Cup ties). Needs wiring into the projection path; that is the build. |
| Home country | Venue country from the event name plus `venue_tz.py`'s country table. |
| Defending champion | Last year's same tournament, round F, won: derivable from Tennis Abstract match histories (main tour good, ITF partial) or from Sofascore's tournament-season events (more calls). |
| Points defended | Not available: no free source publishes the breakdown and the ATP/WTA sites prohibit scraping. Proposal: log "round reached last year" as the proxy and say so. |
| First match back after 30+ days, recent retirements, qualifier in main draw | All derivable from the cached match list, status codes 91/92 and the existing qualifying-round detection. |
| Terms, cost | Existing sources only. |

## Cross-cutting

- **Caps, recorded in FREEZE_LOG entry 17:** win probability ±8 points, projections ±8%, confidence ±6 points, per signal, enforced in code and logged when they bind.
- **Flags:** one backend setting per signal, off by default, read at pick time so a signal can be turned on without a deploy.
- **Logging:** per pick and per signal, the raw inputs, the adjustment, and the projection with only that signal applied, alongside the posted projection. Missing data logs as missing and adjusts nothing.
- **Fetching:** every new call goes through the throttled proxy path and the durable cache; the Elo pages and MCP files are weekly, weather is per board, point-by-point is incremental.
- **Weekly evaluation:** a section per signal in the Monday calibration log, post-guard picks only: hit rate current vs signal-only, lean flips and which side was right, mean distance to the actual, coverage, and the approved-signals combination.

## Decisions required before Phase 1

1. The Odds API subscription (yes/no) for Signal 1, or free sources only.
2. Weather provider: Open-Meteo paid, or MET Norway with attribution.
3. Match Charting Project licence: permission, internal-only, or drop Signal 5.
4. Tennis Abstract Elo: proceed on the page as is, or ask the author.
5. Confirm the caps (8 / 8% / 6) or set others.
