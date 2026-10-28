"""
NBA teammate absences — what this player does when THAT teammate sits.

OPERATOR, 2026-10-16 (priority 4 of the NBA rebuild): "When a teammate is
out, redistribute his minutes, shots, rebounds, and assists using our
history of games he missed, replacing the current flat boost. Below a
minimum sample, fall back to no adjustment and log it."

THE OLD TERM (usage.usage_vacuum) handed every teammate the same share of a
missing player's minutes, damped, capped at +18 %, from the one fact that
someone was OUT. It knew nothing about WHO picks up the slack: a backup
centre inherits the starting centre's rebounds, the second guard inherits
the point guard's assists, and the wing inherits neither. This module reads
the answer off the game log instead.

WHAT IS MEASURED, per absent teammate T, over games the player appeared in:

    minutes with T absent / minutes with T present
    per-minute rate of each stat with T absent / with T present

"Absent" means no box-score row (did not dress) or zero minutes, in a game
the team played. The player's own appearances are the denominator, so a
game he also missed is not evidence about him.

THE SAMPLE RULE. At least MIN_ABSENT games with T absent and MIN_PRESENT
with T present, from the CURRENT regular season only (2026.10.27-absences-
this-season). Under the rule the term is 1.000 and the basis says "below
sample — no adjustment", which the log carries. There is no flat fallback:
the operator asked for none.

LAST SEASON IS NO LONGER READ. Until 2026.10.27 a pairing too short this
season (every October) was read off the PRIOR season for the same pairing on
the same team. Replayed selection-free over the opening weeks of 2024-25,
2025-26 and 2026-27 that fallback made minutes worse every season (MAE 4.64
-> 5.03, 4.66 -> 4.86, 5.03 -> 5.36 where it applied), pointed the right way
52-55% of the time, sat at the clamp about a third of the time, and made the
per-minute points, rebounds and assists 1-5% worse: last season's games
without a teammate come from another roster, other roles and the spring's
rest and tank weeks. Operator 2026-10-27: "fix everything now and i want it
live ... use this seasons games only as much as possible before falling back
to old data" — and here the old data is worse than no adjustment, so below
this season's sample the answer is the 10/16 rule: no adjustment, logged.

BELOW THE SAMPLE, THE LEAGUE-WIDE FIT (2026.10.28-absence-fit). Operator
2026-10-28: "instead of a guard can you create the projection calibration for
such situations in the future". A teammate this pairing cannot price — and a
regular back tonight after missing the player's base games — now goes through
nba/teammates.py: the size of the regular's role (minutes, share of the team's
points / rebounds / assists / threes) x his change against the player's base
games, at coefficients fitted on every player-game of 2024-25 and 2025-26.
Earlier tags keep "no adjustment" below the sample.

SHRUNK AND CLAMPED. Each ratio is pulled toward 1 by n/(n+K) with K = 5
(five games of evidence count half), several absent teammates multiply,
and the total is clamped at ±15 % on minutes and ±20 % on any rate — a
redistribution, not a rewrite.

Rule 2 throughout: never raises; failure is "no adjustment", stated.
"""

import logging
import os
import time

log = logging.getLogger("baseline.nba.absences")

MIN_ABSENT = int(os.getenv("NBA_ABSENT_MIN_GAMES", "5") or 5)
MIN_PRESENT = int(os.getenv("NBA_ABSENT_MIN_PRESENT", "10") or 10)
SHRINK_K = 5.0
MINUTES_CLAMP = 0.15
RATE_CLAMP = 0.20
STATS = ("pts", "reb", "ast", "fg3m", "nba_fantasy_pts")

_cache = {}
_cache_at = {}
CACHE_TTL = 600


def absent_teammates(inj: dict, team: str, player: str, slate_date: str) -> list:
    """Teammates the injury report rules out for this slate: [{name, status,
    detail}]. Read through nba.availability so a rest day from last week is
    not an absence tonight."""
    from . import availability as _av, client as _c
    out = []
    try:
        tm = _c.normalize_team(team or "")
        me = _c._norm_name(player or "")
        for key, e in (inj or {}).items():
            if not tm or _c.normalize_team(e.get("team") or "") != tm or key == me:
                continue
            av = _av.classify(e, slate_date)
            if av.get("status") in _av.UNAVAILABLE:
                out.append({"name": e.get("name") or key, "key": key,
                            "status": av["status"], "detail": av.get("detail") or ""})
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba absences: teammate scan failed for %s: %s", team,
                    str(exc)[:120])
    return out


