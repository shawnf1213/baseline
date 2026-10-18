"""
Court speed data — String Tension ST Pace Index values.

ST Pace Index is computed from real match data (ace rates + break-point
defence vs career baselines), calibrated against the ATP published CPI.
Source: stringtension.com

Speed-tier thresholds (ST / ATP scale):
  < 25         Very Slow
  25 – 32      Slow
  33 – 38      Average
  39 – 44      Fast
  > 44         Very Fast

CPR_NEUTRAL = 35 (mid-Average range). All prop formula adjustments are
relative to this neutral point, so the sign/direction of each factor
remains correct — only the magnitude changes with new court values.
"""

# ---------------------------------------------------------------------------
# Speed tier helper (used by props.py, main.py, and the test endpoint)
# ---------------------------------------------------------------------------
def get_speed_tier(cpr: float) -> str:
    if cpr < 25:  return "Very Slow"
    if cpr <= 32: return "Slow"
    if cpr <= 38: return "Average"
    if cpr <= 44: return "Fast"
    return "Very Fast"


# ---------------------------------------------------------------------------
# Year-over-year reference — courts with confirmed multi-year ST data.
# Used to show bettors when this year's surface plays significantly
# differently from what they may expect from historical mental models.
# Any gap >= 5 points triggers a YoY indicator in the UI.
# ---------------------------------------------------------------------------
ST_PACE_PREVIOUS_YEAR = {
    # Roland Garros dramatically faster in 2026 (new Dunlop ball)
    "Roland Garros":     {"prev": 24.2, "prev_year": 2025},
    "Roland Garros WTA": {"prev": 24.2, "prev_year": 2025},
}
ST_YOY_THRESHOLD = 5.0   # minimum change to show the indicator


