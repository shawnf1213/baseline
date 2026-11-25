"""
Dota 2 — the shared model interface (docs/models/INTERFACE.md).

What the Board and the Projections tab call (through src/sportmodels.py):
`project`, `price_board`, `search`, `player_log`, `MARKETS`, `LIVE_MARKETS`,
`MODEL_VERSION`, `ready`, `display_drivers`. The numbers come from
esports/dota2/model.py — the scenario mixture over series strength, game
results and game lengths (rule 5) — with the inputs the walk-forward backtest
(esports/dota2/backtest.py) validated, computed the same way:
  - strength from a game Elo replayed over the stored games (stats.EloBook),
    its logit scaled by tau, the series strength sd sigma_p from the stored
    best-of-threes' sweeps;
  - the duration model, the position reference curves (with the mean-rating
    term, recency-weighted), the player's own games (365 days), the opponent
    factor — all from the store, by the backtest's own functions;
  - the NB dispersion, the series frailty and the confidence calibration
    from the backtest (model.DISPERSION / FRAILTY / CALIB).

WIRING NOTE: src/sportmodels.py's REGISTRY names "esports.dota2.model"; this
module is the interface (as esports.cs2.service is CS2's).

ONE CONTEXT, REFRESHED EVERY CTX_TTL. Reading the store and replaying the Elo
takes seconds; the store changes only when the data job's refresh runs, so
the context is rebuilt at most every 10 minutes.

THE OPPONENT. A Board row names the opponent as the book prints it; it is
matched to an OpenDota team (lines.team_id_for). When it cannot be matched,
the opponent is priced as an average tier 1-2 side (the mean rating of the
teams with tier 1-2 games in the last 90 days) and the drivers say so.

Never raises into a caller (rule 2): no store, an unknown player, a thin
sample — each is `{}`.
"""
from __future__ import annotations

import datetime as _dt
import logging
import threading
import time
from collections import defaultdict

from . import lines, model, stats

log = logging.getLogger("baseline.esports.dota2.service")

SPORT = "dota2"
MODEL_VERSION = model.MODEL_VERSION
MARKETS = {"kills_m12": "Kills Maps 1-2", "kills_m3": "Kills Map 3",
           "assists_m12": "Assists Maps 1-2", "deaths_m12": "Deaths Maps 1-2"}
# The markets members see: only those whose backtest passed
# (analysis/dota2_backtest/report.md, dota2-2026.11.24-v1). Kills Maps 1-2
# passed on the full window, the held-out four weeks and the earlier split at
# all three proxy-line rules. Assists / Deaths Maps 1-2 and Kills Map 3 won on
# hit rate everywhere but their calibration slope failed in single months
# (assists also lost on MAE in October) — held, as CS2's maps 1-2 were.
LIVE_MARKETS: tuple = ("kills_m12",)

SINCE_DAYS = 365
MIN_GAMES = 10                # the backtest's population: 10+ prior games
STALE_DAYS = 60               # a player with no game in 60 days is not priced
CTX_TTL = 600
READY_MAX_AGE_D = 10
POSITION_NAMES = {1: "1 (carry)", 2: "2 (mid)", 3: "3 (offlane)", 4: "4 (soft support)", 5: "5 (hard support)"}

_lock = threading.Lock()
_ctx = {"at": 0.0, "data": None}
_memo = {}
_ready_memo = {"at": 0.0, "ok": False}

PG_COLS = ("match_id", "account_id", "series_id", "game_number", "start_time", "date", "leagueid", "tier",
           "team_id", "opponent_id", "won", "duration", "kills", "deaths", "assists", "pos_game")
GAME_COLS = ("id", "series_id", "series_type", "game_number", "start", "duration", "radiant_win",
             "radiant_team_id", "dire_team_id", "radiant_score", "dire_score", "leagueid", "tier")