def _pairing(df, team: str, player_key: str, mate_key: str) -> dict:
    """Minutes and stat sums for the player's games split by the mate's
    presence, over one game-log frame. {} when the frame is unusable."""
    from . import client as _c
    try:
        if df is None or not len(df) or "game_id" not in df.columns:
            return {}
        tm = _c.normalize_team(team)
        d = df[df["team_abbreviation"].astype(str).map(_c.normalize_team) == tm]
        if not len(d):
            return {}
        keys = d["player_name"].astype(str).map(_c._norm_name)
        mine = d[keys == player_key]
        mate = d[keys == mate_key]
        if not len(mine):
            return {}
        mate_played = set(mate[mate["min"].astype(float) > 0]["game_id"].astype(str))
        team_games = set(d["game_id"].astype(str))
        absent = {"n": 0, "min": 0.0, **{s: 0.0 for s in STATS}}
        present = {"n": 0, "min": 0.0, **{s: 0.0 for s in STATS}}
        for r in mine.to_dict("records"):
            try:
                m = float(r.get("min") or 0)
            except (TypeError, ValueError):
                continue
            if m <= 0:
                continue
            gid = str(r.get("game_id"))
            if gid not in team_games:
                continue
            bucket = present if gid in mate_played else absent
            bucket["n"] += 1
            bucket["min"] += m
            for s in STATS:
                try:
                    bucket[s] += float(r.get(s) or 0)
                except (TypeError, ValueError):
                    pass
        return {"absent": absent, "present": present}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba absences: pairing failed (%s / %s): %s", player_key,
                    mate_key, str(exc)[:120])
        return {}


def _ratios(p: dict) -> dict:
    a, b = p["absent"], p["present"]
    if a["n"] < MIN_ABSENT or b["n"] < MIN_PRESENT or a["min"] <= 0 or b["min"] <= 0:
        return {}
    w = a["n"] / (a["n"] + SHRINK_K)
    mins = (a["min"] / a["n"]) / (b["min"] / b["n"])
    out = {"minutes": 1.0 + w * (mins - 1.0), "rates": {}, "w": round(w, 3),
           "raw_minutes": round(mins, 4)}
    for s in STATS:
        ra, rb = a[s] / a["min"], b[s] / b["min"]
        if rb > 0:
            out["rates"][s] = 1.0 + w * (ra / rb - 1.0)
        else:
            out["rates"][s] = 1.0
    return out


def adjust(team: str, player: str, inj: dict, slate_date: str,
           season: int = None, version: str = None, usage: dict = None,
           position: str = None, base_minutes: float = None, as_of=None,
           restricted: bool = False) -> dict:
    """The teammate-absence adjustment for one player tonight.

    {applied, minutes_factor, rate_factors{stat}, absent[], samples{mate},
    basis}. applied is False (every factor 1.0) when nothing is absent, the
    sample rule fails, or the model version predates the change.

    From 2026.10.28-absence-fit every regular teammate the pairing does not
    price — below its sample (every October), or back tonight after missing
    his base games — goes through the league-wide fitted term
    (nba/teammates.py); the two multiply, under the same clamps. The result
    then also carries `fitted` and `shot_pts_factor` (the points factor for
    two-point attempts and free throws in the shot model).
    """
    from . import versions as _v
    out = _pairings(team, player, inj, slate_date, season=season, version=version)
    if not _v.applies("absence_fit", version) or out.get("basis") == "teammate history not in this model version":
        return out
    try:
        from . import teammates as _tm
        # Teammates the pairing priced stay with it; the fitted term skips them.
        priced = {s.get("key") for s in (out.get("samples") or {}).values()
                  if (s or {}).get("applied") and s.get("key")}
        fit = _tm.adjust(player, team, inj, slate_date, usage, position=position,
                         base_minutes=base_minutes, season=season, version=version,
                         as_of=as_of, skip=priced, restricted=restricted)
        res = dict(out)
        res["fitted"] = {k: fit.get(k) for k in ("applied", "minutes_factor", "minutes_delta",
                                                 "rate_factors", "shot_pts_factor", "mates", "basis")}
        pair_pts = float((out.get("rate_factors") or {}).get("pts", 1.0))
        if not fit.get("applied"):
            res["shot_pts_factor"] = pair_pts
            res["basis"] = (f"{out.get('basis')}; fitted: {fit.get('basis')}")[:900]
            return res
        mins_f = float(out.get("minutes_factor") or 1.0) * float(fit.get("minutes_factor") or 1.0)
        mins_f = max(1.0 - MINUTES_CLAMP, min(1.0 + MINUTES_CLAMP, mins_f))
        rates = {s: max(1.0 - RATE_CLAMP, min(1.0 + RATE_CLAMP,
                                              float((out.get("rate_factors") or {}).get(s, 1.0))
                                              * float((fit.get("rate_factors") or {}).get(s, 1.0))))
                 for s in STATS}
        shot = pair_pts * float(fit.get("shot_pts_factor") or 1.0)
        shot = max(1.0 - RATE_CLAMP, min(1.0 + RATE_CLAMP, shot))
        res.update({"applied": True, "minutes_factor": round(mins_f, 4),
                    "rate_factors": {s: round(v, 4) for s, v in rates.items()},
                    "shot_pts_factor": round(shot, 4),
                    "basis": ((f"{out.get('basis')}; " if out.get("absent") else "")
                              + f"fitted: {fit.get('basis')}")[:900]})
        return res
    except Exception as exc:  # noqa: BLE001 — Rule 2: the pairing result stands
        log.warning("nba absences: fitted term failed for %s: %s", player, str(exc)[:160])
        return out


