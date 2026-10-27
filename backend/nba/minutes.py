"""
NBA minutes model — how long he plays tonight, built from what moves minutes.

OPERATOR, 2026-10-16 (priority 3 of the NBA rebuild): "Project minutes from
starting or bench role, recent minutes trend, minutes restrictions from the
injury report, back-to-backs and rest, and blowout risk from the game
spread. Track projected versus actual minutes for every game."

MINUTES ARE THE MASTER VARIABLE (usage.py says why), and until this module
they were one number: 0.65 x a decayed last-ten plus 0.35 x the season mean.
That blend stays as the BASE — it is the player's established workload and
it is what the sigma bands were fitted on — and the terms below move it, each
one bounded, each one named on the row:

    ROLE / TREND     the last TWO games against the blend (three before
                     2026.10.27-trend-last2). Both on the same side of it by
                     five minutes or more is a role change (into or out of
                     the starting five, a new closing role, a demotion), and
                     the base moves halfway to their average. Replayed on
                     every game of 2024-25 and 2025-26, two games read a role
                     change sooner and beat three in every game-number
                     bucket (operator 2026-10-27: "use this seasons games
                     only as much as possible before falling back to old
                     data").
    RESTRICTION      the injury report's own words — "minutes restriction",
                     "minute limit", "limited minutes", "restricted" — on a
                     player who is listed and expected to play cap him at
                     RESTRICTION_CAP; a first game back after a long absence
                     (STALE_RED_DAYS, 14+) with no stated cap takes
                     RETURN_FACTOR with a ceiling of RETURN_CAP.
    REST             the second night of a back-to-back costs a starter
                     about 3 % of his minutes and a bench player about half
                     that. This REPLACES the 0.97 the projection used to put
                     on every stat (props.B2B_FACTOR) — same size, now in
                     the minutes where it belongs, so it cannot be applied
                     twice.
    BLOWOUT          a wide spread empties the fourth quarter. From eight
                     points of spread, a starter loses 0.73 % per point
                     (floored at −8 %) and a deep-bench player gains 0.94 %
                     per point (capped at +8 %) — fitted on the real pre-game
                     spreads of 2024-25 to 2026-27 (2026.10.27-blowout-fit;
                     1.2 % / 0.8 % / +5 % before, set by hand); rotation
                     players in between are faded linearly. No spread, no
                     term.

EVERYTHING IS CLAMPED to [0, 40] minutes and the floor in props.py (the 12
minutes the shape tables were fitted on) still applies afterwards. The model
returns every component so the pick's drivers carry the whole derivation and
the weekly log can read projected against actual minutes for each term.

Rule 2: never raises — a failure returns the base with a basis that says so.
"""

import logging
import os
import re

log = logging.getLogger("baseline.nba.minutes")

# Role / trend. TREND_GAMES_FAST from 2026.10.27-trend-last2; the old
# three-game read stays for the earlier versions' re-price.
TREND_GAMES = 3
TREND_GAMES_FAST = 2
TREND_MIN_DELTA = float(os.getenv("NBA_MIN_TREND_DELTA", "5.0") or 5.0)
TREND_WEIGHT = 0.5

# Restrictions.
RESTRICTION_CAP = float(os.getenv("NBA_RESTRICTION_CAP", "24.0") or 24.0)
RETURN_FACTOR = 0.85
RETURN_CAP = 28.0
RETURN_DAYS = 14
_RESTRICTION_RE = re.compile(
    r"minutes?[ -]*(restriction|limit|cap)|limited minutes|restricted minutes|"
    r"on a minutes|minutes restricted|play(ing)? limited minutes|"
    r"minute restriction", re.I)

# Rest.
B2B_STARTER = 0.97
B2B_BENCH = 0.985
STARTER_MINUTES = 28.0
BENCH_MINUTES = 20.0

# Blowout.
BLOWOUT_FROM = 8.0
BLOWOUT_STARTER_PER_PT = 0.012
BLOWOUT_STARTER_FLOOR = -0.08
BLOWOUT_BENCH_PER_PT = 0.008
BLOWOUT_BENCH_CAP = 0.05
# FITTED ON THE REAL PRE-GAME SPREADS (2026.10.27-blowout-fit). The numbers
# above were set by hand and never fitted (minutes investigation 2026-10-27).
# Least squares on every player-game of 2024-25 and 2025-26 against ESPN's
# pre-game spread (2,519 games), base = the production minutes before this
# term: starters lose 0.73% a point beyond 8, the bench gains 0.94% — the old
# term cut starters about half as much again as they really lost (at 14+:
# 0.943 of base against 0.921) and gave the bench less than it got (1.069
# against 1.050). Error, old term -> fitted: 4.803 -> 4.790, 4.727 -> 4.722,
# 4.730 -> 4.723 (2024-25, 2025-26, 2026-27 to date); on |spread| > 8 games
# 4.822 -> 4.787, 4.784 -> 4.769, 4.670 -> 4.647. The spread is what carries a
# missing star into the minutes (operator 2026-10-27: "star offensive player
# out against a good defense can lead to blowouts reducing minutes on both
# sides of the ball"): within a spread band, a missing 28+ minute regular
# moved starters' minutes only ~1% beyond what the spread already said.
BLOWOUT_FIT_STARTER_PER_PT = 0.0073
BLOWOUT_FIT_BENCH_PER_PT = 0.0094
BLOWOUT_FIT_BENCH_CAP = 0.08

MAX_MINUTES = 40.0