def _iso(dt: _dt.datetime) -> str:
    return dt.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_days_ago(days: float, now: _dt.datetime = None) -> str:
    now = now or _dt.datetime.now(_dt.timezone.utc)
    return _iso(now - _dt.timedelta(days=days))


def build_context(pg: list, games: list, series: list, leagues: dict, teams: dict, players: list,
                  now: _dt.datetime = None) -> dict:
    """Everything the model reads, from store rows (pure: tests call it on
    fixtures). Junk leagues are dropped first."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    now_iso = _iso(now)
    junk = {lid for lid, lg in (leagues or {}).items() if lg.get("junk")}
    games = sorted((g for g in games if g.get("leagueid") not in junk and g.get("start")), key=lambda g: g["start"])
    elo = stats.EloBook().feed(games)
    pg = [dict(r) for r in pg if r.get("leagueid") not in junk and r.get("date") and r.get("duration")
          and r.get("won") is not None]
    for r in pg:                    # the two teams' mean rating BEFORE each game (units of 400 above 1500)
        t, o = r.get("team_id"), r.get("opponent_id")
        r["mr"] = ((0.5 * (elo.at(t, r["date"]) + elo.at(o, r["date"])) - stats.ELO_BASE) / 400.0
                   if (t and o) else None)
    pg.sort(key=lambda r: (r["date"], r.get("match_id") or 0), reverse=True)        # newest first
    by_player = defaultdict(list)
    for r in pg:
        by_player[r["account_id"]].append(r)
    ref_lo = _iso_days_ago(stats.REF_DAYS, now)
    refs = stats.tier_refs([r for r in pg if r["date"] >= ref_lo], hi_iso=now_iso, hl_days=stats.REF_HL_DAYS)
    dur = stats.fit_duration(games, elo, _iso_days_ago(stats.DUR_DAYS, now), now_iso, hl_days=stats.DUR_HL_DAYS)
    tau = stats.fit_tau(elo, _iso_days_ago(180, now), now_iso)
    lo180 = _iso_days_ago(180, now)
    pairs = []
    for s in series or []:
        if s.get("start", "") >= lo180 and s.get("series_type") == 1 and s.get("complete") \
                and s.get("leagueid") not in junk and s.get("team1_id") and s.get("team2_id"):
            pairs.append((stats.p_game(elo.at(s["team1_id"], s["start"]), elo.at(s["team2_id"], s["start"]), tau),
                          (s.get("games") or 0) == 2))
    sigma_p = stats.fit_sweep_sigma(pairs)
    team_games = defaultdict(list)                       # tier 1-2 games, newest first (tempo)
    for g in reversed(games):
        if g.get("tier") in stats.PRO_TIERS and g.get("duration") and g.get("radiant_win") is not None:
            for t in (g.get("radiant_team_id"), g.get("dire_team_id")):
                if t and len(team_games[t]) < stats.TEMPO_N + 5:
                    team_games[t].append(g)
    lo90 = _iso_days_ago(90, now)
    active = set()
    for g in games:
        if g["start"] >= lo90 and g.get("tier") in stats.PRO_TIERS:
            active.update(t for t in (g.get("radiant_team_id"), g.get("dire_team_id")) if t)
    pro_mean = (sum(elo.at(t) for t in active) / len(active)) if active else stats.ELO_BASE
    team_of = {pid: next((r.get("team_id") for r in rows if r.get("team_id")), None)
               for pid, rows in by_player.items()}
    index = lines.build_index(players, {pid: len(rows) for pid, rows in by_player.items()}, team_of)
    names = {p["id"]: p.get("name") for p in players or [] if p.get("id")}
    return {"elo": elo, "refs": refs, "dur": dur, "tau": tau, "sigma_p": sigma_p, "by_player": dict(by_player),
            "team_games": dict(team_games), "teams": teams or {}, "active": active, "pro_mean": pro_mean,
            "index": index, "names": names, "team_of": team_of, "now": now_iso,
            "newest": games[-1]["start"] if games else None}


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
            data = build_context(pg, store.fetch("games", GAME_COLS), store.series(since=_iso_days_ago(200)),
                                 store.leagues(), store.teams(), store.players())
        except Exception as exc:  # noqa: BLE001 — rule 2
            log.warning("dota2 service: context failed: %s", str(exc)[:200])
            return _ctx["data"]
        _ctx.update(at=time.time(), data=data)
        _memo.clear()
        return data


def _team_name(ctx: dict, tid):
    t = (ctx.get("teams") or {}).get(tid) or {}
    return t.get("name") or t.get("tag")


def project_ctx(ctx: dict, player: str, market: str, line=None, *, team: str = None, opponent: str = None,
                series_type=None) -> dict:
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
    if rows[0].get("date", "") < _iso_days_ago(STALE_DAYS, _dt.datetime.fromisoformat(ctx["now"].replace("Z", "+00:00"))):
        return {}
    stat, nums = stats.MARKET_STAT[market]
    st = int(series_type) if series_type in (0, 1, 2, 3, "0", "1", "2", "3") else 1
    if nums == (3,) and st not in (1, 2):
        return {}
    tid = ctx["team_of"].get(pl["id"])
    opp_id = lines.team_id_for(opponent, ctx["teams"], ctx["active"]) if opponent else None
    elo = ctx["elo"]
    r_t = elo.at(tid)
    r_o = elo.at(opp_id) if opp_id else ctx["pro_mean"]
    edge = stats.elo_edge(r_t, r_o)
    p = stats.p_game(r_t, r_o, ctx["tau"])
    mean_rating = (0.5 * (r_t + r_o) - stats.ELO_BASE) / 400.0
    tempo = stats.team_tempo(ctx["dur"], ctx["team_games"].get(tid) or [], elo)
    if opp_id:
        tempo += stats.team_tempo(ctx["dur"], ctx["team_games"].get(opp_id) or [], elo)
    pos = stats.position(rows)["pos"]
    prof = stats.rate_profile(rows[:stats.MAX_RATE_GAMES], stat, ctx["refs"], pos=pos)
    r_ref = stats.ref_elo(rows, elo)
    factor = stats.opponent_factor_elo(r_o, r_ref, stats.OPP_GAMMA.get(stat, 0.0))
    at = float(line) if isinstance(line, (int, float)) else None
    pr = model.project(prof, market, at if at is not None else 0.5, p_game=p, edge=edge, duration=ctx["dur"],
                       sigma_p=ctx["sigma_p"], factor=factor, series_type=st, mean_rating=mean_rating, tempo=tempo)
    vals = stats.series_values(rows, market)[:20]
    out = {
        "sport": SPORT, "player": pl.get("name") or player, "player_id": pl["id"],
        "team": _team_name(ctx, tid) or team, "opponent": _team_name(ctx, opp_id) or opponent,
        "market": market, "market_label": MARKETS[market], "line": at,
        "projection": pr["projection"], "projection_mean": pr["mean"], "model_version": MODEL_VERSION,
        "drivers": dict(pr["inputs"], team_elo=round(r_t), opp_elo=round(r_o), ref_elo=round(r_ref),
                        opponent_matched=bool(opp_id), tau=round(ctx["tau"], 3)),
        "games": [{"date": (v.get("date") or "")[:10], "opponent": _team_name(ctx, v.get("opponent_id")),
                   "value": v["value"]} for v in vals],
    }
    if at is not None:
        out.update(p_over=pr["p_over_settled"], p_under=round(1 - pr["p_over_settled"], 4),
                   p_push=pr["p_push"], lean=pr["lean"], confidence=pr["confidence"], edge=pr["edge"])
    return out


def project(player: str, market: str, line=None, *, team: str = None, opponent: str = None, start: str = None,
            series_type=None, **_ignored) -> dict:
    """The interface's projection for one Dota 2 player-market(-line). {}
    when it cannot price. Map 3 assumes a best-of-three unless series_type
    says otherwise (2 = BO5: map 3 always played)."""
    try:
        return project_ctx(context(), player, market, line, team=team, opponent=opponent, series_type=series_type)
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("dota2 service: project failed for %s %s: %s", player, market, str(exc)[:200])
        return {}


def price_board(rows: list, budget_s: float = 20.0) -> dict:
    """{(player_key, market): ours} for the Board's Dota 2 rows."""
    out = {}
    try:
        t_end = time.time() + budget_s
        for g in rows or []:
            if time.time() > t_end:
                break
            mk, ln = g.get("market"), g.get("line")
            if mk not in MARKETS or not isinstance(ln, (int, float)):
                continue
            key = (g.get("player_key"), mk, ln, g.get("opponent"))
            pr = _memo.get(key)
            if pr is None:
                pr = project(g.get("player"), mk, ln, team=g.get("team"), opponent=g.get("opponent"))
                _memo[key] = pr
            if not pr or pr.get("lean") is None:
                continue
            out[(g.get("player_key"), mk)] = {
                "projection": pr["projection"], "line": ln, "lean": pr["lean"], "confidence": pr["confidence"],
                "edge": pr["edge"], "p_over": pr["p_over"], "model_version": MODEL_VERSION,
                "opponent": pr.get("opponent") or g.get("opponent"), "team": pr.get("team") or g.get("team"),
                "prop": MARKETS[mk], "tipoff": g.get("start"), "book": None,
                "position": (pr.get("drivers") or {}).get("position")}
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("dota2 service: price_board failed: %s", str(exc)[:200])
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
            nm = ctx["names"].get(pid)
            if nm and q in nm.lower():
                out.append({"name": nm, "id": pid, "team": _team_name(ctx, ctx["team_of"].get(pid)),
                            "games": len(rows)})
        out.sort(key=lambda p: (not p["name"].lower().startswith(q), -p["games"]))
        return out[:limit]
    except Exception:  # noqa: BLE001
        return []