# ---------------------------------------------------------------------------
# Court pace index — String Tension ST Pace Index values (confirmed)
# or best estimates where ST data is not yet published.
#
# Confirmed ST values are labelled [ST confirmed].
# Estimate values are labelled [ST estimate].
# ---------------------------------------------------------------------------
COURT_CPR = {
    # ── ATP Hard ──────────────────────────────────────────────────────────────
    "Australian Open":                   40,    # [ST estimate — no confirmed ST yet; keep prior value]
    "US Open":                           42.8,  # [ST confirmed, 2025]
    "Indian Wells":                      35.4,  # [ST confirmed, 2023] legacy name
    "Indian Wells Masters":              35.4,  # [ST confirmed, 2023]
    "Miami":                             40.6,  # [ST confirmed, 2023] legacy name
    "Miami Open":                        40.6,  # [ST confirmed, 2023]
    "Cincinnati":                        38,    # [ST estimate]
    "Cincinnati Masters":                38,    # [ST estimate]
    "Canada Montreal":                   38,    # [ST estimate] legacy name
    "Canadian Open (Montreal/Toronto)":  38,    # [ST estimate]
    "Canadian Open":                     38,    # [ST estimate] Masters — Montreal/Toronto alternate, either city
    "Canadian Open Toronto":             38,    # [ST estimate] alt name
    "Vienna":                            37,    # [ST estimate]
    "Vienna Open":                       37,    # [ST estimate]
    "Basel":                             38,    # [ST estimate] legacy name
    "Swiss Indoors Basel":               38,    # [ST estimate]
    "Rotterdam":                         37,    # [ST estimate]
    "Rotterdam Open":                    37,    # [ST estimate]
    "Doha":                              35,    # [ST estimate] legacy name
    "Qatar Open Doha":                   35,    # [ST estimate]
    "Dubai":                             36,    # [ST estimate] legacy name
    "Dubai Duty Free Championships":     36,    # [ST estimate]
    "ATP Finals":                        39,    # [ST estimate] legacy name
    "ATP Finals Turin":                  39,    # [ST estimate]
    "Paris Masters":                     39,    # [ST estimate]
    "Paris Bercy":                       39,    # [ST estimate] legacy alias
    "Dallas Open":                       37,    # [ST estimate]
    "Delray Beach Open":                 37,    # [ST estimate]
    "Adelaide International":            38,    # [ST estimate]
    "Auckland Open":                     37,    # [ST estimate]
    "Acapulco Open":                     38,    # [ST estimate]
    "Washington Citi Open":              39,    # [ST estimate — fast outdoor hard]
    "Washington DC Open":                39,    # [ST estimate] alt name
    "Los Cabos Open":                    37,    # [ST estimate]
    "Winston-Salem Open":                38,    # [ST estimate]
    "Athens Open":                       38,    # [ST estimate — Hellenic Championship, indoor hard]
    "Hellenic Championship Athens":      38,    # [ST estimate] alt name
    "Tokyo Japan Open":                  38,    # [ST estimate]
    "Shanghai Masters":                  36,    # [ST estimate]
    "Stockholm Open":                    39,    # [ST estimate]
    "Antwerp European Open":             39,    # [ST estimate] (event moved to Brussels for 2026)
    # ── 2026 fall Asian + indoor swing (calendar coverage; live ST overrides once played) ──
    # Sofascore names these "City, Country", so keys are CITY-FIRST to match resolve_court_name.
    "Chengdu Open":                      36,    # [ST estimate — outdoor hard, China (250, Sept)]
    "Hangzhou Open":                     36,    # [ST estimate — outdoor hard, China (250, Sept)]
    "Beijing":                           37,    # [ST estimate — China Open ATP 500, outdoor hard]
    "Beijing Open":                      37,    # alt
    "Tokyo":                             38,    # [ST estimate — Japan Open ATP 500] city alias of "Tokyo Japan Open"
    "Almaty Open":                       38,    # [ST estimate — indoor hard, Kazakhstan (250, Oct)]
    "Almaty":                            38,    # city alias
    "Brussels":                          39,    # [ST estimate — European Open, indoor hard (250, Oct; moved from Antwerp)]
    "Brussels European Open":            39,    # alt
    "Memphis Open":                      36,    # [ST estimate — hard, US (Challenger/125)]
    "Challenger Hard (Generic)":         36,    # [ST estimate — user specified]

    # ── ATP Clay ─────────────────────────────────────────────────────────────
    "Roland Garros":                     37.7,  # [ST confirmed, 2026 — significantly faster than 2025 (24.2)]
    "Monte Carlo":                       30.4,  # [ST confirmed, 2026] legacy name
    "Monte Carlo Masters":               30.4,  # [ST confirmed, 2026]
    "Madrid":                            31.9,  # [ST confirmed, 2026] legacy name
    "Madrid Open":                       31.9,  # [ST confirmed, 2026]
    "Barcelona":                         27.2,  # [ST confirmed, 2026] legacy name
    "Barcelona Open":                    27.2,  # [ST confirmed, 2026]
    "Rome":                              29.6,  # [ST confirmed, 2026] legacy name
    "Italian Open Rome":                 29.6,  # [ST confirmed, 2026]
    "Hamburg":                           28.4,  # [ST confirmed, 2026] legacy name
    "Hamburg Open":                      28.4,  # [ST confirmed, 2026]
    "Munich":                            29.1,  # [ST confirmed, 2026] legacy name
    "Munich Open":                       29.1,  # [ST confirmed, 2026]
    "Geneva":                            31.2,  # [ST confirmed, 2026] ATP clay legacy name
    "Geneva Open":                       31.2,  # [ST confirmed, 2026]
    "Lyon":                              26,    # [ST estimate — no confirmed value]
    "Lyon Open":                         26,    # [ST estimate]
    "Buenos Aires Open":                 25,    # [ST estimate]
    "Rio Open":                          26,    # [ST estimate]
    "Santiago Open":                     24,    # [ST estimate]
    "Houston Clay":                      27,    # [ST estimate]
    "Estoril Open":                      27,    # [ST estimate]
    "Marrakech Open":                    24,    # [ST estimate]
    "Bastad Open":                       27,    # [ST estimate — slow Scandinavian clay]
    "Umag Open":                         27,    # [ST estimate — slow coastal clay]
    "Gstaad Open":                       31,    # [ST estimate — ALTITUDE ~1050m, highest stop on tour]
    "Kitzbuhel Open":                    29,    # [ST estimate — ALTITUDE ~800m]
    "Challenger Clay Europe (Generic)":  26,    # [ST estimate — user specified 26]
    "Challenger Clay South America (Generic)": 26,
    "Bordeaux Challenger":               24,    # [ST estimate]
    "Braunschweig Challenger":           24,    # [ST estimate]
    "Valencia Challenger":               24,    # [ST estimate]
    "Monza Challenger":                  24,    # [ST estimate]
    "Aix-en-Provence Challenger":        24,    # [ST estimate]
    "Sanremo Challenger":                24,    # [ST estimate]
    "Geneva Challenger":                 26,    # [ST estimate]

    # ── ATP Grass (ST Pace Index, confirmed/estimated) ─────────────────────────
    # Per Tennis Abstract Serve Impact: Stuttgart is the FASTEST grass on tour
    # (faster than Wimbledon), then Halle ~ Queens, then the rest.
    "Wimbledon":                         36.1,  # [ST confirmed 2025] Average
    "Stuttgart":                         40,    # [ST est] Fastest grass (Serve Impact highest) — Fast
    "Stuttgart Grass":                   40,    # legacy/alt name
    "Halle":                             38,    # [ST est] Serve Impact 1.10
    "Halle Open":                        38,    # alt name
    "Queens Club":                       37,    # [ST est] Serve Impact 1.08, legacy name
    "Queens Club Championships":         37,    # [ST est]
    "s-Hertogenbosch":                   36,    # [ST est] Libema Open
    "Hertogenbosch Open":                36,    # [ST est] alt name
    "Libema Open":                       36,    # alt name
    "Mallorca":                          36,    # [ST est] ~Wimbledon speed
    "Mallorca Championships":            36,    # alt name
    "Eastbourne":                        35,    # [ST est] slightly slower than Wimbledon, legacy name
    "Eastbourne International":          35,    # [ST est]
    "Birmingham":                        34,    # [ST est] Challenger 125 grass, Edgbaston Priory
    "Birmingham Challenger":             34,    # alt name
    "Ilkley Challenger":                 34,    # [ST est]
    "Nottingham":                        34,    # [ST est] Rothesay Open Nottingham, ATP 125 / WTA 250
    "Nottingham Open":                   34,    # alt name
    "Rothesay Open Nottingham":          34,    # full name
    "Nottingham Challenger":             34,    # legacy alt name

    # ── WTA Hard ─────────────────────────────────────────────────────────────
    # Roland Garros and Wimbledon WTA share the same court as ATP — same ST values.
    # Other WTA hardcourt values are adjusted ~1-2 slower than ATP equivalents
    # (women's game generates fewer aces, calibration is slightly different).
    "Australian Open WTA":               38,
    "US Open WTA":                       41.5,  # same venue, slightly adjusted for WTA
    "Indian Wells WTA":                  34.5,
    "Miami Open WTA":                    39.5,
    "Cincinnati WTA":                    37,
    "Canadian Open WTA":                 37,
    "Wuhan Open":                        36,
    "China Open Beijing":                36,
    "WTA Finals":                        37,
    "Dubai WTA":                         36,
    "Doha WTA":                          35,
    "Adelaide WTA":                      37,
    "Auckland WTA":                      36,
    "Acapulco WTA":                      37,
    "San Jose WTA":                      36,
    "Washington WTA":                    39,    # [ST estimate — WTA 500, fast outdoor hard]
    "Washington DC Open WTA":            39,    # [ST estimate] alt name
    "Tokyo Pan Pacific":                 37,
    "Osaka WTA":                         36,
    "Linz WTA":                          38,
    "Guadalajara WTA":                   37,    # [ST estimate]
    "Monterrey WTA":                     37,    # [ST estimate — generic until confirmed]
    "Cleveland WTA":                     37,    # [ST estimate — generic until confirmed]
    "Athens Open WTA":                   37,    # [ST estimate — generic until confirmed]
    "WTA 125 Hard (Generic)":            36,    # [ST estimate — user specified 36]
    "Austin WTA 125":                    36,
    "Jiangxi Open WTA 125":              36,
    # ── 2026 fall Asian swing (calendar coverage; live ST overrides once played) ──
    # City-first keys to match Sofascore's "City, Country" tournament names.
    "Seoul WTA":                         37,    # Korea Open, WTA 250 hard (Sept)
    "Korea Open WTA":                    37,    # alt
    "Beijing WTA":                       36,    # China Open, WTA 1000 outdoor hard (city match)
    "Tokyo WTA":                         37,    # Toray Pan Pacific, WTA 500 hard (city match)
    "Ningbo WTA":                        36,    # Ningbo Open, WTA 500 hard (Oct)
    "Ningbo Open WTA":                   36,    # alt
    "Guangzhou WTA":                     36,    # Guangzhou Open, WTA 250 hard (Oct)
    "Guangzhou Open WTA":                36,    # alt
    "Chennai WTA":                       36,    # Chennai Open, WTA 250 hard (Nov, new event)
    "Chennai Open WTA":                  36,    # alt
    "Hong Kong WTA":                     36,    # Prudential Hong Kong, WTA 250 hard (Nov)
    "Hong Kong Open WTA":                36,    # alt
    "Jiujiang WTA":                      36,    # Jiangxi Open (Jiujiang), WTA hard
    "Vancouver WTA":                     36,    # WTA 125 hard (on the live 2026 board)

    # ── WTA Clay ─────────────────────────────────────────────────────────────
    "Roland Garros WTA":                 37.7,  # [ST confirmed, 2026 — same court as ATP]
    "Madrid Open WTA":                   31.0,
    "Italian Open WTA Rome":             28.5,
    "Stuttgart WTA":                     27,
    "Hamburg WTA":                       28.4,  # [ST confirmed, 2026 — same court as ATP Hamburg]
    "Prague Open WTA":                   27,    # [ST estimate]
    "Rabat WTA":                         23,
    "Strasbourg WTA":                    24,
    "Warsaw WTA":                        24,
    "Budapest WTA":                      23,
    "Bastad WTA":                        23,
    "Palermo WTA":                       23,
    "San Jose Clay WTA":                 25,
    "Bogota WTA":                        23,
    "Trophee Clarins Paris WTA 125":     23,
    "Catalonia Open WTA 125":            23,
    "Huzhou Open WTA 125 Clay":          23,
    "Emilia-Romagna WTA 125 Clay":       23,
    "Targu Mures WTA 125":               26,    # WTA 125 clay, Romania (on the live 2026 board)
    "Iasi Open WTA":                     24,    # [ST estimate — clay, Romania (WTA 250, late July)]
    "WTA 125 Clay (Generic)":            26,    # [ST estimate — user specified 26]
    # October's Mallorca event is a WTA 125 on CLAY, not the June grass event
    # ("Mallorca WTA", 36). Listed so it can be chosen by name; pace is the
    # generic WTA 125 clay estimate until a measured index exists (2026-10-17).
    "Mallorca WTA 125 Clay":             26,    # [ST est = WTA 125 clay generic]

    # ── WTA Grass (ST Pace Index — same venues as ATP) ─────────────────────────
    "Wimbledon WTA":                     36.1,  # [ST confirmed 2025] same court as ATP
    "Queens Club WTA":                   37,    # [ST est] WTA 500 — women play the week before men (Jun 8 2026)
    "Bad Homburg WTA":                   36,    # [ST est] WTA 500
    "Eastbourne WTA":                    35,    # [ST est]
    "Birmingham WTA":                    34,    # [ST est] WTA 125, Edgbaston Priory (same venue as ATP)
    "s-Hertogenbosch WTA":               36,    # [ST est] Libema Open
    "Hertogenbosch WTA":                 36,    # alt name
    "Mallorca WTA":                      36,    # [ST est]
    "Ilkley WTA 125 Grass":              34,    # [ST est]
    "Nottingham WTA":                    34,    # [ST est] Rothesay Open Nottingham, WTA 250 (same venue as ATP 125)
    "Nottingham Open WTA":               34,    # alt name
    "Berlin WTA":                        35,    # [ST est] bett1open Berlin, WTA 500 on grass (LTTC Rot-Weiss)
    "bett1open":                         35,    # alt name
    "bett1open Berlin":                  35,    # alt name
}

