"""
League of Legends — the shared model interface (docs/models/INTERFACE.md).

What the Board and the Projections tab call (through src/sportmodels.py, via
esports.lol.model's hand-over functions or directly): `project`,
`price_board`, `search`, `player_log`, `MARKETS`, `LIVE_MARKETS`,
`MODEL_VERSION`, `ready`, `display_drivers`. The numbers come from
esports/lol/model.py — the scenario mixture over series strength, game
results and game lengths (rule 5) — with the inputs the walk-forward backtest
(esports/lol/backtest.py) validated, computed the same way:
  - strength from a game Elo replayed over the stored games (stats.EloBook,
    league offsets), its logit scaled by tau; the series strength sd sigma_p
    from the stored best-of-threes' sweeps;
  - the kill environment (stats.KillEnv), the duration model, the position
    reference curves, the player's own games (365 days), the opponent factor
    — all from the store, by the backtest's own functions;
  - the NB dispersion, the series frailty and the confidence calibration from
    the backtest (model.DISPERSION / FRAILTY / CALIB).

ONE CONTEXT, REFRESHED EVERY CTX_TTL (10 minutes): the store changes only when
the data job's refresh runs.

THE OPPONENT. A Board row names the opponent as the book prints it; it is
matched to a Leaguepedia team (lines.team_for: name or short code). When it
cannot be matched, the opponent is priced as an average side of the player's
own league (its teams' mean rating and kill tempo) and the drivers say so.

THE FORMAT. A Board row does not say best-of-one / three / five. The data job
stores the next days of Leaguepedia's schedule, so the format is read from the
stored series between the two teams within a day of the start
(series_type_for); without one a best-of-three is assumed (maps 1-2 lines
exist only for best-of-three and best-of-five).

THE OFF-SEASON. ready() is true only while the newest stored game is at most
READY_MAX_AGE_D days old: pro LoL stops after Worlds and resumes in January,
so the sport hides itself until games resume. A player's last game can be
months old when a season starts, so STALE_DAYS spans the off-season.

Never raises into a caller (rule 2): no store, an unknown player, a thin
sample — each is `{}`.
"""
from __future__ import annotations

import datetime as _dt
import logging
import math
import threading
import time
from collections import defaultdict

from . import lines, model, stats

log = logging.getLogger("baseline.esports.lol.service")

SPORT = "lol"
MODEL_VERSION = model.MODEL_VERSION
MARKETS = model.MARKETS
LIVE_MARKETS = model.LIVE_MARKETS

SINCE_DAYS = 365
MIN_GAMES = 10                # the backtest's population: 10+ prior games
STALE_DAYS = 160              # spans the off-season (a team out in September plays again in January)
CTX_TTL = 600
READY_MAX_AGE_D = 10
ACTIVE_DAYS = 120

_lock = threading.Lock()
_ctx = {"at": 0.0, "data": None}
_memo = {}
_ready_memo = {"at": 0.0, "ok": False}

PG_COLS = ("game_id", "player", "name", "series_id", "game_number", "start_time", "date", "league", "tier",
           "international", "overview_page", "team", "opponent", "won", "role", "pos", "champion", "kills",
           "deaths", "assists", "duration_min")
GAME_COLS = ("id", "series_id", "overview_page", "league", "tier", "international", "game_number", "start",
             "duration_min", "team1", "team2", "winner_team", "team1_kills", "team2_kills")
SERIES_COLS = ("id", "overview_page", "league", "tier", "best_of", "team1", "team2", "start", "sched_start",
               "games", "complete")


def _iso(dt: _dt.datetime) -> str:
    return dt.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_days_ago(days: float, now: _dt.datetime = None) -> str:
    now = now or _dt.datetime.now(_dt.timezone.utc)
    return _iso(now - _dt.timedelta(days=days))


def _parse(iso: str) -> _dt.datetime:
    return _dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))


