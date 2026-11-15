"""
NFL game props — the four volume props.

    Receiving Yards · Receptions · Rush Yards · Pass Yards

These are 155 of the 200 standard lines on the PrizePicks NFL board. The rest
(Rush+Rec TDs, INT, Pass TDs, Sacks) are all offered at 0.5-1.5 and are
essentially "does it happen at all" questions dominated by red-zone and pressure
luck. They need a different engine and are deliberately not here.

EVERY PROJECTION IS VOLUME x RATE, with volume coming from the game-script
mixture and rate from shrunk player usage:

    receptions      = (team pass att x target share) x catch rate
    receiving yards = targets x yards per target
    rush yards      = carries x yards per carry
    pass yards      = attempts x yards per attempt

THE DISTRIBUTION IS THE OTHER HALF OF THE JOB, and it differs per prop:

  Receptions       counts, low variance, no tail. Negative binomial. The
                   best-behaved prop on the board and the one to trust first.
  Receiving yards  FAT RIGHT TAIL — one 60-yard catch rewrites the game. A
                   normal would systematically misprice the over. Gamma, whose
                   skew is set by the same coefficient of variation measured
                   from real games.
  Rush yards       same shape, slightly tighter; breakaway runs are rarer than
                   deep catches but hit harder.
  Pass yards       closest to symmetric of the four, because it is a sum of
                   ~35 attempts. Normal is defensible here and used.

CV values are FITTED per prop from weekly game logs, not assumed — the same
discipline as the MLB per-prop dispersions, where using one shared value would
have made earned runs look twice as certain as it is.
"""

import logging
import math

log = logging.getLogger("baseline.nfl.props")

SUPPORTED = ("receptions", "receiving_yards", "rush_yards", "pass_yards")

# ── VOLUME FLOORS — REFUSE TO PRICE WHAT THE MODEL WAS NOT FITTED ON ─────────
# The empirical distributions were measured on players at board-realistic
# volume: 3+ targets, 6+ carries, 15+ attempts. Below those the SHAPE is
# completely different, and the model does not merely lose accuracy, it inverts.
#
# The board that exposed this: five of six top plays were "rush yards OVER 0.5"
# for WIDE RECEIVERS. Projecting Puka Nacua at 4.6 rushing yards and calling it
# 89% OVER is nonsense — a receiver takes a handoff in about one game in five,
# so most weeks he records ZERO and the under cashes. His 0.3 carries a game sit
# outside every fitted band, so the table silently lent him the 6-11 carry shape
# of a real running back.
#
# A prop under the floor is not a low-confidence play, it is an unanswerable
# question. It returns {} with a reason rather than a number.
VOLUME_FLOOR = {
    "receiving_yards": ("targets", 3.0),
    "receptions": ("targets", 3.0),
    "rush_yards": ("carries", 6.0),
    "pass_yards": ("pass_attempts", 15.0),
}

# Coefficient of variation (sd / mean) per prop, fitted on 2023-2025 weekly logs
# for players at realistic board volume. Set by fit_dispersion().
# CV IS A FUNCTION OF VOLUME, NOT A CONSTANT — the single most important guard
# against over-inflation here. Measured on 2023-2025 weekly logs, the spread of
# every one of these props narrows sharply as volume rises:
#
#     pass yards      CV 0.741 at 20 att/g  ->  0.322 at 32.5   (2.3x)
#     receiving yds   CV 0.914 at 4 tgt/g   ->  0.522 at 10
#     receptions      CV 0.713 at 4 tgt/g   ->  0.436 at 10
#     rush yards      CV 0.845 at 8 car/g   ->  0.524 at 18
#
# A single pooled CV therefore makes LOW-volume players look far more
# predictable than they are, which is the dangerous direction: it turns a
# coin-flip on a 4.5-yard receiving line into a confident lean. It also makes
# high-volume players look less predictable than they are, throwing away real
# edge. Same pooled-vs-within error as the MLB dispersions, but much larger.
#
# Points are the measured tier midpoints; values in between are interpolated and
# the ends are clamped. Deliberately not a fitted power law — four tiers is not
# enough to justify a functional form, and interpolation cannot extrapolate into
# nonsense.
CV_BY_VOLUME = {
    "pass_yards":      [(20.0, 0.741), (27.5, 0.447), (32.5, 0.322)],
    "receiving_yards": [(4.0, 0.914), (6.0, 0.698), (8.0, 0.579), (10.0, 0.522)],
    "receptions":      [(4.0, 0.713), (6.0, 0.555), (8.0, 0.478), (10.0, 0.436)],
    "rush_yards":      [(8.0, 0.845), (12.5, 0.583), (18.0, 0.524)],
}

