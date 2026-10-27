"""
NBA rotations — who starts, who comes off the bench, and since when.

OPERATOR, 2026-10-24: "for nba, starting now, rotations should be tracked and
updated at the end of each week, in order to sharpen minutes for projections".

WHERE A STARTER COMES FROM. The player game logs the model reads carry minutes
and no starter flag. stats.nba.com's leaguedashplayerstats splits by it:
StarterBench=Starters over a single date returns everyone who started that
day, and a player plays at most one game a day, so it is a per-game flag for
one request per game date. (Verified 2026-10-24: playergamelogs ignores the
same filter and returns every row for both values.)

TRACKED NIGHTLY, REBUILT EVERY MORNING (weekly until 2026-10-27).
  track()    the bot's nightly pass: each game date this season whose starters
             the backend does not hold in full yet (normally just last night),
             one request apiece, stored on the backend for both services.
  daily()    every morning pass since 2026-10-27 (operator: "i also want all
             rosters, roles, and minutes for every team this season found and
             inputted, use this seasons games only as much as possible before
             falling back to old data"): track, then build the snapshot as of
             LAST NIGHT and store it, and print every team's roster — role,
             games, starts and minutes this season — in the log.
  refresh()  the same build as of a given day (the Monday pass used it for
             the week just closed; daily() calls it for yesterday).

THE SNAPSHOT, per player: his role (starter or bench — the role of at least
two of his last three games), the date that run began, his games and mean
minutes in it, the stint before it in the other role (a change of role is
CHANGE_MIN_GAMES straight there), the run's single off-role games, and last
season's games and minutes in the role he holds now. Per team: the starting
five and the bench, each in minutes order.

IN THE MINUTES SINCE 2026.10.27-role-prior, through the early-season prior
only (usage._early_usage): a player whose role this season differs from last
season's takes last season's minutes in the role he holds now (or no prior).
That was the one use of the snapshot that helped in the replay of all of
2025-26 with the real per-game starters (docs/signals/nba-rotation-study-
2026-10-25.md): it fired on 5.9% of player-games and cut their error 4.936 ->
4.917. Taking spot starts or a changed role's old games OUT of the minutes made
them worse (4.906 against 4.886), so the minutes blend still reads every game.
FREEZE_LOG 60, 69.

Rule 2: never raises.
"""

import datetime as _dt
import logging
import time

log = logging.getLogger("baseline.nba.rotation")

ROLE_RECENT = 3            # the role is that of at least 2 of his last 3 games
CHANGE_MIN_GAMES = 5       # a stint this long in the other role, just before = a change
PRIOR_ROLE_MIN_GAMES = 10  # last season's games in a role before its minutes count
SNAPSHOT_TTL = 1800        # seconds a process holds the stored snapshot
TRACK_MAX_DAYS = 12        # dates one pass fetches at most (a backfill continues next pass)
LOG_MAX_AGE = 7200         # the oldest game-log copy a pass builds from, seconds
STALE_DAYS = 15            # a stored snapshot older than this is not used

# The query's fixed parameters; stats.nba.com rejects the call without them.
_DASH = {"MeasureType": "Base", "PerMode": "Totals", "LastNGames": 0, "Month": 0,
         "OpponentTeamID": 0, "PaceAdjust": "N", "Period": 0, "PlusMinus": "N",
         "Rank": "N", "TeamID": 0, "Outcome": "", "Location": "", "SeasonSegment": "",
         "VsConference": "", "VsDivision": "", "GameSegment": "", "PORound": 0,
         "ShotClockRange": "", "PlayerExperience": "", "PlayerPosition": "",
         "College": "", "Country": "", "Height": "", "Weight": "", "DraftYear": "",
         "DraftPick": "", "GameScope": "", "Conference": "", "Division": "", "TwoWay": 0}

_snap_cache = {"snap": None, "at": 0.0}
_prior_cache = {}


def _pid(v) -> str:
    """An NBA.com player id as text. The logs can carry it as a float
    (203932.0), which would otherwise key the same player twice."""
    try:
        return str(int(float(v)))
    except (TypeError, ValueError):
        return ""