def build_context(pg: list, games: list, series: list, teams: dict, players: list,
                  now: _dt.datetime = None) -> dict:
    """Everything the model reads, from store rows (pure: tests call it on
    fixtures). Showmatches are dropped first."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    now_iso = _iso(now)
    bo = {s["id"]: s.get("best_of") for s in series or [] if s.get("id")}
    games = sorted((dict(g, best_of=bo.get(g.get("series_id"))) for g in games
                    if g.get("start") and g.get("tier") is not None
                    and not stats.is_junk(g.get("league"), g.get("overview_page"))),
                   key=lambda g: (g["start"], g["id"]))
    elo = stats.EloBook().feed(games)
    kenv = stats.KillEnv().feed(games)
    gids = {g["id"] for g in games}
    rows = []
    for r in pg:
        if r.get("game_id") not in gids or not r.get("date") or not r.get("duration_min") or r.get("won") is None:
            continue
        r = dict(r)
        r["lv"] = kenv.by_game.get(r["game_id"])
        rows.append(r)
    rows.sort(key=lambda r: (r["date"], r.get("game_id") or ""), reverse=True)        # newest first
    by_player = defaultdict(list)
    for r in rows:
        by_player[r["player"]].append(r)
    ref_lo = _iso_days_ago(stats.REF_DAYS, now)
    tier_rows = [r for r in rows if r.get("tier") in stats.REF_TIERS]
    ref_rows = [r for r in tier_rows if r["date"] >= ref_lo]
    if len(ref_rows) < stats.REF_MIN_ROWS:          # thin (the off-season): the newest REF_MIN_ROWS rows
        ref_rows = tier_rows[:stats.REF_MIN_ROWS]
    refs = stats.position_refs(ref_rows, hi_iso=now_iso, hl_days=stats.REF_HL_DAYS)
    newest = games[-1]["start"] if games else None
    anchor = now_iso if (newest is None or newest >= _iso_days_ago(stats.DUR_DAYS, now)) else newest
    dur = stats.fit_duration(games, elo, stats._iso_shift(anchor, -stats.DUR_DAYS), stats._iso_shift(anchor, 1),
                             kenv=kenv, hl_days=stats.DUR_HL_DAYS)
    tau = stats.fit_tau(elo, stats._iso_shift(anchor, -180), stats._iso_shift(anchor, 1))
    lo180 = stats._iso_shift(anchor, -180)
    pairs = []
    for s in series or []:
        st = s.get("start") or ""
        if st >= lo180 and s.get("best_of") == 3 and s.get("complete") and s.get("team1") and s.get("team2") \
                and not stats.is_junk(s.get("league"), s.get("overview_page")):
            pairs.append((stats.p_game(elo.at(s["team1"], st), elo.at(s["team2"], st), tau),
                          (s.get("games") or 0) == 2))
    sigma_p = stats.fit_sweep_sigma(pairs)
    team_games = defaultdict(list)                       # newest first (length tempo)
    for g in reversed(games):
        if g.get("duration_min") and stats.game_ok(g):
            for t in (g["team1"], g["team2"]):
                if len(team_games[t]) < stats.TEMPO_N + 5:
                    team_games[t].append(g)
    lo_act = stats._iso_shift(newest or now_iso, -ACTIVE_DAYS)
    active = set()
    for g in games:
        if g["start"] >= lo_act:
            active.update(t for t in (g.get("team1"), g.get("team2")) if t)
    league_mean = defaultdict(list)
    for t in active:
        lg = elo.league_of(t)
        if lg:
            league_mean[lg].append(elo.at(t))
    league_mean = {lg: sum(v) / len(v) for lg, v in league_mean.items() if v}
    all_teams = {}
    for g in games:
        for t in (g.get("team1"), g.get("team2")):
            if t:
                all_teams[t] = dict((teams or {}).get(t) or {}, name=t)
    team_of = {pid: next((r.get("team") for r in rs if r.get("team")), None) for pid, rs in by_player.items()}
    plist = list(players or [])
    known = {p.get("id") for p in plist}
    for pid, rs in by_player.items():                    # pages without a lol_players row yet
        if pid not in known:
            plist.append({"id": pid, "name": rs[0].get("name"), "team": rs[0].get("team"), "games": len(rs)})
    index = lines.build_index(plist, {pid: len(rs) for pid, rs in by_player.items()}, team_of)
    names = {pid: (rs[0].get("name") or lines.page_handle(pid)) for pid, rs in by_player.items()}
    upcoming = [s for s in series or [] if (s.get("sched_start") or "") >= _iso_days_ago(1, now)]
    return {"elo": elo, "kenv": kenv, "refs": refs, "dur": dur, "tau": tau, "sigma_p": sigma_p,
            "by_player": dict(by_player), "team_games": dict(team_games), "teams": all_teams, "active": active,
            "league_mean": league_mean, "index": index, "names": names, "team_of": team_of, "now": now_iso,
            "newest": newest, "upcoming": upcoming}


def context(force: bool = False):
    """The model's context from the store (None without one)."""
    with _lock:
        if not force and _ctx["data"] is not None and time.time() - _ctx["at"] < CTX_TTL:
            return _ctx["data"]
        try:
            from . import store
            if not store.ready() and store.init() is None:
                return None
            since = _iso_days_ago(SINCE_DAYS)
            pg = store.fetch("player_games", PG_COLS, since=since, date_col="date")
            if not pg:
                return None
            data = build_context(pg, store.fetch("games", GAME_COLS, since=since, date_col="start"),
                                 store.fetch("series", SERIES_COLS), store.teams(), store.players())
        except Exception as exc:  # noqa: BLE001 — rule 2
            log.warning("lol service: context failed: %s", str(exc)[:200])
            return _ctx["data"]
        _ctx.update(at=time.time(), data=data)
        _memo.clear()
        return data


