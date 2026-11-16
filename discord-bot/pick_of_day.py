"""
Pick of the Day — isolated Discord-bot feature.

Fetches the PrizePicks tennis board, fuzzy-matches players to Baseline, runs the
existing /api/prop/calculate projections, and returns the single best edge.

Fully self-contained and failure-isolated: every external call is wrapped so a
PrizePicks outage, a backend timeout, or zero matches returns None — it can
never crash the bot or affect any other command. Contains NO discord imports
(the command handler in bot.py builds the embed), so it stays decoupled.
"""

import os
import re
import asyncio
import logging
import unicodedata
from difflib import SequenceMatcher
from datetime import datetime, timezone, timedelta
try:
    from zoneinfo import ZoneInfo
    _ET = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _ET = timezone(timedelta(hours=-4))

import requests

import service_token as _service_token   # X-Service-Token for every backend call

# Venue clock for the card-date rule — see CARD_START_LOCAL_HOUR and the block
# in _price_one. Never fatal: without it every card falls back to the ET cutoff,
# which is the behaviour that shipped before it.
try:
    import venue_tz
except Exception:  # noqa: BLE001 — Rule 2, a missing helper must not stop a board
    venue_tz = None

log = logging.getLogger("baseline-bot.pickoftheday")

API_BASE = os.getenv(
    "BASELINE_API_URL", "https://backend-production-84ab.up.railway.app"
).rstrip("/")

PRIZEPICKS_URL = "https://partner-api.prizepicks.com/projections?per_page=1000"
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.6367.207 Safari/537.36"
)

# PrizePicks stat_type (lowercased) -> Baseline prop_type.
# NOTE: PrizePicks has BOTH "Total Games" (the match total) and "Total Games Won"
# (a single player's games won) — different stats, both modelled by Baseline
# ("Total Games" and "Player Total Games Won"), both held to a stricter 80% bar
# (see PROP_MIN_CONF).
PROP_MAP = {
    "aces":             "Aces",
    "double faults":    "Double Faults",
    "double fault":     "Double Faults",
    "break points won": "Break Points Won",
    "total games":      "Total Games",              # match total
    "total games won":  "Player Total Games Won",   # a single player's games won
    "fantasy score":    "Fantasy Score",            # composite (games/sets/aces/DF)
}

MAX_CONCURRENT  = 4       # parallelise backend calcs so the full board (100+ props)
                          # evaluates inside the pre-gen window. CALC_RETRIES with
                          # backoff absorbs the occasional 502 under light concurrency.
MATCH_THRESHOLD = 0.80    # fuzzy name-match threshold
# CUT 8 -> 5 (2026-09-18, user: "way too many out everyday"). Env-overridable so
# this can be tuned without a deploy. NOTE what the September numbers actually
# say about the reason given — see BOARD_MIN_CONF below: volume is not what is
# holding the hit rate down, so this cut buys a tighter card, not a better one.
# Matches starting at or after this ET hour tonight belong to TOMORROW's card,
# not today's. See the Asia-swing note in the slate filter below: a Singapore or
# Tokyo day opens around 22:00-23:00 ET and runs through the following ET
# morning. 21 is late enough that a US or European card is finished by then, so
# this only ever picks up an Asia-swing opener.
ASIA_SLATE_CUTOFF_HOUR = int(os.getenv("ASIA_SLATE_CUTOFF_HOUR", "21") or "21")

# The hour, IN THE VENUE'S OWN TIME, before which the next card is still today's
# and after which it is tomorrow's. A tennis card opens late morning local
# everywhere on tour, so this is a fact about the sport rather than about a
# region — unlike the ET cutoff above, it does not need revisiting when the tour
# moves. See the card-date block in _price_one.
CARD_START_LOCAL_HOUR = int(os.getenv("CARD_START_LOCAL_HOUR", "11") or "11")

