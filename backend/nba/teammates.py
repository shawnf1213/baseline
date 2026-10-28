"""
NBA teammates — the regulars his own team is missing tonight (or has back),
fitted league-wide.

OPERATOR, 2026-10-28: "instead of a guard can you create the projection
calibration for such situations in the future" — after both ⭐ plays of the
10/28 board were Minnesota UNDERs with Anthony Edwards out and the teammate
term at ×1.000. nba/absences.py reads a missing teammate from this season's
games without him (5 of them, and 10 with him), so all October it reads
nothing; last season's games without him were retired on 10/27 because, one
pairing at a time, they made the projections worse.

WHAT IS FITTED. Not one player's history with one teammate (a handful of
games, often another roster) but the league-wide shape of the redistribution,
from every player-game of 2024-25 and 2025-26 (43,056): when a regular is
missing, the rest of the team's minutes and per-minute output rise with the
size of his role — his minutes, and his share of the team's points /
rebounds / assists / threes — more for a player in his position group
(G / F / C), and minutes more for the bench than for starters.

RELATIVE TO HIS OWN BASE GAMES, BOTH WAYS. His base already carries the
absences of the games it was built from, so what moves tonight is the change:

    delta = (out tonight ? 1 : 0) - his base games' share without that regular

the base games weighted as the base weights them: this season's blended (0.65
decayed newest ten + 0.35 mean), last season's at the early-season prior's own
weight (minutes 1 game, rates 6 / 8 / 4 / 8 games, fading over games 20-30; a
regular who was not his teammate last season was "absent" from all of it). A
regular out tonight who played in his base pushes up; a regular BACK tonight
after missing his recent games, or one who JOINED since last season, pulls
down; a regular of his team last season who is GONE lifts him, through the
last-season share of his base. Counting only the first direction biased every
projection up (fitted that way the intercept was -4.5%); counting arrivals but
not departures pulled every team with a new roster down (median -3% on the
10/28 board).

    rate factor = 1 + b_same x X_same + b_other x X_other + b_gone x X_gone
                  X = sum of delta x that regular's share of the team's stat;
                  clamp ±15%
    minutes    += M_same x a_same(role) + M_other x a_other(role)
                  + M_gone x a_gone(role), clamp ±15%
                  M = sum of delta x that regular's minutes; role from his
                  minutes, starter (28+) to bench (20-) as in the blowout term

Departures count from his third game: before it this team's new regulars
cannot qualify (3 games), and departures alone lifted the opening week.

THE FIT'S BASE carries what production applies around this term — the fitted
blowout term on the real pre-game spread and the market term on the real
implied team total — so the coefficients are NET of both: Minnesota's lower
total and the spread's minutes for a missing star are not counted twice.

COEFFICIENTS are the SMALLER of the two seasons' fits (opponents.py's rule).
The full projection's points error, base -> with the term: all player-games
4.93 -> 4.83 (2024-25) and 4.85 -> 4.77 (2025-26), the overall bias kept at the
base's level (-0.23 -> -0.15, -0.20 -> -0.14); a 24+ minute player 5.48 ->
5.40 and 5.42 -> 5.35; with a star out 5.29 -> 5.12 and 5.06 -> 4.93, the
under-projection -1.72 -> -0.69 and -1.55 -> -0.52 a game; minutes 4.83 ->
4.64 and 4.77 -> 4.60. 2026-27 to date (904 player-games, his first 0-4):
4.85 -> 4.82. Fitted on one season and scored on the other, the same gains.

THE SHOT MODEL. Points are built from attempts (nba/shots.py): threes take the
fitted threes factor, and two-point attempts and free throws take the factor
that brings his total back to the fitted points factor (shot_pts_factor).

WITH THE PAIRING. When this season's own games without a missing teammate meet
absences.py's sample, that pairing prices him and this term leaves him out.

A REGULAR is 20+ minutes over 3+ of the team's games this season; or, while he
has under 3 games for it, 20+ minutes over 20+ games for it last season (his
last team then), not since seen for another team, and either in its box scores
this season or on its injury report tonight — so a regular traded away in the
summer is nobody's regular here.

Rule 2 throughout: never raises; failure is "no adjustment", stated.
"""