# ── Tournaments offered in the pickers, split by tour and surface ────────────
# THE ONE LIST. The bot, the web app and the Streamlit picker each kept their own
# copy of this and they drifted: the bot offered 43 tournaments while the web app
# offered 118. A name the bot didn't offer couldn't be picked, so the same
# matchup priced off a real court pace index on the site and off a generic
# surface fallback in Discord — a pace of 36 against 37 is enough to flip a serve
# profile tier and move a projection. Every name here is a literal COURT_CPR key,
# so a pick from any client resolves to a real pace index rather than CPR_NEUTRAL.
#
# The tour split is not cosmetic. Indian Wells Masters and Indian Wells WTA are
# separate keys with separate pace, and a WTA user should never be offered
# Vienna. Clients that know the tour filter on it; clients that don't read
# COURTS_BY_SURFACE below, where the names themselves disambiguate.
TOURNAMENTS_BY_TOUR = {
    "ATP": {
        "Hard": [
            "Australian Open", "US Open", "Indian Wells Masters",
            "Miami Open", "Cincinnati Masters", "Canadian Open",
            "Vienna Open", "Swiss Indoors Basel", "Rotterdam Open",
            "Qatar Open Doha", "Dubai Duty Free Championships",
            "ATP Finals Turin", "Paris Masters", "Dallas Open",
            "Delray Beach Open", "Adelaide International", "Auckland Open",
            "Acapulco Open", "Washington DC Open", "Los Cabos Open",
            "Winston-Salem Open", "Athens Open", "Tokyo Japan Open",
            "Shanghai Masters", "Stockholm Open", "Antwerp European Open",
            "Challenger Hard (Generic)",
        ],
        "Clay": [
            "Roland Garros", "Monte Carlo Masters", "Madrid Open",
            "Barcelona Open", "Italian Open Rome", "Hamburg Open",
            "Munich Open", "Geneva Open", "Lyon Open", "Buenos Aires Open",
            "Rio Open", "Santiago Open", "Houston Clay", "Estoril Open",
            "Marrakech Open", "Bastad Open", "Umag Open", "Gstaad Open",
            "Kitzbuhel Open", "Challenger Clay Europe (Generic)",
            "Challenger Clay South America (Generic)", "Bordeaux Challenger",
            "Braunschweig Challenger", "Valencia Challenger",
            "Monza Challenger", "Aix-en-Provence Challenger",
            "Sanremo Challenger", "Geneva Challenger",
        ],
        "Grass": [
            "Wimbledon", "Stuttgart", "Halle", "Queens Club Championships",
            "s-Hertogenbosch", "Mallorca", "Eastbourne International",
            "Birmingham", "Nottingham",
        ],
    },
    "WTA": {
        "Hard": [
            "Australian Open WTA", "US Open WTA", "Indian Wells WTA",
            "Miami Open WTA", "Cincinnati WTA", "Canadian Open WTA",
            "Wuhan Open", "China Open Beijing", "WTA Finals", "Dubai WTA",
            "Doha WTA", "Adelaide WTA", "Auckland WTA", "Acapulco WTA",
            "San Jose WTA", "Washington WTA", "Tokyo Pan Pacific",
            "Osaka WTA", "Linz WTA", "Guadalajara WTA", "Monterrey WTA",
            "Cleveland WTA", "Athens Open WTA", "WTA 125 Hard (Generic)",
            "Austin WTA 125", "Jiangxi Open WTA 125",
        ],
        "Clay": [
            "Roland Garros WTA", "Madrid Open WTA", "Italian Open WTA Rome",
            "Stuttgart WTA", "Hamburg WTA", "Prague Open WTA", "Rabat WTA",
            "Strasbourg WTA", "Warsaw WTA", "Budapest WTA", "Bastad WTA",
            "Palermo WTA", "San Jose Clay WTA", "Bogota WTA",
            "Trophee Clarins Paris WTA 125", "Catalonia Open WTA 125",
            "Huzhou Open WTA 125 Clay", "Emilia-Romagna WTA 125 Clay",
            "Mallorca WTA 125 Clay", "WTA 125 Clay (Generic)",
        ],
        "Grass": [
            "Wimbledon WTA", "Queens Club WTA", "Bad Homburg WTA",
            "s-Hertogenbosch WTA", "Mallorca WTA", "Eastbourne WTA",
            "Birmingham WTA", "Nottingham WTA", "Berlin WTA",
        ],
    },
}

