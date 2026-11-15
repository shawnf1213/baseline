"""
NBA model versions — one tag per shipped change, oldest first.

OPERATOR, 2026-10-16 ("NBA rebuild, pushed live"): every change ships under a
new NBA model_version, each pick is stamped with the version that priced it,
and each pick also stores the projection the PREVIOUS version would have
produced, so the Monday log can show what each change did on the same picks.

HOW THE PREVIOUS-VERSION PROJECTION IS BUILT. Every behaviour change in the
projector is keyed here and asked for through applies(key, version). The live
scan prices with version=None (everything on); the board then re-prices each
qualified row once more with version=previous(), which switches off exactly
the newest change and nothing else. That second number is projection_prev.
A change with no projection effect (availability is a filter, the stored id
is a column) still gets a tag, because the record must say which build posted
a pick, but applies() is never asked about it.

NEVER POOL ACROSS TAGS (operator rule, 2026-10-15): the weekly log splits
every NBA table by model_version, the same as tennis.
"""

# (tag, change key, one-line description). Append; never reorder or edit a
# shipped tag — the record carries them.
CHANGES = [
    ("2026.10.12-fair-line", "fair_line",
     "published projection is the fair line (median), not the mean"),
    ("2026.10.16-availability", "availability",
     "injury report re-read before every board and rescan; Out/Doubtful "
     "dropped; Questionable shown on the card; rescan DMs the operator when "
     "a posted player is now Out/Doubtful"),
    ("2026.10.16-fixes", "b2b_local_date",
     "back-to-back on the game's ET date (was the UTC tip-off date); "
     "initials match (P.J. = PJ); NBA.com player id stored on every pick"),
    ("2026.10.16-minutes", "minutes_model",
     "minutes from role/recent trend, injury-report restrictions, rest and "
     "blowout risk from the spread; the back-to-back effect moves from the "
     "stat multiplier to the minutes"),
    ("2026.10.16-market-context", "market_context",
     "team implied total from the ESPN spread and total scales scoring, "
     "threes, fantasy and (softer) assists; capped at 6%"),
    ("2026.10.16-defence-per-poss", "defence_per_poss",
     "opponent defence ranked per 100 possessions, so pace is not counted "
     "twice (pace factor + per-game allowed)"),
    ("2026.10.16-teammate-history", "teammate_history",
     "a listed-out teammate redistributes minutes and per-minute rates from "
     "the player's own games without him (min 5 absent / 10 present, shrunk, "
     "clamped ±15% minutes / ±20% rates); below sample no adjustment; the "
     "flat usage-vacuum boost is retired"),
    ("2026.10.16-confidence-fit", "confidence_fit",
     "confidence is the fitted probability of cashing (logistic on edge/sigma, "
     "component total, combo, minutes cv) once 150 regular-season picks of the "
     "rebuilt engine have graded; until the gate opens the old number posts "
     "and the fit is reported as a proposal"),
    ("2026.10.16-early-season", "early_season",
     "the first 30 games of a season blend last season in: minutes worth 1 "
     "game (last season's full-season mean; dropped for a player who changed "
     "team), per-minute rates worth 4-8 games, team defence and pace worth 10 "
     "games; returning same-team players price from opening night, team "
     "changers after their first game; confidence counts last season's "
     "games, capped at 68 on a player's first game and 72 until 10 games"),
    ("2026.10.21-points-by-shot", "points_by_shot",
     "points = 2 x two-pointers + 3 x threes + free throws, each attempts per "
     "minute x the player's own make rate (beta prior toward the league) with "
     "the opponent's shot-type defence (attempts allowed per 100 possessions "
     "by type, two-point % allowed; rank bands); each player's points and "
     "threes distribution computed exactly from those parts (replaces the "
     "pooled points table and the 3PM negative binomial); combos take the new "
     "points mean; operator 2026-10-21 'yes build it, but live not shadow'"),
    ("2026.10.22-prior-minutes", "prior_minutes_discount",
     "the early-season minutes prior is last season's full-season mean x 0.954 "
     "(same-team players' first 10 games ran 0.959 / 0.949 of last season in "
     "2024-25 / 2025-26); per-minute rates unchanged (they did not fall)"),
    ("2026.10.22-uncapped", "uncapped_confidence",
     "the early-season ceilings (68 on a player's first game, 72 until 10 "
     "games) no longer cap the posted confidence: the framework's own number "
     "shows, as tennis and NFL post theirs; the calibrated chance of hitting "
     "(the model's P(side) shrunk by a slope fitted on graded priced lines) "
     "rides along in shadow as conf_shadow; operator 2026-10-22 'i just want "
     "true confidence to show and have a disbersment of confidence numbers "
     "such as nfl and tennis'"),
    ("2026.10.22-recency", "recency_current_season",
     "early season, the confidence's recent-form read compares THIS season's "
     "games with the line (it read the last 20 games across two seasons, i.e. "
     "last season, and handed +5 to nearly every OVER) and scores 0 until 3 "
     "games this season; operator 2026-10-22 'the prizepicks board posted all "
     "overs, look into this'"),
    ("2026.10.22-fair-edge", "confidence_fair_edge",
     "the confidence grades the edge (edge-to-variance, coin-flip, lean) from "
     "the fair line the lean and the published projection come from, not the "
     "mean — these stats skew up, so the mean stretched OVER edges and shrank "
     "UNDER ones; same investigation"),
    ("2026.10.27-absences-this-season", "absences_current_season",
     "a listed-out teammate's effect on minutes and per-minute rates is read "
     "from THIS season's games only (min 5 absent / 10 present, shrunk, "
     "clamped, as before); below that sample, no adjustment. Last season's "
     "games without him (the October fallback) are no longer read: replayed "
     "over three seasons' opening weeks they made minutes worse every year "
     "(5.03 -> 5.36, 4.66 -> 4.86, 4.64 -> 5.03 min where they applied) and "
     "points / rebounds / assists per minute 1-5% worse; operator 2026-10-27 "
     "'fix everything now and i want it live'"),
    ("2026.10.27-trend-last2", "trend_last2",
     "the role / trend term reads the LAST TWO games (both 5+ minutes off the "
     "blend on the same side: move halfway to their average), not the last "
     "three: better in every game-number bucket of 2024-25 and 2025-26 "
     "(about -0.04 minutes of error overall); operator 2026-10-27 'use this "
     "seasons games only as much as possible before falling back to old data'"),
    ("2026.10.27-role-prior", "rotation_role_prior",
     "early season, a player whose role THIS season (starter or bench, from "
     "this season's starts through last night) differs from last season's "
     "takes last season's minutes IN THAT ROLE as the prior (10+ games), "
     "otherwise no prior; the rotation snapshot (every team's roster, roles "
     "and minutes this season) is rebuilt every morning instead of weekly; "
     "same operator words"),
    ("2026.10.27-blowout-fit", "blowout_fit",
     "the blowout term fitted on the real pre-game spreads (ESPN, 2024-25 to "
     "2026-27): beyond 8 points a starter loses 0.73% of his minutes a point "
     "(was 1.2%, floor -8%) and the bench gains 0.94% (was 0.8%, cap +8% was "
     "+5%); the spread is what carries a missing star into both teams' "
     "minutes; operator 2026-10-27 'star offensive player out against a good "
     "defense can lead to blowouts reducing minutes on both sides of the ball'"),
    ("2026.10.27-opponent-absences", "opponent_absences",
     "the opponent's regulars AT HIS POSITION listed Out/Doubtful tonight, "
     "beyond the usual count in his games this season, raise his per-minute "
     "points / rebounds / assists / threes 1.5 / 0.9 / 1.1 / 1.3% each "
     "(fantasy points in proportion), clamped ±10%; regular = 20+ min over 3+ "
     "of the team's games this season; replayed on 2024-25 and 2025-26; "
     "operator 2026-10-27 'opposing team injury can make an offensive player "
     "stats inflate if the person guarding them is a strong defender and "
     "they're out'"),
    ("2026.10.28-absence-fit", "absence_fit",
     "every regular teammate the pairing cannot price (below its sample — all "
     "October — or back tonight) moves his minutes and per-minute points / "
     "rebounds / assists / threes by a league-wide fit: the regular's minutes "
     "and share of the team's output x his change against the player's base "
     "games (out tonight minus his base games without him), more at the "
     "player's position, minutes more for the bench; fitted on 2024-25 and "
     "2025-26 net of the blowout and market terms, the smaller season's "
     "coefficients, clamped ±15%; the 'usage up' confidence bonus no longer "
     "lifts an UNDER; operator 2026-10-28 'instead of a guard can you create "
     "the projection calibration for such situations in the future'"),
    ("2026.10.31-matchup", "matchup_fit",
     "position defence fitted on top of the team-level read: what the "
     "opponent allows his position (G/F/C) beyond what it allows everyone — "
     "allowed against each player's own expected output, this season blended "
     "with last at 10 team games — times the smaller 2024-25 / 2025-26 "
     "coefficient (points 0.176, rebounds 0.056, assists 0.212, threes 0), "
     "clamped ±5%; the team-level defence is never replaced by last season's "
     "positional rank again, and every book prices on the same position "
     "(board, roster reader, shipped snapshot); head-to-head is logged in "
     "shadow at weight 0 (it predicts only as far as the defence does); "
     "operator 2026-10-31 'h2h performance a player has against a team and "
     "position defense ... need to factor into projection'"),
    ("2026.11.03-calibrated", "calibrated_confidence",
     "the posted and recorded confidence is the calibrated chance of hitting "
     "(the model's P(side) shrunk by the slope fitted on graded priced lines, "
     "until now conf_shadow); the framework's number still sets the bar and "
     "the order, so the same plays are chosen; slips only from confidence "
     "bands with a 60%+ graded record, every other play a single; operator "
     "2026-11-02 'Recalibrate confidence so it matches actual hit rates'"),
    ("2026.11.15-role-flux", "role_flux",
     "a player whose role is in flux tonight has his minutes scored as volatile "
     "in the framework confidence (the bar and the order): a bench player (under "
     "30% starts, 3+ games) with a usual starter (70%+) OUT tonight, or a fill-in "
     "starter (2 of his last 3, under 70% of the season) with a usual starter BACK; "
     "projections, P(side), the calibrated % and the edge are unchanged; the "
     "market knows the rotation and we did not (players who started off the bench "
     "played +6.3 minutes against the projection, starters sent to the bench -4.0); "
     "on the stored lines the top-10 list went 60.3 -> 66.7% (10.31) and "
     "56.1 -> 56.6% (11.03), the slip pool 56.5 -> 60.9% and 56.8 -> 58.0%; "
     "operator 2026-11-15 'figure out the information we lack compared to books'"),
]

MODEL_VERSION = CHANGES[-1][0]

# Rows that existed before any tag was stored. Everything posted before the
# fair-line change priced on the mean; the backfill in database.py uses the
# fair-line commit time as the boundary and this label for the older rows.
PRE_TAG = "pre-2026.10.12-mean"


def tags() -> list:
    return [t for t, _, _ in CHANGES]


def index(tag: str = None) -> int:
    """Position of a tag in CHANGES; the newest when tag is None or unknown."""
    if tag is None:
        return len(CHANGES) - 1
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


def ladder(since: str = "2026.10.12-fair-line") -> list:
    """The tags from `since` up to the current one, oldest first.

    The board prices each qualified row once per tag on this ladder and
    stores the numbers in the pick's drivers (projection_by_version), so a
    deploy that carries several changes still shows what EACH one did.
    """
    i0 = index(since)
    return [t for t, _, _ in CHANGES[i0:]]