def series_type_for(ctx: dict, team: str, opp: str, start: str = None):
    """The best-of of the stored (scheduled) series between these two teams
    within a day of `start`, or None."""
    if not team or not opp:
        return None
    want = {team, opp}
    best, best_gap = None, None
    t0 = _parse(start).timestamp() if start else None
    for s in ctx.get("upcoming") or []:
        if {s.get("team1"), s.get("team2")} != want or not s.get("best_of"):
            continue
        if t0 is None:
            gap = 0.0
        else:
            try:
                gap = abs(_parse(s["sched_start"]).timestamp() - t0)
            except Exception:  # noqa: BLE001
                continue
            if gap > 86400 * 1.0:
                continue
        if best_gap is None or gap < best_gap:
            best, best_gap = s["best_of"], gap
    return best


def project_ctx(ctx: dict, player: str, market: str, line=None, *, team: str = None, opponent: str = None,
                series_type=None, start: str = None) -> dict:
    """The interface's projection against a given context (project() reads
    the cached one). {} when it cannot price."""
    if market not in MARKETS or not ctx:
        return {}
    pl = lines.resolve(player, team, ctx["index"], ctx["teams"])
    if not pl:
        return {}
    rows = ctx["by_player"].get(pl["id"]) or []
    if len(rows) < MIN_GAMES:
        return {}
    if rows[0].get("date", "") < _iso_days_ago(STALE_DAYS, _parse(ctx["now"])):
        return {}
    stat, nums = stats.MARKET_STAT[market]
    tm = ctx["team_of"].get(pl["id"])
    opp = lines.team_for(opponent, ctx["teams"], ctx["active"]) if opponent else None
    bo = None
    if series_type in (1, 2, 3, 5, "1", "2", "3", "5"):
        bo = int(series_type)
    if bo is None:
        bo = series_type_for(ctx, tm, opp, start) or 3
    if nums == (3,) and bo not in (3, 5):
        return {}
    if nums == (1, 2) and bo < 2:
        return {}
    elo, kenv = ctx["elo"], ctx["kenv"]
    r_t = elo.at(tm)
    lg = elo.league_of(tm)
    r_o = elo.at(opp) if opp else ctx["league_mean"].get(lg, stats.ELO_BASE + elo._off_at(lg, None))
    edge = stats.elo_edge(r_t, r_o)
    p = stats.p_game(r_t, r_o, ctx["tau"])
    if opp:
        env = kenv.env(tm, opp)
    else:
        t_tm = kenv.tempo(tm) if tm else kenv.league_mean(None)
        env = math.log(max(0.05, 0.5 * (t_tm + kenv.league_mean(kenv.home_at(tm)))) / kenv.ref)
    tempo = stats.team_tempo(ctx["dur"], ctx["team_games"].get(tm) or [], elo, kenv)
    if opp:
        tempo += stats.team_tempo(ctx["dur"], ctx["team_games"].get(opp) or [], elo, kenv)
    pos = stats.position(rows)["pos"]
    prof = stats.rate_profile(rows[:stats.MAX_RATE_GAMES], stat, ctx["refs"], pos=pos)
    r_ref = stats.ref_elo(rows, elo)
    factor = stats.opponent_factor_elo(r_o, r_ref, stats.OPP_GAMMA.get(stat, 0.0))
    lo_ = elo.league_of(opp) if opp else None
    inter = bool(lg and lo_ and lg != lo_)
    cf = model.CTX_FACTORS.get(stat) or {}
    f_ser = cf.get("inter", 1.0) if inter else (cf.get("bo5", 1.0) if bo == 5 else 1.0)
    f3 = cf.get("dec3", 1.0) if (bo == 3 and not inter) else 1.0
    at = float(line) if isinstance(line, (int, float)) else None
    pr = model.project_profile(prof, market, at if at is not None else 0.5, p_game=p, edge=edge,
                               duration=ctx["dur"], sigma_p=ctx["sigma_p"], factor=factor * f_ser, best_of=bo,
                               env=env, tempo=tempo, factor3=f3)
    vals = stats.series_values(rows, market)[:20]
    out = {
        "sport": SPORT, "player": ctx["names"].get(pl["id"]) or pl.get("name") or player, "player_id": pl["id"],
        "team": tm or team, "opponent": opp or opponent,
        "market": market, "market_label": MARKETS[market], "line": at,
        "projection": pr["projection"], "projection_mean": pr["mean"], "model_version": MODEL_VERSION,
        "drivers": dict(pr["inputs"], team_elo=round(r_t), opp_elo=round(r_o), ref_elo=round(r_ref),
                        opponent_matched=bool(opp), tau=round(ctx["tau"], 3), league=lg, opp_league=lo_,
                        inter_league=inter, opp_factor=round(factor, 4), context_factor=round(f_ser, 4),
                        decider_factor=round(f3, 4)),
        "games": [{"date": (v.get("date") or "")[:10], "opponent": v.get("opponent"), "value": v["value"]}
                  for v in vals],
    }
    if at is not None:
        out.update(p_over=pr["p_over_settled"], p_under=round(1 - pr["p_over_settled"], 4),
                   p_push=pr["p_push"], lean=pr["lean"], confidence=pr["confidence"], edge=pr["edge"])
    return out