# Surface → every tournament played on it, both tours, first-seen order. DERIVED
# — never hand-edit this. It is what a caller that has no tour to filter on sees.
COURTS_BY_SURFACE = {
    surf: list(dict.fromkeys(
        name
        for tour in TOURNAMENTS_BY_TOUR.values()
        for name in tour.get(surf, [])))
    for surf in ("Hard", "Clay", "Grass")
}


def tournaments_payload():
    """The tour/surface map with each tournament's court pace index attached.

    Served to the bot and the web app so that neither has to keep a copy that
    can go stale. A name missing from COURT_CPR is dropped rather than shipped
    with a null: a client that is offered a tournament is entitled to assume the
    backend can actually price it.
    """
    out = {}
    for tour, surfaces in TOURNAMENTS_BY_TOUR.items():
        out[tour] = {
            surf: [{"name": n, "cpr": COURT_CPR[n]}
                   for n in names if n in COURT_CPR]
            for surf, names in surfaces.items()
        }
    return out


CPR_NEUTRAL = 35

# Generic surface defaults for when no specific court is selected
GENERIC_SURFACE_CPR   = {"Hard": 36, "Clay": 26, "Grass": 34}
GENERIC_TIER_LABEL    = {"Hard": "Average", "Clay": "Slow", "Grass": "Average"}