def player_log(player: str, n: int = 20) -> list:
    """Per series, newest first: maps 1-2 kills / assists / deaths and map-3
    kills (None when no map 3 was played)."""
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
            meta.setdefault(sid, ((r.get("date") or "")[:10], r.get("opponent_id")))
        out = []
        for sid, gs in by.items():
            if 1 not in gs or 2 not in gs:
                continue
            out.append({"date": min((g.get("date") or "") for g in gs.values())[:10],
                        "opponent": _team_name(ctx, meta[sid][1]),
                        "kills": gs[1]["kills"] + gs[2]["kills"], "assists": gs[1]["assists"] + gs[2]["assists"],
                        "deaths": gs[1]["deaths"] + gs[2]["deaths"],
                        "kills_map3": gs[3]["kills"] if 3 in gs else None, "maps": len(gs)})
        out.sort(key=lambda x: x["date"], reverse=True)
        return out[:n]
    except Exception:  # noqa: BLE001
        return []


def ready() -> bool:
    """Shown only while the store's newest game is at most READY_MAX_AGE_D
    days old (a stalled data job hides the sport instead of showing stale
    numbers — FREEZE_LOG 109)."""
    now = time.time()
    if now - _ready_memo["at"] < 300:
        return _ready_memo["ok"]
    ok = False
    try:
        from . import store
        if not store.ready():
            store.init()
        n, newest = store.stamp()
        if n and newest:
            age = (_dt.datetime.now(_dt.timezone.utc).date() - _dt.date.fromisoformat(str(newest)[:10])).days
            ok = age <= READY_MAX_AGE_D
    except Exception:  # noqa: BLE001 — not ready is the safe answer
        ok = False
    _ready_memo.update(at=now, ok=ok)
    return ok


