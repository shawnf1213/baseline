# Baseline revamp: the multi-book research product (operator 2026-11-23)

**Operator's words.** He shared two screen recordings of the Props Edge mobile app, then said:

> "this is the direction baseline needs to go and i want to start immediately. i also want to
> begin on adding in esports as well which the screen recordings cover. they also cover multiple
> books since licensing is not needed, if they can be fetched any way that is absolutely fine,
> bookies are public to anyone over the designated age range for their given state. the screen
> recording covers many other things that will be needed for this baseline revamp"

He added that Props Edge's PC version is the same, but more in depth.

This file is the plan. Decisions are recorded in FREEZE_LOG (entry 104 onward).

## What the recordings show (the target, in Baseline's own design)

| Area | What it does |
|---|---|
| Onboarding | Five steps, each personalising the app: sports, books, bet types, experience, where you found us. Then plans. |
| Top navigation | Sport pills: NBA NFL NHL MLB WNBA NCAAF NCAAB Soccer Tennis UFC CS2 LoL VAL DOTA2. Under them, sub-tabs: Projections, Sheets, Insights, Players. |
| Bottom tabs | Props, Games, Popular, Pro, My Picks. |
| Props feed | One card per prop. Each card shows: <br>• the player, the matchup, team rank chips<br>• every book's line and price, with the implied %<br>• the best price<br>• hit-rate bars for L5, L10, L20, H2H and SZN<br>• "My Picks +" and a BET link<br>Sort chips: Chance, L5, L10, L20, H2H, SZN. |
| Prop page | • Stat chips (CS2: K / HS / A / D by map), with Performance, Matchup and Player Stats tabs<br>• Bar chart against the line, with window chips, average/median and outlier flags<br>• Alt lines, line movement, supporting stats, the game log and written insights<br>• CS2 only: team map win-rates and veto tendencies |
| Games | Moneyline, spread and total for each game, across books, with implied %. |
| Sheets | Ready-made tables for each sport: defense vs position, streaks, line shopping, line gaps, TD scorers. |
| Popular | Most-played props, with prices across books. |
| Pro | +EV feed, arbitrage, middles, alerts. |
| My Picks | A slip builder with share and export. |
| Account | Preferences, notifications, VIP Discord. |

Baseline keeps its own identity: the dark aurora colourway (FREEZE_LOG 102/103), its own projections and
records, its own words. It is not a copy of their screens. **The projection is what we have and they don't:**
every card carries our number, edge and confidence next to the books.

## Books: what answered on 11/23

The probe made one or two read-only GETs per book from the laptop. The scripts are in the session
scratchpad: `revamp/probe_books.py`, `probe_books2.py`, `probe_esports.py`.

