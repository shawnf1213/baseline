# Phase 4 — Signal 4, weather and conditions, in shadow

FREEZE_LOG entry 17. Shadow only: computed and logged with every tennis pick
as `signals.weather`, applied nowhere. Apply switch `SIGNAL_WEATHER_ENABLED`
(off) and the durable override through `/api/admin/signals`.

Operator rulings: weather from MET Norway with the required attribution, a
venue location table for every tournament on our calendar with an indoor or
outdoor flag, never Open-Meteo, altitude stays separate.

## Sources and terms (checked 2026-10-15)

| Source | Used for | Terms that shape the code |
|---|---|---|
| MET Norway Locationforecast 2.0 (`complete`) | the forecast at the venue | Identifying User-Agent with product name and website (`BaselineEV/1.0 (+https://baselineev.com)`); no browser imitation, which MET treats as abuse, so the client uses plain `requests` and goes direct rather than through the residential proxy, which would hide the identity MET asks for. Cache until `Expires`, revalidate with `If-Modified-Since`. Coordinates truncated to four decimals. Well under 20 requests a second (one at a time, ≥ 0.5 s apart; a 429 backs off 15 minutes). Licence NLOD 2.0 and CC BY 4.0; credit "Data from MET Norway". |
| Wikidata (search and entity APIs, query service once for country codes) | venue coordinates | Structured data is CC0: no attribution or share-alike obligation travels into our projections. Wikimedia User-Agent policy followed (`BaselineEV-venues/1.0 (+https://baselineev.com) python-requests`). One request a second, every answer durably cached. Nominatim, named in Phase 0, was not used: OpenStreetMap's ODbL would require an attribution notice on any member-facing number built from the coordinates. |
| Sofascore (existing client, paced) | each tournament's board-format name, venue city and country, groundType | One event read per tournament, at the backfill pace, durably cached. |