def _dash(season: int, starter_bench: str, day: _dt.date = None):
    """leaguedashplayerstats rows for one role: over `day` alone, or the whole
    regular season when day is None. [{player_id, player, team, gp, min}] —
    None on failure, so a failed fetch is never stored as "nobody started"."""
    from . import client as _c
    ds = day.strftime("%m/%d/%Y") if day else ""
    hdr, rows = _c._stats_get("leaguedashplayerstats", {
        "LeagueID": "00", "Season": _c.season_str(season), "SeasonType": "Regular Season",
        "StarterBench": starter_bench, "DateFrom": ds, "DateTo": ds, **_DASH})
    if rows is None or not hdr:
        return None
    h = [str(x).lower() for x in hdr]
    try:
        ix = {k: h.index(k) for k in ("player_id", "player_name", "team_abbreviation", "gp", "min")}
    except ValueError:
        log.warning("nba rotation: leaguedashplayerstats came back without the expected columns")
        return None
    return [{"player_id": _pid(r[ix["player_id"]]), "player": r[ix["player_name"]],
             "team": _c.normalize_team(str(r[ix["team_abbreviation"]] or "")),
             "gp": int(r[ix["gp"]] or 0), "min": float(r[ix["min"]] or 0.0)} for r in rows]


def starters_on(day: _dt.date, season: int = None):
    """{player_id: team} for everyone who started a regular-season game on
    `day` (the ET game date). None when the request failed."""
    from . import client as _c
    rows = _dash(season or _c.current_season(day), "Starters", day)
    if rows is None:
        return None
    return {r["player_id"]: r["team"] for r in rows if r["gp"] >= 1}


def _game_teams(season: int, through: _dt.date) -> dict:
    """{date: {teams that played}} for every regular-season game date up to
    `through`, from the team log the board already keeps (no request when
    warm). A date's starters are complete when they cover these teams."""
    from . import client as _c
    try:
        # Two hours at most, so a morning pass sees last night's games.
        df = _c.load("team_game_logs", season, max_age=LOG_MAX_AGE)
        if not len(df) or "game_date" not in df.columns:
            return {}
        out = {}
        for d, t in zip(df["game_date"], df["team_abbreviation"]):
            if d == d and d.date() <= through:
                out.setdefault(d.date(), set()).add(_c.normalize_team(str(t or "")))
        return dict(sorted(out.items()))
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba rotation: no game dates: %s", str(exc)[:160])
        return {}


def stored_starters(season: int) -> dict:
    """{ "YYYY-MM-DD": {player_id: team} } — what the backend holds."""
    from . import store as _store
    d = _store._get("/api/nba/rotation/starters", {"season": int(season)}) or {}
    return d.get("days") or {}


def _covered(starters: dict) -> set:
    """The teams a date's starters cover: five starters each."""
    n = {}
    for t in (starters or {}).values():
        n[t] = n.get(t, 0) + 1
    return {t for t, k in n.items() if k >= 5}


def track(through: _dt.date = None, season: int = None, max_days: int = TRACK_MAX_DAYS) -> dict:
    """Fetch and store the starters of every game date up to `through`
    (default: yesterday, ET) that the backend does not hold IN FULL. {season,
    stored, missing, failed}. One request per date; at most `max_days` a pass.

    IN FULL: a date is done when its starters cover every team the team log
    shows playing that day. A read taken while stats.nba.com is still filling
    in last night's late games is stored as far as it goes and read again on
    the next pass, so a lagging box score cannot leave a game unrecorded."""
    from . import client as _c
    from . import store as _store
    out = {"season": None, "stored": [], "failed": [], "missing": 0}
    try:
        from zoneinfo import ZoneInfo
        today = _dt.datetime.now(ZoneInfo("America/New_York")).date()
        through = through or (today - _dt.timedelta(days=1))
        season = season or _c.current_season(through)
        out["season"] = season
        have = stored_starters(season)
        played = _game_teams(season, through)
        todo = [d for d, teams in played.items()
                if not teams <= _covered(have.get(d.isoformat()))]
        out["missing"] = len(todo)
        for d in todo[:max(0, int(max_days))]:
            st = starters_on(d, season)
            # A game date with nobody starting is a failed read, not a fact —
            # every game has ten starters.
            if not st:
                out["failed"].append(d.isoformat())
                continue
            r = _store._post("/api/nba/rotation/starters",
                             {"season": season, "day": d.isoformat(), "starters": st}) or {}
            (out["stored"] if r.get("ok") else out["failed"]).append(d.isoformat())
            if not played[d] <= _covered(st):
                log.warning("nba rotation track: %s covers %d of %d teams so far — read again "
                            "next pass", d, len(played[d] & _covered(st)), len(played[d]))
            time.sleep(1.0)
        if out["stored"] or out["failed"]:
            log.warning("nba rotation track: %d date(s) stored, %d failed, %d still missing",
                        len(out["stored"]), len(out["failed"]),
                        max(0, out["missing"] - len(out["stored"])))
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba rotation track failed: %s", exc)
    return out


