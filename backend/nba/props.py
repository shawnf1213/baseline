"""
NBA player props — the core board.

    Points · Rebounds · Assists · 3-Pointers Made · Fantasy Score
    PRA · Pts+Rebs · Pts+Asts · Rebs+Asts

EVERY PROJECTION IS MINUTES x RATE, with minutes from the player's own recent
workload and the rate from his per-minute production, then adjusted by the game
in front of him:

    stat = projected_minutes
         x per_minute_rate
         x pace_factor          (volume side — how many possessions)
         x opponent_factor      (rate side — how efficiently they allow it)
         x usage_vacuum         (rate side — who is OUT tonight)
         x rest_factor          (small, and flagged)

PACE SCALES VOLUME, DEFENCE SCALES THE RATE, AND THEY ARE SEPARATELY CLAMPED.
This is the single most important guard against over-inflation here, and it is
the same rule nfl/props.py applies for the same reason: the two terms describe
different things, and applying a defensive rating to volume as well as rate
counts the opponent twice. See nba/ratings.py for the full account.

COMBOS ARE SUMS OF THE COMPONENT PROJECTIONS, NEVER MODELLED SEPARATELY.
A PRA projection is points + rebounds + assists, each from the model above, so
the card can never print a PRA that disagrees with the three numbers beside it.
Their SPREAD is a different matter and is measured from the player's own
per-game sums — see usage.COMBO_PARTS. Measured on Tyrese Maxey's 2025-26 log,
assuming independence would have understated PRA sigma by 7%, which inflates the
edge-to-variance ratio and hands a compounded prop confidence it has not earned.

THE PUBLISHED PROJECTION IS THE FAIR LINE; THE MEAN IS projection_mean. Every
stat on this board is right-skewed (the fitted table in _ratios.py puts the
median at 0.86 to 0.98 of the mean depending on stat and minutes), so a line
between the median and the mean is one where those two disagree. fair_line is
the coin-flip point; the lean, the edge AND the number every surface prints
come from it, so projection-vs-line and the lean agree by construction
(operator, 2026-10-12: a projection above the line with an UNDER beside it is
a bug, however it arose). The mean survives as projection_mean — the combo
components sum to it, and the stored drivers carry it.

Rule 2: returns {} on failure, never raises.
"""

import logging

log = logging.getLogger("baseline.nba.props")

# Single stats map 1:1 onto a game-log column; combos sum several.
import os as _os

# The posted NBA confidence is the calibrated chance of hitting (FREEZE_LOG 82).
NBA_CONF_CALIBRATED = (_os.getenv("NBA_CONF_CALIBRATED", "1") or "1").strip().lower() in (
    "1", "true", "yes", "on")

SINGLE_PROPS = {
    "pts": "pts",
    "reb": "reb",
    "ast": "ast",
    "fg3m": "fg3m",
    "nba_fantasy_pts": "nba_fantasy_pts",
}
COMBO_PARTS = {
    "pra": ("pts", "reb", "ast"),
    "pr":  ("pts", "reb"),
    "pa":  ("pts", "ast"),
    "ra":  ("reb", "ast"),
}
SUPPORTED = tuple(SINGLE_PROPS) + tuple(COMBO_PARTS)

# Human labels, used by every embed and by the website.
PROP_LABEL = {
    "pts": "Points", "reb": "Rebounds", "ast": "Assists",
    "fg3m": "3-Pointers Made", "nba_fantasy_pts": "Fantasy Score",
    "pra": "Pts+Rebs+Asts", "pr": "Pts+Rebs", "pa": "Pts+Asts",
    "ra": "Rebs+Asts",
}

# ── REST ─────────────────────────────────────────────────────────────────────
# A second night of a back-to-back is a small negative and a VISIBLE FLAG,
# nothing more. The measured effect on counting stats is modest, and the honest
# version of that is a few per cent plus a label — not a dramatic adjustment
# implying we know more than we do. Home/away is a display flag only and is
# deliberately NOT fed into the number, matching the tennis HOME precedent of
# waiting until the ledger justifies it.
B2B_FACTOR = 0.97

# ── ROLE FLUX (2026.11.15-role-flux) ─────────────────────────────────────────
# Operator 2026-11-15: "figure out the information we lack compared to books".
# The market knows tonight's rotation; the game log only knows the past one.
# On the graded lines (analysis/nba_reads_1114/gap_info.md) a player who started
# while usually coming off the bench played +6.3 minutes against the projection
# (UNDER leans hit 42%), and a usual starter sent to the bench -4.0 (OVER leans
# 39%). What production knows BEFORE the game: who is out and who is back (the
# teammate term) and each player's starts this season (the rotation snapshot,
# rebuilt every morning). A player whose role those two say is about to change
# is scored as a volatile rotation in the framework confidence (the bar and the
# order); the projection, P(side), the calibrated % and the edge do not move.
ROLE_FLUX_ON = (_os.getenv("NBA_ROLE_FLUX", "1") or "1").strip().lower() in ("1", "true", "yes", "on")
FLUX_BENCH = 0.30         # under this share of starts: a bench player
FLUX_STARTER = 0.70       # at or over: a usual starter
FLUX_MIN_GAMES = 3


