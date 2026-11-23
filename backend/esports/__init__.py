"""
Esports sport modules (docs/revamp/PLAN.md track B, FREEZE_LOG 104).

ONE PACKAGE PER GAME, SAME SHAPE AS nba/ AND nfl/. CS2 is first (esports/cs2/);
Dota 2 (OpenDota), LoL (Leaguepedia) and Valorant (vlr.gg) follow as siblings.
Each game is its own sport key — "cs2", "dota2", "lol", "val" — and its own
record: a 60% CS2 kills pick and a 60% NBA points pick are different claims
and never share a denominator (NORTH_STAR rule 3).

Rule 4: ESPORTS_ENABLED defaults FALSE. Everything in here computes and logs
in SHADOW — nothing posts to Discord, the website or the app — until the
operator has reviewed shadow output against actuals and named it.

Rule 2: every source call degrades to an empty result and never raises into a
caller. HLTV stays out (Cloudflare challenge on every page, 11/09); no bot
challenge is ever solved (src/books/http.py raises Blocked).
"""

import os

ESPORTS_ENABLED = os.getenv("ESPORTS_ENABLED", "false").strip().lower() in (
    "1", "true", "yes", "on")

# Derived, never passed as a literal (the nba/ rule: a hardcoded SHADOW is how
# MLB boards kept printing SHADOW after the flag flipped).
SHADOW = not ESPORTS_ENABLED

SPORTS = ("cs2",)          # built so far; "dota2", "lol", "val" to come