import logging
import time

log = logging.getLogger("baseline.nba.teammates")

STATS = ("pts", "reb", "ast", "fg3m")
# (same position group, other position group, a regular GONE since last
# season): the smaller of the 2024-25 and 2025-26 fits, per unit of X
# (scratchpad minutes/team_fit3.py, absence_fit_coefs.json).
RATE_BETA = {"pts": (0.3031, 0.3017, 0.2692), "reb": (0.0032, 0.0748, 0.0),
             "ast": (0.2811, 0.2210, 0.2939), "fg3m": (0.1274, 0.1095, 0.1730)}
# Minutes gained per minute of the missing regular: (starter, bench).
MIN_BETA = {"same": (0.0369, 0.0869), "other": (0.0124, 0.0464), "gone": (0.0454, 0.0583)}
# Regulars gone since last season count once he has this many games this
# season: before that this team's new regulars cannot qualify (3 games), and
# counting only the departures lifted every opening-week projection.
GONE_FROM_GAMES = 3
RATE_CLAMP = 0.15
MINUTES_CLAMP = 0.15
REGULAR_MIN, REGULAR_GAMES = 20.0, 3
PRIOR_REGULAR_MIN, PRIOR_REGULAR_GAMES = 20.0, 20
# A regular is named in the basis when his change moves points 0.5%+.
NOTE_FROM = 0.005
# Fantasy points take the points, rebounds and assists factors at their
# weights; steals, blocks and turnovers keep theirs.
FS_WEIGHTS = {"pts": 1.0, "reb": 1.2, "ast": 1.5}

TABLE_TTL = 1800
CACHE_TTL = 600
_tables, _tables_at = {}, {}
_cache, _cache_at = {}, {}


def _frame(df):
    """The game-log columns this term reads, played rows only; None if unusable."""
    from . import client as _c
    if df is None or not len(df) or "game_id" not in df.columns:
        return None
    d = df[df["min"].fillna(0) > 0][["game_id", "game_date", "team_abbreviation", "player_name",
                                      "min", *STATS]].copy()
    d["team"] = d["team_abbreviation"].astype(str).map(_c.normalize_team)
    d["key"] = d["player_name"].astype(str).map(_c._norm_name)
    d["game_id"] = d["game_id"].astype(str)
    for c in ("min", *STATS):
        d[c] = d[c].astype(float).fillna(0.0)
    return d.sort_values(["game_date", "game_id"])


def _roles(d):
    """{team: {key: (games, mean minutes, {stat: share of the team's per-game
    total, "min": minutes share})}} over one frame."""
    out = {}
    for team, g in d.groupby("team"):
        n_team = g["game_id"].nunique()
        tot = g.groupby("game_id")[["min", *STATS]].sum().mean()
        per = g.groupby("key").agg(n=("min", "size"), **{c: (c, "mean") for c in ("min", *STATS)})
        out[team] = {k: (int(r["n"]), float(r["min"]),
                         {c: (float(r[c]) / float(tot[c])) if n_team and float(tot[c]) > 0 else 0.0
                          for c in ("min", *STATS)})
                     for k, r in per.iterrows()}
    return out