# Pooled fallbacks, used only when the volume driver is unavailable.
CV = {
    "receiving_yards": 0.7716,
    "rush_yards": 0.6635,
    "pass_yards": 0.4604,
    "receptions": 0.6324,
}


def cv_for(prop: str, volume: float = None) -> float:
    """Coefficient of variation for this prop at this volume.

    `volume` is the prop's own driver: pass attempts, targets or carries.
    Clamped at both ends — a 2-target receiver is not more volatile than the
    lowest measured tier in any way we have evidence for, and pretending
    otherwise would invent uncertainty as readily as understating it.
    """
    pts = CV_BY_VOLUME.get(prop)
    if not pts or not isinstance(volume, (int, float)) or volume <= 0:
        return CV.get(prop, 0.65)
    if volume <= pts[0][0]:
        return pts[0][1]
    if volume >= pts[-1][0]:
        return pts[-1][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= volume <= x1:
            t = (volume - x0) / (x1 - x0)
            return y0 + t * (y1 - y0)
    return CV.get(prop, 0.65)


# Receptions are a count; the rest are yardage totals.
COUNT_PROPS = ("receptions",)


# ── PLAYER-SPECIFIC MATCHUP FACTOR (features 2-4) ────────────────────────────
# The team-level opponent_factor says how much this DEFENCE allows. These two
# say how much THIS PLAYER has historically handled it — the part a league-wide
# defensive rating cannot know.
#
# BOTH ARE APPLIED TO THE RATE, never to volume, for the same reason
# opponent_factor is: the volume term already carries the opponent through the
# spread, and multiplying it again would double-count.
#
# BOUNDED HARD. These are built from small samples (2-5 games for the defence
# tier, 42-65 targets for man coverage) and are corrections, not drivers. A
# +/-12% band lets a real effect through and stops a two-game fluke from
# rewriting a projection.
MATCHUP_MIN, MATCHUP_MAX = 0.88, 1.12

# How much of the coverage delta to apply. man_delta is measured on a receiver's
# own targets, so it is already player-specific; the weight scales it by how
# much man the DEFENCE actually plays relative to league. A receiver who loses
# 20% to man, facing a defence that plays it at the league rate, gets the full
# 20% * (his man share faced). Facing a zone-heavy defence he gets almost none.
COVERAGE_W = 1.0

# RESILIENCE IS OFF, AND THIS IS A MEASURED DECISION, NOT AN OVERSIGHT.
#
# Consuming defence_splits() resilience made the model WORSE on five of eight
# prop-seasons. Coverage only touches the receiving props, so rush and pass
# yards isolate the resilience term cleanly — and both got worse in BOTH years:
#
#            2025 vs baseline   2024 vs baseline
#   rush_yards      -0.43%           -0.62%
#   pass_yards      -1.40%           -0.27%
#
# Pass yards 2025 fell to -0.90% against a plain season average, i.e. the model
# LOST to the trivial baseline on that prop. The cause is the sample: a
# tough-defence tier holds 2-5 games, so the ratio is mostly noise, and the
# shrinkage toward 1.0 was not enough to contain it.
#
# It stays computed and REPORTED — defense_splits() is genuinely informative to
# read on a card, and the tier rates are real. It is simply not multiplied into
# a projection until the shrinkage prior is fitted against rest-of-season
# outcomes rather than stated. Set RESILIENCE_W above 0 to re-enable.
RESILIENCE_W = 0.0


def _opp_rank(opponent: str, prop: str) -> dict:
    """{rank, of, factor, raw, raw_label} for this defence, or None.

    Rank 1 ALLOWS LEAST — the toughest. Read from ratings.defense_table, the
    same table the board and the player sheet use, so a reader cannot be shown
    two different opinions of the same defence. Never raises: a missing rating
    returns None and the caller simply omits the block.
    """
    from . import ratings as _r
    if not opponent:
        return None
    try:
        tbl = _r.defense_table(prop) or {}
        from .client import normalize_team
        return tbl.get(normalize_team(opponent)) or None
    except Exception:  # noqa: BLE001 — Rule 2, decoration must never cost a price
        log.exception("nfl: defense rank lookup failed for %s / %s",
                      opponent, prop)
        return None


def matchup_factor(player: str, prop: str, opponent: str, season: int = None,
                   before_week: int = None) -> dict:
    """Player-vs-this-opponent rate multiplier. Always returns a factor.

    1.000 with an explanatory basis when there is not enough history — an
    unknown matchup must not silently become a favourable one.
    """
    from . import usage as _usage
    out = {"factor": 1.0, "resilience": None, "coverage": None, "basis": []}
    try:
        # ── feature 2: does his production hold up against good defences ────
        spl = _usage.defense_splits(player, prop, season=season,
                                    before_week=before_week) or {}
        res = spl.get("resilience")          # already shrunk toward 1.0
        if isinstance(res, (int, float)) and spl.get("resilience_n"):
            out["resilience"] = res
            out["basis"].append(f"resilience {res} (n={spl.get('resilience_n')})")

        # ── features 3-4: man/zone, weighted by how much man they play ──────
        cov_f = None
        if prop in ("receiving_yards", "receptions"):
            cs = _usage.coverage_splits(player, season=season,
                                        before_week=before_week) or {}
            md = cs.get("man_delta")
            tend = _usage.team_coverage_tendency(opponent, season=season,
                                                 before_week=before_week) or {}
            mr, lg = tend.get("man_rate"), tend.get("league_man_rate")
            if (isinstance(md, (int, float)) and isinstance(mr, (int, float))
                    and isinstance(lg, (int, float)) and lg > 0):
                # Only the man share of the game is exposed to his man delta.
                cov_f = 1.0 + COVERAGE_W * mr * (md - 1.0)
                out["coverage"] = round(cov_f, 4)
                out["basis"].append(
                    f"man_delta {md} x def man_rate {mr}")

        f = 1.0
        if out["resilience"] is not None and RESILIENCE_W > 0:
            f *= 1.0 + RESILIENCE_W * (out["resilience"] - 1.0)
        if cov_f is not None:
            f *= cov_f
        out["factor"] = round(max(MATCHUP_MIN, min(MATCHUP_MAX, f)), 4)
        out["basis"] = "; ".join(out["basis"]) or "no player history"
        return out
    except Exception:  # noqa: BLE001
        log.exception("nfl matchup_factor failed for %r", player)
        return {"factor": 1.0, "resilience": None, "coverage": None,
                "basis": "error"}


def _gamma_sf(x: float, mean: float, cv: float) -> float:
    """P(X > x) for a gamma with this mean and coefficient of variation.

    Gamma rather than normal because yardage is non-negative and right-skewed:
    a receiver's floor is zero but his ceiling is a 70-yard touchdown. Using a
    symmetric distribution overstates the under on every line above the mean.
    """
    if mean <= 0 or cv <= 0:
        return 0.0
    k = 1.0 / (cv * cv)                 # shape
    theta = mean / k                    # scale
    if x <= 0:
        return 1.0
    # Regularised lower incomplete gamma by series/continued fraction.
    a, xx = k, x / theta
    if xx < a + 1.0:
        term = 1.0 / a
        total = term
        n = a
        for _ in range(500):
            n += 1.0
            term *= xx / n
            total += term
            if abs(term) < abs(total) * 1e-12:
                break
        p = total * math.exp(-xx + a * math.log(xx) - math.lgamma(a))
        return max(0.0, min(1.0, 1.0 - p))
    # Continued fraction for the upper tail.
    tiny = 1e-300
    b = xx + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / b
    h = d
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-12:
            break
    q = math.exp(-xx + a * math.log(xx) - math.lgamma(a)) * h
    return max(0.0, min(1.0, q))


def _nb_over(mu: float, line: float, cv: float) -> dict:
    """P(over/under/push) for a count prop via negative binomial."""
    from core import odds as _odds
    var = (cv * mu) ** 2
    dispersion = max(1.0001, var / mu) if mu > 0 else 1.05
    return _odds.count_over_under(mu, line, dispersion=dispersion)



def projection_mean(u: dict, prop: str, vol: dict, tend: dict, of: float = 1.0):
    """(mu, drivers) — THE per-prop projection maths, in ONE place.

    SHARED BY PRODUCTION AND THE BACKTEST ON PURPOSE. Both used to carry their
    own copy of this, which agreed only for as long as every change was made
    twice. A backtest that measures a different model than production runs is
    worse than no backtest, because it reports confidence in code that is not
    the code being shipped.

    Takes everything already resolved by the caller — usage, the game-script
    volume mixture, the team's tendency and the opponent/matchup rate factor —
    so it contains no I/O and no lookups, only the arithmetic.
    """
    from . import volume as _v
    if prop == "pass_yards":
        # A QB gets HIS OWN attempts scaled by the script, not the team's total.
        # Assigning the whole team's pass volume over-projected every
        # quarterback by 17 yards a game (+8%) in backtest: it silently credits
        # him with snaps taken by a backup, and with attempts he never made in
        # games he left early.
        _neutral = (vol["plays"] * vol["pass_rate"]) or 1.0
        script_ratio = vol["pass_att"] / _neutral
        att = (u["pass_att_per_game"] * script_ratio
               if u.get("pass_att_per_game") else vol["pass_att"])
        # Decomposed so the defence hits ACCURACY, which is what a secondary
        # actually suppresses, rather than a blended Y/A.
        comp_pct = u["completion_pct"] * of
        ypc_ = u["yards_per_completion"]
        return att * comp_pct * ypc_, {
            "pass_attempts": round(att, 1),
            "completion_pct": round(comp_pct, 4),
            "yards_per_completion": ypc_,
            "yards_per_attempt": round(comp_pct * ypc_, 3)}

    if prop == "rush_yards":
        # A back's carries scale with his team's rush attempts, which is the
        # term the mixture moves MOST — and in the opposite direction to the
        # passing props on the same team. Fallbacks come from volume.NEUTRAL,
        # never from literals.
        share = (u["carries_per_game"] /
                 (tend.get("plays_per_game", _v.NEUTRAL["plays"]) *
                  (1 - tend.get("pass_rate", _v.NEUTRAL["pass_rate"])))
                 ) if tend else None
        share = share if share and 0 < share < 1 else (
            u["carries_per_game"] / _v.neutral_rush_att())
        carries = vol["rush_att"] * min(0.95, max(0.0, share))
        ypc_adj = u["yards_per_carry"] * of
        return carries * ypc_adj, {
            "carries": round(carries, 1),
            "carry_share": round(share, 3),
            "yards_per_carry": round(ypc_adj, 3)}

    # TARGETS, not dropbacks — target_share is a share of team TARGETS.
    # See volume.TARGETS_PER_DROPBACK.
    targets = vol.get("targets", vol["pass_att"]) * u["target_share"]
    if prop == "receptions":
        cr = u["catch_rate"] * of
        return targets * cr, {"targets": round(targets, 1),
                              "target_share": u["target_share"],
                              "catch_rate": round(cr, 4)}
    ypt = u["yards_per_target"] * of
    return targets * ypt, {"targets": round(targets, 1),
                           "target_share": u["target_share"],
                           "yards_per_target": round(ypt, 3)}


def project(player: str, prop: str, line: float = None, game: dict = None,
            season: int = None, version: str = None) -> dict:
    """Project one NFL game prop under the current model version.

    v2 (2026-10-26, FREEZE_LOG 64) is nfl.model2 — opportunity share x
    efficiency with availability. v1 is priced beside it on every row and kept
    as `projection_prev` and in drivers.projection_by_version, the NBA's
    ladder, so the two are compared on identical lines from the first scan.
    `version` pins an older build (a re-price); None is the current one.
    """
    from . import versions as _ver
    if not _ver.applies("v2", version):
        out = project_v1(player, prop, line=line, game=game, season=season)
        if out and not out.get("skipped"):
            out["model_version"] = _ver.CHANGES[0][0]
        return out
    from . import model2 as _m2
    # v3 is v2 with the rotation priced as uncertain; pricing AS v2 keeps v2.
    # v4 (held behind the live pin) normalises shares part-way and reads its
    # own probability table; pricing AS v3 keeps v3.
    out = _m2.project(player, prop, line=line, game=game, season=season,
                      fix=_ver.applies("v2_fix", version),
                      v4=_ver.applies("v4_share", version))
    if not out or out.get("skipped"):
        return out
    out["model_version"] = _ver.MODEL_VERSION
    try:
        prev = project_v1(player, prop, line=line, game=game, season=season)
    except Exception:  # noqa: BLE001 — the ladder must never cost the price
        prev = {}
    pv = prev.get("projection") if prev and not prev.get("skipped") else None
    out["projection_prev"] = pv
    out.setdefault("drivers", {})["projection_by_version"] = {
        _ver.CHANGES[0][0]: pv, _ver.MODEL_VERSION: out.get("projection")}
    if prev and not prev.get("skipped"):
        out["v1"] = {k: prev.get(k) for k in ("projection", "lean", "p_over", "p_under")}
    return out


def project_v1(player: str, prop: str, line: float = None, game: dict = None,
               season: int = None) -> dict:
    """Project one NFL game prop — MODEL v1 (2026.10.25-nfl-v1).

    `game` is a schedule row from client.get_schedule() — it supplies the spread
    and total the mixture needs, plus which side the player is on. Without it the
    projection still runs on league-neutral volume and SAYS SO, rather than
    silently dropping the market term.

    Returns {} when usage is too thin. Never raises.
    """
    from . import usage as _usage, volume as _vol, ratings as _rat
    try:
        if prop not in SUPPORTED:
            return {}
        u = _usage.player_usage(player, season=season)
        if not u:
            return {}

        team = (game or {}).get("player_team")
        spread = (game or {}).get("player_spread")
        total = (game or {}).get("total")
        opponent = (game or {}).get("opponent_team")
        tend = _usage.team_tendency(team, season) if team else {}

        # ── OPPONENT ADJUSTMENT — RATE ONLY ─────────────────────────────────
        # The single most important guard against over-inflation in this model.
        # The volume term already reflects the opponent, because the spread that
        # weights the script mixture is itself a statement about how good they
        # are. Multiplying volume by a defensive rating as well would count that
        # once for the market and again for the ratings. So the factor is
        # applied to the RATE — yards per target, yards per carry, completion
        # rate — and nowhere else.
        #
        # Ratings are league-relative and shrunk, so an average defence
        # multiplies by exactly 1.000 and the whole adjustment is a no-op.
        opp = (_rat.opponent_factor(opponent, prop) if opponent
               else {"factor": 1.0, "basis": "no opponent supplied"})
        of = opp.get("factor", 1.0)
        # PLAYER-SPECIFIC layer on top of the team-level defensive rating: how
        # this player has actually handled good defences (feature 2) and man
        # coverage (features 3-4). Rate only, bounded, and 1.000 when unknown.
        mf = matchup_factor(player, prop, opponent, season=season)
        of = of * mf.get("factor", 1.0)
        vol = _vol.team_volume(spread, total,
                               own_pass_rate=tend.get("pass_rate"),
                               own_plays=tend.get("plays_per_game"))

        # ── volume x rate ────────────────────────────────────────────────────
        # SCRIPT RATIO — how far this game's volume sits from the team's own
        # neutral baseline. Applying it to a PLAYER's measured per-game volume
        # keeps him anchored to what he actually does, instead of handing him
        # 100% of the team's snaps.
        mu, drivers = projection_mean(u, prop, vol, tend, of)

        # Volume driver for this prop — the term CV scales with.
        _vol_driver = (drivers.get("pass_attempts") or drivers.get("targets")
                       or drivers.get("carries"))
        # Floor check BEFORE any probability is computed.
        _fname, _floor = VOLUME_FLOOR[prop]
        if _vol_driver is not None and _vol_driver < _floor:
            log.info("nfl %s: %s projects %.2f %s (< %.1f floor) — not priced",
                     prop, player, _vol_driver, _fname, _floor)
            return {"skipped": True, "reason":
                    f"{_vol_driver:.1f} {_fname} is below the {_floor:.0f} the "
                    f"model was fitted on", "player": u["player"], "prop": prop}
        cv = cv_for(prop, _vol_driver)
        out = {
            "sport": "nfl", "prop": prop, "player": u["player"],
            "position": u["position"], "projection": round(mu, 2),
            "sd": round(mu * cv, 2), "cv": round(cv, 4),
            "cv_volume": round(_vol_driver, 2) if _vol_driver else None,
            "games_in_window": u["games"], "window": u["window"],
            "drivers": drivers,
            "volume": {k: vol[k] for k in
                       ("pass_att", "rush_att", "pass_att_sd", "rush_att_sd",
                        "weights", "market_known")},
            "market": vol["market"],
            "opponent": opponent,
            "opponent_factor": round(of, 4),
            "opponent_basis": opp.get("basis"),
            # THE RATING WITH ITS RANK, not a bare multiplier. "x1.0043" tells a
            # reader nothing on its own — it needs to say which defence that is
            # among the thirty-two and what it actually allows. The player sheet
            # already renders exactly this (NflPlayerSheet::MatchupBlock); the
            # projection card could not, because the response never carried it.
            # Same defense_table the board uses, so the two cannot disagree.
            "opponent_rank": _opp_rank(opponent, prop),
            # Stated, never implied: a projection built without a spread has no
            # script mixture behind it and is a weaker claim.
            "script_applied": vol["market_known"],
            # Surfaced so a caller can SAY why a demoted player's volume was
            # cut, rather than silently showing a smaller number. None whenever
            # the player has current-season games (the rescale cannot fire).
            "role_change": u.get("role_change"),
        }

        if isinstance(line, (int, float)):
            if prop in COUNT_PROPS:
                r = _nb_over(mu, line, cv)
                out.update({"line": line, "p_over": round(r["p_over"], 4),
                            "p_under": round(r["p_under"], 4),
                            "p_push": round(r["p_push"], 4), "lean": r["lean"]})
            else:
                # EMPIRICAL FIRST. The gamma is kept only as a fallback for a
                # prop or volume the table does not cover; on everything it does
                # cover it was measurably too skewed toward the under.
                from . import distributions as _dist
                e = _dist.p_over(prop, mu, float(line), _vol_driver)
                if e:
                    # ── FAIR LINE: THE 50/50 POINT, NOT THE MEAN (2026-09-24) ──
                    # `projection` (mu) is an EXPECTED VALUE. Skill-position
                    # yardage is heavily right-skewed, so the typical game lands
                    # well below it — measured medians of actual/mean:
                    #   receiving_yards 3-6 targets  0.817
                    #   rush_yards      6-11 carries 0.842
                    #   pass_yards      any          ~1.005  (QBs are symmetric)
                    #
                    # The lean already comes from P(over), which is median-based,
                    # so mu and the lean DISAGREE for any line between the median
                    # and the mean — an 18%-wide band on low-volume receivers.
                    # That is what produces "proj 50, UNDER 45" on a card, and it
                    # is not a display quirk: board.py computed edge as
                    # (mu - line), so edge could point OVER while the lean said
                    # UNDER, and edge_sd is what orders the board and gates it
                    # through MIN_EDGE_SD.
                    #
                    # fair_line is the line at which this prop is a coin flip.
                    # Deriving edge from it makes edge, lean and P(over) agree by
                    # construction. Same pattern Break Points Won already uses in
                    # tennis (_FAIR_LINE_PROPS), which is why BPW never shows this.
                    #
                    # THE PUBLISHED PROJECTION IS THE FAIR LINE (operator,
                    # 2026-10-12: "baseline projected 25 against a 20 book
                    # line and posted an under, that's not how it has worked
                    # ever"). Leaving `projection` as the mean while the lean
                    # came from the median put "25.1 · UNDER 21.5" on the
                    # website, the app, the record and the line watch — the
                    # Discord board alone had switched to the fair line. Now
                    # the number every surface shows is the one the lean is
                    # derived from, so projection-vs-line and the lean can
                    # never disagree — the same thing tennis's mixture props
                    # (Break Points Won, Fantasy Score, Games Won) have always
                    # done. The mean survives as `projection_mean`, stored
                    # with the pick's drivers, for any analysis that needs the
                    # expected value rather than the coin-flip point.
                    _mr = e.get("median_ratio")
                    _fair = (round(mu * float(_mr), 2)
                             if isinstance(_mr, (int, float)) and _mr > 0 else None)
                    out.update({"line": line,
                                "p_over": round(e["p_over"], 4),
                                "p_under": round(e["p_under"], 4),
                                "lean": e["lean"],
                                "median_ratio": _mr,
                                "fair_line": _fair,
                                "dist_basis": e["basis"]})
                    if isinstance(_fair, (int, float)):
                        out["projection_mean"] = out["projection"]
                        out["projection"] = _fair
                else:
                    pg = _gamma_sf(float(line), mu, cv)
                    out.update({"line": line, "p_over": round(pg, 4),
                                "p_under": round(1 - pg, 4),
                                "lean": "OVER" if pg >= 0.5 else "UNDER",
                                "dist_basis": "gamma fallback"})
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nfl projection failed (%s %s): %s", player, prop, exc)
        return {}


def fit_dispersion(seasons: list = None, min_games: int = 8) -> dict:
    """Fit CV per prop from weekly game logs.

    Restricted to players at realistic BOARD volume — PrizePicks does not post a
    receiving line for a player averaging one target, and including those would
    measure the noise of bench players rather than the spread of the props we
    actually price.
    """
    from . import client
    import pandas as pd
    try:
        seasons = seasons or [2023, 2024, 2025]
        frames = [client.load("stats_player_week", y) for y in seasons]
        frames = [f for f in frames if len(f)]
        if not frames:
            return {}
        df = pd.concat(frames, ignore_index=True)
        df = df[df.get("season_type") == "REG"]
        out = {}
        specs = {
            "receiving_yards": ("receiving_yards", "targets", 3.0),
            "receptions": ("receptions", "targets", 3.0),
            "rush_yards": ("rushing_yards", "carries", 6.0),
            "pass_yards": ("passing_yards", "attempts", 15.0),
        }
        for prop, (col, vol_col, floor) in specs.items():
            d = df[["player_id", col, vol_col]].dropna()
            g = d.groupby("player_id").agg(n=(col, "size"),
                                           vol=(vol_col, "mean"),
                                           mean=(col, "mean"),
                                           sd=(col, "std"))
            g = g[(g["n"] >= min_games) & (g["vol"] >= floor) & (g["mean"] > 0)]
            if not len(g):
                continue
            cv = (g["sd"] / g["mean"]).median()
            out[prop] = {"cv": round(float(cv), 4), "players": int(len(g)),
                         "mean_of_means": round(float(g["mean"].mean()), 2)}
        log.info("nfl fit_dispersion: %s", out)
        return out
    except Exception as exc:  # noqa: BLE001
        log.exception("nfl fit_dispersion failed: %s", exc)
        return {}
