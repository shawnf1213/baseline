"""
NBA sport module — regular-season player props only.

Mirrors nfl/ deliberately, which mirrors mlb/: same flag names, same shadow
semantics, same interface, same Rule 2 error boundaries. A new sport should look
like the last one, not like a new design.

SCOPE IS THE REGULAR-SEASON PLAYER BOARD (`NBA` on PrizePicks), NOT the whole
tab. PrizePicks publishes several basketball leagues on one feed and they are
different products with different correct models:

    NBA      full-game player props   <- the only one this module prices
    NBA1H    first half               — half the sample, different rotations
    NBA1Q    first quarter            — starters only, a different question
    NBASZN   season-long totals       — an availability bet, not a form bet

The filter is an EXACT match on "NBA", for the same reason nfl/lines.py refuses
to prefix-match: a prefix sweeps all four in and prices a season-long points
total with a single-game model, silently.

Rule 4: NBA_ENABLED defaults FALSE. Nothing here posts until the projections
have been reviewed against real results.
"""

import os

# ── Rule 4: shadow flag, default FALSE ───────────────────────────────────────
NBA_ENABLED = os.getenv("NBA_ENABLED", "false").strip().lower() in (
    "1", "true", "yes", "on")

# Single source of truth for whether output is labelled shadow. Derived, never
# passed as a literal — hardcoding it is how the MLB boards kept printing SHADOW
# after the flag was flipped.
SHADOW = not NBA_ENABLED

# ── PRESEASON (operator, 2026-10-08) ─────────────────────────────────────────
# "Start using NBA preseason and tracking those stats ... this is a Discord-only
# change for now, allowing for stat tracking and gathering a better estimate on
# playing minutes."
#
# OFF BY DEFAULT AND SET ONLY ON THE BOT. The nba package deploys with both
# services; the backend prices the app's Project tool with it. Leaving this
# unset there means the website and the app keep behaving exactly as before
# (preseason games are held back for having no current-season usage), while
# the bot — the only service with NBA_PRESEASON=1 — prices preseason slates
# and posts them to the dedicated NBA channels. The flag is the "Discord only".
#
# What it switches on, and nothing else:
#   lines.py    PrizePicks' NBAP league and Underdog's season_type=pre games
#               are accepted (they are dropped when off)
#   client.py   nothing — the preseason game logs are a SEPARATE frame that
#               the regular-season frame never contains
#   usage.py    a preseason game is priced on the player's OWN preseason
#               minutes with his per-minute rates from the standard window
#   board.py    rows from preseason games carry preseason=True; such a board
#               has no ⭐ and is never published to the website table
#   confidence  a preseason row's ceiling is PRESEASON_CEILING
NBA_PRESEASON = os.getenv("NBA_PRESEASON", "0").strip().lower() in (
    "1", "true", "yes", "on")

# Preseason appearances (minutes > 0) a player needs before his preseason
# minutes are used. ONE, measured: on 2026-10-08, five days into the
# preseason, most teams had played a single exhibition, and a floor of two
# priced one player across both books — a board that tracks nothing cannot
# gather the minutes evidence it exists for. A single-game row says so on the
# card, carries no minutes-stability bonus (stability is unknown from one
# number) and sits under the preseason confidence ceiling. Raise it here once
# the preseason is a week old if the single-game rows grade badly.
PRE_MIN_GAMES = int(os.getenv("NBA_PRE_MIN_GAMES", "1") or 1)

SPORT = "nba"