# Board evaluations are recorded by the backend as priced plays (FREEZE_LOG 29).
# Off for research dry runs (scripts/tennis_board_now.py sets it False).
PRICED_PLAY_FLAG = (os.getenv("PRICED_PLAY_FLAG", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")

MAX_RANKED_PLAYS = int(os.getenv("MAX_RANKED_PLAYS", "10") or "10")
                          # post the top-N ranked plays (2026-09-03: 12 -> 8;
                          # 2026-09-18: 8 -> 5). Default 10 = the production
                          # value, so a lost variable changes nothing (FREEZE_LOG 28).
                          # The bot pages at 6, so a full board is one page of 6
                          # plus a short second page. The 3x still draws its legs
                          # from the full evaluated pool.
MAX_PROPS       = 130     # evaluate (nearly) the whole board — the ranked list
                          # must show EVERY qualifying play, and the daily run is a
                          # pre-generated 10-min job, so a low cap would silently
                          # drop strong plays on a big board (e.g. 100+ props).
MAX_LOOKAHEAD_HOURS = 24  # only pick matches that play within this many hours
# Per-prop-type minimum confidence to qualify for the ranked list.
#   STANDARD (75): Aces / Break Points Won / Double Faults. The ranked list shows
#   every qualifying play, so the bar is set to keep the list to genuinely strong
#   plays (>=75% confidence).
#   HIGH BAR (80): Total Games (match total) AND Player Total Games Won. Both are
#   derived, higher-variance stats — the match total depends on BOTH players'
#   combined performance plus match-length variance, and per-player games won is
#   compounded from holds + breaks + win-prob share — so they carry a bar above
#   standard and only surface when the data strongly supports them.
#   Total Games sat at 90 until 2026-07-14, when a full-board audit showed the
#   model does not produce 90+ on that prop: all 33 Total Games candidates that
#   night scored <=80, so the bar wasn't gating the category, it was silently
#   excluding it. 80 keeps it a rare, genuinely-strong play instead of dead
#   weight. Total Games still cannot take the ⭐ slot without a 90% favourite
#   (see _star_eligible) — that gate is unchanged.
STANDARD_MIN_CONF    = 75   # Aces / Break Points Won (Double Faults is excluded)
# Total Games moved 80 -> 85 on 2026-07-14. After the data-integrity fixes (cache
# guard, deterministic event selection, stat-rich standardisation) the cleaner
# samples raised measured variance on Aces/BP Won — which the EVR grade correctly
# reads as less certainty, dropping those scores — while Total Games, a
# match-level aggregate of both players, held steady. That inverted the intended
# prop preference: TG started filling the board at 80-82 while the props the model
# is actually built around got squeezed out. The bar restores the hierarchy at the
# QUALIFICATION layer rather than by touching any score: TG must now be genuinely
# strong (85+) to make the list at all, and still needs a 90%+ favourite to take
# the ⭐ (see _star_eligible). Nothing about how TG is scored changed.
# 85 -> 80 on 2026-07-15, forced by the games_per_set fit (FREEZE_LOG entry 2):
# Total Games now carries an 80 CONFIDENCE CEILING, because the fit measured that
# combined hold explains only R^2 0.09-0.16 of games-per-set variance. An 85 bar
# above an 80 ceiling would make the prop unqualifiable — the exact degenerate
# ceiling==bar trap already found on PTGW. 80/80 matches how PTGW is treated: a
# derived, compounded stat qualifies only when it maxes out its ceiling. That is
# acceptable strictness for a prop the model demonstrably predicts poorly.
TOTAL_GAMES_MIN_CONF = 80   # Total Games (match total) — at its ceiling
PLAYER_TGW_MIN_CONF  = 80   # Player Total Games Won — high bar (bespoke paths below)
# Per-prop overrides; anything not listed uses STANDARD_MIN_CONF.
PROP_MIN_CONF = {
    "Total Games":             TOTAL_GAMES_MIN_CONF,   # 85
    "Player Total Games Won":  PLAYER_TGW_MIN_CONF,    # 80
}

# ── PTGW gate (structural rebuild — see FREEZE_LOG.md) ───────────────────────
# PTGW was rebuilt from a mean-vs-EVR grade to a scenario-mixture P(over) model
# after every 7/16 PTGW pick lost. ENABLED (2026-07-22) after the shadow review +
# the market win-prob anchor (main.py PTGW branch): the mixture now keys off the
# de-vigged moneyline, not the model's underdog-skewed win prob — the same footing
# as FS. Set PTGW_ENABLED=false to return it to shadow (POD_PTGW_SHADOW logs the
# projection without posting; /prop returns "under rebuild").
# BACK TO SHADOW (operator, 2026-09-26). The default was "true", and nothing set
# it in the bot's environment, so PTGW has been posting to Discord this whole
# time while the comment above and the POD_PTGW_SHADOW branch below both describe
# it as held back for the rebuild. Measured on the board since the prop mix
# settled (2026-09-12 -> 09-25) it ran 4-5 (44.4%) against a 57.74% breakeven,
# and it is the one prop on the card whose model is still mid-rebuild.
#
# Defaulting to FALSE rather than only setting the env var: the env var is what
# went missing in the first place, and a shadow policy that depends on remembering
# to set something is not a policy. PTGW_ENABLED=true re-enables it explicitly.
# RE-ENABLED (operator, 2026-09-29). Being straight about the evidence, because
# it is the weakest of the three brought back today: PTGW grades 60.0% over 65
# PrizePicks picks but 38.5% over 39 Underdog ones, and its projection
# correlates with the outcome at only 0.16 — the lowest of any prop, with the
# book's line predicting better than ours (MAE 3.46 vs 4.71). A 60% win rate on
# a model that barely tracks the outcome is not projection skill, so this is the
# one most likely to need reverting. It is also identity-constrained and sits in
# NO_BIAS_PROPS, so no bias correction can reach it. PTGW_ENABLED=false restores
# the shadow.
# DEFAULT "true" (FREEZE_LOG 28) = production since 10/16 (FREEZE_LOG 21), so a lost
# variable cannot silently shadow it; Underdog keeps PTGW in SHADOW_PROPS_UNDERDOG.
PTGW_ENABLED = os.getenv("PTGW_ENABLED", "true").strip().lower() in (
    "1", "true", "yes", "on")
# Fantasy Score gate. ENABLED (2026-07-16) after the shadow review + fixes: market
# win-prob anchor, median "fair line" display, derived claim, and the divergence
# guard (which caps FS at 70 whenever model & book disagree on the outcome — so FS
# favourites post as flagged volume plays, never as the ⭐). Set FS_ENABLED=false to
# return it to shadow. FS reuses the PTGW scenario mixture.
FS_ENABLED = os.getenv("FS_ENABLED", "true").strip().lower() in (
    "1", "true", "yes", "on")
# Slate-correlation guard (Part 3): at most this many PTGW picks per board, and a
# flag when multiple share the same implied direction. Only enforced once enabled.
# Raised 2 -> 3 (2026-07-29, user): the per-prop caps, not MAX_RANKED_PLAYS, were
# capping the board at ~6 plays. Loosened so a full 12-play board can fill while no
# single prop type dominates it.
# ── UNIFORM PER-PROP BOARD CAP (2026-09-03, user) ────────────────────────────
# At most BOARD_MAX_PER_PROP of any one prop type on a board, so no single prop
# can fill the list. Replaces four separately hand-tuned caps (PTGW 3, Total
# Games 4, Fantasy Score 4, Double Faults 2) that had drifted apart and left
# Aces uncapped entirely.
#
# BREAK POINTS WON IS EXEMPT. It is the prop the model is built around, carries
# the tightest absolute projection error we measure, and is the only prop
# allowed to lead the card below the uniform bar (STAR_BP_MIN_CONF). Capping it
# at two would throw away the plays with the most edge to make room for props
# that have less.
BOARD_MAX_PER_PROP = 2

# ── CALIBRATED CONFIDENCE: THE PROP'S MEASURED RATE (2026-09-29) ─────────────
# Published confidence does not predict whether a pick wins. Measured over the
# whole graded record: AUC 0.506 for non-mixture props, and correlation with the
# outcome of +0.027 / -0.033. Relative edge is no better (AUC 0.508). So neither
# number can rank a board, and "the 8 best" was 8 arbitrary plays that cleared a
# floor.
#
# When a per-pick signal carries no information, the honest estimate of P(win)
# for a pick is its PROP's measured rate. Over 843 graded picks across both
# books:
#
#     Break Points Won        59.6%  (n=188)   PASS
#     Double Faults           59.6%  (n= 89)   PASS
#     Break Points Saved      60.0%  (n= 20)   PASS
#     Fantasy Score           58.0%  (n=112)   PASS
#     Total Games             54.3%  (n=221)   fail
#     Player Total Games Won  51.9%  (n=104)   fail
#     Aces                    36.7%  (n=109)   fail
#
# Gating on this, walk-forward with rates taken only from picks graded BEFORE
# each board, is worth more than any re-ranking:
#
#     no gate     310-261 (n=571)  54.3%   z=-1.65
#     >= 0.5774   147-107 (n=254)  57.9%   z=+0.04
#     >= 0.60     112-87  (n=199)  56.3%   z=-0.41
#
# Breakeven is the optimum — tighter is worse, which is what a real threshold
# looks like rather than the end of a sweep. It halves volume and turns a losing
# board into a breakeven one.
#
# WHY A TABLE AND NOT A LIVE QUERY: the same reason PROP_MIN_CONF is a table.
# These move slowly, a live fetch puts the results API in the path of every
# board, and a hardcoded number with its sample size next to it is auditable.
# REFIT when any prop's n has grown materially.
PROP_BASE_RATE = {
    "Break Points Won":       0.596,   # n=188
    "Double Faults":          0.596,   # n=89
    "Break Points Saved":     0.600,   # n=20  — thin, watch it
    "Fantasy Score":          0.580,   # n=112
    "Total Games":            0.543,   # n=221
    "Player Total Games Won": 0.519,   # n=104
    "Aces":                   0.367,   # n=109
}
# A prop must clear this to reach the board. 0 disables the gate.
# DEFAULT OFF (2026-09-29). The backtest above is real, but switching it on
# blocked Aces — directly against an explicit instruction to let Aces, Double
# Faults and PTGW populate the board. That was mine to raise, not to override.
# Set PROP_MIN_RATE=0.5774 to enable it.
PROP_MIN_RATE = float(os.getenv("PROP_MIN_RATE", "0") or 0)
# Used for a prop with no measured record yet — neutral, so a genuinely new prop
# is neither blocked nor waved through on an assumption.
PROP_RATE_UNKNOWN = 0.55


def _prop_rate_ok(prop_type: str) -> bool:
    """Has this prop historically cleared breakeven? See PROP_BASE_RATE."""
    if PROP_MIN_RATE <= 0:
        return True
    return PROP_BASE_RATE.get(prop_type, PROP_RATE_UNKNOWN) >= PROP_MIN_RATE
BOARD_PROP_CAP_EXEMPT = {"Break Points Won"}

# ── PER-PROP OVERRIDES OF THE UNIFORM CAP (2026-10-13, user) ─────────────────
# "Lists limited to one DF prop." Double Faults gets at most ONE play per
# posted list — the PrizePicks and Underdog boards, their top-ups and the
# evening rescan all pass through _one_per_match_and_caps, so one number covers
# every list. Any prop not named here keeps BOARD_MAX_PER_PROP. Env-overridable
# the way the shadow set is, so the operator can move it without a deploy.
BOARD_MAX_BY_PROP = {
    "Double Faults": int(os.getenv("BOARD_MAX_DOUBLE_FAULTS", "1") or 1),
}


def _prop_cap(prop_type: str) -> int:
    """How many plays of this prop a single list may carry."""
    return BOARD_MAX_BY_PROP.get(prop_type, BOARD_MAX_PER_PROP)


def _one_per_match_and_caps(ordered: list) -> list:
    """ONE play per match and at most _prop_cap(prop) plays of each prop type
    (BOARD_PROP_CAP_EXEMPT unlimited), in ONE walk over the rank-ordered list
    (FREEZE_LOG 28). Returns the kept plays in their input (rank) order.

      * A play whose prop is at its cap is skipped WITHOUT claiming its match,
        so a later play on that match can still be kept. The cap used to run
        after the one-per-match pass, so a capped play took its match's other
        play down with it.
      * Two plays on one match are settled by the per-player tier rule
        (_dedupe_preferred), not raw confidence: a player kept with FS 85 and
        BP 82 lost the BP here, and a weaker BP elsewhere took the ⭐.
      * A play that loses its match frees its prop slot, which goes to the best
        play of that prop the cap skipped whose match is still open.

    The match key is the UNORDERED {player, opponent} pair; a pick with no
    opponent keys on its own name and is never merged with another player.
    Pure, so it is testable without a scan.
    """
    def _mkey(pk):
        _p, _o = _norm(pk.get("player") or ""), _norm(pk.get("opponent") or "")
        return tuple(sorted((_p, _o))) if _o else (_p,)

    def _full(pt, counts):
        return pt not in BOARD_PROP_CAP_EXEMPT and counts.get(pt, 0) >= _prop_cap(pt)

    def _who(pk):
        return "%s %s(%.0f)" % (pk.get("player"), pk.get("prop_type"), pk.get("confidence") or 0)

    held, counts, capped = {}, {}, []      # match -> kept play; prop -> kept; cap-skipped
    for pk in ordered:
        pt, mk = pk.get("prop_type"), _mkey(pk)
        cur = held.get(mk)
        if cur is None:
            if _full(pt, counts):
                capped.append(pk)          # skipped by the cap — does NOT claim its match
                continue
            held[mk] = pk
            counts[pt] = counts.get(pt, 0) + 1
            continue
        _vs = "%s vs %s" % ((pk.get("player") or "")[:20], (pk.get("opponent") or "")[:20])
        cpt = cur.get("prop_type")
        if not _dedupe_preferred(pk, cur):
            log.info("POD_DEDUPE_MATCH | %s — dropped %s, kept %s", _vs, _who(pk), _who(cur))
            continue
        if pt != cpt and _full(pt, counts):
            log.info("POD_DEDUPE_MATCH | %s — dropped %s (preferred, but %s is at its cap), "
                     "kept %s", _vs, _who(pk), pt, _who(cur))
            continue
        held[mk] = pk
        counts[pt] = counts.get(pt, 0) + 1
        counts[cpt] -= 1
        log.info("POD_DEDUPE_MATCH | %s — dropped %s, kept %s (preferred prop type, "
                 "_dedupe_preferred)", _vs, _who(cur), _who(pk))
        if pt != cpt:
            for i, q in enumerate(capped):
                if q.get("prop_type") == cpt and _mkey(q) not in held:
                    held[_mkey(q)] = capped.pop(i)
                    counts[cpt] += 1
                    log.info("POD_PROP_CAP | %s back on — the %s slot held by %s is free "
                             "again", _who(q), cpt, _who(cur))
                    break
    kept = {id(pk) for pk in held.values()}
    out = [pk for pk in ordered if id(pk) in kept]
    if capped:
        _by = {}
        for pk in capped:
            _by.setdefault(pk.get("prop_type"), []).append(pk.get("player") or "?")
        log.info("POD_PROP_CAP | cap %d/prop (%s; exempt: %s) — dropped %d play(s) at the cap, "
                 "none claiming its match: %s",
                 BOARD_MAX_PER_PROP,
                 ", ".join(f"{k} {v}" for k, v in sorted(BOARD_MAX_BY_PROP.items())),
                 ", ".join(sorted(BOARD_PROP_CAP_EXEMPT)), len(capped),
                 "; ".join(f"{k} x{len(v)} ({', '.join(v)})"
                           for k, v in sorted(_by.items(), key=lambda kv: str(kv[0]))))
    _n_match = len(ordered) - len(out) - len(capped)
    if _n_match:
        log.info("POD_DEDUPE_MATCH | %d plays -> %d after one-per-match (%d dropped) and the "
                 "prop caps (%d dropped)", len(ordered), len(out), _n_match, len(capped))
    return out

# (PTGW_MAX_PER_BOARD / TOTAL_GAMES_MAX_PER_BOARD / FS_MAX_PER_BOARD /
#  DF_MAX_PER_BOARD were retired here — BOARD_MAX_PER_PROP replaces all four,
#  and BOARD_MAX_BY_PROP carries the one per-prop exception that came back.
#  The PTGW block below still runs, but only to FLAG a correlated cluster.)


# ── Thin-slate mode ──────────────────────────────────────────────────────────
# Some days the board simply has nothing to analyse. Observed 2026-07-15: 1000
# tennis props listed but only 101 STANDARD — Break Points Won had ZERO standard
# lines (all 7 were goblins/demons, which are never played), and Aces had ONE. The
# eligible board was 1 Aces + 30 PTGW + 35 Total Games — i.e. entirely the two
# props carrying the HIGHEST bars (80 and 85), with the 75-bar props absent.
#
# The normal bars assume a full board where being selective costs nothing because
# something else always qualifies. On a thin slate that assumption inverts: the
# bars stop selecting the best plays and start selecting NOTHING. Holding a 85 bar
# against a board that can only offer Total Games isn't discipline, it's just
# silence.
#
# So when there is little to analyse, every gate drops to 70 and the ranking's
# existing confidence-first / edge-tiebreak ordering does the discriminating —
# with confidences compressed into a narrow band, the edge differential is what
# actually separates the plays. The ranking rule itself is UNCHANGED: confidence
# still outranks edge absolutely; edge just does more work when confidence ties.
#
# Gated on candidates actually SCORED (post 24h-window, post-resolution) — that is
# the real "props to analyse" count, not the raw listing.
THIN_SLATE_SCORED_MAX = 25   # fewer scored candidates than this => thin slate
THIN_SLATE_MIN_CONF   = 70   # (v1) every gate dropped to this when thin — moot under v2's 65 floor
THIN_SLATE_NOTE = "⚠️ Play lightly — slate not very full today."


# ══ BOARD QUALIFICATION POLICY v2 (2026-07-16) ═══════════════════════════════
# Selection policy ONLY — no projection, confidence, or guard math changes here.
#   • Board + 3x eligibility: ANY prop qualifies at confidence >= 65. This single
#     floor replaces every v1 per-prop bar (standard 70/75, Total Games 85,
#     PTGW 80, and the PTGW blowout-UNDER 75 exception — now moot).
#   • 3x slip legs must be >= 70 (one notch above the floor — don't build slips
#     from floor picks).
#   • Pick of the Day: a uniform 80 across ALL prop types. Double Faults is the
#     ONLY prop permanently blocked from the ⭐ slot (it still populates the board
#     and 3x normally). See _star_eligible.
# What is deliberately UNCHANGED: all confidence computation, knife-edge checks,
# the PTGW structural guards, depth ceilings (they gate via confidence.py exactly
# as before), and the ranking rule (confidence DESC, edge magnitude tiebreaker).
# BACK TO 65 (2026-09-18, same day). Raised to 70 that morning to cut volume;
# put back within the day because it was the wrong lever and the board showed it
# — that night only 3 of 9 candidates cleared 70, and at 75 the board was EMPTY.
# It was dropping plays on a score that does not rank: measured over 677 graded
# picks the confidence AUC is 0.489 and a flat prior beats it on Brier, with the
# cashed rate by band running 65-69 44%, 70-74 59%, 75-79 44%, 80-84 54%. A
# floor on a number that does not separate winners from losers only shrinks the
# card; MAX_RANKED_PLAYS is the lever that actually controls volume, and it does
# it without pretending the cut was about quality.
# Qualifying-draw matches are excluded from the board — see the full evidence at
# the skip site in _price_one. Env-tunable so it reverts without a deploy.
# LIFTED (operator, 2026-10-17: "when did i rule out qualifying matches? that
# needs to be lifted immediately"). Qualifying-draw props are priced and can
# post again. The default is now OFF in code as well as in the environment, so
# a lost variable cannot quietly bring the skip back (the PTGW lesson of
# 2026-09-26). The 2026-09-24 evidence kept in the block below stays for the
# record; SKIP_QUALIFYING=1 restores the skip.
SKIP_QUALIFYING = (os.getenv("SKIP_QUALIFYING", "0") or "0") not in ("0", "false", "False")

# Default 60 = the production value (FREEZE_LOG 28), so a lost variable cannot
# silently raise the floor back to 65.
BOARD_MIN_CONF = int(os.getenv("BOARD_MIN_CONF", "60") or "60")

# The props whose confidence is a calibrated probability rather than an evidence
# score — see _min_conf_for. MUST match backend/main.py's _prob_base set and the
# MIXTURE_PROB_SHRINK default, or the board floor drifts off the scale the
# backend is publishing on.
MIXTURE_CONF_PROPS = {"Break Points Won", "Fantasy Score", "Player Total Games Won"}
MIXTURE_PROB_SHRINK = float(os.getenv("MIXTURE_PROB_SHRINK", "0.40") or 0.40)
                      # uniform board + 3x-pool floor
SLIP_MIN_CONF  = 70   # a 3x leg must clear this (above the board floor)
POTD_THRESHOLD = 80   # uniform Pick-of-the-Day bar, every eligible prop
# The ⭐ exclusions: Double Faults never leads the card, and neither does any DEMON
# (its boosted payout structure is not part of the standard public POTD record).
#
# Player Total Games Won joins the permanent block (2026-09-03). It is hard-capped
# at 80 confidence and built from several compounding models, so every strong one
# pins to exactly the bar and they tie — which makes the ⭐ an edge-magnitude
# contest rather than a confidence one. The 9/3 card is the case: Schoolkate UNDER
# 15.5 led at conf 80 on a 13% win probability with a hold and return rate that
# both rested on ZERO service games. It still populates the board and the 3x at
# full weight; it just cannot be the headline play.
# EMPTIED 2026-09-13 (operator): any prop may hold the ⭐.
#
# The two entries were Double Faults and Player Total Games Won. Both were
# blocked on structural worries rather than on results, and the graded record
# does not support either: PTGW is the BEST prop on the board at 40-24 (62.5%),
# and Double Faults runs 39-33 (54.2%). Blocking the strongest prop from the
# headline was costing the ⭐ its best candidates.
#
# The set is kept rather than deleted so a prop can be blocked again by adding
# one string, and so the mechanism stays visible instead of being rediscovered.
# DOUBLE FAULTS BLOCKED AGAIN 2026-11-16 (operator, FREEZE_LOG 99): "double
# faults should never hold a potd" — the day Aces and Double Faults went back on
# tennis slips. A Double Faults play still posts on the list and as a slip leg;
# it can never be the ⭐. Aces may hold it (80+), as every other prop may.
POD_STAR_EXCLUDE_PROPS = {"Double Faults"}
# PROBATION (Fix C3, 2026-07-23): Fantasy Score is a composite scenario-mixture prop
# that has NOT been out-of-sample backtested. It stays enabled and board/3x eligible,
# but cannot hold the ⭐ until a calibration backtest certifies it (projected P(over)
# vs realized). Distinct from the PERMANENT DF block above — remove this set entry
# once FS passes analysis/backtest_fs_calibration.py.
# Break Points Saved joins Fantasy Score on probation (2026-08-04): brand new,
# never graded against a result, and its first version had to be reverted for a
# volume error. It can populate a board but must not headline one until it has a
# track record.
# EMPTIED 2026-09-13 (operator): probation lifted with the exclusions above.
#
# Fantasy Score now HAS a record — 70-47 (59.8%), the second-best prop we post,
# and the least biased of any (-1.7%). The probation was written when it had
# none. Break Points Saved is still never posted (it is not in PROP_TYPES for
# the board), so its entry was moot.
POD_STAR_PROBATION_PROPS = set()

# ── Demon props (boosted alternate lines, over-only) ─────────────────────────
# Demons are evaluated through the normal projection chain but held to ELEVATED
# bars — most are traps; only a few are mispriced our way. Config values:
DEMON_MIN_CONF = 85    # a demon must clear this confidence (above the 65 board floor)
DEMON_MIN_EDGE = 0.9   # AND the projection must clear the boosted line by this many
                       # units (absolute edge in the prop's own units)
# Note: the backend data ceiling already requires BOTH players 15+ stat-rich for
# any 85+ confidence, so a demon at 85 implicitly rests on deep data — we do NOT
# weaken that ceiling for demons.
# One week from the v2 cutover, log picks that qualify under v2 but would have been
# excluded under v1 (so we can see exactly what the looser floor lets in).
V2_CUTOVER_DATE   = "2026-07-16"
V2_DIFF_LOG_UNTIL = "2026-07-23"


def _min_conf_for(prop_type: str, thin: bool = False) -> int:
    """v2: the board qualification floor is a UNIFORM 65 for every prop type. The
    old per-prop bars and the thin-slate drop are gone — 65 is already below the
    old thin floor of 70, so a thin slate no longer needs its own (lower-would-be)
    bar. ``thin`` is accepted for signature stability but no longer changes the
    floor. Confidence itself is untouched; this is purely which picks make the list.

    ── TWO SCALES, TWO FLOORS (2026-09-29) ──────────────────────────────────
    The scenario-mixture props now publish a CALIBRATED probability (see
    MIXTURE_PROB_SHRINK in backend/main.py): their raw P was overconfident by
    12 points and inverted above ~62%, so it is shrunk toward 0.5. That changes
    the SCALE those props are scored on — a raw 60 becomes a calibrated 54.

    A single floor applied across both scales would therefore be a silent
    policy change: it would cut more than half the mixture board while letting
    MORE non-mixture picks through. Neither was asked for. So the mixture floor
    is the calibrated equivalent of BOARD_MIN_CONF, which selects EXACTLY the
    same picks as before while the published number finally means what it says.

    To make the board stricter, raise BOARD_MIN_CONF — both floors move
    together and the mixture one stays honest. Worth knowing before you do:
    on the calibrated scale a 60 floor keeps 45% of mixture picks, and those
    still grade 54.4%, under the 57.74% breakeven. The calibration did not
    cause that; it revealed it."""
    # REVERTED 2026-09-29: one uniform floor again. The split existed only to
    # keep the calibrated mixture scale comparable with the evidence scale, and
    # the calibration is off (MIXTURE_PROB_SHRINK=1.0), so a second floor would
    # now gate the same scale twice at different heights.
    return BOARD_MIN_CONF


def _v1_min_conf_for(prop_type: str) -> int:
    """v1 bar for a prop, for the one-week v2-vs-v1 delta log ONLY. Not used for
    selection. Mirrors the retired per-prop bars (Total Games 85→ its 80 ceiling,
    PTGW 80, else 75)."""
    return PROP_MIN_CONF.get(prop_type, STANDARD_MIN_CONF)

SEARCH_TIMEOUT = 10
CALC_TIMEOUT   = 90       # backend prop calc can be slow on a cold proxy cache
CALC_RETRIES   = 3        # retry timeouts + 5xx; first try also warms the backend cache


# ── small helpers ───────────────────────────────────────────────────────────
def _norm(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "")
                if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", " ", s.lower()).strip()


# Players excluded from Pick of the Day — known injured / off-form cases the data
# can't see (e.g. an injury "not on record"). POD_EXCLUDE env (comma-separated
# names) appends more without a code change. Matched as a normalised substring,
# so a surname is enough.
# "raducanu" was added 2026-06-28 at the operator's request (commit 037deff:
# "Raducanu is excluded per request; _parse_board skips any matched player so
# they can't be chosen"). It is an operator decision, so it stays as it has run
# since then — off the PrizePicks list, Underdog untouched — until the operator
# rules on its scope (FREEZE_LOG 27 open item 4; FREEZE_LOG 28).
_POD_EXCLUDE = {"raducanu"}
_env_excl = os.getenv("POD_EXCLUDE", "")
if _env_excl.strip():
    _POD_EXCLUDE |= {_norm(x) for x in _env_excl.split(",") if x.strip()}

# Prop types excluded from the BOARD entirely. Filtered at the earliest point
# (the candidate loop below), so an excluded prop can never reach the ranked
# board, the 3x, or the ⭐ slot — this is a stronger bar than
# POD_STAR_EXCLUDE_PROPS, which only blocks the headline.
#
# Double Faults is OUT again (2026-09-03, user) pending a fix. It was
# board-excluded under v1, restored under v2, and is now withdrawn: it is the
# highest-variance prop we carry (Tier 3, never ⭐, capped confidence) and its
# projections have not been re-validated since the serve/return tour averages
# were found to be on the wrong scale — DF depends on second-serve and
# service-game rates that draw from the same stats.
#
# Re-enable by removing it here once the projection is fixed and backtested;
# nothing else needs to change.
# ── PROPS THE BOARD DOES NOT POST ────────────────────────────────────────────
# Measured on the full graded record (2026-09-13), not impressions:
#
#     Aces                118 picks   51-67   43.2%   projections -19.5% biased
#     Total Games         124 picks   62-62   50.0%
#     Double Faults        72 picks   39-33   54.2%   projections +32.3% biased
#     Break Points Won    143 picks   83-60   58.0%
#     Fantasy Score       117 picks   70-47   59.8%
#     Player Total Games   64 picks   40-24   62.5%
#
# ACES is a losing prop and a structurally broken one. The model over-projects
# by ~20%, and the bias is NOT match length — best-of-5 is LESS biased (-11.5%)
# than best-of-3 (-24.3%), which rules out expected_sets. It is also not
# uniform: the 12+ line bucket (genuine bombers) is nearly unbiased at -3% and
# is the only winning bucket. That is the signature of a returner's GLOBAL
# ace-conceded rate being applied to every server — a weak returner earns that
# rate against bombers, so reusing it for a mid-tier server double-counts. The
# fix is to condition ace-against on server type; until that exists the prop
# does not belong on the board.
#
# TOTAL GAMES is exactly break-even over 124 picks. A 50% prop is not a small
# edge, it is no edge, and posting it costs the vig while diluting a board whose
# other props run 58-62%.
#
# Removing both takes the posted record from 345-293 (54.1%) to 232-164 (58.6%).
#
# Both remain fully implemented and projectable — /prop still prices them, and
# the website still shows them. This is a BOARD policy, not a model deletion.
# TOTAL GAMES STAYS OUT. Aces and Double Faults moved to SHADOW_PROPS below
# (2026-09-26) — see the note there. Total Games did not move, and the reason is
# that it is the one prop bias correction cannot reach: walk-forward re-grade at
# every clamp leaves it flat (53.8% uncorrected -> 53.4% at clamp 1.5/2.5/5.0),
# its projection correlates with the outcome at only 0.37, the BOOK's line is a
# closer predictor than ours (MAE 4.71 vs 5.16), and out of sample it grades
# 33-41 (44.6%, z=-2.27) — below breakeven, not merely short of it. That matches
# the games_per_set fit in backend/src/calculations/confidence.py finding
# combined hold explains R^2 0.09-0.16 of the variance, and is why books price
# it -120/-120 both ways. There is no level correction for a prop that is close
# to a coin flip.
_POD_EXCLUDE_PROPS = {"Total Games"}

# ── SHADOW PROPS: EVALUATED AND LOGGED, NEVER POSTED (2026-09-26) ────────────
# Aces and Double Faults were dropped from the board on 2026-09-11 ("Board: drop
# Aces and Total Games"), and that commit recorded the reason: "Aces ...
# projections -19.5% biased". The bias was real and the response was to remove
# the prop rather than correct the level.
#
# PROP_BIAS_CLAMP moved 1.5 -> 2.5 on 2026-09-26, which is the correction that
# was missing. Walk-forward re-grade over 904 graded picks with actual outcomes,
# recomputing the bias from PRIOR picks only at each step (no lookahead):
#
#     Aces           41.5% uncorrected -> 50.0% @1.5 -> 59.3% @2.5 (57.6% @5.0)
#     Double Faults  57.1% uncorrected -> 61.2% @1.5 -> 61.2% @2.5
#
# Clamp 5.0 being WORSE than 2.5 says 2.5 is near the optimum rather than the
# best of a monotone sweep. Aces also has the highest projection/outcome
# correlation of any prop (0.59) — the model knows who serves aces; it was the
# level that was wrong, which is exactly what a bias term fixes.
#
# SO WHY NOT PUT THEM STRAIGHT BACK ON THE BOARD: the out-of-sample halves are
# 11-14 (44.0%) and 12-14 (46.2%). Tiny, because the props were dropped on 09-11
# so barely any recent data exists, and what does exist is partly the stretch
# that motivated dropping them. Neither half separates from breakeven. A 59.3%
# point estimate built on 93 in-sample picks is a reason to gather evidence, not
# a reason to publish.
#
# Shadow is how this resolves itself: evaluated every day, logged to the DB as
# excluded_from_record so the published record cannot move, graded by the normal
# resolver, and re-checked once each has ~40-50 out-of-sample picks. Same pattern
# as PTGW and FS, and what the project's north star asks for — new props ship in
# shadow. While they sat in _POD_EXCLUDE_PROPS they produced no data at all, so
# the question could never be settled.
#
# PER BOOK (2026-09-28). This set is PrizePicks evidence and must not be applied
# to Underdog, whose lines are different and whose record disagrees: Double
# Faults grades 61.9% over 42 picks there against 57.1% here, and it was one of
# that board's two biggest sources of volume. Shadowing it on both books helped
# take the Underdog board to zero posts. _rank_board takes a `book` and picks the
# right set; the Underdog board carries no shadow props of its own, because the
# props it would shadow are the ones it is good at.
#
# BACK ON THE BOARD (operator, 2026-09-29). Shadow default cleared after three
# days. The evidence behind the original shadow was the small out-of-sample half
# (Aces 11-14, DF 12-14); the evidence for posting them is the walk-forward
# re-grade under the 2.5 bias clamp — Aces 59.3%, Double Faults 61.2%, both at
# or above the 57.74% breakeven, and clamp 5.0 measuring WORSE than 2.5, so the
# correction sits near an optimum rather than at the end of a sweep.
#
# They now also carry the umbrella instrumentation (volume / rate / sample /
# proj_premull), so posting them produces the component data shadow was waiting
# for, on live boards, instead of in a holding pattern. Set
# SHADOW_PROPS="Aces,Double Faults" to put them back.
#
# ACES BACK IN SHADOW, BOTH BOOKS (operator, 2026-10-11: "remove aces from
# posting on lists"). The default below says so in code, and the Railway
# variables SHADOW_PROPS / SHADOW_PROPS_UNDERDOG are set to "Aces" as well, so
# neither a lost variable nor a stale deploy can put Aces back on a board.
# Still evaluated and logged as excluded_from_record every day, graded by the
# resolver, out of every post and the ⭐. An empty variable ("") clears it.
# Underdog's default also carries Player Total Games Won — the production value
# since PTGW went live on PrizePicks only (FREEZE_LOG 21); default matched FREEZE_LOG 28.
#
# ACES BACK ON THE BOARD, BOTH BOOKS (operator, 2026-10-18: "make sure that aces
# are able to populate the board as well, they were disabled at one point"),
# with the ace model rebuilt on every match with statistics the same day
# (FREEZE_LOG 29/30). The defaults below carry no Aces, and the Railway
# variables were set to match, so a lost variable cannot re-shadow them.
# Underdog keeps Player Total Games Won in shadow (FREEZE_LOG 21). Aces stay out
# of the 3x (SLIP_PROP_EXCLUDED) — a separate rule this ruling did not touch.
SHADOW_PROPS = {
    x.strip() for x in os.getenv("SHADOW_PROPS", "").split(",")
    if x.strip() and x.strip() != "-"
}
SHADOW_PROPS_BY_BOOK = {
    "prizepicks": SHADOW_PROPS,
    "underdog": {
        x.strip() for x in os.getenv("SHADOW_PROPS_UNDERDOG",
                                     "Player Total Games Won").split(",")
        if x.strip() and x.strip() != "-"
    },
}
# Populated by _rank_board on every run; the caller logs it under pick_group
# "shadow". Module-level rather than an extra return value because _rank_board
# has seven callers and none of them should have to care.
# FREEZE_LOG 28: set as the run returns; each caller that logs it copies it right
# after its _rank_board call ("shadow" on PrizePicks, "underdog-shadow" on Underdog).
LAST_SHADOW_PICKS: list = []
# The PrizePicks board the last self-fetching _rank_board run parsed (standard
# lines, every prop). The hourly tennis poll's gate (bot.py, 2026-10-27) counts
# its Break Points Won lines from it, copied right after its run, rather than
# fetching the board a second time.
LAST_BOARD_PROPS: list = []


def _is_excluded(name: str) -> bool:
    n = _norm(name)
    return bool(n) and any(ex and ex in n for ex in _POD_EXCLUDE)


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def _season_surface() -> str:
    """Approximate current-tour surface from the calendar month. PrizePicks
    props don't carry a surface, so this is the default passed to the calc."""
    m = datetime.now(timezone.utc).month
    if m in (4, 5):
        return "Clay"
    if m in (6, 7):
        return "Grass"
    return "Hard"


def _get(path: str, params: dict, timeout: int):
    r = requests.get(f"{API_BASE}{path}", params=params, timeout=timeout,
                     headers=_service_token.headers())
    r.raise_for_status()
    return r.json()


def _post(path: str, payload: dict, timeout: int):
    r = requests.post(f"{API_BASE}{path}", json=payload, timeout=timeout,
                      headers=_service_token.headers())
    r.raise_for_status()
    return r.json()


# ── STEP 1: fetch the PrizePicks board ──────────────────────────────────────
def _shared_board_module():
    """backend/core/prizepicks.py — the one board fetch every sport shares
    (FREEZE_LOG 82). The bot carries the backend tree beside it."""
    import importlib
    import sys
    here = os.path.dirname(os.path.abspath(__file__))
    for root in (os.path.join(os.path.dirname(here), "backend"),
                 os.path.join(os.getcwd(), "backend"), "/app/backend"):
        if os.path.isdir(os.path.join(root, "core")):
            if root not in sys.path:
                sys.path.insert(0, root)
            break
    return importlib.import_module("core.prizepicks")


def _fetch_board():
    try:
        return _shared_board_module().board("tennis")
    except Exception as exc:  # noqa: BLE001 — never raise out of this feature
        log.warning("PrizePicks board fetch failed: %s", exc)
        return None


# ── STEP 2: filter to eligible tennis props ─────────────────────────────────
def _parse_board(board: dict, keep: set = None) -> list:
    """Eligible tennis props: [{player, opponent, prop_type, line}]. `keep`
    lets a caller that shows context rather than picks (the Matchups) keep a
    prop the board excludes (_POD_EXCLUDE_PROPS)."""
    if not board or not isinstance(board, dict):
        return []
    included = {(i.get("type"), i.get("id")): i for i in board.get("included", [])}
    out = []
    for proj in board.get("data", []):
        attr = proj.get("attributes", {}) or {}
        prop_type = PROP_MAP.get((attr.get("stat_type") or "").strip().lower())
        if not prop_type or (prop_type in _POD_EXCLUDE_PROPS and prop_type not in (keep or ())):
            continue
        # ONLY standard lines are evaluated. PrizePicks also lists "demon" (boosted,
        # higher line) and "goblin" (reduced, lower line) variants — BOTH are
        # excluded entirely here, at the earliest point, so they can never enter the
        # candidate pool, qualification, ranking, POTD, or the 3x. Demon evaluation
        # was reverted: a demon has no placeable UNDER and must never reach POTD, and
        # rather than special-case it downstream we simply never acknowledge it.
        _ot = (attr.get("odds_type") or "standard").lower()
        if _ot != "standard":
            continue
        line = attr.get("line_score")
        if line is None:
            continue
        rel = proj.get("relationships", {}) or {}

        # League → tennis only
        lref = (rel.get("league") or {}).get("data") or {}
        league = included.get((lref.get("type"), lref.get("id")), {})
        league_name = ((league.get("attributes") or {}).get("name") or "").lower()
        if "tennis" not in league_name:
            continue

        # Player
        pref = (rel.get("new_player") or rel.get("player") or {}).get("data") or {}
        player = included.get((pref.get("type"), pref.get("id")), {})
        pname = (player.get("attributes") or {}).get("name") or ""
        if not pname:
            continue
        if _is_excluded(pname):          # injured / off-form exclude list
            log.info("POD: excluding %s (exclude list)", pname)
            continue

        opponent = (attr.get("description") or "").strip()  # tennis: opponent name
        # Skip doubles (combo entries like "Hsieh / Wang") — no single player.
        if "/" in pname or "/" in opponent or not opponent:
            continue
        try:
            line_f = float(line)
        except (TypeError, ValueError):
            continue
        out.append({"player": pname, "opponent": opponent,
                    "prop_type": prop_type, "line": line_f, "odds_type": _ot})
    # Attach the STANDARD-line context to each demon (same player + prop), so the
    # display can show members "the boosted line vs the normal one". None when the
    # board carries no standard variant for that prop.
    std_lines = {(e["player"], e["prop_type"]): e["line"]
                 for e in out if e["odds_type"] == "standard"}
    for e in out:
        if e["odds_type"] == "demon":
            e["standard_line"] = std_lines.get((e["player"], e["prop_type"]))
    return out


# ── STEP 3: fuzzy match + projections (max 3 concurrent) ────────────────────
_NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}


def _name_words(n: str) -> set:
    """The words of a normalised name, without suffixes and single letters."""
    return {t for t in (n or "").split() if len(t) > 1 and t not in _NAME_SUFFIXES}


def _same_name_words(a: str, b: str) -> bool:
    """True when every word of the shorter name appears in the longer one and
    the shorter has at least two words (see _resolve, FREEZE_LOG 25)."""
    wa, wb = _name_words(a), _name_words(b)
    if not wa or not wb:
        return False
    short, long_ = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
    return len(short) >= 2 and short <= long_


async def _resolve(name: str, tours: tuple = ("ATP", "WTA")):
    """Fuzzy-match a PrizePicks name to a Baseline player (>=0.8). Returns
    (id, tour, name) or None.

    ``tours`` restricts the search — pass a single tour for an opponent so a
    WTA player never resolves to a same-surname ATP player (and vice-versa),
    since both halves of a tennis prop are always on the same tour.

    Scoring weights the FULL-name similarity over the last-name match so that
    e.g. 'Xinyu Wang' beats 'Aoran Wang' instead of every 'Wang' tying at 1.0.
    """
    if not name:
        return None
    nnorm = _norm(name)
    parts = nnorm.split()
    last = parts[-1] if parts else nnorm
    # COMPOUND SURNAMES (2026-10-17, FREEZE_LOG 23). The last word alone used to
    # be the only search, and "Ariana Geerlings Martinez" searched "martinez",
    # got two other players back and was skipped as "no player match" — so her
    # Break Points UNDER 4.5 at 76 on the website never reached Discord. The
    # 10/16 fix covered her only as an OPPONENT (from the scheduled match). The
    # last word is still tried first, so every ordinary name resolves exactly
    # as before; only when nothing clears the bar does the search widen to the
    # full name and then to each other surname word — the backend pricer
    # (board_pricer._resolve) already searches the full name.
    queries = [last if len(last) >= 3 else nnorm]
    for q in [nnorm] + [t for t in parts[:-1] if len(t) >= 4]:
        if q not in queries:
            queries.append(q)

    best, best_score = None, 0.0
    for query in queries:
        candidates = []
        for tour in tours:
            try:
                res = await asyncio.to_thread(_get, "/api/search",
                                              {"query": query, "tour": tour}, SEARCH_TIMEOUT)
            except Exception:  # noqa: BLE001
                res = []
            if isinstance(res, list):
                for p in res:
                    candidates.append({**p, "tour": tour})
        for c in candidates:
            cn = _norm(c.get("name", ""))
            c_last = cn.split()[-1] if cn.split() else cn
            # Full name dominates; last-name agreement only breaks near-ties. This
            # stops same-surname players from all tying at a perfect last-name 1.0.
            score = 0.75 * _ratio(nnorm, cn) + 0.25 * _ratio(last, c_last)
            # SAME WORDS, ANY ORDER, SUFFIX OR EXTRA SURNAME (FREEZE_LOG 25).
            # "Martin Damm" v "Martin Damm Jr" scored 0.66, "Zhang Zhizhen" v
            # "Zhizhen Zhang" 0.53, "Mayar Sherif" v "Mayar Sherif Ahmed
            # Abdelaziz" 0.52 — all "no player match". When every word of the
            # shorter name (two words or more, suffixes dropped) is in the
            # longer one, it is the same player written differently. "Xinyu
            # Wang" v "Aoran Wang" still fails: one word in common is not all.
            if _same_name_words(nnorm, cn):
                score = max(score, 0.95)
            if score > best_score:
                best_score, best = score, c
        if best and best_score >= MATCH_THRESHOLD:
            if query != queries[0]:
                log.info("POD player resolved on a wider search: %r -> %s (query %r)",
                         name, best.get("name"), query)
            return str(best["id"]), best.get("tour", "ATP"), best.get("name", "")
    return None


NEXT_MATCH_RETRY_SLEEP = 1.5   # seconds before the one retry in _next_match


async def _next_match(player_id: str, tour: str) -> dict:
    """The player's next scheduled match (tournament + surface) from Sofascore."""
    # ONE retry after a short pause on an exception or an empty answer
    # (FREEZE_LOG 28): one slow reply dropped the play as "no scheduled start".
    for attempt in range(2):
        try:
            nm = await asyncio.to_thread(_get, "/api/player/next-match",
                                         {"player_id": player_id, "tour": tour}, SEARCH_TIMEOUT)
            if isinstance(nm, dict) and nm:
                return nm
        except Exception:  # noqa: BLE001
            pass
        if attempt == 0:
            await asyncio.sleep(NEXT_MATCH_RETRY_SLEEP)
    return {}


def _scheduled_opponent(nm: dict, name: str, tour: str):
    """(id, tour, name) of the opponent in the player's SCHEDULED match, when
    that opponent is plausibly the one PrizePicks names. None otherwise.

    WHY (2026-10-16): the opponent used to be found only by searching his
    LAST name, and a compound surname defeats that — "Ariana Geerlings
    Martinez" searched "martinez", the search returned two other players, and
    Francesca Curmi's Break Points Won (82 on the website) was never priced,
    so the 8 PM Late Value could not see it. Basilashvili v Taro Daniel and
    Prozorova v Mayar Sherif Ahmed Abdelaziz were lost the same night. The
    website's pricer (backend board_pricer) has always taken the opponent from
    the player's scheduled match; this gives the bot the same answer.

    The names must agree — a shared name token of 3+ letters, or a close
    overall match — so a stale prop can never be priced against a different
    match than the one it names."""
    try:
        oid = (nm or {}).get("opponent_id")
        oname = (nm or {}).get("opponent_name") or ""
        if not oid or not oname or not name:
            return None
        a, b = _norm(name), _norm(oname)
        # A SHARED SURNAME WORD, not just any word (FREEZE_LOG 25): a shared
        # first name ("Alexander Bublik" v a scheduled "Alexander Shevchenko")
        # or a particle ("van", "de", "da") used to pass, and the 0.6 ratio
        # fallback let the same pair through on its long common prefix. The
        # first word of each name and particles do not count; the ratio
        # fallback now needs 0.85.
        _particles = {"van", "von", "der", "den", "de", "da", "di", "del", "la", "le",
                      "dos", "das", "du", "mac", "mc"}
        ta = {t for t in a.split()[1:] if len(t) >= 3 and t not in _particles}
        tb = {t for t in b.split()[1:] if len(t) >= 3 and t not in _particles}
        if (ta & tb) or _same_name_words(a, b) or _ratio(a, b) >= 0.85:
            return str(oid), tour, oname
        return None
    except Exception:  # noqa: BLE001
        return None


async def _evaluate(prop: dict, sem: asyncio.Semaphore, extra: dict = None):
    async with sem:
        try:
            p = await _resolve(prop["player"])
            if not p:
                log.info("POD skip (no player match): %r", prop["player"])
                return None
            p_id, tour, p_name = p
            # Opponent is in the SAME match, so the SAME tour — restrict the
            # search to avoid resolving a WTA player's opponent to a same-surname
            # ATP player (e.g. 'Xinyu Wang' -> 'Aoran Wang').
            o = await _resolve(prop["opponent"], tours=(tour,)) if prop["opponent"] else None

            # Real surface + tournament from the player's UPCOMING match (so we
            # don't guess the surface or show a stale completed event).
            nm = await _next_match(p_id, tour)
            # The opponent of that scheduled match settles who he is playing
            # when the name search found nobody, or found someone else — see
            # _scheduled_opponent (2026-10-16).
            _sched = _scheduled_opponent(nm, prop.get("opponent"), tour)
            if _sched and (not o or o[0] != _sched[0]):
                log.info("POD opponent from the scheduled match: %r -> %s (id %s)%s",
                         prop.get("opponent"), _sched[2], _sched[0],
                         (" — name search had %s" % o[2]) if o else
                         " — name search found nobody")
                o = _sched
            if not o:
                log.info("POD skip (no opponent match): %r vs %r on %s",
                         prop["player"], prop["opponent"], tour)
                return None
            o_id, _, o_name = o

            # Each list targets exactly ONE ET calendar date (2026-07-28, user): the
            # evening board (>= noon ET) is TOMORROW's slate, a morning scan (second
            # wave) is TODAY's. The old rolling [now-6h, now+24h] window spilled
            # tonight's in-progress matches (e.g. a 9 PM start) onto the next-day
            # board, and double-logged next-day matches across two consecutive boards.
            # Filtering strictly by the match's ET date fixes both.
            start = nm.get("start_timestamp")
            if not start:
                log.info("POD skip (no scheduled start): %r vs %r", p_name, o_name)
                return None
            _now_et = datetime.now(_ET)
            _evening = _now_et.hour >= 12
            _target_date = (_now_et + timedelta(days=1)).date() if _evening else _now_et.date()
            _start_et = datetime.fromtimestamp(start, timezone.utc).astimezone(_ET)
            _start_et_date = _start_et.date()

            # ── THE ASIA SWING DOES NOT FIT IN AN ET CALENDAR DAY ────────────
            # A tournament day in Singapore, Tokyo or Beijing OPENS late on one
            # ET date and finishes on the next. Singapore WTA, 2026-09-20:
            #
            #     Kasatkina  v Sasnovich   23:00 ET  Sun 09-20
            #     Mladenovic v Hibino      00:30 ET  Mon 09-21
            #     Gibson     v Ferro       02:00 ET  Mon 09-21
            #     Okamura    v Fernandez   06:30 ET  Mon 09-21
            #     Hunter     v Garland     08:00 ET  Mon 09-21
            #
            # One card, one lineup, two ET dates. Sunday's evening board targets
            # Monday and so collected every match from 00:30 on while silently
            # dropping the 23:00 opener — a play that is on the board the reader
            # is looking at, released the same day, and part of the same lineup.
            # Strict date equality cannot express that.
            #
            # A CARD IS DATED IN ITS OWN TIME ZONE. The venue clock comes from
            # the tournament name (venue_tz), so the board follows the tour
            # wherever it goes without anything being retuned per swing:
            #
            #   Singapore  board 20:00 ET Sun = 08:00 Mon local, card = Mon
            #              -> Kasatkina 23:00 ET Sun IS 11:00 Mon local. Kept.
            #   Melbourne  board 20:00 ET Sun = 12:00 Mon local; Monday's card
            #              opened at 11:00 and is under way, so card = Tue.
            #   New York   board 20:00 ET Sun = 20:00 Sun local, card = Mon, so
            #              tonight's 20:00 night session is NOT tomorrow's card.
            #
            # CARD_START_LOCAL_HOUR is the one judgement left, and it is a fact
            # about tennis rather than about a region: a card opens late morning
            # local, so before it the next card is today's and after it the next
            # card is tomorrow's.
            # Read straight off `nm`: the `tournament` local below is assigned
            # after this block, and binding it here would shadow that.
            _tz = (venue_tz.zone_for(nm.get("tournament") or "")
                   if venue_tz else None)
            if _tz is not None:
                _local_now = _now_et.astimezone(_tz)
                _started = _local_now.hour >= CARD_START_LOCAL_HOUR
                _next_card = (_local_now.date() + timedelta(days=1) if _started
                              else _local_now.date())
                _this_card = (_local_now.date() if _started
                              else _local_now.date() - timedelta(days=1))
                _card_date = _start_et.astimezone(_tz).date()
                _basis = str(_tz)
            else:
                # No venue clock (Davis Cup ties carry no city). Fall back to the
                # ET cutoff, which is what shipped before this and is no worse
                # than the behaviour it replaced. venue_tz logs the miss.
                _next_card = _target_date
                _this_card = _now_et.date()
                _card_date = (_start_et_date + timedelta(days=1)
                              if _start_et.hour >= ASIA_SLATE_CUTOFF_HOUR
                              else _start_et_date)
                _basis = "ET fallback"

            # ── WHICH CARD THIS SCAN IS FOR ──────────────────────────────────
            # The 8pm board is about the NEXT card — the one that has not begun.
            #
            # The additional scan is not. It runs at midnight ET, by which point
            # an Asia card is halfway through its own afternoon, and its job is
            # to catch what is STILL PLAYABLE — matches on the card already in
            # flight as well as the one after it. Restricting it to the next
            # card would have made it skip the rest of tonight's lineup, which
            # is exactly the board the reader is looking at. In a US or European
            # week this_card is already finished and the union collapses back to
            # the next card on its own, so nothing needs to know which swing the
            # tour is on.
            _targets = ({_next_card} if _evening else {_this_card, _next_card})

            # A match already under way is never a candidate for any board — it
            # cannot be bet — so the start must also still be ahead of us.
            if _card_date not in _targets or _start_et <= _now_et:
                log.info("POD skip (plays %s %02d:%02d ET -> %s card [%s], "
                         "targets %s): %r vs %r", _start_et_date, _start_et.hour,
                         _start_et.minute, _card_date, _basis,
                         sorted(str(x) for x in _targets), p_name, o_name)
                return None
            if _card_date != _start_et_date:
                log.info("POD keep (%02d:%02d ET on %s is the %s card at %s): "
                         "%r vs %r", _start_et.hour, _start_et.minute,
                         _start_et_date, _card_date, _basis, p_name, o_name)

            surface = nm.get("surface") or _season_surface()
            tournament = nm.get("tournament") or None

            # Pass the real tournament so the backend uses that court's ST Pace
            # Index (e.g. Bad Homburg = 36, not the generic grass 34). Flag
            # qualifying so a Grand Slam quallie stays best-of-3, not best-of-5.
            is_qualifying = bool(tournament) and "qualif" in tournament.lower()

            # ── QUALIFYING DRAWS ARE OFF THE BOARD (operator, 2026-09-24) ────
            # 30-43, 41.1% over 73 graded picks, against 55.0% on main draws
            # (z = -2.26, p = 0.024). Projection error is 62% higher there —
            # mean |actual − projection| of 2.405σ vs 1.488σ — which is the
            # mechanism: qualifying fields are thin-data players whose recent
            # form is mostly matches we have no statistics for.
            #
            # AND A HIGHER BAR MAKES IT WORSE, which is what rules out simply
            # gating it harder:
            #     conf >= 65  30-43  41%      conf >= 75  12-24  33%
            #     conf >= 70  22-33  40%      conf >= 80   7-15  32%
            # Confidence is inverted on this population, the same signature
            # that retired Aces and Total Games from the 3x. There is no
            # threshold that rescues it, so it comes off the board entirely.
            #
            # Costs ~10% of board volume (8.6 -> 7.7 graded picks per slate)
            # and lifts the record 53.6% -> 55.0%. No Pick of the Day has ever
            # come from a qualifying draw (0-0), so the star is untouched.
            #
            # Skipped HERE, before the projection call, so it also saves the
            # API round-trip rather than pricing a play we will discard.
            if is_qualifying and SKIP_QUALIFYING:
                log.info("POD: skipping %s %s — qualifying draw (%s)",
                         p_name, prop.get("prop_type"), tournament)
                return None

            payload = {
                "player_id": p_id, "opponent_id": o_id,
                "player_name": p_name, "opponent_name": o_name,
                "tour": tour, "surface": surface,
                "court": tournament or "", "qualifying": is_qualifying,
                "prop_type": prop["prop_type"], "prop_line": prop["line"],
                # Every board pricing is a priced play (FREEZE_LOG 29 — operator:
                # "bias correction should come from every priced play"): the
                # backend records it and grades it after the match. Research
                # dry runs turn it off (operator 7/26: no-post / no-DB).
                "priced_play": bool(PRICED_PLAY_FLAG),
            }
            # INDOOR IS ADDITIVE ONLY — sent when Sofascore says TRUE, omitted
            # otherwise so the backend falls back to INDOOR_TOURNAMENTS.
            #
            # The first version sent the boolean whichever way it came out, and
            # the 2026-09-21 17:00 board caught the problem immediately: the
            # Singapore WTA event reported groundType OUTDOOR, so an explicit
            # False overrode the hand-verified list entry and the ⭐ (Vekić,
            # Break Points Won) priced as an outdoor court again — the exact bug
            # the derivation was written to fix, reintroduced by the fix.
            #
            # The two sources are not symmetric. A True from Sofascore is new
            # information about a venue nobody has listed yet. A False is not
            # evidence of anything: the event-level field is frequently a
            # default, and the list is short, hand-checked and was right here.
            # So True adds, False defers. A venue wrongly ON the list stays
            # wrong, which is the status quo and visible in one place.
            if nm.get("indoor") is True:
                payload["indoor"] = True
            # Scheduled start, for the backend's shadow signals only (weather,
            # fatigue — FREEZE_LOG 17) when its own moneyline read has none.
            if isinstance(nm.get("start_timestamp"), (int, float)) and nm.get("start_timestamp"):
                payload["start_timestamp"] = nm["start_timestamp"]
            # The FanDuel pass (FREEZE_LOG 81) rides this same evaluation with
            # its own request flags; the board never passes any.
            if extra:
                payload.update(extra)
            data = None
            for attempt in range(CALC_RETRIES):
                try:
                    data = await asyncio.to_thread(_post, "/api/prop/calculate", payload, CALC_TIMEOUT)
                    break
                except (requests.exceptions.Timeout,
                        requests.exceptions.ConnectionError,
                        requests.exceptions.HTTPError) as exc:
                    # Retry transient failures only: timeouts, connection drops,
                    # and 5xx (e.g. a 502 while the backend is busy/restarting).
                    # A 4xx is a real client error — don't retry. The aborted
                    # attempt also warms the backend's player cache, so retries
                    # usually return quickly.
                    status = getattr(getattr(exc, "response", None), "status_code", None)
                    if status is not None and status < 500:
                        raise
                    if attempt == CALC_RETRIES - 1:
                        raise
                    log.info("POD calc %s for %r — retrying (%d/%d)",
                             status or type(exc).__name__, p_name, attempt + 2, CALC_RETRIES)
                    await asyncio.sleep(2.0 * (attempt + 1))
        except Exception as exc:  # noqa: BLE001
            log.warning("POD evaluate failed for %r: %s", prop.get("player"), exc)
            return None

        proj = data.get("model_projection")
        if proj is None:
            # Logged like every other skip, now that None no longer prints
            # EVAL_FAILED (FREEZE_LOG 28).
            log.info("POD skip (no projection returned): %r %s", p_name, prop.get("prop_type"))
            return None
        conf = data.get("confidence") or 0
        line = prop["line"]
        edge = proj - line
        return {
            "player": p_name, "opponent": o_name,
            "player_id": p_id, "tour": tour,
            "pp_player": prop["player"],              # original PrizePicks name (board matching)
            "prop_type": prop["prop_type"], "line": line, "original_line": line,
            "odds_type": prop.get("odds_type", "standard"),
            "standard_line": prop.get("standard_line"),   # demon's normal-line context
            "surface": payload["surface"], "tournament": tournament,
            "start_timestamp": nm.get("start_timestamp"),
            "projection": proj, "edge": edge, "edge_mag": abs(edge),
            "confidence": conf, "lean": data.get("lean"),
            # ── THE CONFIDENCE/EDGE SPLIT, IN SHADOW (2026-09-24) ────────────
            # Carried so _pick_to_record can persist them. `confidence` above is
            # still the only number any gate, rank or display reads.
            #   edge_sigma            |projection − line| / σ — how far we are
            #                         from the book in units of the player's own
            #                         spread. The "are we beating the book"
            #                         number, and the one that held on holdout.
            #   confidence_data_only  evidence with no line-derived ceiling —
            #                         confidence as it is meant to read.
            "edge_sigma": data.get("edge_sigma"),
            "confidence_data_only": data.get("confidence_data_only"),
            "p1_win_prob": data.get("p1_win_prob"), "p2_win_prob": data.get("p2_win_prob"),
            # Strength-of-field: both players' current ATP/WTA ranks and the
            # both-challenger-level flag. RECORDED, NOT RANKED ON — the flag was
            # the lead term of _rank_key until 2026-10-02 and is no longer used
            # for ordering (it demoted the better-performing group; see there).
            # Still stored on every pick because that is what made it measurable.
            "player_rank": data.get("player_rank"),
            "opponent_rank": data.get("opponent_rank"),
            "both_challenger_level": data.get("both_challenger_level"),
            # PTGW scenario-mixture surface (None for other props) — used by the
            # shadow log, the correlation guard, and the implied-claim display.
            "ptgw_p_over": data.get("ptgw_p_over"),
            "ptgw_p_win_match": data.get("ptgw_p_win_match"),
            "ptgw_implied_claim": data.get("ptgw_implied_claim"),
            "ptgw_knife_edge": data.get("ptgw_knife_edge"),
            "fs_p_over": data.get("fs_p_over"),
            "fs_implied_claim": data.get("fs_implied_claim"),
            "fs_knife_edge": data.get("fs_knife_edge"),
            # BP A2 scenario-mixture display (parity with PTGW/FS): P(over), the
            # market-anchor status/blend, the implied match claim, and the scenario
            # probabilities — so a posted BP pick shows its A2 context.
            "bp_p_over": data.get("bp_p_over"),
            "bp_anchored": data.get("bp_anchored"),
            "bp_implied_claim": data.get("bp_implied_claim"),
            "bp_blended_wp": data.get("bp_blended_wp"),
            "bp_scenario_probs": data.get("bp_scenario_probs"),
            # Total Games sportsbook anchor (None for other props). The projection
            # above is already the book-blended number; these carry the book line,
            # the edge vs the PrizePicks line, and the divergence flag for display
            # + shadow logging.
            "tg_book_line": data.get("tg_book_line"),
            "tg_model_proj": data.get("tg_model_proj"),
            "tg_book_edge": data.get("tg_book_edge"),
            "tg_anchored": data.get("tg_anchored"),
            "tg_divergent": data.get("tg_divergent"),
            # A1 interim: BP outcome-inversion guard (block from the board).
            "bp_suspended": data.get("bp_suspended"),
            "bp_suspend_reason": data.get("bp_suspend_reason"),
            "explanation": data.get("plain_english_explanation"),
            # Legacy combined score — kept for logging/diagnostics ONLY. It is NOT
            # the ranking key; see _rank_key(), which orders confidence-first with
            # edge as a pure tiebreaker. This additive blend still let a big edge
            # overcome a higher confidence (an 80-conf/6.0-edge play outscored an
            # 81-conf/4.4-edge one), which is exactly what the ranking rule forbids.
            "score": conf + abs(edge),
            "data": data,
        }


# ── THE FANDUEL PASS (FREEZE_LOG 81, operator 2026-11-02) ────────────────────
# Which of a match's board props carries its FanDuel request. Any would do —
# the backend builds the match's scenario probabilities the same way whatever
# the prop — so this is only a preference for the cheapest, match-level one.
BOOK_CARRIER_ORDER = ("Total Games", "Player Total Games Won", "Fantasy Score",
                      "Break Points Won", "Aces", "Double Faults")


async def book_markets_pass(props: list = None) -> list:
    """Every match on the PrizePicks tennis board for the next card, priced on
    FanDuel's moneyline, To Win At Least 1 Set and game spread.

    One evaluation per MATCH through _evaluate itself — the board's own player
    resolution, scheduled-opponent rule and card-date filter — with one of the
    match's standard board props as the carrier, book_markets on and
    priced_play off (the board's scan records the prop itself). Returns the
    evaluated rows; the backend's answer is row["data"]["book_markets"]."""
    if props is None:
        board = await asyncio.to_thread(_fetch_board)
        props = _parse_board(board)
    by_match: dict = {}
    for pr in props or []:
        if (pr.get("odds_type") or "standard") != "standard" or not pr.get("opponent"):
            continue
        by_match.setdefault(frozenset((_norm(pr["player"]), _norm(pr["opponent"]))), []).append(pr)

    def _order(pr):
        t = pr.get("prop_type")
        return BOOK_CARRIER_ORDER.index(t) if t in BOOK_CARRIER_ORDER else len(BOOK_CARRIER_ORDER)

    sem = asyncio.Semaphore(MAX_CONCURRENT)
    extra = {"book_markets": True, "priced_play": False}

    async def _one(cands):
        # A second carrier only when the first returned no projection at all.
        for pr in sorted(cands, key=_order)[:2]:
            r = await _evaluate(pr, sem, extra=extra)
            if isinstance(r, dict):
                return r
        return None

    res = await asyncio.gather(*[_one(v) for v in by_match.values()], return_exceptions=True)
    rows = [r for r in res if isinstance(r, dict)]
    priced = sum(1 for r in rows if ((r.get("data") or {}).get("book_markets") or {}).get("found"))
    log.info("BOOK_PASS | %d matches on the board, %d evaluated, %d on FanDuel",
             len(by_match), len(rows), priced)
    return rows


MATCHUP_PROPS = ("Break Points Won", "Aces", "Total Games", "Fantasy Score")


async def matchup_rows(props: list = None) -> list:
    """Every standard line of the Matchups props on the next card (operator
    2026-11-03; discord-bot/matchups.py), priced through _evaluate itself — the
    board's player resolution, scheduled-opponent rule and card-date filter —
    with no open-play exclusion (the matchups cover the whole card) and no
    priced-play record. One line per player per prop. It rides the 30-minute
    projection cache, so right after a board scan it costs almost nothing."""
    if props is None:
        board = await asyncio.to_thread(_fetch_board)
        # Total Games is off the board as a PICK (_POD_EXCLUDE_PROPS) but a
        # matchup is context, so its lines are kept here.
        props = _parse_board(board, keep=set(MATCHUP_PROPS))
    seen, todo = set(), []
    for pr in props or []:
        if ((pr.get("odds_type") or "standard") != "standard"
                or pr.get("prop_type") not in MATCHUP_PROPS or not pr.get("opponent")):
            continue
        key = (_norm(pr.get("player") or ""), pr["prop_type"])
        if key in seen:
            continue
        seen.add(key)
        todo.append(pr)
    sem = asyncio.Semaphore(MAX_CONCURRENT)
    res = await asyncio.gather(*[_evaluate(pr, sem, extra={"priced_play": False}) for pr in todo],
                               return_exceptions=True)
    rows = [r for r in res if isinstance(r, dict)]
    log.info("MATCHUPS | %d line(s) on the board, %d priced", len(todo), len(rows))
    return rows


def current_board_lines() -> dict:
    """Re-fetch the PrizePicks board and return
    {(norm_player, prop_type): {"line": float, "opponent": norm_opponent}}
    for the standard lines only. Used by the line-movement monitor. Empty on
    failure — never raises.

    THE OPPONENT IS PART OF THE ANSWER, NOT DECORATION. This used to return the
    bare line, so a line was identified by player and prop alone. A player
    appears on the board again the moment their NEXT match is posted, under
    exactly the same key, and the monitor read that as movement on the pick it
    was already watching. Swiatek's match had already been played when the
    monitor compared her Fantasy Score line for TOMORROW's match against
    today's projection and reported it as holding. Carrying the opponent lets
    the monitor tell "the line moved" apart from "this is a different match".
    """
    try:
        board = _fetch_board()
        out = {}
        for pr in _parse_board(board):
            out[(_norm(pr["player"]), pr["prop_type"])] = {
                "line": pr["line"],
                "opponent": _norm(pr.get("opponent") or ""),
            }
        return out
    except Exception as exc:  # noqa: BLE001
        log.warning("current_board_lines failed: %s", exc)
        return {}


def _lean_dir(pk: dict) -> str:
    """OVER/UNDER direction of a pick (from the model lean, else the edge sign)."""
    ln = (pk.get("lean") or "").upper()
    if ln in ("OVER", "UNDER"):
        return ln
    return "OVER" if (pk.get("edge") or 0) >= 0 else "UNDER"


# ── Player Total Games Won — bespoke qualification ───────────────────────────
# DEPTH GOVERNS. The depth test runs FIRST and outranks every exception below:
#   • SHALLOW (either side < 15 stat-rich surface matches): bar is the standard 80
#     with NO exceptions. The backend independently caps such plays at 76 (see
#     _PTGW_SHALLOW_CEILING in confidence.py), so a shallow PTGW play can never
#     qualify — blowout or not.
#     WHY the blowout exception cannot rescue a shallow play: the exception is
#     justified by a large win-probability gap, but that gap is ITSELF computed
#     from the same shallow data. Letting it relax the bar would let a thin-data
#     play borrow credibility from its own uncertain conclusion — the evidence for
#     the exception is exactly as unreliable as the play it would be excusing.
#     So the relaxation is only available to plays that already passed the depth
#     test, i.e. the same deep-data condition that permits the full 80 ceiling.
#
# Only for plays PASSING the depth test, the set-count rules apply (PTGW only):
#   • BLOWOUT-UNDER (75): win-prob gap > 35pp AND lean UNDER. A projected blowout
#     near-locks the set count (2 sets), removing that variance and making an
#     UNDER meaningfully safer — so it may qualify at 75 instead of 80.
#   • BLOWOUT-OVER (strict): win-prob gap > 35pp AND lean OVER gets NO relief and
#     EXTRA scrutiny — dominant wins compress games toward ~12 vs a typical 12.5
#     line, so it needs the standard 80 AND the projection must clear the line by
#     >= 1.5 games.
#   • STANDARD (80): everything else.
#   • KNIFE-EDGE (any win prob): if |projection - line| <= 0.7 the line sits in the
#     highest-variance band (straight-sets scorelines cluster at 12-14 games, so
#     12.5/13 lines are coin-flips) — subtract 10 confidence and flag it.
PLAYER_TGW_BLOWOUT_WPGAP     = 35.0   # win-prob gap (pp) above which blowout logic applies
PLAYER_TGW_BLOWOUT_UNDER_BAR = 75     # relaxed bar for a blowout UNDER — DEEP DATA ONLY
PLAYER_TGW_OVER_MIN_EDGE     = 1.5    # blowout OVER must clear the line by >= this
PLAYER_TGW_KNIFE_EDGE        = 0.7    # |proj - line| <= this → coin-flip zone
PLAYER_TGW_KNIFE_PENALTY     = 10     # confidence subtracted in the coin-flip zone
# Stat-rich surface matches required on BOTH sides for a PTGW play to reach the
# 80 ceiling AND to be eligible for the blowout-under relaxation. Mirrors the
# backend's own depth test so the bar and the ceiling agree on "deep".
PLAYER_TGW_DEEP_MIN_MATCHES  = 15


def _ptgw_depth_ok(pk: dict):
    """(deep, p1_n, p2_n) — do BOTH players clear the stat-rich depth bar?

    Prefers the backend's ``player_deep``/``opponent_deep`` flags, which are the
    SINGLE SOURCE OF TRUTH: they already carry the 7-day depth hysteresis, so this
    gate and the backend's own ceilings can't disagree about who is deep. A raw
    count read here would flap independently of the ceiling that capped the score.

    Falls back to the raw counts only if the flags are absent (older backend).
    Unknown depth is treated as SHALLOW (conservative): a missing signal can't
    demonstrate depth, and this prop compounds several models."""
    d = pk.get("data") or {}
    p1, p2 = d.get("player_ta_matches"), d.get("opponent_ta_matches")
    d1, d2 = d.get("player_deep"), d.get("opponent_deep")
    if isinstance(d1, bool) and isinstance(d2, bool):
        return (d1 and d2), p1, p2
    if not isinstance(p1, (int, float)) or not isinstance(p2, (int, float)):
        return False, p1, p2
    return (p1 >= PLAYER_TGW_DEEP_MIN_MATCHES
            and p2 >= PLAYER_TGW_DEEP_MIN_MATCHES), p1, p2


def _win_prob_gap(pk: dict):
    """Absolute win-probability gap (percentage points) between the two players,
    or None when unavailable."""
    d = pk.get("data") or {}
    g = d.get("win_prob_gap")
    if isinstance(g, (int, float)):
        return abs(g)
    w1, w2 = d.get("p1_win_prob"), d.get("p2_win_prob")
    if isinstance(w1, (int, float)) and isinstance(w2, (int, float)):
        return abs(w1 - w2)
    return None


def _apply_ptgw_knife_edge(pk: dict) -> None:
    """Knife-edge coin-flip check for Player Total Games Won — subtract 10
    confidence and set pk['coin_flip'] when the projection sits within 0.7 games
    of the line. Mutates pk once (idempotent via the _ptgw_adjusted guard)."""
    if pk.get("prop_type") != "Player Total Games Won" or pk.get("_ptgw_adjusted"):
        return
    pk["_ptgw_adjusted"] = True
    # THE BACKEND OWNS THIS NOW (FREEZE_LOG 25). The rule below compares the
    # ROUNDED fair line with the line — a mean-vs-line test on a prop whose side
    # comes from P(over), so a 70% side could be docked and a 50% one spared,
    # and the website (which never ran it) and Discord differed by 10. When the
    # backend reports `ptgw_coin_flip` it has already applied the P(over)-based
    # -10 (0.45-0.55), the same rule Break Points Won uses; only the flag is
    # carried here. Older backends that do not send it keep the old rule.
    _d = pk.get("data") or {}
    if "ptgw_coin_flip" in _d:
        if _d.get("ptgw_coin_flip"):
            pk["coin_flip"] = True
        return
    proj, line = pk.get("projection"), pk.get("line")
    if (isinstance(proj, (int, float)) and isinstance(line, (int, float))
            and abs(proj - line) <= PLAYER_TGW_KNIFE_EDGE):
        pk["coin_flip"] = True
        pk["confidence"] = (pk.get("confidence") or 0) - PLAYER_TGW_KNIFE_PENALTY
        log.info("POD_KNIFE_EDGE | %-22s Player Total Games Won proj=%.1f line=%.1f "
                 "(|Δ|<=%.1f) -> -%d conf (coin-flip zone)",
                 (pk.get("player") or "")[:22], proj, line,
                 PLAYER_TGW_KNIFE_EDGE, PLAYER_TGW_KNIFE_PENALTY)


def _ptgw_qualify(pk: dict, thin: bool = False):
    """(qualifies, bar, path) for a Player Total Games Won candidate, using its
    current (post-knife-edge) confidence. path ∈ {'shallow-standard-80',
    'standard-80', 'blowout-under-75', 'blowout-over-strict'}.

    DEPTH FIRST — see the block comment above. A shallow play gets the standard
    bar and no exception; the backend has already capped it at 76.

    ``thin`` drops the base bar to THIN_SLATE_MIN_CONF (70). Note the blowout-under
    relaxation is then clamped to the base too: at 70 the normal 75 relaxation
    would be STRICTER than the standard bar, which would invert the exception into
    a penalty. An exception must never make a play harder to qualify."""
    conf = pk.get("confidence") or 0
    proj, line = pk.get("projection"), pk.get("line")
    lean = _lean_dir(pk)
    gap = _win_prob_gap(pk)
    base = _min_conf_for("Player Total Games Won", thin=thin)   # 80, or 70 if thin
    blowout_under_bar = min(PLAYER_TGW_BLOWOUT_UNDER_BAR, base)
    blowout = gap is not None and gap > PLAYER_TGW_BLOWOUT_WPGAP

    deep, p1_n, p2_n = _ptgw_depth_ok(pk)
    if not deep:
        # Log ONLY when the depth rule actually overrode an exception the play
        # would otherwise have received — that's the interaction worth watching.
        if blowout and lean == "UNDER":
            log.info(
                "POD_PTGW_DEPTH_BLOCK | %-22s p1=%s p2=%s stat-rich (need %d both) | "
                "gap=%.0fpp UNDER would have relaxed the bar to %d — WITHHELD, bar stays "
                "%d (the gap is computed from the same shallow data) | conf=%.0f -> %s",
                (pk.get("player") or "")[:22], p1_n, p2_n, PLAYER_TGW_DEEP_MIN_MATCHES,
                gap or 0.0, PLAYER_TGW_BLOWOUT_UNDER_BAR, base, conf,
                "still qualifies" if conf >= base else "blocked",
            )
        return conf >= base, base, "shallow-standard-80"

    if blowout and lean == "UNDER":
        return (conf >= blowout_under_bar, blowout_under_bar,
                "blowout-under-%d" % blowout_under_bar)
    if blowout and lean == "OVER":
        edge_ok = (isinstance(proj, (int, float)) and isinstance(line, (int, float))
                   and (proj - line) >= PLAYER_TGW_OVER_MIN_EDGE)
        return (conf >= base and edge_ok), base, "blowout-over-strict"
    return conf >= base, base, "standard-80"


def _rel_edge(pk: dict) -> float:
    """|projection - line| / line — edge as a FRACTION of the number bet on.

    Raw edge is not comparable across props. A 2.0 edge on a 4.5 break-points
    line is enormous; the same 2.0 on a 24.5 fantasy line is noise. Ranking on
    raw edge therefore sorts by prop SCALE, not by value: measured on the graded
    record it pushed Fantasy Score to 101 of 237 board slots and cut Break
    Points from 91 to 80.
    """
    line = pk.get("line")
    edge = pk.get("edge_mag") or abs(pk.get("edge") or 0)
    if not isinstance(line, (int, float)) or not line:
        return 0.0
    return edge / abs(line)



# ── CONFIDENCE RECALIBRATION ─────────────────────────────────────────────────
# The stated confidence was not a probability. Measured on 640 graded picks it
# overstated its own hit rate at EVERY band, by 12 to 31 points, and it did not
# even order outcomes — the 70-74 band (59.2%) beat the 80+ band (55.1%), and
# 75-79 came in at 46.0%. An "82% confidence" play that hits 55% is a number
# making a promise it cannot keep, and it is shown to subscribers.
#
# What DOES order outcomes is relative edge, which is now the ranking key. So
# the displayed number is derived from the same quantity the board sorts on,
# fitted to what actually happened. On the props we post (BP / FS / PTGW),
# 324 graded picks, a logistic on a play's rel-edge PERCENTILE within its slate:
#
#     P(win) = 1 / (1 + exp(-(0.0425 + 0.6977 * pct)))
#
#     pct 0.00 -> 51.1%      observed bottom third   51.9%
#     pct 0.50 -> 59.7%      observed middle third   61.1%
#     pct 1.00 -> 67.7%      observed top third      65.7%
#
# Percentile rather than raw rel_edge on purpose: rel_edge is heavy-tailed, and
# a logistic fitted on it directly spans only 57-61% — too flat to say anything.
# The percentile version is monotone and tracks the observed thirds closely.
#
# THE RANGE IS NARROW BECAUSE THE TRUTH IS NARROW. 51-68% is the honest spread
# of a board whose base rate is 59.6%; the old 65-95% display was inventing
# precision the record does not support. A smaller number that is true is worth
# more than a large one that is not, and it is the number a subscriber will
# check against the track record.
#
# GATING IS UNAFFECTED. BOARD_MIN_CONF still reads the RAW confidence, so this
# cannot quietly empty the board — a 51-68 scale against a 65 floor would reject
# almost everything. Raw decides eligibility; calibrated is what gets shown.
CALIB_B0 = 0.0425
CALIB_B1 = 0.6977
CALIB_MIN, CALIB_MAX = 50.0, 70.0

# ── THE PERCENTILE IS MEASURED AGAINST A FIXED DISTRIBUTION ──────────────────
# It used to be the percentile WITHIN THIS POOL, and the website used the
# percentile within its own visible board — the same formula over two different
# populations. So one play carried two different "confidence" numbers depending
# on whether you read it in Discord or on the site, and the site's moved whenever
# a filter changed what was visible. Reported by the operator on the Avanesyan
# O4.5 Break Points Won card: 65 on the website, a different number in the bot.
#
# A percentile only needs SOME distribution to measure against; it does not have
# to be the caller's own pool. This is the relative-edge distribution of the
# graded record (707 picks, every 5th percentile), so the number is a property of
# the PLAY — anything holding a projection and a line computes the same value.
#
# MUST STAY IN SYNC with data.js REL_EDGE_Q — that is the whole point.
REL_EDGE_Q = [
    0.0, 0.073171, 0.102326, 0.120837, 0.135273, 0.145644, 0.158852, 0.171429,
    0.186295, 0.2, 0.222222, 0.24, 0.260279, 0.288106, 0.315429, 0.368421,
    0.424242, 0.457582, 0.529412, 0.691282, 2.8,
]


def rel_edge_pct(rel: float) -> float:
    """Where `rel` sits in the graded record, 0-1, linearly interpolated."""
    try:
        r = float(rel)
    except (TypeError, ValueError):
        return 0.0
    q, last = REL_EDGE_Q, len(REL_EDGE_Q) - 1
    if r <= q[0]:
        return 0.0
    if r >= q[last]:
        return 1.0
    for i in range(last):
        if q[i] <= r <= q[i + 1]:
            span = q[i + 1] - q[i]
            return (i + ((r - q[i]) / span if span else 0.0)) / last
    return 1.0


def calibrated_confidence(pct: float) -> float:
    """Honest hit-rate estimate for a play at rel-edge percentile `pct` (0-1)."""
    import math
    try:
        q = min(1.0, max(0.0, float(pct)))
        p = 1.0 / (1.0 + math.exp(-(CALIB_B0 + CALIB_B1 * q))) * 100.0
        return round(min(CALIB_MAX, max(CALIB_MIN, p)), 1)
    except Exception:  # noqa: BLE001
        return 59.6      # the measured base rate — never a guess dressed as one


def confidence_for(projection, line) -> float:
    """The ONE displayed-confidence function, matching data.js confidenceFrom."""
    try:
        ln, proj = float(line), float(projection)
    except (TypeError, ValueError):
        return None
    if not ln:
        return None
    return calibrated_confidence(rel_edge_pct(abs(proj - ln) / abs(ln)))


def attach_calibrated_confidence(picks: list) -> None:
    """Set `confidence_calibrated` on every pick from its OWN relative edge.
    Mutates in place; never raises."""
    try:
        for p in (picks or []):
            if not isinstance(p, dict):
                continue
            c = confidence_for(p.get("projection"), p.get("line"))
            p["confidence_calibrated"] = c if c is not None else 59.6
    except Exception:  # noqa: BLE001 — a display number must never cost the board
        log.exception("calibrated confidence failed")


def _rank_key(pk: dict) -> tuple:
    """Ranking key (sort DESCENDING). Two levels:

      0. confidence  — the PRIMARY term
      1. rel_edge    — |projection - line| / line, tiebreaker among plays of
                       equal confidence

    A third term led this tuple until 2026-10-02 and dominated both of these;
    see the note on the return statement for what it did and why it is gone.

    REVERTED TO CONFIDENCE-FIRST 2026-09-20 (operator), after an edge-first
    board went out reading as a list of low-confidence plays. The reasoning,
    and it is the right reasoning: a large edge computed from thin evidence is
    not a large edge. Confidence is the model's own statement about how much
    data stands behind the projection, so ordering purely on edge surfaces
    precisely the plays where the projection is least supported — the edge is
    biggest exactly where the number is least trustworthy.

    THE EVIDENCE FOR EDGE-FIRST IS KEPT BELOW, because it is real and it was
    measured, and whoever revisits this should see both sides rather than
    rediscover it. Note its own caveat: it is IN-SAMPLE. The rule was chosen by
    testing on the picks it was then scored on, and a board ranked that way
    looked wrong in production on the first slate it shipped.

    Measured on 640 graded picks, confidence does not order outcomes — it is
    NON-MONOTONIC:

        conf 65-69   86-72   54.4%      conf 75-79   63-74   46.0%
        conf 70-74   87-60   59.2%      conf 80+    109-89   55.1%

    The 70-74 band beats the 80+ band. Every band also overstates its own hit
    rate by 12-31 points, so the number was never a probability. Meanwhile
    relative edge DOES order them, and the difference compounds through a
    board that only has eight slots: on the props we post (BP / FS / PTGW),
    37 slates, 269 picks —

        rank by confidence   top3 57.7%   top5 59.2%   top8 59.1%
        rank by rel_edge     top3 64.0%   top5 64.2%   top8 61.2%
        POTD (#1 only)       62.2%  ->  73.0%

    RELATIVE rather than raw, deliberately. Raw edge scores better on the single
    POTD (83.8%) but gets there by picking Fantasy Score 25 times in 37 — the
    prop with the biggest line values. That is scale, not skill, and it is
    fragile. Relative edge surfaces the MOST Break Points (93 vs 91) and lifts
    their hit rate from 53% to 57%, which is the value that was being cut by a
    confidence sort in the first place.

    Confidence has not been discarded: BOARD_MIN_CONF still decides what is
    ELIGIBLE. It answers "is this trustworthy enough to post"; relative edge
    answers "how good is it". Those are different questions and were being
    answered by the same number.

    CAVEAT, stated because it should shape expectations: the comparison above is
    in-sample — the rule was chosen by testing on the same picks it is scored
    on. The direction holds at every board size and on two different prop
    subsets, and it matches an independent finding (confidence bands are
    non-monotonic, edge quartiles are not), but the live number should be
    expected to land below the backtest.
    """
    # ── THE TOUR-LEVEL TERM IS GONE (2026-10-02, operator) ───────────────────
    # It used to lead this tuple as `0 if both_challenger_level else 1`, and
    # because the comparison is lexicographic that one bit outranked confidence
    # AND edge together: a challenger-vs-challenger play could not place above a
    # tour play at ANY confidence or edge. It did not deprioritise, it exiled.
    #
    # The 10/2 board is what that looks like. Alexandra Shubladze — conf 72,
    # OVER 5.5 BP won, proj 7.0, edge +1.5 — was the ONLY pick on the card with
    # the flag set (rank 163 vs 421), and it was posted 10th, beneath Djokovic
    # at 71 and Jeanjean at 67 (edge -0.5). Strip the flag and the card is in
    # exact confidence order; with it, one play is cut off the bottom.
    #
    # AND THE DEMOTION POINTS THE WRONG WAY. Measured 2026-09-24 on 723 graded
    # in-record picks, classified by world rank from the pricer's own rankings
    # feed — challenger-level plays are the BETTER group:
    #
    #     both outside top 150     37-29   n= 66   56.1%
    #     both inside top 150     240-220  n=460   52.2%
    #
    # Dropping those picks entirely would have made the record WORSE (53.7% ->
    # 53.4%). The real drag is the top of the rankings (1-30 at 48.5%, the
    # largest bucket), because the book prices marquee players sharpest and the
    # edge lives a tier down. So this term was burying the plays that earn most.
    #
    # The flag is still COMPUTED AND STORED on every pick — it is how that was
    # measured and how it stays measurable. It just no longer sorts anything.
    return (pk.get("confidence") or 0,
            _rel_edge(pk))


# ── Prop-reliability tiers for the per-player dedupe (7/23 audit, Fix C1) ─────
# When a player has several qualifying props, which one REPRESENTS them on the
# board should weight how reliably the model handles that PROP TYPE, not raw
# confidence alone — otherwise a fragile prop's noisy 70 displaces a robust prop's
# 69. Lower tier number = more reliable = preferred. SELECTION ONLY: this changes
# which prop is kept per player, never the displayed confidence, and never the
# global board ORDER (that stays _rank_key / confidence).
#   Tier 1  Break Points Won, Aces        (discrete, directly-counted)
#   Tier 2  Total Games, Player Total Games Won, Fantasy Score  (scenario/derived)
#   Tier 3  Double Faults                 (rare event, highest relative variance)
# PROVISIONAL (A3, 2026-07-23): Break Points Won was just rebuilt (A2) and A3
# surfaced a base_proj underestimation vs weak/challenger opponents — its Tier-1
# rank is NOT yet certified. If the board shows BP displacing stronger props,
# demote it to 2 here (one-line change); the mechanism is independent of the map.
DEDUPE_TIER_OVERRIDE_MARGIN = 8   # a lower-tier prop must LEAD by >= this to win
_PROP_TIER = {
    "Break Points Won": 1, "Aces": 1,
    "Total Games": 2, "Player Total Games Won": 2, "Fantasy Score": 2,
    # Derived from hold rate x save rate rather than counted directly, and
    # ungraded — tier 2 until it earns better.
    "Break Points Saved": 2,
    "Double Faults": 3,
}


def _prop_tier(ptype: str) -> int:
    return _PROP_TIER.get(ptype, 2)          # unknown/demon -> middle tier


def _dedupe_preferred(cand: dict, cur: dict) -> bool:
    """True if cand should REPLACE cur as a player's single board entry.

    Higher reliability tier (lower number) wins UNLESS the lower-tier pick leads by
    >= DEDUPE_TIER_OVERRIDE_MARGIN in displayed confidence. Within one tier: higher
    _rank_key (confidence, then edge). Symmetric in the arguments; confidences are
    never modified — this is selection only."""
    tc, tu = _prop_tier(cand.get("prop_type")), _prop_tier(cur.get("prop_type"))
    if tc != tu:
        hi, lo = (cand, cur) if tc < tu else (cur, cand)     # hi = better (lower) tier
        lead = (lo.get("confidence") or 0) - (hi.get("confidence") or 0)
        winner = lo if lead >= DEDUPE_TIER_OVERRIDE_MARGIN else hi
        return winner is cand
    return _rank_key(cand) > _rank_key(cur)                  # same tier: confidence-first


def _passes_quality(pk: dict) -> bool:
    """v2 board quality gate — a single uniform floor for EVERY prop type. The
    PTGW bespoke bar logic is retired; PTGW's depth ceiling and structural guards
    still shape its confidence upstream (in confidence.py / main.py), and here it
    clears the same 65 floor as everything else. Demons use _demon_qualifies."""
    if pk.get("odds_type") == "demon":
        return _demon_qualifies(pk)
    # BOARD_MIN_EDGE_SIGMA is 0 (off) by default, so this is a no-op unless the
    # operator sets it — the record does not support a board-wide edge floor.
    # See the bucket table at SLIP_MIN_EDGE_SIGMA: sub-0.3σ picks went 45-33.
    if not _edge_sigma_ok(pk, BOARD_MIN_EDGE_SIGMA):
        return False
    return (pk.get("confidence") or 0) >= BOARD_MIN_CONF


def _demon_qualifies(pk: dict) -> bool:
    """A demon qualifies for the board/3x ONLY when it clears the elevated demon
    bars AND points OVER (demons are over-only by platform rule). Every rejection
    is logged so the bars can be reviewed against what they filter. Returns False
    (never posts) unless all three hold: OVER lean, conf >= 85, edge >= 0.9."""
    conf = pk.get("confidence") or 0
    proj = pk.get("projection")
    line = pk.get("line")
    edge = (proj - line) if isinstance(proj, (int, float)) and isinstance(line, (int, float)) else None
    who = (pk.get("player") or "")[:22]
    # Over-only: a demon whose model edge points UNDER is not a play, ever.
    if _lean_dir(pk) != "OVER":
        log.info("POD_DEMON_REJECT | demon_under_no_play | %-22s %-18s line=%-5s "
                 "proj=%-6s conf=%-3.0f edge=%s — demons are over-only, discarded",
                 who, (pk.get("prop_type") or "")[:18], line,
                 "%.2f" % proj if isinstance(proj, (int, float)) else "?", conf,
                 "%+.2f" % edge if edge is not None else "?")
        return False
    conf_ok = conf >= DEMON_MIN_CONF
    edge_ok = edge is not None and edge >= DEMON_MIN_EDGE
    if conf_ok and edge_ok:
        log.info("POD_DEMON_OK | %-22s %-18s line=%-5s proj=%-6.2f conf=%-3.0f edge=%+.2f "
                 "(bars %d/%.1f) -> QUALIFIES",
                 who, (pk.get("prop_type") or "")[:18], line, proj, conf, edge,
                 DEMON_MIN_CONF, DEMON_MIN_EDGE)
        return True
    _why = []
    if not conf_ok:
        _why.append("conf %.0f < %d" % (conf, DEMON_MIN_CONF))
    if not edge_ok:
        _why.append("edge %s < %.1f" % (("%+.2f" % edge) if edge is not None else "?", DEMON_MIN_EDGE))
    log.info("POD_DEMON_REJECT | %-22s %-18s line=%-5s proj=%-6s conf=%-3.0f edge=%s -> "
             "below bars (%s)",
             who, (pk.get("prop_type") or "")[:18], line,
             "%.2f" % proj if isinstance(proj, (int, float)) else "?", conf,
             "%+.2f" % edge if edge is not None else "?", "; ".join(_why))
    return False


# Per-match stat field per prop, for the recent-form-vs-line check.
_POD_STAT_KEY = {
    "Aces":                   "aces",
    "Break Points Won":       "bp_converted_count",
    "Total Games":            "total_match_games",
    "Player Total Games Won": "total_games_won",
}


def _recent_supports_lean(pk: dict, lookback: int = 5, min_n: int = 3) -> bool:
    """True if the player's RECENT same-surface form supports the pick's lean —
    the majority of the last ``lookback`` matches landed on the lean's side of
    the line. Catches projections that contradict recent reality (e.g. Cilic
    Aces projected OVER 10.5 while he'd cleared it in only 2 of his last 5 grass
    matches, then finished with 2). Returns True when there's too little form
    data to judge, so we don't over-filter thin-history players."""
    lean = (pk.get("lean") or "").upper()
    line = pk.get("line")
    key = _POD_STAT_KEY.get(pk.get("prop_type"))
    ms = (pk.get("data") or {}).get("player_surface_matches") or []
    if lean not in ("OVER", "UNDER") or not key or not isinstance(line, (int, float)):
        return True
    over = under = 0
    for m in ms[:lookback]:
        v = m.get(key) if isinstance(m, dict) else None
        if not isinstance(v, (int, float)):
            continue
        if v > line:
            over += 1
        elif v < line:
            under += 1
    if over + under < min_n:        # too few stat-bearing matches → don't filter
        return True
    supports = (over >= under) if lean == "OVER" else (under >= over)
    if not supports:
        # A FLAG, NOT A GATE — and the line says so. The hard gate was dropped
        # on 2026-06-30 (commit 40a80bc: recent form is already inside the
        # projection), but this message kept saying "excluding", so on
        # 2026-10-16 the log read as if Maja Chwalinska's BP UNDER had been
        # excluded while she held the star. Wording only; nothing gates on it.
        log.info("POD: %s %s %s — recent form diverges (over=%d under=%d, lean=%s) "
                 "— flagged only, not a gate", pk.get("player"), pk.get("prop_type"),
                 line, over, under, lean)
    return supports


# ── STEPS 4 + 7: select the best picks, fully isolated ──────────────────────
async def _rank_board(props: list = None, book: str = "prizepicks",
                      exclude: set = None, exclude_matches: set = None,
                      drop_props: set = None):
    """Evaluate the whole board ONCE and return the qualifying candidates,
    deduped to each player's single best play, sorted best-first.

    Returns None when the board has no eligible props (so callers can tell
    "nothing on the board" apart from "nothing qualified" = []). Raises only on
    unexpected errors — callers wrap. This is the shared evaluation pass behind
    both the Pick of the Day and the 3x slip, so the heavy serialized backend
    calc runs a single time per trigger.

    ``drop_props`` names prop types the caller's post does not carry (the bot's
    TENNIS_SLIP_EXCLUDE_PROPS while slips are what posts); they leave before
    the dedupes and the caps. None = every prop, unchanged."""
    # `props` lets a DIFFERENT book feed the same machine (2026-08-03). Underdog
    # passes its own parsed board here so it inherits EVERY gate — per-prop
    # confidence bars, the thin-slate drop, per-prop board caps, the tier-aware
    # per-player dedupe, the ranking rule and star eligibility — rather than
    # reimplementing them and letting the two boards drift apart. None = the
    # normal PrizePicks path, unchanged.
    if props is None:
        board = await asyncio.to_thread(_fetch_board)
        props = _parse_board(board)
        LAST_BOARD_PROPS[:] = props
    if not props:
        # A PAIR, like every other return. Every caller unpacks two values, so a
        # bare None raised a TypeError that generate_ranked_and_slip swallowed into
        # an empty board — a failed PrizePicks fetch then posted "No qualifying
        # plays today" publicly (FREEZE_LOG 25). Callers test `ordered is None`.
        log.info("POD: no eligible tennis props on the board")
        return None, False

    # Reset per run — this list is read by the caller straight after, and a stale
    # entry would be logged twice on the next board.
    LAST_SHADOW_PICKS.clear()
    # Filled per run and published on return (FREEZE_LOG 28): appending to the
    # shared list mid-run let an overlapping run (the other book, a pre-warm) mix
    # its shadow picks into this run's.
    _run_shadow: list = []

    # Shadow set is per BOOK — see SHADOW_PROPS_BY_BOOK. An unknown book falls
    # back to the PrizePicks set, which is the conservative direction: it shadows
    # more, never less.
    _shadow_set = SHADOW_PROPS_BY_BOOK.get((book or "").lower(), SHADOW_PROPS)
    if _shadow_set:
        log.info("POD_SHADOW_SET | book=%s | %s", book, sorted(_shadow_set))

    # One evaluation per (player, prop, odds_type) — the projection is line-
    # independent, but a demon carries a DIFFERENT (boosted) line than the
    # standard, so both variants must be evaluated separately against their lines.
    seen, by_type = set(), {}
    for pr in props:
        k = (_norm(pr["player"]), pr["prop_type"], pr.get("odds_type", "standard"))
        if k in seen:
            continue
        seen.add(k)
        by_type.setdefault(pr["prop_type"], []).append(pr)

    # Balance the capped sample across ALL prop types (round-robin) so Total
    # Games doesn't crowd out Aces / Double Faults / Break Points Won.
    uniq, lists = [], [v for v in by_type.values()]
    while len(uniq) < MAX_PROPS and any(lists):
        for lst in lists:
            if lst:
                uniq.append(lst.pop(0))
                if len(uniq) >= MAX_PROPS:
                    break

    sem = asyncio.Semaphore(MAX_CONCURRENT)
    results = await asyncio.gather(*[_evaluate(pr, sem) for pr in uniq],
                                   return_exceptions=True)
    # STEP 1 — log EVERY evaluated candidate + why it passed/failed, so a
    # zero-pick day is fully debuggable from the Railway logs.
    # NOTE: the recent-form HARD gate (_recent_supports_lean) is no longer a
    # filter — recent form is already folded into the projection by the
    # opponent-weighted recent-form pull, so excluding on it again
    # double-counted it. It's still computed + logged as an info signal.
    picks = []
    by_type_qual = {}   # qualifying count per prop type
    by_type_eval = {}   # SCORED count per prop type — the composition denominator

    # THIN-SLATE CHECK — decided BEFORE any gating, from the candidates that
    # actually scored. Everything is scored regardless; only the BAR changes, so
    # this costs nothing and never re-evaluates the board.
    scored = [r for r in results if isinstance(r, dict)]
    thin_slate = len(scored) < THIN_SLATE_SCORED_MAX
    if thin_slate:
        log.info("POD_THIN_SLATE | only %d candidates scored (<%d) — dropping EVERY "
                 "confidence gate to %d. Normal bars (75/80/85) select nothing on a "
                 "board this thin; edge differential does the separating via the "
                 "existing confidence-first / edge-tiebreak ranking.",
                 len(scored), THIN_SLATE_SCORED_MAX, THIN_SLATE_MIN_CONF)

    for r in results:
        if r is None:
            continue   # a deliberate skip, already logged with its reason (FREEZE_LOG 28)
        if not isinstance(r, dict):
            log.info("POD_CAND | EVAL_FAILED | %s", f"{type(r).__name__}: {r}"[:120])
            continue
        ptype = r.get("prop_type")
        by_type_eval[ptype] = by_type_eval.get(ptype, 0) + 1
        # PTGW: apply the knife-edge penalty (mutates conf + coin_flip) FIRST — a
        # confidence adjustment, UNCHANGED by v2 — then, while the rebuild is
        # disabled, record its shadow projection and exclude it from the board.
        if ptype == "Player Total Games Won":
            _apply_ptgw_knife_edge(r)
            if not PTGW_ENABLED:
                log.info("POD_PTGW_SHADOW | %-22s conf=%-3.0f p_over=%-5s line=%-5s lean=%-5s "
                         "claim=%s — EXCLUDED (PTGW_ENABLED=false, rebuild)",
                         (r.get("player") or "")[:22], r.get("confidence") or 0,
                         r.get("ptgw_p_over"), r.get("line"), _lean_dir(r),
                         r.get("ptgw_implied_claim") or "?")
                continue
        # Fantasy Score: shadow mode until FS_ENABLED flips. Log the projection so
        # it can be judged on live slates, then exclude from the board. An FS demon
        # is structurally impossible (FS ceiling 80 < DEMON_MIN_CONF 85) — log any
        # that would otherwise qualify, per spec.
        if ptype == "Fantasy Score":
            if r.get("odds_type") == "demon":
                log.info("POD_FS_DEMON | %-22s conf=%-3.0f line=%-5s — FS demon "
                         "(impossible: FS ceiling 80 < demon bar %d), logged",
                         (r.get("player") or "")[:22], r.get("confidence") or 0,
                         r.get("line"), DEMON_MIN_CONF)
            if not FS_ENABLED:
                log.info("POD_FS_SHADOW | %-22s conf=%-3.0f p_over=%-5s line=%-5s lean=%-5s "
                         "claim=%s — EXCLUDED (FS_ENABLED=false, shadow)",
                         (r.get("player") or "")[:22], r.get("confidence") or 0,
                         r.get("fs_p_over"), r.get("line"), _lean_dir(r),
                         r.get("fs_implied_claim") or "?")
                continue
        # A1 interim (7/23 audit): the projector suspends Break Points Won picks in
        # the outcome-inversion zone (lopsided win prob / >=4 breaks at <35% win).
        # Block them from the board entirely — the projection is real but the lean
        # can invert until the A2 scenario rebuild lands.
        if r.get("bp_suspended"):
            log.info("POD_BP_SUSPENDED | %-22s conf=%-3.0f proj=%-6s line=%-5s — %s",
                     (r.get("player") or "")[:22], r.get("confidence") or 0,
                     r.get("projection"), r.get("line"),
                     r.get("bp_suspend_reason") or "outcome-inversion guard")
            continue
        # Demons: elevated bars, over-only (see _demon_qualifies, which logs its
        # own accept/reject line). Standard props: the uniform v2 65 floor.
        conf = r.get("confidence") or 0
        if r.get("odds_type") == "demon":
            bar = DEMON_MIN_CONF
            ok = _demon_qualifies(r)
        else:
            bar = _min_conf_for(ptype)
            ok = conf >= bar
            log.info("POD_CAND | %-22s %-18s line=%-5s conf=%-3.0f proj=%-6.2f edge=%+5.2f "
                     "recent_ok=%-5s bar=%d -> %s",
                     (r.get("player") or "")[:22], (ptype or "")[:18],
                     r.get("line"), conf, r.get("projection") or 0.0, r.get("edge") or 0.0,
                     _recent_supports_lean(r), bar,
                     "QUALIFIES" if ok else ("below v2 floor %d" % bar))
        # SHADOW: qualified, but diverted before it can reach the board, the star
        # or the 3x. Collected so the caller can log it as excluded_from_record —
        # the whole point is to accumulate graded out-of-sample picks.
        # CALIBRATED-RATE GATE. Checked before the shadow diversion so a prop
        # that has never cleared breakeven cannot reach the board on a high
        # confidence number that has been measured not to predict anything.
        if ok and not _prop_rate_ok(ptype):
            log.info("POD_RATE_GATE | %-22s %-18s conf=%-3.0f — BLOCKED, %s has "
                     "graded %.1f%% against a %.1f%% breakeven",
                     (r.get("player") or "")[:22], (ptype or "")[:18], conf,
                     ptype, 100 * PROP_BASE_RATE.get(ptype, PROP_RATE_UNKNOWN),
                     100 * PROP_MIN_RATE)
            continue
        if ok and ptype in _shadow_set:
            _run_shadow.append(r)
            log.info("POD_SHADOW | %-22s %-18s line=%-5s conf=%-3.0f proj=%-6.2f "
                     "lean=%-5s — QUALIFIED, logged not posted (SHADOW_PROPS)",
                     (r.get("player") or "")[:22], (ptype or "")[:18],
                     r.get("line"), conf, r.get("projection") or 0.0, _lean_dir(r))
            continue
        # A PROP THIS POST DOES NOT CARRY (operator, 2026-11-02: "aces and
        # double faults need to be removed from tennis slips", FREEZE_LOG 80).
        # It leaves here, with the shadow props, before the per-player and
        # per-match dedupes and the caps — so the same player's or match's next
        # play takes the slot — and the ⭐ is chosen without it. Not logged: the
        # priced-play log already holds every line.
        if ok and drop_props and ptype in drop_props:
            log.info("POD_DROP_PROP | %-22s %-18s line=%-5s conf=%-3.0f — QUALIFIED, not "
                     "posted (this post carries no %s)",
                     (r.get("player") or "")[:22], (ptype or "")[:18], r.get("line"), conf,
                     ptype)
            continue
        if ok:
            picks.append(r)
            by_type_qual[ptype] = by_type_qual.get(ptype, 0) + 1
            # One-week v2-vs-v1 delta: would this pick have been EXCLUDED under v1?
            if datetime.now(_ET).strftime("%Y-%m-%d") <= V2_DIFF_LOG_UNTIL:
                _is_demon = r.get("odds_type") == "demon"
                _v1_excluded_df = ptype == "Double Faults"   # v1 barred DF from the board
                # v1 evaluated neither DF (board-excluded) nor demons (odds_type filtered).
                _v1_ok = (not _v1_excluded_df) and (not _is_demon) and conf >= _v1_min_conf_for(ptype)
                if not _v1_ok:
                    _why = ("evaluated demons (odds_type filtered)" if _is_demon
                            else "excluded DF from board" if _v1_excluded_df
                            else "bar was %d" % _v1_min_conf_for(ptype))
                    log.info("POD_V2_DIFF | %-22s %-18s conf=%-3.0f line=%-5s -> ADDED by v2 "
                             "(v1 never %s)",
                             (r.get("player") or "")[:22], (ptype or "")[:18], conf,
                             r.get("line"), _why)
    log.info("POD: evaluated=%d eligible=%d (v2 uniform board floor=%d, POTD bar=%d)",
             len(uniq), len(picks), BOARD_MIN_CONF, POTD_THRESHOLD)

    # ── BOARD COMPOSITION ────────────────────────────────────────────────────
    # One line per prop type: how many were scored vs how many qualified, and what
    # SHARE of the final list each type holds. Composition drift is the thing that
    # gets noticed by eye far too late — Total Games quietly filling the board at
    # 80-82 after the data fixes changed measured variance is exactly the pattern
    # this makes visible daily. A type trending toward a majority share is the
    # signal to look at its bar, not at the individual plays.
    _total_q = len(picks)
    for _pt in sorted(set(list(by_type_eval.keys()) + list(by_type_qual.keys()))):
        _ev, _q = by_type_eval.get(_pt, 0), by_type_qual.get(_pt, 0)
        log.info("POD_COMPOSITION | %-22s scored=%-3d qualified=%-3d (%4.1f%% pass) "
                 "| %4.1f%% of list | bar=%d",
                 _pt or "?", _ev, _q, (_q / _ev * 100) if _ev else 0.0,
                 (_q / _total_q * 100) if _total_q else 0.0, _min_conf_for(_pt))
    log.info("POD_COMPOSITION | TOTAL qualifying=%d | by type: %s",
             _total_q, dict(by_type_qual) or "none")

    # ── ALREADY-POSTED PLAYS LEAVE BEFORE THE DEDUPE AND THE CAPS ────────────
    # (2026-10-18, FREEZE_LOG 25.) Callers used to drop open/posted plays AFTER
    # this function, so those plays still took the per-player, per-match and
    # per-prop slots on the way through. The 10/17 8 PM Late Value scored 26
    # qualifiers, the 2-per-prop cap kept Virtanen's and Basavareddy's Fantasy
    # Scores (already posted) and Parks' Double Faults (already open), dropped
    # twelve Fantasy Scores and three Double Faults — Roman Safiullin U23.5 at
    # 70 among them — and the rescan then found "0 of 0" new plays. The 18:45
    # board lost Kamilla Rakhimova's Double Faults (74) the same way.
    # `exclude` holds (player, prop) keys of plays already posted or open;
    # `exclude_matches` the {player, opponent} of each — one play per match
    # holds across the day's lists, as the one-per-match rule below always
    # did by accident. None = the old behaviour, unchanged.
    if exclude or exclude_matches:
        _gone = [pk for pk in picks if is_open_play(pk, exclude, exclude_matches)]
        if _gone:
            _gone_ids = {id(pk) for pk in _gone}
            picks = [pk for pk in picks if id(pk) not in _gone_ids]
            log.info("POD_ALREADY_POSTED | %d qualifying play(s) already posted or open, or on "
                     "a match that is, removed BEFORE the dedupe and caps (%d remain): %s",
                     len(_gone), len(picks),
                     ", ".join(f"{pk.get('player')} {pk.get('prop_type')}" for pk in _gone)[:600])
    picks.sort(key=_rank_key, reverse=True)
    # Per-player selection: normally ONE best play per player, tier-aware (Fix C1) —
    # the more reliably-modelled prop TYPE represents the player unless a lower-tier
    # prop leads by >= DEDUPE_TIER_OVERRIDE_MARGIN. EXCEPTION (2026-07-29, user):
    # when a player has 2+ props each at >= POTD_THRESHOLD (80) confidence, show ALL
    # of those high-confidence props — a genuinely strong second play on the same
    # player is worth surfacing, not hiding. Below that, still just the single best.
    # SELECTION ONLY — displayed confidence is untouched; global ORDER stays _rank_key.
    _props_by_player: dict = {}
    for pk in picks:
        _props_by_player.setdefault(_norm(pk["player"]), []).append(pk)
    _selected: list = []
    for _plist in _props_by_player.values():
        _high = [p for p in _plist if (p.get("confidence") or 0) >= POTD_THRESHOLD]
        if len(_high) >= 2:
            _selected.extend(_high)      # multiple 80%+ props on one player -> keep all
            log.info("POD_DEDUPE_MULTI | %-22s kept %d plays (all >=%d): %s",
                     (_plist[0].get("player") or "")[:22], len(_high), POTD_THRESHOLD,
                     ", ".join("%s(%.0f)" % (p.get("prop_type"), p.get("confidence") or 0) for p in _high))
            continue
        best = _plist[0]                 # picks is rank-sorted, so [0] is the top play
        for cand in _plist[1:]:
            if _dedupe_preferred(cand, best):
                best = cand
        if len(_plist) > 1:
            log.info("POD_DEDUPE_TIER | %-22s kept %s(t%d,%.0f) as single best of %d props",
                     (best.get("player") or "")[:22], best.get("prop_type"),
                     _prop_tier(best.get("prop_type")), best.get("confidence") or 0, len(_plist))
        _selected.append(best)
    ordered = sorted(_selected, key=_rank_key, reverse=True)
    # Honest hit-rate estimate for display — see attach_calibrated_confidence.
    attach_calibrated_confidence(ordered)

    # ── Per-MATCH dedupe (2026-08-05, user) + PER-PROP CAP ───────────────────
    # The pass above is per-PLAYER, so it cannot see that two survivors are the
    # two sides of ONE match — Bouzkova OVER 4.5 BPS (84) and Townsend OVER 4.5
    # BPS (76) both reached the 8/5 board off the same fixture. That is one match
    # represented twice, and for the mirrored props (BP saved/won, total games)
    # the two sides are close to the same bet stated from opposite ends.
    # So ONE play per match, and at most BOARD_MAX_PER_PROP of any one prop type
    # (Double Faults: one, see BOARD_MAX_BY_PROP), Break Points Won exempt.
    # FREEZE_LOG 28: both now run in ONE walk, and same-match plays are settled
    # by the per-player tier rule — see _one_per_match_and_caps.
    ordered = _one_per_match_and_caps(ordered)

    # ── Part 3 slate-correlation guard (only meaningful once PTGW_ENABLED) ────
    # Flag when the
    # surviving PTGW picks all imply the same match direction (e.g. all "favourite
    # wins in straights") — a correlated cluster that is really one bet repeated.
    # (Read after the caps now, since match dedupe and caps are one walk.)
    if PTGW_ENABLED:
        _ptgw = [pk for pk in ordered if pk.get("prop_type") == "Player Total Games Won"]
        if len(_ptgw) >= 2:
            _dirs = {_lean_dir(pk) for pk in _ptgw}
            if len(_dirs) == 1:
                for pk in _ptgw:
                    pk["ptgw_correlated"] = True
                log.info("POD_PTGW_CORR | %d PTGW picks ALL %s — correlated cluster flagged",
                         len(_ptgw), next(iter(_dirs)))

    LAST_SHADOW_PICKS[:] = _run_shadow   # this run's shadow picks — see _run_shadow
    return ordered, thin_slate


def _select_potd(ordered: list, n: int = 3) -> list:
    """The Pick of the Day selection — top-N of the ranking with direction
    diversity. Pure (no I/O); operates on the output of ``_rank_board``.
    UNCHANGED POTD logic (just factored out of the old generate_picks)."""
    top = ordered[:max(1, n)]
    # Direction diversity — don't surface all OVERs or all UNDERs. If the top
    # N are all one direction and a qualifying opposite-direction pick exists
    # further down, swap it in for the weakest of the top (best picks kept).
    if n >= 2 and len(top) >= 2 and len(ordered) > len(top):
        dirs = {_lean_dir(p) for p in top}
        if len(dirs) == 1:
            only = dirs.pop()
            opp = next((p for p in ordered[len(top):] if _lean_dir(p) != only), None)
            if opp:
                log.info("POD: injecting %s pick for direction balance (top were all %s)",
                         _lean_dir(opp), only)
                top[-1] = opp
    return top


def is_open_play(pk: dict, keys: set = None, matches: set = None) -> bool:
    """Is this board play already posted or open (FREEZE_LOG 25)?

    `keys` holds (player, prop, opponent) — or (player, prop, None) for a pick
    logged without an opponent, which then blocks that prop outright — and,
    for older callers, plain (player, prop) pairs. `matches` holds _match_key
    identities: any play on a match that already carries one is out, so one
    play per match holds across the day's lists."""
    keys, matches = keys or set(), matches or set()
    p, o = _norm(pk.get("player") or ""), _norm(pk.get("opponent") or "")
    pt = pk.get("prop_type")
    if (p, pt, o or None) in keys or (p, pt, None) in keys or (p, pt) in keys:
        return True
    return bool(o) and _match_key(pk) in matches


def _match_key(pk: dict) -> frozenset:
    """Unordered {player, opponent} identity of a prop's match. Two props share
    a match iff their keys are equal — this catches the reversed case where one
    prop is on player A vs B and the other is on player B vs A."""
    return frozenset({_norm(pk.get("player", "")), _norm(pk.get("opponent", ""))})


# Confidence window (points) inside which the 3x prefers prop-type diversity
# over a marginally higher-scoring same-prop leg (STEP 2).
SLIP_DIVERSITY_WINDOW = 5

# PER-PROP 3x FLOORS (operator, 2026-09-24). A prop listed here uses its own
# confidence bar instead of the blanket SLIP_MIN_CONF; anything not listed keeps
# the old behaviour (Tier 1/2 at SLIP_MIN_CONF, Tier 3 barred outright).
#
# Double Faults was previously banned from slips entirely as Tier 3 (7/23 audit,
# highest variance). It is now allowed at a raised bar rather than blocked.
# Total Games was already eligible at the blanket 70 and is now held to 80.
#
# WHAT THE RECORD SAYS ABOUT THESE TWO, so the next person to touch this does not
# have to re-derive it (722 graded in-record picks, pulled 2026-09-24):
#
#   Double Faults   65-69  4-2  67%   70-74 16-11 59%   75-79 11-17 39%   80+  8-3  73%
#   Total Games     65-69 23-23 50%   70-74  1-4  20%   75-79 14-13 52%   80+ 24-22 52%
#
# A two-leg 3x needs ~57.7% PER LEG to break even at 3x (3 * p^2 = 1), which is
# the number these bars should be judged against — not 50%. On that test the
# 75-79 band is a dead zone for BOTH (39% and 52%), and it is a dead zone for
# every other prop too (BPW 55%, FS 43%, Aces 42%, PTGW 47%).
#
# DF was asked for at 75 and moved to 80 by the operator once the bands were on
# the table: 75+ is 19-20 (48.7%) because it swallows that 11-17 band, while 80+
# is the only DF slice clearing breakeven. n=11 there, so it is a small-sample
# bet and worth re-checking after ~20 more graded DF picks.
#
# Total Games stays at 80 as asked. Being straight about it: 52% is still under
# the 57.7% breakeven, and no TG band has ever cleared it, so this bar limits
# the damage rather than making TG a good leg. Player Total Games Won is a
# SEPARATE prop and deliberately not listed — it keeps the blanket 70.
# Total Games briefly sat here at 80 (2026-09-24) before the band data showed it
# does not clear breakeven at any bar; it moved to SLIP_PROP_EXCLUDED below.
SLIP_PROP_MIN_CONF = {
    "Double Faults": 80,
}

# NEVER a 3x leg, at any confidence (operator, 2026-09-24).
#
# A two-leg 3x needs ~57.7% PER LEG to break even at 3x (3 * p^2 = 1). These two
# do not reach it at ANY confidence, and unlike the rest they get WORSE when a
# quality filter is applied — so there is no bar that rescues them. They are not
# mis-ranked, they are bad, and the 3x is the one post where a weak leg takes a
# good leg down with it. Both still populate the board and can hold the star.
#
#   Aces         all 51-69 42.5% | conf>=70 48.4% | conf>=80 37.0% | +edge gate 46%
#   Total Games  all 62-62 50.0% | conf>=70 50.0% | conf>=80 52.2% | +edge gate 44%
#
# Aces is the single biggest drag in the whole record and is bad in every month
# at every confidence level. Total Games is intrinsically near-coin-flip — see
# PROP_CONFIDENCE_CEILING in backend/src/calculations/confidence.py, where the
# games_per_set fit found combined hold explains only R^2 0.09-0.16 of the
# variance. That is also why books price it -120/-120 both ways.
SLIP_PROP_EXCLUDED = {"Aces", "Total Games"}

# ── EDGE FLOOR FOR 3x LEGS, IN σ (operator, 2026-09-24) ──────────────────────
# "I don't want book-aligned plays." This is that rule — but applied ONLY to the
# 3x, and measured in σ rather than in percent of the line.
#
# WHY σ AND NOT PERCENT: main._edge_cap gates on |proj − line| / line, which is
# the wrong ruler. A 34% edge is ~1.5 double faults on a 4.5 line (inside the
# noise) and ~4.3 games on a 12.5 line (a real gap). edge_sigma divides by the
# player's own spread, so the two are comparable.
#
# WHY ONLY THE 3x, AND NOT THE BOARD. The record does not support a board-wide
# floor. Per bucket, over 642 graded in-record picks with a recoverable σ:
#
#   0.00-0.20  n= 24  14-10  58.3%     0.60-0.80  n=106  62-44  58.5%
#   0.20-0.30  n= 54  31-23  57.4%     0.80-1.00  n= 76  40-36  52.6%
#   0.30-0.40  n= 75  26-49  34.7%     1.00-1.50  n= 71  42-29  59.2%
#   0.40-0.50  n= 73  38-35  52.1%     1.50+      n= 89  55-34  61.8%
#   0.50-0.60  n= 74  36-38  48.6%
#
# It is NOT monotone. The MOST book-aligned picks (< 0.3σ) went 45-33, 57.7% —
# better than the 53.6% board average. A floor would cut a winning segment. The
# cumulative version of this table looks clean only because a floor straddles
# the 34.7% hole at 0.30-0.40, and carving out one band from nine retrospective
# buckets is curve-fitting. So BOARD_MIN_EDGE_SIGMA defaults OFF.
#
# The 3x is different: it needs ~57.7% PER LEG to break even at 3x, and the
# current slip-eligible pool sits at 55.8% (n=362) — under water. Applying this
# floor lifts it to 58.0% (n=264) at a 27% volume cost. That is a gate paying
# for itself, not a band carved to fit.
#
# HONEST CAVEAT, on the record: applied to the 2026-09-23 board it would have
# cut Majchrzak (0.235σ), the ONLY winner on a 1-5-1 night. A gate on edge
# cannot rescue a night when the projections are wrong — it concentrates the
# damage, because high edge means high conviction in a wrong number.
#
# SCOPE CORRECTED SAME DAY: this floor applies ONLY to the projection-lean
# props. It was briefly applied to everything, which was wrong — see
# MIXTURE_PROPS below. After the Aces/Total Games exclusions above, the only
# slip-eligible prop it still governs is Double Faults, which is the intended
# footprint: DF is the one remaining slip-eligible prop whose side comes from
# the projection rather than from a mixture probability.
SLIP_MIN_EDGE_SIGMA = float(os.getenv("SLIP_MIN_EDGE_SIGMA", "0.6") or 0.6)

# Board-wide edge floor. DEFAULT 0.0 = OFF, deliberately — see the bucket table
# above. Set the env var to enable it if the operator decides to override the
# record; nothing else needs to change.
BOARD_MIN_EDGE_SIGMA = float(os.getenv("BOARD_MIN_EDGE_SIGMA", "0") or 0)


# Props whose SIDE comes from a scenario-mixture P(over), NOT from
# sign(projection − line). Mirrors `_prob_base` in main.py (which is what skips
# _edge_cap for them) and the EVR skip list in confidence.py.
#
# THE EDGE FLOOR MUST NOT APPLY TO THESE, and the reason is measurable rather
# than theoretical. For these props confidence ALREADY IS the probability edge:
# across 76 BPW picks carrying a stored mixture probability, confidence tracks
# 100 x P(chosen side) with a mean offset of +6.0. Confidence 72 means P(side)
# ~ 0.66 — a 16-point edge over a coin-flip line.
#
# σ mismeasures exactly that. A Break Points Won projection of 2.0 against a 2.5
# line is 0.30σ — which reads as "basically the book's number" — while the
# probability mass sitting below 2.5 is large, because the stat is a low, skewed
# integer count and the line is a half-integer. The σ ruler assumes a symmetric
# spread around the mean; these distributions are bimodal by construction, which
# is the same reason they were pulled out of EVR grading in the first place.
#
# So the two families get two rulers, and the confidence floor is the right gate
# here: SLIP_MIN_CONF 70 already means P(side) ~ 0.64, which IS a beat-the-book
# bar. The σ floor governs the projection-lean props, where confidence is the
# blended min(evidence, f(relative edge)) number and cannot be trusted as edge.
MIXTURE_PROPS = {"Break Points Won", "Fantasy Score", "Player Total Games Won"}


def _edge_sigma_ok(pk: dict, floor: float) -> bool:
    """True if this pick clears an edge floor measured in σ.

    SKIPS the mixture props entirely — see MIXTURE_PROPS above; σ is the wrong
    instrument for them and their confidence floor is already an edge gate.

    FAILS OPEN otherwise. A pick with no recoverable σ (too few matches for a
    variance read) returns True: an unmeasurable edge is not a small one, and
    dropping those would silently bias the board toward players with long
    histories — the opposite of finding value the book has not priced.
    """
    if floor <= 0:
        return True
    if (pk.get("prop_type") or "") in MIXTURE_PROPS:
        return True
    es = pk.get("edge_sigma")
    if not isinstance(es, (int, float)) or es != es:
        return True
    return es >= floor


def _slip_floor(ptype: str) -> float:
    """The confidence a prop needs to be a 3x leg.

    Excluded props are unreachable at any confidence. Otherwise an explicit
    per-prop floor wins, Tier 1/2 use SLIP_MIN_CONF, and Tier 3 stays barred —
    an unlisted high-variance prop is still not something to staple to another
    leg just because it scored well once.
    """
    if ptype in SLIP_PROP_EXCLUDED:
        return float("inf")
    if ptype in SLIP_PROP_MIN_CONF:
        return SLIP_PROP_MIN_CONF[ptype]
    if _prop_tier(ptype) >= 3:
        return float("inf")                  # unreachable -> not slip-eligible
    return SLIP_MIN_CONF


def _select_slip(ordered: list, potd: list) -> list:
    """Build the 3x — two independent legs packaged as one slip (STEP 1-3).

    STEP 1: exclude anything already in the POTD, keyed by (player, prop_type),
            so the two posts never overlap.
    STEP 2: take the two highest-scoring remaining candidates by the same
            combined score used for the POTD, with correlation avoidance (the
            two legs must come from two DIFFERENT matches) and a prop-diversity
            preference (within SLIP_DIVERSITY_WINDOW confidence points, prefer
            two different prop types).
    STEP 3: only return a slip if TWO candidates clear their own 3x leg bar —
            SLIP_PROP_MIN_CONF for the props with a specific one (Double Faults
            80), otherwise SLIP_MIN_CONF = 70, one notch above the board floor so
            slips are never built from floor picks. SLIP_PROP_EXCLUDED props (Aces,
            Total Games) and any unlisted Tier 3 prop are barred at any confidence.
            Fewer than two qualifying legs → NO slip, never a weaker filler.
    """
    if not ordered:
        return []
    potd_keys = {(_norm(p["player"]), p["prop_type"]) for p in (potd or [])}
    # Correlation avoidance also covers the POTD: a 3x leg from the SAME match as
    # a Pick of the Day (e.g. the other server's aces) is correlated with it and
    # undercuts the "distinct value from each post" goal, so exclude those whole
    # matches — not just the exact (player, prop_type) already picked.
    potd_matches = {_match_key(p) for p in (potd or [])}
    # ``ordered`` already contains board-qualifying picks (>= 65). 3x legs must
    # additionally clear their own bar — see _slip_floor: SLIP_MIN_CONF (70) for
    # most Tier 1/2 props, a per-prop floor for the ones in SLIP_PROP_MIN_CONF,
    # and unreachable for any other Tier 3 prop.
    pool = [c for c in ordered
            if (_norm(c["player"]), c["prop_type"]) not in potd_keys
            and _match_key(c) not in potd_matches
            and (c.get("confidence") or 0) >= _slip_floor(c.get("prop_type"))
            and _edge_sigma_ok(c, SLIP_MIN_EDGE_SIGMA)]
    if len(pool) < 2:
        _conf_ok = [c for c in ordered
                    if (_norm(c["player"]), c["prop_type"]) not in potd_keys
                    and _match_key(c) not in potd_matches
                    and (c.get("confidence") or 0) >= _slip_floor(c.get("prop_type"))]
        log.info("3x: fewer than 2 legs qualify after POTD exclusion "
                 "(%d clear confidence, %d also clear the %.2fσ edge floor; "
                 "base conf %d, per-prop %s, excluded %s) — no slip today",
                 len(_conf_ok), len(pool), SLIP_MIN_EDGE_SIGMA, SLIP_MIN_CONF,
                 SLIP_PROP_MIN_CONF, sorted(SLIP_PROP_EXCLUDED))
        return []

    leg1 = pool[0]
    m1 = _match_key(leg1)
    # Correlation avoidance — leg2 must be from a different match than leg1.
    rest = [c for c in pool[1:] if _match_key(c) != m1]
    if not rest:
        log.info("3x: only one independent match qualifies after exclusion — no slip today")
        return []
    leg2 = rest[0]

    # Prop diversity preference — if leg2 repeats leg1's prop type, swap in the
    # best different-prop candidate that scores within the confidence window.
    if leg2["prop_type"] == leg1["prop_type"]:
        alt = next(
            (c for c in rest
             if c["prop_type"] != leg1["prop_type"]
             and (leg2.get("confidence", 0) - c.get("confidence", 0)) <= SLIP_DIVERSITY_WINDOW),
            None)
        if alt:
            log.info("3x: swapping leg2 -> %s %s for prop diversity (was another %s)",
                     alt["player"], alt["prop_type"], leg1["prop_type"])
            leg2 = alt

    log.info("3x: slip legs = [%s %s @%s | %s %s @%s]",
             leg1["player"], leg1["prop_type"], leg1["line"],
             leg2["player"], leg2["prop_type"], leg2["line"])
    return [leg1, leg2]


async def generate_potd_and_slip(n: int = 3, exclude_keys: set = None) -> dict:
    """Single board evaluation → the Pick of the Day picks AND the 3x slip legs.
    Returns {"potd": [...] | None, "slip": [...]}. ``potd`` is None only when the
    board had no eligible props; ``slip`` is [] whenever fewer than two
    independent candidates remain after POTD exclusion. ``exclude_keys`` is an
    optional set of (norm_player, prop_type) tuples to drop before selection —
    used by the evening scan so it never re-posts the afternoon's plays. Never
    raises."""
    try:
        ordered, _thin = await _rank_board()
        if ordered is None:
            return {"potd": None, "slip": []}
        if exclude_keys:
            ordered = [c for c in ordered
                       if (_norm(c["player"]), c["prop_type"]) not in exclude_keys]
        if not ordered:
            return {"potd": [], "slip": []}
        potd = _select_potd(ordered, n)
        slip = _select_slip(ordered, potd)
        return {"potd": potd, "slip": slip}
    except Exception as exc:  # noqa: BLE001 — total isolation
        log.exception("POD generate_potd_and_slip failed: %s", exc)
        return {"potd": [], "slip": []}


# A Total Games (match total) play may only be the ⭐ Pick of the Day when one
# player is at least a 90% favorite AND the total is market-anchored (a real book
# line exists) — the set count is then near-locked and the total is a very clear,
# market-backed win condition. Below 90%, or with no book total, it can appear in
# the list but must not lead. Enforced in _star_eligible.
STAR_TOTAL_GAMES_MIN_WP = 90.0


# Props that may NEVER hold the ⭐ Pick-of-the-Day slot, however well they score.
# Player Total Games Won is hard-capped at 80 confidence (it's derived from several
# compounding models), so every strong one pins to exactly 80 and they tie; letting
# a ceiling-pinned play lead the card would make the ⭐ an edge-magnitude contest.
# It still ranks anywhere in the list — it just can't be the headline play.
_STAR_INELIGIBLE_PROPS = set()      # nothing is banned outright; see _star_eligible

# A PTGW UNDER may hold the ⭐ ONLY when the structure carries it, not the stats.
# The 7/15 18:50 post is the case this exists for: Gina Feistel UNDER 11.5 went out
# as ⭐ on "Hold 94%" that was 15/16 service games from TWO ITF matches, against an
# opponent who was only a 73% favourite. A games-won UNDER is a bet that the match
# is short and one-sided. What makes that true is the OPPONENT overwhelming the
# player — not a thin hold rate on the player's own side. So:
#   • the opponent must be overwhelmingly dominant (>= 85% win prob), and
#   • the player's hold/return rates must rest on a real sample of GAMES.
# Neither alone is enough. Below either, the play can still rank — it just can't
# be the headline.
STAR_PTGW_MIN_OPP_WP    = 85.0   # opponent win prob for a PTGW UNDER to lead
STAR_PTGW_MIN_RATE_GAMES = 40    # service games behind the player's hold rate

# ── BREAK POINTS WON: the one prop that may lead below the uniform bar ───────
# 70, not 80, and NOTHING else gets this. BP confidence stopped meaning what the
# other props' confidence means when A2 made it half scenario-mixture P(side):
# P(side) rarely clears 0.85 on a real prop, while a data-quality composite sits
# in the high 80s/90s whenever the data is good. Ranked against each other on one
# 80 bar, BP could not compete — its board volume fell 69% per slate day after A2
# while every other prop rose 45-230%, and no BP play has led the card since.
#
# This is a scale correction, not a lowered standard: a BP play at 70 carries the
# same strength of claim as another prop at 80, measured on a different ruler.
# BP also owns the tightest absolute projection error of any prop we run (1.56).
# 65, NOT 70, AND IT IS THE SAME 65 AS BOARD_MIN_CONF — operator's rule, stated
# more than once: Break Points Won always clears the ⭐ gate provided its
# confidence is 65 or better. Tying the two together is the point of it. If a BP
# play is trustworthy enough to be ON the board it is trustworthy enough to LEAD
# it, so there is no band where BP qualifies for the card but is quietly barred
# from the headline. 70 created exactly that band, and it cost the 2026-09-20
# board its Pick of the Day: Kasatkina BP at 69 was one point short, so a six-
# play card went out with no ⭐ at all.
# NOTE (FREEZE_LOG 28): production runs BOARD_MIN_CONF=60 with this at 65, now the
# code defaults too, so the 60-64 band above exists (open ruling, FREEZE_LOG 27 item 8).
STAR_BP_MIN_CONF = float(os.getenv("STAR_BP_MIN_CONF", "65") or "65")
# Break-point lines at or below this never hold the ⭐ (operator, 2026-10-22).
STAR_BP_MIN_LINE = 0.5


def _star_eligible(pk: dict) -> bool:
    """v2: a play may hold the ⭐ Pick-of-the-Day slot iff it clears the uniform
    80 threshold AND its prop is not permanently star-blocked.

    Two prop-level exclusions: Double Faults may NEVER be the Pick of the Day
    (permanent), and Fantasy Score may not until an out-of-sample calibration
    backtest certifies it (PROBATION, Fix C3) — both still populate the board and
    3x. Every other prop — Aces, Break Points Won, Total Games, Player Total Games
    Won — is star-eligible at >= 80, EXCEPT Total Games, which carries an extra gate
    (RESTORED 2026-07-29): it may lead only on a >=90% favourite AND an anchored
    total (see the TG block below). The PTGW-UNDER structural requirement stays
    retired; that story lives inside the projection/guard chain.

    (PTGW is theoretical here until PTGW_ENABLED flips: its confidence ceiling is
    80/76, so it can only ever star at exactly its ceiling — no special handling.)

    Demons are NEVER star-eligible: the boosted-payout structure is not part of the
    standard public POTD record, which stays standard-only."""
    if pk.get("odds_type") == "demon":
        return False
    if pk.get("prop_type") in POD_STAR_EXCLUDE_PROPS:
        return False
    if pk.get("prop_type") in POD_STAR_PROBATION_PROPS:   # Fix C3: FS not star-eligible until backtested
        return False
    # Total Games ⭐ gate (RESTORED 2026-07-29 after a conf-80 unanchored ITF TG led
    # the card). TG is the model's worst-fit prop (R^2 0.09-0.16, 80 conf ceiling),
    # so it may hold the ⭐ ONLY when the match is near-locked AND market-anchored:
    #   • one player a >= STAR_TOTAL_GAMES_MIN_WP (90%) favourite — the set count is
    #     near-certain, making the total a clear win condition, AND
    #   • tg_anchored — a real book total sits behind the projection (unanchored TG
    #     is pure model on a prop the model predicts poorly).
    # It still ranks on the board and in the 3x; it just can't be the headline.
    if pk.get("prop_type") == "Total Games":
        _fav_wp = max(pk.get("p1_win_prob") or 0, pk.get("p2_win_prob") or 0)
        if _fav_wp < STAR_TOTAL_GAMES_MIN_WP or not pk.get("tg_anchored"):
            return False
    # A BREAK-POINT LINE AT 0.5 NEVER LEADS (operator, 2026-10-22: "make sure
    # any breakpoint lines at 0.5 are excluded from being a pick of the day").
    # It still ranks on the board; it just can't be the headline.
    if str(pk.get("prop_type") or "").startswith("Break Points"):
        try:
            if float(pk.get("line")) <= STAR_BP_MIN_LINE:
                return False
        except (TypeError, ValueError):
            pass
    # Break Points Won clears at a LOWER bar than every other prop, and is the only
    # prop that does. Its confidence is half scenario-mixture P(side) since the A2
    # rebuild, and a probability rarely clears 0.85 on a real prop, while every
    # other prop's confidence is a data-quality composite that sits in the high
    # 80s/90s on good data. Held to a common 80 the two scales are not comparable,
    # and BP simply stopped reaching the top: board volume fell 69% per slate day
    # after A2 while every other prop rose 45-230%. A BP play at 70 is not a weaker
    # play than an Aces play at 80 — it is the same claim measured differently.
    if pk.get("prop_type") == "Break Points Won":
        return (pk.get("confidence") or 0) >= STAR_BP_MIN_CONF
    return (pk.get("confidence") or 0) >= POTD_THRESHOLD


def _promote_star(ordered: list):
    """(ordered, has_star). Puts a ⭐-eligible play at ordered[0] when one exists.

    Returns has_star=False when NOTHING on the board can hold the ⭐ — and the
    caller then posts a ranked board with NO Pick of the Day.

    This used to fall back to "keep the ineligible play as ⭐ rather than post no
    ⭐", which quietly defeated the eligibility rules the moment a board was
    single-prop. On 7/15 every qualifying play was PTGW, so nothing was eligible,
    the fallback fired, and Gina Feistel's thin-data UNDER led the card — exactly
    the play the rules were written to keep out of that slot. A ⭐ is a claim that
    one play is the best on the board; when no play can carry that claim, the
    honest output is no ⭐, not the least-bad one wearing the badge."""
    if not ordered:
        return ordered, False
    # BREAK POINTS WON GETS FIRST REFUSAL ON THE ⭐, ahead of higher-confidence
    # plays. Confidence is not a common currency across props — BP's is half
    # P(side) while the rest are data-quality composites — so "highest number
    # leads" was silently ranking BP last on a ruler it cannot win on. Ordering
    # only: no confidence is changed, and an ineligible BP play still cannot lead.
    _bp_idx = next((i for i, p in enumerate(ordered)
                    if p.get("prop_type") == "Break Points Won" and _star_eligible(p)), None)
    if _bp_idx is not None:
        if _bp_idx != 0:
            _bp = ordered.pop(_bp_idx)
            log.info("POD_BP_PRIORITY | %s Break Points Won (conf %s) promoted over "
                     "%s %s (conf %s) — BP leads the card whenever it is ⭐-eligible",
                     _bp.get("player"), _bp.get("confidence"),
                     ordered[0].get("player"), ordered[0].get("prop_type"),
                     ordered[0].get("confidence"))
            ordered = [_bp] + ordered
        return ordered, True
    if _star_eligible(ordered[0]):
        return ordered, True
    blocked = ordered[0]
    idx = next((i for i, p in enumerate(ordered) if _star_eligible(p)), None)
    if idx is None:
        # Headline guard (2026-07-23): even with NO ⭐, Double Faults — Tier 3 and
        # permanently star-blocked — must never visually LEAD the ranked board. If it
        # would, float the best non-DF play into the top slot. Ordering only: still
        # no ⭐, no confidence change. DF is the sole target (only prop this low in
        # trust). When a ⭐ exists this can't arise — the ⭐ (never DF) already leads.
        if ordered[0].get("prop_type") == "Double Faults":
            j = next((i for i, p in enumerate(ordered)
                      if p.get("prop_type") != "Double Faults"), None)
            if j is not None:
                head = ordered.pop(j)
                ordered = [head] + ordered
                log.info("POD_DF_HEADLINE | %s DF would lead the no-⭐ board — floated "
                         "%s %s (conf %s) to the top slot (ordering only, still no ⭐)",
                         blocked.get("player"), head.get("player"),
                         head.get("prop_type"), head.get("confidence"))
        log.info("POD_NO_STAR | top play (%s %s) can't hold the ⭐ and NO play on "
                 "the board is ⭐-eligible — posting the ranked board with no Pick "
                 "of the Day rather than promoting an ineligible play",
                 blocked.get("player"), blocked.get("prop_type"))
        return ordered, False
    star = ordered.pop(idx)
    log.info("POD: %s %s is not ⭐-eligible — demoted; promoting %s %s (conf %s) "
             "to Pick of the Day",
             blocked.get("player"), blocked.get("prop_type"),
             star.get("player"), star.get("prop_type"), star.get("confidence"))
    return [star] + ordered, True


# One-off: on this ET date, keep these players OUT of the ⭐ Pick-of-the-Day slot
# (they stay in the ranked list). Auto-reverts the next day.
# "" = disarmed. Was a one-off date now long past; the guard below compares
# for equality with today, so a stale date and "" behave identically. Made
# explicit so it does not read as an active exclusion.
STAR_EXCLUDE_DATE    = os.getenv("STAR_EXCLUDE_DATE", "")
STAR_EXCLUDE_PLAYERS = {"ann li"}     # normalised (see _norm)


def _apply_star_exclusions(ordered: list) -> list:
    """One-off, date-gated: if today (ET) is STAR_EXCLUDE_DATE and the ⭐ is an
    excluded player, promote the next star-eligible non-excluded play to #1. The
    excluded player stays in the list, just not as Pick of the Day."""
    if not ordered or datetime.now(_ET).strftime("%Y-%m-%d") != STAR_EXCLUDE_DATE:
        return ordered
    if _norm(ordered[0].get("player", "")) not in STAR_EXCLUDE_PLAYERS:
        return ordered
    idx = next((i for i, p in enumerate(ordered)
                if _star_eligible(p) and _norm(p.get("player", "")) not in STAR_EXCLUDE_PLAYERS), None)
    if idx is None or idx == 0:
        return ordered
    excluded_name = ordered[0].get("player")
    star = ordered.pop(idx)
    log.info("POD: one-off %s exclusion — %s held out of ⭐ today (stays in list); "
             "promoting %s %s to Pick of the Day",
             STAR_EXCLUDE_DATE, excluded_name, star.get("player"), star.get("prop_type"))
    return [star] + ordered


async def generate_ranked_and_slip(exclude: set = None, exclude_matches: set = None,
                                   drop_props: set = None) -> dict:
    """Single board evaluation → the FULL ranked list of qualifying plays plus the
    3x slip. Returns {"ranked": [...] | None, "slip": [...]}:
      * ``ranked``  — every qualifying play, best-first by the combined score
                      (confidence × edge magnitude), one entry per player.
                      ``ranked[0]`` is the ⭐ Pick of the Day. None only when the
                      board had no eligible props; [] when nothing qualified.
      * ``slip``    — the 3x legs, drawn from the ranked plays but excluding ONLY
                      the ⭐ Pick of the Day (and its match) — correlation
                      avoidance + the two-legs-or-nothing quality bar as before.
    Never raises."""
    try:
        # Plays already posted or open leave BEFORE the dedupe and caps — see
        # the ALREADY-POSTED block in _rank_board (FREEZE_LOG 25) — and so do
        # the props the caller's post does not carry (drop_props).
        ordered, thin_slate = await _rank_board(exclude=exclude, exclude_matches=exclude_matches,
                                                drop_props=drop_props)
        if ordered is None:
            return {"ranked": None, "slip": [], "thin_slate": False, "has_star": False}
        if not ordered:
            return {"ranked": [], "slip": [], "thin_slate": thin_slate, "has_star": False}
        # ⭐ gate. has_star=False -> the board is posted with NO Pick of the Day.
        ordered, has_star = _promote_star(ordered)
        # One-off (today only): hold specific players out of the ⭐ slot.
        ordered = _apply_star_exclusions(ordered)
        # 3x excludes only the ⭐ POTD (ordered[0]) and its match — drawn from the
        # FULL evaluated pool (not just the posted top-6). With NO ⭐ there is
        # nothing to exclude, so the slip may draw from the whole board.
        slip = _select_slip(ordered, ordered[:1] if has_star else [])
        # Post only the top-N plays (⭐ + the next best), even though the whole
        # board was evaluated.
        #
        # ``pool`` is the FULL evaluated board. The caller drops plays that are
        # still awaiting a result, and that filter can take out one of the two
        # slip legs — on 9/3 it did, and the survivor posted alone as a one-leg
        # "3x". A slip is a PAIR by definition, so the caller has to be able to
        # re-cut it, and _select_slip draws from the whole board rather than the
        # top-N. Handing back only ``ranked`` left it nothing to re-cut from.
        return {"ranked": ordered[:MAX_RANKED_PLAYS], "slip": slip,
                "pool": ordered, "thin_slate": thin_slate, "has_star": has_star}
    except Exception as exc:  # noqa: BLE001 — total isolation
        log.exception("POD generate_ranked_and_slip failed: %s", exc)
        return {"ranked": [], "slip": [], "thin_slate": False, "has_star": False}


async def evaluate_fixed_props(specs: list) -> list:
    """Re-score a FIXED, already-known set of plays with the CURRENT model —
    bypassing the board fetch and the match-window gate. Used to re-post an
    earlier slate with refreshed confidence. Each spec needs: player, opponent,
    prop_type, line, surface, tournament. Returns pick dicts (same shape as
    ``_evaluate``) for those that evaluate, in the SAME order. Never raises."""
    sem = asyncio.Semaphore(MAX_CONCURRENT)

    async def _ev(spec):
        async with sem:
            try:
                p = await _resolve(spec.get("player", ""))
                if not p:
                    log.info("REPOST skip (no player match): %r", spec.get("player"))
                    return None
                p_id, tour, p_name = p
                o = await _resolve(spec.get("opponent", ""), tours=(tour,))
                if not o:
                    log.info("REPOST skip (no opponent match): %r", spec.get("opponent"))
                    return None
                o_id, _, o_name = o
                surface = spec.get("surface") or _season_surface()
                court = spec.get("tournament") or ""
                payload = {
                    "player_id": p_id, "opponent_id": o_id,
                    "player_name": p_name, "opponent_name": o_name,
                    "tour": tour, "surface": surface, "court": court,
                    "qualifying": bool(court) and "qualif" in court.lower(),
                    "prop_type": spec.get("prop_type"), "prop_line": spec.get("line"),
                }
                data = None
                for attempt in range(CALC_RETRIES):
                    try:
                        data = await asyncio.to_thread(_post, "/api/prop/calculate", payload, CALC_TIMEOUT)
                        break
                    except (requests.exceptions.Timeout,
                            requests.exceptions.ConnectionError,
                            requests.exceptions.HTTPError) as exc:
                        status = getattr(getattr(exc, "response", None), "status_code", None)
                        if status is not None and status < 500:
                            raise
                        if attempt == CALC_RETRIES - 1:
                            raise
                        await asyncio.sleep(2.0 * (attempt + 1))
                proj = data.get("model_projection")
                if proj is None:
                    return None
                conf = data.get("confidence") or 0
                line = spec.get("line")
                edge = proj - line
                return {
                    "player": p_name, "opponent": o_name, "player_id": p_id, "tour": tour,
                    "pp_player": spec.get("player"), "prop_type": spec.get("prop_type"),
                    "line": line, "original_line": line, "surface": surface,
                    "tournament": court or None, "start_timestamp": None,
                    "projection": proj, "edge": edge, "edge_mag": abs(edge),
                    "confidence": conf, "lean": data.get("lean"),
                    "p1_win_prob": data.get("p1_win_prob"), "p2_win_prob": data.get("p2_win_prob"),
                    "explanation": data.get("plain_english_explanation"),
                    "score": conf + abs(edge), "data": data,
                }
            except Exception as exc:  # noqa: BLE001
                log.warning("REPOST eval failed for %r: %s", spec.get("player"), exc)
                return None

    results = await asyncio.gather(*[_ev(s) for s in specs])
    return [r for r in results if r]


async def generate_picks(n: int = 3):
    """Return up to ``n`` Pick-of-the-Day picks ranked best-first (list, possibly
    empty; None when the board has no eligible props). Never raises.
    Backwards-compatible wrapper around the shared evaluation pass."""
    try:
        ordered, _thin = await _rank_board()
        if ordered is None:
            return None
        return _select_potd(ordered, n)
    except Exception as exc:  # noqa: BLE001 — total isolation
        log.exception("POD generate_picks failed: %s", exc)
        return []


async def generate_pick():
    """Return the single best pick dict (or None). Never raises.
    Backwards-compatible wrapper around generate_picks()."""
    picks = await generate_picks(1)
    return picks[0] if picks else None
