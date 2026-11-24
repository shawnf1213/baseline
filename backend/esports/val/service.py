"""
Valorant — the shared model interface (docs/models/INTERFACE.md).

What the Board and the Projections tab call (through src/sportmodels.py):
`project`, `price_board`, `search`, `player_log`, `MARKETS`, `LIVE_MARKETS`,
`MODEL_VERSION`, `ready`, `display_drivers`. The numbers come from
esports/val/model.py with the inputs the walk-forward backtest
(esports/val/backtest.py) validated, computed the same way:
  - strength from a map Elo replayed over the stored maps (stats.EloBook),
    its logit scaled by tau, and the series-strength sd from the stored
    best-of-threes' sweeps — both refitted here from the store by the
    backtest's own functions;
  - the role kill rates (kills per won / lost round, by agent role) from the
    last 180 days of player-maps;
  - the player's level and role mix from his stored maps (the opponent and
    map factors are built but off: stats.OPP_GAMMA / USE_MAP_FACTOR);
  - the map-closeness sd, the NB dispersion, the shared frailty and the
    confidence calibration from the backtest (model.FIT / model.CALIB).

WIRING NOTE: src/sportmodels.py's REGISTRY names "esports.val.model"; THIS
module is the interface (as esports.cs2.service / esports.dota2.service are).

THE OPPONENT. A Board row names the opponent as the book prints it; it is
matched to a bo3 team (lines.team_id_for). Unmatched, it is priced as an
average active side (the mean rating of the teams with a map in the last 90
days) and the drivers say so.

Never raises into a caller (rule 2): no store, an unknown player, a thin or
stale sample — each is `{}`.
"""
from __future__ import annotations

import datetime as _dt
import logging
import threading
import time
from collections import defaultdict

from . import lines, model, stats

log = logging.getLogger("baseline.esports.val.service")

SPORT = "val"
MODEL_VERSION = model.MODEL_VERSION
MARKETS = {"kills_m12": "Kills Maps 1-2", "kills_m1": "Kills Map 1"}
# The markets members see: only those whose backtest passed
# (analysis/val_backtest/report.md, val-2026.11.24-v1). NONE YET — held for the
# lead's / operator's decision. Both markets beat the L10 average on MAE, the
# L10 lean on hit rate (by 4-14 points) and the L10 rate on Brier in every
# period at every proxy-line rule; the calibration slope split in the two
# small late periods (624 and ~760 rows, the off-season):
#   kills_m12  PASSES every period at the SEASON line; at the L10 line it fails
#              the slope in the earlier split (1.73) and the holdout (0.59),
#              at the blend line in the earlier split (1.49);
#   kills_m1   PASSES every period at the L10 line (the INTERFACE rule, the
#              CS2 precedent); fails the slope at the blend line in the
#              earlier split (0.79) and at the season line in the holdout (1.42).
# Neither passes at all three rules (the Dota 2 precedent for shipping).
LIVE_MARKETS: tuple = ()

SINCE_DAYS = 365
FIT_DAYS = 180
MIN_MAPS = 10                 # the backtest's population: 10+ prior maps
# No map in 150 days -> not priced. Not Dota's 60: Valorant's off-season runs
# ~3 months (11/24's Kickoff-qualifier board was mostly EMEA players last seen
# in July-September), and the backtest's population had no recency cut — its
# rows after a 60-120 / 120+ day gap did at least as well as the rest on the
# development period (report.md).
STALE_DAYS = 150
CTX_TTL = 600
READY_MAX_AGE_D = 10

_lock = threading.Lock()
_ctx = {"at": 0.0, "data": None}
_memo = {}
_ready_memo = {"at": 0.0, "ok": False}