def _table(season: int) -> dict:
    """This season's and last season's game logs, reduced to what the term
    reads. Cached for TABLE_TTL. {} parts when a frame is missing."""
    from . import client as _c
    hit = _tables.get(season)
    if hit is not None and time.time() - _tables_at.get(season, 0) < TABLE_TTL:
        return hit
    res = {"present": {}, "games": {}, "roles": {}, "teams": {},
           "prev_present": {}, "prev_games": {}, "prev_regs": {}, "prev_team_regs": {}}
    cur = _frame(_c.load("player_game_logs", season))
    if cur is not None:
        res["present"] = {k: frozenset(v) for k, v in cur.groupby(["game_id", "team"])["key"]}
        res["games"] = {k: list(zip(g["game_id"], g["team"]))[::-1] for k, g in cur.groupby("key")}
        res["roles"] = _roles(cur)
        res["teams"] = {k: set(g["team"]) for k, g in cur.groupby("key")}
    prev = _frame(_c.load("player_game_logs", season - 1))
    if prev is not None:
        res["prev_present"] = {k: frozenset(v) for k, v in prev.groupby(["game_id", "team"])["key"]}
        res["prev_games"] = {k: list(zip(g["game_id"], g["team"])) for k, g in prev.groupby("key")}
        last_team = prev.groupby("key")["team"].last().to_dict()
        for team, regs in _roles(prev).items():
            # Every regular of the team last season (the departures), and the
            # ones whose last team it was (still its regulars, unless seen elsewhere).
            res["prev_team_regs"][team] = {k: v for k, v in regs.items()
                                           if v[0] >= PRIOR_REGULAR_GAMES and v[1] >= PRIOR_REGULAR_MIN}
            res["prev_regs"][team] = {k: v for k, v in res["prev_team_regs"][team].items()
                                      if last_team.get(k) == team}
    _tables[season], _tables_at[season] = res, time.time()
    return res


def _neutral(basis: str) -> dict:
    return {"applied": False, "minutes_factor": 1.0, "minutes_delta": 0.0,
            "rate_factors": {s: 1.0 for s in (*STATS, "nba_fantasy_pts")},
            "shot_pts_factor": 1.0, "mates": [], "basis": basis}