def prior_roles(season: int) -> dict:
    """Last season (season - 1) by role, per player: {player_id: {games,
    minutes, starts, start_minutes}} — one request (its starters' totals)
    against the season's own log. Cached for the life of the process: a
    finished season does not change."""
    from . import client as _c
    prev = int(season) - 1
    if prev in _prior_cache:
        return _prior_cache[prev]
    out = {}
    try:
        rows = _dash(prev, "Starters")
        if rows is None:
            return {}
        df = _c.load("player_game_logs", prev)
        if len(df) and "player_id" in df.columns:
            d = df[df["min"].fillna(0) > 0]
            agg = d.groupby(d["player_id"].map(_pid))["min"].agg(["count", "sum"])
            for pid, r in agg.iterrows():
                if pid:
                    out[pid] = {"games": int(r["count"]), "minutes": float(r["sum"]),
                                "starts": 0, "start_minutes": 0.0}
        for r in rows:
            e = out.setdefault(r["player_id"], {"games": r["gp"], "minutes": r["min"],
                                                "starts": 0, "start_minutes": 0.0})
            e["starts"], e["start_minutes"] = int(r["gp"]), float(r["min"])
        _prior_cache[prev] = out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba rotation: last season's roles unavailable: %s", str(exc)[:160])
        return {}
    return out


def _run(known: list, starter: bool, off: list = None):
    """The current run of `starter` (True) or bench games, newest first. A
    single game in the other role between two of the run's (a spot start, a
    rest-night bench appearance) does not end it; two in a row do. Returns
    (games in the run, index where the run ended); the single games it
    stepped over are appended to `off` when given."""
    run, i = [], 0
    while i < len(known):
        if known[i][1] == starter:
            run.append(known[i][0])
            i += 1
        elif i + 1 < len(known) and known[i + 1][1] == starter:
            if off is not None:
                off.append(known[i][0])
            i += 1      # one game in the other role (the newest can be it: 2 of 3 decide)
        else:
            break
    return run, i