# ── the live record: shadow log and grading (the Valorant pattern) ──────────
def _et_date(iso: str = None) -> str:
    try:
        from zoneinfo import ZoneInfo
        d = (_dt.datetime.fromisoformat(iso.replace("Z", "+00:00")) if iso else _dt.datetime.now(_dt.timezone.utc))
        return d.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    except Exception:  # noqa: BLE001
        return _dt.date.today().isoformat()


def run_shadow(books=None) -> dict:
    """Project every Dota 2 line the books post (lines.fetch_lines, through
    the books layer) with the path the Board uses — project(): the cached
    context, the same model and model.CALIB — and log it to dota2_shadow under
    MODEL_VERSION: the Dota 2 record, every market (live or not). A map-3
    line is priced as the Board prices it (a best-of-three unless told
    otherwise). Never posts, never raises. (Not scheduled by this package: the
    lead wires the job, as for Valorant in src/model_jobs.py.)"""
    rep = {"offers": 0, "projected": 0, "logged": 0, "unpriced": 0}
    try:
        from . import store
        from src.books.schema import player_key
        if not store.ready() and store.init() is None:
            return dict(rep, error="no store")
        offers, fetch_rep = lines.fetch_lines(books or lines.BOOKS)
        rep.update(books=fetch_rep, offers=len(offers))
        out = []
        for off in offers:
            pr = project(off.get("player"), off.get("market"), off.get("line"), team=off.get("team"),
                         opponent=off.get("opponent"))
            if not pr or pr.get("lean") is None:
                rep["unpriced"] += 1
                continue
            rep["projected"] += 1
            out.append({"slate_date": _et_date(off.get("start")), "book": off.get("book"), "player": off.get("player"),
                        "player_key": off.get("player_key") or player_key(off.get("player")),
                        "player_id": pr.get("player_id"), "team": off.get("team"), "opponent": off.get("opponent"),
                        "series_id": None, "start": off.get("start"), "market": off.get("market"), "line": pr["line"],
                        "mean": pr["projection_mean"], "p_over": pr["p_over"], "p_under": pr["p_under"],
                        "p_push": pr["p_push"], "lean": pr["lean"], "model_version": pr["model_version"],
                        "inputs": dict(pr.get("drivers") or {}, projection=pr["projection"],
                                       confidence=pr["confidence"], edge=pr["edge"])})
        rep["logged"] = store.log_shadow(out)
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("dota2 run_shadow failed: %s", str(exc)[:200])
        rep["error"] = str(exc)[:200]
    return rep