def adjust(player: str, team: str, inj: dict, slate_date: str, usage: dict,
           position: str = None, base_minutes: float = None, season: int = None,
           version: str = None, as_of=None, skip=(), restricted: bool = False) -> dict:
    """The fitted teammate term for one player tonight.

    {applied, minutes_factor, minutes_delta, rate_factors{stat}, shot_pts_factor,
    mates[], basis}. `skip`: teammates the pairing in absences.py prices.
    applied is False (every factor 1.0) when no regular's change moves him,
    the version predates the term, or anything is missing."""
    from . import availability as _av, client as _c, minutes as _m, ratings as _rat
    from . import opponents as _opp, versions as _v
    try:
        if not _v.applies("absence_fit", version):
            return _neutral("fitted teammate term not in this model version")
        if as_of is not None:
            return _neutral("dated re-run — not read")
        season = season or _c.current_season()
        me = _c._norm_name(player or "")
        tm = _c.normalize_team(team or "")
        if not me or not tm:
            return _neutral("player or team unknown — no adjustment")
        positions = _rat.player_positions(season) or {}
        pos = positions.get(me) or _rat.position_group(position or "")

        # Tonight's injury report for his team: who is on it, who is out.
        listed, out_names = set(), {}
        for key, e in (inj or {}).items():
            if _c.normalize_team(e.get("team") or "") != tm:
                continue
            k = _c._norm_name(e.get("name") or key)
            listed.add(k)
            if k != me and _av.classify(e, slate_date).get("status") in _av.UNAVAILABLE:
                out_names[k] = e.get("name") or key

        t = _table(season)
        n_rows = len(t["games"].get(me) or [])
        ck = (tm, me, tuple(sorted(out_names)), tuple(sorted(skip or ())), n_rows,
              round(float(base_minutes or 0), 1), bool(restricted), season,
              _v.applies("absence_fit", version))
        hit = _cache.get(ck)
        if hit is not None and time.time() - _cache_at.get(ck, 0) < CACHE_TTL:
            return dict(hit)

        roles = t["roles"].get(tm) or {}
        regs = {}
        for k, (g, m, share) in roles.items():
            if k != me and g >= REGULAR_GAMES and m >= REGULAR_MIN:
                regs[k] = (m, share, "this season")
        for k, (g, m, share) in (t["prev_regs"].get(tm) or {}).items():
            if k == me or k in regs:
                continue
            g_now = (roles.get(k) or (0,))[0]
            if g_now >= REGULAR_GAMES or (t["teams"].get(k) or set()) - {tm}:
                continue
            if g_now == 0 and k not in listed:
                continue
            regs[k] = (m, share, "last season")
        current = set(regs)
        for k in skip or ():
            regs.pop(k, None)

        # His base games and the weights the base gives them.
        games = t["games"].get(me) or []
        prev_games = t["prev_games"].get(me) or []
        n = len(games)
        u = usage or {}
        rp = u.get("rate_parts") or {}
        early = bool(u.get("early_season")) and bool(prev_games)
        k_s = {s: (float((rp.get(s) or {}).get("prior_weight") or 0.0) if early else 0.0) for s in STATS}
        k_min = float(u.get("minutes_prior_weight") or 0.0) if early else 0.0

        def f_prior(k):
            """His games last season the regular was not in (1.0 when there
            are none: that base was produced without him)."""
            return (sum(1 for g in prev_games if k not in t["prev_present"].get(g, ())) / len(prev_games)
                    if prev_games else 1.0)

        X = {(s, w): 0.0 for s in STATS for w in ("same", "other", "gone")}
        M = {"same": 0.0, "other": 0.0, "gone": 0.0}
        mates, notes = [], []
        for k, (m, share, src) in regs.items():
            ind = 1.0 if k in out_names else 0.0
            fc = _opp._blend([0.0 if k in t["present"].get(g, ()) else 1.0 for g in games]) if n else 0.0
            fp = f_prior(k)
            w = "same" if (pos and positions.get(k) == pos) else "other"
            d = {}
            for s in STATS:
                ks = k_s[s]
                fb = (n * fc + ks * fp) / (n + ks) if (n + ks) > 0 else ind
                d[s] = ind - fb
                X[(s, w)] += d[s] * float(share.get(s) or 0.0)
            fbm = (n * fc + k_min * fp) / (n + k_min) if (n + k_min) > 0 else ind
            M[w] += (ind - fbm) * m
            push = RATE_BETA["pts"][0 if w == "same" else 1] * d["pts"] * float(share.get("pts") or 0.0)
            if abs(push) >= NOTE_FROM:
                name = out_names.get(k) or k.title()
                # "joined": present tonight, and his base's gap is last season's
                # games without him (a newer teammate), not this season's.
                state = "out" if ind else ("back" if (fc >= 0.3 or fp < 0.5) else "joined")
                mates.append({"name": name, "state": state, "source": src, "minutes": round(m, 1),
                              "pts_share": round(float(share.get("pts") or 0.0), 3),
                              "change": round(d["pts"], 3), "same_position": w == "same"})
                notes.append(f"{name} {state} ({m:.0f} min, {100 * float(share.get('pts') or 0):.0f}% of "
                             f"{tm} points, {'new to' if ind else 'missing from'} "
                             f"{100 * abs(d['pts']):.0f}% of his base)")

        # GONE SINCE LAST SEASON: the regulars of his team(s) last season who
        # are no regular here now and have not played for this team this
        # season. His base still carries them through last season's games, at
        # the prior's weight, so their absence lifts him as an arrival lowers
        # him (the "joined" above).
        gone = []
        if early and n >= GONE_FROM_GAMES:
            for ptm in {g[1] for g in prev_games}:
                for k, (_g, m, share) in (t["prev_team_regs"].get(ptm) or {}).items():
                    if k == me or k in current or tm in (t["teams"].get(k) or set()):
                        continue
                    fp = f_prior(k)
                    if fp >= 0.999:
                        continue
                    for s in STATS:
                        ks = k_s[s]
                        X[(s, "gone")] += (1.0 - (n + ks * fp) / (n + ks)) * float(share.get(s) or 0.0)
                    if (n + k_min) > 0:
                        M["gone"] += (1.0 - (n + k_min * fp) / (n + k_min)) * m
                    gone.append(k.title())
            if gone and abs(RATE_BETA["pts"][2] * X[("pts", "gone")]) >= NOTE_FROM:
                notes.append(f"{len(gone)} regular{'s' if len(gone) != 1 else ''} of his last season gone "
                             f"({', '.join(gone[:3])}{', …' if len(gone) > 3 else ''})")
                mates.append({"name": ", ".join(gone[:6]), "state": "gone", "source": "last season",
                              "change": round(X[("pts", "gone")], 3)})
        if not regs and not gone:
            return _neutral(f"no {tm} regulars read — no adjustment")

        f = {}
        for s in STATS:
            bs, bo, bg = RATE_BETA[s]
            v = 1.0 + bs * X[(s, "same")] + bo * X[(s, "other")] + bg * X[(s, "gone")]
            f[s] = max(1.0 - RATE_CLAMP, min(1.0 + RATE_CLAMP, v))
        pm = u.get("per_min") or {}
        pm_fs = float(pm.get("nba_fantasy_pts") or 0.0)
        core = sum(FS_WEIGHTS[s] * float(pm.get(s) or 0.0) for s in FS_WEIGHTS)
        if pm_fs > 0 and core > 0:
            rest = max(0.0, pm_fs - core)
            f["nba_fantasy_pts"] = (sum(FS_WEIGHTS[s] * float(pm.get(s) or 0.0) * f[s]
                                        for s in FS_WEIGHTS) + rest) / (core + rest)
        else:
            f["nba_fantasy_pts"] = (sum(FS_WEIGHTS[s] * float(pm.get(s) or 0.0) * f[s] for s in FS_WEIGHTS)
                                    / core) if core > 0 else f["pts"]
        # Two-point attempts and free throws carry what the threes do not.
        p_pts, p_3 = float(pm.get("pts") or 0.0), float(pm.get("fg3m") or 0.0)
        share3 = min(0.85, max(0.0, 3.0 * p_3 / p_pts)) if p_pts > 0 else 0.0
        shot_pts = (f["pts"] - share3 * f["fg3m"]) / (1.0 - share3)
        shot_pts = max(1.0 - RATE_CLAMP - 0.05, min(1.0 + RATE_CLAMP + 0.05, shot_pts))

        mins_f, delta = 1.0, 0.0
        base = float(base_minutes or 0.0)
        if base > 0 and not restricted:
            mix = _m._role_mix(base)
            a = {w: MIN_BETA[w][0] * mix + MIN_BETA[w][1] * (1 - mix) for w in MIN_BETA}
            delta = sum(M[w] * a[w] for w in MIN_BETA)
            delta = max(-MINUTES_CLAMP * base, min(MINUTES_CLAMP * base, delta))
            # Never past the minutes model's own ceiling.
            delta = min(delta, max(0.0, _m.MAX_MINUTES - base)) if delta > 0 else delta
            mins_f = (base + delta) / base

        applied = abs(mins_f - 1.0) >= 0.005 or any(abs(v - 1.0) >= 0.005 for v in f.values())
        moved = (f"minutes ×{mins_f:.3f} ({delta:+.1f}), pts ×{f['pts']:.3f}, reb ×{f['reb']:.3f}, "
                 f"ast ×{f['ast']:.3f}, 3pm ×{f['fg3m']:.3f}")
        basis = ((f"{tm}: " + "; ".join(notes) + f" → {moved}") if notes else
                 (f"{tm}: no regular's change moves him → {moved}" if applied else
                  f"{tm}: the same regulars as his base games — no adjustment"))
        res = {"applied": applied, "minutes_factor": round(mins_f, 4), "minutes_delta": round(delta, 2),
               "rate_factors": {s: round(v, 4) for s, v in f.items()},
               "shot_pts_factor": round(shot_pts, 4), "mates": mates, "basis": basis[:600]}
        _cache[ck], _cache_at[ck] = dict(res), time.time()
        return res
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba teammates: adjust failed for %s: %s", player, str(exc)[:160])
        return _neutral("error — no adjustment")