**Attribution.** `ATTRIBUTION = "Data from MET Norway (api.met.no), licensed
under CC BY 4.0 and NLOD 2.0"` is logged with every weather reading. Since
2026-10-15 the website's Projections tab shows the conditions READINGS to
members (operator ruling, FREEZE_LOG entry 17 "signal readings shown on the
website"), and every card that carries a forecast prints "Weather data from
MET Norway (CC BY 4.0)" under it (`match_context.conditions.credit`). The
multipliers and the signal-only projection are not shown.

## The venue table (`tennis_venues`, built inside the backend)

- **Calendar:** every tournament in the results corpus with a match in the
  last 400 days (ATP, WTA, Challenger, ITF men and women), plus tournament
  strings the record used that the corpus did not name.
- **Key:** the board's own tournament string, normalised, with qualifying
  folded into the main draw. Not the city: Paris hosts an outdoor clay Slam
  and an indoor hard Masters, and the indoor flag belongs to the tournament.
- **Coordinates:** Wikidata. A candidate needs coordinates, the right country
  where the country is known, and a description that reads as a settlement —
  the first kind-word in the description decides ("city in the state of São
  Paulo" is a city, "state of the United States" is a state). Ties go to the
  exact name, then population. ITF events carry no venue in Sofascore, so
  their city comes from the tournament name and must resolve to one
  settlement or stays unresolved. Never a guess.
- **Indoor flag:** Sofascore groundType across the tournament's matches, the
  hand-verified INDOOR_TOURNAMENTS list, and "(indoor)" in the name. TRUE from
  Sofascore is evidence; its "outdoor" is sometimes a default (Singapore WTA,
  2026-09-21), so an outdoor flag that rests on groundType alone for an event
  played October–March above 45°N is marked for review. Values: indoor,
  outdoor, mixed (both kinds of court used), unknown.
- **Roof:** informational, for events whose main court has a retractable roof.
- **Time zone:** the board's own venue clock (`venue_tz`).
- **Elevation:** Wikidata, reference only.
- **Team events** (Davis Cup, Billie Jean King Cup, United Cup, Laver Cup,
  Hopman Cup): multi-venue, weather logged as missing.
- **Maintenance:** the 05:30 ET daily job adds tournaments seen in the last
  21 days that the table does not have.

## What the signal logs per pick

1. Venue row (or missing: not in the table, unresolved, ambiguous,
   multi-venue).
2. Indoor decision: the board's per-match TRUE, then the table, then the
   INDOOR list. Indoor is a known zero ("indoor — no weather adjustment"),
   not missing. Mixed or unknown is missing — weather on a possibly-indoor
   court is never guessed.
3. Scheduled start (Sofascore next-event read, or the board row's start time
   the bot now passes); missing when absent or already started.
4. The MET forecast averaged over [start, start + 2 h]: temperature,
   humidity, wind and gusts, sea-level pressure, dew point, cloud,
   precipitation and its probability, with the forecast's issue time and the
   lead time. Air density from temperature, humidity and SEA-LEVEL pressure,
   so the venue's height never enters (altitude stays in
   ALTITUDE_TOURNAMENTS).
5. Provisional, declared multipliers (version 1), every term logged:

| | per °C (vs 20 °C) | per m/s of wind above 4 m/s | other |
|---|---|---|---|
| aces | +0.5 % | −1.5 % | |
| double faults | | +2 % | +0.5 % per °C below 12 °C |
| breaks | −0.25 % | +1 % | |

6. Signal-only projection: Aces and Double Faults are the posted projection
   times the multiplier; Break Points Won re-runs the prop's own fair line
   and mixture with the break base scaled; Fantasy Score re-runs its mixture
   with the ace and double-fault inputs scaled. For the two mixture props the
   re-run is done with and without the multipliers and the difference is
   added to the posted number, so a multiplier of 1 reproduces the posted
   projection exactly. Capped ±8 %. Total Games, Player Total Games Won and
   Break Points Saved log the conditions with no adjustment.

## The venue table as built (2026-10-15)

Built twice. The first build (11:30–12:33 ET) exposed three problems that
were fixed before anything relied on the table:

- **Roland Garros flagged indoor.** INDOOR_TOURNAMENTS' "paris" fragment
  (for the Paris Masters) matched "French Open, Paris, France". The list now
  applies to hard courts only, its own stated rule.
- **One board string, two tournaments.** "Stuttgart, Germany" is the ATP
  grass event and the WTA indoor clay event; Nottingham, Ostrava and Paris
  behave the same way. Indoor flags are now kept per surface
  (`indoor_by_surface`) and the lookup takes the request's surface.
- **Fetch failures cached as "unresolved"**, territories and constituent
  countries rejected (Hong Kong, Nouméa, Rotterdam), and Sofascore's
  transliterated cities ("Kitzbuehel") not found. All fixed.

It also showed that **WTA 125 (Sofascore category 871) was never in the
results corpus** — tournaments we post (Montreux, Ljubljana, Philadelphia,
Contrexéville) had no corpus rows. WTA 125 was added to the corpus, its last
400 days backfilled before the rebuild, and the rest of its five years
follows for the Elo pool. Davis Cup, Billie Jean King Cup and United Cup stay
a stated gap.

Second build (14:16–14:49 ET), 1,639 tournament keys from 1,717 calendar
tournaments; the full table is committed at `docs/signals/venues.csv`:

| Level | Venues | Resolved | Ambiguous | Unresolved | Indoor / outdoor / other |
|---|---|---|---|---|---|
| ATP and WTA tour | 95 | 95 (100 %) | 0 | 0 | 17 / 73 / 5 (4 differ by surface, Athens mixed) |
| WTA 125 | 60 | 60 (100 %) | 0 | 0 | 3 / 57 / 0 |
| Challenger | 212 | 211 | 0 | 1 (Soma Bay) | 31 / 181 / 0 |
| ITF | 1,270 | 936 (74 %) | 265 | 69 | 108 / 1,126 / 36 unknown |
| Record-only strings | 2 | 0 | 1 ("Washington") | 0 | Davis Cup is multi-venue |

ITF names carry no country, so a city that exists in several countries stays
unresolved by design. No ITF pick has been posted since mid-August.

Spot checks: Paris Masters indoor (hard), Roland Garros outdoor (clay);
Stuttgart clay indoor and grass outdoor; Basel, Vienna, Stockholm, Almaty,
Rotterdam, Singapore and the Tour Finals indoor; the four Slams, Indian
Wells, Miami, Madrid, Beijing, Shanghai, Wuhan and Tokyo outdoor with the
retractable roofs noted. Eighteen venues are marked for review (outdoor only
from groundType, played October–March above 45°N): sixteen ITF events such as
Le Havre and Créteil, plus Hamburg and one WTA 125 event; the signal logs
those as missing rather than applying weather.

## Verification (2026-10-15, production environment)

**Off / on, real venue rows.** The exported production table loaded into the
local lookup; each row run OFF, OFF again as a control, then ON, every key
diffed except `signals`. Posted projection, lean and confidence identical on
all three; the only other differences are the recency-weight float noise
present in the control.

| Match | Prop, line | Posted | Venue (how matched) | Conditions at the match window | Multipliers | Signal-only |
|---|---|---|---|---|---|---|
| Shnaider v Ostapenko | Break Points Won 4.5 | 6.0 OVER 67 | Wuhan, outdoor, roof noted (tournament key) | 23.4 °C, wind 2.4 m/s, humidity 78 %, 7.5 h ahead | breaks ×0.991 | 6.0 OVER, p_over 0.696 → 0.692 |
| Svitolina v Kartal | Double Faults 3.5 | 3.8 OVER 62 | Wuhan (board string empty — read from the event's own venue) | 24.2 °C, wind 2.3 m/s, 9 h ahead | double faults ×1.000 | 3.8 OVER |
| Shnaider v Ostapenko | Fantasy Score 18.5 | 20.5 OVER 56 | Wuhan | as above | aces ×1.017 | 20.5 OVER, p_over 0.563 → 0.564 |

**Live, posted picks.** The 3:00 PM board of 2026-10-15 — the first posted
under `2026.10.14-shared-wp` — logged four picks, each with market, Elo,
fatigue and weather in `picks.signals` (and the Tennis Abstract ablation on
the three Break Points Won picks), 3.4–7.7 KB per block:

| Pick | Venue | Conditions | Weather signal-only |
|---|---|---|---|
| ⭐ Bouzas Maneiro Break Points Won 5.5 (6.0 OVER 73) | Lisbon | 27.2 °C, wind 2.5 m/s | 6.0 OVER |
| Shnaider Break Points Won 4.5 (6.0 OVER 67) | Wuhan | 22.9 °C, wind 2.2 m/s | 6.0 OVER |
| Jodar Break Points Won 2.5 (2.0 UNDER 72) | Shanghai | 25.8 °C, wind 4.7 m/s | 2.0 UNDER |
| Chwalinska Double Faults 1.5 (2.1 OVER 73) | Wuhan | 24.0 °C, wind 2.2 m/s | 2.1 OVER |

Mild autumn conditions moved nothing at the posted precision today; the
multipliers are logged per pick for the weekly evaluation. MET's
precipitation probability is not published for these locations (logged as
missing); precipitation amount is.