def role_flux(u: dict, ab: dict, snap: dict = None):
    """{kind, mates, start_share, basis} when his role is in flux tonight, else
    None. kind "promotion": a bench player with a usual starter OUT; "demotion":
    a fill-in starter (the snapshot's role "starter" — 2 of his last 3 — under
    FLUX_STARTER of the season) with a usual starter BACK. Never raises."""
    try:
        from . import rotation as _rot, client as _c
        s = snap if snap is not None else _rot.current()
        if not s or not u:
            return None

        def share(key=None, pid=None):
            e = _rot.entry(pid, key, snap=s)
            g = int((e or {}).get("games") or 0)
            if not e or g < FLUX_MIN_GAMES:
                return None, e
            return int(e.get("starts") or 0) / float(g), e

        me, me_e = share(_c._norm_name(u.get("player") or ""), u.get("player_id"))
        if me is None:
            return None
        fitted = (ab or {}).get("fitted") or {}
        out_names = {str(n) for n in ((ab or {}).get("absent") or [])}
        back_names = set()
        for m in fitted.get("mates") or []:
            if not isinstance(m, dict):
                continue
            if m.get("state") == "out":
                out_names.add(str(m.get("name") or ""))
            elif m.get("state") == "back":
                back_names.add(str(m.get("name") or ""))

        def usual_starters(names):
            hits = []
            for nm in sorted(n for n in names if n):
                sh, e = share(_c._norm_name(nm))
                if sh is not None and sh >= FLUX_STARTER:
                    hits.append((e or {}).get("player") or nm)
            return hits

        if me < FLUX_BENCH:
            outs = usual_starters(out_names)
            if outs:
                return {"kind": "promotion", "mates": outs, "start_share": round(me, 3),
                        "basis": (f"bench player ({100 * me:.0f}% starts) with {', '.join(outs[:3])} "
                                  f"out — he may start")}
        if me < FLUX_STARTER and (me_e or {}).get("role") == "starter":
            backs = usual_starters(back_names)
            if backs:
                return {"kind": "demotion", "mates": backs, "start_share": round(me, 3),
                        "basis": (f"fill-in starter ({100 * me:.0f}% starts) with {', '.join(backs[:3])} "
                                  f"back — he may go to the bench")}
        return None
    except Exception as exc:  # noqa: BLE001 — Rule 2: the flag is a read, never a failure
        log.warning("nba role_flux failed for %s: %s", (u or {}).get("player"), str(exc)[:120])
        return None


def _combo_sigma(u: dict, prop: str, scale: float) -> float:
    """Measured combo sigma, rescaled to the projected mean.

    `scale` is projected / historical mean, so the spread travels with the
    projection rather than staying pinned to the player's season. Preserving the
    coefficient of variation is also what the empirical ratio table assumes —
    it is built on actual/mean ratios, so the two stay consistent.
    """
    sig = (u.get("sigma") or {}).get(prop)
    if isinstance(sig, (int, float)) and sig > 0:
        return float(sig) * max(0.25, min(4.0, scale))
    return 0.0