MATCH_BEFORE_H = 3.0          # a series may start up to 3 h before the book's listed start
MATCH_AFTER_H = 12.0          # ... or up to 12 h after it (delays, a day's earlier series overrunning)


def _ts(iso: str) -> float:
    return _dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()


def pick_series(games: list, slate_date: str, start: str = None):
    """The series a shadow row settles on, from the player's stored games
    around the slate: the series whose first game is nearest the book's listed
    start (within -MATCH_BEFORE_H / +MATCH_AFTER_H); without a start, the
    earliest series whose first game falls on the slate's ET date. Returns
    (series_id, {game_number: row}) or (None, None)."""
    by = defaultdict(dict)
    first = {}
    for g in games or []:
        sid, num = g.get("series_id"), g.get("game_number")
        if not sid or num is None or not g.get("date"):
            continue
        by[sid][num] = g
        if sid not in first or g["date"] < first[sid]:
            first[sid] = g["date"]
    if not by:
        return None, None
    if start:
        try:
            st = _ts(start)
        except ValueError:
            st = None
        if st is not None:
            cands = [(abs(_ts(t) - st), t, sid) for sid, t in first.items()
                     if -MATCH_BEFORE_H * 3600 <= _ts(t) - st <= MATCH_AFTER_H * 3600]
            if not cands:
                return None, None
            _, _, sid = min(cands)
            return sid, by[sid]
    same_day = sorted((t, sid) for sid, t in first.items() if _et_date(t) == slate_date)
    if not same_day:
        return None, None
    sid = same_day[0][1]
    return sid, by[sid]