def _norm_court(s: str) -> str:
    """Lowercase, accent-fold, drop ATP/WTA tour tags and punctuation."""
    import re as _re
    import unicodedata as _ud
    s = "".join(c for c in _ud.normalize("NFKD", s or "") if not _ud.combining(c))
    s = _re.sub(r"\b(atp|wta)\b", " ", s.lower())
    return _re.sub(r"[^a-z0-9 ]", " ", s).strip()


# ── Indoor hard-court tournaments (NEW SIGNAL 1) ─────────────────────────────
# Indoor hard plays measurably faster than outdoor hard — no wind, truer
# bounce, harder-to-read serve in artificial light — which favours servers.
# This is an ADDITIVE flag layered on top of COURT_CPR; it does NOT change any
# CPR value. Normalised name fragments (clay/grass are always outdoor).
INDOOR_TOURNAMENTS = (
    # NB: _norm_court strips the "atp"/"wta" tag, so "ATP Finals" normalises to
    # "finals" — match on "finals" (year-end finals are indoor) not "atp finals".
    "paris", "finals", "vienna", "basel", "rotterdam",
    "dallas", "antwerp", "sofia", "montpellier",
    # 2026 fall indoor-hard events (Stockholm was previously missing here):
    "stockholm", "almaty", "brussels",
    # Singapore WTA — added 2026-09-21 (operator). Sofascore labels the event
    # "Singapore WTA, hard (indoor)" and it was being priced as an OUTDOOR hard
    # court, so the whole Asia-swing card ran without the indoor adjustment
    # (aces +6.5%, break points -4%). Caught on the day the board was already
    # posting Singapore plays.
    "singapore",
)
# NOT ADDED, and deliberately: Seoul, Tokyo, Beijing. They are on the same swing
# and it is tempting to sweep them in, but that is exactly how "australian open",
# "doha" and "dubai" got here — assumed indoor, never checked, and applying an
# unvalidated adjustment to open-air events for months. Each one needs its own
# confirmation before it goes on this list.
# REMOVED 2026-09-19: "australian open", "doha", "dubai". All three are OUTDOOR
# hard events and were being given the indoor treatment — aces +6.5%, break
# points -4% — on every match played at them. The Australian Open has
# retractable roofs over three courts, closed for rain and extreme heat; that is
# not an indoor tournament, and the roof is shut for a minority of matches on a
# minority of courts. Doha and Dubai are open-air desert hard courts.
#
# Nothing in the graded record measured this either way: across 517 picks with a
# recorded result there is not ONE indoor-hard pick, because the record starts in
# June and the indoor swing is October-November. So these three were applying an
# unvalidated adjustment to events that are not indoor, and the first real test
# of the indoor numbers arrives with Antwerp, Stockholm, Vienna, Basel and Paris
# in a few weeks.


# ── Tournament EDITIONS Sofascore files on the wrong ground (2026-10-18) ──────
# Sofascore takes a match's ground from the UNIQUE tournament, and a unique
# tournament keeps its ground when the event moves. Lyon (unique tournament
# 2498, ATP 250) was the May clay event. The 2026 edition is played in October
# on an indoor hard court (operator, 2026-10-18: "hes playing on an indoor hard
# court"), and every Lyon match, qualifying included, still arrives as
# "Red clay", on the match and on the tournament, so the keyword fallback was
# never even reached. Otto Virtanen's Fantasy Score UNDER 22.0 on the 10/18
# board was priced on it: clay 14.0 UNDER at 70, hard 22.0 OVER at 51.
#
# Keyed on the unique tournament AND a date window, so the edition is corrected
# and the event's real clay history is not. `name` is the normalised fragment
# the court-name paths (the indoor flag, the board pricer) match on when they
# have no tournament id. An entry here beats Sofascore.
EDITION_GROUND_OVERRIDES = (
    {"utid": 2498, "name": "lyon", "from": "2026-09-01", "to": "2026-12-31",
     "surface": "Hard", "indoor": True},
)