def project(player: str, prop: str, line: float = None, game: dict = None,
            season: int = None, as_of=None, inj: dict = None,
            position: str = None, version: str = None) -> dict:
    """Project one NBA player prop.

    `game` is a schedule row from client.upcoming() — it supplies the opponent,
    the pace matchup and which side the player is on. Without it the projection
    still runs on the player's own baseline and SAYS SO, rather than silently
    dropping the matchup term.

    `version` prices as an EARLIER model version (see nba/versions.py): the
    board calls this a second time with version=previous() for every
    qualified row and stores the answer as projection_prev, so the record can
    show what each shipped change did (operator, 2026-10-16). None is the
    current build.

    Returns {} when usage is too thin, or {"skipped": True, "reason": ...} when
    the player is below the minutes the model was fitted on.
    """
    from . import usage as _usage, ratings as _rat, confidence as _conf
    from . import distributions as _dist, client as _c
    from . import versions as _v
    from . import NBA_PRESEASON as _pre_on
    try:
        if prop not in SUPPORTED:
            return {}
        # AN EXHIBITION IS PRICED AS ONE — on this autumn's minutes — only when
        # the schedule row says so AND the service has NBA_PRESEASON on. With
        # the flag off (the backend, so the website and the app) the standard
        # path runs and the row is held back by the board for having no
        # current-season usage, exactly as before. See nba/__init__.py.
        pre = bool((game or {}).get("preseason")) and bool(_pre_on)
        u = _usage.player_usage(player, season=season, as_of=as_of,
                                preseason=pre,
                                team=(game or {}).get("player_team"),
                                version=version)
        if not u:
            return {}
        if u.get("skipped"):
            # Too few exhibition appearances, or a team changer waiting for
            # his first game with the new team — handed up with its reason,
            # the same shape as the minutes-floor skip below.
            return {"skipped": True, "pre_thin": bool(u.get("pre_thin")),
                    "moved_wait": bool(u.get("moved_wait")),
                    "player": u.get("player") or player, "prop": prop,
                    "reason": u.get("reason") or "not enough preseason games"}

        opponent = (game or {}).get("opponent_team")
        team = (game or {}).get("player_team") or u.get("team")
        # Venue, as a real input now rather than a badge. None when there is no
        # schedule row — home_factor then returns 1.000 and says "venue unknown"
        # instead of assuming a neutral court that does not exist.
        is_home = ((game or {}).get("home_abbr") == u.get("team")
                   if game and game.get("home_abbr") else None)
        # The player's listed position, for defence-vs-position. The board row
        # carries one (PrizePicks publishes it); the roster table is the
        # fallback, and "" means the positional layer is skipped and the
        # team-level rank used instead.
        pos = position or (_rat.player_positions(season) or {}).get(
            _c._norm_name(u["player"]), "")
        # From 2026.10.31-matchup every book prices on the same position:
        # the roster reader's, else the shipped snapshot's, else the board's
        # (Underdog rows carry none, the roster reader fails on the bot, and
        # PrizePicks' listing can differ from the rosters).
        from . import matchup as _mu
        if _v.applies("matchup_fit", version):
            pos = _mu.position_for(u["player"], position, season)

        # ── THE GAME IN FRONT OF HIM ─────────────────────────────────────────
        pace = (_rat.pace_factor(opponent, season, version=version) if opponent
                else {"factor": 1.0, "basis": "no opponent supplied"})
        vac = _usage.usage_vacuum(team, player, season=season, inj=inj)
        # A chosen opponent with no game on the schedule (board.game_vs, the
        # /nbaprop opponent) has no date, so there is no rest state to read:
        # "today" would flag a back-to-back for a game that does not exist.
        # Board rows are always scheduled games and never take this branch.
        if (game or {}).get("scheduled") is False:
            rest = {"days_rest": None, "back_to_back": False, "games_in_7": None,
                    "game_date": None}
        else:
            rest = _usage.rest_state(team, (game or {}).get("tipoff"), season,
                                     preseason=pre, version=version)

        # ── MINUTES (operator, 2026-10-16, item 3) ───────────────────────────
        # The usage blend is the base; nba/minutes.py moves it for a role
        # shift, an injury-report restriction, the rest state and the
        # blowout risk in the spread. When the model applies, the
        # back-to-back lives in the minutes and the old per-stat 0.97 is not
        # applied as well (that would count it twice).
        from . import minutes as _minutes, market as _market
        from . import availability as _avail
        own = _avail.lookup(inj, player, team) if inj else {}
        mm = _minutes.project(u, game=game, inj_entry=own, rest=rest,
                              version=version)
        if mm.get("applied"):
            mins = float(mm.get("minutes") or 0.0)
            rest_f = 1.0
        else:
            mins = float(u.get("minutes") or 0)
            rest_f = B2B_FACTOR if rest.get("back_to_back") else 1.0

        # ── TEAMMATE ABSENCES (operator, 2026-10-16, item 4) ─────────────────
        # Who is out tonight (from the same fresh injury read, through the
        # availability rules) and what THIS player did in the games they
        # missed — minutes and per-minute rates, from nba/absences.py. When
        # the change applies the flat usage-vacuum boost is retired: with a
        # sample it is replaced, below the sample there is no adjustment and
        # the basis says so. Earlier versions keep the old term.
        from . import absences as _absences
        _slate = _c.et_date((game or {}).get("tipoff"))
        # From 2026.10.28-absence-fit the teammates the pairing cannot price
        # go through the league-wide fitted term (nba/teammates.py), which
        # reads his base games' weights from the usage and his role from the
        # minutes projected above.
        ab = _absences.adjust(team, player, inj,
                              _slate.isoformat() if _slate else None,
                              season=season, version=version, usage=u, position=pos,
                              base_minutes=mins, as_of=as_of,
                              restricted=bool(mm.get("restricted")))
        if _v.applies("teammate_history", version):
            def _vac_for(st):
                return (ab.get("rate_factors") or {}).get(st, 1.0)

            def _vac_shot_pts():
                # Two-point attempts and free throws: the factor that brings
                # his points total to the fitted points factor once the threes
                # take their own (nba/teammates.py). Earlier tags: the points one.
                sp = ab.get("shot_pts_factor")
                return float(sp) if (ab.get("applied") and isinstance(sp, (int, float))) else _vac_for("pts")
            if ab.get("applied"):
                mins *= float(ab.get("minutes_factor") or 1.0)
            vac_conf = {"factor": (max((ab.get("rate_factors") or {}).values())
                                   if ab.get("applied") else 1.0),
                        "basis": ab.get("basis")}
            vac_out = {"factor": (ab.get("minutes_factor") if ab.get("applied") else 1.0),
                       "basis": ab.get("basis"), "out": ab.get("absent") or []}
        else:
            def _vac_for(st):
                return vac.get("factor", 1.0)

            def _vac_shot_pts():
                return _vac_for("pts")
            vac_conf, vac_out = vac, vac

        # ── OPPONENT ABSENCES (operator, 2026-10-27) ─────────────────────────
        # The opponent's regulars at his position out tonight, beyond the
        # usual count in his games this season, scale his per-minute rates —
        # see nba/opponents.py. The game-script side of a missing star is in
        # the minutes, through the spread (2026.10.27-blowout-fit).
        from . import opponents as _opps
        oa = _opps.adjust(player, team, opponent, inj,
                          _slate.isoformat() if _slate else None, u, position=pos,
                          season=season, version=version, as_of=as_of)

        def _opp_for(st):
            return float((oa.get("factors") or {}).get(st, 1.0)) if oa.get("applied") else 1.0

        # ── POSITION DEFENCE (operator, 2026-10-31) ──────────────────────────
        # What this opponent allows HIS position beyond what it allows
        # everyone, on top of the team-level read — see nba/matchup.py. The
        # head-to-head reading rides along in shadow (weight 0).
        mup = _mu.adjust(u["player"], team, opponent, position=pos, usage=u,
                         season=season, version=version, as_of=as_of)

        def _mu_for(st):
            return float((mup.get("factors") or {}).get(st, 1.0)) if mup.get("applied") else 1.0

        def _mu_shot_pts():
            sp = mup.get("shot_pts_factor")
            return float(sp) if (mup.get("applied") and isinstance(sp, (int, float))) else 1.0

        # ── THE MINUTES FLOOR ────────────────────────────────────────────────
        # Below this the SHAPE of every distribution is different, not merely
        # noisier — a 7-minute player's rebound total is a coin flip between 0
        # and 2, and the fitted bands start at 12. A prop under the floor is not
        # a low-confidence play, it is an unanswerable question.
        if mins < _usage.MIN_MINUTES:
            # TWO DECIMALS, because one rounds 11.99 to "12.0" and the message
            # then reads "12.0 minutes is below the 12" — a reason that looks
            # like a bug to anyone reading the log.
            log.info("nba %s: %s projects %.2f minutes (< %.0f floor) — not priced",
                     prop, player, mins, _usage.MIN_MINUTES)
            return {"skipped": True, "player": u["player"], "prop": prop,
                    "reason": f"{mins:.2f} projected minutes is below the "
                              f"{_usage.MIN_MINUTES:.0f} the model was fitted on"}

        parts = COMBO_PARTS.get(prop)
        stats_for = parts if parts else (SINGLE_PROPS[prop],)

        # ── POINTS BY SHOT TYPE (2026.10.21-points-by-shot) ─────────────────
        # Points and threes made are built from two-point, three-point and
        # free-throw attempts x the player's own make rates, with the
        # opponent's shot-type defence — see nba/shots.py. The terms that
        # scaled points before (pace, venue, rest, teammates out, market)
        # scale the attempts. Without shot data the old path runs.
        shot, sopp = None, {}
        if _v.applies("points_by_shot", version) and ("pts" in stats_for or "fg3m" in stats_for):
            from . import shots as _shots
            sopp = (_rat.shot_factors(opponent, season, version=version) if opponent
                    else {"basis": "no opponent supplied"})
            _hf_pts = _usage.home_factor(u, "pts", is_home)
            _mk_pts = (_market.factor(game, team, "pts", season, version=version)
                       if game else {"factor": 1.0})
            _mk_3 = (_market.factor(game, team, "fg3m", season, version=version)
                     if game else {"factor": 1.0})
            shot = _shots.expected(u, mins, {
                "pace": pace.get("factor", 1.0), "home": _hf_pts.get("factor", 1.0),
                "rest": rest_f, "vac_pts": _vac_shot_pts() * _opp_for("pts") * _mu_shot_pts(),
                "vac_3": _vac_for("fg3m") * _opp_for("fg3m") * _mu_for("fg3m"),
                "mk_pts": _mk_pts.get("factor", 1.0), "mk_3": _mk_3.get("factor", 1.0)}, sopp)

        mu, components, drivers = 0.0, {}, {}
        for st in stats_for:
            base = (u.get("stats") or {}).get(st)
            if not isinstance(base, (int, float)):
                return {}
            # EACH COMPONENT GETS ITS OWN DEFENSIVE AND VENUE MULTIPLIER, and
            # for a combo that is the whole point: a team can be top-5 against
            # guards' scoring and bottom-5 against their assists, so one blended
            # defence number on a PRA would be wrong in both directions at once.
            # From 2026.10.31-matchup the team-level read only: the positional
            # rank no longer REPLACES it (last season's table all October, on
            # PrizePicks rows only) — the position term multiplies it below.
            opp = (_rat.opponent_factor(opponent, st, season,
                                        position=(None if _v.applies("matchup_fit", version) else pos),
                                        version=version)
                   if opponent else
                   {"factor": 1.0, "basis": "no opponent supplied",
                    "rank": None, "by_position": False})
            hf = _usage.home_factor(u, st, is_home)
            # The market term (item 5): the team's implied total against its
            # own scoring average, on scoring stats; nothing on rebounds.
            mk = (_market.factor(game, team, st, season, version=version)
                  if game else {"factor": 1.0, "basis": "no game supplied"})
            # minutes x per-minute rate, then the bounded adjustments. The
            # per-minute rate already embeds the player's own blended form, so
            # this scales HIS baseline to tonight's workload rather than handing
            # him a league-average role.
            rate = (u.get("per_min") or {}).get(st, 0.0)
            v = (mins * rate
                 * pace.get("factor", 1.0)
                 * opp.get("factor", 1.0)
                 * hf.get("factor", 1.0)
                 * _vac_for(st)
                 * _opp_for(st)
                 * _mu_for(st)
                 * rest_f
                 * mk.get("factor", 1.0))
            components[st] = round(v, 2)
            drivers[st] = {
                "baseline": round(float(base), 2),
                "per_minute": round(float(rate), 5),
                "absence_factor": round(float(_vac_for(st)), 4),
                "opponent_absence_factor": round(float(_opp_for(st)), 4),
                "position_factor": round(float(_mu_for(st)), 4),
                "opponent_factor": opp.get("factor", 1.0),
                "opponent_basis": opp.get("basis"),
                "opponent_rank": opp.get("rank"),
                "opponent_by_position": opp.get("by_position"),
                "home_factor": hf.get("factor", 1.0),
                "home_basis": hf.get("basis"),
                "home_used": hf.get("used"),
                "home_avg": hf.get("home"), "away_avg": hf.get("away"),
                "home_games": hf.get("home_games"),
                "away_games": hf.get("away_games"),
                "market_factor": mk.get("factor", 1.0),
                "market_basis": mk.get("basis"),
            }
            if shot is not None and st in ("pts", "fg3m"):
                # The shot model's number replaces minutes x one rate. Its
                # defence is the shot-type table, so the points rank above is
                # kept for the record but marked as not applied.
                v = shot["mean"] if st == "pts" else shot["made3"]
                components[st] = round(v, 2)
                drivers[st]["model"] = "points by shot type"
                drivers[st]["opponent_applied"] = False
                drivers[st]["shots"] = _shots.drivers(shot, sopp)
            mu += v

        # Historical mean on the SAME basis, to rescale the measured spread.
        hist = sum(float((u.get("stats") or {}).get(s) or 0) for s in stats_for)
        scale = (mu / hist) if hist > 0 else 1.0
        if parts:
            sd = _combo_sigma(u, prop, scale)
        else:
            s0 = (u.get("sigma") or {}).get(stats_for[0]) or 0.0
            sd = float(s0) * max(0.25, min(4.0, scale))

        # The NBA.com player id, as a plain int — numpy's int64 does not JSON
        # and the record stores it on every pick (operator, 2026-10-16).
        try:
            _pid = int(u.get("player_id")) if u.get("player_id") is not None else None
        except (TypeError, ValueError):
            _pid = None
        out = {
            "sport": "nba", "prop": prop, "label": PROP_LABEL.get(prop, prop),
            "player": u["player"], "player_id": _pid,
            "team": u.get("team"),
            "model_version": version or _v.MODEL_VERSION,
            "projection": round(mu, 2),
            "sd": round(sd, 2),
            "components": components if parts else None,
            "minutes": round(mins, 1),
            # The minutes derivation: the usage blend, what moved it and why.
            "minutes_base": mm.get("base"),
            "minutes_basis": mm.get("basis"),
            "minutes_components": mm.get("components") or {},
            "minutes_restricted": bool(mm.get("restricted")),
            # This season's role behind the early-season prior
            # (2026.10.27-role-prior); None when none was read.
            "minutes_role": u.get("minutes_role"),
            "minutes_cv": u.get("minutes_cv"),
            "rotation": u.get("rotation"),
            # The market term, headline figures for the card.
            "market_factor": (drivers.get(stats_for[0]) or {}).get("market_factor"),
            "market_basis": (drivers.get(stats_for[0]) or {}).get("market_basis"),
            "spread_home": (game or {}).get("spread_home"),
            "total": (game or {}).get("total"),
            "games_in_window": u.get("games"),
            "window": u.get("window"),
            "drivers": drivers,
            "pace_factor": pace.get("factor", 1.0),
            "pace_basis": pace.get("basis"),
            # Structured, for the card's sentence ("BKN play the 3rd-fastest").
            "pace_rank": pace.get("rank"),
            "pace_poss": pace.get("pace"),
            "usage_vacuum": vac_out.get("factor", 1.0),
            "usage_vacuum_basis": vac_out.get("basis"),
            "usage_out": vac_out.get("out") or [],
            # The teammate-absence term in full (item 4): who is out, the
            # sample behind each pairing, the minutes and per-stat factors.
            "absences": {"applied": ab.get("applied"), "absent": ab.get("absent"),
                         "minutes_factor": ab.get("minutes_factor"),
                         "rate_factors": ab.get("rate_factors"),
                         "shot_pts_factor": ab.get("shot_pts_factor"),
                         "samples": ab.get("samples"), "basis": ab.get("basis"),
                         # The league-wide fitted term (2026.10.28-absence-fit):
                         # each regular's change against his base games.
                         "fitted": ab.get("fitted")},
            # The opponent's absences at his position (2026.10.27-opponent-
            # absences): who is out, against his games' usual, the factors.
            "opponent_absences": {"applied": oa.get("applied"), "out": oa.get("out") or [],
                                  "n_tonight": oa.get("n_tonight"), "base_count": oa.get("base_count"),
                                  "delta": oa.get("delta"), "position": oa.get("position"),
                                  "factors": oa.get("factors"), "basis": oa.get("basis")},
            # Position defence beyond the team-level read, and the shadow
            # head-to-head (2026.10.31-matchup). NOT "matchup": board rows
            # carry that key as the game string the posts and site print.
            "position_defence": {"applied": mup.get("applied"), "position": mup.get("position"),
                        "factors": mup.get("factors"), "shot_pts_factor": mup.get("shot_pts_factor"),
                        "deviation": mup.get("deviation"), "team_allowed": mup.get("team_allowed"),
                        "h2h": mup.get("h2h"), "basis": mup.get("basis")},
            "opponent": opponent,
            "rest": rest,
            "back_to_back": bool(rest.get("back_to_back")),
            "home": is_home,
            "position": pos or None,
            # The headline defensive and venue numbers for the prop as a whole,
            # lifted from the component that names it (the first part of a
            # combo, or the single stat). Combos still apply each component's
            # OWN multiplier above; this is for display, which needs one number
            # it can caption honestly.
            "def_rank": (drivers.get(stats_for[0]) or {}).get("opponent_rank"),
            "def_basis": (drivers.get(stats_for[0]) or {}).get("opponent_basis"),
            "def_by_position": (drivers.get(stats_for[0]) or {}).get(
                "opponent_by_position"),
            "def_factor": (drivers.get(stats_for[0]) or {}).get(
                "opponent_factor"),
            "home_factor": (drivers.get(stats_for[0]) or {}).get("home_factor"),
            "home_basis": (drivers.get(stats_for[0]) or {}).get("home_basis"),
            "home_used": (drivers.get(stats_for[0]) or {}).get("home_used"),
            "split": ((u.get("splits") or {}).get(
                prop if parts else SINGLE_PROPS[prop]) or None),
            "traded": u.get("traded"),
            "stale": u.get("stale"),
            "days_since_last": u.get("days_since_last"),
            # Stated, never implied: a projection built without a schedule row
            # has no matchup behind it and is a weaker claim.
            "matchup_applied": bool(opponent),
            "prior_season_only": u.get("window") == "prior season only",
            # The early-season blend (2026.10.16-early-season): how much of
            # this number is this season and how much last season.
            "early_season": bool(u.get("early_season")),
            "games_current": u.get("games_current"),
            "prior_games": u.get("prior_games"),
            "moved": bool(u.get("moved")),
            "minutes_current": u.get("minutes_current"),
            "minutes_prior": u.get("minutes_prior"),
            "rate_parts": u.get("rate_parts"),
            # An exhibition priced on this autumn's minutes. Carried through
            # to the board (no ⭐, never published to the website), the record
            # (preseason=1, hidden from the app) and the card's caveats.
            "preseason": bool(u.get("preseason")),
            "pre_games": u.get("pre_games"),
            "pre_dnp": u.get("pre_dnp"),
            "pre_minutes": u.get("pre_minutes"),
            "rates_window": u.get("rates_window"),
        }

        # The shot-type defence the points number actually used, for the cards
        # that quote a defensive rank (the ⭐ embed's Key Stats line). Rank 1
        # allows the least.
        _shd = ((drivers.get("pts") or drivers.get("fg3m") or {}).get("shots")
                if shot is not None else None)
        if _shd:
            out["shot_def"] = " · ".join(
                f"{lbl} #{_shd[k]}" for lbl, k in (("3PA", "opp_fg3a_rank"), ("2PA", "opp_fg2a_rank"),
                                                   ("FTA", "opp_fta_rank"), ("2P%", "opp_p2_rank"))
                if _shd.get(k))

        if isinstance(line, (int, float)):
            stat_key = prop if parts else SINGLE_PROPS[prop]
            e = None
            if shot is not None and not parts and stat_key in ("pts", "fg3m"):
                # THE PLAYER'S OWN DISTRIBUTION, exact, for points and threes.
                _sd = _shots.distribution(shot)
                if _sd is not None:
                    _pmf = _sd["pmf"] if stat_key == "pts" else _sd["pmf3"]
                    _med = _sd["median"] if stat_key == "pts" else _sd["median3"]
                    e = _shots.p_side(_pmf, float(line))
                    e["median_ratio"] = (_med / mu) if mu > 0 else None
                    e["basis"] = ("points by shot type: exact distribution "
                                  f"(minutes band {_sd['minutes_band']}, sd {_sd['sd']:.2f})"
                                  if stat_key == "pts" else
                                  "threes from attempts x make rate: exact distribution")
                    out["shot_distribution"] = {"mean": round(_sd["mean"] if stat_key == "pts" else _sd["mean3"], 3),
                                                "median": round(_med, 3),
                                                "sd": round(_sd["sd"], 3) if stat_key == "pts" else None}
            if e is None:
                e = _dist.p_over(stat_key if not parts else "pts",
                                 mu, float(line), mins, sd=sd)
            if parts:
                # A combo has no fitted table of its own — its shape is the
                # convolution of three skewed distributions and is noticeably
                # more symmetric than any one of them. Using the points table
                # directly would overstate the skew, so the median ratio is
                # blended toward 1.0 in proportion to how many parts are summed.
                # Stated here rather than hidden: this is an approximation, and
                # it is the one place on this board where the shape is reasoned
                # rather than measured.
                mr = e.get("median_ratio") if e else None
                if isinstance(mr, (int, float)):
                    k = len(parts)
                    mr = 1.0 - (1.0 - float(mr)) / k
                    e = dict(e or {})
                    e["median_ratio"] = mr
                    e["basis"] = (f"points shape, skew damped /{k} for a "
                                  f"{k}-part combo")
            if e:
                _mr = e.get("median_ratio")
                fair = (round(mu * float(_mr), 2)
                        if isinstance(_mr, (int, float)) and _mr > 0 else None)
                # Recompute P(over) against the FAIR line so the probability and
                # the lean describe the same reference the edge does.
                out.update({
                    "line": float(line),
                    "p_over": round(e["p_over"], 4),
                    "p_under": round(e["p_under"], 4),
                    "p_push": round(e.get("p_push", 0.0), 4),
                    "lean": e["lean"],
                    "median_ratio": _mr,
                    "fair_line": fair,
                    "dist_basis": e.get("basis"),
                })
                ref = fair if isinstance(fair, (int, float)) else mu
                out["edge"] = round(ref - float(line), 2)
                out["edge_sd"] = (round(abs(out["edge"]) / sd, 3) if sd else None)
                out["edge_basis"] = ("fair line" if fair is not None
                                     else "mean (no empirical table)")
                # THE PUBLISHED PROJECTION IS THE FAIR LINE (operator,
                # 2026-10-12) — the number every surface prints is the one the
                # lean is derived from, so "proj 18.7 · UNDER 17.5" cannot
                # happen. The mean survives as projection_mean: the combo
                # components still sum to it, and the card says so.
                if isinstance(fair, (int, float)):
                    out["projection_mean"] = out["projection"]
                    out["projection"] = fair

            # ── CONFIDENCE ───────────────────────────────────────────────────
            # THE EDGE IS GRADED FROM THE NUMBER THE LEAN COMES FROM
            # (2026.10.22-fair-edge). The lean, the published projection and
            # edge_sd all use the fair line (the median); grading the mean
            # instead stretched every OVER's edge and shrank every UNDER's,
            # because these stats skew up (mean above median).
            _ref_c = (out.get("fair_line")
                      if _v.applies("confidence_fair_edge", version)
                      and isinstance(out.get("fair_line"), (int, float)) else mu)
            # "Usage up" is evidence FOR an OVER. From 2026.10.28-absence-fit the
            # teammate term moves most October projections, and an UNDER on a
            # player whose star teammate sits must not gain confidence from it.
            _vac_c = vac_conf
            if (_v.applies("absence_fit", version) and isinstance(_ref_c, (int, float))
                    and float(_ref_c) <= float(line)):
                _vac_c = None
            # Role flux tonight scores his minutes as volatile (2026.11.15-role-flux).
            _flux = (role_flux(u, ab) if (ROLE_FLUX_ON and as_of is None
                                          and _v.applies("role_flux", version)) else None)
            out["role_flux"] = _flux
            c = _conf.calculate_confidence(
                usage=(dict(u, role_flux=_flux) if _flux else u),
                stat=(prop if parts else SINGLE_PROPS[prop]),
                prop=prop, projection=_ref_c, line=float(line), sigma=sd,
                opponent_known=bool(opponent), vacuum=_vac_c, rest=rest,
                early_cap=not _v.applies("uncapped_confidence", version),
                recency_current=_v.applies("recency_current_season", version))
            # ── THE FITTED CONFIDENCE (operator, 2026-10-16, item 8) ─────────
            # Applied only while the gate is open (150 graded regular-season
            # picks of the rebuilt engine) and the version carries it; until
            # then the additive number posts and the fit is a proposal in
            # the Monday log. The raw number always rides along.
            conf_final = c["confidence"]
            cal = {"applied": False}
            if _v.applies("confidence_fit", version):
                from . import calibration as _cal
                cal = _cal.calibrated(c.get("evr_scaled"), c.get("raw_total"), prop,
                                      u.get("minutes_cv"))
                if cal.get("applied") and isinstance(cal.get("confidence"), int):
                    conf_final = cal["confidence"]
            # ── THE CALIBRATED CHANCE THE PLAY HITS, IN SHADOW (2026.10.22) ──
            # The model's own P(side) pulled toward 50 by the slope fitted on
            # graded priced lines (nba/calibration.py) — stored on every row
            # and pick, NEVER posted: the posted number is the framework's own
            # (operator: "the point isnt to tank the confidence numbers"),
            # exactly as tennis carries conf_shadow beside its confidence.
            shadow = None
            if _v.applies("uncapped_confidence", version):
                from . import calibration as _cal
                _sl = _cal.slope(version)
                _ps = out.get("p_over") if out.get("lean") == "OVER" else out.get("p_under")
                _pc = _cal.calibrated_p(_ps, out.get("p_push"), _sl["k"])
                if _pc is not None:
                    shadow = {"p_side": _ps, "p_hit": round(_pc, 4),
                              "shadow_conf": int(round(100 * _pc)),
                              "k": round(_sl["k"], 4), "basis": _sl["basis"]}
            # ── THE POSTED CONFIDENCE IS THE CALIBRATED CHANCE (operator
            # 2026-11-02, 2026.11.03-calibrated, FREEZE_LOG 82): "Recalibrate
            # confidence so it matches actual hit rates (it claims 57-64%, hits
            # 48-53%)". The number shown and recorded is the slope-calibrated
            # P(hit) above; the framework's own number stays as
            # confidence_framework, which the board's bar and ranking read, so
            # the plays chosen are exactly the ones chosen before (the
            # calibration is monotone in P(side)). NBA_CONF_CALIBRATED=0
            # posts the framework number again.
            conf_shown = conf_final
            if (_v.applies("calibrated_confidence", version) and NBA_CONF_CALIBRATED
                    and shadow and isinstance(shadow.get("shadow_conf"), int)):
                conf_shown = shadow["shadow_conf"]
            out.update({
                "confidence": conf_shown,
                "confidence_framework": conf_final,
                "conf_shadow": shadow,
                "confidence_raw": c["confidence"],
                "confidence_raw_total": c.get("raw_total"),
                "calibration": cal,
                "confidence_breakdown": c["breakdown"],
                "data_ceiling": c["data_ceiling"],
                "cap_reason": c["cap_reason"],
                "cap_tag": c["cap_tag"],
                "evr": c["evr"], "evr_scaled": c["evr_scaled"],
                "coin_flip": c["coin_flip"],
            })
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba projection failed (%s %s): %s", player, prop, exc)
        return {}