def grade_pending(days_back: int = 10) -> dict:
    """Grade dota2_shadow rows from the store, from the lean's side:
      - maps 1-2 markets: games 1 + 2 of the series, once both are stored;
      - kills_m3: game 3's kills once stored; VOID once the series is stored
        complete without a game 3 (books void a map-3 line after a 2-0);
    a row whose series is not in the store yet, or whose game 3 / completeness
    is still unknown, stays PENDING for a later pass (the data job refreshes
    every 6 h). Rows older than days_back are left alone."""
    rep = {"checked": 0, "graded": 0, "void": 0, "unmatched": 0, "waiting": 0}
    try:
        from . import store
        if not store.ready() and store.init() is None:
            return {"error": "no store"}
        today = _dt.datetime.now(_dt.timezone.utc).date()
        series_rows = {}
        for r in store.shadow_rows(result="PENDING"):
            try:
                d = _dt.date.fromisoformat(r.get("slate_date") or "")
            except ValueError:
                continue
            mk = r.get("market")
            if d > today or (today - d).days > days_back or not r.get("player_id") or mk not in stats.MARKET_STAT:
                continue
            rep["checked"] += 1
            stat, nums = stats.MARKET_STAT[mk]
            lo = (d - _dt.timedelta(days=1)).isoformat()
            hi = (d + _dt.timedelta(days=2)).isoformat() + "T23:59:59Z"
            games = [g for g in store.player_games(account_id=r["player_id"], since=lo) if (g.get("date") or "") <= hi]
            sid, gs = pick_series(games, r.get("slate_date"), r.get("start"))
            if not sid:
                rep["unmatched"] += 1
                continue
            if nums == (3,):
                if 3 in gs and isinstance(gs[3].get(stat), (int, float)):
                    if store.grade_shadow(r["id"], float(gs[3][stat]), series_id=sid):
                        rep["graded"] += 1
                    continue
                if sid not in series_rows:
                    srow = store.rows("series", {"id": int(sid)})
                    series_rows[sid] = srow[0] if srow else {}
                s = series_rows[sid]
                if s.get("complete") and (s.get("games") or 0) < 3:
                    if store.grade_shadow(r["id"], None, void=True, series_id=sid):
                        rep["void"] += 1
                    continue
                rep["waiting"] += 1
                continue
            if all(n in gs and isinstance(gs[n].get(stat), (int, float)) for n in nums):
                if store.grade_shadow(r["id"], float(sum(gs[n][stat] for n in nums)), series_id=sid):
                    rep["graded"] += 1
            else:
                rep["waiting"] += 1
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("dota2 grade_pending failed: %s", str(exc)[:200])
        rep["error"] = str(exc)[:200]
    return rep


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
    rows = [("Position", POSITION_NAMES.get(d.get("position")) or _f(d.get("position"), 0)),
            (f"{name} per game on a win", _f(d.get("per_game_won"), 1)),
            (f"{name} per game on a loss", _f(d.get("per_game_lost"), 1)),
            ("Level vs his position", _f(d.get("level_vs_position"), 2, "x")),
            ("Team win chance per game", _pct(d.get("p_game"))),
            ("Chance of a map 3", _pct(d.get("p_decider")) if market != "kills_m3" else None),
            ("Expected length: win / loss",
             f"{_f(win_len, 0)} / {_f(loss_len, 0)} min" if win_len and loss_len else None),
            ("Team rating / opponent rating",
             f"{_f(d.get('team_elo'), 0)} / {_f(d.get('opp_elo'), 0)}" if d.get("team_elo") else None),
            ("Opponent", None if d.get("opponent_matched", True) else "not matched: an average tier 1-2 side"),
            ("Games in sample", _f(d.get("games_sample"), 0))]
    if market == "kills_m3":
        rows.insert(5, ("Map 3 priced as a decider (void if 2-0)", _pct(d.get("p_win_decider"))))
    return {k: v for k, v in rows if v not in (None, "")}