def _iso(dt: _dt.datetime) -> str:
    return dt.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm(s):
    """bo3's '2026-11-24T14:38:23.000+00:00' -> '2026-11-24T14:38:23Z'."""
    if not s:
        return s
    try:
        return _iso(_dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")))
    except ValueError:
        return s


def _days_ago(days: float, now: _dt.datetime) -> str:
    return _iso(now - _dt.timedelta(days=days))


def build_context(pm: list, maps: list, matches: list, teams: dict, players: list,
                  now: _dt.datetime = None) -> dict:
    """Everything the model reads, from store rows (pure: tests call it on
    fixtures)."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    now_iso = _iso(now)
    mt = {}
    for m in matches or []:
        m = dict(m)
        m["start"] = _norm(m.get("start"))
        mt[m.get("id")] = m
    mp = []
    for g in maps or []:
        g = dict(g)
        g["begin_at"] = _norm(g.get("begin_at")) or (mt.get(g.get("match_id")) or {}).get("start")
        if g.get("begin_at"):
            mp.append(g)
    mp.sort(key=lambda g: (g["begin_at"], g.get("id") or 0))
    elo = stats.EloBook().feed(mp)
    lo_fit = _days_ago(FIT_DAYS, now)
    tau = stats.fit_tau(elo, lo_fit, now_iso)
    first = {}
    for g in mp:
        mid = g.get("match_id")
        if mid is not None and (mid not in first or g["begin_at"] < first[mid]):
            first[mid] = g["begin_at"]
    pairs = []
    for mid, m in mt.items():
        t0 = min([x for x in (m.get("start"), first.get(mid)) if x] or [""])
        if not t0 or t0 < lo_fit or m.get("bo_type") != 3:
            continue
        s1, s2 = m.get("team1_score"), m.get("team2_score")
        if s1 is None or s2 is None or max(s1, s2) != 2 or not m.get("team1_id") or not m.get("team2_id"):
            continue
        pairs.append((stats.p_map_elo(elo.at(m["team1_id"], t0), elo.at(m["team2_id"], t0), tau), s1 + s2 == 2))
    sigma_series = stats.fit_sweep_sigma(pairs)
    rows = []
    for r in pm or []:
        r = dict(r)
        r["date"] = _norm(r.get("date"))
        if r.get("date") and r.get("player_id") is not None and stats.usable(r):
            rows.append(r)
    rows.sort(key=lambda r: (r["date"], r.get("game_id") or 0), reverse=True)       # newest first
    rates = stats.role_rates([r for r in rows if r["date"] >= lo_fit])
    by_player = defaultdict(list)
    for r in rows:
        by_player[r["player_id"]].append(r)
    last_seen = {pid: rr[0]["date"] for pid, rr in by_player.items()}
    lo_pool, lo90 = _days_ago(60, now), _days_ago(90, now)
    pool = stats.active_pool([g for g in mp if g["begin_at"] >= lo_pool])
    team_maps = defaultdict(list)
    active = set()
    for g in mp:
        if g["begin_at"] >= lo90:
            for t in (g.get("team1_id"), g.get("team2_id")):
                if t:
                    team_maps[t].append({"map": g.get("map")})
                    active.add(t)
    mean_active = (sum(elo.at(t) for t in active) / len(active)) if active else stats.ELO_BASE
    return {"elo": elo, "tau": tau, "sigma_series": sigma_series, "rates": rates, "by_player": dict(by_player),
            "index": lines.build_index(players, last_seen), "teams": teams or {}, "pool": pool,
            "team_pools": {t: stats.team_map_pool(v, pool) for t, v in team_maps.items()}, "active": active,
            "mean_active": mean_active, "now": now_iso, "newest": mp[-1]["begin_at"] if mp else None,
            "names": {p["id"]: p.get("nickname") for p in players or [] if p.get("id") is not None}}


def context(force: bool = False):
    """The model's context from the store (None without one)."""
    with _lock:
        if not force and _ctx["data"] is not None and time.time() - _ctx["at"] < CTX_TTL:
            return _ctx["data"]
        try:
            from . import store
            if not store.ready() and store.init() is None:
                return None
            now = _dt.datetime.now(_dt.timezone.utc)
            since = _days_ago(SINCE_DAYS, now)
            pm = store.all_player_maps(since=since)
            if not pm:
                return None
            data = build_context(pm, store.rows("maps", since=since, date_col="begin_at"),
                                 store.rows("matches", since=since, date_col="start"), store.teams(),
                                 store.players(), now)
        except Exception as exc:  # noqa: BLE001 — rule 2
            log.warning("val service: context failed: %s", str(exc)[:200])
            return _ctx["data"]
        _ctx.update(at=time.time(), data=data)
        _memo.clear()
        return data


def _team_name(ctx: dict, tid):
    t = (ctx.get("teams") or {}).get(tid) or {}
    return t.get("name") or t.get("acronym")


def project_ctx(ctx: dict, player: str, market: str, line=None, *, team: str = None,
                opponent: str = None) -> dict:
    """The interface's projection against a given context. {} when it cannot
    price."""
    if market not in MARKETS or not ctx:
        return {}
    pl = lines.resolve(player, team, ctx["index"], ctx["teams"], now_iso=ctx.get("now"))
    if not pl:
        return {}
    rows = ctx["by_player"].get(pl["id"]) or []
    if len(rows) < MIN_MAPS:
        return {}
    now = _dt.datetime.fromisoformat(ctx["now"].replace("Z", "+00:00"))
    if rows[0]["date"] < _days_ago(STALE_DAYS, now):
        return {}
    rates = ctx["rates"]
    prof = stats.profile(rows, rates, ctx["elo"] if stats.OPP_GAMMA else None, stats.OPP_GAMMA)
    # his team: the book's, when it names a known bo3 team (an off-season
    # transfer must not price him on his old side's rating), else his newest map's
    tid = (lines.team_id_for(team, ctx["teams"], ctx.get("active")) if team else None) or prof.get("team_id")
    opp_id = lines.team_id_for(opponent, ctx["teams"], ctx.get("active")) if opponent else None
    elo = ctx["elo"]
    r_t = elo.at(tid)
    r_o = elo.at(opp_id) if opp_id else ctx["mean_active"]
    p = stats.p_map_elo(r_t, r_o, ctx["tau"])
    factor = stats.opponent_factor_elo(r_o, stats.ELO_BASE, stats.OPP_GAMMA) if stats.OPP_GAMMA else 1.0
    mapf = 1.0
    if stats.USE_MAP_FACTOR:
        pa = ctx["team_pools"].get(tid)
        pb = ctx["team_pools"].get(opp_id) if opp_id else None
        if pa and pb:
            mapf = stats.expected_map_factor(prof["map_factors"], stats.likely_maps(pa, pb, ctx["pool"]))
    at = float(line) if isinstance(line, (int, float)) and not isinstance(line, bool) else None
    pr = model.project(prof, market, at if at is not None else 0.5, rates=rates, p_map=p, factor=factor,
                       map_factor=mapf, sigma_series=ctx["sigma_series"])
    vals = stats.match_values(rows, market)[:20]
    out = {
        "sport": SPORT, "player": pl.get("nickname") or player, "player_id": pl["id"],
        "team": _team_name(ctx, tid) or team, "opponent": _team_name(ctx, opp_id) or opponent,
        "market": market, "market_label": MARKETS[market], "line": at,
        "projection": pr["projection"], "projection_mean": pr["mean"], "model_version": MODEL_VERSION,
        "drivers": dict(pr["inputs"], team_elo=round(r_t), opp_elo=round(r_o), opponent_matched=bool(opp_id),
                        tau=round(ctx["tau"], 3)),
        "games": [{"date": (v.get("date") or "")[:10], "opponent": _team_name(ctx, v.get("opponent_id")),
                   "value": v["value"]} for v in vals],
    }
    if at is not None:
        out.update(p_over=pr["p_over_settled"], p_under=round(1 - pr["p_over_settled"], 4),
                   p_push=pr["p_push"], lean=pr["lean"], confidence=pr["confidence"], edge=pr["edge"])
    return out


def project(player: str, market: str, line=None, *, team: str = None, opponent: str = None, start: str = None,
            **_ignored) -> dict:
    """The interface's projection for one Valorant player-market(-line)."""
    try:
        return project_ctx(context(), player, market, line, team=team, opponent=opponent)
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("val service: project failed for %s %s: %s", player, market, str(exc)[:200])
        return {}


def price_board(rows: list, budget_s: float = 20.0) -> dict:
    """{(player_key, market): ours} for the Board's Valorant rows."""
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
                "position": (pr.get("drivers") or {}).get("role")}
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("val service: price_board failed: %s", str(exc)[:200])
    return out