def edition_ground_override(utid=None, name: str = None, ts=None):
    """{'surface', 'indoor'} for a tournament edition Sofascore files on the
    wrong ground, else None. Matched on the unique-tournament id when one is
    given (and ONLY then), otherwise on the normalised name fragment. ``ts`` is
    the match's epoch start; it defaults to now."""
    import time as _time
    from datetime import datetime, timezone
    try:
        when = datetime.fromtimestamp(float(ts) if ts else _time.time(),
                                      tz=timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return None
    n = _norm_court(name or "") if name else ""
    for o in EDITION_GROUND_OVERRIDES:
        if not (o["from"] <= when <= o["to"]):
            continue
        if utid is not None:
            if str(utid) == str(o["utid"]):
                return {"surface": o["surface"], "indoor": o["indoor"]}
            continue
        if n and o["name"] in n:
            return {"surface": o["surface"], "indoor": o["indoor"]}
    return None


def is_indoor_court(court_name: str) -> bool:
    """True when the (resolved) tournament name is one of the indoor hard-court
    events. Caller must additionally gate on surface == 'Hard' before applying
    the indoor serve adjustment / badge."""
    n = _norm_court(court_name or "")
    if not n:
        return False
    _ov = edition_ground_override(name=court_name)
    if _ov is not None:
        return bool(_ov.get("indoor"))
    return any(frag in n for frag in INDOOR_TOURNAMENTS)


# ── High-altitude venues (ACE-only modifier) ─────────────────────────────────
# Thin air makes serves travel faster, so aces run higher at altitude. This is
# an ADDITIVE ace-projection modifier layered on top of COURT_CPR — it does NOT
# change the CPI itself (mirrors the indoor Signal-1 pattern). Value = fractional
# ace boost. Normalised (accent-folded, tour-tag-stripped) name fragments.
ALTITUDE_TOURNAMENTS = {
    "madrid":    0.05,   # ~667m — high, ace-friendly clay
    "gstaad":    0.05,   # ~1050m — highest stop on tour
    "kitzbuhel": 0.025,  # ~800m — smaller altitude bump
}


def altitude_ace_factor(court_name: str) -> tuple:
    """Return (multiplier, pct) for a high-altitude venue's ACE projection —
    e.g. (1.05, 5) — or (1.0, 0) when the venue is not at altitude. Aces only.
    Does NOT change the CPI; caller applies the multiplier to the ace projection
    and shows an ALTITUDE badge when pct > 0."""
    n = _norm_court(court_name or "")
    if not n:
        return 1.0, 0
    for frag, pct in ALTITUDE_TOURNAMENTS.items():
        if frag in n:
            return 1.0 + pct, round(pct * 100)
    return 1.0, 0


# The surface of every COURT_CPR key that the user-facing lists above do not
# carry (alternate spellings and events the pickers leave out). Filed so the
# surface rule in resolve_court_name can tell "Brussels" (hard, 39) from
# "Nottingham Open" (grass, 34) when Sofascore sends only a city.
COURT_SURFACE_ALIASES = {
    **{k: "Hard" for k in (
        "Indian Wells", "Miami", "Cincinnati", "Canada Montreal",
        "Canadian Open (Montreal/Toronto)", "Canadian Open Toronto", "Vienna",
        "Basel", "Rotterdam", "Doha", "Dubai", "ATP Finals", "Paris Bercy",
        "Washington Citi Open", "Hellenic Championship Athens", "Chengdu Open",
        "Hangzhou Open", "Beijing", "Beijing Open", "Tokyo", "Almaty Open",
        "Almaty", "Brussels", "Brussels European Open", "Memphis Open",
        "Washington DC Open WTA", "Seoul WTA", "Korea Open WTA", "Beijing WTA",
        "Tokyo WTA", "Ningbo WTA", "Ningbo Open WTA", "Guangzhou WTA",
        "Guangzhou Open WTA", "Chennai WTA", "Chennai Open WTA", "Hong Kong WTA",
        "Hong Kong Open WTA", "Jiujiang WTA", "Vancouver WTA")},
    **{k: "Clay" for k in (
        "Monte Carlo", "Madrid", "Barcelona", "Rome", "Hamburg", "Munich",
        "Geneva", "Lyon", "Targu Mures WTA 125", "Iasi Open WTA")},
    **{k: "Grass" for k in (
        "Stuttgart Grass", "Halle Open", "Queens Club", "Hertogenbosch Open",
        "Libema Open", "Mallorca Championships", "Eastbourne",
        "Birmingham Challenger", "Ilkley Challenger", "Nottingham Open",
        "Rothesay Open Nottingham", "Nottingham Challenger", "Hertogenbosch WTA",
        "Ilkley WTA 125 Grass", "Nottingham Open WTA", "bett1open",
        "bett1open Berlin")},
}


def _court_surface_map() -> dict:
    """{court key: 'Hard'|'Clay'|'Grass'} from TOURNAMENTS_BY_TOUR plus the
    aliases above."""
    out = {}
    for tour_map in TOURNAMENTS_BY_TOUR.values():
        for surf, names in tour_map.items():
            for name in names:
                out.setdefault(name, surf)
    for name, surf in COURT_SURFACE_ALIASES.items():
        out.setdefault(name, surf)
    return out


def resolve_court_name(raw: str, tour: str = "ATP", surface: str = None) -> str:
    """Map a free-form tournament name (e.g. Sofascore's 'Bad Homburg, Germany')
    to a canonical COURT_CPR key (e.g. 'Bad Homburg WTA') so the right ST Pace
    Index is used. Exact COURT_CPR keys pass straight through unchanged, so the
    website and /prop (which already send canonical keys) are unaffected.

    The city/core is taken from the part before the first comma, then matched
    against COURT_CPR keys; when both an ATP and a WTA variant exist (e.g.
    'Wimbledon' vs 'Wimbledon WTA'), the one matching ``tour`` is preferred.
    Returns ``raw`` unchanged if nothing matches (downstream then uses the
    generic surface default).

    THE SURFACE MUST AGREE (2026-10-17). A city can host events on different
    surfaces: October's Mallorca is a WTA 125 on clay, and "Mallorca, Spain"
    was resolving to the June GRASS event ("Mallorca WTA", pace 36), so the
    10/18 ⭐ (Samson BP UNDER 5.5, 5.0 at 72) was priced on a grass-speed court
    while the website's Projections tab, run on the generic clay court (26),
    said OVER 6.0 at 62. When ``surface`` is given, a city match is accepted
    only if that court is NOT filed under a different surface: courts on the
    same surface are preferred, a court with no filed surface is still
    accepted (a future addition must not silently lose its pace), and a court
    filed under another surface is never used. With nothing left the name stays
    unresolved and the generic surface pace applies.
    """
    if not raw or raw in ("None",):
        return ""
    surf = (surface or "").strip().title()
    if raw in COURT_CPR:            # already canonical
        # ...but on the right SURFACE (FREEZE_LOG 27): a canonical key used to
        # skip the surface rule, so "Lyon Open" sent with Hard (Lyon's October
        # indoor edition) still priced at the May clay pace. A canonical court
        # filed under another surface now falls to the generic surface pace.
        if surf in ("Hard", "Clay", "Grass"):
            _filed = _court_surface_map().get(raw)
            if _filed and _filed != surf:
                return ""
        return raw
    core = _norm_court(raw.split(",")[0])
    if not core:
        return raw
    is_wta = (tour or "").upper() == "WTA"
    # Sofascore names that no table key spells (FREEZE_LOG 27). "French Open,
    # Paris, France" left Roland Garros on the generic clay pace AND outside
    # GRAND_SLAMS (ATP main draws priced best of three); the Tour Finals in
    # Turin and Riyadh fell to the generic hard pace.
    _alias = {"french open": "Roland Garros",
              "tour finals turin": "ATP Finals", "atp finals turin": "ATP Finals",
              "nitto atp finals": "ATP Finals", "finals turin": "ATP Finals",
              "tour finals": "WTA Finals" if is_wta else "ATP Finals",
              "tour finals riyadh": "WTA Finals", "finals riyadh": "WTA Finals"}.get(core)
    if _alias and _alias in COURT_CPR:
        return _alias
    # A playoff or wildcard event is not the Slam it is named after: the
    # "Australian Open Asia-Pacific Wildcard Playoff" resolved to the Australian
    # Open (pace 40, ATP best of five). It keeps the generic pace.
    if "playoff" in core or "wildcard" in core or "wild card" in core:
        return raw
    matches = []
    for key in COURT_CPR:
        kcore = _norm_court(key)
        if kcore and (kcore == core or core.startswith(kcore + " ")
                      or kcore.startswith(core + " ") or core == kcore):
            matches.append(key)
    if matches and surf in ("Hard", "Clay", "Grass"):
        smap = _court_surface_map()
        same = [k for k in matches if smap.get(k) == surf]
        unfiled = [k for k in matches if k not in smap]
        matches = same or unfiled
    if not matches:
        return raw
    wta_keys = [k for k in matches if k.strip().endswith("WTA")]
    atp_keys = [k for k in matches if not k.strip().endswith("WTA")]
    if is_wta and wta_keys:
        return wta_keys[0]
    if not is_wta and atp_keys:
        return atp_keys[0]
    return matches[0]

# ── Tour averages — single source of truth for tour-relative classification ──
# Existing keys (ace_rate, first_serve_pts_won, return_first_serve_pts_won,
# return_pts_won, bp_converted, net_pts_won, double_faults) are KEPT as-is for
# archetype + value-bet calibration. The keys below were added so serve-quality
# tiers, the BP serve adjustment, and games-won displays measure each tour
# against its OWN baseline (ATP serves much bigger than WTA). Update here only.
ATP_TOUR_AVERAGES = {
    "ace_rate":                     10.0,
    "first_serve_pts_won":          75.0,
    "return_first_serve_pts_won":   32.0,
    "return_pts_won":               40.0,
    "bp_converted":                 45.0,
    "net_pts_won":                  60.0,
    "double_faults":                 3.0,
    # ── tour-relative serve/return baselines (Step 1) ──
    # CORRECTED 2026-09-03: these are service/return GAMES, and held POINTS-scale
    # values (64/36). Real ATP service-GAMES-won is ~80% — measured from match
    # statistics: Fritz 88.0, Tabilo 82.5, Opelka 80.6, Popyrin 79.6, Darderi
    # 77.0, Svrcina 65.9. The codebase's other reference already said so
    # (_P3_HOLD_REF = {"ATP": 0.80, "WTA": 0.68}); these two disagreed with it by
    # 16 points.
    #
    # The effect was to mis-rank every returner. Judged against a 36% "average",
    # Svrcina's 35.1% return games read as slightly BELOW par when a 20% average
    # makes him one of the better returners on tour — which suppressed exactly
    # the break-point projections that were coming in low.
    "service_games_won":            80.0,
    "return_games_won":             20.0,
    "first_serve_pct":              62.0,
    "second_serve_pts_won":         54.0,
    "bp_generated_per_match":        5.5,
    "bp_converted_pct":             43.0,
    "aces_per_match":                6.2,
    "double_faults_per_match":       2.8,
}

WTA_TOUR_AVERAGES = {
    "ace_rate":                     2.0,
    "first_serve_pts_won":          65.0,
    "return_first_serve_pts_won":   38.0,
    "return_pts_won":               45.0,
    "bp_converted":                 42.0,
    "net_pts_won":                  55.0,
    "double_faults":                4.0,
    # ── tour-relative serve/return baselines (Step 1) ──
    # CORRECTED 2026-09-03 alongside the ATP pair above — same points-for-games
    # mix-up (was 57/43). WTA service-GAMES-won is ~68%, per _P3_HOLD_REF.
    "service_games_won":            68.0,
    "return_games_won":             32.0,
    "first_serve_pct":              62.0,
    "second_serve_pts_won":         50.0,
    "bp_generated_per_match":        7.2,
    "bp_converted_pct":             46.0,
    "aces_per_match":                2.1,
    "double_faults_per_match":       3.4,
}

# ── Opponent-quality weighting (Improvement 1) ───────────────────────────────
# Weight a historical match's stat contribution by the opponent's rank AT THE
# TIME of the match: stats earned vs elites are harder + more predictive; stats
# padded vs weak fields are discounted.
def opponent_quality_weight(rank) -> float:
    if rank is None:
        return 1.0
    if rank <= 20:   return 1.40
    if rank <= 50:   return 1.15
    if rank <= 100:  return 0.95
    if rank <= 150:  return 0.80
    return 0.65


def tier_proxy_rank(comp_tier) -> int:
    """Proxy opponent rank from the per-match strength-of-field tier (comp_tier
    3=main tour / 2=challenger / 1=ITF) when no Sackmann rank is available."""
    if comp_tier is None:
        return 90
    if comp_tier >= 2.5:   return 60     # main tour (mid-field)
    if comp_tier >= 1.5:   return 150    # challenger
    return 250                            # ITF / futures


def tier_proxy_weight(comp_tier, tournament=None) -> float:
    """Fallback opponent-quality weight when the opponent isn't in the current
    rankings list (retired, unranked, or ID mismatch). Drives off the per-match
    competition tier, bumping Grand Slam / Masters fields up via the tournament
    name. Tiers: GS/Masters 1.30 · generic tour 0.95 · Challenger 0.70 · ITF 0.55."""
    name = (tournament or "").lower()
    ct = comp_tier if isinstance(comp_tier, (int, float)) else 3.0
    if ct >= 2.5:  # main tour
        if any(k in name for k in (
            "wimbledon", "roland garros", "french open", "us open", "australian open",
            "masters", "indian wells", "miami", "monte", "madrid", "rome", "internazionali",
            "cincinnati", "shanghai", "canada", "toronto", "montreal", "paris",
        )):
            return 1.30
        return 0.95   # generic ATP/WTA 250-500
    if ct >= 1.5:     # challenger
        return 0.70
    return 0.55        # ITF / futures


# Serve-quality tier cutoffs on SERVICE GAMES WON %, tour-relative (Step 2/3).
# sgw > elite → Elite · >= strong → Strong · >= average → Average · else Weak.
SERVE_QUALITY_TIERS = {
    "ATP": {"elite": 82.0, "strong": 74.0, "average": 64.0},
    "WTA": {"elite": 72.0, "strong": 63.0, "average": 53.0},
}

SURFACE_COLORS = {
    "Hard":    "#1565C0",
    "Clay":    "#BF360C",
    "Grass":   "#2E7D32",
    "Unknown": "#424242",
}

ARCHETYPE_COLORS = {
    "Big Server":          "#FF6D00",
    "Serve and Volleyer":  "#AA00FF",
    "Precision Baseliner": "#0091EA",
    "Attacking Baseliner": "#00E676",
    "Solid Baseliner":     "#FFD600",
    "Counterpuncher":      "#FF4444",
    "All-Court Player":    "#AAAAAA",
}
