"""
NFL model versions — one tag per shipped change, oldest first.

Mirrors nba/versions.py (FREEZE_LOG 20). The NFL rebuild (operator,
2026-10-25: "we need a massive nfl rework", the boards held meanwhile —
FREEZE_LOG 63) ships the same way the NBA's did: every change goes out under
a new NFL model_version, every pick and every priced line is stamped with the
version that priced it, and no table ever pools across tags.

THE FIRST TAG IS THE MODEL AS IT WAS HELD. Until 2026-10-25 nothing NFL carried
a version, so the Phase 0 record (docs/signals/nfl-rework-phase0-2026-10-25.md)
could not say which build produced a number. The first tag names that build
so the rebuilt one has something to be measured against on the same footing.

HOW A PREVIOUS-VERSION PROJECTION IS BUILT — the NBA's arrangement, for when
there is a previous version. Every behaviour change in the projector is keyed
here and asked for through applies(key, version); the live scan prices with
version=None (everything on), and a re-price with version=previous() switches
off exactly the newest change. ladder() lists the tags for
drivers.projection_by_version. With one tag there is nothing to switch off:
previous() is None and nothing is re-priced.

NEVER POOL ACROSS TAGS (operator rule, 2026-10-15).
"""

# (tag, change key, one-line description). Append; never reorder or edit a
# shipped tag — the record carries them.
CHANGES = [
    ("2026.10.25-nfl-v1", "v1",
     "the model as it stood when the boards were held, FREEZE_LOG 63"),
    ("2026.10.26-nfl-v2", "v2",
     "opportunity share x efficiency with availability; walk-forward "
     "distribution, calibrated and market-anchored probability (FREEZE_LOG 64)"),
    ("2026.11.03-nfl-v3", "v2_fix",
     "v2 with the live rotation priced as uncertain: each man's share normalised "
     "on his chance of playing, shares on a 10-game half-life with the teammate "
     "context cut off (model2 NFL_V2_FIX; FREEZE_LOG 82)"),
    ("2026.11.15-nfl-v4", "v4_share",
     "v3 with the team-share normalisation applied part-way — a man keeps 0.55 of "
     "his carry factor and 0.50 of his target factor, because only about half of a "
     "vacated (or returning) share moves to the men already in the rotation — and "
     "the probability refitted on v4's own walk-forward errors under production's "
     "information (model2.NORM_PARTIAL, _ratios4; analysis/nfl_v3_rushpass)"),
]

MODEL_VERSION = CHANGES[-1][0]

# ── THE LIVE PIN (operator 2026-11-02: "Roll live posting back to v1
# immediately") ──────────────────────────────────────────────────────────────
# The build that prices the live boards when no version is asked for. v2
# projected starters 15-36% under the line on every posted play from 10/26
# (Chase 56.8 receiving yards against 81.5) and leaned UNDER ~90% of the time,
# so the live default is pinned back to v1 until a fixed build beats v1 on the
# same games. NFL_LIVE_VERSION names any tag in CHANGES ("latest" = the newest);
# unset, the code default below applies. index(None) — "the current build" —
# reads the pin, so applies(), project() and every stamp follow it.
#
# THE FIXED BUILD WON (2026-11-03): v3 beat v1 on the same games, pooled over
# the props, on hit rate, projection error and calibration on proxy 2025, proxy
# 2026 and the book lines (FREEZE_LOG 82, analysis/nfl_v2_fix/score_final.md),
# so the pin moves to it. NFL_LIVE_VERSION=2026.10.25-nfl-v1 is the rollback.
#
# v4 (2026-11-15) SHIPS (operator 2026-11-15, on FREEZE_LOG 92's verdict — a
# pass on proxy-2026 and the three book sets, proxy-2025 hit short by 3 of
# 5,601: "carry out step 1"). NFL_LIVE_VERSION=2026.11.03-nfl-v3 is the
# rollback (scripts/rollback.sh nfl-v4).
import os as _os
_LIVE_DEFAULT = "2026.11.15-nfl-v4"
LIVE_VERSION = (_os.getenv("NFL_LIVE_VERSION", _LIVE_DEFAULT) or _LIVE_DEFAULT).strip()
if LIVE_VERSION == "latest" or LIVE_VERSION not in [t for t, _, _ in CHANGES]:
    LIVE_VERSION = MODEL_VERSION
# What a pick priced by the live build is stamped with.
MODEL_VERSION = LIVE_VERSION

# Rows logged before any tag was stored. nfl_picks rows from before the column
# keep "" — they are NOT backfilled with the first tag, because nothing can
# prove which build priced them (the v1 code moved through September and
# October without a marker).
PRE_TAG = ""


def tags() -> list:
    return [t for t, _, _ in CHANGES]


def index(tag: str = None) -> int:
    """Position of a tag in CHANGES; the LIVE build (LIVE_VERSION) when tag is
    None, the newest when the tag is unknown."""
    if tag is None:
        tag = LIVE_VERSION
    for i, (t, _, _) in enumerate(CHANGES):
        if t == tag:
            return i
    return len(CHANGES) - 1


def previous(tag: str = None):
    """The tag before `tag` (default: before the current one), or None."""
    i = index(tag)
    return CHANGES[i - 1][0] if i > 0 else None


def applies(key: str, version: str = None) -> bool:
    """Is the change `key` in effect when pricing as `version`?

    version None means the current build — every change on. An unknown key
    is treated as always on, so a typo cannot silently switch a live change
    off; the verification scripts assert every key they expect.
    """
    for i, (_, k, _) in enumerate(CHANGES):
        if k == key:
            return i <= index(version)
    return True


def describe(tag: str = None) -> str:
    i = index(tag)
    return CHANGES[i][2]


def ladder(since: str = None) -> list:
    """The tags from `since` (default: the first) up to the current one,
    oldest first — what a scan re-prices each row under for
    drivers.projection_by_version once there is more than one tag. Stops at
    the LIVE build: a newer tag held behind the pin is not on the ladder."""
    i0 = index(since) if since else 0
    return [t for t, _, _ in CHANGES[i0:index() + 1]]