def search(query: str, limit: int = 20) -> list:
    try:
        ctx = context()
        if not ctx or not query:
            return []
        q = query.strip().lower()
        out = []
        for pid, rows in ctx["by_player"].items():
            if len(rows) < MIN_MAPS:
                continue
            nm = ctx["names"].get(pid) or next((r.get("nickname") for r in rows if r.get("nickname")), None)
            if nm and q in nm.lower():
                out.append({"name": nm, "id": pid, "team": _team_name(ctx, rows[0].get("team_id")),
                            "maps": len(rows)})
        out.sort(key=lambda p: (not p["name"].lower().startswith(q), -p["maps"]))
        return out[:limit]
    except Exception:  # noqa: BLE001
        return []


def player_log(player: str, n: int = 20) -> list:
    """Per match, newest first: map-1 and maps-1-2 kills, the agents played."""
    try:
        ctx = context()
        if not ctx:
            return []
        pl = lines.resolve(player, None, ctx["index"], ctx["teams"], now_iso=ctx.get("now"))
        if not pl:
            return []
        rows = ctx["by_player"].get(pl["id"]) or []
        by = defaultdict(dict)
        for r in rows:
            if r.get("match_id") is not None and r.get("number") is not None:
                by[r["match_id"]][r["number"]] = r
        from .client import AGENTS
        out = []
        for mid, gs in by.items():
            first = min(gs.values(), key=lambda r: r.get("date") or "")
            out.append({"date": (first.get("date") or "")[:10], "opponent": _team_name(ctx, first.get("opponent_id")),
                        "kills_map1": gs[1]["kills"] if 1 in gs else None,
                        "kills_maps12": (gs[1]["kills"] + gs[2]["kills"]) if (1 in gs and 2 in gs) else None,
                        "kills": sum(r["kills"] for r in gs.values()), "maps": len(gs),
                        "agents": [AGENTS.get(gs[k].get("agent_id"), str(gs[k].get("agent_id"))) for k in sorted(gs)]})
        out.sort(key=lambda x: x["date"], reverse=True)
        return out[:n]
    except Exception:  # noqa: BLE001
        return []