def build(as_of: _dt.date, season: int = None, starters: dict = None,
          prior: dict = None) -> dict:
    """The snapshot as of the end of `as_of` (games on or before it).
    `starters` and `prior` default to the stored days and prior_roles();
    the backtest passes its own."""
    from . import client as _c
    try:
        season = season or _c.current_season(as_of)
        starters = starters if starters is not None else stored_starters(season)
        prior = prior if prior is not None else prior_roles(season)
        df = _c.load("player_game_logs", season, max_age=LOG_MAX_AGE)
        snap = {"season": season, "as_of": as_of.isoformat(),
                "built_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
                "starter_days": 0, "missing_days": [], "players": {}, "by_key": {}, "teams": {}}
        if not len(df) or "player_id" not in df.columns:
            return snap
        import pandas as pd
        d = df[(df["game_date"] <= pd.Timestamp(as_of)) & (df["min"].fillna(0) > 0)]
        days = sorted({x.date().isoformat() for x in d["game_date"].dropna()})
        snap["starter_days"] = sum(1 for x in days if x in starters)
        snap["missing_days"] = [x for x in days if x not in starters]
        d = d.sort_values("game_date", ascending=False)
        for pid, g in d.groupby(d["player_id"].map(_pid), sort=False):
            if not pid:
                continue
            rows = g.to_dict("records")
            known = []
            for r in rows:
                day = r["game_date"].date().isoformat()
                if day in starters:
                    known.append((r, pid in starters[day]))
            if not known:
                continue
            recent = [f for _, f in known[:ROLE_RECENT]]
            ones = sum(recent)
            is_starter = ones * 2 > len(recent) or (ones * 2 == len(recent) and recent[0])
            off = []
            run, end = _run(known, is_starter, off)
            if not run:
                continue
            # THE STINT BEFORE IT, in the other role. A change of role is a
            # real stint there (CHANGE_MIN_GAMES straight), not a handful of
            # spot starts or rest-night bench games scattered over the season.
            prev_run, _ = _run(known[end:], not is_starter)
            role_min = [float(r["min"]) for r in run]
            role = "starter" if is_starter else "bench"
            all_min = [float(r["min"]) for r in rows]
            e = {"player": str(rows[0].get("player_name") or ""), "as_of": snap["as_of"],
                 "team": _c.normalize_team(str(rows[0].get("team_abbreviation") or "")),
                 "games": len(rows), "starts": sum(1 for _, f in known if f),
                 # This season's minutes, every game he played (2026-10-27).
                 "minutes_season": round(sum(all_min) / len(all_min), 2),
                 "minutes_last3": round(sum(all_min[:3]) / len(all_min[:3]), 2),
                 "last_game": rows[0]["game_date"].date().isoformat(),
                 "role": role, "since": run[-1]["game_date"].date().isoformat(),
                 "role_games": len(run),
                 "role_minutes": round(sum(role_min) / len(role_min), 2),
                 # The run's single games in the other role — spot starts and
                 # spot bench nights — by date.
                 "off_dates": [r["game_date"].date().isoformat() for r in off],
                 "prev_role_games": len(prev_run),
                 "prev_role_minutes": (round(sum(float(r["min"]) for r in prev_run) / len(prev_run), 2)
                                       if prev_run else None),
                 "changed": len(prev_run) >= CHANGE_MIN_GAMES}
            p = prior.get(pid)
            if p and p.get("games"):
                share = p["starts"] / p["games"]
                e["prior_role"] = "starter" if share >= 0.5 else "bench"
                bench_g = p["games"] - p["starts"]
                bench_m = max(0.0, p["minutes"] - p["start_minutes"])
                n_in, m_in = ((p["starts"], p["start_minutes"]) if is_starter
                              else (bench_g, bench_m))
                e["prior_games_in_role"] = int(n_in)
                e["prior_minutes_in_role"] = round(m_in / n_in, 2) if n_in else None
                e["prior_start_share"] = round(share, 3)
            snap["players"][pid] = e
            snap["by_key"][_c._norm_name(e["player"])] = pid
            t = snap["teams"].setdefault(e["team"], {"starters": [], "bench": []})
            t["starters" if is_starter else "bench"].append(pid)
        for t in snap["teams"].values():
            for k in ("starters", "bench"):
                t[k].sort(key=lambda p: -snap["players"][p]["role_minutes"])
        # Each team's games this season (2026-10-27), the denominator of every
        # player's games and starts in its roster.
        for tm, g in d.groupby(d["team_abbreviation"].astype(str).map(_c.normalize_team)):
            if tm in snap["teams"]:
                snap["teams"][tm]["games"] = int(g["game_id"].nunique())
        return snap
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba rotation build failed: %s", exc)
        return {}


def last_week_end(today: _dt.date = None) -> _dt.date:
    """The Sunday that closed the last complete NBA week (Monday-Sunday)."""
    if today is None:
        from zoneinfo import ZoneInfo
        today = _dt.datetime.now(ZoneInfo("America/New_York")).date()
    return today - _dt.timedelta(days=(today.weekday() + 1) % 7 or 7)


def refresh(as_of: _dt.date = None, force: bool = False) -> dict:
    """The weekly update: track, build as of the last completed week's Sunday
    (or `as_of`), store. {ok, as_of, players, changed, skipped, ...}. Skips
    when the stored snapshot already covers that week, unless forced."""
    from . import store as _store
    out = {"ok": False}
    try:
        as_of = as_of or last_week_end()
        cur = current(fresh=True)
        if cur.get("as_of") == as_of.isoformat() and not force:
            return {"ok": True, "skipped": True, "as_of": as_of.isoformat(),
                    "players": len(cur.get("players") or {})}
        tr = track(through=as_of)
        snap = build(as_of)
        if not snap or not snap.get("players"):
            return {"ok": False, "as_of": as_of.isoformat(), "track": tr,
                    "why": "no players with starter data"}
        r = _store._post("/api/nba/rotation", {"snapshot": snap}) or {}
        out = {"ok": bool(r.get("ok")), "as_of": as_of.isoformat(), "track": tr,
               "players": len(snap["players"]),
               "starters": sum(1 for e in snap["players"].values() if e["role"] == "starter"),
               "changed": sum(1 for e in snap["players"].values() if e.get("changed")),
               "missing_days": snap.get("missing_days") or []}
        if out["ok"]:
            _snap_cache.update({"snap": snap, "at": time.time()})
        log.warning("nba rotation refresh: as of %s | %s players (%s starters, %s changed role) | "
                    "starter data missing for %d day(s) | stored=%s", out["as_of"], out["players"],
                    out["starters"], out["changed"], len(out["missing_days"]), out["ok"])
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba rotation refresh failed: %s", exc)
    return out


