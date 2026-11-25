import os
import logging
import math

from src.constants import (
    COURT_CPR, CPR_NEUTRAL, ATP_TOUR_AVERAGES, WTA_TOUR_AVERAGES,
    SERVE_QUALITY_TIERS,
)

logger = logging.getLogger(__name__)


# ── Component trace (permanent admin-only instrumentation) ───────────────────
# Every projection component appends one entry here when a trace list is passed,
# so "is the projection working properly" is a single API call instead of log
# archaeology. Passing trace=None (the default, and what every production caller
# does) makes every _trace call a no-op, so this costs nothing on the hot path.
#
# Contract per entry:
#   step      ordinal position in the chain
#   name      the component's identity (C1, cpr_factor, ...)
#   inputs    the values that FED this component
#   value     the component's OWN value (the multiplier/addend it contributes)
#   running   the chain's running result AFTER this component applies
#   note      how it was sourced / whether a clamp or floor bit
def _trace(trace, name, inputs, value, running, note=""):
    if trace is None:
        return running
    trace.append({
        "step":    len(trace) + 1,
        "name":    name,
        "inputs":  inputs,
        "value":   round(value, 4) if isinstance(value, (int, float)) else value,
        "running": round(running, 4) if isinstance(running, (int, float)) else running,
        "note":    note,
    })
    return running


# ── H2H sample gate ──────────────────────────────────────────────────────────
# Every H2H blend below was ungated: any non-null average entered at FULL weight,
# so ONE historical meeting moved the projection as hard as five. Observed
# (Collignon vs Vacherot, Gstaad): an h2h_ace_avg of 1.0 — a single sparse
# meeting — dragged a 7.0 ace projection to 5.8, a 17% cut, at 20% weight.
#
# The tennis reality: one prior meeting says almost nothing about ace counts.
# Ace output is driven by current serve form and conditions, not by what happened
# once against this opponent. So H2H must EARN its weight with meetings:
#     < 3 meetings  -> contributes NOTHING
#       3 meetings  -> half its full weight
#       4 meetings  -> three-quarters
#     >= 5 meetings -> full weight
# Scaling by fraction (not fixed percentages) keeps each prop's own full weight
# intact: aces 20% -> 10/15/20, DF 30% -> 15/22.5/30, Total Games 35% ->
# 17.5/26.25/35.
H2H_MIN_MEETINGS = 3
_H2H_WEIGHT_SCALE = {3: 0.50, 4: 0.75}     # >=5 -> 1.0


def _h2h_weight(full_weight: float, n) -> float:
    """H2H blend weight scaled by meeting count; 0.0 below the minimum."""
    if not isinstance(n, (int, float)) or n < H2H_MIN_MEETINGS:
        return 0.0
    return full_weight * _H2H_WEIGHT_SCALE.get(int(n), 1.0)


# ── THE HEAD-TO-HEAD BY DIRECTION, NOT BY EXISTENCE (FREEZE_LOG 42) ──────────
# Operator, 2026-10-21, on Leylah Fernandez U4.5 Break Points Won at 80 against
# Ekaterina Alexandrova ("their h2h she has only gone under that line once"):
# the confidence composite gave +15 because head-to-head data EXISTED, whichever
# way it pointed. Here it scores what the meetings say about tonight's line:
# the share of decided meetings on the lean's side, +15 when all agree, -15
# when all contradict, scaled by meeting count like the H2H blends (half at
# three, three quarters at four). A meeting exactly on a whole-number line
# counts for neither side. Fewer than H2H_MIN_MEETINGS with statistics: None.
H2H_DIR_MAX = 15


def h2h_directional(counts, line, lean) -> dict:
    """{score, label, n, side, decided} or None — see the block above."""
    vals = [float(c) for c in (counts or []) if isinstance(c, (int, float))]
    n = len(vals)
    if n < H2H_MIN_MEETINGS or not isinstance(line, (int, float)) or lean not in ("OVER", "UNDER"):
        return None
    over = sum(1 for v in vals if v > line)
    under = sum(1 for v in vals if v < line)
    decided = over + under
    # The meetings that landed on a side are the sample: a push says nothing.
    if decided < H2H_MIN_MEETINGS:
        return None
    side = over if lean == "OVER" else under
    score = int(round(H2H_DIR_MAX * (2.0 * side / decided - 1.0)
                      * _H2H_WEIGHT_SCALE.get(decided, 1.0)))
    return {"score": score, "n": n, "side": side, "decided": decided,
            "label": (f"H2H: {side} of {decided} meetings on the {lean} side of {line:g}"
                      + (f" ({n} with statistics)" if n != decided else ""))}


# ── games_per_set: per-tour empirical fit ────────────────────────────────────
# Fitted 2026-07-15 on 1,233 completed matches (ATP 603 / WTA 630), deduped by
# event. Each match supplies BOTH variables from itself:
#     player hold   = service_games_won / service_games
#     opponent hold = 1 - return_games_won / return_games
#     combined_hold = mean of the two          -> x
#     games_per_set = total_match_games / sets_played  -> y
#
# WHY IT WAS REPLACED. The old curve was:
#     >75 : 9.5 + (ch-75)/15   |   >=65 : 8.5 + (ch-65)/10
#     else: max(7.5, 7.5 + (ch-50)/15)
# It was calibrated for ATP hold levels and applied to BOTH tours. ATP sits at a
# mean combined hold of 79.9%, where it was roughly right (+/-0.3). WTA sits at
# 64.5% — where it was wrong by -0.5 to -2.3 games/set across its ENTIRE
# operating range. Measured on the live board: Feistel/Samson projected a combined
# 18.9 against a book total of 20.5 priced -120/-120 both ways. The shortfall was
# ~0.7 games/set * 2.3 sets = the whole 1.6-game gap, and Player Total Games Won
# inherited it because PTGW splits this total between the players.
# The old low end also claimed a 50%-hold set averages 7.5 games, which is close to
# impossible: a set is FIRST TO 6, so 6-1 is already 7.
#
# FITTED SLOPES are much gentler than the old 1/15 = 0.0667: ATP 0.0506, WTA
# 0.0329. The old curve over-reacted to hold. The real data is remarkably flat —
# WTA averages 8.6-9.1 games/set across holds from 40 to 65 — because a set needs
# six games won regardless of who is holding.
#
# HONEST LIMITS OF THIS FIT (read before trusting it):
#   * R^2 = 0.157 (ATP) / 0.093 (WTA). Combined hold explains only ~10-15% of the
#     variance in games/set. It is a WEAK predictor, and this curve should be
#     understood as "the conditional mean", not a precise forecast.
#   * Residual sd = ~1.2 games/set => ~+/-2.8 games on a 2.3-set total. Total Games
#     is intrinsically near-coin-flip, which is exactly why books price it at
#     -120/-120 both ways. Any confidence claim on that prop must respect this.
#   * x here is the IN-MATCH combined hold; the model feeds a SEASON-AVERAGE hold,
#     which is less dispersed. Feeding a less-variable x into a curve fitted on a
#     more-variable one under-disperses the output slightly. Acceptable versus a
#     curve that is simply wrong, but it is a known approximation.
#   * Clamped to the observed support [8.3, 11.0] — the fit is not evidence about
#     holds outside the sampled range.
_GPS_FIT = {           # (intercept, slope) — games_per_set = a + b * combined_hold
    "ATP": (5.8218, 0.05061),
    "WTA": (7.2399, 0.03294),
}
_GPS_MIN, _GPS_MAX = 8.3, 11.0



# ── OPPONENT ADJUSTMENT (log5) ──────────────────────────────────────────────
# THE GAP THIS CLOSES: every rate in this module is a player's SEASON average,
# measured against the field. Nothing asked what happens against the specific
# opponent in front of them. That single omission produced three separate
# failures — an ace chain that prices a big server the same against any
# returner, a break-point projection that reads the opponent's break-points-faced
# against THEIR average opponent rather than against this returner, and a
# Fantasy Score games margin that put Pegula (WTA #3) at a 7-6 7-6 margin
# against the world #110 because it used her season hold rate of ~70% when she
# holds ~90% in that matchup.
#
# log5 (Bill James) is the standard answer and it has the property that matters:
# it is EXACTLY NEUTRAL against a league-average opponent. Work in odds space,
# multiply the player's odds by the opponent's complementary odds, divide out the
# league baseline so it is not counted twice:
#
#     odds_player   = h / (1 - h)          h = player's hold rate
#     odds_opponent = (1 - r) / r          r = opponent's return-games-won rate
#     odds_league   = H / (1 - H)          H = tour average hold
#     adjusted      = odds_player x odds_opponent / odds_league
#
# When r equals the league return rate (1 - H), odds_opponent collapses to
# odds_league and the player's own rate is returned untouched. That is why this
# cannot silently shift the whole board: it only moves a rate to the extent the
# opponent differs from average, which is precisely the information that was
# missing.
def opponent_adjusted_hold(player_hold_pct, opp_return_pct, tour="ATP"):
    """Player's expected hold rate (%) against THIS opponent, via log5.

    Returns the player's own rate unchanged when either input is missing or
    degenerate — an opponent adjustment must never be the reason a projection
    fails, and an unadjusted rate is the honest fallback.
    """
    from ..constants import ATP_TOUR_AVERAGES, WTA_TOUR_AVERAGES
    avg = WTA_TOUR_AVERAGES if (tour or "").upper() == "WTA" else ATP_TOUR_AVERAGES
    H = _safe(avg.get("service_games_won"), 64.0) / 100.0
    if not isinstance(player_hold_pct, (int, float)) or not isinstance(opp_return_pct, (int, float)):
        return player_hold_pct
    h = float(player_hold_pct) / 100.0
    r = float(opp_return_pct) / 100.0
    # Degenerate inputs would divide by zero or blow the odds up; a rate of 0 or
    # 1 is a data artefact, never a real season hold rate.
    if not (0.02 < h < 0.98 and 0.02 < r < 0.98 and 0.02 < H < 0.98):
        return player_hold_pct
    odds = (h / (1.0 - h)) * ((1.0 - r) / r) / (H / (1.0 - H))
    adj = odds / (1.0 + odds)
    # Clamp to what tennis actually produces. Even a total mismatch does not put
    # a hold rate outside this band over a match, and an unclamped log5 can run
    # away when both inputs sit at their own extremes.
    return max(25.0, min(95.0, adj * 100.0))


def _games_per_set(combined_hold: float, tour: str = "ATP") -> float:
    """Expected games per set from the combined hold rate, per tour. See the fit
    note above — especially the R^2: this is a conditional mean over a noisy
    relationship, not a precise prediction."""
    a, b = _GPS_FIT.get(tour, _GPS_FIT["ATP"])
    return max(_GPS_MIN, min(_GPS_MAX, a + b * _safe(combined_hold, 65.0)))


# Tour-average aces faced per match — used to normalise opponent ace-against rate
_TOUR_AVG_ACE_AGAINST = {"ATP": 5.5, "WTA": 3.0}

# Shrink applied to the finished ace projection, toward the tour's population
# ace level. This is the slope from regressing REALIZED ace counts on our own
# projection across 91 graded picks (actual ~ -1.14 + 0.839·proj, R2 0.345);
# a slope below 1 says the chain over-extrapolates and the outcomes do not
# follow it that far. Holds either side of the A2 rebuild (0.78 / 0.90), so it
# is a property of the chain, not of one window.
#
# Set to 1.0 to disable. Refit this on projections for props we did NOT pick
# before trusting it further — the sample behind it is picks we chose, and we
# choose where the projection is high.
ACE_CALIB_SHRINK = 0.839
# Joint cap on the PRODUCT of the ace matchup multipliers (opponent ace-against ×
# court pace × service volume × handedness × surface × H2H), measured against the
# player's own base rate. Individually each is bounded; nothing bounded the stack,
# and compounding is where the big over-projections came from. ±30% is deliberately
# loose — it binds only the true extremes (observed max 1.375) and leaves the
# typical board (mean 1.088) untouched.
_ACE_STACK_MIN, _ACE_STACK_MAX = 0.70, 1.30

# ── Tour-average stats by surface ─────────────────────────────────────────────
# Used as fallback when opponent has < 3 SS matches on this surface.
# bp_faced_per_match RESCALED 2026-10-18 (FREEZE_LOG 28). It ran ~50% above the
# model's own all-surface constant (ATP_TOUR_AVERAGES bp_generated_per_match 5.5,
# WTA 7.2 — the same events seen from the server's side) and above what the
# realised 2.02 breaks/match at ~40% conversion implies. It sets Break Points' C1
# floor and the target thin samples are pulled toward, so a big server facing 3.2
# a match was floored to 4.1 and a 4-match opponent was dragged toward 8.2. Each
# tour's surface RATIOS are kept; the level is set so a 60/30/10 hard/clay/grass
# mix averages the all-surface constant. (Was ATP 9.8/8.2/7.1, WTA 10.4/9.1/7.8.)
TOUR_AVG_BY_SURFACE = {
    "ATP": {
        "Clay": {
            "bp_faced_per_match": 6.3,
            "bp_saved_pct":       62.0,
            "first_serve_pct":    62.0,
            "first_serve_won":    69.0,
            "second_serve_won":   50.0,
            "aces_per_match":     3.2,
            "df_per_match":       2.1,
        },
        "Hard": {
            "bp_faced_per_match": 5.3,
            "bp_saved_pct":       64.0,
            "first_serve_pct":    63.0,
            "first_serve_won":    72.0,
            "second_serve_won":   52.0,
            "aces_per_match":     4.8,
            "df_per_match":       1.8,
        },
        "Grass": {
            "bp_faced_per_match": 4.6,
            "bp_saved_pct":       68.0,
            "first_serve_pct":    65.0,
            "first_serve_won":    76.0,
            "second_serve_won":   54.0,
            "aces_per_match":     6.2,
            "df_per_match":       1.6,
        },
    },
    "WTA": {
        "Clay": {
            "bp_faced_per_match": 8.0,
            "bp_saved_pct":       58.0,
            "first_serve_pct":    60.0,
            "first_serve_won":    65.0,
            "second_serve_won":   47.0,
            "aces_per_match":     1.2,
            "df_per_match":       2.8,
        },
        "Hard": {
            "bp_faced_per_match": 7.0,
            "bp_saved_pct":       60.0,
            "first_serve_pct":    61.0,
            "first_serve_won":    67.0,
            "second_serve_won":   48.0,
            "aces_per_match":     1.8,
            "df_per_match":       2.5,
        },
        "Grass": {
            "bp_faced_per_match": 6.0,
            "bp_saved_pct":       63.0,
            "first_serve_pct":    63.0,
            "first_serve_won":    70.0,
            "second_serve_won":   50.0,
            "aces_per_match":     2.1,
            "df_per_match":       2.2,
        },
    },
}

def _tour_avg(tour: str, surface: str) -> dict:
    """Return tour-average stat dict for a given tour and surface."""
    t = TOUR_AVG_BY_SURFACE.get(tour, TOUR_AVG_BY_SURFACE["ATP"])
    return t.get(surface, t["Hard"])

# ── Sanity bounds ─────────────────────────────────────────────────────────────
# "ATP_GS" key is used when match_format == "best_of_5" (ATP Grand Slams).
# BO5 max is higher because men can win more BPs across 5 sets.
# WIDENED 2026-09-29 AGAINST THE GRADED RECORD. These bounds exist to catch a
# BROKEN CALCULATION — a divide-by-zero, a unit slip — not to veto an unusual
# but real match. They were doing the second thing, and a failure costs -25
# confidence, which is enough on its own to keep a prop off the board.
#
# Checked against every graded outcome we hold:
#
#   prop                 n     observed    old bounds   outside
#   Break Points Won    162    0.0 - 8.0   1.5 - 12.0   26 (16.0%)  all BELOW
#   Double Faults        98    0.0 - 16.0  0.3 -  8.0   23 (23.5%)  21 ABOVE
#   Aces                118    0.0 - 27.0  0.5 - 18.0    6 ( 5.1%)
#   Total Games         238    4.0 - 50.0 14.0 - 39.0    9 ( 3.8%)
#
# Break Points was the worst: a floor of 1.5 called a SIXTH of reality
# impossible. Zero breaks happens in 4.9% of matches and exactly one in 11.1%,
# and the model's own fitted "lose in 2" scenario mean is 0.64 — so the floor
# contradicted the distribution the same file fits. Any projection correctly
# predicting a low-break match was penalised for it. That is what left 23 Break
# Points lines on the card producing zero plays: the C2 fix lowered projections
# toward reality and pushed them under a floor reality does not respect.
#
# New bounds sit OUTSIDE the observed range with margin, so only genuine
# nonsense trips them.
PROJECTION_SANITY_BOUNDS = {
    "Break Points Won": {
        "ATP":    {"min": 0.2, "max": 14.0},
        "ATP_GS": {"min": 0.3, "max": 20.0},  # best-of-5 Grand Slam
        "WTA":    {"min": 0.2, "max": 16.0},
    },
    "Aces": {
        "ATP":    {"min": 0.1, "max": 32.0},
        "ATP_GS": {"min": 0.1, "max": 45.0},  # BO5 allows higher ace totals
        "WTA":    {"min": 0.1, "max": 16.0},
    },
    "Double Faults": {
        "ATP":    {"min": 0.1, "max": 20.0},
        "ATP_GS": {"min": 0.1, "max": 28.0},
        "WTA":    {"min": 0.1, "max": 22.0},
    },
    "Total Games": {
        "ATP":    {"min": 8.0,  "max": 52.0},
        "ATP_GS": {"min": 12.0, "max": 70.0},  # BO5 range
        "WTA":    {"min": 8.0,  "max": 52.0},
    },
}


def sanity_check_projection(prop_type: str, projection: float,
                             tour: str, player_name: str,
                             surface: str,
                             match_format: str = "best_of_3") -> bool:
    """
    Return True if projection is within realistic bounds, False if it fails.
    Logs a warning on failure. Caller should apply a tour-average fallback
    or flag the result when this returns False.

    Uses ATP_GS bounds when match_format == "best_of_5" (Grand Slam men's).
    """
    prop_bounds = PROJECTION_SANITY_BOUNDS.get(prop_type, {})
    # Select the right key: Grand Slam ATP → ATP_GS, otherwise tour as-is
    bound_key = "ATP_GS" if (tour == "ATP" and match_format == "best_of_5") else tour
    bounds = prop_bounds.get(bound_key) or prop_bounds.get(tour, {})
    if not bounds:
        return True

    # Surface-aware floor for Break Points Won on grass. Grass is the most
    # serve-dominant surface; against an elite server (e.g. a top-10 server at
    # fast Halle) a legitimate projection can land below the generic 1.5 floor
    # (realistic range ~0.8–1.8). Don't flag those as sanity failures — only the
    # hard/clay floor stays at 1.5, where sub-1.5 usually signals a data issue.
    if prop_type == "Break Points Won" and surface == "Grass" and match_format != "best_of_5":
        bounds = {**bounds, "min": 0.6}
    if projection < bounds["min"] or projection > bounds["max"]:
        logger.warning(
            "SANITY_FAIL | player=%s | prop=%s | surface=%s | tour=%s | "
            "format=%s | projection=%.2f outside [%.1f, %.1f]",
            player_name, prop_type, surface, tour, match_format,
            projection, bounds["min"], bounds["max"],
        )
        return False
    return True

# Tour-average first-serve points won % — used for TA opponent suppression
_TOUR_AVG_FIRST_WON = {"ATP": 72.0, "WTA": 65.0}

# Average service points per match by tour and format.
# ATP best-of-3: ~80 sp/player; best-of-5 (Grand Slam): ~115 sp/player.
# WTA is always best-of-3.
_AVG_SERVICE_PTS = {
    "ATP": {"best_of_3": 80, "best_of_5": 115},
    "WTA": {"best_of_3": 70, "best_of_5": 70},
}

# Handedness matchup ace factors (server_hand, returner_hand) -> factor
#
# R server vs L returner:
#   The classic "wide" deuce-court serve becomes a body serve for a lefty;
#   the "body" serve goes wide (readable for lefty). Ace angles are disrupted.
#   Reduce by ~8% on clay/hard (midpoint of spec's 6-10%), ~4% on grass (3-5%).
#
# L server vs R returner:
#   The left-hander's natural wide ad-court serve is harder for righties to read.
#   Increase by ~6.5% (midpoint of spec's 5-8%).
#
# Same handedness: no adjustment.
_HAND_ACE_FACTORS_CLAY_HARD = {
    ("R", "L"): 0.92,   # -8%
    ("L", "R"): 1.065,  # +6.5%
    ("R", "R"): 1.00,
    ("L", "L"): 1.00,
}
_HAND_ACE_FACTORS_GRASS = {
    ("R", "L"): 0.96,   # -4% (less angle-dependent on fast grass)
    ("L", "R"): 1.065,  # same boost
    ("R", "R"): 1.00,
    ("L", "L"): 1.00,
}


def _safe(val, default=0.0):
    return val if val is not None else default


def _confidence(p_matches: int, o_matches: int, has_h2h: bool) -> int:
    score = 35
    if p_matches >= 8:
        score += 25
    elif p_matches >= 4:
        score += 15
    elif p_matches >= 1:
        score += 5
    if o_matches >= 8:
        score += 20
    elif o_matches >= 4:
        score += 12
    elif o_matches >= 1:
        score += 5
    if has_h2h:
        score += 15
    return min(93, score)


# Ace / DF GAME-SPREAD (service-volume) factor. Aces and double faults are SERVE events,
# so they scale with the number of SERVICE GAMES the player plays — which is total games
# ÷ 2. expected_sets already captures the 2-vs-3-set axis; this captures games-PER-set,
# driven by breakability: a match with few breaks grinds to 7-6 (11-13 games/set → more
# serves → more aces), one with many breaks ends 6-2/6-3 (8-9 games/set → fewer).
#
# Breaks need a RETURNER who can actually break, not just a weak holder: a big server
# with a poor return game does NOT break a weak holder, so that match stays long. So the
# signal is the EFFECTIVE hold — each player's own hold adjusted by how well the OTHER
# player returns vs tour average — not the raw hold. Centred on the tour reference so an
# average match is unchanged, bounded ±15%. Missing hold data → factor 1.0 (no-op).
_ACE_SPREAD_K = 1.0          # games/set fractional sensitivity to effective-hold dominance
_ACE_SPREAD_MAX = 0.15       # bound on the volume factor (±15%)
SPREAD_OWN_HOLD_ONCE = (os.getenv("SPREAD_OWN_HOLD_ONCE", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")   # FREEZE_LOG 29 — see _game_spread_factor


def _game_spread_factor(player_stats, opponent_stats, tour):
    """Service-volume multiplier from match breakability, using EFFECTIVE holds. A
    server only shortens the match (fewer service games → fewer aces/DF) when the
    RETURNER can actually break: a big server with a poor return game does NOT break a
    weak holder, so the match stays long. effective hold = own hold − (opponent's
    return-games-won − tour-average return). Returns (factor, mean_effective_hold), or
    (1.0, None) when hold data is missing."""
    p_hold = player_stats.get("service_games_won_pct")
    o_hold = opponent_stats.get("service_games_won_pct")
    if not (isinstance(p_hold, (int, float)) and isinstance(o_hold, (int, float))):
        return 1.0, None
    hold_ref = _P3_HOLD_REF.get(tour, 0.75)
    ret_ref = (1.0 - hold_ref) * 100.0      # tour-average return-games-won %, percent scale
    # Missing return → tour average, which zeroes the adjustment (falls back to raw hold).
    p_ret = _safe(player_stats.get("return_games_won_pct"), ret_ref)
    o_ret = _safe(opponent_stats.get("return_games_won_pct"), ret_ref)
    # Effective hold vs THIS opponent: hold MORE against a weak returner, LESS against a
    # strong one. This is what stops a big server with a bad return game from "breaking"
    # a weak holder — the opponent's effective hold barely drops, so the match stays long.
    p_eff = p_hold - (o_ret - ret_ref)      # player's hold, adjusted by opponent's return
    o_eff = o_hold - (p_ret - ret_ref)      # opponent's hold, adjusted by player's return
    mean_eff = ((p_eff + o_eff) / 2.0) / 100.0
    # MEASURED AGAINST THE PLAYER'S OWN TYPICAL MATCH (FREEZE_LOG 29 — operator:
    # "fix slam and spread errors"). The per-match ace/DF rate this multiplies is
    # the player's OWN history, which already carries their own hold and return:
    # a big server's matches already ran long. Centring on the tour reference
    # counted that twice. The player's typical match is their hold against an
    # average returner and an average server's hold against THEIR return; the
    # difference to this match then holds only THIS opponent's deviations —
    #     ((o_hold - tour hold) - (o_ret - tour return)) / 2
    # — the player's own hold and return cancel exactly. SPREAD_OWN_HOLD_ONCE=0
    # restores the tour-reference centring.
    if SPREAD_OWN_HOLD_ONCE:
        mean_typ = ((p_hold + (hold_ref * 100.0 - (p_ret - ret_ref))) / 2.0) / 100.0
        delta = mean_eff - mean_typ
    else:
        delta = mean_eff - hold_ref
    factor = max(1.0 - _ACE_SPREAD_MAX, min(1.0 + _ACE_SPREAD_MAX,
                 1.0 + _ACE_SPREAD_K * delta))
    return factor, mean_eff


def project_aces(
    player_stats: dict,
    opponent_stats: dict,
    court: str,
    h2h_ace_avg: float = None,
    cpr_override: int = None,
    player_ta: dict = None,
    opponent_ta: dict = None,
    tour: str = "ATP",
    surface: str = "Hard",
    match_format: str = "best_of_3",
    trace: list = None,
    h2h_stat_n: int = 0,          # stat-rich H2H meetings behind h2h_ace_avg
    market_wp: float = None,      # de-vigged market win prob (0-1) for THIS player
    market_weight: float = 0.7,   # weight on market when blending with the model
    expected_sets_override: float = None,   # SHADOW ONLY (FREEZE_LOG 17): replaces the bucketed sets
    p1_win_prob_override: float = None,     # the match's ONE shared win probability (FREEZE_LOG 18)
) -> dict:
    """
    5-layer ace projection model with expected-sets scaling:
      L1 — base ace rate per set: TA surface stats (primary) or Sofascore (fallback)
            scaled by expected_sets (driven by matchup competitiveness)
      L2 — opponent suppression: TA first_won_pct (primary) blended with Sofascore
      L3 — handedness matchup adjustment (Tennis Abstract)
      L4 — opponent ace-against (TA ace_pct blended with Sofascore ace-against)
      L5 — surface/court CPR (court pace rating)
    """
    # ── Expected sets — driven by matchup competitiveness, not flat BO5 ──
    # match_format is the source of truth (respects the ATP GS Qualifying toggle).
    is_bo5 = (match_format == "best_of_5")
    _p_form = player_stats.get("form") or player_stats.get("recent_form")
    _o_form = opponent_stats.get("form") or opponent_stats.get("recent_form")
    p_prob, o_prob, win_prob_gap = _estimate_win_prob(
        player_stats, opponent_stats,
        p_rank=player_stats.get("rank") or player_stats.get("currentRank"),
        o_rank=opponent_stats.get("rank") or opponent_stats.get("currentRank"),
        p_form=_p_form, o_form=_o_form,
    )
    # ── MARKET-ANCHORED MATCH LENGTH (2026-07-30) ────────────────────────────
    # Aces scale ONE-FOR-ONE with expected_sets, so the length estimate is the
    # single largest lever on the number. This used to run on the model's own
    # win-prob gap while FS / PTGW / BP all anchored theirs to the de-vigged
    # market moneyline — so the same match could be "competitive, 2.45 sets" for
    # aces and "lopsided, 2.10 sets" for every other prop. Measured on a live
    # slate, 5 of 10 matches landed in a DIFFERENT sets bucket, worth up to ±17%
    # on the ace projection (Tjen/Kalinskaya: model saw a 13.6 gap, the market a
    # 40.4 gap). That is the "projected to go the distance, ended a blowout" case.
    #
    # Blends the SAME way the other props do: 0.7·market + 0.3·model. main.py
    # supplies the de-vigged market prob; None (no moneyline) -> model-only,
    # exactly as before, so an unanchored match is unchanged by this.
    _model_gap = win_prob_gap
    _gap_anchored = isinstance(market_wp, (int, float))
    _blended_wp = None
    if _gap_anchored:
        _model_wp = _safe(p_prob, 50.0) / 100.0
        _blended_wp = (market_weight * float(market_wp)
                       + (1.0 - market_weight) * decompress_win_prob(_model_wp))
        win_prob_gap = abs(2.0 * _blended_wp - 1.0) * 100.0
    # ── ONE SHARED MATCH WIN PROBABILITY (FREEZE_LOG 18, 2026-10-14) ─────────
    # The caller computes the match's win probability once (model blended with
    # the de-vigged moneyline) and hands the same number to every prop, so the
    # length this projection is sized on agrees with every other prop on the
    # match. When supplied it replaces the internal blend above entirely.
    if isinstance(p1_win_prob_override, (int, float)) and 0.0 < p1_win_prob_override < 1.0:
        _blended_wp = float(p1_win_prob_override)
        market_wp = _blended_wp           # the shared number IS the anchored value (trace reads it)
        _gap_anchored = True
        win_prob_gap = abs(2.0 * _blended_wp - 1.0) * 100.0
    expected_sets, comp_label = _expected_sets_from_gap(win_prob_gap, is_bo5)
    # ── ADDITIVE OVERRIDE, SHADOW ONLY (FREEZE_LOG 17, operator 2026-10-14) ──
    # No production caller passes this. The shadow signal layer hands in the
    # expected sets implied by FanDuel's set-betting prices so the operator can
    # see whether a smooth market value beats the stepped buckets above. Kept
    # inside the format's mathematical ceiling exactly as the buckets are.
    if isinstance(expected_sets_override, (int, float)) and expected_sets_override > 0:
        _lo, _hi = (3.0, 4.125) if is_bo5 else (2.0, 2.5)
        expected_sets = max(_lo, min(_hi, float(expected_sets_override)))
        comp_label = "override:%s" % comp_label
    # Sets-scaling denominator for aces. The per-match ace average is taken
    # over a player's whole season:
    #   BO3 matches  → ~2.35 sets/match (mostly best-of-3 events)
    #   BO5 matches  → the per-match data ALREADY embeds the player's Grand
    #                  Slam BO5 history, so scaling a 4.1-set match against
    #                  2.35 double-counts the long-match volume. Use a
    #                  BO5-appropriate denominator (~3.4) so a Grand Slam
    #                  projection lands at book-realistic levels (Mensik RG
    #                  BO5 ~12-13, matching the 12.5 line, not 21).
    avg_hist_sets = _ACE_BO5_SETS.get(tour, 2.8) if is_bo5 \
        else _ACE_AVG_HISTORICAL_SETS.get(tour, 2.35)
    per_set_scale = expected_sets / max(avg_hist_sets, 0.01)

    # Per-set service points (~ same across BO3/BO5 because match-format
    # averages are roughly proportional to sets played). Used by TA branch.
    _sp_map = _AVG_SERVICE_PTS.get(tour, {"best_of_3": 80, "best_of_5": 80})
    sp_per_set = _sp_map.get("best_of_3", 80) / avg_hist_sets
    avg_service_pts = sp_per_set * expected_sets

    ta_used = False
    ta_surface_matches = 0

    logger.info(
        "ACE_EXPSETS | player=%s | tour=%s | bo5=%s | "
        "p_wr=%.1f o_wr=%.1f | win_prob_gap=%.1fpp | exp_sets=%.2f (%s) | "
        "avg_hist_sets=%.2f | per_set_scale=%.3f | sp_per_set=%.1f | "
        "avg_service_pts=%.1f",
        player_stats.get("player_name", "?"), tour, is_bo5,
        _safe(player_stats.get("win_rate"), 50.0),
        _safe(opponent_stats.get("win_rate"), 50.0),
        win_prob_gap, expected_sets, comp_label,
        avg_hist_sets, per_set_scale, sp_per_set, avg_service_pts,
    )
    _trace(trace, "sets_scaling",
           {"win_prob_gap": round(win_prob_gap, 2), "competitiveness": comp_label,
            "expected_sets": expected_sets, "avg_historical_sets": avg_hist_sets,
            "is_bo5": is_bo5, "tour": tour,
            "gap_market_anchored": _gap_anchored,
            "model_only_gap": round(_model_gap, 2),
            "market_wp": (round(float(market_wp), 4) if isinstance(market_wp, (int, float)) else None),
            "blended_wp": (round(_blended_wp, 4) if isinstance(_blended_wp, (int, float)) else None)},
           per_set_scale, per_set_scale,
           "per_set_scale = expected_sets/avg_historical_sets; applied to the "
           "per-match ace average BEFORE the base blend, so it is already inside "
           "every running value below")

    # ── L1: Base ace rate — blend surface form with an overall anchor ─────────
    # Three signals feed the base, and NONE of them is the whole story:
    #   • recency-weighted last-N surface matches — how the player is serving on
    #     this surface NOW (half-life 120d), when match-level ace logs exist;
    #   • a surface ace rate — TA surface ace_pct (deep, smoothed) preferred,
    #     else the Sofascore surface average;
    #   • the player's OVERALL all-surface ace rate — a persistent anchor.
    # The last-N window and the surface sample are each ONE PART: a thin or
    # unrepresentative sample (e.g. five low-ace early-round matches, or no
    # recent grass at all) must not define an elite server's projection, and a
    # single big-ace match must not inflate a grinder's. The surface signal
    # leads in proportion to its sample size; the overall rate always anchors.
    sofascore_base_raw = _safe(player_stats.get("aces"))
    _rw_aces = player_stats.get("recency_weighted_aces")
    if isinstance(_rw_aces, (int, float)) and _rw_aces > 0:
        logger.info("ACE_RECENCY | equal=%.2f -> recency_weighted=%.2f",
                    sofascore_base_raw, _rw_aces)
        sofascore_base_raw = _rw_aces
    # Per-set scaling: divide per-match by historical avg sets, then multiply
    # by THIS match's expected sets.
    #
    # PREFER THE PLAYER'S OWN SETS. per_set_scale is expected_sets / 2.35, where
    # 2.35 is a TOUR-WIDE constant — but the numerator it scales is this player's
    # per-match ace mean, taken over this player's own matches. If their sample
    # ran longer than 2.35 sets (deep runs, three-setters, a returner who drags
    # matches out), the per-match mean is already inflated by the extra service
    # games and then gets scaled up a second time against a denominator that
    # never saw those sets. Measured on the live board, projections ran ~1.7 aces
    # above realized while the book sat within half an ace of it.
    #
    # aces_per_set is sum(aces)/sum(sets_played) over the same matches, so the
    # denominator is the player's real serving volume. Multiplying by this
    # match's expected_sets is then a clean length conversion with no tour
    # constant in the path at all. Falls back to the old form whenever the set
    # counts are missing, so a player with no parsed scorelines is unchanged.
    # Recency-weighted per-set first (same 120d half-life as the per-match form,
    # just length-corrected), then the plain sum/sum per-set rate, then the old
    # tour-constant path when no scoreline was parsed.
    # BO3 ONLY. At BO5 the per-set form multiplies a rate built almost entirely
    # from best-of-3 tennis by up to 4.125 expected sets, which runs ~17% above
    # the legacy path (Mensik US Open: 18.9 vs ~15.5). The legacy BO5 denominator
    # _ACE_BO5_SETS is not a tour constant like 2.35 — it was calibrated against
    # actual Grand Slam outcomes, and it already absorbs both the double-count it
    # was written for and whatever a player's per-set rate does over five sets
    # (fatigue, more conservative serving, grindier long matches). None of that
    # is measured yet.
    #
    # So a slam keeps the calibration that has real results behind it, and the
    # length fix applies to best-of-3, which is the overwhelming bulk of the
    # slate. Revisit with US Open data in hand rather than shipping an untested
    # +17% into a Grand Slam on a model already projecting high.
    _rw_per_set = player_stats.get("recency_weighted_aces_per_set")
    _aces_per_set = player_stats.get("aces_per_set")
    _aps_n = player_stats.get("aces_per_set_n") or 0
    _src = None
    if is_bo5:
        sofascore_base, _src = sofascore_base_raw * per_set_scale, "per_match_bo5_calibrated"
    elif isinstance(_rw_per_set, (int, float)) and _rw_per_set > 0:
        sofascore_base, _src = _rw_per_set * expected_sets, "recency_per_set"
    elif isinstance(_aces_per_set, (int, float)) and _aces_per_set > 0 and _aps_n >= 3:
        sofascore_base, _src = _aces_per_set * expected_sets, "per_set"
    else:
        sofascore_base, _src = sofascore_base_raw * per_set_scale, "per_match_legacy"
    logger.info(
        "ACE_BASE | src=%s -> %.2f | legacy per_match=%.2f x scale=%.3f = %.2f "
        "| sample_mean_sets=%s exp_sets=%.2f",
        _src, sofascore_base, sofascore_base_raw, per_set_scale,
        sofascore_base_raw * per_set_scale,
        player_stats.get("mean_sets_per_match"), expected_sets)

    ta_base = None
    ta_surf = None
    if player_ta:
        ta_surf = player_ta.get("surface_stats", {}).get(surface)
    if ta_surf and ta_surf.get("ace_pct") is not None:
        ace_pct = ta_surf["ace_pct"]
        # avg_service_pts now reflects expected sets for THIS match
        ta_base = (ace_pct / 100) * avg_service_pts
        ta_used = True
        ta_surface_matches = ta_surf.get("matches", 0) or 0

    # Primary SURFACE signal (TA preferred — deeper, smoothed — else Sofascore)
    # and its effective sample size.
    surface_base = ta_base if ta_used else sofascore_base
    surf_n = ta_surface_matches if ta_used \
        else int(_safe(player_stats.get("ace_surface_n"), 0))

    # Overall all-surface anchor, put on the SAME per-set scale as the surface
    # signal so the two are blendable.
    _overall_aces = _safe(player_stats.get("overall_aces"), 0.0)
    overall_base = _overall_aces * per_set_scale if _overall_aces > 0 else 0.0

    # Blend — the surface signal is one part, weighted by its sample size, with
    # the surface weight CAPPED so the overall rate always contributes (~>=35%).
    # Thin/empty surface sample → leans on the overall anchor; deep surface
    # history → leads, but is still shrunk toward the player's broader rate.
    if surface_base and surface_base > 0 and overall_base > 0:
        w_surf = min(0.65, surf_n / (surf_n + 8.0))
        base = w_surf * surface_base + (1.0 - w_surf) * overall_base
        logger.info(
            "ACE_BASE_BLEND | surface=%.2f (src=%s n=%d w=%.2f) overall=%.2f -> base=%.2f",
            surface_base, "TA" if ta_used else "SS", surf_n, w_surf, overall_base, base,
        )
        _trace(trace, "L1_base_blend",
               {"surface_base": round(surface_base, 3),
                "surface_src": "TA" if ta_used else "Sofascore",
                "surface_n": surf_n,
                "overall_anchor": round(overall_base, 3),
                "per_set_scale_already_applied": round(per_set_scale, 3)},
               w_surf, base,
               "w_surf = min(0.65, n/(n+8)) — THIS is the 65/35: surface capped at "
               "65%%, overall anchor always >=35%%%s"
               % (" [CAPPED at 0.65]" if surf_n / (surf_n + 8.0) > 0.65 else ""))
    elif surface_base and surface_base > 0:
        base = surface_base
    elif overall_base > 0:
        base = overall_base
        logger.info("ACE_BASE | no surface signal -> overall anchor %.2f", base)
    else:
        base = 0.0

    # Fallback cascade — never fail outright. A player with no ace data at all
    # falls back to the tour-average ace rate for this surface so a projection
    # is still produced (flagged via aces_fallback).
    aces_fallback = False
    if not base or base <= 0:
        base = _tour_avg(tour, surface).get("aces_per_match", 3.0)
        aces_fallback = True
        logger.info("ACE_FALLBACK | tour-avg ace rate %.2f used (no surface data)", base)

    cpr = cpr_override if cpr_override is not None else COURT_CPR.get(court, CPR_NEUTRAL)

    # ── Opponent return context (sets the BLEND WEIGHT, not a multiplier) ────
    # Return points won is NO LONGER a suppression multiplier. It only shifts
    # how much weight the blend gives the opponent's ace-against rate vs the
    # player's own baseline (see the blend below). This removes the old
    # compounding double-suppression that crushed big-server projections.
    opp_ta_surf = None
    if opponent_ta:
        opp_ta_surf = opponent_ta.get("surface_stats", {}).get(surface)
    opp_ret1 = _safe(opponent_stats.get("return_first_serve_pts_won"))

    # ── L3: Handedness matchup (Tennis Abstract) ──────────────────────────────
    hand_factor = 1.0
    # WHY the factor ended up where it did — the trace must report the reason,
    # not infer it from the value. hand_factor==1.0 is reachable three ways
    # (handedness unknown, TA splits absent so the table returned neutral, or a
    # real split that genuinely computed 1.0) and they are not the same fact.
    hand_reason = "handedness unknown for one/both players — no adjustment"
    player_hand = player_ta.get("handedness") if player_ta else None
    opp_hand    = opponent_ta.get("handedness") if opponent_ta else None

    if player_hand and opp_hand:
        factor_table = (
            _HAND_ACE_FACTORS_GRASS
            if surface == "Grass"
            else _HAND_ACE_FACTORS_CLAY_HARD
        )
        # Try TA handedness splits first (ace_pct vs lefties/righties)
        ta_splits   = (player_ta.get("handedness_splits") or {}) if player_ta else {}
        vs_key      = "vs_left" if opp_hand == "L" else "vs_right"
        vs_split    = ta_splits.get(vs_key) or {}
        vs_ace_pct  = vs_split.get("ace_pct")

        # Also check legacy vs_left/vs_right keys (old format)
        if vs_ace_pct is None:
            vs_data = (player_ta.get(vs_key) or {}) if player_ta else {}
            vs_spw  = vs_data.get("serve_pts_won")
            overall_spw = player_ta.get("first_serve_pts_won") if player_ta else None
            if vs_spw and overall_spw and overall_spw > 0:
                ratio = vs_spw / overall_spw
                hand_factor = max(0.85, min(1.20, ratio))
                hand_reason = ("TA legacy serve-pts split %s: %.3f ratio, clamped "
                               "[0.85,1.20]" % (vs_key, ratio))
            else:
                hand_factor = factor_table.get((player_hand, opp_hand), 1.0)
                hand_reason = ("no TA handedness split — %s-vs-%s table value "
                               "(%s surface)" % (player_hand, opp_hand,
                                                 "Grass" if surface == "Grass" else "Clay/Hard"))
        else:
            # Use TA handedness ace_pct vs tour-average ace_pct on this surface
            ta_surf_stats = (player_ta.get("surface_stats") or {}).get(surface) or {}
            overall_ace_pct = ta_surf_stats.get("ace_pct") or (player_ta.get("surface_stats") or {}).get("All", {}).get("ace_pct")
            if overall_ace_pct and overall_ace_pct > 0:
                ratio = vs_ace_pct / overall_ace_pct
                hand_factor = max(0.80, min(1.25, ratio))
                hand_reason = ("TA ace_pct %s (%.2f%%) vs own surface ace_pct "
                               "(%.2f%%): %.3f ratio, clamped [0.80,1.25]"
                               % (vs_key, vs_ace_pct, overall_ace_pct, ratio))
            else:
                hand_factor = factor_table.get((player_hand, opp_hand), 1.0)
                hand_reason = ("TA split present but no own-surface ace_pct to "
                               "compare — %s-vs-%s table value" % (player_hand, opp_hand))

    # ── Opponent ace-against rate (aces they concede per match on surface) ────
    # Direct measure: how many aces this opponent gives up as a returner.
    opp_ace_against = None
    # LENGTH-NORMALIZED. ace_against_per_match is a plain mean of opponent aces
    # per match, so it reads a player who plays long matches as a worse returner
    # than one who closes in straights — the extra aces came from extra return
    # games, not from returning worse. That flows straight into opp_factor below
    # and biases the ace projection UP against exactly the players who grind.
    #
    # Rescaling the per-set rate to a standard-length match keeps the comparison
    # against _TOUR_AVG_ACE_AGAINST (itself a per-match figure) apples-to-apples,
    # so the ratio and its [0.78, 1.22] clamp keep their calibration.
    ss_opp_ace_against = None
    _ag_per_set = opponent_stats.get("ace_against_per_set")
    _ag_n = opponent_stats.get("ace_against_per_set_n") or 0
    if isinstance(_ag_per_set, (int, float)) and _ag_per_set > 0 and _ag_n >= 3:
        # Rescale on the BO3 standard ALWAYS, never avg_hist_sets. This figure is
        # only ever used as a ratio against _TOUR_AVG_ACE_AGAINST, which is a
        # best-of-3 per-match number — normalizing with the BO5 denominator (2.80)
        # would inflate every Grand Slam ratio by 2.80/2.35 = 1.19 and boost ace
        # projections there for no reason at all. The ratio must be format-neutral;
        # match length is already handled by expected_sets in L1.
        _ag_std_sets = _ACE_AVG_HISTORICAL_SETS.get(tour, 2.35)
        ss_opp_ace_against = _ag_per_set * _ag_std_sets
        logger.info("ACE_AGAINST_PER_SET | per_set=%.3f x %.2f = %.2f "
                    "(raw per_match=%s, opp_mean_sets=%s, n=%d)",
                    _ag_per_set, _ag_std_sets, ss_opp_ace_against,
                    opponent_stats.get("ace_against_per_match"),
                    opponent_stats.get("mean_sets_per_match"), _ag_n)
    if ss_opp_ace_against is None:
        ss_opp_ace_against = opponent_stats.get("ace_against_per_match")
    if ss_opp_ace_against is None and opponent_ta:
        ss_opp_ace_against = opponent_ta.get("ace_against_per_match")
    # TA opponent ace_pct is the opponent's OWN serve ace rate, a proxy for how
    # dominant a server they are — NOT how many aces they face. We only use it
    # as a last-resort fallback scaled to the tour-average ace-against level.
    ta_opp_ace_against = None
    if opp_ta_surf and opp_ta_surf.get("ace_pct") is not None:
        ta_opp_ace_against = (opp_ta_surf["ace_pct"] / 100) * avg_service_pts

    if ss_opp_ace_against is not None and ss_opp_ace_against > 0:
        opp_ace_against = ss_opp_ace_against
    elif ta_opp_ace_against is not None and ta_opp_ace_against > 0:
        opp_ace_against = ta_opp_ace_against

    have_real_ace_against = opp_ace_against is not None and opp_ace_against > 0

    # ── CORE: opponent effect is a RELATIVE factor, not an absolute blend ─────
    # A previous version blended the player's ace base toward the opponent's
    # ace-against COUNT. That is mathematically biased: a 12-ace server blended
    # toward an opponent who concedes 6 always gets dragged down — even when
    # that opponent is a BELOW-average returner who should BOOST aces. The
    # opponent's ace-against only tells us whether they concede MORE or FEWER
    # aces than a league-average returner; we apply that as a multiplier on the
    # player's own baseline.
    #
    #   opp_factor = opp_ace_against / tour_avg_ace_against
    #     > 1.0  opponent concedes more aces than average  → boost
    #     < 1.0  opponent concedes fewer (good returner)   → suppress
    #
    # The factor's STRENGTH is governed by return quality (weak returners let
    # the matchup move the number more; elite returners are already captured by
    # their low ace-against). We damp the raw factor toward 1.0 so it nudges
    # rather than dominates, then clamp.
    tour_avg_ag = _TOUR_AVG_ACE_AGAINST.get(tour, 5.5)
    if have_real_ace_against:
        raw_opp_factor = opp_ace_against / tour_avg_ag
        # The opponent's return ability moves aces, but a player only serves
        # aces on their OWN serve — so the opponent effect has a modest
        # ceiling. Damp 70% toward neutral and clamp to ±22%: a 2x
        # ace-conceder yields ~1.22x, a stingy returner ~0.80x. (The cap stays —
        # it keeps the ACE PROJECTION honest; "no cap" applies to how aces WEIGH
        # into FS, not to the projection itself.)
        # SYMMETRY FIX (2026-07-30). The old form was 1.0 + (ratio-1)*0.30, which
        # is linear in the RATIO — and the ratio is floored at 0 but unbounded
        # above, so the damping was lopsided. Measured: an opponent 15% BETTER than
        # average at avoiding aces suppressed only -4.2%, while one 64% worse
        # boosted +19.3% (near the cap). That is a persistent upward bias, since
        # ace-suppressing opponents were effectively ignored.
        #
        # Raising the ratio to the damping power is symmetric in LOG space: a 2x
        # ace-conceder and a 0.5x one now produce exactly reciprocal factors
        # (2^0.3 = 1.231, 0.5^0.3 = 0.812, product = 1.000). Same 0.30 strength and
        # the same [0.78, 1.22] clamp — only the shape changes.
        _undamped = raw_opp_factor ** 0.30 if raw_opp_factor > 0 else 1.0
        opp_factor = max(0.78, min(1.22, _undamped))
        blended = base * opp_factor
        _trace(trace, "L4_opponent_ace_against",
               {"opp_ace_against_per_match": round(opp_ace_against, 3),
                "tour_avg_ace_against": tour_avg_ag,
                "raw_ratio": round(raw_opp_factor, 3),
                "base_in": round(base, 3)},
               opp_factor, blended,
               "RELATIVE MULTIPLIER, not a blend: 1.0+(ratio-1)*0.30 (70%% damped), "
               "clamped [0.78,1.22]%s. NOTE: this REPLACED an older 65/35 blend "
               "toward the opponent's ace COUNT, which was biased against big "
               "servers; w_player/w_opp in the return dict are back-compat aliases."
               % (" [CLAMP BIT]" if abs(_undamped - opp_factor) > 1e-9 else ""))
    else:
        opp_factor = 1.0
        blended = base   # no opponent data → player baseline alone
        _trace(trace, "L4_opponent_ace_against",
               {"opp_ace_against_per_match": None, "base_in": round(base, 3)},
               1.0, blended, "no opponent ace-against data — player baseline alone")
    # Diagnostic-compat aliases
    w_player = 1.0
    w_opp = round(opp_factor, 3)
    opp_ace_against_scaled = (opp_ace_against or 0.0) * (expected_sets / max(avg_hist_sets, 0.01))

    # ── L5: Court speed (ST Pace Index) — surface-relative multiplier ─────────
    from src.constants import GENERIC_SURFACE_CPR as _GEN_SURF_CPR
    surface_baseline = _GEN_SURF_CPR.get(surface, CPR_NEUTRAL)
    _cpr_undamped = 1.0 + (cpr - surface_baseline) * 0.018
    cpr_factor = max(0.65, min(1.35, _cpr_undamped))
    _after_cpr = blended * cpr_factor
    _trace(trace, "L5_cpr_pace_index",
           {"court": court or "(none)", "court_pace_index": cpr,
            "surface_baseline_cpr": surface_baseline,
            "delta_vs_surface": round(cpr - surface_baseline, 2),
            "blended_in": round(blended, 3)},
           cpr_factor, _after_cpr,
           "1.0+(cpr-surface_baseline)*0.018, clamped [0.65,1.35]%s%s"
           % (" [CLAMP BIT]" if abs(_cpr_undamped - cpr_factor) > 1e-9 else "",
              " — court not in COURT_CPR, using CPR_NEUTRAL" if court and court not in COURT_CPR else ""))

    _after_hand = _after_cpr * hand_factor
    _trace(trace, "L3_handedness",
           {"player_hand": player_hand, "opponent_hand": opp_hand,
            "in": round(_after_cpr, 3)},
           hand_factor, _after_hand, hand_reason)

    # ── Surface ace factor — grass boosts, clay suppresses (see constant) ─────
    surface_ace_factor = _SURFACE_ACE_FACTOR.get(surface, 1.0)

    # ── Final projection — blend × CPR × handedness × surface ─────────────────
    proj = blended * cpr_factor * hand_factor * surface_ace_factor
    _trace(trace, "surface_ace_factor",
           {"surface": surface, "in": round(_after_hand, 3)},
           surface_ace_factor, proj, "grass boosts / clay suppresses")

    # ── H2H blend — SAMPLE-GATED (see _h2h_weight) ───────────────────────────
    _h2h_w = _h2h_weight(0.20, h2h_stat_n)
    if h2h_ace_avg is not None and h2h_ace_avg > 0 and _h2h_w > 0:
        _pre_h2h = proj
        proj = proj * (1.0 - _h2h_w) + h2h_ace_avg * _h2h_w
        _trace(trace, "h2h_blend",
               {"model_proj": round(_pre_h2h, 3), "h2h_ace_avg": h2h_ace_avg,
                "h2h_stat_rich_meetings": h2h_stat_n},
               _h2h_w, proj,
               "weight scaled by meetings: %d -> %.0f%% (full weight 20%% needs "
               ">=5)" % (h2h_stat_n, _h2h_w * 100))
    elif h2h_ace_avg is not None and h2h_ace_avg > 0:
        _trace(trace, "h2h_SKIPPED",
               {"h2h_ace_avg": h2h_ace_avg, "h2h_stat_rich_meetings": h2h_stat_n,
                "minimum_required": H2H_MIN_MEETINGS},
               0.0, proj,
               "H2H contributes NOTHING — only %s stat-rich meeting(s), below the "
               "%d minimum. One meeting says almost nothing about ace counts."
               % (h2h_stat_n, H2H_MIN_MEETINGS))
    # ── Game-spread (service-volume) factor ──────────────────────────────────
    # expected_sets (above) sized the number of SETS; this sizes games-PER-set. A
    # breakable match (low holds — e.g. this player returns well, breaks + consolidates)
    # ends sets in fewer games → fewer service games → fewer ace chances; two big holders
    # grind to 7-6 → more. Centred on the tour hold reference so an average match is
    # unchanged, bounded ±15%. Missing holds → 1.0.
    spread_factor, _spread_mh = _game_spread_factor(player_stats, opponent_stats, tour)
    if spread_factor != 1.0:
        _pre_spread = proj
        proj = proj * spread_factor
        _trace(trace, "game_spread_service_volume",
               {"mean_effective_hold": round(_spread_mh, 3) if _spread_mh is not None else None,
                "hold_ref": _P3_HOLD_REF.get(tour, 0.75), "proj_in": round(_pre_spread, 3)},
               round(spread_factor, 3), proj,
               "aces track SERVICE GAMES. EFFECTIVE hold = own hold − opp return vs tour "
               "avg, so a big server with a bad return game does NOT shorten the match "
               "vs a weak holder. Low eff-hold → fewer games → fewer aces; grind → more. "
               "Centred on tour ref, bounded ±15%.")

    # ── JOINT MATCHUP-STACK CAP (2026-07-30) ─────────────────────────────────
    # Every matchup multiplier is individually bounded — opponent ±22%, court pace
    # ±35%, service volume ±15%, plus handedness / surface / H2H — but NOTHING
    # bounded their PRODUCT, so they compound. Live boards showed stacks of 1.375
    # (Atmane) and 1.351 (Mensik) on top of the base, and the graded record says
    # that is where aces die: picks with a 5+ ace projected edge went 3-9 (25%),
    # and losers averaged a BIGGER projected edge (4.14) than winners (3.08).
    #
    # This caps how far the matchup layers can move the player's own baseline. It
    # is a GUARD, not a calibration: it does not touch the base rate or any single
    # factor, it only refuses to let three or four of them max out together. Well
    # inside the cap (the common case) nothing changes at all.
    if base > 0:
        _stack = proj / base
        if _stack > _ACE_STACK_MAX or _stack < _ACE_STACK_MIN:
            _capped = max(_ACE_STACK_MIN, min(_ACE_STACK_MAX, _stack))
            _pre_cap = proj
            proj = base * _capped
            logger.info("ACE_STACK_CAP | %s | matchup stack %.3f -> %.3f | proj %.2f -> %.2f",
                        player_stats.get("player_name", "?"), _stack, _capped, _pre_cap, proj)
            _trace(trace, "matchup_stack_cap",
                   {"base": round(base, 3), "uncapped_stack": round(_stack, 3),
                    "cap_lo": _ACE_STACK_MIN, "cap_hi": _ACE_STACK_MAX,
                    "proj_in": round(_pre_cap, 3)},
                   round(_capped, 3), proj,
                   "matchup multipliers are individually bounded but their PRODUCT was "
                   "not — capped so compounding factors can't run the projection away "
                   "from the player's own baseline")

    # ── OUTCOME CALIBRATION ──────────────────────────────────────────────────
    # Fitted on REALIZED ACE COUNTS, not on any line. Regressing actual on
    # projection over 91 graded picks gives actual ~ -1.14 + 0.839·proj with
    # R2 = 0.345 — the strongest signal of any prop we run, but mis-scaled: the
    # slope under 1 means the chain over-extrapolates from the population mean,
    # so a player we read as a big server is pushed further than the outcomes
    # support. Split either side of the A2 rebuild the relationship holds
    # (slope 0.78 / 0.90, intercept -1.05 / -1.51), so it is a stable property
    # of the chain rather than one window's noise.
    #
    # SHRINKS TOWARD THE POPULATION MEAN rather than applying the raw OLS line.
    # The fit comes from picks we CHOSE, and we choose where the projection is
    # high, so the sample over-represents our top end; the raw intercept would
    # also drag low projections down, and at the low end we measured the
    # opposite error (UNDER leans projected 5.14 against 6.43 realized).
    # Anchoring the shrink at the tour mean corrects the spread, which is what
    # the slope actually measures, without inventing a level change at the end
    # we have no evidence for.
    #
    # ACE_CALIB_SHRINK is the fitted slope. 1.0 disables this entirely.
    # Tour-average aces HIT per match equals tour-average aces CONCEDED per
    # match — every ace hit is an ace conceded, so the two are the same number
    # and there is no reason to carry a second constant that can drift from it.
    # Rescaled onto this match's expected length so the anchor is comparable to
    # the projection it is shrinking.
    _pop_ace = (_TOUR_AVG_ACE_AGAINST.get(tour, 5.5)
                * (expected_sets / max(avg_hist_sets, 0.01)))
    if ACE_CALIB_SHRINK < 1.0 and proj > 0 and _pop_ace > 0:
        _pre_calib = proj
        proj = _pop_ace + ACE_CALIB_SHRINK * (proj - _pop_ace)
        proj = max(0.0, proj)
        logger.info("ACE_CALIB | %s | pop=%.2f shrink=%.2f | %.2f -> %.2f",
                    player_stats.get("player_name", "?"), _pop_ace,
                    ACE_CALIB_SHRINK, _pre_calib, proj)
        _trace(trace, "ace_outcome_calibration",
               {"population_mean": round(_pop_ace, 3), "shrink": ACE_CALIB_SHRINK,
                "proj_in": round(_pre_calib, 3)},
               ACE_CALIB_SHRINK, round(proj, 3),
               "shrink toward the population ace level by the slope fitted on "
               "realized ace counts (0.839 over 91 graded picks, R2 0.345). "
               "Corrects over-extrapolation, not level.")

    _trace(trace, "projector_output", {"chain_result": round(proj, 3)},
           proj, round(proj, 1),
           "END OF THE PROJECTOR — NOT the final number. main.py may still apply "
           "indoor / altitude / H2H-psych modifiers after this; see the "
           "post-projector steps and the real FINAL below.")

    p_matches = player_stats.get("matches_played", 0) or 0
    o_matches = opponent_stats.get("matches_played", 0) or 0

    # ── Single comprehensive diagnostic ───────────────────────────────────────
    logger.info(
        "ACE_DIAG | player=%s vs %s | surface=%s court_cpr=%.1f | "
        "base=%.2f | opp_ace_against(raw=%.2f scaled=%.2f have=%s) | "
        "opp_ret1=%.1f%% -> w_player=%.2f/w_opp=%.2f | blended=%.2f | "
        "cpr_factor=%.3f hand_factor=%.3f surf_factor=%.2f | exp_sets=%.2f | FINAL=%.2f",
        player_stats.get("player_name", "?"),
        opponent_stats.get("player_name", "?"),
        surface, cpr,
        base, opp_ace_against or 0.0, opp_ace_against_scaled, have_real_ace_against,
        opp_ret1, w_player, w_opp, blended,
        cpr_factor, hand_factor, surface_ace_factor, expected_sets, proj,
    )

    # Kept for return-dict back-compat (no longer multiplied into proj)
    ace_against_factor = round(opp_ace_against_scaled / max(base, 0.01), 3)
    suppression = round(w_opp, 3)

    conf = _confidence(p_matches, o_matches, h2h_ace_avg is not None)

    # ── Confidence adjustment for TA sample size ──────────────────────────────
    if ta_used and ta_surface_matches < 20:
        conf = max(0, conf - 8)
    elif ta_used and ta_surface_matches > 50:
        conf = min(95, conf + 5)

    return {
        "projection":          round(proj, 1),
        "lean":                "OVER" if proj > base * 1.05 else "UNDER" if proj < base * 0.95 else "NEUTRAL",
        "confidence":          conf,
        "base_avg":            round(base, 1),
        "ace_against_factor":  round(ace_against_factor, 3),
        "hand_factor":         round(hand_factor, 3),
        "suppression_factor":  round(suppression, 3),
        "cpr_factor":          round(cpr_factor, 3),
        "surface_ace_factor":  round(surface_ace_factor, 3),
        "cpr":                 cpr,
        "player_hand":         player_hand,
        "opp_hand":            opp_hand,
        "opp_ace_against":     round(opp_ace_against, 1) if opp_ace_against else None,
        "ta_used":             ta_used,
        "ta_surface_matches":  ta_surface_matches,
        # Expected-sets exposure
        "expected_sets":       round(expected_sets, 2),
        "competitiveness":     comp_label,
        "win_prob_gap":        round(win_prob_gap, 1),
        "p1_win_prob":         round(p_prob, 1),
        "p2_win_prob":         round(o_prob, 1),
        "avg_historical_sets": round(avg_hist_sets, 2),
        "per_set_scale":       round(per_set_scale, 3),
        "is_bo5":              is_bo5,
        "aces_per_set":        round(sofascore_base_raw / max(avg_hist_sets, 0.01), 2)
                                if sofascore_base_raw else None,
    }


def project_double_faults(
    player_stats: dict,
    opponent_stats: dict,
    h2h_df_avg: float = None,
    h2h_stat_n: int = 0,          # stat-rich H2H meetings behind h2h_df_avg
    player_ta: dict = None,
    opponent_ta: dict = None,
    tour: str = "ATP",
    surface: str = "Hard",
    match_format: str = "best_of_3",
    court: str = "",
    p1_win_prob_override: float = None,     # the match's ONE shared win probability (FREEZE_LOG 18)
) -> dict:
    """
    Double-fault projection with per-set scaling driven by expected sets.
    A 5-set match has more service games and therefore more DF opportunities
    than a 3-set match — but a 3-set blowout has fewer than a 3-set thriller.
    Scale by (expected_sets / avg_historical_sets).
    """
    # ── Expected sets — driven by matchup competitiveness ──
    is_bo5 = (match_format == "best_of_5")   # respects ATP GS Qualifying toggle
    p_prob, o_prob, win_prob_gap = _estimate_win_prob(
        player_stats, opponent_stats,
        p_rank=player_stats.get("rank") or player_stats.get("currentRank"),
        o_rank=opponent_stats.get("rank") or opponent_stats.get("currentRank"),
        p_form=player_stats.get("form") or player_stats.get("recent_form"),
        o_form=opponent_stats.get("form") or opponent_stats.get("recent_form"),
    )
    # The match's one shared win probability wins when supplied (FREEZE_LOG 18).
    if isinstance(p1_win_prob_override, (int, float)) and 0.0 < p1_win_prob_override < 1.0:
        p_prob = p1_win_prob_override * 100.0
        o_prob = 100.0 - p_prob
        win_prob_gap = abs(p_prob - o_prob)
    expected_sets, comp_label = _expected_sets_from_gap(win_prob_gap, is_bo5)
    # DFs are a per-serve volume stat like aces — use the same BO5-aware
    # denominator: ~2.35 for BO3, ~3.4 for BO5 (the per-match average already
    # embeds Grand Slam BO5 history, so scaling against 2.35 would double-count).
    avg_hist_sets = _ACE_BO5_HISTORICAL_SETS.get(tour, 3.4) if is_bo5 \
        else _ACE_AVG_HISTORICAL_SETS.get(tour, 2.35)
    per_set_scale = expected_sets / max(avg_hist_sets, 0.01)

    # Per-set service pts → total service pts for this expected match length.
    # A SET HAS THE SAME SERVICE POINTS IN EITHER FORMAT (FREEZE_LOG 29), so the
    # per-set figure is always the best-of-three one. Dividing by the best-of-
    # five denominator (3.4) — which exists to undo the Slam history embedded in
    # per-MATCH counts — gave a Slam set 23.5 service points instead of ~34, and
    # every Tennis Abstract per-point DF rate at a Slam came out ~30% low.
    _sp_map = _AVG_SERVICE_PTS.get(tour, {"best_of_3": 80, "best_of_5": 80})
    sp_per_set = _sp_map.get("best_of_3", 80) / _ACE_AVG_HISTORICAL_SETS.get(tour, 2.35)
    avg_service_pts = sp_per_set * expected_sets

    ta_used = False
    ta_surface_matches = 0

    logger.info(
        "DF_EXPSETS | player=%s | tour=%s | bo5=%s | "
        "win_prob_gap=%.1fpp | exp_sets=%.2f (%s) | per_set_scale=%.3f",
        player_stats.get("player_name", "?"), tour, is_bo5,
        win_prob_gap, expected_sets, comp_label, per_set_scale,
    )

    # ── Base DF rate: TA surface stats preferred ──────────────────────────────
    sofascore_base_raw = _safe(player_stats.get("double_faults"))
    # Per-set scaling: per_match / avg_hist_sets * expected_sets
    sofascore_base = sofascore_base_raw * per_set_scale

    ta_base = None
    ta_surf = None
    if player_ta:
        ta_surf = player_ta.get("surface_stats", {}).get(surface)
    if ta_surf and ta_surf.get("df_pct") is not None:
        df_pct = ta_surf["df_pct"]
        ta_base = (df_pct / 100) * avg_service_pts
        ta_used = True
        ta_surface_matches = ta_surf.get("matches", 0) or 0

    base = ta_base if ta_used else sofascore_base
    # Fallback cascade — never fail outright. No surface DF data falls back
    # to the tour-average DF rate for this surface (flagged via df_fallback).
    df_fallback = False
    if base == 0 or base is None:
        base = _tour_avg(tour, surface).get("df_per_match", 2.5)
        df_fallback = True
        logger.info("DF_FALLBACK | tour-avg DF rate %.2f used (no surface data)", base)

    # ── Opponent pressure factor (2nd-serve return pts won only) ─────────────
    # 2nd serve is where DF pressure lives — use 2nd-serve return pct as the
    # signal, falling back to 1st-serve if 2nd unavailable.
    _opp_ret2_raw = opponent_stats.get("return_second_serve_pts_won")
    _opp_ret1_raw = opponent_stats.get("return_first_serve_pts_won")
    if _opp_ret2_raw is not None:
        opp_pressure_ret = float(_opp_ret2_raw)
        # ATP tour avg 2nd-serve return pts won ~52%; WTA ~55%
        tour_avg_ret = 55.0 if tour.upper() == "WTA" else 52.0
    elif _opp_ret1_raw is not None:
        opp_pressure_ret = float(_opp_ret1_raw)
        tour_avg_ret = 40.0  # 1st-serve baseline unchanged
    else:
        opp_pressure_ret = 0.0
        tour_avg_ret = 52.0

    if opp_pressure_ret > 0:
        if opp_pressure_ret > tour_avg_ret:
            pressure = 1 + (opp_pressure_ret - tour_avg_ret) / 200
        else:
            pressure = 1 - (tour_avg_ret - opp_pressure_ret) / 300
    else:
        pressure = 1.0

    ta_val = base * pressure

    # ── Sofascore recency blend (DFs are streakier — give recency more weight)
    p_matches = player_stats.get("matches_played", 0) or 0
    o_matches = opponent_stats.get("matches_played", 0) or 0

    if ta_used and sofascore_base > 0 and p_matches >= 3:
        ss_val = sofascore_base * pressure
        proj = 0.65 * ta_val + 0.35 * ss_val
    else:
        proj = ta_val

    # ── H2H blend — SAMPLE-GATED (see _h2h_weight) ───────────────────────────
    # Was ungated at a 30% weight: one sparse meeting moved a DF projection by
    # nearly a third. Same defect as the aces chain, larger blast radius.
    _h2h_w_df = _h2h_weight(0.30, h2h_stat_n)
    if h2h_df_avg is not None and h2h_df_avg > 0 and _h2h_w_df > 0:
        proj = proj * (1.0 - _h2h_w_df) + h2h_df_avg * _h2h_w_df
        logger.info("DF_H2H | avg=%.2f | %d stat-rich meetings -> weight %.0f%%",
                    h2h_df_avg, h2h_stat_n, _h2h_w_df * 100)
    elif h2h_df_avg is not None and h2h_df_avg > 0:
        logger.info("DF_H2H_SKIPPED | avg=%.2f but only %s stat-rich meeting(s) "
                    "(<%d) — H2H contributes nothing",
                    h2h_df_avg, h2h_stat_n, H2H_MIN_MEETINGS)

    # Game-spread (service-volume) factor — DF is a serve event too, so it scales with
    # service games the same way aces do (fewer games in a breakable match → fewer DF).
    _df_spread, _ = _game_spread_factor(player_stats, opponent_stats, tour)
    proj = proj * _df_spread

    conf = _confidence(p_matches, o_matches, h2h_df_avg is not None)

    # ── Confidence adjustment for TA sample size ──────────────────────────────
    if ta_used and ta_surface_matches < 20:
        conf = max(0, conf - 8)
    elif ta_used and ta_surface_matches > 50:
        conf = min(95, conf + 5)

    return {
        "projection": round(proj, 1),
        "lean": "OVER" if proj > base * 1.1 else "UNDER" if proj < base * 0.9 else "NEUTRAL",
        "confidence": conf,
        "base_avg": round(base, 1),
        "pressure_factor": round(pressure, 3),
        "ta_used": ta_used,
        "ta_surface_matches": ta_surface_matches,
        # Expected-sets exposure
        "expected_sets":       round(expected_sets, 2),
        "competitiveness":     comp_label,
        "win_prob_gap":        round(win_prob_gap, 1),
        "p1_win_prob":         round(p_prob, 1),
        "p2_win_prob":         round(o_prob, 1),
        "avg_historical_sets": round(avg_hist_sets, 2),
        "per_set_scale":       round(per_set_scale, 3),
        "is_bo5":              is_bo5,
        "df_per_set":          round(sofascore_base_raw / max(avg_hist_sets, 0.01), 2)
                                if sofascore_base_raw else None,
    }


GRAND_SLAMS = {"Australian Open", "US Open", "Roland Garros", "Wimbledon"}

# ---------------------------------------------------------------------------
# Best-of-5 (Grand Slam) break-point scaling
# ---------------------------------------------------------------------------
# ATP men's Grand Slams are played best-of-5 sets.  The per-match BP volume is
# ~1.5× higher than on the regular tour (best-of-3).  Two tables are needed:
#
#   BO5_TOUR_AVG_BP  — used when the tour-average fallback fires at a GS
#                      (replaces the BO3-calibrated TOUR_AVG_BY_SURFACE values)
#
#   BO5_SS_SCALE     — partial upward scale applied to Sofascore blended data
#                      at a GS.  The blended average mixes BO3 + BO5 matches so
#                      a full 1.5× would over-inflate; ~1.30 is a conservative
#                      but meaningful correction.
#
# Ratios derived from historical ATP Grand Slam BP averages:
#   Hard  8.2 → 12.5  (×1.52)   Australian Open, US Open
#   Clay  9.8 → 14.5  (×1.48)   Roland Garros
#   Grass 7.1 → 10.5  (×1.48)   Wimbledon
BO5_TOUR_AVG_BP = {
    "ATP": {
        "Hard":  12.5,
        "Clay":  14.5,
        "Grass": 10.5,
    }
}
BO5_SS_SCALE = {
    "Hard":  1.30,
    "Clay":  1.28,
    "Grass": 1.30,
}

# ---------------------------------------------------------------------------
# Surface-specific BP scale factors for match format.
#
#   best_of_5 (ATP Grand Slams only):
#     Clay  1.60 — Roland Garros: slowest surface, most break opportunities,
#                  longest rallies, highest BP volume per set
#     Hard  1.50 — Australian Open / US Open: moderate pace, solid BP volume
#     Grass 1.40 — Wimbledon: fastest surface, serve dominates, fewest breaks
#                  even in a BO5 setting
#
#   best_of_3 (all other tour events):
#     Clay  1.08 — slower surface means more deuce games and BP opportunities
#     Hard  1.00 — baseline reference
#     Grass 0.93 — serve dominates, points shorter, fewer service game breaks
# ---------------------------------------------------------------------------
SURFACE_FORMAT_BP_SCALE = {
    "best_of_5": {"Clay": 1.60, "Hard": 1.50, "Grass": 1.40},
    "best_of_3": {"Clay": 1.08, "Hard": 1.00, "Grass": 0.93},
}

# ---------------------------------------------------------------------------
# Break-back momentum model constants
#
# Each opponent break statistically increases the broken player's urgency to
# break back immediately — clay produces the largest effect (longer rallies,
# more deuce games = more windows), grass the smallest (short points).
#
# _BO5_MOMENTUM_MULT amplifies the bonus in 5-set matches because momentum
# swings compound across more sets.
# ---------------------------------------------------------------------------
_SURFACE_MOMENTUM_MULT = {"Clay": 0.10, "Hard": 0.20, "Grass": 0.16}
# Clay reduced 0.28 → 0.15 → 0.12 → 0.10. Diagnosis (Cerundolo vs Landaluce RG):
# the base projection (C1×C2×C3×C8) already lands at ~5.5 — exactly the book
# line. The momentum bonus was adding the entire ~0.7 overage. opp_proj_bp is
# large when the opponent is a weak/young server, so even a small multiplier
# compounds with C8. 0.10 keeps a modest break-back signal without it adding
# a near-full phantom break for high-break matchups.
_BO5_MOMENTUM_MULT     = 1.15

# ---------------------------------------------------------------------------
# Match environment detection
# ---------------------------------------------------------------------------
ENVIRONMENT_LABELS = {
    "HIGH_BREAK":  "High Break",
    "SERVE_DOM":   "Serve Dominant",
    "RET_EDGE":    "Returner Edge",
    "WEAK_SERVE":  "Weak Serve Match",
    "STANDARD":    "Standard",
}


def _return_pts_won(stats: dict) -> float:
    """Average of 1st and 2nd serve return pts won %; fallback 33."""
    r1 = stats.get("return_first_serve_pts_won")
    r2 = stats.get("return_second_serve_pts_won")
    if r1 is not None and r2 is not None:
        return (r1 + r2) / 2
    return r1 if r1 is not None else (r2 if r2 is not None else 33.0)


def _hold_rate_proxy(stats: dict) -> float:
    """
    Approximate service-game hold rate (0–1) from serve stats.
    Formula: first_serve_pct × first_serve_won + (1-first_serve_pct) × second_serve_won
    Falls back to tour-average values for any missing field.
    """
    sp1w = _safe(stats.get("first_serve_pts_won"),  72.0) / 100.0
    sp2w = _safe(stats.get("second_serve_pts_won"),  50.0) / 100.0
    fin  = _safe(stats.get("first_serve_pct"),       63.0) / 100.0
    return fin * sp1w + (1.0 - fin) * sp2w


def _game_win_prob(p: float) -> float:
    """Probability of winning a (service) game given per-point win probability p,
    under the standard iid-point model. Maps e.g. 0.66 points → ~0.85 games."""
    p = max(0.01, min(0.99, p))
    q = 1.0 - p
    win_by_4 = p ** 4 * (1 + 4 * q + 10 * q * q)          # to love / 15 / 30
    deuce = 20 * p ** 3 * q ** 3 * (p * p / (p * p + q * q))  # from deuce
    return max(0.0, min(1.0, win_by_4 + deuce))


def _serve_tier_and_adj(sgw_pct, tour: str) -> tuple:
    """Classify a server by SERVICE GAMES WON %, TOUR-RELATIVE (Steps 2/3), and
    return the matching C4 break-point multiplier. ATP serves far bigger than
    WTA, so each tour is judged against its OWN SERVE_QUALITY_TIERS cutoffs —
    never an ATP yardstick on a WTA player. Elite servers concede fewer break
    chances (0.85), weak servers more (1.10).
        ATP: Elite >82 · Strong 74-82 · Average 64-74 · Weak <64
        WTA: Elite >72 · Strong 63-72 · Average 53-63 · Weak <53
    """
    t = SERVE_QUALITY_TIERS.get((tour or "ATP").upper(), SERVE_QUALITY_TIERS["ATP"])
    if sgw_pct is None:
        return "Average", 1.00
    if sgw_pct > t["elite"]:
        return "Elite", 0.85
    if sgw_pct >= t["strong"]:
        return "Strong", 0.93
    if sgw_pct >= t["average"]:
        return "Average", 1.00
    return "Weak", 1.10


def _server_quality_tier_sgw(sgw_pct, tour: str = "ATP", tiebreak_rate=None) -> str:
    """Server-quality badge from SERVICE GAMES WON %, tour-relative (Step 2).
    Same tour cutoffs as the C4 tier above; returns the '<Tier> Server' label.
    NEW SIGNAL 3 — tiebreak supplement: a player who holds >80% of service games
    AND reaches a tiebreak in >30% of sets consistently holds even under
    pressure, so they are definitively Elite regardless of ace rate."""
    if sgw_pct is None:
        return None
    if tiebreak_rate is not None and sgw_pct > 80.0 and tiebreak_rate > 30.0:
        return "Elite Server"
    t = SERVE_QUALITY_TIERS.get((tour or "ATP").upper(), SERVE_QUALITY_TIERS["ATP"])
    if sgw_pct > t["elite"]:
        return "Elite Server"
    if sgw_pct >= t["strong"]:
        return "Strong Server"
    if sgw_pct >= t["average"]:
        return "Average Server"
    return "Weak Server"


# ── Serve / return archetype classifier (tour-relative) ──────────────────────
# Classification is TOUR-APPROPRIATE, because the tours' serves differ in kind:
#   ATP — "Big Server" is EARNED by high HOLDING and high ACE rate together (ATP aces
#         are a real weapon); "Weak Server" by low holds.
#   WTA — aces are too low/noisy to define a big server, so WTA servers are classified
#         by HOLD TIER: Elite / Strong / Weak.
#   BOTH — "Return Specialist" (high break rate), "All-Court" (a complete player: serve
#         at/above average AND return clearly above average — e.g. Alcaraz), "Balanced".
# Everything is measured against the tour's OWN baseline. aces = per-match; hold/break =
# service/return games won %.
_ARCHETYPE_TOUR_REF = {
    "ATP": {"hold": 80.0, "ace": 6.2, "brk": 20.0},
    "WTA": {"hold": 68.0, "ace": 2.1, "brk": 32.0},
}
_ARCH_BIG_HOLD, _ARCH_BIG_ACE = 0.04, 0.20     # ATP big server: hold ≥ +4% AND ace ≥ +20%
_ARCH_WEAK_HOLD = -0.08                          # ATP weak server: hold ≤ −8%
# WTA hold tiers (avg ~68): Elite ≥74 · Strong ≥69 · Average ≥61 · Weak <61.
_WTA_SERVE_ELITE, _WTA_SERVE_STRONG, _WTA_SERVE_AVERAGE = 74.0, 69.0, 61.0
_ARCH_SERVE_ABOVE = 0.02                         # hold at/above tour average (for All-Court)
_ARCH_RET_ABOVE = 0.15                           # return above average (for All-Court)
_ARCH_RET_SPECIALIST = 0.25                      # return clearly the weapon


def classify_serve_return_archetype(stats: dict, tour: str = "ATP") -> dict:
    """Tour-relative serve/return archetype (see block comment above). Returns
    {archetype, hold_dev, ace_dev, brk_dev} — deviations are relative to the tour
    average, exposed so the label is auditable. None-safe."""
    ref = _ARCHETYPE_TOUR_REF.get((tour or "ATP").upper(), _ARCHETYPE_TOUR_REF["ATP"])
    is_atp = (tour or "ATP").upper() == "ATP"
    hold, brk, aces = (stats.get("service_games_won_pct"),
                       stats.get("return_games_won_pct"), stats.get("aces"))

    def _dev(v, r):
        return (v - r) / r if isinstance(v, (int, float)) and r else None
    hold_dev, ace_dev, brk_dev = _dev(hold, ref["hold"]), _dev(aces, ref["ace"]), _dev(brk, ref["brk"])

    serve_above = hold_dev is not None and hold_dev >= _ARCH_SERVE_ABOVE
    return_above = brk_dev is not None and brk_dev >= _ARCH_RET_ABOVE
    return_specialist = brk_dev is not None and brk_dev >= _ARCH_RET_SPECIALIST

    # Tour-specific serve label (a strong-serve tag, or the weak flag).
    serve_label, serve_weak = None, False
    if is_atp:
        if hold_dev is not None and ace_dev is not None \
                and hold_dev >= _ARCH_BIG_HOLD and ace_dev >= _ARCH_BIG_ACE:
            serve_label = "Big Server"
        elif hold_dev is not None and hold_dev <= _ARCH_WEAK_HOLD:
            serve_weak = True
    elif isinstance(hold, (int, float)):        # WTA hold tiers: Elite / Strong / Average / Weak
        if hold >= _WTA_SERVE_ELITE:
            serve_label = "Elite Server"
        elif hold >= _WTA_SERVE_STRONG:
            serve_label = "Strong Server"
        elif hold >= _WTA_SERVE_AVERAGE:
            serve_label = "Average Server"
        else:
            serve_weak = True

    # Priority: a complete two-way player is All-Court; a below-average server whose
    # weapon is the return is a Return Specialist (it must win over the WTA "Strong"
    # tier); then the serve label; then weak; else balanced.
    if serve_above and return_above:
        primary = "All-Court"
    elif return_specialist and not serve_above:
        primary = "Return Specialist"
    elif serve_label:
        primary = serve_label
    elif serve_weak:
        primary = "Weak Server"
    else:
        primary = "Balanced"
    return {
        "archetype": primary,
        "hold_dev": round(hold_dev, 3) if hold_dev is not None else None,
        "ace_dev":  round(ace_dev, 3) if ace_dev is not None else None,
        "brk_dev":  round(brk_dev, 3) if brk_dev is not None else None,
    }


def detect_environment(p1_stats: dict, p2_stats: dict,
                       surface: str = "Hard", tour: str = "ATP") -> str:
    """
    Classify match environment from the surface-specific combined hold rate.

    Combined hold = average of both players' first_serve_pts_won on the
    selected surface. The blended-stats pipeline upstream already supplies
    surface-specific stats, so we read first_serve_pts_won directly (no
    all-surface proxy — that was the bug that mislabeled grass).

    Thresholds per (surface, tour) reflect actual tennis dynamics:
      Grass is the most serve-dominant surface → HIGH_BREAK requires an
        extreme breakdown of both servers' hold rates.
      Clay favors returners → easier to qualify as HIGH_BREAK.
      WTA serve stats run ~7-8pp lower than ATP across every surface, so
        WTA thresholds are uniformly lower.

    Returns one of: SERVE_DOM / STANDARD / RET_EDGE / HIGH_BREAK.
    """
    p1_h = _safe(p1_stats.get("first_serve_pts_won"), 70.0)
    p2_h = _safe(p2_stats.get("first_serve_pts_won"), 70.0)
    combined = (p1_h + p2_h) / 2.0

    s = (surface or "Hard").title()
    t = (tour or "ATP").upper()

    # (high_break_below, ret_edge_below, standard_below, serve_dom_at_or_above)
    THRESHOLDS = {
        ("Grass", "ATP"): (58.0, 65.0, 72.0, 72.0),
        ("Grass", "WTA"): (50.0, 58.0, 65.0, 65.0),
        ("Hard",  "ATP"): (60.0, 68.0, 75.0, 75.0),
        ("Hard",  "WTA"): (52.0, 60.0, 68.0, 68.0),
        ("Clay",  "ATP"): (62.0, 70.0, 78.0, 78.0),
        ("Clay",  "WTA"): (54.0, 62.0, 70.0, 70.0),
    }
    high, ret, std, _ = THRESHOLDS.get((s, t), THRESHOLDS[("Hard", "ATP")])

    if combined < high:
        env = "HIGH_BREAK"
    elif combined < ret:
        env = "RET_EDGE"
    elif combined < std:
        env = "STANDARD"
    else:
        env = "SERVE_DOM"

    logger.info(
        "ENV | surface=%s tour=%s | p1_1st=%.1f p2_1st=%.1f combined=%.1f -> %s",
        s, t, p1_h, p2_h, combined, env,
    )
    return env


# ── Break opportunity scaling ──────────────────────────────────────────────────
def _apply_break_opportunity_scaling(
    base_proj: float,
    match_format: str,
    surface: str,
) -> tuple:
    """
    Apply a small dynamic multiplier reflecting the feedback loop between
    break frequency and total BP opportunities (more breaks → more service
    games played → marginally more BP chances).

    NOTE: Grand Slam BO5 scaling of the *opportunity pool* (estimated_bp_opps)
    is applied earlier in project_break_points, before base_proj is computed.
    This function handles only the within-match feedback loop, which is small
    and format-agnostic after the opportunity pool has been correctly sized.

    Returns (scaled_projection, opportunity_multiplier).
    """
    expected_breaks = base_proj   # base_proj IS the expected-break estimate

    # Graduated opportunity multiplier — capped at +5% to avoid over-inflation.
    # The base projection already encodes BP-faced rate through estimated_bp_opps;
    # this adjustment reflects the marginal feedback that more breaks
    # = more service games = fractionally more BP chances.
    if expected_breaks < 2.0:
        opp_mult = 1.0
    elif expected_breaks < 4.0:
        opp_mult = 1.0 + (expected_breaks - 2.0) * 0.015   # +1.5% per break above 2
    elif expected_breaks < 8.0:
        opp_mult = min(1.05, 1.03 + (expected_breaks - 4.0) * 0.005)
    else:
        opp_mult = 1.05  # cap at +5%

    scaled = base_proj * opp_mult
    logger.info(
        "BP_SCALING | base=%.2f | expected_breaks=%.2f | "
        "opp_mult=%.3f | scaled=%.2f | surface=%s | format=%s",
        base_proj, expected_breaks, opp_mult, scaled, surface, match_format,
    )
    return scaled, opp_mult


def _returner_dominance_factor(
    player_stats: dict,
    opponent_stats: dict,
    tour: str,
) -> float:
    """
    Factor in how dominant the player is as a returner against THIS specific server.

    A returner who wins significantly more return points than tour average against
    this server's serve quality will create additional deuce/BP situations.

    Returns a multiplier in [0.92, 1.10].
    """
    TOUR_AVG_RET_1ST = {"ATP": 0.38, "WTA": 0.40}
    TOUR_AVG_RET_2ND = {"ATP": 0.54, "WTA": 0.55}

    avg_ret_1st = TOUR_AVG_RET_1ST.get(tour, 0.38)
    avg_ret_2nd = TOUR_AVG_RET_2ND.get(tour, 0.54)

    # Player return stats (as fractions)
    p_ret1 = _safe(player_stats.get("return_first_serve_pts_won"), avg_ret_1st * 100) / 100.0
    p_ret2 = _safe(player_stats.get("return_second_serve_pts_won"), avg_ret_2nd * 100) / 100.0

    # Opponent serve-in rate (weights for 1st vs 2nd serve exposure)
    opp_fin = _safe(opponent_stats.get("first_serve_pct"), 63.0) / 100.0
    first_w  = opp_fin
    second_w = 1.0 - opp_fin

    return_edge_1st = (p_ret1 - avg_ret_1st) * first_w
    return_edge_2nd = (p_ret2 - avg_ret_2nd) * second_w
    combined_edge   = return_edge_1st + return_edge_2nd

    if combined_edge > 0.08:
        factor = 1.10
    elif combined_edge > 0.05:
        factor = 1.06
    elif combined_edge > 0.02:
        factor = 1.03
    elif combined_edge > -0.02:
        factor = 1.0
    elif combined_edge > -0.05:
        factor = 0.96
    else:
        factor = 0.92

    logger.info(
        "RETURNER_DOMINANCE | ret_edge_1st=%.3f | ret_edge_2nd=%.3f | "
        "combined=%.3f | factor=%.3f",
        return_edge_1st, return_edge_2nd, combined_edge, factor,
    )
    return factor


# ---------------------------------------------------------------------------
# Total Games
# ---------------------------------------------------------------------------
# ─────────────────────────────────────────────────────────────────────────────
# Expected-sets model
#
# Replaces the previous flat BO5 multipliers (1.6, 1.1, etc.) and the
# simplistic _expected_sets helper. The match length is now driven by
# competitiveness: the bigger the win-probability gap, the shorter the match.
#
# BO5 tiers (ATP Grand Slams):
#   gap > 40%   →  3.3 sets  (heavy favorite, most matches 3-0 / 3-1)
#   25% – 40%   →  3.7 sets  (clear favorite)
#   10% – 25%   →  4.1 sets  (slight favorite)
#   gap < 10%   →  4.4 sets  (even matchup, many 4- and 5-setters)
#
# BO3 tiers (everything else):
#   gap > 40%   →  2.1 sets
#   25% – 40%   →  2.3 sets
#   10% – 25%   →  2.5 sets
#   gap < 10%   →  2.6 sets
#
# Average sets in the historical Sofascore data — used to convert per-match
# averages into per-set rates so we can re-scale by expected_sets:
#   WTA  always BO3      →  ~2.30 sets/match
#   ATP  mix of BO3+BO5  →  ~2.60 sets/match
#        Top-20 ATP players average ~15-20 GS matches per season (3.7 sets each)
#        on top of ~25-30 BO3 events (2.2 sets). Weighted avg ≈ 2.60.
#        Using 2.45 underestimated C8 baseline, making the BO5 scaler too
#        aggressive for players whose per-match Sofascore data already embeds
#        significant BO5 volume.
# ─────────────────────────────────────────────────────────────────────────────
_AVG_HISTORICAL_SETS = {"WTA": 2.30, "ATP": 2.60}

# Aces/DFs use their OWN historical-sets denominator. _AVG_HISTORICAL_SETS was
# raised to 2.60 for ATP specifically to tame Break-Points-Won BO5 overcounting
# — but the BP per-match data over-weights top players' heavy Grand Slam (BO5)
# schedules. A volume serve stat like aces is averaged across a player's ENTIRE
# season, which is dominated by BO3 events; the true mean is ~2.35 sets/match.
# Borrowing 2.60 here divided every per-match ace average by too large a number,
# systematically suppressing ace projections (worst for heavy favorites whose
# expected_sets is low — exactly the big-server over-bet case).
# WTA 2.30, the file's own WTA figure (_AVG_HISTORICAL_SETS): 2.20 divided the
# per-match counts by too little and ran WTA Aces/DF ~5% high (FREEZE_LOG 28).
_ACE_AVG_HISTORICAL_SETS = {"WTA": 2.30, "ATP": 2.35}

# BO5 (ATP Grand Slam) ace/DF denominator. The per-match ace average already
# contains the player's Grand Slam BO5 matches, so for a BO5 projection the
# expected-sets scaling must be measured against a BO5-appropriate baseline,
# not the BO3-dominated 2.35 — otherwise a 4.1-set projection scales a
# per-match figure that already includes long matches and roughly doubles it.
# 3.4 lands Grand Slam big-server projections at book-realistic levels
# (e.g. Mensik RG BO5 ~12-13 vs the 12.5 line). WTA never plays BO5 but the
# key is kept for symmetry. (Used by the DF model.)
_ACE_BO5_HISTORICAL_SETS = {"WTA": 2.30, "ATP": 3.40}

# Aces-specific BO5 denominator. 3.4 (above) over-suppressed grass big servers:
# a best-of-5 plays ~40% more service games than the BO3-dominated per-match
# average, so ace VOLUME should scale UP, not stay flat. With 3.4, Sinner's
# grass Wimbledon BO5 projected ~9-10 while the market sat ~14 (10+ @ -300,
# 15+ @ +125). 2.8 restores the volume lift; the surface ace factor below keeps
# clay BO5 (e.g. Mensik) controlled so both ends match the book.
_ACE_BO5_SETS = {"WTA": 2.30, "ATP": 2.80}

# Surface ace multiplier — grass yields the most aces per service game, clay the
# fewest, hard in between (neutral baseline). Applied on top of the within-
# surface court-pace (CPR) factor, it corrects the common case where a player's
# surface-specific sample understates their true grass ace output (or a clay
# match's low-ace environment is under-credited). Hard-court BO3 — the bulk of
# the slate — is unaffected (factor 1.0, BO3 denominator unchanged).
_SURFACE_ACE_FACTOR = {"Grass": 1.13, "Clay": 0.82, "Hard": 1.0}


def _is_bo5_match(tour: str, court: str) -> bool:
    """ATP Grand Slams are best-of-5. Everything else is best-of-3."""
    return tour == "ATP" and court in GRAND_SLAMS


# ── Surface affinity ─────────────────────────────────────────────────────────
# The model compares players' raw surface stats and their overall level, but it
# never asks which player the surface RELATIVELY favours. Those are different
# questions: Jones can be the better player overall while clay is her worst
# surface, and Urgesi the lower-level player while clay is her best — a matchup
# far tighter than the level gap implies.
#
# Affinity measures a player against THEIR OWN all-surface baseline, so absolute
# level cancels out. A player whose clay win rate runs 12pp above their overall
# win rate has strong positive clay affinity whether they're ranked 20 or 200.
#
# Win rate carries the most weight (it's the outcome), with service and return
# games won as the mechanism behind it — a surface that suits a player shows up
# as holding and breaking more than they usually do.
_AFFINITY_WEIGHTS = {"win_rate": 0.50, "service_games_won_pct": 0.25,
                     "return_games_won_pct": 0.25}
_AFFINITY_FULL_SAMPLE = 8      # stat-rich surface matches for full weight
SURFACE_AFFINITY_MIN_GAP   = 3.0    # affinity gap below this = not meaningful
SURFACE_AFFINITY_K         = 1.0    # win-prob gap narrowed per point of affinity gap
SURFACE_AFFINITY_MAX_SHIFT = 15.0   # hard cap on the narrowing (pp of gap)
SURFACE_AFFINITY_MIN_KEEP  = 2.0    # favourite must stay favourite by >= this


AFFINITY_MIN_SURFACE_N = 5    # stat-rich matches ON the measured surface
AFFINITY_MIN_OTHER_N   = 8    # stat-rich matches across the OTHER surfaces


def _affinity_raw(stats: dict, base_suffix: str):
    """Weighted mean of (surface stat - baseline stat) for the three affinity
    inputs. ``base_suffix`` selects the reference: 'heldout_' (the player's OTHER
    surfaces) or 'overall_' (all surfaces, INCLUDING this one)."""
    num = den = 0.0
    for surf_key in ("win_rate", "service_games_won_pct", "return_games_won_pct"):
        sv, bv = stats.get(surf_key), stats.get(base_suffix + surf_key)
        if isinstance(sv, (int, float)) and isinstance(bv, (int, float)):
            w = _AFFINITY_WEIGHTS[surf_key]
            num += (sv - bv) * w
            den += w
    return (num / den) if den > 0 else None


def surface_affinity(stats: dict, held_out: bool = True):
    """How much this surface suits the player RELATIVE TO THEIR OWN baseline, in
    percentage points. Positive = a strong surface for them, negative = weak.
    None when it cannot be measured honestly.

    HELD-OUT baseline (default): the reference is the player's OTHER surfaces.
    Measuring against overall_* is circular — 'overall' includes the surface being
    measured, so a clay specialist's clay results inflate the baseline they're
    compared against and every affinity is pulled toward zero. The dilution is
    worst exactly where the signal matters most: a player with mostly clay matches
    has a nearly-all-clay 'overall', so their true clay affinity all but vanishes.
    Pass held_out=False for the legacy diluted method (kept only for the
    side-by-side comparison log).

    MINIMUM SAMPLE: needs >= AFFINITY_MIN_SURFACE_N stat-rich matches on the
    surface AND >= AFFINITY_MIN_OTHER_N across the others. Both sides of a
    difference need enough support — a baseline built from 2 matches is not a
    baseline. Below either threshold the affinity is None and the differential
    does not fire for that player: no adjustment from unmeasurable affinity.

    Scaled by surface sample size beyond the minimum, so a just-qualifying 5-match
    record still can't assert a full-strength affinity."""
    if held_out:
        # SINGLE SOURCE: when the caller has already computed this player's
        # affinity for this surface from raw match records (the per-surface
        # ranking in main.py), use THAT number. Re-deriving it here from `stats`
        # would compare quality-weighted surface figures against a raw held-out
        # reference and disagree with the ranking for the same player+surface.
        # One affinity per player per surface, raw-record basis, quality weighting
        # excluded — the ranking is the only place it's computed.
        if "surface_affinity_precomputed" in stats:
            return stats["surface_affinity_precomputed"]
        n_s = stats.get("surface_stat_n") or 0
        n_o = stats.get("heldout_stat_n") or 0
        if n_s < AFFINITY_MIN_SURFACE_N or n_o < AFFINITY_MIN_OTHER_N:
            logger.info(
                "SURFACE_AFFINITY | %s | INSUFFICIENT SAMPLE — surface stat-rich=%d "
                "(need %d), other-surface stat-rich=%d (need %d) — affinity=None, "
                "differential will not fire for this player",
                stats.get("player_name", "?"), n_s, AFFINITY_MIN_SURFACE_N,
                n_o, AFFINITY_MIN_OTHER_N,
            )
            return None
        raw = _affinity_raw(stats, "heldout_")
        if raw is None:
            return None
        return raw * min(1.0, n_s / _AFFINITY_FULL_SAMPLE)

    raw = _affinity_raw(stats, "overall_")
    if raw is None:
        return None
    n = stats.get("surface_matches") or stats.get("matches_played") or 0
    return raw * min(1.0, n / _AFFINITY_FULL_SAMPLE)


# ── DE-COMPRESSING THE MODEL'S OWN WIN PROBABILITY ──────────────────────────
# Regressed against the de-vigged market across a live slate:
#
#     model = 0.264 + 0.462 x market      R2 = 0.728
#
# R2 of 0.73 says the model is NOT wrong -- it tracks the market closely. The
# slope of 0.46 says it moves less than half as far, collapsing toward a fixed
# point of 0.491. At a market price of 0.90 it says 0.68; at 0.10 it says 0.31.
# Measured on ten consecutive matches it pulled toward the coin flip in TEN of
# ten, in both directions.
#
# That is a units problem, not an information problem, and the distinction is
# the whole point. Raising WINPROB_MARKET_WEIGHT would "fix" the anchor by
# discarding the model's opinion -- converging on the book, which is the one
# thing that cannot produce an edge. Rescaling instead puts the model back on
# the market's scale and its DISAGREEMENTS SURVIVE: Fery reads 0.546 compressed
# (invisible against a 0.238 market) and 0.620 corrected, which is a real,
# large, tradeable disagreement. The book prices the outcome; our statistics
# only get to argue with it if they are denominated in the same units.
#
# Clamped hard: extrapolating a fitted line to the tails is where this would
# hurt, and no tennis match is a 99% lock.
#
# PROVISIONAL -- fitted on n=10 from a single slate. Refit on a larger sample
# before trusting the exact slope. WINPROB_DECOMPRESS=0 disables it entirely.
#
# REFIT 2026-10-18 ON 311 MATCHES, AND OFF BY DEFAULT (FREEZE_LOG 28 — operator:
# "if it doesn't make sense ... fix it"). The model-on-market line refits at
# 0.178 + 0.610 x market (R2 0.60) — compressed, as above. But INVERTING that
# line is the wrong correction: when the model is a noisy reading of the
# market, regressing model on market shrinks the slope by the noise (regression
# dilution), and dividing by it re-inflates the noise along with the signal.
# The question this function answers is "what probability does this model
# reading imply", which is the OTHER regression, market on model:
#     market = 0.050 + 0.988 x model      (311 matches)
# — a slope of 1. The model is already on the market's scale. The decompression
# turned a model 0.60 into 0.736 (data: 0.644) and 0.70 into 0.952 (data: 0.742),
# so the shared 0.7/0.3 win probability pushed every mixture prop further from
# a coin flip than the evidence supports. WINPROB_DECOMPRESS=1 restores it.
WINPROB_DECOMPRESS = os.getenv("WINPROB_DECOMPRESS", "0").strip() not in ("0", "false", "False")
_WP_SLOPE  = float(os.getenv("WINPROB_SLOPE", "0.462") or "0.462")
_WP_CENTER = float(os.getenv("WINPROB_CENTER", "0.491") or "0.491")
_WP_CLAMP_LO, _WP_CLAMP_HI = 0.03, 0.97


def decompress_win_prob(model_wp):
    """Put the model's win probability back on the market's scale.

    Returns the input unchanged when disabled or not a number, so every caller
    can apply it unconditionally.
    """
    if not WINPROB_DECOMPRESS or not isinstance(model_wp, (int, float)):
        return model_wp
    if _WP_SLOPE <= 0:
        return model_wp
    out = 0.5 + (float(model_wp) - _WP_CENTER) / _WP_SLOPE
    return max(_WP_CLAMP_LO, min(_WP_CLAMP_HI, out))


def _estimate_win_prob(p_stats: dict, o_stats: dict,
                       p_rank: int = None, o_rank: int = None,
                       p_form: list = None, o_form: list = None,
                       detail: dict = None) -> tuple:
    """
    Estimate (p_win_prob_pct, o_win_prob_pct, gap_pct) using surface win rate,
    ranking (if available), and recent form (last-10 W/L).

    Key design choice: comparing win rates against *all* opponents understates
    the head-to-head gap (a top-10 player who only plays top-20 opponents has
    a similar overall win rate to a #50 player who plays #100s). To compensate
    we use steep difference-based shares rather than pure ratio shares:
        share = 50 + (p_metric - o_metric) × k  (clamped)

    Component weights when both rankings present:
        surface win rate  : 35%   (k = 1.5)
        ranking advantage : 55%   (k = 18 on log10 scale)
        recent form       : 10%   (k = 0.6)
    Falls back to higher win-rate weight when rank is missing.
    """
    import math

    def _surf_n(stats: dict) -> float:
        return stats.get("surface_matches") or stats.get("matches_played") or 0

    # ── Win rate: all-surface base + a CAPPED surface adjustment ──
    # Overall win rate is the reliable signal. A surface specialist (Golubic on
    # grass) gets a bonus, but it's capped (±8pp) and scaled by sample size so a
    # 90%-on-9-matches surface record can't dominate the estimate.
    def _eff_wr(stats: dict) -> float:
        ov = stats.get("overall_win_rate")
        sf = stats.get("win_rate")
        base = ov if ov is not None else (sf if sf is not None else 50.0)
        if sf is not None and ov is not None:
            w = min(1.0, _surf_n(stats) / 15.0)
            base += max(-8.0, min(8.0, (sf - ov) * w))
        return base

    # ── Serve + return dominance (all-surface — less noisy than thin surface) ──
    def _dominance(s: dict):
        s1 = _safe(s.get("overall_first_serve_pts_won"),  _safe(s.get("first_serve_pts_won"),  68.0))
        s2 = _safe(s.get("overall_second_serve_pts_won"), _safe(s.get("second_serve_pts_won"), 50.0))
        r1 = _safe(s.get("overall_return_first_serve_pts_won"),  _safe(s.get("return_first_serve_pts_won"),  32.0))
        r2 = _safe(s.get("overall_return_second_serve_pts_won"), _safe(s.get("return_second_serve_pts_won"), 52.0))
        return (s1 + s2) / 2.0 + (r1 + r2) / 2.0

    # ── Strength-of-schedule: tier gap (ATP 3 / Challenger 2 / ITF 1) ──
    # Stats earned vs a weak field are worth less. Adds directly to the win-rate
    # and dominance gaps. Zero effect when both players play the same tier
    # (Sinner/Sonego, Golubic/Navarro) — only bites cross-tier matchups.
    sos = (p_stats.get("competition_level") or 2.5) - (o_stats.get("competition_level") or 2.5)

    wr_diff  = (_eff_wr(p_stats) - _eff_wr(o_stats)) + sos * 26.0
    wr_share = max(5.0, min(95.0, 50.0 + wr_diff * 1.2))

    dom_diff  = (_dominance(p_stats) - _dominance(o_stats)) + sos * 18.0
    dom_share = max(5.0, min(95.0, 50.0 + dom_diff * 1.4))

    have_rank = p_rank and o_rank and p_rank > 0 and o_rank > 0
    components = []

    if have_rank:
        rank_diff = math.log10(o_rank) - math.log10(p_rank)
        rank_share = max(5.0, min(95.0, 50.0 + rank_diff * 18.0))
        components.append((rank_share, 0.40))
        components.append((wr_share,   0.25))
        components.append((dom_share,  0.25))
    else:
        # No ranking — split between win rate and serve/return dominance so a
        # single thin-sample surface win rate can't dominate the estimate.
        components.append((wr_share,   0.50))
        components.append((dom_share,  0.50))

    # ── Component 3: recent form (last-10 W/L list) ──
    def _form_pct(form):
        if not form:
            return None
        wins = sum(1 for m in form if (m.get("won") if isinstance(m, dict) else m))
        n = len(form)
        return (wins / n) * 100.0 if n > 0 else None

    p_form_pct = _form_pct(p_form)
    o_form_pct = _form_pct(o_form)
    if p_form_pct is not None and o_form_pct is not None:
        form_share = 50.0 + (p_form_pct - o_form_pct) * 0.6
        form_share = max(20.0, min(80.0, form_share))
        components.append((form_share, 0.10))

    total_w = sum(w for _, w in components)
    p_prob = sum(share * w for share, w in components) / total_w if total_w > 0 else 50.0
    p_prob = max(5.0, min(95.0, p_prob))

    # ── Surface-affinity differential ────────────────────────────────────────
    # Everything above measures LEVEL. This asks who the surface favours, and
    # only ever makes the matchup TIGHTER: when the underdog is on their best
    # surface against a favourite on their worst, the level gap overstates the
    # real gap. The favourite always stays the favourite (SURFACE_AFFINITY_MIN_KEEP),
    # and an affinity edge for the FAVOURITE is deliberately ignored — widening a
    # gap on this signal would compound the level estimate rather than correct it.
    p_aff, o_aff = surface_affinity(p_stats), surface_affinity(o_stats)
    aff_gap = shift = 0.0
    if p_aff is not None and o_aff is not None:
        aff_gap = p_aff - o_aff
        gap0 = abs(p_prob - (100.0 - p_prob))
        # The underdog is whoever sits below 50. Only narrow when the affinity
        # gap points THEIR way.
        under_is_p = p_prob < 50.0
        under_aff_gap = aff_gap if under_is_p else -aff_gap
        if under_aff_gap >= SURFACE_AFFINITY_MIN_GAP and gap0 > SURFACE_AFFINITY_MIN_KEEP:
            shift = min(SURFACE_AFFINITY_MAX_SHIFT, under_aff_gap * SURFACE_AFFINITY_K)
            shift = min(shift, gap0 - SURFACE_AFFINITY_MIN_KEEP)  # keep the favourite ahead
            # Narrowing the GAP by `shift` moves each side by half of it.
            p_prob += (shift / 2.0) if under_is_p else -(shift / 2.0)
            p_prob = max(5.0, min(95.0, p_prob))

    o_prob = 100.0 - p_prob
    gap = abs(p_prob - o_prob)
    if detail is not None:
        detail.update({"p_affinity": p_aff, "o_affinity": o_aff,
                       "affinity_gap": aff_gap, "affinity_shift": shift})
    # OLD-vs-NEW comparison (temporary — remove after 2026-07-22). The held-out
    # baseline replaced the diluted overall_* one; logging both for a week shows
    # how often the correction changes the picture, and whether the 3.0 trigger
    # threshold still makes sense once affinities are measured honestly rather
    # than shrunk toward zero by their own surface.
    p_old, o_old = surface_affinity(p_stats, held_out=False), surface_affinity(o_stats, held_out=False)
    _fmt = lambda v: ("%+.1f" % v) if isinstance(v, (int, float)) else "n/a"
    _gap_old = (p_old - o_old) if (p_old is not None and o_old is not None) else None
    logger.info(
        "SURFACE_AFFINITY | NEW(held-out) p=%s o=%s gap=%s | OLD(diluted) p=%s o=%s "
        "gap=%s | fires=%s shift=%.1fpp -> win_prob %.1f/%.1f (gap %.1f)%s",
        _fmt(p_aff), _fmt(o_aff), _fmt(aff_gap if (p_aff is not None and o_aff is not None) else None),
        _fmt(p_old), _fmt(o_old), _fmt(_gap_old),
        bool(shift), shift, p_prob, o_prob, gap,
        "" if shift else " — no shift (affinity unmeasurable, gap favours the "
                         "favourite, gap below the %.0f threshold, or match already even)"
                         % SURFACE_AFFINITY_MIN_GAP,
    )
    return p_prob, o_prob, gap


def _expected_sets_from_gap(win_prob_gap: float, is_bo5: bool) -> tuple:
    """
    Map a win-probability gap to (expected_sets, competitiveness_label).
    """
    # ── FORMAT CEILINGS ARE MATHEMATICAL, NOT TUNABLE ────────────────────────
    # BO3: exp_sets = 2 + P(3 sets), and P(3 sets) = 2q(1-q) which MAXES at 0.5
    #      (q = per-set win prob = 0.5). So exp_sets <= 2.5. ALWAYS.
    # BO5: at q=0.5, P(3-0)=0.250 -> 3 sets, P(3-1)=0.375 -> 4, P(3-2)=0.375 -> 5,
    #      giving E[sets] = 4.125. So exp_sets <= 4.125. ALWAYS.
    #
    # The even-matchup values were 2.6 and 4.4 — both ABOVE their format's
    # mathematical ceiling, i.e. claiming more sets than the format can produce
    # even between two coin-flip players. 2.6 implies P(3 sets)=60%; the maximum
    # is 50% and the measured rate across 409 WTA matches is 32.8%.
    #
    # Surfaced by a 24.1 total-games projection: 9.25 gps x 2.60 = 24.05. The real
    # expectation for an even WTA match is 0.5*18.0 + 0.5*28.25 = 23.1 — which is
    # exactly 9.25 x 2.50. The error predates the games_per_set fit; raising gps
    # to its correct level simply made it visible.
    if is_bo5:
        if win_prob_gap > 40:
            return 3.3, "Heavy favorite"
        if win_prob_gap > 25:
            return 3.7, "Clear favorite"
        if win_prob_gap > 10:
            return 4.0, "Slight favorite"
        return 4.1, "Even matchup"        # was 4.4 — above the 4.125 ceiling
    else:
        if win_prob_gap > 40:
            return 2.1, "Heavy favorite"
        if win_prob_gap > 25:
            return 2.3, "Clear favorite"
        if win_prob_gap > 10:
            return 2.45, "Slight favorite"
        return 2.5, "Even matchup"        # was 2.6 — above the 2.5 ceiling


def _per_set_scale(tour: str, expected_sets: float) -> float:
    """
    Conversion factor that turns a per-match stat (from historical Sofascore
    data, which mixes BO3 and BO5 matches) into the projected per-match stat
    for *this* match given its expected length.

        per_set      = per_match_stat / avg_historical_sets[tour]
        projected    = per_set * expected_sets
                     = per_match_stat * (expected_sets / avg_historical_sets[tour])
    """
    avg = _AVG_HISTORICAL_SETS.get(tour, 2.45)
    if avg <= 0:
        return 1.0
    return expected_sets / avg


def _expected_sets(tour: str, court: str, p1_wr: float = 50.0, p2_wr: float = 50.0,
                   p1_stats: dict = None, p2_stats: dict = None,
                   p1_rank: int = None, p2_rank: int = None,
                   p1_form: list = None, p2_form: list = None) -> float:
    """
    Backwards-compatible wrapper. Returns just the expected sets value so
    existing callers (notably project_total_games) keep working. When stats
    dicts are provided the win-prob estimator is used; otherwise we fall back
    to comparing raw win rates directly.
    """
    is_bo5 = _is_bo5_match(tour, court)

    if p1_stats is not None and p2_stats is not None:
        _, _, gap = _estimate_win_prob(
            p1_stats, p2_stats, p1_rank, p2_rank, p1_form, p2_form,
        )
    else:
        # Fallback: treat win-rate share as a proxy for win prob
        total = p1_wr + p2_wr
        share = (p1_wr / total * 100.0) if total > 0 else 50.0
        gap = abs(share - (100.0 - share))

    exp_sets, _ = _expected_sets_from_gap(gap, is_bo5)
    return exp_sets


# ══════════════════════════════════════════════════════════════════════════════
# PTGW SCENARIO-MIXTURE MODEL  (FREEZE exception — see FREEZE_LOG.md)
# ──────────────────────────────────────────────────────────────────────────────
# The old PTGW chain projected a single MEAN and graded it vs the line with EVR.
# PTGW is BIMODAL — a straight-set loss lands ~6-9 games, ANY other outcome lands
# ~12-17 — so the mean sits in a valley the distribution rarely occupies, and a
# "fat edge on the mean" is a disguised moneyline bet. We now model the four match
# scenarios explicitly and compute P(over the line) as a probability mixture.
#
# Constants below are EMPIRICAL, fit from 2,028 real Sofascore matches (ATP n=995
# BO3, WTA n=941 BO3) — the same per-match source the games_per_set fit used, and
# the fit method is recorded in scratchpad/fit_ptgw_scenarios.py. Sackmann (the
# spec's stated source) is dead (repos 404 / loader disabled) so this is the
# forced substitute, approved by Shawn. Each entry: per-tour BO3 3-set base rates
# and per-scenario (player games-won) mean & sd.
#   S1 win-in-straights · S2 win-in-decider · S3 lose-in-decider · S4 lose-straights
_PTGW_SCEN_FIT = {
    # p3 REFIT 2026-09-03 from 7,160 ATP and 12,556 WTA best-of-three
    # player-observations (five seasons, slams + Masters/WTA1000, retirements
    # excluded). Measured at an EVEN matchup, where the two legs are the same
    # number — the asymmetry belongs to the gap term, not the base:
    #
    #        P(3|WIN) / P(3|LOSE) at even        was            overall P(3)
    #   ATP        0.378 / 0.375            0.429 / 0.379          0.369
    #   WTA        0.384 / 0.383            0.316 / 0.393          0.353
    #
    # WTA's p3_win was 0.068 LOW, which under-counted three-set wins and so
    # under-counted games and breaks for every WTA winner.
    #
    # The gap SLOPE is deliberately unchanged (see _PTGW_GAP_K) — a rank-gap fit
    # of it is biased toward zero and disagrees with what elite favourites
    # actually do.
    "ATP": {"p3_win": 0.377, "p3_lose": 0.377,
            "hold_k": -0.083, "gap_k_hold": -0.66, "ref_gap": 0.059,
            "scen": {"S1": (12.53, 0.63), "S2": (16.49, 1.70),
                     "S3": (13.74, 2.36), "S4": (7.15, 2.31)}},
    "WTA": {"p3_win": 0.384, "p3_lose": 0.384,
            "hold_k": -0.083, "gap_k_hold": -0.66, "ref_gap": 0.059,
            "scen": {"S1": (12.36, 0.55), "S2": (15.88, 1.68),
                     "S3": (12.74, 2.31), "S4": (5.99, 2.39)}},
}
# REFIT 2026-09-02 from 7,516 WTA and 4,381 ATP completed best-of-three matches —
# five seasons of the four slams (women only; the men's slams are BO5 and belong
# to _PTGW_SCEN_BO5) plus the WTA 1000 / ATP Masters hard- and clay-court events.
# Retirements and walkovers are EXCLUDED and every counted set must be a legal
# completed set (6-x with x<=4, 7-5, or 7-6); without those two filters a
# retirement enters as a "straight-sets win" with the loser on 3-4 games, which
# biases the loser cells DOWN and manufactures exactly the error described below.
#
# WHY: the previous values compressed the games MARGIN on both tours. The winner
# cells were close to right, but the LOSER cells (S4 on both tours, S3 on WTA)
# sat ~0.3 games too high, so every scenario's margin came out short:
#
#   straight-sets margin   WTA  measured 6.38  was 5.99   (+0.39)
#                          ATP  measured 5.38  was 4.99   (+0.39)
#   three-set margin       WTA  measured 3.14  was 2.84   (+0.30)
#                          ATP  measured 2.75  was 3.64   (-0.89)
#
# The margin is what Fantasy Score is built on (FS = 10 + games margin + 3*set
# margin + 0.5*(aces - DF)), so a WTA favourite's straight-sets FS was ~0.4 low
# on the games term alone. That is REAL but SMALL -- it does not close the ~3
# point gap to a typical book Fantasy Score line, which is a separate finding:
# across 1,398 matches by the actual WTA top 10, only 4.6% of their matches
# cleared FS 25, and even CONDITIONAL on a straight-sets win only 19.3% cleared
# 24. The book prices near the modal blowout; the mixture projects the mean.
#
# Standard errors are 0.008-0.06 games, so these cells are pinned far tighter
# than the corrections themselves (5-14 se). p3_win / p3_lose are NOT refit here
# -- they are conditional on the player's win probability and an unconditional
# three-set share cannot identify them. The measured shares (WTA 34.9%, ATP
# 36.7%) do bracket the fitted pairs, so they are left alone.
# FITTED 2026-09-02 from 2,474 real ATP Grand Slam main-draw best-of-five
# matches — five seasons each of the Australian Open, Roland Garros, Wimbledon
# and the US Open, giving 4,948 player-observations. This replaces the "BO5 SANE
# FALLBACK" that preceded it, which was the BO3 shape scaled to the five-set
# structure because the then-available sample (ATP n=92) was too thin to fit.
# The whole US Open ran on those unfitted numbers.
#
# What the fit changed, against the old fallback values:
#   S1 18.62 (was 18.6)  mean was already right; sd 0.85 vs 1.4 — the old spread
#                        was 65% too wide. Winning three sets is tightly bounded:
#                        the floor is 18 and only tiebreak sets push above it.
#   S2 24.12 (was 26.0)  1.88 too high
#   S3 19.44 (was 20.5)  1.06 too high, and sd 4.49 vs 3.6 — losing a long match
#                        is the most variable outcome in the sport, not the least
#   S4 10.04 (was 11.2)  1.16 too high
#
# Three of four scenario means were over-stated, so every BO5 games-won
# projection carried an upward bias before this.
#
# p3_win / p3_lose are LEFT AS THEY WERE, deliberately. Unconditionally the data
# gives 0.558 for both (1,381 of 2,474 matches went past the minimum), which
# confirms p3_win = 0.55 almost exactly. p3_lose = 0.45 is not the unconditional
# rate — it encodes the modelled asymmetry that a favourite who loses tends to
# lose closer, and the raw counts cannot distinguish it because every long match
# contributes one S2 and one S3 by construction. Fitting that needs conditioning
# on win probability, which this sample was not cut for.
_PTGW_SCEN_BO5 = {
    # p3 REFIT 2026-09-03 (was 0.55 / 0.45). Measured on 4,240 player-observations
    # from five seasons of ATP Grand Slam best-of-five (retirements excluded).
    # "3 sets" here means "went past the minimum" — four or five sets.
    #
    # Overall P(4+ sets) = 0.568, so the old pair averaged 0.50 and ran ~7 points
    # low. More important, the old pair was ASYMMETRIC at an even matchup (0.55
    # vs 0.45) when the data says the two are the same number there:
    #
    #   rank advantage        P(4+|WIN)   P(4+|LOSE)   games when losing
    #   underdog by 100+        0.712       0.491          14.18
    #   even (+/-30)            0.591       0.592          15.80
    #   favourite by 100-300    0.500       0.738          17.93
    #
    # The asymmetry belongs entirely to the win-prob gap term below, not to the
    # base: a favourite who loses was in a battle (0.738), an underdog who loses
    # usually did not extend it (0.491), and at parity both sit at 0.59.
    #
    # This is what produced Schoolkate UNDER 15.5 at proj 5 on 9/3 (he won 18).
    # The chain gave him p3_lose = 0.32 against a measured 0.491 for his bucket,
    # putting ~50% of the weight on S4 (lose in straights, 10.04 games) when it
    # belonged on S3 (lose in four or five, 19.44).
    #
    # NOTE: p3 is shared machinery — _scenario_p3 feeds PTGW, Fantasy Score and
    # Break Points, so this moves all three. That is intended (they must not
    # disagree about how long the same match runs), but it is a wide change.
    # The BO3 table is NOT refit here; this sample is best-of-five only.
    "p3_win": 0.59, "p3_lose": 0.59,
    "hold_k": -0.675, "gap_k_hold": -0.45, "ref_gap": 0.054,
    "scen": {"S1": (18.62, 0.85), "S2": (24.12, 2.81),
             "S3": (19.44, 4.49), "S4": (10.04, 2.99)},
}
# Win-prob modulation of the 3-set split: a more dominant favourite wins in
# straights more often (lower P(3|win)) and, on the rare loss, loses closer
# (higher P(3|lose)). Light linear overlay on the empirical base, clamped. This is
# the only MODELLED (non-fit) layer; the base rates and games distributions are data.
# LEFT AT 0.60 (2026-09-03). A rank-gap fit of this slope returned ~0.43 (BO5)
# and ~0.18 (BO3), and BOTH are biased toward zero: rank advantage is a poor
# proxy for win probability at the extremes, where it compresses. A 300-place
# edge is not a 95% favourite, so bucketing on it flattens the true curve.
#
# The check that exposed it: WTA elite favourites. Sabalenka has 116 straight-set
# wins in 166 matches, so at roughly an 80% match-win rate she wins in straights
# ~87% of the time she wins — P(3|win) ~= 0.13. At p_sel 0.85 the fitted 0.18
# gives 0.321 (68% straights) while 0.60 gives 0.174 (83%), which is the number
# that matches reality.
#
# The BASES are unaffected — those were measured at EVEN matchups, the one place
# rank gap is a sound stand-in for win probability, and they are what changed.
_PTGW_GAP_K = 0.60
_PTGW_P3_MIN, _PTGW_P3_MAX = 0.12, 0.62
# Breakability overlay on the 3-set split (2026-07-25). The win-prob gap is NOT the
# only driver of match length: two good-serve/BAD-return players can't break each
# other, so sets grind to tiebreaks that SPLIT — the match goes long / to a decider
# far more than the gap implies; two free BREAKERS end sets decisively. `mean_hold`
# (average service-hold fraction of the two players) captures it — above the tour
# reference LIFTS p3 (more deciders), below TRIMS it. Bounded, clamped, and centred
# so an average-hold match is UNCHANGED (prior calibration preserved for the bulk of
# matchups; only the serve/return extremes move). Match length is a MATCH property,
# so this lives in ONE place and PTGW / FS / BP all draw from it — they cannot
# disagree on how long the same match runs.
_P3_HOLD_REF = {"ATP": 0.80, "WTA": 0.68}   # tour-average service-hold fraction
# REFIT 2026-09-03. Was +1.0 — the WRONG SIGN as well as the wrong size.
#
# The old rationale was "two free breakers end sets decisively", so a low-hold
# match was made SHORTER. Measured on 3,684 matches with leave-one-out hold
# priors for both players (not a rank proxy, so these are not compressed), the
# reverse is true in best-of-five, and best-of-three is nearly flat:
#
#   BO5 symmetric   P(decider)  28.1% @ 0.75 hold -> 20.0% @ 0.87   slope -0.675
#   BO3 symmetric   P(decider)  40.0% @ 0.69      -> 38.5% @ 0.87   slope -0.083
#
# Higher holds mean FEWER deciders, not more. Svrcina/Darderi (combined hold
# 70.2% against the 0.80 ATP reference) had ~10 points cut from their decider
# probability by the old sign, on a match that went five sets.
#
# ASYMMETRY IS A SEPARATE AXIS and was missing entirely. mean_hold averages the
# two players, so 70/70 and 85/55 read identically — one a grind, one a blowout.
# Measured, the hold GAP moves decider rate harder than the level does:
#
#   BO3  symmetric ~38.7%  vs  asymmetric ~33.4%   slope -0.66 per unit gap
#   BO5  symmetric ~24.0%  vs  asymmetric ~20.4%   slope -0.45 per unit gap
#
# Both coefficients live in the fit dicts (hold_k / gap_k_hold / ref_gap) so
# best-of-three and best-of-five can differ; these stay as the fallbacks.
_P3_HOLD_K = -0.083                         # p3 sensitivity to hold LEVEL (BO3 default)
_P3_GAP_HOLD_K = -0.66                      # p3 sensitivity to hold ASYMMETRY (BO3 default)
_P3_REF_GAP = 0.059                         # median hold gap the asymmetry term centres on
_P3_HOLD_ADJ_MAX = 0.12                     # bound on the combined breakability shift


# ── P(3 sets) FROM THE PROJECTED MATCH TOTAL ─────────────────────────────────
# A BO3 match length IS a statement about set count, and until 2026-08-06 nothing
# in the model used it: p3 came from the win-prob gap and hold alone, so a heavy
# favourite projected for a 17-game blowout carried the SAME decider probability
# as an even matchup projected for 25.
#
# The physical partition for COMPLETED matches (enumerating every legal set score
# — 6-0/6-1/6-2/6-3/6-4/7-5/7-6, i.e. 6,7,8,9,10,12,13 games):
#     12-17 games  straight sets    (a completed 3-setter needs 6-0 0-6 6-0 = 18;
#                                    the decider still has to be played and won)
#     18-26 games  either possible  (18 is 6-4 6-2 as readily as a short 3-setter)
#     27+   games  three sets ONLY  (2 sets cannot exceed 7-6 7-6 = 26)
# NOT an absolute floor: a RETIREMENT ends a decider early and can land a 3-set
# match under 18. Measured at 1 of 379 three-setters (0.3%) — e.g. 6-2 1-6 0-2 ret.
# Rare enough to leave to the fit rather than special-case, and retirements are
# voided by the resolver anyway.
#
# Measured on 3,347 deduped real BO3 matches (Grand Slams excluded), P(3 sets) by
# realized total is far sharper than that partition alone implies: 0.4% at 0-17,
# 0.6% at 20-21, 7.3% at 22-23, 50.9% at 24-25, 93.1% at 26+ — because a 3-setter
# inside 18-23 games needs very lopsided sets and is rare.
#
# The model consumes an EXPECTED total, not a realized one, so a conditional
# lookup would be the wrong instrument. Inverting the law of total expectation is
# the right one:  E[total] = (1-p3)*m2 + p3*m3  =>  p3 = (E[total] - m2)/(m3 - m2)
# where m2/m3 are the measured mean totals of 2-set and 3-set matches.
#
# Fitted per tour AND level 2026-08-06 (n shown); challenger = comp_tier < 2.5.
_P3_MATCH_TOTALS = {
    ("ATP", "main"):  (19.81, 30.55),   # n=1405 (884 two-set / 515 three-set)
    ("ATP", "chall"): (18.86, 30.25),   # n= 399 (253 / 145)
    ("WTA", "main"):  (18.22, 28.53),   # n=1222 (774 / 434)
    ("WTA", "chall"): (18.47, 28.53),   # n= 155 ( 96 /  58) — thinnest segment
}


def _match_level(player_stats: dict, opponent_stats: dict) -> str:
    """"main" or "chall" for the total->p3 mapping, from the two players' mean
    competition tier (_comp_tier_mean, injected in main.py — NOT the
    competition_level key, which feeds a separate dormant SoS term).
    2.5 is the same main/challenger boundary constants.py uses.
    Averaging both sides describes the MATCH rather than either player; missing
    data returns "main", the larger and better-fitted segment."""
    lv = [s.get("_comp_tier_mean") for s in (player_stats or {}, opponent_stats or {})
          if isinstance((s or {}).get("_comp_tier_mean"), (int, float))]
    if not lv:
        return "main"
    return "main" if (sum(lv) / len(lv)) >= 2.5 else "chall"


def p3_from_match_total(games_combined, tour="ATP", level="main"):
    """Unconditional P(3 sets) implied by a projected match total. None when the
    total is missing or the segment is unfitted, so callers degrade to the
    gap-and-hold construction rather than to a guess."""
    if not isinstance(games_combined, (int, float)) or games_combined <= 0:
        return None
    m2, m3 = _P3_MATCH_TOTALS.get((tour, level), (None, None))
    if m2 is None or m3 <= m2:
        return None
    return max(0.0, min(1.0, (games_combined - m2) / (m3 - m2)))


def _scenario_p3(p_sel, fit, mean_hold=None, tour="ATP",
                 games_combined=None, level="main", hold_gap=None):
    """Shared 3-set-probability construction for ALL scenario mixtures (PTGW/FS/BP).
    Returns (p3_win, p3_lose) = P(match reaches a decider | win / | lose). p3 falls
    as the win-prob gap grows; when `mean_hold` is supplied it is lifted for low-
    breakability matches (both hold → long tiebreak sets → more deciders) and trimmed
    for high-breakability ones. Both stay inside the [p3_min, p3_max] clamp.

    When `games_combined` is supplied the projected match LENGTH sets the overall
    LEVEL of p3 (see _P3_MATCH_TOTALS), while the gap/hold construction above keeps
    its SHAPE — the win-vs-lose split. Both legs are rescaled by a single factor so
    their probability-weighted mean equals the total-implied p3, which leaves the
    ratio between them untouched. Omitting it preserves the pre-2026-08-06
    behaviour exactly, so this is opt-in per caller."""
    gap = p_sel - 0.5
    p3_win = fit["p3_win"] - _PTGW_GAP_K * gap
    p3_lose = fit["p3_lose"] + _PTGW_GAP_K * gap
    # Breakability: hold LEVEL and hold ASYMMETRY are independent axes and both
    # shorten or lengthen a match. See _P3_HOLD_K for the measurements.
    _adj = 0.0
    if isinstance(mean_hold, (int, float)):
        dom = mean_hold - _P3_HOLD_REF.get(tour, 0.75)
        _adj += fit.get("hold_k", _P3_HOLD_K) * dom
    if isinstance(hold_gap, (int, float)):
        _adj += fit.get("gap_k_hold", _P3_GAP_HOLD_K) * (
            abs(hold_gap) - fit.get("ref_gap", _P3_REF_GAP))
    if _adj:
        _adj = max(-_P3_HOLD_ADJ_MAX, min(_P3_HOLD_ADJ_MAX, _adj))
        p3_win += _adj
        p3_lose += _adj

    _p3_total = p3_from_match_total(games_combined, tour, level)
    if _p3_total is not None:
        # Weighted mean of the two legs is the unconditional P(3 sets).
        _implied = p_sel * p3_win + (1.0 - p_sel) * p3_lose
        if _implied > 1e-6:
            _k = _p3_total / _implied
            p3_win *= _k
            p3_lose *= _k

    p3_win = max(_PTGW_P3_MIN, min(_PTGW_P3_MAX, p3_win))
    p3_lose = max(_PTGW_P3_MIN, min(_PTGW_P3_MAX, p3_lose))
    return p3_win, p3_lose


def _norm_sf(x, mu, sd):
    """P(value > x) for a Normal(mu, sd), via the erf survival function. Games are
    integers and the line is always X.5, so no continuity correction is needed."""
    if sd is None or sd <= 0:
        return 1.0 if mu > x else 0.0
    return 0.5 * math.erfc((x - mu) / (sd * _SQRT2))


_SQRT2 = 2.0 ** 0.5


def _count_sf(x, mu, sd):
    """P(count > x) for a NON-NEGATIVE INTEGER count with this mean and sd.

    WHY NOT _norm_sf. The docstring above is right that a X.5 line needs no
    continuity correction, and wrong that this makes a Normal adequate. A Normal
    is SYMMETRIC, so it asserts mean == median. A break count is right-skewed and
    floored at zero, so its median sits BELOW its mean and P(X >= k) near the
    mean is genuinely lower than the Normal says. It also spends probability on
    impossible values — at the fitted ATP scenario shapes:

        S1 win in 2   mu 2.76 sd 1.36    2.1% of mass below zero
        S2 win in 3   mu 3.31 sd 1.71    2.6%
        S3 lose in 3  mu 1.66 sd 1.42   12.1%
        S4 lose in 2  mu 0.64 sd 0.97   25.5%

    That mass belongs at 0 and 1. Leaving it below zero inflates P(over), and it
    does so WORST in the losing scenarios — exactly the matchups where the model
    should be leaning UNDER. Measured at a 1.5 line: S3 0.545 -> 0.474 (-7.1 pp),
    S4 0.188 -> 0.151 (-3.7 pp), while the winning scenarios move +0.0 and
    +0.5 pp. It only changes the answer where the Normal was wrong.

    Matching the fitted (mu, sd) to a discrete law by dispersion keeps the LEVEL
    untouched — the implied mean reproduces mu to within 1e-3 for every fitted
    scenario — and fixes only the shape:

        var > mu   negative binomial (overdispersed; the loss scenarios)
        var ~ mu   Poisson
        var < mu   binomial (underdispersed; the win scenarios)

    Not applied to Fantasy Score, which is a genuinely continuous score and for
    which the Normal is the right family. Player Total Games Won IS a count and
    has the same defect, but it is in shadow mid-rebuild and its scenario means
    are far from zero, so it is left for that rebuild rather than changed under
    it.
    """
    try:
        mu = max(1e-6, float(mu))
        var = max(1e-9, float(sd) ** 2) if sd else mu
        k = int(math.floor(x)) + 1            # X > 1.5  ->  X >= 2
        if k <= 0:
            return 1.0
        if var > mu * 1.05:                   # negative binomial
            r = mu * mu / (var - mu)
            p = mu / var
            pm = math.exp(r * math.log(p))
            s = pm
            for i in range(1, k):
                pm *= (r + i - 1) / i * (1.0 - p)
                s += pm
            return max(0.0, min(1.0, 1.0 - s))
        if var < mu * 0.95:                   # binomial
            pp = 1.0 - var / mu
            n = max(1, int(round(mu / pp)))
            pp = min(0.999, mu / n)
            pm = (1.0 - pp) ** n
            s = pm
            for i in range(1, k):
                if i > n:
                    break
                pm *= (n - i + 1) / i * pp / (1.0 - pp)
                s += pm
            return max(0.0, min(1.0, 1.0 - s))
        pm = math.exp(-mu)                    # Poisson
        s = pm
        for i in range(1, k):
            pm *= mu / i
            s += pm
        return max(0.0, min(1.0, 1.0 - s))
    except Exception:  # noqa: BLE001 — a projection must never fail on this
        return _norm_sf(x, mu, sd)


# Sanity clamp on the match-length scale.
#
# THE LOW BOUND WAS 0.70 AND IT WAS BINDING ON EVERY BLOWOUT. The shortest
# possible BO3 is 6-0 6-0 = 12 games, which against a ~22.3-game population
# total is a scale of 0.54 — so 0.70 made a 13-game rout mathematically
# indistinguishable from a 15-game match, and the loser's mean could never fall
# below 4.4 games however lopsided the match.
#
# Oleksandra Oliynykova vs Mirra Andreeva, 2026-08-16: projected 10 games won
# against a 5.5 line at 76%, actual 1 (6-1 6-0). The model had her correctly at
# roughly an 8% underdog; the damage came from the length side.
#
# The floor is now 0.50, which spans the full physical range. Lowering it is
# safe because the WINNER FLOOR is what protects the winning scenarios — S1/S2
# are already held at >= 12 games regardless of scale, so the low bound was
# never doing that job. All it did was stop losing scenarios from shrinking.
_PTGW_SCALE_LO, _PTGW_SCALE_HI = 0.50, 1.30

# ── MATCH LENGTH NO LONGER RESCALES THE SCENARIO MEANS (2026-09-03) ──────────
# The dependency between Total Games and Player Total Games Won ran the wrong
# way, and it produced impossible projections for heavy underdogs: Schoolkate
# UNDER 15.5 at proj 5, Sweeny UNDER 10.5 at proj 3.
#
# The WINNER'S games are nearly deterministic and the LOSER'S carry the
# variance. This fit says so itself -- in BO5 the straight-sets winner is
# 18.62 +/- 0.85 while the loser is 10.04 +/- 2.99, three and a half times the
# spread. So total = winner + loser is approximately 18.6 + loser: the match
# total and the loser's games carry THE SAME INFORMATION.
#
# Deriving the loser from the total therefore estimates the thing we already
# know (the winner, +/-0.85) and backs out the thing we do not (the loser,
# +/-2.99) by subtraction. Because the winner is pinned at its floor it can
# absorb nothing, so 100% of any error in the length estimate lands on the
# loser, amplified ~3x: for Schoolkate, games_combined 28 -> 24 (a 14% change)
# moved the projection 7.7 -> 3.5 (55%).
#
# It was fed a bad number too. Standalone Total Games projected 33.2 for that
# match; re-running the length model with the PTGW win probability forced in
# returned 22.4 -- below almost every real best-of-five, where a straight-sets
# rout averages 28.66 (winner 18.62 + loser 10.04). 22.4 minus a pinned 18
# leaves 4.4.
#
# Match length still enters, through the SCENARIO PROBABILITIES: _scenario_p3
# already uses mean_hold and games_combined to make a decider more or less
# likely. That is the honest channel and it is untouched. Rescaling the
# per-scenario MEANS on top of it charged the model for the same shortening
# twice -- which the comment at the _implied_total block already identified,
# and tried to fix by changing the denominator rather than by removing the
# second charge.
#
# With the rescale off, scale == 1.0 reproduces the fitted table exactly
# (BO5 S4 = 28.66 - 18.62 = 10.04; ATP BO3 S4 = 19.68 - 12.53 = 7.15), so the
# projection falls back on the fit plus the opponent-adjusted hold/break rates.
# Set PTGW_LENGTH_RESCALE=1 to restore the old behaviour.
PTGW_LENGTH_RESCALE = (os.getenv("PTGW_LENGTH_RESCALE", "0") or "0").strip() in ("1", "true", "True")


def _ptgw_base_pop(tour="ATP", is_bo5=False) -> float:
    """Population-average MATCH total (both players' games) implied by the fit.

    Computed from the buckets themselves at a neutral p_sel=0.5 rather than
    hardcoded — a hardcoded constant that drifts from its own fit is exactly the
    defect that made _BP_BASE_POP scale every break projection down by 11%.
    At p_sel=0.5 the two sides are symmetric, so the match total is 2x the
    per-player mean.
    """
    fit = _PTGW_SCEN_BO5 if is_bo5 else _PTGW_SCEN_FIT.get(tour, _PTGW_SCEN_FIT["ATP"])
    p3w, p3l = _scenario_p3(0.5, fit, tour=tour)
    p = {"S1": 0.5 * (1.0 - p3w), "S2": 0.5 * p3w,
         "S3": 0.5 * p3l,          "S4": 0.5 * (1.0 - p3l)}
    per_player = sum(p[s] * fit["scen"][s][0] for s in p)
    return 2.0 * per_player


# PTGW_S1_DISCRETE (FREEZE_LOG 28): price the straight-sets winner's games on
#   their real values {floor, floor+1, floor+2}, moment-matched to the fit.
PTGW_S1_DISCRETE = (os.getenv("PTGW_S1_DISCRETE", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")


def _straight_win_points(mu: float, sd: float, floor: float) -> dict:
    """{games: probability} on floor, floor+1, floor+2, matching the fitted mean
    and sd exactly where that is possible (FREEZE_LOG 28). With d = mu - floor:
    P(+2) = (sd^2 + d^2 - d) / 2, P(+1) = d - 2·P(+2), P(+0) = the rest; clamped
    to a valid law when the moments cannot be met on three points."""
    d = max(0.0, float(mu) - float(floor))
    c = max(0.0, (float(sd) ** 2 + d * d - d) / 2.0)
    b = max(0.0, d - 2.0 * c)
    a = 1.0 - b - c
    if a < 0.0:
        tot = b + c
        b, c, a = (b / tot, c / tot, 0.0) if tot > 0 else (0.0, 0.0, 1.0)
    f = float(floor)
    return {f: a, f + 1.0: b, f + 2.0: c}


# ══════════════════════════════════════════════════════════════════════════════
# THE SCENARIO GAMES MOVE WITH THE MISMATCH  (2026.10.21-margin, FREEZE_LOG 40)
# ──────────────────────────────────────────────────────────────────────────────
# Operator, 2026-10-21, on Machač UNDER 24.5 Fantasy Score (won 6-2 6-0 against
# an 18-year-old): "some lower ranked players are seen as far too good by the
# model than they actually are, causing fantasy score overs that sit around
# 18-20 or even these 'high lines' being looked at improperly".
#
# The win probability was right (0.939; market 0.954, our Elo 0.963). The games
# were not. Every scenario's games came from ONE fitted mean per tour, so a 94%
# favourite's straight-sets win was scored at the tour-average margin — +5.38 on
# the ATP, a 6-4 6-3 — exactly as a coin flip's was. Fantasy Score is built on
# that margin, so heavy favourites projected short (the UNDER on a high line)
# and their opponents long (the OVER on an underdog's 18-20), and Player Total
# Games Won gave a heavy underdog the average loser's 7.15 games in a rout.
#
# MEASURED, NOT ASSUMED. Our own Elo replayed over the whole corpus in time
# order, every match read at the ratings BEFORE its result (no leakage), level
# seeds only; 93,067 completed best-of-three tour and Challenger matches, both
# players with 20+ rated matches, the replay's first year left out:
#
#     ATP straight sets, the WINNER's pre-match q    loser games   margin
#        0.40-0.50                                       7.04        +5.48
#        0.70-0.80                                       6.38        +6.02
#        0.90-0.95                                       5.13        +7.10
#        0.95+                                           4.31        +7.85
#
# Each cell — W2/L2 (winner and loser games in a straight-sets match), W3/L3
# (the same in three sets) — is the pooled table value moved along a fitted
# curve in x = logit(q):  mu = table + b*(x - x0) + c*(x^2 - m2),
# sd = table_sd + d*(x - x0). x0 and m2 are the TOUR-LEVEL population's mean x
# and x^2, the population the table describes (its tour-level means reproduce
# the table to 0.05 games), so an average tour matchup is where it was and
# only the dependence on the mismatch is new. The curvature term is kept only
# where it is significant (> 3 se: the straight-sets loser, and the ATP
# straight-sets winner). Elo is a noisier read of the true probability than
# the market-anchored one the props use, which flattens a fitted slope, so
# this errs toward the old flat table, not past the data.
#
# For the SELECTED player at win probability p, the two sides of one match
# read the same scoreline:
#     S1 own W2(p)     opp L2(p)       S2 own W3(p)     opp L3(p)
#     S3 own L3(1-p)   opp W3(1-p)     S4 own L2(1-p)   opp W2(1-p)
# Best of five keeps the pooled Slam table (that sample was not cut for this).
# PTGW_SCEN_BY_WP=0 restores the flat table everywhere, exactly.
PTGW_SCEN_BY_WP = (os.getenv("PTGW_SCEN_BY_WP", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")

# (b, c, sd_slope, x0, m2) per cell — analysis/scenario_wp/fit_margin_wp2.py,
# recorded in FREEZE_LOG 40.
_SCEN_WP = {
    "ATP": {"W2": (-0.0712, -0.0129, -0.0655, 0.3671, 0.8447),
            "L2": (-0.4195, -0.1122, 0.0569, 0.3671, 0.8447),
            "W3": (0.0819, 0.0, -0.0324, 0.1516, 0.6074),
            "L3": (-0.2936, 0.0, 0.0174, 0.1516, 0.6074)},
    "WTA": {"W2": (-0.0716, 0.0, -0.0859, 0.4416, 0.9131),
            "L2": (-0.4784, -0.0999, 0.0243, 0.4416, 0.9131),
            "W3": (0.0887, 0.0, -0.0604, 0.1736, 0.6232),
            "L3": (-0.3032, 0.0, 0.1036, 0.1736, 0.6232)},
}
_SCEN_CELL = {"W2": "S1", "W3": "S2", "L3": "S3", "L2": "S4"}


def _scen_cell(tour: str, key: str, q: float) -> tuple:
    """(mean, sd) of one side's games in a best-of-three match WON by a player
    whose pre-match win probability was q — see the block above."""
    mu0, sd0 = _PTGW_SCEN_FIT[tour]["scen"][_SCEN_CELL[key]]
    b, c, d_sd, x0, m2 = _SCEN_WP[tour][key]
    q = max(0.02, min(0.98, float(q)))
    x = math.log(q / (1.0 - q))
    return (mu0 + b * (x - x0) + c * (x * x - m2),
            max(0.30, sd0 + d_sd * (x - x0)))


# ── THE LOSER'S GAMES MOVE WITH THE PLAYERS' LEVEL (FREEZE_LOG 65) ───────────
# The win-probability cells (FREEZE_LOG 40) were fitted on every level pooled.
# Measured on 61,000 completed best-of-three matches with both players' 365-day
# levels (src/elo/levels: tour 2, Challenger / WTA 125 1, ITF 0), holdout from
# 2025-07: the WINNER's games are right everywhere; the LOSER's are not. Between
# lower-level players the loser takes fewer games than the pooled cell (ATP
# straight sets: Challenger v Challenger -0.39, ITF v ITF -0.77) and in
# tour-v-tour matches slightly more (+0.15 to +0.23). Tour v Challenger was
# already right (-0.04 WTA), which is why the shift follows the MEAN of the
# two levels, not the loser's alone — that form over-corrected it to +0.23.
#     loser games += b0 + b1*dm + b2*dm*logit(q),  dm = 2 - (L_player+L_opp)/2
# q is the scenario winner's probability. Best of three only (the fit's sample).
SCEN_LEVEL_ADJ = (os.getenv("SCEN_LEVEL_ADJ", "1") or "1").strip().lower() in ("1", "true", "yes", "on")
# Double faults per service game by scenario, against the player's own rate —
# see fantasy_score_mixture (FREEZE_LOG 65).
_DF_SCEN_RATE = {"WTA": {"S1": 0.886, "S2": 0.958, "S3": 1.023, "S4": 1.139},
                 "ATP": {"S1": 0.902, "S2": 0.912, "S3": 1.033, "S4": 1.152}}
_SCEN_LEVEL_BETA = {"ATP": {"2": (0.1304, -0.5450, -0.0073), "3": (0.0210, -0.4400, -0.0013)},
                    "WTA": {"2": (0.1666, -0.2782, -0.0321), "3": (0.1564, -0.2324, -0.0143)}}


def _level_loser_shift(tour, sets, q_winner, levels) -> float:
    lp, lo = levels
    b0, b1, b2 = _SCEN_LEVEL_BETA[tour][sets]
    dm = 2.0 - (float(lp) + float(lo)) / 2.0
    q = max(0.02, min(0.98, float(q_winner)))
    return b0 + b1 * dm + b2 * dm * math.log(q / (1.0 - q))


def scenario_games(p_sel, tour="ATP", match_format="best_of_3", levels=None) -> dict:
    """{scenario: ((own_mu, own_sd), (opp_mu, opp_sd))} for the SELECTED player
    at match-win probability p_sel — the games each side takes in each of the
    four scenarios. ONE source for PTGW, Fantasy Score and the game spread, so
    no two props can read the same match differently.

    `levels` (player, opponent) — the two 365-day levels — moves the loser's
    games by the measured level shift above; None leaves the cells untouched.

    With PTGW_SCEN_BY_WP off, or in best of five, this is the pooled table
    with the opponent read from the mirror scenario — exactly the old values."""
    is_bo5 = match_format == "best_of_5"
    tk = tour if tour in _PTGW_SCEN_FIT else "ATP"
    fit = _PTGW_SCEN_BO5 if is_bo5 else _PTGW_SCEN_FIT[tk]
    scen = fit["scen"]
    if is_bo5 or not PTGW_SCEN_BY_WP or tk not in _SCEN_WP:
        mirror = {"S1": "S4", "S2": "S3", "S3": "S2", "S4": "S1"}
        return {s: (scen[s], scen[mirror[s]]) for s in ("S1", "S2", "S3", "S4")}
    p = max(0.02, min(0.98, float(p_sel)))
    out = {"S1": (_scen_cell(tk, "W2", p), _scen_cell(tk, "L2", p)),
           "S2": (_scen_cell(tk, "W3", p), _scen_cell(tk, "L3", p)),
           "S3": (_scen_cell(tk, "L3", 1.0 - p), _scen_cell(tk, "W3", 1.0 - p)),
           "S4": (_scen_cell(tk, "L2", 1.0 - p), _scen_cell(tk, "W2", 1.0 - p))}
    if (SCEN_LEVEL_ADJ and levels is not None and tk in _SCEN_LEVEL_BETA
            and all(isinstance(x, (int, float)) for x in levels)):
        def _sh(cell, sets, q):
            return (max(0.0, cell[0] + _level_loser_shift(tk, sets, q, levels)), cell[1])
        out["S1"] = (out["S1"][0], _sh(out["S1"][1], "2", p))          # opponent loses 0-2
        out["S2"] = (out["S2"][0], _sh(out["S2"][1], "3", p))          # opponent loses 1-2
        out["S3"] = (_sh(out["S3"][0], "3", 1.0 - p), out["S3"][1])    # player loses 1-2
        out["S4"] = (_sh(out["S4"][0], "2", 1.0 - p), out["S4"][1])    # player loses 0-2
    return out


def ptgw_scenario_mixture(p_sel, prop_line, tour="ATP", match_format="best_of_3",
                          mean_hold=None, games_combined=None, level="main",
                          hold_gap=None, levels=None):
    """Return the PTGW scenario mixture for the SELECTED player.

    p_sel           the selected player's match-win probability (0-1)
    prop_line       the PTGW line (e.g. 11.5)
    mean_hold       average service-hold fraction of the two players (breakability,
                    shared 3-set overlay — see _scenario_p3). None -> gap-only.
    games_combined  THIS match's projected total games. The scenario means are
                    fitted across all matches, so without rescaling they describe
                    an average-length match no matter how long this one projects —
                    and the two sides of one match then fail to sum to its total.
                    Sabalenka/Zhang 2026-08-06: chain split 11.62 + 5.28 = 16.90,
                    but the unscaled mixture reported 12.4 + 7.8 = 20.2, implying
                    Sabalenka won only 9.3 games in a match she was 88% to WIN —
                    fewer than the 12 a straight-sets win requires. None keeps the
                    old unscaled behaviour.
    Returns dict: p_over, mixture_mean, scenario probabilities, and the per-scenario
    contribution to P(over) — everything the confidence step and trace need.
    """
    p_sel = max(0.02, min(0.98, float(p_sel)))
    is_bo5 = match_format == "best_of_5"
    fit = _PTGW_SCEN_BO5 if is_bo5 else _PTGW_SCEN_FIT.get(tour, _PTGW_SCEN_FIT["ATP"])
    # BO5 has no fitted total->p3 mapping (the GS sample is far too thin), so the
    # coupling is BO3-only; games_combined=None there keeps the old construction.
    p3_win, p3_lose = _scenario_p3(
        p_sel, fit, mean_hold=mean_hold, tour=tour, hold_gap=hold_gap,
        games_combined=(None if is_bo5 else games_combined), level=level)

    # Scenario probabilities from the selected player's perspective.
    p = {
        "S1": p_sel * (1.0 - p3_win),        # win in straights
        "S2": p_sel * p3_win,                # win in a decider
        "S3": (1.0 - p_sel) * p3_lose,       # lose in a decider
        "S4": (1.0 - p_sel) * (1.0 - p3_lose),  # lose in straights
    }
    # Each scenario's games for both sides, at THIS match's win probability
    # (FREEZE_LOG 40) — the pooled table when PTGW_SCEN_BY_WP is off.
    sg = scenario_games(p_sel, tour, match_format, levels=levels)
    # HARD STRUCTURAL FLOOR: a match WINNER always wins at least (sets-to-win × 6)
    # games — 18 in BO5, 12 in BO3 — because every set won needs ≥6 games. So for
    # the two win scenarios, P(games > line) is EXACTLY 1.0 whenever the line sits
    # below that floor. This is the identity the audit rests on: P(over 11.5) can
    # never be less than P(win). The normal tail would wrongly shave it to ~0.87;
    # this enforces the physics instead.
    winner_floor = 18 if is_bo5 else 12

    # MATCH-LENGTH SCALE. The buckets are fitted across all matches; this match
    # may be much shorter (a lopsided favourite) or longer. Rescale the means to
    # THIS match's projected total so both sides sum to it, exactly as
    # bp_scenario_mixture rescales by base_proj/base_pop.
    base_pop = _ptgw_base_pop(tour, is_bo5)
    # THE DENOMINATOR IS THIS MATCH'S OWN IMPLIED TOTAL, NOT THE POPULATION'S.
    #
    # Match length enters this model TWICE. _scenario_p3 already takes
    # games_combined and shortens the match by making a decider less likely — at
    # 18.5 games it drives P(3 sets) from 0.358 down to its 0.12 floor, which on
    # its own already implies a 19.8-game match. Dividing by the POPULATION total
    # (22.34, computed at p_sel=0.5) then charged the model for that same
    # shortening a second time, scaling every scenario mean by 0.828 on top of a
    # composition that had already absorbed it.
    #
    # The double charge did not land evenly. The winning scenarios are pinned by
    # winner_floor, so the whole of it fell on the LOSING ones: a straight-sets
    # loss came out at 3.4 games — a 6-2 6-1 — as the AVERAGE way a 70% favourite
    # loses. Swiatek losing in straights to Sakkari is 6-4 6-4.
    #
    # Dividing by the total THIS composition implies charges it exactly once, and
    # makes the two players' means sum to games_combined by construction rather
    # than by a correction applied afterwards.
    # Both sides' games in each scenario, weighted — the match total this
    # composition implies (with the flat table, (S1+S4) and (S2+S3) pairs).
    _implied_total = sum(p[s] * (sg[s][0][0] + sg[s][1][0]) for s in p)
    if (PTGW_LENGTH_RESCALE
            and isinstance(games_combined, (int, float)) and games_combined > 0
            and _implied_total > 0):
        scale = max(_PTGW_SCALE_LO, min(_PTGW_SCALE_HI,
                                        games_combined / _implied_total))
    else:
        # Default since 2026-09-03: no rescale. Match length reaches this model
        # through the scenario PROBABILITIES (_scenario_p3), not by stretching
        # the per-scenario means — see PTGW_LENGTH_RESCALE above.
        scale = 1.0

    # ── THE LOSER ABSORBS THE LENGTH, AND IT IS AN IDENTITY NOT A FIT ────────
    # A completed set structure fixes the winner's games at a floor (12 in BO3),
    # so for any match total the loser's games are TOTAL MINUS WINNER. Scaling
    # both sides by the same factor describes an impossible match: at a 13-game
    # blowout a uniform scale gave the winner 7.2 games, fewer than the 12 two
    # sets require, and simultaneously left the loser at 4.4 when the real answer
    # is 1.
    #
    # Each losing scenario is therefore priced as its PAIRED total minus the
    # winner's floor-respecting mean:
    #     S4 (lose in straights) = straights total  - S1 mean
    #     S3 (lose in a decider) = decider total    - S2 mean
    # The paired totals come from the fit itself (S1+S4, S2+S3) scaled to THIS
    # match, so at population scale the construction reproduces the fitted means
    # exactly and only departs from them as the match gets shorter or longer.
    #
    # This is what makes a rout representable at all. Oliynykova lost 6-1 6-0 —
    # one game — and the old construction could not return below 4.4 for her at
    # any win probability or any match length.
    # The paired total of a losing scenario is THIS match's: the player's games
    # plus the opponent's, who won it (S4: a straight-sets match, S3: three).
    pair_total = {
        "S4": sg["S4"][0][0] + sg["S4"][1][0],
        "S3": sg["S3"][0][0] + sg["S3"][1][0],
    }
    uncond_pop = base_pop if base_pop > 0 else 1.0

    p_over = 0.0
    p_push = 0.0
    mix_mean = 0.0
    contrib = {}
    scaled_mu = {}
    for s in ("S1", "S2", "S3", "S4"):
        mu, sd = sg[s][0]
        mu_s, sd_s = mu * scale, sd * scale
        # PHYSICS OVERRIDES THE SCALE for the two WIN scenarios: a match winner
        # cannot take fewer than (sets-to-win x 6) games however short the match
        # projects, so scaling their mean below the floor would describe an
        # impossible result. The loser's games carry the length variation, which
        # is where it actually lives.
        if s in ("S1", "S2"):
            mu_s = max(mu_s, float(winner_floor))
        else:
            # Loser = paired total for THIS match minus the winner's mean — the
            # winner being the opponent, who took this scenario.
            win_mu = max(sg[s][1][0] * scale, float(winner_floor))
            this_total = pair_total[s] * (scale if scale else 1.0)
            mu_s = max(0.0, this_total - win_mu)
            # THE SPREAD MUST FOLLOW THE MEAN. The loser's mean now moves a long
            # way — 6.29 games at population down to near zero in a rout — while
            # the fitted sd was still being scaled by match length alone. At a
            # 13-game blowout that left a mean of 0.0 with an sd of 1.32, putting
            # HALF the probability mass below zero games won, which is not a
            # result that exists. The impossible mass then mirrors into the
            # positive tail and inflates P(over).
            #
            # Holding the coefficient of variation constant keeps the spread
            # proportional to what is actually being predicted: a player expected
            # to win two games cannot vary by the same absolute amount as one
            # expected to win seven. The floor stops it collapsing to a spike.
            cv_pop = (sd / mu) if mu > 0 else 0.0
            sd_s = max(0.35, mu_s * cv_pop)
        push_s = 0.0
        if s in ("S1", "S2") and prop_line < winner_floor:
            po_s = 1.0                       # winner always clears a sub-floor line
        elif s == "S1" and PTGW_S1_DISCRETE:
            # THE STRAIGHT-SETS WINNER TAKES floor, floor+1 OR floor+2 GAMES
            # (6-x 6-y = 12, one 7-x set = 13, two = 14 in best of three) —
            # FREEZE_LOG 28. A Normal(12.53, 0.63) put P(over 12.5) at 0.519 where
            # the same moments on the real values give 0.456, and read a 12.0
            # line as 0.80 over when 0.544 of it is a PUSH.
            po_s = 0.0
            for _k, _pr in _straight_win_points(mu_s, sd_s, winner_floor).items():
                if _k > prop_line:
                    po_s += _pr
                elif _k == prop_line:
                    push_s += _pr
        else:
            po_s = _norm_sf(prop_line, mu_s, sd_s)   # P(games > line | scenario)
        scaled_mu[s] = round(mu_s, 2)
        contrib[s] = round(p[s] * po_s, 4)
        p_over += p[s] * po_s
        p_push += p[s] * push_s
        mix_mean += p[s] * mu_s
    p_over = max(0.0, min(1.0, p_over))
    # A push is a refund, so the side is priced on the SETTLED outcomes only.
    if p_push > 1e-9 and p_push < 1.0:
        p_over = max(0.0, min(1.0, p_over / (1.0 - p_push)))
    return {
        "p_over": p_over,
        "p_push": round(p_push, 4),
        "p_under": 1.0 - p_over,
        "mixture_mean": mix_mean,
        "scenario_probs": {k: round(v, 4) for k, v in p.items()},
        "over_contrib": contrib,
        "scaled_scenario_means": scaled_mu,
        "base_scale": round(scale, 3),
        "base_pop_total": round(base_pop, 2),
        "p3_win": round(p3_win, 3),
        "p3_lose": round(p3_lose, 3),
        "p_win_match": round(p_sel, 4),
    }


# ── GAME SPREAD (games handicap) ─────────────────────────────────────────────
# The spread settles on the GAME MARGIN — every game won by each player across
# every set, summed, regardless of who won the match. The selected player covers
# a handicap `spread` when  margin > -spread:
#     spread -4.5 -> needs margin > +4.5 (win by 5+ games)
#     spread +4.5 -> needs margin > -4.5 (lose by 4 or fewer, or win)
#
# Per-scenario margins come from the SAME fitted PTGW distributions, mirrored:
# when the selected player wins in straights (S1) the opponent BY DEFINITION lost
# in straights, so the opponent's games are drawn from S4 — mirroring is the
# definition of the scenario, not a new assumption. Hence
#     margin(S1) = mu(S1) - mu(S4)      margin(S2) = mu(S2) - mu(S3)
# and antisymmetrically for the losing scenarios. Sanity: the implied TOTAL games
# reproduce reality (ATP straights 19.7, ATP decider 30.1, WTA 18.6 / 28.9).
#
# The margin SD combines the two sides in quadrature. That treats the player's and
# opponent's game counts as independent within a scenario, which is an
# APPROXIMATION (they are weakly dependent — a scenario largely fixes the set
# structure). It errs wide, so P(cover) is pulled toward 0.5 rather than
# overstated — the conservative direction for a betting-facing number.
_SPREAD_MIRROR = {"S1": "S4", "S2": "S3", "S3": "S2", "S4": "S1"}


def game_spread_mixture(scenario_probs, spread, tour="ATP", match_format="best_of_3", levels=None):
    """P(selected player covers `spread`) on the game handicap.

    scenario_probs  the ALREADY-COMPUTED {S1..S4} from the match's scenario
                    mixture — so this inherits the market-anchored win prob and
                    the breakability overlay exactly, and can never disagree with
                    the set/match outcomes shown alongside it.
    spread          handicap from the selected player's perspective (-4.5 = laying
                    4.5 games, +4.5 = receiving).
    Returns p_cover, the projected margin, and the per-scenario breakdown.
    Returns None when scenario_probs is missing/empty (never guesses).
    """
    if not scenario_probs:
        return None
    try:
        spread = float(spread)
    except (TypeError, ValueError):
        return None
    # The selected player's win probability is the two winning scenarios; the
    # games each side takes are read at it (FREEZE_LOG 40), the same values
    # PTGW and Fantasy Score use for this match.
    _p_win = sum(v for k, v in scenario_probs.items()
                 if k in ("S1", "S2") and isinstance(v, (int, float)))
    sg = scenario_games(_p_win if _p_win > 0 else 0.5, tour, match_format, levels=levels)

    need = -spread                      # covers when margin > need
    p_cover = 0.0
    margin_mean = 0.0
    per_scen = {}
    for s in ("S1", "S2", "S3", "S4"):
        p_s = scenario_probs.get(s)
        if not isinstance(p_s, (int, float)):
            continue
        (mu_p, sd_p), (mu_o, sd_o) = sg[s]
        m_mu = mu_p - mu_o
        m_sd = math.sqrt(sd_p ** 2 + sd_o ** 2)
        pc_s = _norm_sf(need, m_mu, m_sd)
        p_cover += p_s * pc_s
        margin_mean += p_s * m_mu
        per_scen[s] = {"p": round(p_s, 4), "margin": round(m_mu, 2),
                       "sd": round(m_sd, 2), "p_cover": round(pc_s, 4)}
    p_cover = max(0.0, min(1.0, p_cover))
    return {
        "p_cover": round(p_cover, 4),
        "p_not_cover": round(1.0 - p_cover, 4),
        "margin_proj": round(margin_mean, 2),
        "spread": spread,
        "scenarios": per_scen,
    }


def match_scenario_probs(player_stats, opponent_stats, p1_win_prob, games_combined,
                         tour="ATP", match_format="best_of_3"):
    """The match's four-scenario probabilities {S1..S4} for the SELECTED player,
    built the way project_player_games_won builds them, with no line involved.

    WHY THIS EXISTS (2026-10-09). The game spread reads off ptgw_scenario_probs,
    which only the Player Total Games Won projection produced — and only when a
    line was supplied. The website's spread screen asks for Total Games with a
    spread and no line, so every spread came back with no answer and the card
    printed NO COVER beside a blank number. The scenario probabilities are a
    property of the MATCH (win prob, length, breakability, level), not of any
    line, so they can be derived from the Total Games projection directly.
    Same breakability overlay, same hold-gap and level mapping as the PTGW
    path, so a spread answers identically whichever prop carried the request.

    Returns None when the win probability is missing. Never raises.
    """
    try:
        if not isinstance(p1_win_prob, (int, float)):
            return None
        p_sel = max(0.02, min(0.98, float(p1_win_prob) / 100.0))
        ps, os_ = (player_stats or {}), (opponent_stats or {})
        hp, ho = ps.get("service_games_won_pct"), os_.get("service_games_won_pct")
        both = isinstance(hp, (int, float)) and isinstance(ho, (int, float))
        mean_hold = (((hp + ho) / 2.0) / 100.0) if both else None
        hold_gap = (abs(hp - ho) / 100.0) if both else None
        gc = (float(games_combined)
              if isinstance(games_combined, (int, float)) and games_combined > 0 else None)
        # FREEZE_LOG 26's rule, which this path missed (fixed 2026-11-02, FREEZE_LOG
        # 81): the 3-set level does NOT come from the Total Games projection. That
        # projection is 70% the book's total LINE, a median, and inverting it as
        # if it were the mean pinned every 72%+ favourite's three-set chance at the
        # 0.12 floor (FanDuel's own prices said ~0.30-0.35). Player Total Games
        # Won, Fantasy Score and Break Points already build without it, so the
        # game spread and the FanDuel markets now read the SAME scenario
        # probabilities as the props. PTGW_P3_FROM_TOTAL=1 restores the coupling
        # for both paths together.
        mix = ptgw_scenario_mixture(p_sel, 10.5, tour=tour, match_format=match_format,
                                    mean_hold=mean_hold, hold_gap=hold_gap,
                                    games_combined=(gc if PTGW_P3_FROM_TOTAL else None),
                                    level=_match_level(ps, os_))
        return mix.get("scenario_probs") if isinstance(mix, dict) else None
    except Exception as exc:  # noqa: BLE001 — a spread must never cost the projection
        logger.warning("match_scenario_probs failed: %s", exc)
        return None


def _mixture_median(p_over_at, lo, hi, iters=30):
    """Solve for the line where P(over) = 0.50 (the distribution's MEDIAN) by
    bisection. p_over_at(x) must be monotonically DECREASING in x. This is the
    'fair line' for a bimodal prop — unlike the mean, it's a value the outcome can
    actually take, and it's exactly the 50/50 line the book is pricing against."""
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        if p_over_at(mid) > 0.5:
            lo = mid          # need a HIGHER line to push P(over) down to 0.5
        else:
            hi = mid
    return round(0.5 * (lo + hi), 1)


def ptgw_fair_line(p_sel, tour="ATP", match_format="best_of_3", mean_hold=None,
                   games_combined=None, level="main", hold_gap=None, levels=None):
    """Median (fair line) of the PTGW scenario mixture — the displayed projection.

    games_combined must be threaded through: it is what rescales the scenario
    means to this match's length. Omitting it silently returns the average-match
    median, which is how the two sides of one match came to sum to more games
    than the match itself."""
    return _mixture_median(
        lambda x: ptgw_scenario_mixture(p_sel, x, tour, match_format,
                                        mean_hold=mean_hold,
                                        games_combined=games_combined,
                                        level=level, hold_gap=hold_gap,
                                        levels=levels)["p_over"],
        0.0, 30.0)


# ═══════════════════════════════════════════════════════════════════════════
# BREAK POINTS WON — four-scenario mixture (A2, 7/23 audit). Same machinery as
# PTGW/FS: scenario PROBABILITIES reuse the PTGW match-structure fit (p3_win/
# p3_lose — a property of the MATCH, not the prop). The per-scenario BREAK
# distributions are the empirical Sofascore fit below (analysis/fit_bp_scenarios.py,
# ~2,000 BO3 matches/tour). NO winner-floor (breaks have no games-like ≥12 identity).
#
# C1–C7 (base_proj) is the matchup LEVEL — it scales the population scenario means
# ASYMMETRICALLY:
#   • win scenarios (S1,S2): FULL matchup scale. Breaks-in-a-win are matchup-driven
#     and wide (6-1 6-2 = 5 breaks vs 7-6 7-6 = 0), so the specific matchup carries.
#   • loss scenarios (S3,S4): DAMPED scale (BP_LOSS_MATCHUP_WEIGHT). Breaks-in-a-loss
#     are floor-compressed — you usually lost BECAUSE you failed to convert, so
#     matchup return strength has low leverage; but opponent serve quality still
#     matters, so the weight is damped, not zero.
# BP_LOSS_MATCHUP_WEIGHT parameterizes the two candidate designs as ENDPOINTS:
# 0.0 = pure empirical (loss scenarios unscaled), 1.0 = uniform C1–C7 scaling. The
# backtest (analysis/backtest_bp_scenarios.py) sweeps it and chooses — this is why
# the asymmetry is a sport property, NOT a fit to the Spiteri/Rublev cases.
_BP_SCEN_FIT = {
    "ATP": {"scen": {"S1": (2.76, 1.36), "S2": (3.31, 1.71),
                     "S3": (1.66, 1.42), "S4": (0.64, 0.97)}},
    "WTA": {"scen": {"S1": (4.73, 1.25), "S2": (5.90, 1.70),
                     "S3": (4.32, 2.08), "S4": (1.86, 1.34)}},
}
# FITTED 2026-09-02 from 420 real ATP Grand Slam best-of-five matches (840
# player-observations), sampled across three seasons each of the Australian
# Open, Roland Garros, Wimbledon and the US Open. Break counts come from the
# match's own "Break points converted" statistic. This replaces a fallback that
# was the BO3 shape lifted to the longer format because the slam sample was
# considered too sparse to fit.
#
# Against the old fallback values:
#   S1 4.80 (was 4.20)  0.60 too LOW — the biggest miss
#   S2 5.21 (was 5.20)  mean essentially exact
#   S3 3.16 (was 2.60)  0.56 too LOW
#   S4 1.10 (was 1.00)  close
# Every standard deviation was too wide (1.52 vs 1.8, 1.93 vs 2.3, 1.87 vs 2.0,
# 1.05 vs 1.3), so the old table was both low and over-dispersed — it understated
# breaks and then blurred the estimate.
#
# The real data confirms the ordering that makes this prop counter-intuitive:
# S2 (5.21, win in a decider) is ABOVE S1 (4.80, win in straights). A longer
# match offers more return games, so making a player a bigger favourite can
# LOWER their expected break count. Anyone reasoning "dominant, therefore more
# breaks" is reading it backwards, and now there is a fitted number saying so.
_BP_SCEN_BO5 = {"scen": {"S1": (4.80, 1.52), "S2": (5.21, 1.93),
                         "S3": (3.16, 1.87), "S4": (1.10, 1.05)}}
# Population outcome-blind mean breaks/match (probability-weighted over the fit
# buckets) — the neutral baseline for the matchup scale (base_proj / base_pop).
#
# RECALIBRATED 2026-08-05. The previous values (ATP 2.24, WTA 4.24) were NOT the
# probability-weighted mean of the buckets above: reproducing that definition with
# this module's own _scenario_p3 at a neutral p_sel=0.5 gives ATP 2.011 and WTA
# 3.963, so the coded numbers were +11.4% / +7.0% high. They implied ~69% of ATP
# matches go three sets; the fit implies ~40%.
#
# Because base_scale = base_proj / base_pop, an inflated denominator scaled EVERY
# break projection down — the mixture returned 0.916x its own input at the
# population level instead of ~1.0. Corrected, it is level-preserving (1.001 at
# 2.00; 1.011 at 1.89). Residual compression at the extremes is the intended
# BP_LOSS_MATCHUP_WEIGHT damping, not bias.
#
# Independently confirmed against 590 real ATP BO3 player-matches: realized mean
# breaks/match = 2.02 overall (Hard 1.89, Clay 2.09), matching the self-consistent
# 2.011 and not the coded 2.24.
#
# NOTE: still TOUR-wide, not per-surface. Hard (1.89) genuinely breaks less than
# Clay (2.09), so a shared baseline still slightly under-serves hard and
# over-serves clay. Making it surface-specific requires surface-specific _BP_SCEN_FIT
# buckets too — a real fit, not a constant edit. Logged, not attempted here.
_BP_BASE_POP = {"ATP": 2.01, "WTA": 3.96}
# 3.68, the probability-weighted mean of _BP_SCEN_BO5 at p_sel 0.5 — the same
# definition _BP_BASE_POP uses (ATP 1.996 / WTA 3.992 reproduce 2.01 / 3.96).
# It stayed at 3.2 when the 9/2 refit raised the best-of-five buckets, so every
# Grand Slam matchup was scaled up against a too-small denominator (FREEZE_LOG 28).
_BP_BASE_POP_BO5 = 3.68


def bp_contradiction_line(tour="ATP", match_format="best_of_3") -> float:
    """Breaks at which a projection for a <35% underdog counts as an inversion.

    The test was written as ">= 4 breaks while losing" on the ATP's break
    scale, where it is a genuine inversion (the fitted ATP lose-in-3 mean is
    1.66). On the WTA the same fit's lose-in-3 mean is 4.32 — a WTA underdog
    breaking four times is the ordinary case — so a flat 4 suspended exactly
    the plays the mixture prices most normally (Ariana Geerlings Martinez,
    UNDER 4.5 at 76, 10/18). Scaled by the tour's population base, the test
    means the same thing everywhere: ATP 4.0, WTA 7.9, best of five 6.4.
    FREEZE_LOG 23 (2026-10-17)."""
    pop = (_BP_BASE_POP_BO5 if match_format == "best_of_5"
           else _BP_BASE_POP.get(str(tour or "ATP").upper(), _BP_BASE_POP["ATP"]))
    return 4.0 * pop / _BP_BASE_POP["ATP"]
# Backtest-tunable matchup leverage in LOSS scenarios (win scenarios always 1.0).
# Initial 0.35; the backtest sweep picks the final value. The bp_scenario_mixture
# `loss_weight` arg overrides it (the sweep passes 0.0 / 0.25 / 0.35 / 0.5 / 1.0).
BP_LOSS_MATCHUP_WEIGHT = 0.35

# BP_SD_SQRT_SCALE (FREEZE_LOG 28): scenario sd scales with sqrt(matchup scale),
#   holding each scenario's fitted dispersion; off = sd scaled linearly.
BP_SD_SQRT_SCALE = (os.getenv("BP_SD_SQRT_SCALE", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")

# How much of C2 (the returner-creation multiplier) still applies now that C1
# carries the returner's own chance creation. See the measurement at the
# base_proj site. 0.0 = measured optimum, 1.0 = pre-2026-09-29 behaviour.
# Ignored when BP_C1_SYMMETRIC is on: C2 is then applied once, inside C1.
BP_C2_STRENGTH = float(os.getenv("BP_C2_STRENGTH", "0.0") or 0.0)

# ── 2026-10-17 BP data fixes (FREEZE_LOG 23; operator: "the data needs to
# just make sense") — Break Points Won mode only. Each is an env knob so the
# previous behaviour comes back exactly without a code change.
#
# BP_C1_SYMMETRIC: each side's history is adjusted for the OTHER side once —
#   the opponent's break points faced (a history against average returners)
#   x this returner's quality (C2, the fit built for exactly that half), and
#   the returner's chances created (against average servers) x this server's
#   quality (the forward factor). Off = the old pool, (srv + gen)/2 x fwd.
BP_C1_SYMMETRIC = (os.getenv("BP_C1_SYMMETRIC", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")
# BP_ATP_CONV_RELATIVE: an ATP player's conversion counts RELATIVE to the tour
#   average in our own data (ATP_TOUR_AVERAGES bp_converted_pct), at the
#   tour's real conversion level — instead of a hard 40% cap that flattened
#   every average-or-better converter to the same number. Off = the old cap.
BP_ATP_CONV_RELATIVE = (os.getenv("BP_ATP_CONV_RELATIVE", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")
# BP_C2_SERVER_CAREER (FREEZE_LOG 26): the symmetric pool's server half takes
#   the tour-relative return factor on the returner's CAREER rate, not the
#   surface-inflated C2. Off = the 10/17 behaviour (full C2).
BP_C2_SERVER_CAREER = (os.getenv("BP_C2_SERVER_CAREER", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")
# PTGW_P3_FROM_TOTAL (FREEZE_LOG 26): Player Total Games Won's scenario
#   probabilities take their 3-set level from the Total Games projection.
#   Off = the same construction Fantasy Score and Break Points use.
PTGW_P3_FROM_TOTAL = (os.getenv("PTGW_P3_FROM_TOTAL", "0") or "0").strip().lower() in (
    "1", "true", "yes", "on")
# TG_HOLD_GAMES_INPUT (FREEZE_LOG 26): Total Games feeds its games-per-set fit
#   service GAMES held, the unit it was fitted on. Off = points won (the old input).
TG_HOLD_GAMES_INPUT = (os.getenv("TG_HOLD_GAMES_INPUT", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")
BP_ATP_CONV_REAL = 40.0      # the ATP's real conversion level — what the old cap encoded
BP_ATP_CONV_CEILING = 50.0   # elite ceiling (the comment's Alcaraz/Sinner ~50%; the original cap)

# The retired A1 lopsided guard — see the bp_lopsided site. 1 restores it.
_BP_LOPSIDED_GUARD = (os.getenv("BP_LOPSIDED_GUARD", "0") or "0").strip().lower() in (
    "1", "true", "yes", "on")
_BP_SCALE_LO, _BP_SCALE_HI = 0.5, 2.0   # sanity clamp on the matchup scale

# ── THE SCENARIO MEANS, MEASURED INSTEAD OF ASSUMED (2026-11-02, `bp-elastic-1`) ──
# Operator, 11/02: tennis OVERs on the count props lose and UNDERs win. On every
# graded Break Points Won priced play since 10/18 (selection-free) the mixture
# said P(over) 0.483 and the realised over-rate was 0.384; its OVER leans hit
# 14-24 at a claimed 57%.
#
# The mixture takes each scenario's break count as the fitted table x a scale
# that was ASSUMED: the full matchup level in a win (x L) and a third of it in a
# loss (x 1 + 0.35 (L - 1)). Measured on the stat corpus — 13-14k walk-forward
# tour-level player-matches per tour, the level replayed with src/bp_points'
# own code, matches before 2026-07-01 only — the shape is the other way round
# and the count also moves with the match win probability inside a scenario:
#
#     E[breaks | scenario s, level L, p] = A_s x L^G_s x exp(H_s x logit p)
#     WTA  win 2-0  G 0.55   win 2-1  G 0.58   lose 1-2  G 0.78   lose 0-2  G 1.17
#          H -0.085 to -0.102 in every scenario (a bigger favourite who wins
#          breaks a little LESS: her serve did the work), and the table 1-10%
#          high (tour-level 2024-26: 0.99 / 0.95 / 0.96 / 0.90 of it).
#
# So a strong returner who is also the favourite — the OVER lean — had her
# level applied in full where it matters least and her win probability counted
# again through the scenario weights: WTA level 1.34 in a straight-sets win,
# table x level 6.36 breaks, realised 5.16.
#
# WTA, out of sample, live mixture -> this one (analysis/tennis_overs_fix/REPORT.md):
#   priced plays 10/18-11/02, the live level   n=47   hit 44.4 -> 55.6%  fair-line
#     error +0.26 -> +0.11, MAE 1.83 -> 1.77, Brier 0.2530 -> 0.2403
#   posted picks 09/01-11/02                   n=76   hit 53.9 -> 60.5%  +0.62 -> +0.17,
#     MAE 1.64 -> 1.43, Brier 0.2517 -> 0.2387
#   corpus 07/01-11/02 (Elo p, trailing line)  n=2162 hit 63.7 -> 64.8%  +0.26 -> +0.01,
#     MAE 1.596 -> 1.556, Brier 0.2243 -> 0.2208 (its last 16 days alone, n=341:
#     hit 65.1 -> 63.3%, error / MAE / Brier still better)
# The ATP is NOT switched: no variant beat the live ATP mixture on every
# criterion (ATP keeps the table and the 1.0 / 0.35 scale; its fitted constants
# are recorded below for the next test). Best of five keeps the live
# construction everywhere (the fit is best of three). BP_SCEN_ELASTIC=0 restores
# the old mixture exactly; BP_SCEN_ELASTIC_TOURS picks the tours (default WTA).
BP_SCEN_ELASTIC = (os.getenv("BP_SCEN_ELASTIC", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")
BP_SCEN_ELASTIC_TOURS = frozenset(
    t.strip().upper() for t in (os.getenv("BP_SCEN_ELASTIC_TOURS", "WTA") or "").split(",") if t.strip())
# (A, G, H, PHI): level-1 mean, level elasticity, win-probability slope (per unit
# logit), dispersion index (var / mean). analysis/tennis_overs_fix/elastic_p_params.json.
_BP_ELASTIC = {
    "WTA": {"S1": (4.6098, 0.5454, -0.0852, 0.3023), "S2": (5.5597, 0.5813, -0.0879, 0.4749),
            "S3": (4.2216, 0.7809, -0.1016, 0.6635), "S4": (1.7527, 1.1689, -0.0992, 0.9625)},
    "ATP": {"S1": (2.6047, 0.6274, -0.0713, 0.7614), "S2": (2.8829, 0.7670, -0.1405, 0.9881),
            "S3": (2.1423, 0.9079, -0.1237, 0.8348), "S4": (0.7735, 1.2395, -0.1548, 1.1652)},
}
_BP_ELASTIC_Z = 2.0     # logit(p) clamp: the fit saw |logit| <= 1.3 (99%); 2.0 = p 0.12-0.88


# ── THE MATCH LEVEL, SPLIT FROM THE MATCHUP (2026-11-24, FREEZE_LOG 114) ─────
# The ATP table scales a winner's breaks by the whole level/base_pop and a
# loser's by only 35% of its distance from 1 — a damping meant for MATCHUP
# quality ("losers' breaks are floor-compressed"). Below tour level most of
# that distance is not matchup but LEVEL: men's Challenger matches break ~16%
# more than tour matches for everyone, loser included. Damping it as if it
# were matchup under-read the underdog's breaks at Challengers by ~12% (2026
# walk-forward replay). The scale now splits into the match's level
#     ls = exp(a (2 - L)),  L = the mean of the two players' 365-day levels
# (a = 0.1519, Poisson on 2024-07..2025-12 ATP replay records), applied in
# every scenario, and the matchup m = scale / ls, damped in a loss as before:
#     win  x scale        loss  x ls (1 + 0.35 (m - 1))
# At tour level (L = 2) ls = 1 and nothing moves. ATP table only (the WTA
# elastic split tested worse on WTA's live version), best of three only.
# BP_LEVEL_SPLIT=0 restores the old scale; no level passed = the old scale.
BP_LEVEL_SPLIT = (os.getenv("BP_LEVEL_SPLIT", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")
_BP_LEVEL_A = {"ATP": 0.1519}


def _bp_level_part(level, tour, match_format):
    """The match-level part of the ATP scale (FREEZE_LOG 114), or None when the
    split does not apply."""
    t = str(tour or "").upper()
    if not BP_LEVEL_SPLIT or level is None or match_format == "best_of_5" or t not in _BP_LEVEL_A:
        return None
    try:
        lv = max(0.0, min(2.0, float(level)))
    except (TypeError, ValueError):
        return None
    return math.exp(_BP_LEVEL_A[t] * (2.0 - lv))


def _bp_elastic_on(tour, match_format) -> bool:
    return (BP_SCEN_ELASTIC and match_format != "best_of_5"
            and str(tour or "").upper() in BP_SCEN_ELASTIC_TOURS
            and str(tour or "").upper() in _BP_ELASTIC)


def bp_scenario_mixture(p_sel, prop_line, base_proj, tour="ATP",
                        match_format="best_of_3", loss_weight=None, mean_hold=None,
                        hold_gap=None, level=None):
    """Break Points Won scenario mixture for the SELECTED player.

    p_sel      market-anchored match-win probability (0-1)
    prop_line  the BP line
    base_proj  the C1–C7 outcome-blind breaks/match (the matchup LEVEL)
    loss_weight override for BP_LOSS_MATCHUP_WEIGHT (backtest sweep); None = default.
    mean_hold  average service-hold fraction (breakability 3-set overlay, shared).
    level      the mean of the two players' 365-day levels (tour 2 / Challenger 1 /
               ITF 0) — the ATP table's level split (FREEZE_LOG 114); None = off.
    Returns p_over, mixture_mean, scenario probabilities + per-scenario scaled means.
    """
    p_sel = max(0.02, min(0.98, float(p_sel)))
    is_bo5 = match_format == "best_of_5"
    pfit = _PTGW_SCEN_BO5 if is_bo5 else _PTGW_SCEN_FIT.get(tour, _PTGW_SCEN_FIT["ATP"])
    p3_win, p3_lose = _scenario_p3(p_sel, pfit, mean_hold=mean_hold, tour=tour,
                                   hold_gap=hold_gap)
    p = {
        "S1": p_sel * (1.0 - p3_win),          # win in 2
        "S2": p_sel * p3_win,                  # win in 3
        "S3": (1.0 - p_sel) * p3_lose,         # lose in 3
        "S4": (1.0 - p_sel) * (1.0 - p3_lose),  # lose in 2
    }
    bfit = (_BP_SCEN_BO5 if is_bo5 else _BP_SCEN_FIT.get(tour, _BP_SCEN_FIT["ATP"]))["scen"]
    base_pop = _BP_BASE_POP_BO5 if is_bo5 else _BP_BASE_POP.get(tour, _BP_BASE_POP["ATP"])
    base_scale = (base_proj / base_pop) if (base_pop and base_proj) else 1.0
    base_scale = max(_BP_SCALE_LO, min(_BP_SCALE_HI, base_scale))
    lw = BP_LOSS_MATCHUP_WEIGHT if loss_weight is None else float(loss_weight)
    win_scale = base_scale
    loss_scale = 1.0 + (base_scale - 1.0) * lw
    # bp-elastic-1 (see _BP_ELASTIC): the fitted scenario means replace
    # table x assumed scale for this tour; the scenario probabilities, the
    # count law and every caller are unchanged. A loss_weight override (the
    # old backtest sweep) means the caller wants the old construction.
    elastic = _BP_ELASTIC[str(tour).upper()] if (
        loss_weight is None and _bp_elastic_on(tour, match_format)) else None
    # FREEZE_LOG 114: the table's loser keeps the match LEVEL; only the matchup is damped.
    level_part = (_bp_level_part(level, tour, match_format)
                  if (elastic is None and loss_weight is None) else None)
    if level_part is not None:
        loss_scale = level_part * (1.0 + (base_scale / level_part - 1.0) * lw)
    if elastic is not None:
        _z = max(-_BP_ELASTIC_Z, min(_BP_ELASTIC_Z, math.log(p_sel / (1.0 - p_sel))))
    p_over = 0.0
    mix_mean = 0.0
    contrib = {}
    scaled_mu = {}
    for s in ("S1", "S2", "S3", "S4"):
        mu, sd = bfit[s]
        f = win_scale if s in ("S1", "S2") else loss_scale
        # A COUNT'S VARIANCE SCALES WITH ITS MEAN (FREEZE_LOG 28). Scaling the sd
        # by f shrank the variance by f^2 while the mean shrank by f, so a low-
        # scale matchup's count law collapsed to a binomial with a tiny n: at
        # base 1.0 (ATP) a straight-sets win allowed at most 2 breaks and
        # P(>= 3) came out 1e-16 against ~5%. sd x sqrt(f) keeps the fitted
        # dispersion (var/mean) at every scale. BP_SD_SQRT_SCALE=0 restores it.
        mu_s = mu * f
        sd_s = sd * (math.sqrt(f) if BP_SD_SQRT_SCALE else f)
        if elastic is not None:
            _a, _g, _h, _phi = elastic[s]
            mu_s = _a * base_scale ** _g * math.exp(_h * _z)
            sd_s = math.sqrt(_phi * mu_s)          # the fitted dispersion index
        scaled_mu[s] = round(mu_s, 2)
        # Break counts are non-negative integers and right-skewed — see
        # _count_sf. The Normal this replaced overstated P(over) by 7.1 pp in
        # "lose in 3" and 3.7 pp in "lose in 2", the scenarios where the model
        # should be leaning UNDER, while leaving the win scenarios alone.
        po_s = _count_sf(prop_line, mu_s, sd_s)
        contrib[s] = round(p[s] * po_s, 4)
        p_over += p[s] * po_s
        mix_mean += p[s] * mu_s
    p_over = max(0.0, min(1.0, p_over))
    return {
        "p_over": p_over,
        "p_under": 1.0 - p_over,
        "mixture_mean": mix_mean,
        "scenario_probs": {k: round(v, 4) for k, v in p.items()},
        "over_contrib": contrib,
        "scaled_scenario_means": scaled_mu,
        "base_scale": round(base_scale, 3),
        "loss_scale": round(loss_scale, 3),
        "p3_win": round(p3_win, 3),
        "p3_lose": round(p3_lose, 3),
        "p_win_match": round(p_sel, 4),
        "scenario_model": "bp-elastic-1" if elastic is not None else "table",
        "level_part": round(level_part, 4) if level_part is not None else None,
    }


def bp_fair_line(p_sel, base_proj, tour="ATP", match_format="best_of_3", loss_weight=None,
                 mean_hold=None, hold_gap=None, level=None):
    """Median (fair line) of the BP scenario mixture — the displayed projection."""
    return _mixture_median(
        lambda x: bp_scenario_mixture(p_sel, x, base_proj, tour, match_format,
                                      loss_weight, mean_hold=mean_hold,
                                      hold_gap=hold_gap, level=level)["p_over"],
        0.0, 15.0)


# ══════════════════════════════════════════════════════════════════════════════
# FANTASY SCORE  (PrizePicks tennis)  — scenario-mixture, built on the PTGW machinery
# ──────────────────────────────────────────────────────────────────────────────
# FS = 10 (match played)
#    + 1·games_won − 1·games_lost
#    + 3·sets_won  − 3·sets_lost
#    + 0.5·aces    − 0.5·double_faults
# FS is MORE bimodal than PTGW (a straight-set win is ~20+, a straight-set loss can
# go negative — the match outcome swings 15-20 points), so a point estimate would
# repeat the exact PTGW error. We reuse the four-scenario machinery:
#   • sets won/lost are EXACT per scenario (definitional).
#   • games won come from the same per-tour/format Sofascore fit (_PTGW_SCEN_FIT);
#     games LOST need no separate fit — by match symmetry the player's games-lost
#     in scenario S equals the OPPONENT's games-won in the mirror scenario (a
#     straight-set WIN pairs with the opponent's straight-set LOSS, etc.), so
#     games_lost | S = games_won | mirror(S). Mirror: S1<->S4, S2<->S3.
#   • aces / DF per scenario scale the match ace/DF projection by that scenario's
#     set count relative to the match's expected sets (reuse, don't rebuild).
#   • FS distribution per scenario = 10 + games_margin + 3·set_margin
#       + 0.5·aces − 0.5·DF, variance = games-margin variance + 0.25·(ace+DF var).
#     INDEPENDENCE of games / aces / DF is assumed (acceptable — they are weakly
#     correlated and the mixture's between-scenario spread dominates).
#   • P(over) = Σ P(scenario)·P(FS > line | scenario); confidence maps from P(over)
#     exactly like the rebuilt PTGW.
_FS_MIRROR = {"S1": "S4", "S2": "S3", "S3": "S2", "S4": "S1"}
# Set margin (won − lost) per scenario. BO3: 2-0/2-1/1-2/0-2. BO5: 3-0/3-1.5/
# 1.5-3/0-3 (win/lose-in-4-or-5 averaged).
_FS_SET_MARGIN = {
    "best_of_3": {"S1": 2.0, "S2": 1.0, "S3": -1.0, "S4": -2.0},
    "best_of_5": {"S1": 3.0, "S2": 1.5, "S3": -1.5, "S4": -3.0},
}
# Physically possible games-margin range per scenario (a set is 6-0..7-6, so a WON set
# is +1..+6 games and a LOST set is −1..−6). For w won / l lost sets the margin lives
# in [w − 6l, 6w − l]. Hard-clamps the modelled margin so no scenario can imply an
# impossible scoreline (e.g. a straight-set win by more than +12 = two 6-0 sets).
_FS_MARGIN_BOUNDS = {
    "best_of_3": {"S1": (2.0, 12.0), "S2": (-4.0, 11.0), "S3": (-11.0, 4.0), "S4": (-12.0, -2.0)},
    "best_of_5": {"S1": (3.0, 18.0), "S2": (-6.0, 16.5), "S3": (-16.5, 6.0), "S4": (-18.0, -3.0)},
}
# Win probability above which the Fantasy Score games-margin center is floored
# at the win-prob-conditioned fit. See the floor itself for the reasoning; 0.70
# keeps this to clear favourites, where the failure was demonstrated. Set to 1.1
# to disable.
# 0.50 since FREEZE_LOG 28 (was 0.70): the floor's own reasoning — "a player the
# market makes a favourite should not be projected below the average margin for
# their own win probability" — holds for ANY favourite, and the 0.70 gate made a
# cliff: p 0.69 published P(under 22) 0.920 where p 0.70 published 0.749. Still
# never applied to underdogs (it would lift a legitimate blowout-loss margin).
FS_MARGIN_FLOOR_MIN_WP = float(os.getenv("FS_MARGIN_FLOOR_MIN_WP", "0.50") or "0.50")

# FS_BK_RELATIVE (FREEZE_LOG 28): the breakability scale measured against the
#   tour's reference hold, so an average match keeps the fitted margin shape.
FS_BK_RELATIVE = (os.getenv("FS_BK_RELATIVE", "1") or "1").strip().lower() in ("1", "true", "yes", "on")

FS_CONF_CEILING = 80   # composite high-variance prop — ceiling until the ledger says more
FS_DIVERGENCE_CONF_CAP = 70   # cap when model & book disagree on the OUTCOME (point 4)

# Scenario labels, ordered HIGH FS -> LOW FS. FS rises monotonically with outcome
# quality (comfortable win > tight win > three-set win > three-set loss > straight
# loss), so a line partitions the ordered bands at one boundary.
_FS_ORDER = ["S1", "S2", "S3", "S4"]
_FS_LABEL = {"S1": "a straight-sets win", "S2": "a three-set win",
             "S3": "a three-set loss", "S4": "a straight-sets loss"}


def _fs_band_of(value, breakdown):
    """The scenario band whose mean is nearest to `value` (the outcome the value
    implies)."""
    return min(_FS_ORDER, key=lambda s: abs(value - breakdown[s]["fs_mu"]))


def _fs_describe(lean, line, projection, breakdown, who):
    """Derive the implied claim + line-position classification from WHICH scenarios
    actually clear the line — never a static over/under->win/lose mapping. Returns
    (claim, line_position, proj_band, line_band, divergent)."""
    # Classify each scenario vs the line by its own P(FS > line). A scenario the
    # line cuts THROUGH (meaningful mass on both sides) is a "split" — the upper
    # (comfortable) part clears the line, the lower part doesn't.
    over, under, split = [], [], []
    for s in _FS_ORDER:
        po = breakdown[s]["p_over"]
        (over if po >= 0.7 else under if po <= 0.3 else split).append(s)

    def _join(items):
        items = list(items)
        if not items:
            return ""
        if len(items) == 1:
            return items[0]
        return ", ".join(items[:-1]) + " or " + items[-1]

    line_band = _fs_band_of(line, breakdown)
    proj_band = _fs_band_of(projection, breakdown)
    line_position = "book line sits in the %s band" % _FS_LABEL[line_band]

    if lean == "OVER":
        # The OVER wins on the scenarios above the line: the `over` set, plus the
        # UPPER (comfortable) part of any straddled band.
        need = [_FS_LABEL[s] for s in over] + ["a comfortable %s" % _FS_LABEL[s][2:] for s in split]
        claim = ("%s O%.1f — needs %s" % (who, line, _join(need))) if need else \
                ("%s O%.1f — needs the very top outcome" % (who, line))
    else:
        # The UNDER wins UNLESS one of the scenarios above the line lands (the
        # `over` set + the comfortable part of any straddle). If everything is
        # below the line, it hits on any outcome.
        beats = [_FS_LABEL[s] for s in over] + ["a comfortable %s" % _FS_LABEL[s][2:] for s in split]
        claim = ("%s U%.1f — hits unless %s" % (who, line, _join(beats))) if beats else \
                ("%s U%.1f — hits on essentially any outcome" % (who, line))

    # Divergence: model and book point at DIFFERENT outcome bands (not just a
    # margin disagreement). E.g. proj in the three-set band vs a line in the
    # straight-sets-win band.
    divergent = proj_band != line_band
    return claim, line_position, proj_band, line_band, divergent


def fantasy_score_mixture(p_sel, ace_proj, df_proj, expected_sets, prop_line,
                          tour="ATP", match_format="best_of_3",
                          player_games_margin=None, mean_hold=None, hold_gap=None,
                          ace_var=None, df_var=None, levels=None, df_svc=None):
    """Scenario mixture for a player's Fantasy Score. Returns P(over line), the
    mixture mean, and the scenario breakdown. p_sel = the player's match-win
    probability (0-1); ace_proj / df_proj = the player's MATCH ace / double-fault
    projections, entered at FACE VALUE (0.5 each) in every scenario — 8 aces = +4.0 FS.

    player_games_margin (optional): the player's MATCH expected games won − lost,
    built by the caller from their HOLDS + BREAK-POINTS-WON projection (games_won =
    service_games·hold% + BP_won; games_lost = service_games·opp_hold% + service
    games lost). That is how a capper reads Fantasy Score — the games swing comes
    from who holds and who breaks, not a tour average. It is the CENTER (mean) of the
    games-margin distribution, and it already nets out break-backs: a break only
    sticks if consolidated, and games_lost carries the player's own service losses, so
    a break-then-broken-back nets ~0.

    mean_hold (optional): the two players' average service-hold fraction. It sizes the
    SPREAD of the per-scenario margins — how breakable the match is. A straight-set win
    margin scales as ~10·(sets)·(1 − mean_hold): high holds (0.90) → +2 (7-6 7-6,
    tiebreak-tight), average (0.80) → +4 (6-4 6-4, one break a set), low holds (0.60)
    → +8 (6-2 6-2, free breaks). The same signal lengthens matches in _scenario_p3, so
    the model can't disagree with itself on breakability. None -> fitted shape."""
    p_sel = max(0.02, min(0.98, float(p_sel)))
    is_bo5 = match_format == "best_of_5"
    fit = _PTGW_SCEN_BO5 if is_bo5 else _PTGW_SCEN_FIT.get(tour, _PTGW_SCEN_FIT["ATP"])
    set_margin = _FS_SET_MARGIN["best_of_5" if is_bo5 else "best_of_3"]
    margin_bounds = _FS_MARGIN_BOUNDS["best_of_5" if is_bo5 else "best_of_3"]
    need = 3 if is_bo5 else 2

    # Scenario probabilities — shared construction (gap + breakability overlay).
    p3_win, p3_lose = _scenario_p3(p_sel, fit, mean_hold=mean_hold, tour=tour,
                                   hold_gap=hold_gap)
    p = {"S1": p_sel * (1.0 - p3_win), "S2": p_sel * p3_win,
         "S3": (1.0 - p_sel) * p3_lose, "S4": (1.0 - p_sel) * (1.0 - p3_lose)}

    ace_proj = max(0.0, _safe(ace_proj, 0.0))
    df_proj = max(0.0, _safe(df_proj, 0.0))

    # Fitted per-scenario games margin (gw − gl) + variance. Games lost are the
    # opponent's games in the same scenario, read at THIS match's win
    # probability (FREEZE_LOG 40); with the flat table that is the mirror cell.
    fitted_margin, games_var = {}, {}
    sg = scenario_games(p_sel, tour, match_format, levels=levels)
    for s in ("S1", "S2", "S3", "S4"):
        (gw_mu, gw_sd), (gl_mu, gl_sd) = sg[s]
        fitted_margin[s] = gw_mu - gl_mu
        games_var[s] = gw_sd ** 2 + gl_sd ** 2
    # ── DOUBLE FAULTS FOLLOW THE SCORELINE (FREEZE_LOG 65) ──────────────────
    # A bad serving day is what turns a match into a lost set, so a player's
    # double faults are NOT one number across the scenarios. Measured on
    # 107,825 player-matches against each player's own rate per service game:
    # straight-sets win x0.886 WTA / x0.902 ATP, decider win x0.958 / x0.912,
    # decider loss x1.023 / x1.033, straight-sets loss x1.139 / x1.152 — on top
    # of the scenario's own service games. A player's OWN version of that
    # pattern does not persist (correlation 0.14 WTA, 0.03 ATP between halves),
    # so the tour's applies to everyone. `df_svc` is the service-game count the
    # double-fault projection was built on (Total Games / 2); with it the
    # per-scenario count is that rate x the scenario's service games x the
    # multiplier. None keeps one count in every scenario (the old behaviour).
    # Aces stay at face value: their rate rises in a straight-sets win by about
    # what the shorter match takes away (x1.03 / x0.99 per match), as ruled.
    d_by = {s: df_proj for s in ("S1", "S2", "S3", "S4")}
    if (isinstance(df_svc, (int, float)) and df_svc > 0
            and isinstance(df_proj, (int, float)) and df_proj > 0):
        _rate = float(df_proj) / float(df_svc)
        _mult = _DF_SCEN_RATE.get(tour if tour in _DF_SCEN_RATE else "ATP")
        d_by = {s: _rate * ((sg[s][0][0] + sg[s][1][0]) / 2.0) * _mult[s]
                for s in ("S1", "S2", "S3", "S4")}
    # Games margin per scenario = CENTER + breakability-scaled SHAPE.
    #   CENTER = the player's own holds+breaks games edge (unconditional mean) when
    #     supplied, else the tour mean. It already nets out break-backs.
    #   SHAPE  = how far each scenario sits from the center. The fitted margins bake in
    #     the tour-average straight-set win (~+5 ATP = ~1.25 breaks/set), which is too
    #     WIDE for a tiebreak grinder (7-6 7-6 = +2) and too NARROW for a blowout
    #     (6-2 6-2 = +8). A break only widens the margin if it STICKS, so the SPREAD
    #     has to track how breakable THIS match is. bk_scale sizes the fitted shape so a
    #     straight-set win margin lands at ~10·sets·(1 − mean_hold): 0.90→+2, 0.80→+4,
    #     0.60→+8. Scaling the shape (not the center) leaves the mean = player edge for
    #     any bk_scale, so breakability moves the SPREAD only. bk_scale=1 when unknown.
    m_tour = sum(p[s] * fitted_margin[s] for s in ("S1", "S2", "S3", "S4"))
    center = float(player_games_margin) if player_games_margin is not None else m_tour
    # ── A CLEAR FAVOURITE CANNOT HAVE A BELOW-AVERAGE GAMES MARGIN ───────────
    # player_games_margin is built from SEASON hold rates, which describe each
    # player against their AVERAGE opponent — not against this one. In a big
    # mismatch that understates the margin badly, because the favourite holds far
    # more and breaks far more than their season line. Pegula (WTA #3) vs Kenin
    # (#110) at a 98.4% market-anchored win probability produced a center of 2.2
    # — a 7-6 7-6 margin — and a Fantasy Score of 19.0 against a 25 line. A real
    # 6-3 6-0 scores exactly 25.
    #
    # The arithmetic makes it worse on the WTA side. The center reduces to
    # S·(2·hold_player − hold_opp − 1) + breaks, and that middle term is ~0.00 at
    # ATP hold rates (0.85 vs 0.70) but ~−0.20 at WTA rates (0.70 vs 0.60), so it
    # subtracts on every women's match.
    #
    # m_tour is ALREADY conditioned on the win probability (the scenario weights
    # p[s] are functions of p_sel), so it is the right floor: whatever else is
    # true, a player the market makes a heavy favourite should not be projected
    # below the average margin for their own win probability. Verified one-sided
    # — Medvedev at 0.977 computes 7.38 against an m_tour of 4.59 and is left
    # untouched, so the hold rates can still add information ABOVE the fit; they
    # just can no longer subtract below it.
    #
    # Gated to CLEAR FAVOURITES. Applied to underdogs it would lift a legitimate
    # blowout-loss margin (Molcan −6.42 → −1.23) and damage UNDER picks that
    # currently work, so the blast radius is deliberately the half of the board
    # where the failure was demonstrated.
    if player_games_margin is not None and p_sel >= FS_MARGIN_FLOOR_MIN_WP:
        if center < m_tour:
            center = m_tour
    bk_scale = 1.0
    if isinstance(mean_hold, (int, float)) and fitted_margin["S1"] > 1e-6:
        # RELATIVE TO THE TOUR'S OWN REFERENCE HOLD (FREEZE_LOG 28). The absolute
        # target 10·sets·(1 − hold) puts an exactly average ATP match (hold 0.80)
        # at a +4.0 straight-sets margin against the FITTED 5.38, so every ATP
        # spread was shrunk 26% — straight-set wins scored too low and the
        # straight-set-loss band too high, tilting ATP favourites UNDER. At the
        # tour reference the fitted shape now stands (scale 1.0); more breakable
        # matches widen it and tighter ones narrow it, in proportion.
        _ref_hold = _P3_HOLD_REF.get(str(tour or "ATP").upper(), 0.75)
        if FS_BK_RELATIVE and 0.0 < _ref_hold < 1.0:
            bk_scale = max(0.30, min(2.0, (1.0 - float(mean_hold)) / (1.0 - _ref_hold)))
        else:
            tgt = max(float(need), min(5.0 * need, 10.0 * need * (1.0 - float(mean_hold))))
            bk_scale = max(0.30, min(2.0, tgt / fitted_margin["S1"]))

    p_over = 0.0
    fs_mean = 0.0
    breakdown = {}
    for s in ("S1", "S2", "S3", "S4"):
        _lo, _hi = margin_bounds[s]
        games_margin_mu = max(_lo, min(_hi, center + bk_scale * (fitted_margin[s] - m_tour)))
        # Aces / DF enter at FACE VALUE: PrizePicks scores each ace +0.5 and each
        # double fault −0.5, and the projection IS the match expectation, so 8 aces =
        # +4.0 FS in every scenario. (Was scaled by scenario set-count, which damped
        # the ace weight in the common 2-set scenario — 8 aces became ~+2.5. The user
        # reads FS as "projection in, 0.5 each out"; no scaling, no cap on ace weight.)
        a_mu, d_mu = ace_proj, d_by[s]
        # Poisson-style variance approximation for counts (var ≈ mean, floored),
        # unless the count model supplies its own: the point-level model's
        # negative binomial (FREEZE_LOG 49) carries the big-ace games a Poisson
        # spread leaves out. A scenario's double-fault variance scales with its
        # own count.
        a_var = (float(ace_var) if isinstance(ace_var, (int, float)) and ace_var > 0
                 else max(a_mu, 0.5))
        d_var = ((float(df_var) * (d_mu / float(df_proj)) if df_proj else float(df_var))
                 if isinstance(df_var, (int, float)) and df_var > 0
                 else max(d_mu, 0.5))
        fs_mu = (10.0 + games_margin_mu + 3.0 * set_margin[s] + 0.5 * (a_mu - d_mu))
        fs_var = games_var[s] + 0.25 * (a_var + d_var)
        fs_sd = fs_var ** 0.5
        po_s = _norm_sf(prop_line, fs_mu, fs_sd)
        p_over += p[s] * po_s
        fs_mean += p[s] * fs_mu
        breakdown[s] = {"p": round(p[s], 4), "fs_mu": round(fs_mu, 2),
                        "fs_sd": round(fs_sd, 2), "p_over": round(po_s, 4)}
    p_over = max(0.0, min(1.0, p_over))
    return {
        "p_over": p_over, "p_under": 1.0 - p_over,
        "mixture_mean": fs_mean,
        "p_win_match": round(p_sel, 4),
        "scenario_probs": {k: round(v, 4) for k, v in p.items()},
        "scenario_breakdown": breakdown,
    }


def fs_fair_line(p_sel, ace_proj, df_proj, expected_sets, tour="ATP",
                 match_format="best_of_3", player_games_margin=None, mean_hold=None,
                 hold_gap=None, ace_var=None, df_var=None, levels=None, df_svc=None):
    """Median (fair line) of the FS scenario mixture — the displayed projection."""
    return _mixture_median(
        lambda x: fantasy_score_mixture(p_sel, ace_proj, df_proj, expected_sets, x,
                                        tour, match_format,
                                        player_games_margin=player_games_margin,
                                        mean_hold=mean_hold,
                                        hold_gap=hold_gap, ace_var=ace_var,
                                        df_var=df_var, levels=levels,
                                        df_svc=df_svc)["p_over"],
        -10.0, 45.0)


def project_fantasy_score(p_sel, ace_proj, df_proj, expected_sets, prop_line,
                          tour="ATP", match_format="best_of_3", player_name="",
                          player_games_margin=None, mean_hold=None, hold_gap=None,
                          trace: list = None, ace_var=None, df_var=None,
                          levels=None, df_svc=None) -> dict:
    """Project a player's Fantasy Score via the scenario mixture. Returns the
    displayed projection (mixture mean) plus p_over / p_under and the implied
    match claim, mirroring the PTGW contract so main.py can grade it identically.

    player_games_margin (optional): the player's match games won − lost from holds +
    break-points-won — makes the games component player-specific (see
    fantasy_score_mixture). ace_var / df_var (optional): the count model's own
    variances (FREEZE_LOG 49); None keeps the Poisson spread."""
    mix = fantasy_score_mixture(p_sel, ace_proj, df_proj, expected_sets, prop_line,
                                tour=tour, match_format=match_format,
                                player_games_margin=player_games_margin,
                                mean_hold=mean_hold, hold_gap=hold_gap,
                                ace_var=ace_var, df_var=df_var,
                                levels=levels, df_svc=df_svc)
    # DISPLAYED projection = the MEDIAN (fair line), not the mean: FS is bimodal
    # and the mean lands in the empty valley between the win and loss bands — a
    # score that almost never occurs. The median IS a real, 50/50 value. The mean
    # is retained internally as fs_mixture_mean.
    fair_line = fs_fair_line(p_sel, ace_proj, df_proj, expected_sets, tour, match_format,
                             player_games_margin=player_games_margin, mean_hold=mean_hold,
                             hold_gap=hold_gap, ace_var=ace_var, df_var=df_var,
                             levels=levels, df_svc=df_svc)
    projection = fair_line
    who = player_name or "player"
    lean = "OVER" if mix["p_over"] >= 0.5 else "UNDER"
    line = prop_line or 0
    # Claim + line-position are DERIVED from which scenarios clear the line — never
    # a static over/under -> win/lose mapping (that mapping is invalid for FS: the
    # line can sit INSIDE the win bands).
    claim, line_position, proj_band, line_band, divergent = _fs_describe(
        lean, line, projection, mix["scenario_breakdown"], who)
    _trace(trace, "FS_scenario_mixture",
           {"line": prop_line, "p_win_match": mix["p_win_match"],
            "ace_proj": round(ace_proj, 2) if isinstance(ace_proj, (int, float)) else ace_proj,
            "df_proj": round(df_proj, 2) if isinstance(df_proj, (int, float)) else df_proj,
            "scenario_probs": mix["scenario_probs"],
            "scenario_breakdown": mix["scenario_breakdown"],
            "proj_band": proj_band, "line_band": line_band, "divergent": divergent},
           round(mix["p_over"], 4), round(projection, 2),
           "FS = 10 + games_margin + 3·set_margin + 0.5(aces−DF); P(over %.1f)=%.3f "
           "= Σ P(scenario)·P(FS>line|scenario); %s; %s"
           % (prop_line or 0, mix["p_over"], line_position,
              "MODEL/BOOK OUTCOME DISAGREEMENT (proj band %s vs line band %s)"
              % (proj_band, line_band) if divergent else "proj & line agree on the outcome band"))
    _trace(trace, "projector_output", {"chain_result": round(projection, 3)},
           projection, round(projection, 1),
           "END OF THE PROJECTOR — main.py maps confidence from p_over")
    return {
        "projection": round(projection, 1),
        "fs_p_over": round(mix["p_over"], 4),
        "fs_p_under": round(mix["p_under"], 4),
        "fs_p_win_match": mix["p_win_match"],
        "fs_scenario_probs": mix["scenario_probs"],
        "fs_scenario_breakdown": mix["scenario_breakdown"],
        "fs_fair_line": fair_line,
        "fs_mixture_mean": round(mix["mixture_mean"], 2),
        "fs_implied_claim": claim,
        "fs_line_position": line_position,
        "fs_proj_band": proj_band,
        "fs_line_band": line_band,
        "fs_divergent": divergent,
        "lean": "",
    }


def project_player_games_won(
    player_stats: dict,
    opponent_stats: dict,
    surface: str,
    cpr: float,
    games_combined: float,
    bp_won: float,
    p1_win_prob: float,
    p2_win_prob: float,
    expected_sets: float,
    tour: str = "ATP",
    match_format: str = "best_of_3",
    prop_line: float = None,
    trace: list = None,
    levels=None,
) -> dict:
    """Project how many INDIVIDUAL games the SELECTED player wins in the match
    (distinct from the combined Total Games prop).

    `levels` (player, opponent) — 365-day levels for the level-aware scenario
    games (FREEZE_LOG 65); None leaves them pooled.

    Built from the match's SET STRUCTURE so the two players' projections are
    physically self-consistent — they imply the SAME number of sets and always
    reconcile to the combined Total Games (player + opponent == combined).

    The key constraint a naive hold/break split misses: the match winner ALWAYS
    wins at least (sets-to-win × 6) games — 18 in a best-of-5, 12 in a best-of-3
    — because every set won needs ≥6 games. So a favourite expected to win must
    clear that floor; the loser gets the rest. A simple per-game share put the
    favourite BELOW the floor (e.g. 17 in a BO5) while giving the loser too many
    (14) — numbers that imply different set counts and can't both be true.

    Method:
      • avg games/set      = combined / expected_sets
      • set winner/loser   = ~6.x and the remainder (a 6-4 / 7-5 style set)
      • favourite's sets   = (sets-to-win) when they win the match, a fraction of
                             (sets-to-win − 1) when they lose it (win-prob driven)
      • favourite_games    = (sets they win)·winner_gps + (sets they lose)·loser_gps
      • opponent_games     = combined − favourite_games   (exact reconciliation)
    Surface/court speed and win probability are already embedded in the combined
    total, the expected sets and the win prob. Returns the projection plus a
    held/broken breakdown (kept proportional to the players' hold/break profile)
    and the supporting hold/break rates for display.
    """
    games_combined = _safe(games_combined, 0.0)
    service_games = games_combined / 2.0                # player serves ~half the games

    # Surface GAME-hold rates: convert service-POINTS-won (the proxy) into the
    # probability of holding a service GAME (iid-point model). e.g. 66% of points
    # won ≈ 85% of games held — used for the held/broken display breakdown.
    game_hold = max(0.40, min(0.97, _game_win_prob(_hold_rate_proxy(player_stats))))
    opp_hold_rate = max(0.40, min(0.97, _game_win_prob(_hold_rate_proxy(opponent_stats or {}))))

    # ── Set-structure split ──────────────────────────────────────────────────
    need = 3 if match_format == "best_of_5" else 2      # sets to win the match
    es = max(_safe(expected_sets, need + 0.3), need + 0.15)
    avg_gps = (games_combined / es) if es > 0 else 9.5  # games per set
    winner_gps = min(7.0, max(6.0, 0.55 * avg_gps + 0.80))   # set winner's games
    loser_gps = max(2.0, avg_gps - winner_gps)               # set loser's games

    p_sel = _safe(p1_win_prob, 50.0) / 100.0
    p_sel = max(0.02, min(0.98, p_sel))
    p_fav = max(p_sel, 1.0 - p_sel)                     # the favourite's win prob
    sel_is_fav = p_sel >= 0.5

    # Sets the FAVOURITE wins over the whole match: exactly `need` when they win
    # it (prob p_fav); a fraction of (need-1) on the occasions they lose it.
    fav_set_wins = p_fav * need + (1.0 - p_fav) * (need - 1) * 0.55
    fav_set_losses = max(0.0, es - fav_set_wins)
    fav_games = fav_set_wins * winner_gps + fav_set_losses * loser_gps
    fav_games = max(0.0, min(fav_games, games_combined))    # safety bound
    opp_games = games_combined - fav_games

    projection = fav_games if sel_is_fav else opp_games
    _pre_floor = projection
    projection = max(4.5, projection)                   # floor — even a swept loser wins a few

    # ── Scenario-mixture P(over) — the STRUCTURAL replacement for mean-vs-line ──
    # The point estimate above (`projection`) is retained only as a display value
    # and for backward compatibility. Grading no longer compares it to the line;
    # instead we compute P(games > line) from the four-scenario mixture, which is
    # the correct instrument for a bimodal distribution. Confidence (confidence.py)
    # and the lean (main.py) now read `p_over` from here — NOT projection vs line.
    mix = None
    # Breakability (shared 3-set overlay): mean service-hold fraction of the two.
    _pg_hp = player_stats.get("service_games_won_pct")
    _pg_ho = opponent_stats.get("service_games_won_pct")
    _pg_mean_hold = (((_pg_hp + _pg_ho) / 2.0) / 100.0
                     if isinstance(_pg_hp, (int, float)) and isinstance(_pg_ho, (int, float))
                     else None)
    # Hold ASYMMETRY — independent of the level. 70/70 and 85/55 average the
    # same but are different matches (grind vs blowout).
    _pg_hold_gap = (abs(_pg_hp - _pg_ho) / 100.0
                    if isinstance(_pg_hp, (int, float)) and isinstance(_pg_ho, (int, float))
                    else None)
    # Tour LEVEL for the total->p3 mapping. competition_level is each player's mean
    # comp_tier across their record; >= 2.5 is main tour, below that challenger
    # (src/constants.py::tier_proxy_rank uses the same boundary). Averaging the two
    # sides describes the MATCH, not either player. Missing data -> "main", the
    # larger and better-fitted segment.
    _pg_lvl = _match_level(player_stats, opponent_stats)
    if isinstance(prop_line, (int, float)) and prop_line > 0:
        # The scenario probabilities no longer take their 3-set LEVEL from the
        # Total Games projection (FREEZE_LOG 26): inverting a mismatch's total
        # against the population two-set mean drove BOTH three-set legs to the
        # 0.12 floor (ATP p 0.80: 0.197/0.557 -> 0.12/0.12, P(over 12.5) 0.568
        # -> 0.479, the lean flipped), and that projection carries its own input
        # faults. Fantasy Score and Break Points never coupled, so one match now
        # has ONE set of scenario probabilities. PTGW_P3_FROM_TOTAL=1 restores it.
        _gc_p3 = games_combined if PTGW_P3_FROM_TOTAL else None
        mix = ptgw_scenario_mixture(p_sel, prop_line, tour=tour, match_format=match_format,
                                    mean_hold=_pg_mean_hold, hold_gap=_pg_hold_gap,
                                    games_combined=_gc_p3, level=_pg_lvl,
                                    levels=levels)
        # DISPLAYED projection = the mixture MEAN, RENORMALISED so the two
        # players' projections add up to the match that was actually modelled.
        #
        # THIS WAS THE MEDIAN, on the reasoning that a bimodal distribution's
        # mean sits in the valley between its bands. That reasoning does not
        # survive the numbers. The median of a two-band mixture is whichever
        # band happens to contain the 50% mark, so it is a STEP FUNCTION of the
        # win probability rather than a projection:
        #
        #     p_win 0.40 -> 5.3 games        p_win 0.45 -> 9.4 games
        #
        # A five-point move in win probability swung it 4.1 games, and EVERY
        # favourite from 52% to 80% received the identical 12.0 — once the win
        # band owns the median it pins there and stops responding. Sakkari at
        # 29.7% sat deep in the flat part and was projected 4.0 games, a 6-2 6-2
        # sweep, in a match she took a set off Swiatek in.
        #
        # It also broke the invariant this function's docstring promises. At
        # p_sel = 0.50 BOTH players were projected 12.0 games — a 24-game match
        # whose combined total was 18.5.
        #
        # The mean is continuous and monotonic in p_sel and never pins. It has
        # one flaw: the raw scenario fit under-counts, own + opponent summing to
        # 16.4 against a combined 18.5 — a CONSTANT -2.1 at every win
        # probability, which is a missing normalisation rather than a modelling
        # error. Scaling both sides onto games_combined removes it and makes
        # `player + opponent == games_combined` true BY CONSTRUCTION.
        #
        # The lean is unaffected either way: it reads p_over from the mixture
        # (main.py::_ptgw_lean), never this number.
        _own_mean = mix["mixture_mean"]
        _opp_mean = ptgw_scenario_mixture(
            1.0 - p_sel, prop_line, tour=tour, match_format=match_format,
            mean_hold=_pg_mean_hold, hold_gap=_pg_hold_gap,
            games_combined=_gc_p3,
            level=_pg_lvl,
            levels=(tuple(reversed(levels)) if levels is not None else None))["mixture_mean"]
        _pair_mean = _own_mean + _opp_mean
        if _pair_mean > 1e-6 and games_combined > 0:
            projection = _own_mean * (games_combined / _pair_mean)
        else:
            projection = _own_mean
        # NO 4.5 FLOOR ON THIS PATH. That floor ("even a swept loser wins a few
        # games") was written for the median, which could collapse into the
        # loss band and needed catching. The renormalised mean cannot collapse,
        # and on a short match the floor states something physically impossible:
        # at a combined 14 games the winner took 12, so the loser won 2 — the
        # floor would insist on 4.5. Renormalisation already bounds this to
        # [0, games_combined]; that is the only constraint the scoreline
        # actually imposes.
        projection = max(0.0, min(projection,
                                  games_combined if games_combined > 0 else projection))
        fair_line = projection
        _trace(trace, "PTGW_scenario_mixture",
               {"line": prop_line,
                "p_win_match": mix["p_win_match"],
                "scenario_probs": mix["scenario_probs"],
                "p3_win": mix["p3_win"], "p3_lose": mix["p3_lose"],
                "over_contrib": mix["over_contrib"],
                "own_mean": round(_own_mean, 2), "opponent_mean": round(_opp_mean, 2),
                "renorm_factor": round((games_combined / _pair_mean) if _pair_mean else 1.0, 4),
                "mixture_mean": round(mix["mixture_mean"], 2)},
               round(mix["p_over"], 4), round(projection, 2),
               "P(over %.1f) = Σ P(scenario)·P(games>line|scenario) = %.3f; displayed "
               "projection = mixture mean %.2f renormalised onto the combined total "
               "(%.1f) so player + opponent == combined -> %.2f"
               % (prop_line, mix["p_over"], _own_mean, games_combined, projection))

    # ── Component trace ──────────────────────────────────────────────────────
    # PTGW had NO trace coverage: its projection comes from here, but only aces
    # and break points were instrumented. The FINAL assertion in main.py caught it
    # honestly — debug=true 500'd on this prop because the last traced value never
    # matched the served projection. That is the guard working; this is the fix.
    # PTGW consumes the Total Games projection's win prob / expected sets, so those
    # inputs are shown rather than recomputed.
    _trace(trace, "PTGW_inputs",
           {"games_combined": round(games_combined, 2),
            "expected_sets": round(es, 2),
            "player_win_prob": round(p_sel * 100, 1),
            "player_is_favourite": sel_is_fav,
            "bp_won_component": bp_won},
           round(games_combined, 2), round(games_combined, 2),
           "from the Total Games projection — PTGW splits that combined total "
           "between the two players; it does not re-derive it")
    _trace(trace, "PTGW_games_per_set",
           {"avg_games_per_set": round(avg_gps, 2),
            "set_winner_games": round(winner_gps, 2),
            "set_loser_games": round(loser_gps, 2)},
           round(avg_gps, 2), round(avg_gps, 2),
           "combined / expected_sets, split into a winner's and loser's share")
    _trace(trace, "PTGW_set_split",
           {"favourite_set_wins": round(fav_set_wins, 2),
            "favourite_set_losses": round(fav_set_losses, 2),
            "favourite_games": round(fav_games, 2),
            "opponent_games": round(opp_games, 2)},
           round(fav_games, 2), round(_pre_floor, 2),
           "favourite_games + opponent_games == games_combined exactly; the "
           "SELECTED player takes whichever side they are on")
    _trace(trace, "PTGW_floor",
           {"pre_floor": round(_pre_floor, 2)},
           4.5, round(projection, 2),
           "floor 4.5 — even a swept loser wins a few games%s"
           % (" [FLOOR BIT]" if projection > _pre_floor + 1e-9 else ""))
    _trace(trace, "projector_output", {"chain_result": round(projection, 3)},
           projection, round(projection, 1),
           "END OF THE PROJECTOR — NOT the final number; main.py may still apply "
           "post-projector modifiers (see the steps below and the real FINAL)")

    # Held / broken breakdown for display — split the projection in proportion to
    # the player's actual hold vs break tendency, so it sums to the projection
    # and never goes negative.
    raw_holds = service_games * game_hold
    raw_breaks = service_games * (1.0 - opp_hold_rate)
    raw_total = raw_holds + raw_breaks
    if raw_total > 0:
        games_held = projection * (raw_holds / raw_total)
        games_broken = projection - games_held
    else:
        games_held = projection
        games_broken = 0.0

    hold_rate = game_hold
    break_rate = (1.0 - opp_hold_rate) * 100.0

    logger.info(
        "PLAYER_GAMES_WON | combined=%.1f es=%.2f gps=%.1f(W%.1f/L%.1f) p_sel=%.0f%% "
        "fav_sets=%.2f sel_is_fav=%s -> proj=%.1f | held=%.1f broken=%.1f fmt=%s",
        games_combined, es, avg_gps, winner_gps, loser_gps, p_sel * 100,
        fav_set_wins, sel_is_fav, projection, games_held, games_broken, match_format,
    )

    return {
        "projection":     round(projection, 1),
        "games_held":     round(games_held, 1),
        "games_broken":   round(games_broken, 1),
        "hold_rate":      round(hold_rate * 100, 1),
        "opp_hold_rate":  round(opp_hold_rate * 100, 1),
        "break_rate":     round(break_rate, 1),
        "games_combined": round(games_combined, 1),
        "expected_sets":  expected_sets,
        "p1_win_prob":    p1_win_prob,
        "p2_win_prob":    p2_win_prob,
        "is_bo5":         match_format == "best_of_5",
        "lean":           "",
        # Scenario-mixture outputs (None when no line was supplied — e.g. a bare
        # projection request). p_over is the sole grading input for PTGW.
        "ptgw_p_over":       (round(mix["p_over"], 4) if mix else None),
        "ptgw_p_under":      (round(mix["p_under"], 4) if mix else None),
        "ptgw_p_win_match":  (mix["p_win_match"] if mix else None),
        "ptgw_scenario_probs": (mix["scenario_probs"] if mix else None),
        "ptgw_mixture_mean": (round(mix["mixture_mean"], 2) if mix else None),
    }


def project_total_games(
    player_stats: dict,
    opponent_stats: dict,
    surface: str,
    h2h_games_avg: float = None,
    h2h_games_n: int = 0,         # H2H meetings with a total-games count
    tour: str = "ATP",
    court: str = "",
    player_ta: dict = None,
    opponent_ta: dict = None,
    match_format: str = "best_of_3",
    p1_win_prob_override: float = None,
    expected_sets_override: float = None,   # SHADOW ONLY (FREEZE_LOG 17): replaces the bucketed sets
    cpr_override: float = None,             # the request's resolved pace (FREEZE_LOG 26)
) -> dict:
    """`p1_win_prob_override` (0-1) replaces the model's own win-probability
    estimate for the LENGTH calculation. `expected_sets_override` (shadow signal
    layer only, no production caller) replaces the bucketed expected sets with a
    market-implied value, clamped to the format's mathematical ceiling.

    It exists because the caller may hold a better number than this function
    can compute — specifically the de-vigged market moneyline. Without it the
    two halves of a PTGW projection disagreed about the same match: the scenario
    mixture keyed off a market-anchored 8% while the length model used its own
    stats-based read, saw a competitive matchup, and returned ~24 games. Mirra
    Andreeva beat Oleksandra Oliynykova 6-1 6-0 — thirteen.
    """
    ta_used = False
    ta_surface_matches = 0

    # ── Sofascore hold rates ──────────────────────────────────────────────────
    p1_srv_ss = _safe(player_stats.get("first_serve_pts_won"), 72.0)
    p2_srv_ss = _safe(opponent_stats.get("first_serve_pts_won"), 72.0)
    combined_hold_ss = (p1_srv_ss + p2_srv_ss) / 2
    # ── THE FIT'S OWN UNIT: SERVICE GAMES HELD (2026-10-18, FREEZE_LOG 26) ──
    # _GPS_FIT was fitted on the in-match combined HOLD — service GAMES won, ATP
    # mean 79.9%, WTA 64.5% — but was fed first-serve POINTS won (~72-75) and,
    # at 70% weight, Tennis Abstract service POINTS won (~0.64). Every match was
    # read as low-hold: ATP 9.31-9.62 games/set where the right input gives
    # 9.87, 0.6-1.3 games a match short, and Player Total Games Won and Fantasy
    # Score inherit the length. Sofascore's service_games_won_pct is the fit's
    # own unit; points won are converted with the iid game model when it is
    # missing. TG_HOLD_GAMES_INPUT=0 restores the old input.
    _hg1, _hg2 = (player_stats.get("service_games_won_pct"),
                  opponent_stats.get("service_games_won_pct"))
    _games_unit = TG_HOLD_GAMES_INPUT
    if _games_unit and isinstance(_hg1, (int, float)) and isinstance(_hg2, (int, float))             and _hg1 > 0 and _hg2 > 0:
        combined_hold_ss = (float(_hg1) + float(_hg2)) / 2

    # ── TA hold rates: compute from first_in_pct, first_won_pct, second_won_pct
    p1_ta_surf = player_ta.get("surface_stats", {}).get(surface) if player_ta else None
    p2_ta_surf = opponent_ta.get("surface_stats", {}).get(surface) if opponent_ta else None

    def _ta_hold(surf_stats):
        if not surf_stats:
            return None
        fin = surf_stats.get("first_in_pct")
        fw  = surf_stats.get("first_won_pct")
        sw  = surf_stats.get("second_won_pct")
        if fin is None or fw is None or sw is None:
            return None
        return (fin / 100) * (fw / 100) + (1 - fin / 100) * (sw / 100)

    p1_ta_hold = _ta_hold(p1_ta_surf)
    p2_ta_hold = _ta_hold(p2_ta_surf)

    if p1_ta_hold is not None and p2_ta_hold is not None:
        if _games_unit:
            # Service POINTS won -> service GAMES held, the fit's unit (FREEZE_LOG 26).
            ta_combined_hold = ((_game_win_prob(p1_ta_hold) + _game_win_prob(p2_ta_hold)) / 2) * 100
        else:
            ta_combined_hold = ((p1_ta_hold + p2_ta_hold) / 2) * 100  # scale to % for formula
        ta_used = True
        ta_surface_matches = (
            (p1_ta_surf.get("matches", 0) or 0) + (p2_ta_surf.get("matches", 0) or 0)
        ) // 2

    # ── Blend hold rates ──────────────────────────────────────────────────────
    if ta_used:
        combined_hold = 0.70 * ta_combined_hold + 0.30 * combined_hold_ss
    else:
        combined_hold = combined_hold_ss

    p1_srv = p1_srv_ss  # keep for reporting
    p2_srv = p2_srv_ss

    # ── Games per set from combined hold rate — PER-TOUR EMPIRICAL FIT ───────
    games_per_set = _games_per_set(combined_hold, tour)

    # ── Expected sets — driven by win-probability gap, not flat tour avg ──
    p1_wr = _safe(player_stats.get("win_rate"), 50.0)
    p2_wr = _safe(opponent_stats.get("win_rate"), 50.0)
    # match_format is the source of truth (set by the caller; respects the ATP
    # Grand Slam Qualifying toggle), NOT the court alone.
    is_bo5 = (match_format == "best_of_5")
    _aff_detail = {}
    p_prob, o_prob, win_prob_gap = _estimate_win_prob(
        player_stats, opponent_stats,
        p_rank=player_stats.get("rank") or player_stats.get("currentRank"),
        o_rank=opponent_stats.get("rank") or opponent_stats.get("currentRank"),
        p_form=player_stats.get("form") or player_stats.get("recent_form"),
        o_form=opponent_stats.get("form") or opponent_stats.get("recent_form"),
        detail=_aff_detail,
    )
    # The caller's anchored probability wins when supplied — see the docstring.
    if isinstance(p1_win_prob_override, (int, float)) and 0.0 < p1_win_prob_override < 1.0:
        p_prob = p1_win_prob_override * 100.0
        o_prob = 100.0 - p_prob
        win_prob_gap = abs(p_prob - o_prob)
    exp_sets, comp_label = _expected_sets_from_gap(win_prob_gap, is_bo5)
    if isinstance(expected_sets_override, (int, float)) and expected_sets_override > 0:
        # Shadow-only override (see the docstring); clamped like the buckets.
        _lo, _hi = (3.0, 4.125) if is_bo5 else (2.0, 2.5)
        exp_sets = max(_lo, min(_hi, float(expected_sets_override)))
        comp_label = "override:%s" % comp_label
    avg_hist_sets = _AVG_HISTORICAL_SETS.get(tour, 2.45)

    logger.info(
        "GAMES_EXPSETS | p1=%s p2=%s | bo5=%s | p_wr=%.1f o_wr=%.1f | "
        "win_prob_gap=%.1fpp | exp_sets=%.2f (%s) | gps=%.2f",
        player_stats.get("player_name", "?"), opponent_stats.get("player_name", "?"),
        is_bo5, p1_wr, p2_wr, win_prob_gap, exp_sets, comp_label, games_per_set,
    )

    # ── Lopsidedness (win-prob gap) games adjustment (2026-07-29, user) ──────────
    # The hold-based games/set fit is a weak conditional mean (R^2 ~0.1) that ignores
    # HOW lopsided the match is. A heavy favorite blows out — 6-1/6-2 sets are ~7
    # games, not the ~9 tour average — so the projection ran 2-4 games high and leaned
    # OVER, which lost (exposed on unanchored lower-tier matches with no market total
    # to correct it, e.g. Sara Sorribes Tormo at Targu Mures). expected_sets already
    # trims SETS for lopsided matches; this trims GAMES-PER-SET too. Floor 6.5 (a set
    # is first to 6). win_prob_gap is in percentage points (gap >40 = big favorite).
    # CAP RAISED FROM 1.8 TO 3.2. The floor below is 6.5 games per set, which is
    # the true minimum (6-1 6-0 is 6.5). A 1.8 cap could not reach it from a ~9.5
    # baseline, so the most lopsided matches in tennis were floored at roughly
    # 7.7 games per set — about 16 games — when the real answer is 13. The cap
    # was doing the floor's job badly; the floor does it exactly.
    # MEASURED 2026-09-03 — NOT APPLIED TO BEST-OF-FIVE. Across 2,124 completed
    # ATP Grand Slam best-of-five matches (five seasons, retirements excluded),
    # games-per-set inside a straight-sets win is FLAT against dominance:
    #
    #     rank gap 0-20   loser 10.24 -> 28.86 total / 3 sets = 9.62 gps
    #     rank gap 250+   loser 10.16 -> 28.78 total / 3 sets = 9.59 gps
    #
    # A mismatch removes SETS, which expected_sets already prices; it does not
    # compress the games inside a set. Trimming both charged the same shortening
    # twice, and at slam gaps the second charge is large: Schoolkate (gap 68.8pp)
    # lost 2.34 gps, taking the match total from 33.2 to 22.4 -- below almost
    # every real best-of-five, where even a straight-sets rout totals 28.66.
    #
    # That number is then consumed by project_player_games_won as
    # games_combined, where avg_gps = total/expected_sets = 6.79, the winner is
    # floored at 6.0 games per set, and the LOSER receives the remainder --
    # 0.79 games per lost set. Hence UNDER 15.5 at proj 5 and UNDER 10.5 at
    # proj 3, when a straight-sets BO5 loser really averages 10.16 games and
    # only 6.2% win fewer than six.
    #
    # Left ON for best-of-three: it was fitted there (Sorribes Tormo at Targu
    # Mures, an unanchored lower-tier match) and the equivalent measurement for
    # BO3 has not been done. Set TG_LOPSIDED_BO5=1 to restore the old behaviour.
    # RECALIBRATED 2026-09-03 for best-of-three, from 9,840 completed WTA and ATP
    # main-tour BO3 matches (slams + WTA 1000 / ATP Masters, retirements out).
    # The effect is REAL here — unlike BO5, where it measured flat — but it is an
    # order of magnitude smaller than what was being applied:
    #
    #     WTA  gps  gap 0-20  9.38 -> gap 150+  9.13   (-0.25)
    #     ATP  gps  gap 0-20  9.92 -> gap 150+  9.71   (-0.21)
    #     (straight-sets only: WTA 9.27 -> 9.00, ATP 9.82 -> 9.54)
    #
    # So the most lopsided matches in tennis lose about a QUARTER of a game per
    # set. The old curve (0.05/pp, cap 3.2) subtracted 2.4 games per set at a
    # typical heavy-favourite gap of 70pp — roughly ten times the measured
    # effect, and ~5 games off a two-set total. The cap is now 0.35 with a
    # 0.005/pp slope, which reaches ~0.24 at a 70pp gap and ~0.34 at 90pp,
    # matching the measured range.
    #
    # The floor below (6.5) is now unreachable and kept only as a guard.
    _lopsided_bo5 = (os.getenv("TG_LOPSIDED_BO5", "0") or "0").strip() in ("1", "true", "True")
    _lopsided_gps = -min(0.35, max(0.0, win_prob_gap - 22.0) * 0.005)
    if _lopsided_gps < 0 and (not is_bo5 or _lopsided_bo5):
        games_per_set = max(6.5, games_per_set + _lopsided_gps)
        logger.info("TG_LOPSIDED | gap=%.1fpp | gps %+.2f (blowout = fewer games) -> %.2f",
                    win_prob_gap, _lopsided_gps, games_per_set)
    elif _lopsided_gps < 0:
        logger.info("TG_LOPSIDED | gap=%.1fpp | BO5 — gps trim %+.2f NOT applied "
                    "(expected_sets already prices the mismatch; measured flat at "
                    "9.6 gps across all rank gaps) -> %.2f",
                    win_prob_gap, _lopsided_gps, games_per_set)

    # ── Raw total games ───────────────────────────────────────────────────────
    proj = games_per_set * exp_sets

    # ── H2H blend at 35% if available ────────────────────────────────────────
    # ── H2H blend — SAMPLE-GATED (see _h2h_weight) ───────────────────────────
    # The heaviest H2H weight in the codebase (35%) and it was ungated: a single
    # prior meeting could move a total-games projection by more than a third.
    # NOTE the gate reads games_n, not stat_n — total games is derived from the
    # SCORE, so a meeting needs no parsed statistics to inform it. This is a
    # genuinely different (and usually larger) sample than the ace/DF basis, so
    # gating it on stat_n would discard meetings that are perfectly good here.
    _h2h_w_tg = _h2h_weight(0.35, h2h_games_n)
    if h2h_games_avg is not None and h2h_games_avg > 0 and _h2h_w_tg > 0:
        proj = proj * (1.0 - _h2h_w_tg) + h2h_games_avg * _h2h_w_tg
        logger.info("TG_H2H | avg=%.1f | %d meetings with games -> weight %.0f%%",
                    h2h_games_avg, h2h_games_n, _h2h_w_tg * 100)
    elif h2h_games_avg is not None and h2h_games_avg > 0:
        logger.info("TG_H2H_SKIPPED | avg=%.1f but only %s meeting(s) with games "
                    "(<%d) — H2H contributes nothing",
                    h2h_games_avg, h2h_games_n, H2H_MIN_MEETINGS)

    # ── ST Pace Index surface adjustment for total games per set ─────────────
    # Thresholds updated for the ST Pace Index scale (not the old CPR scale):
    #   ST ≤ 28  (Very Slow / low-Slow clay)  → +0.4 gps (longer rallies, more deuce)
    #            Examples: Barcelona 27.2, Hamburg 28.4, generic clay 26
    #   ST ≥ 42  (Fast — US Open 42.8, top hard courts) → −0.3 gps
    #   All others (Average incl. Roland Garros 37.7, Wimbledon 36.1) → neutral
    # THE REQUEST'S RESOLVED PACE (FREEZE_LOG 26). This read COURT_CPR with the
    # raw court string, so any venue Sofascore names differently from the table
    # ("Lisbon, Portugal", most clay Challengers and WTA 125s) fell to the
    # neutral 35 and lost the slow-clay +0.4 games/set — while Aces and Break
    # Points on the SAME request used the resolved 26. The same number also sets
    # match length for Player Total Games Won and Fantasy Score.
    from src.constants import COURT_CPR, GENERIC_SURFACE_CPR, resolve_court_name
    if isinstance(cpr_override, (int, float)):
        cpr = cpr_override
    else:
        _ck = resolve_court_name(court, tour, surface) if court else None
        cpr = (COURT_CPR[_ck] if _ck in COURT_CPR
               else GENERIC_SURFACE_CPR.get(surface, CPR_NEUTRAL))
    if cpr <= 28:
        gps_adj = 0.4
    elif cpr >= 42:
        gps_adj = -0.3
    else:
        gps_adj = 0.0
    proj += gps_adj * exp_sets

    env = detect_environment(player_stats, opponent_stats, surface=surface, tour=tour)

    p_matches = player_stats.get("matches_played", 0) or 0
    o_matches = opponent_stats.get("matches_played", 0) or 0
    conf = _confidence(p_matches, o_matches, h2h_games_avg is not None)

    # ── Confidence adjustment for TA sample size ──────────────────────────────
    if ta_used and ta_surface_matches < 20:
        conf = max(0, conf - 8)
    elif ta_used and ta_surface_matches > 50:
        conf = min(95, conf + 5)

    proj_no_h2h = games_per_set * exp_sets + gps_adj * exp_sets
    lean = "OVER" if proj > proj_no_h2h * 1.02 else "UNDER" if proj < proj_no_h2h * 0.98 else "NEUTRAL"

    return {
        "projection":          round(proj, 1),
        "lean":                lean,
        "confidence":          conf,
        "games_per_set":       round(games_per_set, 1),
        "expected_sets":       round(exp_sets, 2),
        "combined_hold":       round(combined_hold, 1),
        "p1_srv":              round(p1_srv, 1),
        "p2_srv":              round(p2_srv, 1),
        "format":              f"Best of {'5' if is_bo5 else '3'}",
        "environment":         env,
        "cpr":                 cpr,
        "ta_used":             ta_used,
        "ta_surface_matches":  ta_surface_matches,
        # Expected-sets exposure
        "competitiveness":     comp_label,
        "win_prob_gap":        round(win_prob_gap, 1),
        "p1_win_prob":         round(p_prob, 1),
        "p2_win_prob":         round(o_prob, 1),
        "avg_historical_sets": round(avg_hist_sets, 2),
        "is_bo5":              is_bo5,
        # Surface-affinity differential — carried out so the caller can apply the
        # underdog games-won confidence penalty and display the scores. PTGW takes
        # its win prob / expected sets from THIS projection, so the affinity shift
        # already flows into the underdog's games-won number.
        "p_affinity":          _aff_detail.get("p_affinity"),
        "o_affinity":          _aff_detail.get("o_affinity"),
        "affinity_gap":        _aff_detail.get("affinity_gap"),
        "affinity_shift":      _aff_detail.get("affinity_shift"),
    }


# ---------------------------------------------------------------------------
# Break Points Won  — 8-component formula
# ---------------------------------------------------------------------------
# Break Points Saved guards. The save rate is a DIVISOR in the identity below, so
# it is clamped away from 1.0 where a thin sample would otherwise explode the
# projection; the bounds sit outside any realistic tour save rate (~50-70%).
_BPS_SAVE_MIN, _BPS_SAVE_MAX = 0.30, 0.85
# Effective hold is likewise bounded — no server holds 0% or 100% of a match.
_BPS_HOLD_MIN, _BPS_HOLD_MAX = 0.45, 0.96
_BPS_GAMES_PER_SET = 9.5          # fallback only, when match length is unknown


def project_break_points_saved(
    player_stats: dict,
    opponent_stats: dict,
    tour: str = "ATP",
    match_format: str = "best_of_3",
    trace: list = None,
    breaks_anchor: float = None,   # opponent's projected Break Points Won
    p1_win_prob_override: float = None,   # the match's ONE shared win probability (FREEZE_LOG 18)
) -> dict:
    """Break Points Saved = (break points FACED) x (save rate).

    *** NOT BOARD-ELIGIBLE (2026-08-04). The volume input fails a consistency
    check and this is under rebuild — it is unmapped on the Underdog board. ***

    Within a single match, break points LOST equals games BROKEN exactly: losing
    a break point ends that service game, and a game can only be broken once.
    Measured across players, the two disagree badly — Draper 1.40x, Kostyuk
    1.29x, Swiatek 1.25x, Giron 1.16x, Sonego 1.06x, every one over-implying
    breaks. Because the identity is exact per match, that gap is a SAMPLE
    mismatch (bp_faced_count is only extractable from matches where Sofascore
    published the fraction, while service_games_won_pct is measured over all of
    them), not a modelling subtlety. Multiplying a raw faced-average by a raw
    save-rate therefore projects more breaks than the player's own hold rate
    admits. The fix is to anchor volume to games broken — which the hold rate
    measures well — and let the save RATE (stable) convert it, so the projection
    is consistent by construction.

    Inputs, both already fetched and surface-weighted:
      bp_faced_count  break points faced per match (point-level: 0-40 is three,
                      and deuce-game re-creations count again)
      bp_saved        the % of those they save

    BP faced is a MATCHUP quantity, not a property of the server alone: it is
    the opponent's returning that creates them. So the estimate blends the
    server's own faced-rate with the returner's own created-rate
    (return_bp_opportunities) — the same event counted from both ends. Where one
    side is missing the other carries it rather than the projection failing.

    Volume then scales by expected sets, exactly as the ace model does, since a
    longer match means more service games and therefore more chances to be broken.
    """
    is_bo5 = (match_format == "best_of_5")
    p_prob, o_prob, gap = _estimate_win_prob(
        player_stats, opponent_stats,
        p_rank=player_stats.get("rank") or player_stats.get("currentRank"),
        o_rank=opponent_stats.get("rank") or opponent_stats.get("currentRank"),
    )
    # The match's one shared win probability wins when supplied (FREEZE_LOG 18).
    if isinstance(p1_win_prob_override, (int, float)) and 0.0 < p1_win_prob_override < 1.0:
        p_prob = p1_win_prob_override * 100.0
        o_prob = 100.0 - p_prob
        gap = abs(p_prob - o_prob)
    expected_sets, comp_label = _expected_sets_from_gap(gap, is_bo5)
    avg_hist = _ACE_BO5_SETS.get(tour, 2.8) if is_bo5 else _ACE_AVG_HISTORICAL_SETS.get(tour, 2.35)
    sets_scale = expected_sets / max(avg_hist, 0.01)

    save_rate = _safe(player_stats.get("bp_saved"), None)
    if save_rate is None or save_rate <= 0:
        return {"projection": None, "reason": "no save-rate data"}
    # Clamp before it is used as a DIVISOR below: the identity blows up as the
    # save rate approaches 1, and a thin sample can produce exactly that.
    save_rate = max(_BPS_SAVE_MIN, min(_BPS_SAVE_MAX, save_rate / 100.0))

    # ── 1. SERVICE GAMES ─────────────────────────────────────────────────────
    # From the player's own historical match length, rescaled to how long THIS
    # match is expected to run. Each player serves about half the games.
    tmg = _safe(player_stats.get("total_match_games"), None)
    if tmg and tmg > 0:
        svc_games = (tmg * sets_scale) / 2.0
        svc_basis = "own total_match_games"
    else:
        svc_games = (expected_sets * _BPS_GAMES_PER_SET) / 2.0
        svc_basis = "tour-average games per set"

    # ── 2. EFFECTIVE HOLD — the matchup, not the server alone ────────────────
    # How often this player is broken depends on the RETURNER too. Shift their
    # own hold rate by how much better or worse the opponent returns than a
    # tour-average returner. The opponent's return stats arriving here are
    # already opponent-quality weighted upstream (return_games_won_pct carries
    # the weighted value, not the raw average), so a returner who piled up
    # breaks against weak servers does not inflate this.
    hold = _safe(player_stats.get("service_games_won_pct"), None)
    if hold is None or hold <= 0:
        return {"projection": None, "reason": "no hold-rate data"}
    hold = max(0.0, min(100.0, hold)) / 100.0
    tour_hold_ref = _P3_HOLD_REF.get(tour, 0.75)
    tour_ret_ref = 1.0 - tour_hold_ref
    opp_ret = _safe(opponent_stats.get("return_games_won_pct"), None)
    ret_edge = 0.0
    if opp_ret is not None and opp_ret > 0:
        ret_edge = (max(0.0, min(100.0, opp_ret)) / 100.0) - tour_ret_ref
    eff_hold = max(_BPS_HOLD_MIN, min(_BPS_HOLD_MAX, hold - ret_edge))

    # ── 3. BREAKS, THEN THE IDENTITY ─────────────────────────────────────────
    # BP lost == games broken, exactly, within a match. So faced follows from
    # broken and the save rate rather than being averaged independently — which
    # is what made the previous version imply more breaks than the hold rate
    # allowed (Draper 1.40x).
    # PREFERRED ANCHOR: the opponent's projected Break Points Won. A break point
    # the returner wins is one the server failed to save, and converting ends the
    # game, so their BP Won IS this player's breaks conceded — the same events
    # counted from the other side. Using it means the two markets can never
    # contradict each other on the same match, and it leans on the model's
    # best-graded prop instead of a hold-rate proxy. The hold-rate derivation
    # below stays as the fallback when that projection is unavailable.
    hold_derived = svc_games * (1.0 - eff_hold)
    if isinstance(breaks_anchor, (int, float)) and breaks_anchor > 0:
        games_broken = float(breaks_anchor)
        breaks_basis = "opponent's projected Break Points Won"
    else:
        games_broken = hold_derived
        breaks_basis = "derived from effective hold (no BP-won projection)"
    faced = games_broken / (1.0 - save_rate)
    proj = faced - games_broken          # == faced * save_rate, by construction

    _trace(trace, "bps_service_games",
           {"total_match_games": tmg, "basis": svc_basis,
            "expected_sets": expected_sets, "avg_historical_sets": avg_hist,
            "competitiveness": comp_label},
           round(sets_scale, 3), round(svc_games, 2),
           "service games this match — own match length rescaled to expected sets, halved")
    _trace(trace, "bps_effective_hold",
           {"own_hold_pct": round(hold * 100, 2),
            "opp_return_games_won_pct": opp_ret,
            "tour_return_ref_pct": round(tour_ret_ref * 100, 1),
            "return_edge_pp": round(ret_edge * 100, 2)},
           round(eff_hold, 4), round(games_broken, 2),
           "hold shifted by how the opponent returns vs a tour-average returner "
           "(their return stats are already opponent-quality weighted upstream)")
    _trace(trace, "bps_breaks_anchor",
           {"opp_bp_won_projection": breaks_anchor,
            "hold_derived_breaks": round(hold_derived, 2), "basis": breaks_basis},
           round(games_broken, 3), round(games_broken, 3),
           "breaks conceded = the OPPONENT's break points won (converting one ends "
           "the game), so the two markets are tied to the same event count")
    _trace(trace, "bps_identity",
           {"games_broken": round(games_broken, 3),
            "save_rate_pct": round(save_rate * 100, 2),
            "implied_bp_faced": round(faced, 2)},
           round(save_rate, 4), round(proj, 3),
           "BP lost == games broken exactly, so faced = broken/(1-save) and "
           "saved = faced - broken. Consistent by construction")
    return {
        "projection": round(proj, 1),
        "bps_faced_proj": round(faced, 2),
        "bps_games_broken": round(games_broken, 2),
        "bps_breaks_basis": breaks_basis,
        "bps_hold_derived_breaks": round(hold_derived, 2),
        "bps_service_games": round(svc_games, 2),
        "bps_effective_hold": round(eff_hold * 100, 1),
        "bps_save_rate": round(save_rate * 100, 1),
        "bps_basis": svc_basis,
        "expected_sets": expected_sets,
        "competitiveness": comp_label,
        "p1_win_prob": round(p_prob, 3),
        "p2_win_prob": round(o_prob, 3),
        "win_prob_gap": round(gap, 2),
    }


def project_break_points(
    player_stats: dict,
    opponent_stats: dict,
    player_all_stats: dict = None,   # all-surface stats (sanity check + C2 baseline)
    opponent_all_stats: dict = None, # all-surface opponent stats (C2 opp baseline)
    h2h_bp_avg: float = None,
    cpr_override: int = None,
    h2h_match_count: int = 0,
    player_ta: dict = None,
    opponent_ta: dict = None,
    surface: str = "Hard",
    tour: str = "ATP",
    opp_ss_matches: int = 0,
    match_format: str = "best_of_3",
    court: str = "",
    bp_prop_mode: bool = False,                 # enhancements gated to the BP prop
    bp_generated_quality_adj: float = None,      # Part 2: quality-adjusted BP gen
    bp_generated_raw: float = None,              # raw BP gen per match (display/conf)
    bp_forward_server_factor: float = 1.0,       # Part 2: current-opp serve-quality
    trace: list = None,                          # component trace (admin diagnostic)
    ta_conversion_blend: bool = True,            # SHADOW ABLATION ONLY (FREEZE_LOG 17): False skips the 35% TA conversion blend
    p1_win_prob_override: float = None,          # the match's ONE shared win probability (FREEZE_LOG 18)
) -> dict:
    """
    8-component break points won projection:

      base = C1(opp_bp_faced_surface)
           × C2(returner_creation_mult)
           × C3(player_conv_rate_60/40)
           × C4(serve_quality_adj)
           × C5(player_specific_surface_adj)
           × C6(cpr_mod)

      proj = (base + C7_momentum_bonus) × C8(format_mult)

    C8 = 1.0 for ALL matches — Sofascore per-match bp_faced already embeds
    the BO5 effect for GS players.  Momentum is additive BEFORE C8.
    """
    ta_used = False
    ta_surface_matches = 0
    used_opp_tour_avg  = False

    is_bo5 = (match_format == "best_of_5" and tour == "ATP")

    player_name = player_stats.get("player_name", "?")
    opp_name    = opponent_stats.get("player_name", "?")

    _p_all = player_all_stats   or {}
    _o_all = opponent_all_stats or {}

    tour_avg_bp = _tour_avg(tour, surface)["bp_faced_per_match"]
    cpr = cpr_override if cpr_override is not None else CPR_NEUTRAL

    logger.info(
        "BP_START | player=%s | opp=%s | surface=%s | tour=%s | "
        "format=%s | is_bo5=%s | court=%s | cpr=%d",
        player_name, opp_name, surface, tour,
        match_format, is_bo5, court or "generic", cpr,
    )

    # ═════════════════════════════════════════════════════════════════════════
    # COMPONENT 1 — Opponent BP faced per match on the selected surface
    #
    # Use the raw surface stat.  Per-match average already reflects however
    # many sets those historical matches lasted — never multiply by sets.
    # BO3/BO5 scaling is handled by C8 (match format multiplier), not here.
    #
    # Double-fault exception: if opp DF > 4/match AND bp_faced < 5, the stat
    # likely understates vulnerability — add 0.4 to compensate.
    # ═════════════════════════════════════════════════════════════════════════
    raw_opp_bp_faced     = opponent_stats.get("bp_faced_count")
    overall_opp_bp_faced = opponent_stats.get("overall_bp_faced_count")
    opp_surf_sample      = (opponent_stats.get("surface_matches", 0)
                            or opponent_stats.get("matches_played", 0) or 0)
    min_credible_bp      = tour_avg_bp * 0.25

    if raw_opp_bp_faced is not None and raw_opp_bp_faced >= min_credible_bp:
        # Credibility-weight small surface samples toward tour average.
        # A player with 2-3 clay matches can have a wildly unrepresentative
        # bp_faced stat (e.g. 17/match from three bad outings) that inflates C1.
        # Shrink toward tour_avg_bp proportional to sample size.
        surf_n = opp_surf_sample or 0
        if surf_n >= 10:
            raw_weight = 1.00
        elif surf_n >= 5:
            raw_weight = 0.60   # was 0.75 — more shrinkage for thin samples
        elif surf_n >= 3:
            raw_weight = 0.40   # was 0.55
        else:
            raw_weight = 0.20   # was 0.35 — maximum shrinkage for ≤ 2 matches
        c1_opp_bp_faced = raw_weight * raw_opp_bp_faced + (1.0 - raw_weight) * tour_avg_bp
        c1_source       = f"surface_blended(n={surf_n},w={raw_weight:.0%})"
    elif overall_opp_bp_faced is not None and overall_opp_bp_faced >= min_credible_bp:
        c1_opp_bp_faced = overall_opp_bp_faced
        c1_source       = "overall_fallback"
    else:
        c1_opp_bp_faced = tour_avg_bp
        c1_source       = "tour_avg"
        used_opp_tour_avg = True

    # Double-fault exception
    opp_df         = _safe(opponent_stats.get("double_faults"), 0.0)
    df_bonus_added = 0.0
    if opp_df > 4.0 and c1_opp_bp_faced < 5.0:
        df_bonus_added   = 0.4
        c1_opp_bp_faced += df_bonus_added

    # ── Surface-aware floor on the opportunity pool (C1) ──────────────────────
    # C1 is the opponent's BP faced per match — the pool of break chances this
    # player can convert. On clay/hard a reading far below tour average is
    # usually a data artifact (stat-rich-only subset, per-set mislabel, tiny
    # sample) — we floor it. But on GRASS a low BP-faced count is REAL signal:
    # grass is serve-dominant and produces genuinely few break chances, so a
    # 3-4/match reading is accurate, not noise. Flooring it there manufactures
    # a fake OVER edge by inflating the opportunity pool. So the floor is now
    # surface-relative:
    #   Clay  → 0.55 × tour avg  (clay breaks most; low reading = likely noise)
    #   Hard  → 0.50 × tour avg
    #   Grass → 0.25 × tour avg  (low readings are legitimate — barely floors)
    #   None/challenger default → 0.50 (hard)
    _c1_floor_mult = {"Clay": 0.55, "Hard": 0.50, "Grass": 0.25}.get(surface, 0.50)
    c1_floor = tour_avg_bp * _c1_floor_mult
    c1_floored = False
    if c1_opp_bp_faced < c1_floor:
        c1_floored = True
        c1_opp_bp_faced = c1_floor
        c1_source = f"{c1_source}+floor({c1_floor:.1f}@{_c1_floor_mult:.2f})"

    # ── Part 2/4: opportunity pool reflects BOTH sides + forward server quality
    # (Break Points prop only — gated so Player Total Games Won is unchanged).
    # The opponent's BP-faced says how many chances they concede; the player's
    # quality-adjusted BP-generated says how many they create. Blending the two
    # makes a high-volume opportunity creator project higher than a low-sample
    # one even off the same conversion rate. The forward factor then nudges for
    # the CURRENT opponent's serve quality (strong server → fewer chances).
    c1_pre_blend = c1_opp_bp_faced
    # 2026-10-17: in Break Points Won mode the pool is built AFTER C2 (below),
    # because the server half needs this returner's quality. See BP_C1_SYMMETRIC.
    _c1_symmetric = bool(bp_prop_mode and BP_C1_SYMMETRIC)
    if _c1_symmetric:
        pass
    elif bp_prop_mode and bp_generated_quality_adj is not None and bp_generated_quality_adj > 0:
        c1_opp_bp_faced = (0.5 * c1_opp_bp_faced + 0.5 * bp_generated_quality_adj) \
            * bp_forward_server_factor
        c1_source = (f"{c1_source}+gen_qadj({bp_generated_quality_adj:.1f})"
                     f"xfwd({bp_forward_server_factor:.2f})")
    elif bp_prop_mode and bp_forward_server_factor != 1.0:
        c1_opp_bp_faced *= bp_forward_server_factor
        c1_source = f"{c1_source}+fwd({bp_forward_server_factor:.2f})"

    logger.info(
        "BP_C1 | opp=%s | surf_raw=%s | overall=%s | opp_surf_n=%d | "
        "source=%s | c1=%.2f | floored=%s | opp_df=%.1f | df_bonus=%.1f | tour_avg=%.2f",
        opp_name, raw_opp_bp_faced, overall_opp_bp_faced, opp_surf_sample,
        c1_source, c1_opp_bp_faced, c1_floored, opp_df, df_bonus_added, tour_avg_bp,
    )

    # ═════════════════════════════════════════════════════════════════════════
    # COMPONENT 2 — Returner creation multiplier
    #
    # Compares the selected player's surface return pts won vs their career
    # overall return pts won average.  Good returners on a surface actively
    # create more BPs than the server's history alone suggests.
    #
    # > 5% above career → 1.08–1.15 (elite on this surface)
    # Within ±5%        → 1.00      (average)
    # > 5% below career → 0.88–0.95 (weaker on this surface)
    # ═════════════════════════════════════════════════════════════════════════
    p_ret1_surf = player_stats.get("return_first_serve_pts_won")
    p_ret2_surf = player_stats.get("return_second_serve_pts_won")
    p_ret1_all  = _p_all.get("return_first_serve_pts_won")
    p_ret2_all  = _p_all.get("return_second_serve_pts_won")

    c2_returner_mult = 1.0
    c2_delta_pct     = 0.0
    c2_source        = "default=1.0(no_career_data)"

    # Part 4: in BP-prop mode, drive C2 off RETURN GAMES WON % (surface vs career)
    # — a more direct measure of breaking than return points won. Fall back to the
    # return-points-won comparison when games-won is unavailable or non-BP mode.
    _rgw_surf = player_stats.get("return_games_won_pct") if bp_prop_mode else None
    _rgw_car  = _p_all.get("return_games_won_pct") if bp_prop_mode else None
    if bp_prop_mode and _rgw_surf is not None and _rgw_car and _rgw_car > 0:
        surf_ret_avg, career_ret_avg, c2_basis = _rgw_surf, _rgw_car, "rgw"
    elif p_ret1_surf is not None and p_ret1_all is not None and p_ret1_all > 0:
        surf_ret_avg   = (p_ret1_surf + p_ret2_surf) / 2 if p_ret2_surf else p_ret1_surf
        career_ret_avg = (p_ret1_all  + p_ret2_all)  / 2 if p_ret2_all  else p_ret1_all
        c2_basis = "retpts"
    else:
        surf_ret_avg = career_ret_avg = None
        c2_basis = "none"

    # Step 4: gate the boost/penalty on the TOUR average too, so a returner who
    # is above their own career but still below tour-average (or vice-versa)
    # isn't over/under-credited. A WTA returner judged only vs their career could
    # look "elite" while sitting at WTA-average; requiring both prevents that.
    _avgs = ATP_TOUR_AVERAGES if (tour or "ATP").upper() == "ATP" else WTA_TOUR_AVERAGES
    _tour_ret_avg = _avgs.get("return_games_won") if c2_basis == "rgw" else _avgs.get("return_pts_won")
    if surf_ret_avg is not None and career_ret_avg and career_ret_avg > 0:
        c2_delta_pct = (surf_ret_avg - career_ret_avg) / career_ret_avg
        _above_tour = (_tour_ret_avg is None) or (surf_ret_avg > _tour_ret_avg)
        _below_tour = (_tour_ret_avg is None) or (surf_ret_avg < _tour_ret_avg)
        if c2_delta_pct > 0.05 and _above_tour:
            # Upper bound trimmed 1.15 → 1.10 → 1.05. A 5% returner boost
            # on a specialist's best surface is realistic; larger values
            # compound too aggressively with C8 for heavy-favorite BO5 matches.
            excess           = c2_delta_pct - 0.05
            c2_returner_mult = min(1.05, 1.02 + excess * 0.6)
            c2_source        = f"above_career+tour({c2_delta_pct:+.1%},{c2_basis})"
        elif c2_delta_pct < -0.05 and _below_tour:
            deficit          = abs(c2_delta_pct) - 0.05
            c2_returner_mult = max(0.88, 0.95 - deficit * 1.4)
            c2_source        = f"below_career+tour({c2_delta_pct:+.1%},{c2_basis})"
        else:
            c2_source        = f"tour_gated({c2_delta_pct:+.1%},{c2_basis})"

    # ── ABSOLUTE TOUR-RELATIVE RETURN QUALITY (2026-09-03, user) ──────────────
    # Everything above measures a returner against THEMSELVES — their surface
    # form versus their own career — and uses the tour average only as a boolean
    # gate. So a returner who is simply weak in absolute terms scores 1.0, and
    # the projection treats them as tour-average.
    #
    # C1 is the opponent's break points faced AGAINST AN AVERAGE RETURNER, so
    # this is the missing half of the identity: how many chances THIS returner
    # actually converts out of that pool. Popyrin returns 13.43% of return games
    # against an ATP average of 20% — a third below tour — and came out of the
    # block above at exactly 1.00 (his surface-vs-career delta was -4.8%, inside
    # the +/-5% deadband). Betting his UNDER is betting a weak return game
    # against a strong server, and nothing in the chain expressed that.
    #
    # SHRUNK, and deliberately conservative. The raw ratio is 0.67 for Popyrin
    # and 1.76 for Svrcina; applying it whole would swing projections further
    # than a single-season return rate can justify, and return rates are not
    # opponent-adjusted (a Challenger returner faces weaker serves). K=0.5 with
    # a +/-25% bound is a first pass -- it needs the same leave-one-out fit the
    # hold side got before the coefficient is trusted. Set RET_TOUR_K=0 to
    # disable.
    #
    # Direction check on the two 9/3 picks with known outcomes: Popyrin
    # (weak returner) moves DOWN, strengthening the UNDER that won; Svrcina
    # (35.1% return games, well above the corrected 20% average) moves UP,
    # toward the OVER that was right. Both correct.
    # FITTED 2026-09-03 on 8,112 player-match observations (4,360 matches), each
    # using a LEAVE-ONE-OUT prior for both the returner's return rate and the
    # server's hold, so nothing is circular:
    #
    #   actual / server_side_prediction = 1.006 + 0.646 x (returner_ratio - 1)
    #
    # The 1.006 intercept says the server-side prediction is unbiased once the
    # returner is average, and the buckets are monotone across the range:
    #
    #   < 0.75x (weak)  0.811 | 0.90-1.10x  1.001 | > 1.25x (strong)  1.321
    #
    # 0.646, not the 0.5 first pass — that was shrunk out of a worry that
    # Challenger return rates would not transfer. The data says the returner
    # signal carries more than that. Bounds widened to match the measured
    # extremes (weak bucket 0.81, strong bucket 1.32) rather than the arbitrary
    # +/-25%. RET_TOUR_K=0 disables.
    _RET_TOUR_K = float(os.getenv("RET_TOUR_K", "0.646") or "0.646")
    if (_RET_TOUR_K > 0 and surf_ret_avg is not None
            and isinstance(_tour_ret_avg, (int, float)) and _tour_ret_avg > 0):
        _ratio = surf_ret_avg / _tour_ret_avg
        _c2_tour = max(0.75, min(1.35, 1.0 + _RET_TOUR_K * (_ratio - 1.0)))
        c2_returner_mult *= _c2_tour
        c2_source += f"+tour_rel(x{_c2_tour:.3f} @{surf_ret_avg:.1f}vs{_tour_ret_avg:.1f})"

    logger.info(
        "BP_C2 | player=%s | surf_ret=%.1f%% | career_ret=%.1f%% | "
        "delta=%.1f%% | c2=%.3f | source=%s",
        player_name,
        p_ret1_surf or 0.0, p_ret1_all or 0.0,
        c2_delta_pct * 100, c2_returner_mult, c2_source,
    )

    # ── THE SERVER HALF'S RETURNER FACTOR (2026-10-18, FREEZE_LOG 26) ────────
    # FREEZE_LOG 23 applied the full C2 to the opponent's break points faced.
    # But C2 compares a SURFACE return rate with an ALL-SURFACE tour average
    # (20 ATP / 32 WTA), and the server half is already the opponent's SURFACE
    # history — so clay was counted twice (an exactly average ATP returner read
    # 1.169 on clay, +8.5% on the pool) and grass inverted (0.752). The self-
    # relative piece (surface vs career, gated on that same all-surface average)
    # carries the same surface effect. The server half therefore takes ONLY the
    # fitted tour-relative piece, measured on the returner's CAREER rate:
    # how good a returner this is, independent of the surface the server's
    # history already reflects. Same coefficient and bounds as the fit.
    _c2_server_half = 1.0
    if (_RET_TOUR_K > 0 and isinstance(career_ret_avg, (int, float)) and career_ret_avg > 0
            and isinstance(_tour_ret_avg, (int, float)) and _tour_ret_avg > 0):
        _c2_server_half = max(0.75, min(1.35, 1.0 + _RET_TOUR_K * (career_ret_avg / _tour_ret_avg - 1.0)))

    # ── SYMMETRIC OPPORTUNITY POOL (2026-10-17, FREEZE_LOG 23) ───────────────
    # The pool used to be (0.5*srv + 0.5*gen) * fwd, where srv is the
    # opponent's break points faced and gen is this player's chances created.
    # Two things in that did not make sense:
    #   1. fwd is the CURRENT opponent's serve quality, and it multiplied srv —
    #      the opponent's own break points faced, which already IS their serve
    #      quality (C4's note: applying a serve adjustment on top of the actual
    #      bp_faced double-counts it). A strong server was discounted twice, a
    #      weak one inflated twice.
    #   2. srv is a history against AVERAGE returners, and C2 is the fit built
    #      for exactly that half ("actual / server_side_prediction = 1.006 +
    #      0.646 x (returner_ratio - 1)", 8,112 observations). Since 9/29 it
    #      was applied nowhere, so an elite returner's server half read as if
    #      an average returner were across the net.
    # Each side's history is now adjusted for the OTHER side once:
    #     pool = 0.5 * srv * C2  +  0.5 * gen * fwd
    # An average returner against an average server is unchanged. C2 is NOT
    # applied again in the base (see _c2_in_c1). Rafael Jodar v Davidovich
    # Fokina, 10/18: 5.10 -> 6.08 chances; the log5 read of the same inputs
    # (5.5 x 4.7/5.5 x 7.3/5.5) is 6.2.
    _c2_in_c1 = False
    if _c1_symmetric:
        # FREEZE_LOG 26: the server half takes the career-based tour-relative
        # factor, not the surface-inflated C2 (see _c2_server_half above).
        _srv_f = _c2_server_half if BP_C2_SERVER_CAREER else c2_returner_mult
        _srv_half = c1_pre_blend * _srv_f
        if bp_generated_quality_adj is not None and bp_generated_quality_adj > 0:
            _gen_half = bp_generated_quality_adj * bp_forward_server_factor
            c1_opp_bp_faced = 0.5 * _srv_half + 0.5 * _gen_half
            c1_source = (f"{c1_source}+sym(srv {c1_pre_blend:.2f}x{_srv_f:.3f}"
                         f" | gen {bp_generated_quality_adj:.1f}x{bp_forward_server_factor:.2f})")
        else:
            c1_opp_bp_faced = _srv_half
            c1_source = f"{c1_source}+srv x ret({_srv_f:.3f})"
        _c2_in_c1 = True
        logger.info("BP_C1_SYM | opp=%s | srv=%.2f x ret %.3f (C2 %.3f) | gen=%s x fwd %.2f | c1=%.2f",
                    opp_name, c1_pre_blend, _srv_f, c2_returner_mult,
                    f"{bp_generated_quality_adj:.2f}" if bp_generated_quality_adj else "None",
                    bp_forward_server_factor, c1_opp_bp_faced)

    # ═════════════════════════════════════════════════════════════════════════
    # COMPONENT 3 — Player BP conversion rate (returner stats only)
    #
    # NEVER use bp_faced_count (that is a SERVE stat).
    # Fixed 60/40 blend: 60% surface-specific + 40% overall career rate.
    # Optionally enriched with Tennis Abstract surface data (35% TA + 65% SS).
    # ═════════════════════════════════════════════════════════════════════════
    conv_rate_source = ""
    player_ta_surf   = None
    if player_ta:
        player_ta_surf = player_ta.get("surface_stats", {}).get(surface)

    ta_conv_pct = None
    # ta_conversion_blend=False is the shadow ablation the operator asked for
    # (2026-10-14): the Sofascore conversion rate stands alone, exactly as it
    # does today for a player with no Tennis Abstract surface sample. No
    # production caller passes it; every other TA touchpoint is untouched.
    if (ta_conversion_blend and player_ta_surf
            and player_ta_surf.get("bp_conv_pct") is not None
            and player_ta_surf.get("matches", 0) >= 5):
        ta_conv_pct        = player_ta_surf["bp_conv_pct"]
        ta_used            = True
        ta_surface_matches = player_ta_surf.get("matches", 0) or 0

    ss_surf_conv    = player_stats.get("bp_converted")
    ss_overall_conv = player_stats.get("overall_bp_converted")
    surf_sample     = (player_stats.get("surface_matches", 0)
                       or player_stats.get("matches_played", 0) or 0)
    overall_sample  = player_stats.get("overall_matches_played", 0) or 0
    surf_only_flag  = False

    if ss_surf_conv and ss_overall_conv:
        ss_conv_pct    = 0.60 * ss_surf_conv + 0.40 * ss_overall_conv
        conv_surf_tier = f"SS:60/40 surf_n={surf_sample}"
        if surf_sample < 5:
            surf_only_flag = True
    elif ss_surf_conv:
        ss_conv_pct    = ss_surf_conv
        conv_surf_tier = "SS:surface_only"
    elif ss_overall_conv:
        ss_conv_pct    = ss_overall_conv
        conv_surf_tier = "SS:overall_only"
        surf_only_flag = True
    else:
        ss_conv_pct    = None
        conv_surf_tier = "SS:none"

    if ta_conv_pct is not None and ss_conv_pct and ss_conv_pct > 0:
        conv_rate_pct    = 0.35 * ta_conv_pct + 0.65 * ss_conv_pct
        conv_rate_source = f"TA(35%)+{conv_surf_tier}"
    elif ta_conv_pct is not None:
        conv_rate_pct    = ta_conv_pct
        conv_rate_source = f"TA_{surface}"
    elif ss_conv_pct and ss_conv_pct > 0:
        conv_rate_pct    = ss_conv_pct
        conv_rate_source = conv_surf_tier
    else:
        conv_rate_pct    = None
        conv_rate_source = "none"

    # ── Conversion rate cap ───────────────────────────────────────────────────
    # Prevent TA enrichment from inflating conv_rate_pct beyond what any player
    # sustains in practice.  Elite WTA clay returner (Swiatek): ~55%.
    # Elite ATP clay returner (Alcaraz, Sinner): ~50%.
    _CONV_RATE_CAP = {"WTA": 52.0, "ATP": 40.0}
    # ATP cap reduced 50→45→40. Working backwards from known market prices:
    # the book's implied effective conversion rate for top ATP clay returners
    # vs weak servers is ~38-42%, not 45-50%. The TA enrichment pipeline can
    # push computed C3 above these realistic ceilings, which compounds with
    # C2 and C8 to inflate projections.
    # 2026-10-17 (FREEZE_LOG 23): in Break Points Won mode the ATP cap is
    # replaced by a RELATIVE conversion, applied after the fallback below. The
    # 40% cap sat under the model's own ATP average for this data
    # (ATP_TOUR_AVERAGES bp_converted_pct 43.0) and under the 45% it hands a
    # player with no conversion data at all, so every average-or-better
    # converter read as the same below-average 40% — Jodar's measured 44.6%
    # included. And its 50 -> 45 -> 40 steps were worked back from book
    # prices: the model fitted to the market.
    _bp_conv_relative = bool(bp_prop_mode and BP_ATP_CONV_RELATIVE
                             and str(tour or "").upper() == "ATP")
    if conv_rate_pct is not None and not _bp_conv_relative:
        _cap = _CONV_RATE_CAP.get(tour, 52.0)
        if conv_rate_pct > _cap:
            logger.info(
                "BP_C3_CAP | player=%s | raw=%.1f%% → cap=%.1f%% (tour=%s)",
                player_name, conv_rate_pct, _cap, tour,
            )
            conv_rate_pct = _cap

    # Stat audit — verify return vs serve stat separation
    _ret_conv_raw = player_stats.get("return_bp_converted")
    _ret_opps_raw = player_stats.get("return_bp_opportunities")
    _srv_faced    = player_stats.get("bp_faced_count")
    logger.info(
        "BP_C3 | player=%s | surface=%s | ss_surf=%.1f%% | ss_overall=%.1f%% | "
        "surf_n=%d | ta=%.1f%% | c3=%.1f%% | source=%s | "
        "return_conv_pm=%s | return_opps_pm=%s | serve_faced_pm=%s",
        player_name, surface,
        ss_surf_conv or 0.0, ss_overall_conv or 0.0, surf_sample,
        ta_conv_pct or 0.0, conv_rate_pct or 0.0, conv_rate_source,
        f"{_ret_conv_raw:.2f}" if _ret_conv_raw is not None else "None",
        f"{_ret_opps_raw:.2f}" if _ret_opps_raw is not None else "None",
        f"{_srv_faced:.2f}"    if _srv_faced    is not None else "None",
    )

    p_matches = player_stats.get("matches_played", 0) or 0
    o_matches = opponent_stats.get("matches_played", 0) or 0

    # ── Conversion-rate fallback — never fail outright on missing data ────────
    # A player with few recent matches on the selected surface (e.g. a
    # hard-court specialist on clay) can have no surface conversion rate in
    # the recency-focused window. Instead of returning "Insufficient Data",
    # fall back to all-surface career conversion, then the tour average, and
    # flag it so the UI can disclose the limitation.
    conv_rate_fallback = False
    if not conv_rate_pct:
        _all_conv = _p_all.get("bp_converted") if isinstance(_p_all, dict) else None
        if _all_conv and _all_conv > 0:
            conv_rate_pct    = _all_conv
            conv_rate_source = "fallback_all_surface"
        else:
            conv_rate_pct    = 45.0 if tour == "ATP" else 42.0
            conv_rate_source = "fallback_tour_avg"
        conv_rate_fallback = True
        logger.info(
            "BP_CONV_FALLBACK | player=%s | source=%s | conv=%.1f",
            player_name, conv_rate_source, conv_rate_pct,
        )

    # ── RELATIVE ATP CONVERSION (2026-10-17, FREEZE_LOG 23) ──────────────────
    # The player's rate against the tour average IN OUR DATA, carried to the
    # tour's real level: conv = rate x 40 / 43. An average converter in our data
    # (43%) still projects at 40% — the level the old cap held the population
    # at, and the one the realised 2.02 breaks/match supports — so the board's
    # level does not move. What changes is that players now DIFFER: a 46%
    # converter reads 42.8, a 37% one 34.4, where the cap made the first 40.0
    # and left the second at 37 (an above-average converter scored BELOW a
    # below-average one's distance from par). A player with no conversion data
    # at all gets the real average itself. Ceiling 50 (elite, the original cap).
    if _bp_conv_relative and conv_rate_pct:
        _conv_data_avg = float(ATP_TOUR_AVERAGES.get("bp_converted_pct") or 43.0)
        _conv_in = conv_rate_pct
        if conv_rate_source == "fallback_tour_avg":
            conv_rate_pct = BP_ATP_CONV_REAL
        else:
            conv_rate_pct = min(BP_ATP_CONV_CEILING,
                                conv_rate_pct * BP_ATP_CONV_REAL / _conv_data_avg)
        conv_rate_source = f"{conv_rate_source}+rel(x{BP_ATP_CONV_REAL:.0f}/{_conv_data_avg:.0f})"
        logger.info("BP_C3_REL | player=%s | rate=%.1f%% -> %.1f%% (data avg %.1f, real %.1f, ceiling %.0f)",
                    player_name, _conv_in, conv_rate_pct, _conv_data_avg,
                    BP_ATP_CONV_REAL, BP_ATP_CONV_CEILING)

    # ═════════════════════════════════════════════════════════════════════════
    # COMPONENT 4 — Serve quality adjustment (opponent hold rate)
    #
    # Only applied when C1 is the tour-average fallback (no player-specific
    # bp_faced data).  When C1 IS player-specific, the opponent's serve
    # weakness is already reflected in their actual bp_faced count — applying
    # C4 on top double-counts it.
    #
    # hold_proxy > 0.70  ≈ >85% service game hold  → Elite  → 0.85
    # 0.63 – 0.70        ≈ 65–85%                  → Good   → 1.00
    # < 0.63             ≈ <65%                     → Weak   → 1.10
    # ═════════════════════════════════════════════════════════════════════════
    opp_hold_proxy = _hold_rate_proxy(opponent_stats)

    # Serve-quality TIER + C4 multiplier from the opponent's SERVICE GAMES WON %,
    # judged against TOUR-SPECIFIC cutoffs (Steps 2/3) so a WTA opponent isn't
    # measured on an ATP yardstick. Falls back to the hold proxy (×100) when SGW
    # is unavailable. Tiers: Elite / Strong / Average / Weak.
    _opp_sgw = opponent_stats.get("service_games_won_pct")
    if _opp_sgw is None:
        # hold proxy is service POINTS won — convert to a GAMES-won % scale.
        _opp_sgw = _game_win_prob(opp_hold_proxy) * 100.0
    opp_serve_tier, c4_full = _serve_tier_and_adj(_opp_sgw, tour)

    # The C4 MULTIPLIER is only applied when C1 came from the tour-average
    # fallback. When C1 is the opponent's actual bp_faced, their serve weakness
    # is already embedded in C1, so applying C4 on top would double-count it.
    c4_serve_qual = c4_full if used_opp_tour_avg else 1.00

    logger.info(
        "BP_C4 | hold_proxy=%.3f | tier=%s | c4=%.2f",
        opp_hold_proxy, opp_serve_tier, c4_serve_qual,
    )

    # ═════════════════════════════════════════════════════════════════════════
    # COMPONENT 5 — Player-specific surface adjustment
    #
    # DISABLED: C3 already applies a 60/40 surface/overall blend, which
    # captures surface specialization in the conversion rate itself.  Adding a
    # multiplicative delta factor from the same two fields (surf_conv, overall_conv)
    # double-counts the clay/grass advantage for specialists and pushes the
    # effective conversion rate above the player's actual surface-specific rate.
    #
    # C5 is kept in the return dict for logging and backward compatibility but
    # is pinned to 1.0 — it applies no adjustment to the projection.
    # ═════════════════════════════════════════════════════════════════════════
    c5_surf_adj       = 1.0   # disabled — see note above
    player_surf_delta = 0.0

    if ss_surf_conv and ss_overall_conv and ss_overall_conv > 0:
        player_surf_delta = max(-20.0, min(20.0, ss_surf_conv - ss_overall_conv))
        # c5_surf_adj would be max(0.85, min(1.20, 1.0 + player_surf_delta / 100.0))
        # but is intentionally left at 1.0 to avoid double-counting C3's blend.

    # Opponent surface tendency for logging (already embedded in C1)
    opp_surf_delta_log = 0.0
    if raw_opp_bp_faced and overall_opp_bp_faced:
        opp_surf_delta_log = raw_opp_bp_faced - overall_opp_bp_faced

    logger.info(
        "BP_C5 | player=%s | surf_conv=%.1f%% | overall_conv=%.1f%% | "
        "delta=%.1f_pp | c5=%.3f | "
        "opp_surf_bp=%.2f | opp_overall_bp=%.2f | opp_delta=%.2f(in_C1)",
        player_name,
        ss_surf_conv or 0.0, ss_overall_conv or 0.0, player_surf_delta, c5_surf_adj,
        raw_opp_bp_faced or 0.0, overall_opp_bp_faced or 0.0, opp_surf_delta_log,
    )

    # ═════════════════════════════════════════════════════════════════════════
    # COMPONENT 6 — ST Pace Index modifier (within-surface speed variation)
    #
    # Thresholds updated for the String Tension ST Pace Index scale:
    #
    # Clay (ST Pace Index scale, Very Slow / Slow / Average tiers):
    #   ST ≤ 28  (Very Slow / low-Slow)  → +2.5%  returner advantage
    #            Examples: Barcelona 27.2, Hamburg 28.4, generic clay 26
    #   ST ≤ 33  (Slow)                  → +1.0%
    #            Examples: Munich 29.1, Rome 29.6, Monte Carlo 30.4, Madrid 31.9
    #   ST > 33  (Average or faster)     →  0%  neutral
    #            Example: Roland Garros 2026 at 37.7 → neutral, NOT slow-clay bonus
    #
    # Grass: driven by opponent's 1st-serve pts won, NOT CPR value.
    # Hard:  0% — the aces/DFs formula already handles hard-court speed via
    #         cpr_factor = 1 + (cpr - CPR_NEUTRAL) / 100.
    # ═════════════════════════════════════════════════════════════════════════
    c6_cpr_mod  = 1.0
    c6_note     = "hard_zero"

    if surface == "Clay":
        if cpr <= 28:
            c6_cpr_mod = 1.025
            c6_note    = f"clay_slow(ST={cpr:.1f})+2.5%"
        elif cpr <= 33:
            c6_cpr_mod = 1.010
            c6_note    = f"clay_medium(ST={cpr:.1f})+1%"
        else:
            c6_cpr_mod = 1.000
            c6_note    = f"clay_avg(ST={cpr:.1f})0%"
    elif surface == "Grass":
        opp_1st_won = _safe(opponent_stats.get("first_serve_pts_won"), 72.0)
        if opp_1st_won > 75:
            c6_cpr_mod = 0.90
            c6_note    = f"grass_dom(1stWon={opp_1st_won:.1f}%)-10%"
        elif opp_1st_won >= 65:
            c6_cpr_mod = 0.95
            c6_note    = f"grass_solid(1stWon={opp_1st_won:.1f}%)-5%"
        else:
            c6_cpr_mod = 1.00
            c6_note    = f"grass_weak(1stWon={opp_1st_won:.1f}%)0%"

    logger.info(
        "BP_C6 | surface=%s | cpr=%d | opp_1stWon=%.1f%% | c6=%.3f | note=%s",
        surface, cpr,
        _safe(opponent_stats.get("first_serve_pts_won"), 0.0),
        c6_cpr_mod, c6_note,
    )

    # ═════════════════════════════════════════════════════════════════════════
    # BASE PROJECTION  (Components 1–6)
    #
    # base = C1 × C2 × (C3/100) × C4 × C5 × C6
    # ═════════════════════════════════════════════════════════════════════════
    # ── C2 IS DAMPENED BECAUSE C1 NOW CONTAINS IT (2026-09-29) ───────────────
    # C2 was fitted as a correction to a SERVER-SIDE C1: "C1 is the opponent's
    # break points faced AGAINST AN AVERAGE RETURNER, so this is the missing
    # half of the identity." That was true when it was written, and the 8,112
    # observation fit behind it is sound for that C1.
    #
    # Part 2 then changed what C1 means:
    #     c1 = (0.5 * opp_bp_faced + 0.5 * bp_generated_quality_adj) * fwd
    # bp_generated_quality_adj IS this returner's chance creation. So C1 stopped
    # being "against an average returner", and C2 — which exists to supply
    # exactly that — began applying returner quality a SECOND time. Nothing
    # flagged it, because each half is individually correct.
    #
    # Measured on 42 graded BP picks carrying their own stored inputs:
    #     corr(C2, projection error) = -0.415   t = -2.89
    #     C2 < 0.95  -> error +0.414 (n=14)   under-projected
    #     C2 > 1.05  -> error -1.457 (n=23)   OVER-projected
    # Fitting the strength lambda, where C2' = 1 + (C2 - 1) * lambda:
    #     lambda 1.00 (as shipped)  bias -0.660  MAE 1.907
    #     lambda 0.50               bias -0.505  MAE 1.762
    #     lambda 0.00               bias -0.350  MAE 1.662   SSE -24%
    # Temporal holdout, lambda fitted on the first half only (came out 0.00):
    #     second half, as shipped   bias -0.867  MAE 1.876
    #     second half, fitted       bias -0.365  MAE 1.782
    #
    # Zero is the measured optimum on both the fit and the holdout, which is
    # what "already fully counted in C1" looks like. SMALL SAMPLE — 42 picks —
    # so this is an env knob, not a deletion: BP_C2_STRENGTH=1.0 restores the
    # old behaviour exactly, and the value should be refitted as the sample
    # grows. C2's own computation is left intact so the diagnostic stays
    # readable in model_inputs.
    #
    # This is a PROJECTION fix, so it reaches the website's projection tool and
    # every player page, not only what the bot chooses to publish.
    # 2026-10-17: with the symmetric pool C2 already sits inside C1's server
    # half, so it is applied ONCE — never again here, whatever BP_C2_STRENGTH says.
    _c2_applied = 1.0 if _c2_in_c1 else 1.0 + (c2_returner_mult - 1.0) * BP_C2_STRENGTH
    base_proj = (
        c1_opp_bp_faced
        * _c2_applied
        * (conv_rate_pct / 100.0)
        * c4_serve_qual
        * c5_surf_adj
        * c6_cpr_mod
    )

    logger.info(
        "BP_BASE | C1=%.2f | C2=%.3f | C3=%.1f%% | C4=%.2f | C5=%.3f | C6=%.3f | base=%.3f",
        c1_opp_bp_faced, c2_returner_mult, conv_rate_pct,
        c4_serve_qual, c5_surf_adj, c6_cpr_mod, base_proj,
    )

    # ── Component trace: C1..C6, each with its inputs and the running result ──
    _r = _trace(trace, "C1_opp_bp_faced",
                {"raw_opp_bp_faced_surface": raw_opp_bp_faced,
                 "opp_surface_stat_n": opp_surf_sample,
                 "tour_avg_bp_faced": round(tour_avg_bp, 3),
                 "min_credible_bp": round(min_credible_bp, 3),
                 "bp_generated_quality_adj": bp_generated_quality_adj,
                 "bp_forward_server_factor": bp_forward_server_factor},
                c1_opp_bp_faced, c1_opp_bp_faced,
                "opponent BPs faced per match on this surface, from stat-rich "
                "data. source=%s" % c1_source)
    # The trace multiplies by what the base actually applied — once. It used to
    # multiply by the full C2 twice (the return value of _trace is already the
    # running product), so since 9/29 it showed C2 squared on a chain that
    # applied none of it.
    _r = _trace(trace, "C2_returner_creation_mult",
                {"basis": c2_basis, "delta_pct": round(c2_delta_pct, 3),
                 "computed": round(c2_returner_mult, 3),
                 "in": round(_r, 3)},
                _c2_applied, _r * _c2_applied,
                ("already applied inside C1 to the opponent's break points faced; "
                 if _c2_in_c1 else "")
                + "how much MORE/LESS this returner creates vs their own baseline. "
                "source=%s" % c2_source)
    _prev = _r
    _r = _r * (conv_rate_pct / 100.0)
    _trace(trace, "C3_conversion_rate",
           {"conv_rate_pct": round(conv_rate_pct, 2), "in": round(_prev, 3),
            "blend": "0.60*surface + 0.40*overall (Sofascore side)"},
           conv_rate_pct / 100.0, _r,
           "BP conversion — the 60/40 surface/overall blend lives here")
    _prev = _r
    _r = _r * c4_serve_qual
    _trace(trace, "C4_serve_quality",
           {"opponent_hold_context": True, "tour": tour, "in": round(_prev, 3)},
           c4_serve_qual, _r,
           "opponent serve-quality adjustment using %s tour thresholds" % tour)
    _prev = _r
    _r = _r * c5_surf_adj
    _trace(trace, "C5_surface_adj",
           {"surface": surface, "in": round(_prev, 3)},
           c5_surf_adj, _r, "player-specific surface adjustment")
    _prev = _r
    _r = _r * c6_cpr_mod
    _trace(trace, "C6_cpr_modifier",
           {"court": court or "(none)", "surface": surface, "in": round(_prev, 3)},
           c6_cpr_mod, _r, "within-surface pace variation; base_proj complete")

    # ═════════════════════════════════════════════════════════════════════════
    # COMPONENT 7 — Break-back momentum bonus (additive)
    #
    # Compute opponent's projected BP won using C1–C6 from OPPONENT perspective,
    # then multiply by surface momentum factor (Clay 0.28, Hard 0.25, Grass 0.20).
    # Added to base BEFORE applying the format multiplier (C8).
    # ═════════════════════════════════════════════════════════════════════════

    # C1_opp: player's bp_faced on their OWN serve (opponent's opportunity pool)
    c1_opp_persp = _safe(player_stats.get("bp_faced_count"), tour_avg_bp)

    # C2_opp: opponent's returner creation multiplier
    opp_ret1_surf = opponent_stats.get("return_first_serve_pts_won")
    opp_ret2_surf = opponent_stats.get("return_second_serve_pts_won")
    opp_ret1_all  = _o_all.get("return_first_serve_pts_won")
    opp_ret2_all  = _o_all.get("return_second_serve_pts_won")
    c2_opp = 1.0
    if opp_ret1_surf is not None and opp_ret1_all is not None and opp_ret1_all > 0:
        opp_surf_ret   = (opp_ret1_surf + opp_ret2_surf) / 2 if opp_ret2_surf else opp_ret1_surf
        opp_career_ret = (opp_ret1_all  + opp_ret2_all)  / 2 if opp_ret2_all  else opp_ret1_all
        if opp_career_ret > 0:
            opp_c2_delta = (opp_surf_ret - opp_career_ret) / opp_career_ret
            if opp_c2_delta > 0.05:
                # Upper bound trimmed 1.15 → 1.10 → 1.05 (matches the player-side C2).
                c2_opp = min(1.05, 1.02 + (opp_c2_delta - 0.05) * 0.6)
            elif opp_c2_delta < -0.05:
                c2_opp = max(0.88, 0.95 - (abs(opp_c2_delta) - 0.05) * 1.4)

    # C3_opp: opponent's conversion rate (60/40 blend)
    opp_surf_conv_raw    = opponent_stats.get("bp_converted") or 0.0
    opp_overall_conv_raw = opponent_stats.get("overall_bp_converted") or opp_surf_conv_raw
    if opp_surf_conv_raw and opp_overall_conv_raw:
        c3_opp = 0.60 * opp_surf_conv_raw + 0.40 * opp_overall_conv_raw
    else:
        c3_opp = opp_surf_conv_raw or opp_overall_conv_raw or 40.0  # tour avg fallback

    # C4_opp: player's serve quality — conditional on same rule as main C4.
    # Only adjust when c1_opp_persp came from the tour-average fallback.
    player_hold_proxy   = _hold_rate_proxy(player_stats)
    player_bp_is_actual = player_stats.get("bp_faced_count") is not None
    if player_bp_is_actual:
        c4_opp = 1.00   # serve weakness already embedded in c1_opp_persp
    else:
        c4_opp = 0.85 if player_hold_proxy > 0.70 else (1.10 if player_hold_proxy < 0.63 else 1.00)

    # C5_opp: opponent's player-specific surface adjustment — disabled (same
    # rationale as player C5: C3_opp 60/40 blend already captures surface specialization)
    c5_opp = 1.0

    # C6_opp: CPR modifier from opponent's perspective (on Grass: use PLAYER's serve quality)
    c6_opp = 1.0
    if surface == "Clay":
        c6_opp = c6_cpr_mod   # same CPR applies to both directions
    elif surface == "Grass":
        player_1st_won = _safe(player_stats.get("first_serve_pts_won"), 72.0)
        if player_1st_won > 75:
            c6_opp = 0.90
        elif player_1st_won >= 65:
            c6_opp = 0.95
        # else: c6_opp stays 1.0

    opp_proj_bp = (
        c1_opp_persp
        * c2_opp
        * (c3_opp / 100.0)
        * c4_opp
        * c5_opp
        * c6_opp
    )

    surface_momentum_mult = _SURFACE_MOMENTUM_MULT.get(surface, 0.25)
    momentum_bonus_raw    = opp_proj_bp * surface_momentum_mult

    # ── Hard cap on momentum bonus ───────────────────────────────────────────
    # The break-back-urgency effect is real but has a natural ceiling — a
    # player doesn't get unlimited momentum from being broken repeatedly. Cap
    # at 0.6 in BO3 / 1.0 in BO5 so extreme opp_proj_bp values (Paul-style
    # weak servers) can't add 1.5+ phantom breaks to the projection.
    _is_bo5_for_cap = (match_format == "best_of_5" and tour == "ATP")
    momentum_cap    = 1.0 if _is_bo5_for_cap else 0.6
    momentum_bonus  = min(momentum_bonus_raw, momentum_cap)
    momentum_capped = momentum_bonus_raw > momentum_cap

    logger.info(
        "BP_C7_MOMENTUM | opp_persp: C1_player_bp_faced=%.2f | C2_opp=%.3f | "
        "C3_opp=%.1f%% | C4_opp=%.2f | C5_opp=%.3f | C6_opp=%.3f | "
        "opp_proj_bp=%.3f | surf_factor=%.2f | momentum_raw=%.3f | "
        "momentum_capped_at=%.2f | momentum_used=%.3f | hit_cap=%s",
        c1_opp_persp, c2_opp, c3_opp, c4_opp, c5_opp, c6_opp,
        opp_proj_bp, surface_momentum_mult, momentum_bonus_raw,
        momentum_cap, momentum_bonus, momentum_capped,
    )

    # ═════════════════════════════════════════════════════════════════════════
    # COMPONENT 8 — Expected-sets scaling
    #
    # Replaces every previous flat multiplier (1.6 → 1.1 → 1.0). The match
    # length is now derived from the win-probability gap:
    #
    #   BO5 gap > 40%  → 3.3 sets   (heavy fav, blowout)
    #       25–40%    → 3.7 sets   (clear fav)
    #       10–25%    → 4.1 sets   (slight fav)
    #       < 10%     → 4.4 sets   (even — many 4- and 5-setters)
    #
    #   BO3 gap > 40%  → 2.1 sets
    #       25–40%    → 2.3 sets
    #       10–25%    → 2.5 sets
    #       < 10%     → 2.6 sets
    #
    # The C8 multiplier becomes  expected_sets / avg_historical_sets, which
    # converts the per-match base (built from Sofascore data averaging ~2.45
    # sets for ATP, 2.30 for WTA) into the projected per-match value for
    # THIS match's actual expected length. The momentum bonus is similarly
    # rescaled per-set, so longer matches produce proportionally more
    # break-back windows.
    # ═════════════════════════════════════════════════════════════════════════
    _p_form_bp = player_stats.get("form") or player_stats.get("recent_form")
    _o_form_bp = opponent_stats.get("form") or opponent_stats.get("recent_form")
    p_prob, o_prob, win_prob_gap = _estimate_win_prob(
        player_stats, opponent_stats,
        p_rank=player_stats.get("rank") or player_stats.get("currentRank"),
        o_rank=opponent_stats.get("rank") or opponent_stats.get("currentRank"),
        p_form=_p_form_bp, o_form=_o_form_bp,
    )
    # The match's one shared win probability wins when supplied (FREEZE_LOG 18):
    # the C8 length and the returned p1_win_prob then agree with every other prop.
    if isinstance(p1_win_prob_override, (int, float)) and 0.0 < p1_win_prob_override < 1.0:
        p_prob = p1_win_prob_override * 100.0
        o_prob = 100.0 - p_prob
        win_prob_gap = abs(p_prob - o_prob)
    expected_sets, comp_label = _expected_sets_from_gap(win_prob_gap, is_bo5)
    avg_hist_sets             = _AVG_HISTORICAL_SETS.get(tour, 2.45)
    c8_format_mult            = expected_sets / max(avg_hist_sets, 0.01)
    # Per the documented C8 invariant ("Sofascore per-match bp_faced already
    # embeds match length"), C8 must not scale a per-match break count ABOVE
    # its own baseline — doing so double-counts match length. Down-scaling for
    # an expected blowout (fewer service games → fewer breaks) is still valid.
    # This only bites non-BO5: WTA's avg_historical_sets (2.30) sits below a
    # competitive match's 2.6 sets, so every close WTA match was being inflated
    # ~13%. ATP non-GS is unaffected (avg_hist 2.60 ≈ competitive 2.6 → ~1.0).
    # BO5 Grand Slams keep the upward scaling (genuinely more sets/breaks).
    if not is_bo5:
        c8_format_mult = min(1.0, c8_format_mult)
    bo_scale                  = c8_format_mult   # alias for return-dict compat

    logger.info(
        "BP_C8_EXPSETS | tour=%s | bo5=%s | court=%s | "
        "win_prob_gap=%.1fpp | exp_sets=%.2f (%s) | avg_hist=%.2f | c8=%.3f",
        tour, is_bo5, court or "generic",
        win_prob_gap, expected_sets, comp_label, avg_hist_sets, c8_format_mult,
    )

    # ─────────────────────────────────────────────────────────────────────────
    # COMBINED PROJECTION:  proj = (base_per_set + momentum_per_set) × exp_sets
    #                            = (base + momentum) × C8
    # The momentum bonus is recomputed in per-set terms first so that a
    # longer match accumulates proportionally more break-back windows.
    # ─────────────────────────────────────────────────────────────────────────
    proj_before_format = base_proj + momentum_bonus
    proj               = proj_before_format * c8_format_mult
    _trace(trace, "C7_momentum_bonus",
           {"opp_projected_bp": round(opp_proj_bp, 3),
            "surface_momentum_mult": surface_momentum_mult,
            "momentum_raw": round(momentum_bonus_raw, 3),
            "cap": momentum_cap, "base_proj_in": round(base_proj, 3)},
           momentum_bonus, proj_before_format,
           "ADDITIVE (absolute breaks), applied BEFORE C8. cap=%.2f (%s)%s"
           % (momentum_cap, "BO5 ATP" if _is_bo5_for_cap else "BO3",
              " [CAP BIT: raw %.3f -> %.3f]" % (momentum_bonus_raw, momentum_bonus)
              if momentum_capped else ""))
    _trace(trace, "C8_expected_sets_scaling",
           {"expected_sets": expected_sets, "avg_historical_sets": avg_hist_sets,
            "win_prob_gap": round(win_prob_gap, 2), "is_bo5": is_bo5,
            "raw_ratio": round(expected_sets / max(avg_hist_sets, 0.01), 4),
            "in": round(proj_before_format, 3)},
           c8_format_mult, proj,
           "C8 = exp_sets/avg_hist%s. INVARIANT: non-BO5 capped at 1.0 — per-match "
           "bp_faced already embeds match length, so scaling ABOVE baseline would "
           "double-count it. CAP HELD: %s"
           % (", then min(1.0, ...) for non-BO5" if not is_bo5 else " (BO5 keeps upward scaling)",
              "yes (<=1.0)" if c8_format_mult <= 1.0 else "NO — c8=%.3f EXCEEDS 1.0" % c8_format_mult))

    # ── Set momentum (Improvement 6): a player who takes the pivotal middle set
    # carries momentum into the decider. When the match projects to a deciding
    # set (expected_sets above the threshold), add a small BP bonus for the
    # favourite (likeliest to win the 2nd set). Gated + format-aware.
    _set_mom_thresh = 4.0 if is_bo5 else 2.4
    set_momentum_bonus = 0.0
    if expected_sets > _set_mom_thresh and p_prob >= 50.0:
        set_momentum_bonus = round(min(0.4, 0.2 + (expected_sets - _set_mom_thresh) * 0.30), 3)
        proj += set_momentum_bonus
        logger.info("BP_SET_MOMENTUM | exp_sets=%.2f thresh=%.1f p_prob=%.0f%% -> +%.2f BP",
                    expected_sets, _set_mom_thresh, p_prob, set_momentum_bonus)
    _trace(trace, "set_momentum_bonus",
           {"expected_sets": expected_sets, "threshold": _set_mom_thresh,
            "player_win_prob": round(p_prob, 1),
            "in": round(proj - set_momentum_bonus, 3)},
           set_momentum_bonus, proj,
           "deciding-set bonus, favourite only (additive, after C8)"
           if set_momentum_bonus else
           "not applied (needs exp_sets>%.1f AND player win prob>=50%%)" % _set_mom_thresh)
    _trace(trace, "projector_output", {"chain_result": round(proj, 3)},
           proj, round(proj, 1),
           "END OF THE PROJECTOR — NOT the final number; main.py may still apply "
           "indoor / H2H-psych modifiers after this. hand_bp_factor and the H2H "
           "blend are DIAGNOSTIC ONLY and deliberately do NOT touch proj — one "
           "calculation, one number")

    logger.info(
        "BP_COMBINED | base=%.3f | momentum=%.3f | before_format=%.3f | "
        "c8=%.1f | proj=%.3f",
        base_proj, momentum_bonus, proj_before_format, c8_format_mult, proj,
    )

    # ─────────────────────────────────────────────────────────────────────────
    # BP_DIAG — every component in human-readable form, one log line per
    # projection. Use this when a number looks wrong (e.g. Ruud vs Paul RG
    # projecting 8 against a book-implied 5-6) to identify which factor or
    # which compounding combination is doing the inflating.
    # ─────────────────────────────────────────────────────────────────────────
    _running_base    = c1_opp_bp_faced
    _after_c2        = _running_base * c2_returner_mult
    _after_c3        = _after_c2 * (conv_rate_pct / 100.0)
    _after_c4        = _after_c3 * c4_serve_qual
    _after_c5        = _after_c4 * c5_surf_adj
    _after_c6        = _after_c5 * c6_cpr_mod
    _final_momentum  = momentum_bonus * c8_format_mult
    logger.info(
        "BP_DIAG | %s vs %s (%s, %s, BO%s) |\n"
        "  C1 opp_bp_faced/match  = %6.2f  (%s, raw_surf=%s, overall=%s)\n"
        "  × C2 returner_mult     = %6.3f  (%s)                  → %6.3f\n"
        "  × C3 conv_rate_blended = %5.1f%%  (surf %.1f%%×0.60 + overall %.1f%%×0.40) → %6.3f\n"
        "  × C4 serve_quality_adj = %6.2f  (%s, hold_proxy=%.2f) → %6.3f\n"
        "  × C5 player_surf_adj   = %6.3f  (delta=%.1fpp, disabled→1.0) → %6.3f\n"
        "  × C6 cpr_modifier      = %6.3f  (%s) → BASE = %6.3f\n"
        "  + C7 momentum_raw      = %6.3f  (opp_proj_bp %.2f × surf_mult %.2f)\n"
        "    momentum_capped@%.1f = %6.3f  (capped=%s)\n"
        "  pre-C8 (base+mom)      = %6.3f\n"
        "  × C8 exp_sets_scale    = %6.3f  (exp_sets %.2f / avg_hist %.2f, %s, gap=%.1fpp)\n"
        "  × hand_bp_factor       = %6.3f  (opp_hand=%s)\n"
        "  FINAL                  = %6.2f  [base_after_c8=%.2f + mom_after_c8=%.2f]",
        player_name, opp_name, surface, court or "generic",
        "5" if is_bo5 else "3",
        c1_opp_bp_faced, c1_source,
        f"{raw_opp_bp_faced:.2f}" if raw_opp_bp_faced else "None",
        f"{overall_opp_bp_faced:.2f}" if overall_opp_bp_faced else "None",
        c2_returner_mult, c2_source, _after_c2,
        conv_rate_pct, ss_surf_conv or 0.0, ss_overall_conv or 0.0, _after_c3,
        c4_serve_qual, opp_serve_tier, opp_hold_proxy, _after_c4,
        c5_surf_adj, player_surf_delta, _after_c5,
        c6_cpr_mod, c6_note, _after_c6,
        momentum_bonus_raw, opp_proj_bp, surface_momentum_mult,
        momentum_cap, momentum_bonus, momentum_capped,
        proj_before_format,
        c8_format_mult, expected_sets, avg_hist_sets, comp_label, win_prob_gap,
        # hand_bp_factor is applied below — log with placeholder for now (real
        # value appended via BP_HAND).
        1.0, "see BP_HAND below",
        proj, base_proj * c8_format_mult, _final_momentum,
    )

    # ─────────────────────────────────────────────────────────────────────────
    # Reality check — high-projection flag (warning only, not a cap).
    # If the projection blows past realistic ranges flag it so the UI can
    # surface "verify data quality" without suppressing the value.
    # ─────────────────────────────────────────────────────────────────────────
    _high_threshold = 9.0 if is_bo5 else 7.0
    bp_high_projection = proj > _high_threshold
    if bp_high_projection:
        logger.warning(
            "BP_HIGH | %s | proj=%.2f exceeds %.1f (BO%s) — review components",
            player_name, proj, _high_threshold, "5" if is_bo5 else "3",
        )

    # ─────────────────────────────────────────────────────────────────────────
    # A1 INTERIM STRUCTURAL GUARDS (7/23 audit). The BP chain has NO outcome /
    # scenario conditioning (A2 rebuilds that), so it can project many breaks for
    # a player who will almost certainly lose — an internal contradiction that
    # inverts the lean. Until A2 lands, SUSPEND (block — never cap the number)
    # BP picks in the inversion zone:
    #   • lopsided     — win prob outside 30–70% (a break count is ill-defined
    #                    when the match is a near-certain win or loss for one side);
    #   • contradiction — ≥4 projected breaks at <35% win prob (≥4 breaks implies
    #                    the player WINS, incompatible with a heavy underdog).
    # p_prob is the MODEL win prob; A2 replaces it with the market-anchored blend.
    # The projection VALUE is unchanged — main.py exposes bp_suspended and the bot
    # excludes suspended BP picks from the board (block, not cap).
    # ─────────────────────────────────────────────────────────────────────────
    # ── bp_lopsided RETIRED 2026-09-29 — A2 LANDED, THIS WAS ITS PLACEHOLDER ──
    # The block above says it plainly: the guard existed because "the BP chain
    # has NO outcome / scenario conditioning (A2 rebuilds that)", and it was to
    # stand "until A2 lands". A2 landed on 2026-08-05. bp_scenario_mixture IS
    # that conditioning — it weights four scenarios by the win probability, so a
    # heavy favourite loads win-in-2 / win-in-3 (WTA means 4.73 / 5.90) and a
    # heavy underdog loads lose-in-3 / lose-in-2 (1.66 / 0.64). The projection is
    # already outcome-aware; suspending it for being outcome-lopsided now removes
    # the picks the mixture handles best.
    #
    # NOTE: this copy is not the live one. main.py recomputes bp_suspended off
    # the MARKET-ANCHORED blend and overwrites whatever is set here, so the
    # retirement has to be applied in both places — it is.
    #
    # And the band is hostile to the prop by construction: 30-70% excludes every
    # clear favourite and every clear underdog, when "the favourite breaks serve
    # repeatedly" is the ordinary case for break points, not an anomaly.
    #
    # Measured on the live card the day it was removed: 25 BP lines, 4 suspended,
    # 2 of them clearing the board floor — Daria Snigur (conf 83, proj 8.0 vs a
    # 5.5 line, 85% favourite) and Katie Boulter (conf 66, proj 6.0 vs 5.0, 71%).
    # Snigur is the whole argument: a dominant winner projected to break often is
    # a coherent, outcome-conditioned read, and the guard dropped it for being
    # exactly that.
    #
    # bp_contradiction STAYS. It is the genuine inversion test (>=4 breaks while
    # losing), A2 should make it unreachable, and it costs nothing if so — a
    # cheap net that catches a real regression rather than a healthy favourite.
    # BP_LOPSIDED_GUARD=1 restores the old behaviour.
    bp_lopsided = (_BP_LOPSIDED_GUARD
                   and (p_prob < 30.0 or p_prob > 70.0))
    _contra_line = bp_contradiction_line(tour, match_format)
    bp_contradiction = proj >= _contra_line and p_prob < 35.0
    bp_suspended = bool(bp_lopsided or bp_contradiction)
    bp_suspend_reason = None
    if bp_lopsided:
        bp_suspend_reason = "lopsided win prob %.0f%% (outside 30-70)" % p_prob
        logger.warning(
            "BP_LOPSIDED_SUSPENDED | %s | win_prob=%.0f%% proj=%.2f — blocked "
            "(outcome-inversion zone, no scenario conditioning)",
            player_name, p_prob, proj)
    elif bp_contradiction:
        bp_suspend_reason = "contradiction: %.1f breaks at win prob %.0f%% (>=%.1f & <35)" % (
            proj, p_prob, _contra_line)
        logger.warning(
            "BP_CONTRADICTION_SUSPENDED | %s | proj=%.2f at win_prob=%.0f%% — blocked "
            "(>=4 breaks implies a win; internally contradictory)",
            player_name, proj, p_prob)

    # ─────────────────────────────────────────────────────────────────────────
    # GS DIAGNOSTIC — individual component log for Sinner-style matchups
    # TARGET: 5.0–7.0 for Sinner vs Cerundolo Roland Garros BO5 Clay
    # ─────────────────────────────────────────────────────────────────────────
    logger.info(
        "BP_GS_DIAGNOSTIC | %s vs %s | surface=%s | format=%s | tour=%s | "
        "C1=%.2f(%s) | C2_ret_mult=%.3f(%s) | C3_conv=%.1f%%(surf=%.1f%%,n=%d,overall=%.1f%%) | "
        "C4_srv_qual=%.2f(%s) | C5_surf_adj=%.3f(delta=%.1fpp) | C6_cpr=%.3f(%s) | "
        "base=%.3f | C7_opp_proj=%.3f | surf_mom=%.2f | mom_bonus=%.3f | "
        "C8_fmt=%.1f | before_fmt=%.3f | FINAL=%.2f | %s",
        player_name, opp_name, surface, match_format, tour,
        c1_opp_bp_faced, c1_source,
        c2_returner_mult, c2_source,
        conv_rate_pct, ss_surf_conv or 0.0, surf_sample, ss_overall_conv or 0.0,
        c4_serve_qual, opp_serve_tier,
        c5_surf_adj, player_surf_delta,
        c6_cpr_mod, c6_note,
        base_proj, opp_proj_bp, surface_momentum_mult, momentum_bonus,
        c8_format_mult, proj_before_format, proj,
        "TARGET:5.0-7.0" if is_bo5 and surface == "Clay" else "OK",
    )

    if is_bo5 and proj < 5.0:
        logger.warning(
            "BP_LOW_GS | player=%s | surface=%s | proj=%.2f | "
            "C1=%.2f C2=%.3f C3=%.1f%% C4=%.2f C5=%.3f C6=%.3f C8=%.1f",
            player_name, surface, proj,
            c1_opp_bp_faced, c2_returner_mult, conv_rate_pct,
            c4_serve_qual, c5_surf_adj, c6_cpr_mod, c8_format_mult,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # Handedness factor — DIAGNOSTIC ONLY (no longer mutates proj).
    # Per spec: a single calculation produces a single number. The user-
    # specified BP formula is C1×C2×C3×C4×C5×C6×C8 + momentum_bonus — no
    # post-formula multipliers. Handedness data is retained in the response
    # for transparency, but is not applied to the projection.
    # ─────────────────────────────────────────────────────────────────────────
    hand_bp_factor = 1.0
    opp_hand = opponent_ta.get("handedness") if opponent_ta else None
    if opp_hand == "L" and player_ta:
        vs_left_bp = player_ta.get("vs_left", {}).get("bp_converted")
        if vs_left_bp and conv_rate_pct > 0:
            hand_bp_factor = max(0.88, min(1.12, vs_left_bp / conv_rate_pct))
    elif opp_hand == "R" and player_ta:
        vs_right_bp = player_ta.get("vs_right", {}).get("bp_converted")
        if vs_right_bp and conv_rate_pct > 0:
            hand_bp_factor = max(0.88, min(1.12, vs_right_bp / conv_rate_pct))
    logger.info(
        "BP_HAND | opp_hand=%s | factor=%.3f | DIAGNOSTIC_ONLY (proj unchanged)",
        opp_hand, hand_bp_factor,
    )

    env = detect_environment(player_stats, opponent_stats, surface=surface, tour=tour)

    # ─────────────────────────────────────────────────────────────────────────
    # H2H availability — DIAGNOSTIC ONLY (no longer mutates proj).
    # The h2h_used flag still feeds the confidence calculation below, but the
    # 75/25 blend that previously inflated/deflated proj after the formula has
    # been removed per spec: one calculation, one number.
    # ─────────────────────────────────────────────────────────────────────────
    h2h_used = h2h_bp_avg is not None and h2h_bp_avg > 0 and h2h_match_count >= 3
    if h2h_used:
        logger.info(
            "BP_H2H | avg=%.2f | available_for_confidence_only (proj unchanged)",
            h2h_bp_avg,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # All-surface reference — DIAGNOSTIC ONLY (no longer mutates proj).
    # Per spec the formula's output is final; we still compute the reference
    # so the UI can disclose it and the confidence logic can detect outliers,
    # but the 70/30 blend that previously deflated proj toward this reference
    # has been removed.
    # ─────────────────────────────────────────────────────────────────────────
    all_surface_blended = False
    all_surface_ref     = None
    if _p_all:
        all_conv_pct = _p_all.get("bp_converted")
        all_bp_opps  = (_p_all.get("return_bp_opportunities")
                        or _tour_avg(tour, "Hard")["bp_faced_per_match"])
        if all_conv_pct and all_conv_pct > 0:
            all_surface_ref = (all_conv_pct / 100.0) * all_bp_opps
            if proj < all_surface_ref * 0.60:
                logger.info(
                    "BP_ALL_SURF | proj=%.2f < 60%% of ref=%.2f | "
                    "diagnostic_only (proj unchanged)",
                    proj, all_surface_ref,
                )

    # ─────────────────────────────────────────────────────────────────────────
    # Sanity bounds (format-aware)
    # ─────────────────────────────────────────────────────────────────────────
    sanity_ok = sanity_check_projection(
        "Break Points Won", proj, tour, player_name, surface,
        match_format=match_format,
    )
    sanity_failed = not sanity_ok
    if sanity_failed:
        logger.warning("BP_SANITY_FAIL | proj=%.2f", proj)

    # ─────────────────────────────────────────────────────────────────────────
    # Confidence — base + TA adjustment + BP surface-sample adjustment
    # ─────────────────────────────────────────────────────────────────────────
    conf = _confidence(p_matches, o_matches, h2h_used)
    if ta_used and ta_surface_matches < 20:
        conf = max(0, conf - 8)
    elif ta_used and ta_surface_matches > 50:
        conf = min(95, conf + 5)
    # Surface sample size: weights stay fixed, confidence adjusts
    if surf_sample < 5:
        conf = max(0, conf - 20)
    elif surf_sample < 10:
        conf = max(0, conf - 10)
    elif surf_sample >= 20:
        conf = min(95, conf + 5)

    logger.info(
        "BP_FINAL | player=%s | PROJECTION=%.2f | conf=%d | "
        "surf_sample=%d | ta_surf=%d | h2h=%s | all_blend=%s",
        player_name, proj, conf, surf_sample, ta_surface_matches,
        h2h_used, all_surface_blended,
    )

    # ─────────────────────────────────────────────────────────────────────────
    # Return dict — keys kept backward-compatible with main.py response
    # ─────────────────────────────────────────────────────────────────────────
    p1_ret = _return_pts_won(player_stats)
    p2_srv = _safe(opponent_stats.get("first_serve_pts_won"), 72.0)

    return {
        "projection":            round(proj, 1),
        "lean":                  "OVER" if proj > base_proj else "UNDER",
        "confidence":            conf,
        # ── C3 Conversion rate ────────────────────────────────────────────────
        "conv_rate_pct":         round(conv_rate_pct, 1),
        "conv_rate_source":      conv_rate_source,
        "surf_conv_pct":         round(ss_surf_conv, 1) if ss_surf_conv else None,
        "overall_conv_pct":      round(ss_overall_conv, 1) if ss_overall_conv else None,
        "surf_conv_sample":      surf_sample,
        "overall_conv_sample":   overall_sample,
        "surf_only_flag":        surf_only_flag,
        # ── C1 Opportunity pool ───────────────────────────────────────────────
        "opp_bp_faced":          round(c1_opp_bp_faced, 1),
        "surf_opp_bp_faced":     round(raw_opp_bp_faced, 1) if raw_opp_bp_faced else None,
        "overall_opp_bp_faced":  round(overall_opp_bp_faced, 1) if overall_opp_bp_faced else None,
        "opp_surf_sample":       opp_surf_sample,
        "used_opp_tour_avg":     used_opp_tour_avg,
        # ── Formula components ────────────────────────────────────────────────
        "returner_mult":         round(c2_returner_mult, 3),
        "serve_quality_adj":     round(c4_serve_qual, 3),
        "opp_serve_tier":        opp_serve_tier,
        "opp_hold_proxy":        round(opp_hold_proxy, 3),
        "player_surface_adj":    round(c5_surf_adj, 3),
        "player_surf_delta_pp":  round(player_surf_delta, 2),
        "cpr_mod":               round(c6_cpr_mod, 3),
        "cpr_factor":            round(c6_cpr_mod, 4),   # compat alias
        "surface_calibration":   round(c5_surf_adj, 3),  # compat alias
        "cpr":                   cpr,
        "bo_scale":              bo_scale,
        "match_format":          match_format,
        "hand_bp_factor":        round(hand_bp_factor, 3),
        # ── C7 Momentum ──────────────────────────────────────────────────────
        "base_proj":             round(base_proj, 2),
        "opp_projected_bp_won":  round(opp_proj_bp, 2),
        "momentum_bonus":        round(momentum_bonus, 3),
        "surface_momentum_mult": surface_momentum_mult,
        "bo5_momentum_mult":     1.0,   # format mult now in C8; kept for UI compat
        # ── Display ──────────────────────────────────────────────────────────
        "player_bp_won_per_match":  round((conv_rate_pct / 100.0) * c1_opp_bp_faced, 1),
        "player_bp_opps_per_match": round(c1_opp_bp_faced, 1),
        "opp_hold_rate_pct":        round(opp_hold_proxy * 100, 1),
        # ── Part 1/2/5: BP generated, games-won %, server-quality badge ──────
        "bp_generated_per_match":   (round(bp_generated_raw, 2) if bp_generated_raw is not None
                                     else (round(player_stats.get("return_bp_opportunities"), 2)
                                           if player_stats.get("return_bp_opportunities") is not None
                                           else None)),
        "bp_generated_quality_adj": (round(bp_generated_quality_adj, 2)
                                     if bp_generated_quality_adj is not None else None),
        "forward_server_factor":    round(bp_forward_server_factor, 3),
        "player_service_games_won_pct": (round(player_stats.get("service_games_won_pct"), 1)
                                         if player_stats.get("service_games_won_pct") is not None else None),
        "player_return_games_won_pct":  (round(player_stats.get("return_games_won_pct"), 1)
                                         if player_stats.get("return_games_won_pct") is not None else None),
        "opp_service_games_won_pct":    (round(opponent_stats.get("service_games_won_pct"), 1)
                                         if opponent_stats.get("service_games_won_pct") is not None else None),
        "opp_return_games_won_pct":     (round(opponent_stats.get("return_games_won_pct"), 1)
                                         if opponent_stats.get("return_games_won_pct") is not None else None),
        "opp_server_quality_tier":  _server_quality_tier_sgw(
                                        opponent_stats.get("service_games_won_pct"), tour),
        "environment":           env,
        "h2h_bp_avg":            round(h2h_bp_avg, 1) if h2h_used else None,
        # ── Quality flags ─────────────────────────────────────────────────────
        "sanity_failed":         sanity_failed,
        "all_surface_blended":   all_surface_blended,
        "all_surface_ref":       round(all_surface_ref, 2) if all_surface_ref else None,
        "ta_used":               ta_used,
        "ta_surface_matches":    ta_surface_matches,
        "p1_ret":                round(p1_ret, 1),
        "p2_srv":                round(p2_srv, 1),
        # ── Expected-sets exposure ────────────────────────────────────────────
        "expected_sets":         round(expected_sets, 2),
        "competitiveness":       comp_label,
        "win_prob_gap":          round(win_prob_gap, 1),
        "p1_win_prob":           round(p_prob, 1),
        "p2_win_prob":           round(o_prob, 1),
        "avg_historical_sets":   round(avg_hist_sets, 2),
        "is_bo5":                is_bo5,
        "bp_won_per_set":        round(base_proj / max(avg_hist_sets, 0.01), 3),
        # ── Reality-check flag (warning only, not a cap) ─────────────────────
        "bp_high_projection":    bp_high_projection,
        "bp_high_threshold":     _high_threshold,
        # ── A1 interim outcome-inversion guard (block, not cap) ──────────────
        "bp_suspended":          bp_suspended,
        "bp_suspend_reason":     bp_suspend_reason,
        "bp_momentum_capped":    momentum_capped,
        "bp_momentum_cap":       momentum_cap,
        "bp_momentum_raw":       round(momentum_bonus_raw, 3),
    }


def _last_name(name: str) -> str:
    parts = (name or "").strip().split()
    return parts[-1] if parts else name


def _fmt_num(val, fmt: str = ".1f", default: str = "—") -> str:
    if val is None:
        return default
    try:
        return format(float(val), fmt)
    except Exception:
        return default


def _last_n_values(matches: list, key: str, n: int = 5) -> list:
    """Pull the last `n` non-None values of `key` from the surface match log."""
    if not matches:
        return []
    out = []
    for m in matches[:n]:
        v = m.get(key)
        if v is not None:
            try:
                out.append(round(float(v), 1))
            except Exception:
                pass
    return out


def _under_over_count(values: list, line: float) -> tuple:
    """Returns (over_count, under_count) for a list of values vs the line."""
    if not values or line <= 0:
        return 0, 0
    over  = sum(1 for v in values if v > line)
    under = sum(1 for v in values if v < line)
    return over, under


def _window_phrase(meta: dict) -> str:
    """
    Phrase describing the time window the headline figure was drawn from.
      52w available, healthy           → "in the last 52 weeks"
      2yr fallback                     → "in the last two years"
      TA log unavailable (Sofascore-only) → "in recent form"
      otherwise                        → "in recent form"
    """
    if not meta:
        return "in recent form"
    tier = meta.get("tier", "none")
    if tier == "52w":
        return "in the last 52 weeks"
    if tier == "2yr":
        return "in the last two years"
    return "in recent form"


def _recent_form_phrase(meta: dict, surface: str, player_name: str) -> str:
    """
    Natural-language sample-size acknowledgment when data is thin. Returns
    empty string for healthy samples (≥5 surface matches in 52 weeks) or when
    TA is genuinely unavailable (because the Sofascore tiers still carry the
    projection — there's no point telling the bettor we couldn't reach TA).
    """
    if not meta:
        return ""
    tier      = meta.get("tier", "none")
    surf_n    = meta.get("surface_n", 0) or 0
    total_n   = meta.get("all_surfaces_n", 0) or 0
    warning   = meta.get("warning")
    last      = _last_name(player_name)

    # TA log missing — quietly skip. Don't claim the player has been "quiet".
    if warning == "ta_unavailable" or tier == "ta_unavailable":
        return ""
    if warning == "insufficient":
        return (f" {last} has been quiet recently — only {total_n} matches across all "
                f"surfaces in the last 52 weeks, so the read here is loose.")
    if tier == "52w" and surf_n >= 5:
        return ""  # healthy — don't mention sample size
    if surf_n < 5 and total_n >= 20:
        # Surface specialist case — busy player, just not on this surface
        return (f" {last} has limited {surface.lower()} appearances in the last 52 "
                f"weeks with only {surf_n} matches tracked on the surface, so the "
                f"{surface.lower()} tendencies are based on a small recent sample.")
    if tier == "2yr" and surf_n > 0:
        return (f" {last}'s {surface.lower()} sample is thin in the last year — "
                f"this leans on {surf_n} matches across the last two years.")
    return ""


# ── Prop-specific report builders ────────────────────────────────────────────
def _report_aces(player_name, opponent_name, surface, court, projection,
                 player_surface_stats, opponent_surface_stats,
                 player_hand, opponent_hand,
                 player_recent_meta, prop_line,
                 last5_matches) -> str:
    """4-6 sentence aces-only scouting report."""
    from src.constants import COURT_CPR, CPR_NEUTRAL
    p_last, o_last = _last_name(player_name), _last_name(opponent_name)

    # Prefer the surface ace rate; when there's no surface serve sample (e.g. no
    # recent grass matches) fall back to the player's overall all-surface rate so
    # the report shows the figure the model actually leaned on, not a blank dash.
    _p_aces_surf = player_surface_stats.get("aces")
    _used_overall = _p_aces_surf is None
    p_aces_val  = _p_aces_surf if _p_aces_surf is not None else player_surface_stats.get("overall_aces")
    p_aces      = _fmt_num(p_aces_val, ".1f")
    p_surf_n    = (player_recent_meta or {}).get("surface_n", 0)
    opp_against = projection.get("opp_ace_against")
    suppress    = projection.get("suppression_factor", 1.0) or 1.0
    cpr         = projection.get("cpr", COURT_CPR.get(court, CPR_NEUTRAL))
    cpr_factor  = projection.get("cpr_factor", 1.0) or 1.0
    hand_factor = projection.get("hand_factor", 1.0) or 1.0
    lean        = projection.get("lean", "NEUTRAL")
    exp_sets    = projection.get("expected_sets")

    sentences = []

    # 1. Player ace rate + sample. When TA is unavailable the figure is
    # driven by Sofascore tiers rather than a 52-week window — phrase it
    # honestly instead of claiming a window we don't have.
    sample_note = ""
    if p_surf_n and p_surf_n >= 5:
        sample_note = f" across {p_surf_n} matches"
    window_phrase = _window_phrase(player_recent_meta)
    if _used_overall and p_aces_val is not None:
        sentences.append(
            f"{player_name} averages {p_aces} aces per match across all surfaces — "
            f"with no recent {surface.lower()} serve sample, the projection leans on "
            f"that overall rate rather than a thin surface split."
        )
    else:
        sentences.append(
            f"{player_name} averages {p_aces} aces per match on {surface.lower()} "
            f"{window_phrase}{sample_note}."
        )

    # 2. Opponent return quality / aces conceded
    if opp_against is not None:
        suppress_pct = abs(1.0 - suppress) * 100
        if suppress < 0.98:
            tail = f"above tour average, applying a {suppress_pct:.0f}% suppression factor"
        elif suppress > 1.02:
            tail = f"below tour average, applying a {suppress_pct:.0f}% boost factor"
        else:
            tail = "roughly tour average — no adjustment to the base rate"
        sentences.append(
            f"{o_last} concedes {opp_against:.1f} aces per match on {surface.lower()} "
            f"as a returner — {tail}."
        )
    else:
        ret_pts = opponent_surface_stats.get("return_first_serve_pts_won")
        if ret_pts is not None:
            sentences.append(
                f"{o_last}'s first-serve return points won sits at {ret_pts:.0f}% "
                f"on {surface.lower()} — "
                f"{'a tough returner' if ret_pts > 36 else 'a beatable returner'}."
            )

    # 3. Handedness + CPR effect (combined to save sentences)
    hand_note = ""
    if player_hand and opponent_hand and player_hand != opponent_hand:
        if hand_factor > 1.01:
            hand_note = (f" The {player_hand}H vs {opponent_hand}H matchup opens up "
                         f"ace angles for {p_last} (+{(hand_factor - 1) * 100:.0f}%).")
        elif hand_factor < 0.99:
            hand_note = (f" The {player_hand}H vs {opponent_hand}H matchup cuts into "
                         f"{p_last}'s ace angles ({(hand_factor - 1) * 100:.0f}%).")
        else:
            hand_note = (f" {player_hand}H vs {opponent_hand}H matchup is neutral on "
                         f"ace production.")
    elif player_hand and opponent_hand:
        hand_note = f" Both players are {player_hand}-handed, no handedness adjustment."

    cpr_pct = abs(1.0 - cpr_factor) * 100
    cpr_dir = "boosts" if cpr_factor > 1.0 else "reduces"
    court_label = court if court and court not in ("", "None") else f"{surface.lower()} courts"
    if cpr_pct >= 3:
        sentences.append(
            f"{surface} CPR {cpr} at {court_label} {cpr_dir} ace output by "
            f"{cpr_pct:.0f}% from baseline.{hand_note}"
        )
    elif hand_note:
        sentences.append(hand_note.strip())

    # 4. Last 5 trend
    last5 = _last_n_values(last5_matches, "aces", 5)
    if last5 and prop_line > 0:
        over, under = _under_over_count(last5, prop_line)
        ace_str = " ".join(str(int(v)) if v == int(v) else f"{v}" for v in last5)
        direction = "went over" if over >= under else "went under"
        sentences.append(
            f"Across {p_last}'s last 5 matches (any surface) he hit {ace_str} aces — "
            f"{max(over, under)} of 5 {direction} the {prop_line:.1f} line, "
            f"one input among the surface and overall rates."
        )

    # Data-limit acknowledgement (only if warranted)
    limit_phrase = _recent_form_phrase(player_recent_meta, surface, player_name)
    if limit_phrase:
        sentences.append(limit_phrase.strip())

    # 5. Closing directional lean
    if prop_line > 0:
        sentences.append(
            f"Conditions lean {lean.title()} {prop_line:.1f} aces."
            if lean in ("OVER", "UNDER") else
            f"No clear edge on the {prop_line:.1f} aces line — stay off."
        )
    else:
        sentences.append(
            f"Lean is {lean.title()} on aces."
            if lean in ("OVER", "UNDER") else
            "No directional edge on aces."
        )

    return " ".join(sentences[:6])


def _report_bp(player_name, opponent_name, surface, court, projection,
               player_surface_stats, opponent_surface_stats,
               player_recent_meta, prop_line, h2h_summary) -> str:
    """4-6 sentence break-points-only scouting report."""
    p_last, o_last = _last_name(player_name), _last_name(opponent_name)

    conv        = projection.get("conv_rate_pct")
    surf_conv_n = projection.get("surf_conv_sample") or (player_recent_meta or {}).get("surface_n", 0)
    opp_faced   = projection.get("opp_bp_faced")
    serve_tier  = projection.get("opp_serve_tier")
    env         = projection.get("environment", "STANDARD")
    match_fmt   = projection.get("match_format", "best_of_3")
    fmt_label   = "best-of-5" if match_fmt == "best_of_5" else "best-of-3"
    exp_sets    = projection.get("expected_sets")
    comp        = projection.get("competitiveness")
    lean        = projection.get("lean", "NEUTRAL")

    sentences = []

    # 1. Player conversion rate on surface
    if conv is not None:
        sample_note = f" across {surf_conv_n} matches" if surf_conv_n and surf_conv_n >= 5 else ""
        window_phrase = _window_phrase(player_recent_meta)
        sentences.append(
            f"{player_name} has converted {conv:.0f}% of break points on "
            f"{surface.lower()} {window_phrase}{sample_note}."
        )

    # 2. Opponent BP opportunities conceded
    if opp_faced is not None:
        serve_qual = {
            "Elite": "elite hold — opportunities will be limited",
            "Good":  "solid hold — each opportunity counts",
            "Weak":  "leaky hold — opportunity pool is inflated",
        }.get(serve_tier, "average hold")
        sentences.append(
            f"{o_last} faces {opp_faced:.1f} BPs per match on {surface.lower()} "
            f"({serve_qual})."
        )

    # 2b. Opponent server-quality tier + the player's (quality-adjusted) BP
    # creation against servers of this calibre — addresses that BP stats padded
    # against weak servers don't predict performance vs strong ones (Part 5).
    sq_tier = projection.get("opp_server_quality_tier")
    opp_sgw = projection.get("opp_service_games_won_pct")
    bp_gen  = projection.get("bp_generated_per_match")
    bp_genq = projection.get("bp_generated_quality_adj")
    if sq_tier and bp_gen is not None:
        sgw_txt = (f"{o_last} wins {opp_sgw:.0f}% of service games on {surface.lower()} "
                   f"— {sq_tier.lower()}" if opp_sgw is not None
                   else f"{o_last} rates as a {sq_tier.lower()}")
        if bp_genq is not None and abs(bp_genq - bp_gen) >= 0.3:
            gen_txt = (f"{p_last} generates {bp_gen:.1f} BP/match, "
                       f"{bp_genq:.1f} once quality-adjusted for the servers he's faced")
        else:
            gen_txt = f"{p_last} generates {bp_gen:.1f} BP/match against this calibre of server"
        sentences.append(f"{sgw_txt}; {gen_txt}.")

    # 3. Match environment
    env_label = {
        "HIGH_BREAK": "high-break environment — both servers leaky",
        "SERVE_DOM":  "serve-dominant environment — breaks are at a premium",
        "RET_EDGE":   "returner-edge environment — return quality outpaces serve",
        "WEAK_SERVE": "weak-serve environment — breaks come freely",
        "STANDARD":   "standard environment — no extreme tilt",
    }.get(env, "standard environment")
    sentences.append(f"Match profile is a {env_label}.")

    # 4. Match format + expected sets
    if exp_sets is not None and comp:
        sentences.append(
            f"Format is {fmt_label} with {exp_sets:.1f} expected sets ({comp.lower()}) "
            f"— the longer the match, the more BP windows accumulate."
        )

    # H2H reference (optional)
    if h2h_summary and h2h_summary.get("bp_avg") is not None:
        bp_avg = h2h_summary["bp_avg"]
        sentences.append(
            f"In the H2H {p_last} has averaged {bp_avg:.1f} BPs won across "
            f"{h2h_summary.get('total', 0)} prior meetings."
        )

    # Data-limit acknowledgement
    limit_phrase = _recent_form_phrase(player_recent_meta, surface, player_name)
    if limit_phrase:
        sentences.append(limit_phrase.strip())

    # 5. Closing directional lean
    if prop_line > 0:
        if lean == "OVER":
            sentences.append(f"Line looks beatable Over {prop_line:.1f} BPs won.")
        elif lean == "UNDER":
            sentences.append(f"Line looks rich — lean Under {prop_line:.1f} BPs won.")
        else:
            sentences.append(f"No clean edge on the {prop_line:.1f} line — pass.")
    else:
        sentences.append(
            f"Lean is {lean.title()} on break points won." if lean in ("OVER", "UNDER")
            else "No directional edge on break points."
        )

    return " ".join(sentences[:6])


def _report_df(player_name, opponent_name, surface, court, projection,
               player_surface_stats, opponent_surface_stats,
               player_recent_meta, prop_line, last5_matches) -> str:
    """4-6 sentence double-faults-only scouting report."""
    p_last, o_last = _last_name(player_name), _last_name(opponent_name)

    p_dfs       = _fmt_num(player_surface_stats.get("double_faults"), ".1f")
    p_surf_n    = (player_recent_meta or {}).get("surface_n", 0)
    pressure    = projection.get("pressure_factor", 1.0) or 1.0
    o_ret2      = opponent_surface_stats.get("return_second_serve_pts_won")
    o_ret1      = opponent_surface_stats.get("return_first_serve_pts_won")
    lean        = projection.get("lean", "NEUTRAL")

    sentences = []

    # 1. Player DF rate on surface
    sample_note = f" across {p_surf_n} matches" if p_surf_n and p_surf_n >= 5 else ""
    window_phrase = _window_phrase(player_recent_meta)
    sentences.append(
        f"{player_name} averages {p_dfs} double faults per match on "
        f"{surface.lower()} {window_phrase}{sample_note}."
    )

    # 2. Opponent return pressure on 2nd serve
    if o_ret2 is not None:
        pressure_dir = (
            "applies real pressure on second serves"
            if o_ret2 > 53 else
            "doesn't apply much pressure on second serves"
            if o_ret2 < 48 else
            "applies average second-serve pressure"
        )
        sentences.append(
            f"{o_last} wins {o_ret2:.0f}% of return points on second serve — "
            f"{pressure_dir} ({(pressure - 1) * 100:+.0f}% pressure factor)."
        )
    elif o_ret1 is not None:
        sentences.append(
            f"{o_last}'s return game runs at {o_ret1:.0f}% on first serve — "
            f"applying a {(pressure - 1) * 100:+.0f}% pressure factor on second balls."
        )

    # 3. Surface-specific DF tendency
    surface_note = {
        "Clay":  "Clay gives servers more time to recover on the second ball — DFs slightly suppressed.",
        "Hard":  "Hard courts are neutral on second-serve risk.",
        "Grass": "Grass shortens points so servers push the second ball harder — DFs creep up.",
    }.get(surface, "")
    if surface_note:
        sentences.append(surface_note)

    # 4. Last 5 trend
    last5 = _last_n_values(last5_matches, "double_faults", 5)
    if last5 and prop_line > 0:
        over, under = _under_over_count(last5, prop_line)
        df_str = " ".join(str(int(v)) if v == int(v) else f"{v}" for v in last5)
        direction = "went over" if over >= under else "went under"
        sentences.append(
            f"Across {p_last}'s last 5 matches (any surface) he threw {df_str} double faults — "
            f"{max(over, under)} of 5 {direction} the {prop_line:.1f} line."
        )

    # Data-limit acknowledgement
    limit_phrase = _recent_form_phrase(player_recent_meta, surface, player_name)
    if limit_phrase:
        sentences.append(limit_phrase.strip())

    # 5. Closing directional lean
    if prop_line > 0:
        sentences.append(
            f"Lean is {lean.title()} {prop_line:.1f} double faults."
            if lean in ("OVER", "UNDER") else
            f"No directional edge on the {prop_line:.1f} double-fault line."
        )
    else:
        sentences.append(
            f"Lean is {lean.title()} on double faults."
            if lean in ("OVER", "UNDER") else
            "No directional edge on double faults."
        )

    return " ".join(sentences[:6])


def _report_total_games(player_name, opponent_name, surface, court, projection,
                        player_surface_stats, opponent_surface_stats,
                        player_recent_meta, prop_line, h2h_summary) -> str:
    """4-6 sentence total-games-only scouting report."""
    from src.constants import COURT_CPR, CPR_NEUTRAL
    p_last, o_last = _last_name(player_name), _last_name(opponent_name)

    p_1sw       = _fmt_num(projection.get("p1_srv") or player_surface_stats.get("first_serve_pts_won"), ".0f")
    o_1sw       = _fmt_num(projection.get("p2_srv") or opponent_surface_stats.get("first_serve_pts_won"), ".0f")
    ch          = projection.get("combined_hold")
    gps         = projection.get("games_per_set")
    exp_sets    = projection.get("expected_sets")
    comp        = projection.get("competitiveness")
    env         = projection.get("environment", "STANDARD")
    cpr         = projection.get("cpr", COURT_CPR.get(court, CPR_NEUTRAL))
    lean        = projection.get("lean", "NEUTRAL")

    sentences = []

    # 1. Hold rates for both
    sentences.append(
        f"On {surface.lower()}, {p_last} holds at {p_1sw}% on first serve and "
        f"{o_last} at {o_1sw}% — combined hold of {ch:.0f}%."
        if ch is not None else
        f"On {surface.lower()}, {p_last} holds at {p_1sw}% on first serve and "
        f"{o_last} at {o_1sw}%."
    )

    # 2. Match environment
    env_label = {
        "HIGH_BREAK": "high-break environment — sets run long with multiple breaks",
        "SERVE_DOM":  "serve-dominant environment — sets tend to go to tiebreaks",
        "RET_EDGE":   "returner-edge environment — return quality keeps sets tight",
        "WEAK_SERVE": "weak-serve environment — frequent breaks shorten sets",
        "STANDARD":   "standard environment — no extreme tilt on game volume",
    }.get(env, "standard environment")
    sentences.append(f"Match profile is a {env_label}.")

    # 3. Expected sets + projected games
    if exp_sets is not None and gps is not None and comp:
        sentences.append(
            f"Expected sets sits at {exp_sets:.1f} ({comp.lower()}) at "
            f"{gps:.1f} games per set."
        )

    # 4. H2H games avg + CPR effect
    extras = []
    if h2h_summary and h2h_summary.get("games_avg") is not None:
        ga = h2h_summary["games_avg"]
        extras.append(
            f"H2H on {surface.lower()} averages {ga:.1f} total games across "
            f"{h2h_summary.get('total', 0)} prior meetings"
        )
    if cpr <= 28:
        extras.append(f"slow {surface.lower()} (CPR {cpr}) adds to game volume")
    elif cpr >= 43:
        extras.append(f"fast court (CPR {cpr}) trims a fraction of a game per set")
    if extras:
        sentences.append(("; ".join(extras)).capitalize() + ".")

    # Data-limit acknowledgement
    limit_phrase = _recent_form_phrase(player_recent_meta, surface, player_name)
    if limit_phrase:
        sentences.append(limit_phrase.strip())

    # 5. Closing directional lean
    if prop_line > 0:
        sentences.append(
            f"Total games projects {lean.title()} {prop_line:.1f}."
            if lean in ("OVER", "UNDER") else
            f"No directional edge on {prop_line:.1f} total games."
        )
    else:
        sentences.append(
            f"Lean is {lean.title()} on total games." if lean in ("OVER", "UNDER")
            else "No directional edge on total games."
        )

    return " ".join(sentences[:6])


def generate_scouting_report(
    player_name: str,
    opponent_name: str,
    player_surface_stats: dict,
    opponent_surface_stats: dict,
    player_all_stats: dict,
    opponent_all_stats: dict,
    surface: str,
    court: str,
    prop_type: str,
    projection: dict,
    player_arch: str,
    opponent_arch: str,
    h2h_summary: dict = None,
    player_hand: str = None,
    opponent_hand: str = None,
    player_recent_results: list = None,
    opponent_recent_results: list = None,
    ta_career_matches: int = 0,
    data_quality: str = "moderate",
    player_recent_meta: dict = None,
    opponent_recent_meta: dict = None,
    prop_line: float = 0.0,
    player_surface_matches: list = None,
) -> str:
    """
    Prop-specific scouting report — 4 to 6 sentences max, every sentence
    carries a specific number or context point relevant to the selected prop.
    The closing sentence always states a directional lean.

    Reports are routed by prop_type so the bettor never sees stats irrelevant
    to what they're trying to decide. Aces reports do not discuss break
    points; total-games reports do not discuss ace rates; etc.

    Data-limitation acknowledgements are woven into the report naturally
    rather than appearing as a separate header — see _recent_form_phrase.
    """
    common_kwargs = dict(
        player_name=player_name,
        opponent_name=opponent_name,
        surface=surface,
        court=court,
        projection=projection,
        player_surface_stats=player_surface_stats or {},
        opponent_surface_stats=opponent_surface_stats or {},
        player_recent_meta=player_recent_meta,
        prop_line=prop_line or 0.0,
    )

    if prop_type == "Aces":
        return _report_aces(
            **common_kwargs,
            player_hand=player_hand,
            opponent_hand=opponent_hand,
            last5_matches=player_surface_matches or [],
        )
    if prop_type == "Double Faults":
        return _report_df(
            **common_kwargs,
            last5_matches=player_surface_matches or [],
        )
    if prop_type == "Total Games":
        return _report_total_games(
            **common_kwargs,
            h2h_summary=h2h_summary,
        )
    if prop_type == "Break Points Won":
        return _report_bp(
            **common_kwargs,
            h2h_summary=h2h_summary,
        )

    # Fallback for unknown prop types
    lean = projection.get("lean", "NEUTRAL")
    return f"{player_name} vs {opponent_name} on {surface}. Lean is {lean.title()}."