def _pairings(team: str, player: str, inj: dict, slate_date: str,
              season: int = None, version: str = None) -> dict:
    """The pairing part: each listed-out teammate priced from this player's
    own games without him (see the module docstring). The adjust() result
    before 2026.10.28-absence-fit, unchanged."""
    from . import client as _c, versions as _v
    out = {"applied": False, "minutes_factor": 1.0,
           "rate_factors": {s: 1.0 for s in STATS}, "absent": [], "samples": {},
           "basis": "no listed absences"}
    try:
        if not _v.applies("teammate_history", version):
            out["basis"] = "teammate history not in this model version"
            return out
        absent = absent_teammates(inj, team, player, slate_date)
        if not absent:
            return out
        out["absent"] = [a["name"] for a in absent]
        season = season or _c.current_season()
        me = _c._norm_name(player)
        this_only = _v.applies("absences_current_season", version)
        # The version is part of the key: the board re-prices every row as
        # the previous tag too, and that number must not come from this one.
        key = (_c.normalize_team(team), me, tuple(sorted(a["key"] for a in absent)), season,
               this_only)
        hit = _cache.get(key)
        if hit is not None and (time.time() - _cache_at.get(key, 0)) < CACHE_TTL:
            return dict(hit)

        frames = [("current", _c.load("player_game_logs", season))]
        if not this_only:
            frames.append(("prior", _c.load("player_game_logs", season - 1)))
        mins_f, rates = 1.0, {s: 1.0 for s in STATS}
        notes, any_applied = [], False
        for a in absent:
            used = None
            for label, df in frames:
                p = _pairing(df, team, me, a["key"])
                if not p:
                    continue
                r = _ratios(p)
                if r:
                    used = (label, p, r)
                    break
                used = used or (label, p, None)
            if not used or used[2] is None:
                n_abs = (used[1]["absent"]["n"] if used else 0)
                n_pres = (used[1]["present"]["n"] if used else 0)
                out["samples"][a["name"]] = {"n_absent": n_abs, "n_present": n_pres,
                                             "season": (used[0] if used else None),
                                             "applied": False, "key": a["key"]}
                notes.append(f"{a['name']} {a['status']}: below sample "
                             f"({n_abs} games without him"
                             f"{' this season' if this_only else ''}, need {MIN_ABSENT}; "
                             f"{n_pres} with, need {MIN_PRESENT}) — no adjustment")
                continue
            label, p, r = used
            any_applied = True
            mins_f *= r["minutes"]
            for s in STATS:
                rates[s] *= r["rates"].get(s, 1.0)
            out["samples"][a["name"]] = {
                "n_absent": p["absent"]["n"], "n_present": p["present"]["n"],
                "season": label, "applied": True, "weight": r["w"], "key": a["key"],
                "minutes_ratio": round(r["minutes"], 4),
                "rate_ratios": {s: round(v, 4) for s, v in r["rates"].items()}}
            notes.append(f"{a['name']} {a['status']}: in {p['absent']['n']} games "
                         f"without him ({label} season) minutes ×{r['minutes']:.3f}, "
                         f"pts rate ×{r['rates'].get('pts', 1):.3f}, reb ×{r['rates'].get('reb', 1):.3f}, "
                         f"ast ×{r['rates'].get('ast', 1):.3f}")
        mins_f = max(1.0 - MINUTES_CLAMP, min(1.0 + MINUTES_CLAMP, mins_f))
        rates = {s: max(1.0 - RATE_CLAMP, min(1.0 + RATE_CLAMP, v)) for s, v in rates.items()}
        out.update({"applied": any_applied, "minutes_factor": round(mins_f, 4),
                    "rate_factors": {s: round(v, 4) for s, v in rates.items()},
                    "basis": "; ".join(notes)[:600]})
        if not any_applied:
            log.info("nba absences: %s (%s) — %s", player, team, out["basis"][:300])
        _cache[key] = dict(out)
        _cache_at[key] = time.time()
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba absences adjust failed for %s: %s", player, str(exc)[:160])
        out["basis"] = "error — no adjustment"
        return out