def daily(today: _dt.date = None) -> dict:
    """The morning pass since 2026-10-27: track, then rebuild and store the
    snapshot as of LAST NIGHT (forced, so the second pass of the morning picks
    up a late box score the first one missed). Same result shape as
    refresh()."""
    if today is None:
        from zoneinfo import ZoneInfo
        today = _dt.datetime.now(ZoneInfo("America/New_York")).date()
    return refresh(as_of=today - _dt.timedelta(days=1), force=True)


def roster_lines(res: dict, snap: dict = None) -> list:
    """Every team's roster this season, one log line per team: each player's
    role, games / starts of the team's games, and minutes this season (last 3
    in brackets), starters first, each group in minutes order."""
    s = snap if snap is not None else current()
    ps = (s or {}).get("players") or {}
    L = [f"NBA ROSTERS | as of {res.get('as_of')} | ok={res.get('ok')} | players {res.get('players')} | "
         f"teams {len((s or {}).get('teams') or {})} | missing starter days "
         f"{len(res.get('missing_days') or [])}"]
    for team, t in sorted(((s or {}).get("teams") or {}).items()):
        def _fmt(p):
            e = ps[p]
            return (f"{e['player']} {e['role'][0].upper()} {e['games']}g/{e['starts']}st "
                    f"{e.get('minutes_season', e['role_minutes']):.1f} ({e.get('minutes_last3', 0):.1f})")
        L.append(f"NBA ROSTERS | {team} ({t.get('games', '?')} games) | "
                 + "; ".join(_fmt(p) for p in t["starters"] + t["bench"]))
    return L


def current(fresh: bool = False) -> dict:
    """The stored snapshot, held SNAPSHOT_TTL seconds. {} when none — and
    when it is older than STALE_DAYS or from another season: a weekly update
    that stopped running must not keep steering the minutes, and April's
    rotation says nothing about October's."""
    now = time.time()
    if not fresh and _snap_cache["snap"] is not None and now - _snap_cache["at"] < SNAPSHOT_TTL:
        return _snap_cache["snap"]
    try:
        from . import store as _store
        from . import client as _c
        d = _store._get("/api/nba/rotation") or {}
        snap = d.get("snapshot") or {}
        if snap:
            age = (_dt.date.today() - _dt.date.fromisoformat(str(snap.get("as_of"))[:10])).days
            if age > STALE_DAYS or snap.get("season") != _c.current_season():
                log.warning("nba rotation: stored snapshot as of %s (season %s) is %d days old "
                            "— not used", snap.get("as_of"), snap.get("season"), age)
                snap = {}
    except Exception:  # noqa: BLE001
        snap = {}
    _snap_cache.update({"snap": snap, "at": now})
    return snap


def entry(player_id=None, key: str = None, snap: dict = None):
    """One player's snapshot row, by NBA.com id or normalised name. None
    when the snapshot does not know him (or there is no snapshot)."""
    s = snap if snap is not None else current()
    players = (s or {}).get("players") or {}
    if player_id is not None:
        try:
            pid = str(int(float(player_id)))
        except (TypeError, ValueError):
            pid = str(player_id)
        if pid in players:
            return players[pid]
    if key:
        pid = ((s or {}).get("by_key") or {}).get(key)
        if pid in players:
            return players[pid]
    return None


def lines(res: dict, snap: dict = None) -> list:
    """Monday-log lines: the update, then each team's starting five and the
    players whose role changed."""
    L = [f"NBA ROTATION | as of {res.get('as_of')} | ok={res.get('ok')} | players {res.get('players')} | "
         f"starters {res.get('starters')} | changed role {res.get('changed')} | "
         f"missing starter days {len(res.get('missing_days') or [])}"]
    s = snap if snap is not None else current()
    ps = (s or {}).get("players") or {}
    for team, t in sorted(((s or {}).get("teams") or {}).items()):
        five = ", ".join(f"{ps[p]['player']} {ps[p]['role_minutes']:.0f}" for p in t["starters"][:5])
        moved = [ps[p] for p in t["starters"] + t["bench"] if ps[p].get("changed")]
        L.append(f"NBA ROTATION | {team} | starting: {five}"
                 + (" | role change: " + "; ".join(f"{e['player']} -> {e['role']} since {e['since']}"
                                                   for e in moved) if moved else ""))
    return L