| Book | Result | Player props |
|---|---|---|
| PrizePicks | open partner API (in use) | 32,026 projections, incl. CS2 204; standard/goblin/demon |
| Underdog | open `/v1/over_under_lines` (in use) | 7,128 lines with `american_price` per side; CS 201, DOTA 70, VAL 18 |
| Sleeper | open `api.sleeper.app/lines/available` | 2,998 lines with payout multipliers, `recent_performance`; CS 193 |
| FanDuel | live since 11/04 (`src/fanduel_props.py`) | NBA/NFL/tennis |
| DraftKings | nash `sportscontent` API, house curl_cffi client | NBA: 10 events; the points subcategory alone has 123 markets |
| Pinnacle | open guest arcadia API | NBA 383 / NHL 358 player specials; CS2 + Dota 2 match lines (NFL league 403'd) |
| BetRivers (Kambi) | open offering API (`rsiusnj`, `rsiuspa`) | about 750 offers per NBA game, 99 player criteria |
| Bovada | open coupon API | NBA events. The prop groups still need parsing. |
| Kalshi | open trade API | NBA/NFL/WNBA player "N+" markets |
| Polymarket, ProphetX, Novig | open, but game markets only, or GraphQL still to work out | later |
| BetMGM | wrong access id ("not allowed for application") | later: find the current public id |
| Caesars | 202 with an empty body (Akamai) | **blocked, skipped** |
| ParlayPlay | captcha page | **blocked, skipped** |
| Fanatics, ESPN BET/theScore, Hard Rock, Betr, Chalkboard, Pick6, betPARX, Bally | host or path unknown, or "No access" | later |
| bet365 | abandoned at the operator's instruction (08/26) | never |

**Rules for books:**
- **No bot challenge is ever solved.** A book that serves one (Cloudflare challenge, captcha, Akamai sensor) is skipped.
- The house client is curl_cffi `chrome124`, the same one FanDuel has used since 08/26. Never override its User-Agent.
- Every book's terms forbid automated access. The operator knows this and accepted it on 11/23 ("if they can be fetched any way that is absolutely fine").

## Esports stats: what answered on 11/23

| Game | Source | What it gives |
|---|---|---|
| CS2 | `api.bo3.gg` (no official API; open JSON, no challenge) | 77,693 matches. Each map has its name, score and rounds. Per-map player stats (`/games/{id}/players_stats`): kills, deaths, assists, headshots, first kills, KAST, ADR, rating, multikills. Team ranks. |
| CS2 | Valve Regional Standings (GitHub) | Official team ratings, for the opponent weight. |
| CS2 | Sleeper `recent_performance` | The book's own last-N per-map values for each CS line. |
| Dota 2 | OpenDota API (free tier) | Pro matches, and per-player kills/deaths/assists per game. |
| LoL | Leaguepedia Cargo API (CC BY-SA) | Per-game player K/D/A, champion and role. |
| Valorant | vlr.gg (HTML) | Match and player pages. Later: only 18 lines today. |
| — | HLTV | **Out:** Cloudflare challenge on every page (11/09). |

The operator's CS2 model requirements (11/09) still stand:
- performance on each map;
- performance against specific teams;
- an opponent weight factor;
- the player's role.

## How it is built: tracks, all dark until he names them

Each track runs in its own error boundary. Nothing touches tennis projections, the board, posting or records.

**A. Books layer** (`backend/src/books/`)
- One adapter per book, returning one normalised `Offer` row each (`schema.py`).
- The aggregator groups offers per (sport, player, market). For each group it computes:
  - the main line;
  - the best over and under price;
  - a no-vig fair probability from the sharp books (Pinnacle first), using the shared `core/odds.devig_two_way`;
  - each book's EV%.
- A store keeps the latest offers and appends a row whenever a line or price moves, for line-movement charts.
- `BOOKS_POLL` (default off) runs the poller.
- Member routes under `/api/books/*`.

**B. Esports** (`backend/esports/`), a sport module under the north star:
- CS2 first: the bo3.gg client, map/player store, line capture from PrizePicks/Underdog/Sleeper, results grading.
- The kills model: rounds on maps 1–2 × kills per round, with map, opponent, role and rank factors. It is a scenario mixture over map scores, copied from tennis.
- **Shadow only** (`ESPORTS_ENABLED` default off): it logs and grades, and never posts until he reviews it against actuals.
- Then Dota 2 (OpenDota), LoL (Leaguepedia), VAL.

**C. Hit rates everywhere.** L5/L10/L20/H2H/SZN for every prop line:
- NBA/NFL/tennis reuse the existing hit-rate modules;
- CS2 uses bo3.gg maps;
- new sports get a game-log source when they are added.

**D. The revamped surface** (website first, the app after he approves it):
- sport pills with esports, the Props / Games / Popular / Pro / My Picks tabs;
- the props feed;
- the prop page;
- Games;
- Sheets;
- onboarding personalisation;
- My Picks.

Production keeps today's site (`REVAMP` off). He looks at it on a Vercel preview URL built with the switch on.

**E. More sports** (NHL, MLB in season, WNBA, NCAAF/NCAAB, soccer, UFC). Each needs a stats source. NHL is first: Pinnacle, DraftKings, Kambi and Sleeper already price it, and `api-web.nhle.com` has game logs.

## Order of work (11/23)

1. The books layer: schema, adapters, aggregator, store, routes. Everything else reads from it.
2. The CS2 data layer and line capture (shadow), then the model.
3. The props feed and prop page on the website preview, reading the books layer and the existing projections and hit rates.
4. Games, Popular, Pro (EV/arbitrage/middles, from the books layer), Sheets, My Picks, onboarding.
5. The app, once the website preview is approved.

## Open for the operator, not blocking

- **The iOS app has carried no sportsbook prices so far** ("FanDuel stays off the app"). The revamp puts books on the app. That goes in front of App Review, and the app's age rating and description may need to change. He decides when the app part comes.
- **Plans and prices.** Props Edge sells three tiers ($24.99 / $29.99 / $59.99). Baseline keeps its current plans until he says otherwise.