def project(player: str, market: str, line=None, *, team: str = None, opponent: str = None, start: str = None,
            series_type=None, **_ignored) -> dict:
    """The interface's projection for one LoL player-market(-line). {} when
    it cannot price."""
    try:
        return project_ctx(context(), player, market, line, team=team, opponent=opponent, series_type=series_type,
                           start=start)
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("lol service: project failed for %s %s: %s", player, market, str(exc)[:200])
        return {}


def price_board(rows: list, budget_s: float = 20.0) -> dict:
    """{(player_key, market): ours} for the Board's LoL rows."""
    out = {}
    try:
        t_end = time.time() + budget_s
        for g in rows or []:
            if time.time() > t_end:
                break
            mk, ln = g.get("market"), g.get("line")
            if mk not in MARKETS or not isinstance(ln, (int, float)):
                continue
            key = (g.get("player_key"), mk, ln, g.get("opponent"), g.get("start"))
            pr = _memo.get(key)
            if pr is None:
                pr = project(g.get("player"), mk, ln, team=g.get("team"), opponent=g.get("opponent"),
                             start=g.get("start"))
                _memo[key] = pr
            if not pr or pr.get("lean") is None:
                continue
            out[(g.get("player_key"), mk)] = {
                "projection": pr["projection"], "line": ln, "lean": pr["lean"], "confidence": pr["confidence"],
                "edge": pr["edge"], "p_over": pr["p_over"], "model_version": MODEL_VERSION,
                "opponent": pr.get("opponent") or g.get("opponent"), "team": pr.get("team") or g.get("team"),
                "prop": MARKETS[mk], "tipoff": g.get("start"), "book": None,
                "position": stats.POSITION_NAMES.get((pr.get("drivers") or {}).get("position"))}
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("lol service: price_board failed: %s", str(exc)[:200])
    return out


def search(query: str, limit: int = 20) -> list:
    try:
        ctx = context()
        if not ctx or not query:
            return []
        q = query.strip().lower()
        out = []
        for pid, rows in ctx["by_player"].items():
            if len(rows) < MIN_GAMES:
                continue
            nm = ctx["names"].get(pid) or pid
            if q in nm.lower() or q in pid.lower():
                out.append({"name": nm, "id": pid, "team": ctx["team_of"].get(pid), "games": len(rows),
                            "position": stats.POSITION_NAMES.get(stats.position(rows)["pos"])})
        out.sort(key=lambda p: (not p["name"].lower().startswith(q), -p["games"]))
        return out[:limit]
    except Exception:  # noqa: BLE001
        return []