def ready() -> bool:
    """Shown only while the store's newest map with player rows is at most
    READY_MAX_AGE_D days old (a stalled data job hides the sport instead of
    showing stale numbers — FREEZE_LOG 109)."""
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


def _et_date(iso: str = None) -> str:
    try:
        from zoneinfo import ZoneInfo
        d = (_dt.datetime.fromisoformat(iso.replace("Z", "+00:00")) if iso else _dt.datetime.now(_dt.timezone.utc))
        return d.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    except Exception:  # noqa: BLE001
        return _dt.date.today().isoformat()


def run_shadow(books=None) -> dict:
    """Project every Valorant line the books post (lines.fetch_lines) with
    the path the Board uses and log it to val_shadow — the Valorant record,
    every market, per model version. Never posts, never raises. (Not
    scheduled by this package: the lead wires the job.)"""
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
                        "start": off.get("start"), "market": off.get("market"), "line": pr["line"],
                        "mean": pr["projection_mean"], "p_over": pr["p_over"], "p_under": pr["p_under"],
                        "p_push": pr["p_push"], "lean": pr["lean"], "model_version": pr["model_version"],
                        "inputs": dict(pr.get("drivers") or {}, projection=pr["projection"],
                                       confidence=pr["confidence"], edge=pr["edge"])})
        rep["logged"] = store.log_shadow(out)
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("val run_shadow failed: %s", str(exc)[:200])
        rep["error"] = str(exc)[:200]
    return rep