def _role_mix(base: float) -> float:
    """0 for a deep-bench workload, 1 for a starter's, linear between."""
    if base >= STARTER_MINUTES:
        return 1.0
    if base <= BENCH_MINUTES:
        return 0.0
    return (base - BENCH_MINUTES) / (STARTER_MINUTES - BENCH_MINUTES)


def project(usage: dict, game: dict = None, inj_entry: dict = None,
            rest: dict = None, version: str = None) -> dict:
    """Project tonight's minutes. {minutes, base, components, basis, applied}.

    `usage` is usage.player_usage()'s dict (minutes, minutes_last3,
    minutes_season, days_since_last, stale, preseason ...). `game` is the
    schedule row (spread_home, total, home/away). `inj_entry` is his own
    injury-report entry, if listed. `rest` is usage.rest_state().

    With `version` before the minutes model, the base is returned untouched
    (applied=False) so projection_prev reproduces the old number.
    """
    from . import versions as _v
    base = float((usage or {}).get("minutes") or 0.0)
    out = {"minutes": round(base, 2), "base": round(base, 2), "components": {},
           "basis": "blend of weighted last 10 and season", "applied": False}
    try:
        if not _v.applies("minutes_model", version):
            out["basis"] = "minutes model not in this model version"
            return out
        if base <= 0:
            return out
        comps, notes = {}, []
        m = base

        # ── ROLE / TREND ─────────────────────────────────────────────────
        series = list((usage or {}).get("minutes_series") or [])
        if _v.applies("trend_last2", version):
            n_tr = TREND_GAMES_FAST
            lastk = (sum(series[:n_tr]) / n_tr) if len(series) >= n_tr else None
        else:
            n_tr = TREND_GAMES
            lastk = (usage or {}).get("minutes_last3")
        if isinstance(lastk, (int, float)) and len(series) >= n_tr:
            recent = series[:n_tr]
            d = float(lastk) - base
            same_side = (all(x - base >= TREND_MIN_DELTA for x in recent)
                         or all(base - x >= TREND_MIN_DELTA for x in recent))
            if abs(d) >= TREND_MIN_DELTA and same_side:
                shift = TREND_WEIGHT * d
                m += shift
                comps["role_trend"] = round(shift, 2)
                notes.append(f"role shift: last {n_tr} avg {lastk:.1f} vs "
                             f"blend {base:.1f} → {'+' if shift >= 0 else ''}{shift:.1f}")

        # ── RESTRICTION / RETURN ─────────────────────────────────────────
        text = " ".join(str((inj_entry or {}).get(k) or "")
                        for k in ("comment", "detail_text", "detail"))
        restricted = bool(_RESTRICTION_RE.search(text)) if inj_entry else False
        days = (usage or {}).get("days_since_last")
        if restricted and m > RESTRICTION_CAP:
            comps["restriction"] = round(RESTRICTION_CAP - m, 2)
            m = RESTRICTION_CAP
            notes.append(f"injury report says minutes restriction → capped at "
                         f"{RESTRICTION_CAP:.0f}")
        elif (isinstance(days, int) and days >= RETURN_DAYS
              and not (usage or {}).get("preseason")):
            before = m
            m = min(m * RETURN_FACTOR, RETURN_CAP) if m * RETURN_FACTOR > 0 else m
            m = max(m, 0.0)
            comps["return"] = round(m - before, 2)
            notes.append(f"first game back after {days} days → ×{RETURN_FACTOR:g}, "
                         f"ceiling {RETURN_CAP:.0f}")

        # ── REST ─────────────────────────────────────────────────────────
        if (rest or {}).get("back_to_back"):
            mix = _role_mix(base)
            f = B2B_BENCH + (B2B_STARTER - B2B_BENCH) * mix
            comps["rest"] = round(m * (f - 1.0), 2)
            m *= f
            notes.append(f"2nd night of a back-to-back → ×{f:.3f}")

        # ── BLOWOUT ──────────────────────────────────────────────────────
        sh = (game or {}).get("spread_home")
        if isinstance(sh, (int, float)) and abs(float(sh)) > BLOWOUT_FROM:
            pts = abs(float(sh)) - BLOWOUT_FROM
            mix = _role_mix(base)
            if _v.applies("blowout_fit", version):
                starter_adj = max(BLOWOUT_STARTER_FLOOR, -BLOWOUT_FIT_STARTER_PER_PT * pts)
                bench_adj = min(BLOWOUT_FIT_BENCH_CAP, BLOWOUT_FIT_BENCH_PER_PT * pts)
            else:
                starter_adj = max(BLOWOUT_STARTER_FLOOR, -BLOWOUT_STARTER_PER_PT * pts)
                bench_adj = min(BLOWOUT_BENCH_CAP, BLOWOUT_BENCH_PER_PT * pts)
            adj = bench_adj + (starter_adj - bench_adj) * mix
            comps["blowout"] = round(m * adj, 2)
            m *= (1.0 + adj)
            notes.append(f"spread {abs(float(sh)):.1f} → blowout risk "
                         f"{'+' if adj >= 0 else ''}{adj * 100:.1f}%")

        m = max(0.0, min(MAX_MINUTES, m))
        out.update({"minutes": round(m, 2), "components": comps,
                    "basis": ("; ".join(notes) if notes
                              else "blend of weighted last 10 and season — no adjustment"),
                    "applied": True, "restricted": restricted})
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba minutes model failed: %s", str(exc)[:160])
        out["basis"] = "minutes model error — base used"
        return out