def player_log(player: str, n: int = 20) -> list:
    """Per series, newest first: maps 1-2 kills / assists / deaths, map-1
    kills and map-3 kills (None when not played)."""
    try:
        ctx = context()
        if not ctx:
            return []
        pl = lines.resolve(player, None, ctx["index"], ctx["teams"])
        if not pl:
            return []
        rows = ctx["by_player"].get(pl["id"]) or []
        by = defaultdict(dict)
        meta = {}
        for r in rows:
            sid = r.get("series_id")
            if not sid or r.get("game_number") is None:
                continue
            by[sid][r["game_number"]] = r
            meta.setdefault(sid, r.get("opponent"))
        out = []
        for sid, gs in by.items():
            if 1 not in gs:
                continue
            two = 2 in gs
            out.append({"date": min((g.get("date") or "") for g in gs.values())[:10], "opponent": meta[sid],
                        "kills": (gs[1]["kills"] + gs[2]["kills"]) if two else None,
                        "assists": (gs[1]["assists"] + gs[2]["assists"]) if two else None,
                        "deaths": (gs[1]["deaths"] + gs[2]["deaths"]) if two else None,
                        "kills_map1": gs[1]["kills"], "kills_map3": gs[3]["kills"] if 3 in gs else None,
                        "maps": len(gs), "champions": [gs[k].get("champion") for k in sorted(gs)]})
        out.sort(key=lambda x: x["date"], reverse=True)
        return out[:n]
    except Exception:  # noqa: BLE001
        return []


def ready() -> bool:
    """Shown only while the store's newest TIER-1 game is at most
    READY_MAX_AGE_D days old — false through LoL's off-season (Worlds ends in
    November, the top leagues resume in January; the small tier-2 events that
    play on through December do not count) and whenever the data job
    stalls."""
    now = time.time()
    if now - _ready_memo["at"] < 300:
        return _ready_memo["ok"]
    ok = False
    try:
        from . import store
        if not store.ready():
            store.init()
        n, newest = store.stamp(tier=1)
        if n and newest:
            age = (_dt.datetime.now(_dt.timezone.utc).date() - _dt.date.fromisoformat(str(newest)[:10])).days
            ok = age <= READY_MAX_AGE_D
    except Exception:  # noqa: BLE001 — not ready is the safe answer
        ok = False
    _ready_memo.update(at=now, ok=ok)
    return ok


def _f(v, nd=2, unit=""):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return f"{round(float(v), nd):g}{unit}"
    return str(v)


def _pct(v):
    return f"{round(100 * float(v), 1):g}%" if isinstance(v, (int, float)) else None


def display_drivers(market: str, d: dict) -> dict:
    """The short, labelled list members see as "What the model used"
    (src/sportmodels.py); the full set stays under drivers_raw."""
    stat = (stats.MARKET_STAT.get(market) or ("kills",))[0]
    name = stat.capitalize()
    win_len, loss_len = d.get("median_minutes_win"), d.get("median_minutes_loss")
    rows = [("Position", stats.POSITION_NAMES.get(d.get("position")) or _f(d.get("position"), 0)),
            (f"{name} per game on a win", _f(d.get("per_game_won"), 1)),
            (f"{name} per game on a loss", _f(d.get("per_game_lost"), 1)),
            ("Level vs his position", _f(d.get("level_vs_position"), 2, "x")),
            ("Team win chance per game", _pct(d.get("p_game"))),
            ("Chance of a map 3", _pct(d.get("p_decider")) if market not in ("kills_m3", "kills_m1") else None),
            ("Expected length: win / loss",
             f"{_f(win_len, 0)} / {_f(loss_len, 0)} min" if win_len and loss_len else None),
            ("Kill tempo (both teams, per minute)", _f(d.get("kill_tempo_pm"), 2)),
            ("Team rating / opponent rating",
             f"{_f(d.get('team_elo'), 0)} / {_f(d.get('opp_elo'), 0)}" if d.get("team_elo") else None),
            ("Format", f"best of {d.get('best_of')}" if d.get("best_of") else None),
            ("Opponent", None if d.get("opponent_matched", True) else "not matched: an average side of his league"),
            ("Games in sample", _f(d.get("games_sample"), 0))]
    if market == "kills_m3":
        rows.insert(5, ("Team win chance in a map 3 (priced as played; void if 2-0)", _pct(d.get("p_win_decider"))))
    return {k: v for k, v in rows if v not in (None, "")}