def grade_pending(days_back: int = 10) -> dict:
    """Grade val_shadow rows from the store: the player's map-1 / maps-1-2
    kills on the slate's match, from the lean's side."""
    rep = {"checked": 0, "graded": 0}
    try:
        from . import store
        if not store.ready() and store.init() is None:
            return {"error": "no store"}
        today = _dt.datetime.now(_dt.timezone.utc).date()
        for r in store.shadow_rows(result="PENDING"):
            try:
                d = _dt.date.fromisoformat(r.get("slate_date") or "")
            except ValueError:
                continue
            if d >= today or (today - d).days > days_back or not r.get("player_id"):
                continue
            rep["checked"] += 1
            lo, hi = (d - _dt.timedelta(days=1)).isoformat(), (d + _dt.timedelta(days=2)).isoformat()
            rows = [x for x in store.player_maps(player_id=r["player_id"]) if lo <= (x.get("date") or "")[:10] <= hi]
            vals = stats.match_values(rows, r.get("market")) if r.get("market") in stats.MARKET_STAT else []
            if vals and store.grade_shadow(r["id"], float(vals[-1]["value"])):     # the earliest match in the window
                rep["graded"] += 1
    except Exception as exc:  # noqa: BLE001
        rep["error"] = str(exc)[:200]
    return rep


def _f(v, nd=2, unit=""):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return f"{round(float(v), nd):g}{unit}"
    return str(v)


def _pct(v):
    return f"{round(100 * float(v), 1):g}%" if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def display_drivers(market: str, d: dict) -> dict:
    """The short, labelled list members see as "What the model used"
    (src/sportmodels.py); the full set stays under drivers_raw."""
    d = d or {}
    mix = d.get("role_mix") or {}
    mix_s = ", ".join(f"{k} {round(100 * v)}%" for k, v in mix.items() if v >= 0.1) if isinstance(mix, dict) else None
    rows = [("Role (recent agents)", mix_s or d.get("role")),
            ("Level vs his role", _f(d.get("level"), 2, "x")),
            ("Kills per round won / lost",
             f"{_f(d.get('kills_per_won_round'), 2)} / {_f(d.get('kills_per_lost_round'), 2)}"
             if d.get("kills_per_won_round") is not None else None),
            ("Kills per map: win / loss",
             f"{_f(d.get('kills_map_win'), 1)} / {_f(d.get('kills_map_loss'), 1)}"
             if d.get("kills_map_win") is not None else None),
            ("Team win chance per map", _pct(d.get("p_map"))),
            ("Expected rounds per map", _f(d.get("exp_rounds_map"), 1)),
            ("Opponent factor", _f(d.get("opp_factor"), 3) if stats.OPP_GAMMA else None),     # off: shown only when on
            ("Map pool factor", _f(d.get("map_factor"), 3) if stats.USE_MAP_FACTOR else None),
            ("Team rating / opponent rating",
             f"{_f(d.get('team_elo'), 0)} / {_f(d.get('opp_elo'), 0)}" if d.get("team_elo") is not None else None),
            ("Opponent", None if d.get("opponent_matched", True) else "not matched: an average active side"),
            ("ACS (last 20 maps)", _f(d.get("acs"), 0)),
            ("Maps in sample", _f(d.get("maps_sample"), 0))]
    return {k: v for k, v in rows if v not in (None, "")}
