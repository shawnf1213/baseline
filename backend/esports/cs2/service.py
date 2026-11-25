"""
CS2 — the shared model interface (docs/models/INTERFACE.md; FREEZE_LOG 107).

What the Board and the Projections tab call (through src/sportmodels.py):
`project`, `price_board`, `search`, `player_log`, `MARKETS`, `LIVE_MARKETS`,
`MODEL_VERSION`. The numbers come from esports/cs2/model.py — the scenario
mixture over map scorelines (rule 5) — with the inputs the walk-forward
backtest (esports/cs2/backtest.py) validated:
  - strength from a map Elo replayed over the stored maps (stats.EloBook),
    never bo3's rank, so production prices with what the backtest measured;
  - the player's rates from his stored maps (180 days), the league reference
    rates, his team's and the opponent's map pools for the likely maps.

ONE CONTEXT, REFRESHED EVERY CTX_TTL. Reading the store and replaying the Elo
takes a few seconds; the store itself only changes when the esports job's
backfill runs (every 6 h), so the context is rebuilt at most every 10 minutes
and every Board / Projections call in between reads it.

Never raises into a caller (rule 2): no store, an unknown player, a thin
sample — each is `{}`.
"""
from __future__ import annotations

import datetime as _dt
import logging
import os
import threading
import time
from collections import defaultdict

from . import lines, model, stats

log = logging.getLogger("baseline.esports.cs2.service")

SPORT = "cs2"
# The structure production prices with: "v2" (cs2-2026.11.25-v2) since the
# operator's 2026-11-24 word "cs2 should be on the best performing version"
# (FREEZE_LOG 117): v2 beats v1 on error, Brier and log loss in all 36
# backtest cells and on hit rate in 31 (analysis/cs2_backtest/report.md),
# though under the strict bar it misses one Kills Map 1 cell by 0.002.
# CS2_STRUCTURE=v1 restores cs2-2026.11.24-v1. The other structure keeps
# being logged in shadow (esports/jobs.py), and the record is kept per model
# version, so the two are never pooled.
STRUCTURE = (os.getenv("CS2_STRUCTURE") or "v2").strip().lower()
if STRUCTURE not in ("v1", "v2"):
    STRUCTURE = "v2"
MODEL_VERSION = model.V2_MODEL_VERSION if STRUCTURE == "v2" else model.V1_MODEL_VERSION
MARKETS = {"kills_m1": "Kills Map 1", "kills_m12": "Kills Maps 1-2",
           "hs_m1": "Headshots Map 1", "hs_m12": "Headshots Maps 1-2"}
# The markets whose backtest passed (FREEZE_LOG 108): Kills Map 1 and
# Headshots Map 1. Maps 1-2 beat the L10 baselines on hit rate and error too,
# but their calibration did not hold out of sample. The structural fix (v2:
# series strength, map closeness and shared form draws over won / lost round
# rates, 11/25) passes them at the L10 line (and Kills Maps 1-2 at the blend
# line) but not at all three line rules under the strict bar — still held
# (analysis/cs2_backtest/report.md).
LIVE_MARKETS: tuple = ("kills_m1", "hs_m1")

SINCE_DAYS = 180
POOL_DAYS = 60
MIN_MAPS = 10                 # the backtest's population: 10+ stored maps
CTX_TTL = 600

_lock = threading.Lock()
_ctx = {"at": 0.0, "data": None}
_memo = {}


def _iso_days_ago(days: float) -> str:
    return (_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def context(force: bool = False):
    """Everything the model reads, built from the store (None without one)."""
    with _lock:
        if not force and _ctx["data"] is not None and time.time() - _ctx["at"] < CTX_TTL:
            return _ctx["data"]
        try:
            from . import store
            if not store.ready() and store.init() is None:
                return None
            since = _iso_days_ago(SINCE_DAYS)
            allr = sorted(store.all_player_maps(since=since), key=lambda r: r.get("date") or "")
            if not allr:
                return None
            maps = store.rows("maps", since=since, date_col="begin_at")
            recent = [g for g in maps if (g.get("begin_at") or "") >= _iso_days_ago(POOL_DAYS)]
            by_player = defaultdict(list)
            for r in allr:
                by_player[r.get("player_id")].append(r)
            teams = store.teams()
            data = {"refs": stats.league_refs(allr), "elo": stats.EloBook().feed(maps),
                    "pool": stats.active_pool(recent), "totals": stats.team_game_totals(allr),
                    "by_player": dict(by_player), "teams": teams,
                    "index": lines.build_index(store.players()), "team_pools": {}}
            data.update(strength_fit(maps, store.rows("matches", since=since, date_col="start"), data["elo"]))
        except Exception as exc:  # noqa: BLE001 — rule 2
            log.warning("cs2 service: context failed: %s", str(exc)[:200])
            return _ctx["data"]
        _ctx.update(at=time.time(), data=data)
        _memo.clear()
        return data


def strength_fit(maps: list, matches: list, elo, now: _dt.datetime = None) -> dict:
    """v2's strength constants refitted from the store by the backtest's own
    functions (the Valorant pattern): the Elo temperature tau and the series
    strength sd from the stored best-of-threes' sweeps, both over the
    trailing 180 days. The map closeness sd, the dispersion and the frailty
    come from model.FIT (the backtest's last refit). Times are read in the
    store's own format, the one `elo` was fed with (a mixed format would let a
    map's own result into its prior rating). Never raises."""
    out = {"tau": model.FIT["tau"], "sigma_series": model.FIT["sigma_series"]}
    try:
        now = now or _dt.datetime.now(_dt.timezone.utc)
        hi = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        lo = (now - _dt.timedelta(days=180)).strftime("%Y-%m-%dT%H:%M:%SZ")
        mp = [g for g in maps or [] if g.get("begin_at")]
        log_rows = stats.elo_log(mp, elo)
        tau = stats.fit_tau(log_rows, lo, hi, elo=elo)
        first = {}
        for g in mp:
            mid = g.get("match_id")
            if mid is not None and (mid not in first or g["begin_at"] < first[mid]):
                first[mid] = g["begin_at"]
        pairs = []
        for m in matches or []:
            try:
                bo, s1, s2 = int(float(m.get("bo_type") or 0)), m.get("team1_score"), m.get("team2_score")
                if bo != 3 or s1 is None or s2 is None:
                    continue
                s1, s2 = int(float(s1)), int(float(s2))
            except (TypeError, ValueError):
                continue
            t0 = min([x for x in (m.get("start"), first.get(m.get("id"))) if x] or [""])
            if not t0 or not (lo <= t0 < hi) or max(s1, s2) != 2 or not m.get("team1_id") or not m.get("team2_id"):
                continue
            pairs.append((stats.p_map_tau(elo.at(m["team1_id"], t0), elo.at(m["team2_id"], t0), tau), s1 + s2 == 2))
        ss = stats.fit_sweep_sigma(pairs)
        out.update(tau=tau, sigma_series=ss if ss else model.FIT["sigma_series"], sweep_n=len(pairs))
    except Exception as exc:  # noqa: BLE001 — rule 2: FIT's values stand
        log.warning("cs2 service: strength fit failed: %s", str(exc)[:200])
    return out


def _team_pool(ctx: dict, team_id):
    if team_id is None:
        return None
    tp = ctx["team_pools"]
    if team_id not in tp:
        try:
            from . import store
            tp[team_id] = stats.team_map_pool(store.team_maps(team_id, since=_iso_days_ago(90)), ctx["pool"])
        except Exception:  # noqa: BLE001
            tp[team_id] = None
    return tp[team_id]


def _team_name(ctx: dict, tid):
    t = (ctx.get("teams") or {}).get(tid) or {}
    return t.get("name") or t.get("acronym")


def project(player: str, market: str, line=None, *, team: str = None, opponent: str = None, start: str = None,
            structure: str = None, **_ignored) -> dict:
    """The interface's projection for one CS2 player-market(-line). {} when it
    cannot price. `structure` overrides STRUCTURE (the dark v2's shadow log)."""
    try:
        if market not in MARKETS:
            return {}
        ctx = context()
        if not ctx:
            return {}
        pl = lines.resolve(player, team, ctx["index"], ctx["teams"])
        if not pl:
            return {}
        prow = ctx["by_player"].get(pl["id"]) or []
        if len(prow) < MIN_MAPS:
            return {}
        st = (structure or STRUCTURE)
        prof = stats.player_profile(prow, prow, ctx["teams"], ctx["refs"], totals=ctx["totals"], elo=ctx["elo"])
        tid = prof.get("team_id")
        opp_id = lines.team_id_for(opponent, ctx["teams"]) if opponent else None
        r_t, r_o = ctx["elo"].at(tid), ctx["elo"].at(opp_id)
        pa, pb = _team_pool(ctx, tid), _team_pool(ctx, opp_id)
        mp = stats.likely_maps(pa, pb, ctx["pool"]) if (pa and pb) else None
        at = float(line) if isinstance(line, (int, float)) else None
        if st == "v2":
            # what the v2 backtest validated: the tau-scaled map chance, no
            # per-round opponent penalty (the scoreline prices the opponent),
            # the series sd refitted from the store, the rest from model.FIT
            tau = ctx.get("tau", model.FIT["tau"])
            p_map = stats.p_map_tau(r_t, r_o, tau)
            opp_f = (stats.opponent_factor_elo(r_o, prof.get("ref_elo") or stats.ELO_BASE, model.OPP_GAMMA_V2)
                     if model.OPP_GAMMA_V2 else 1.0)
            pr = model.project(prof, market, at if at is not None else 0.5, refs=ctx["refs"], map_probs=mp,
                               p_map=p_map, opp_factor=opp_f, structure="v2",
                               sigma_series=ctx.get("sigma_series", model.FIT["sigma_series"]))
            version = model.V2_MODEL_VERSION
            extra = {"tau": round(tau, 3)}
        else:
            p_map = stats.p_map_elo(r_t, r_o)
            opp_f = stats.opponent_factor_elo(r_o, prof.get("ref_elo") or stats.ELO_BASE)
            pr = model.project(prof, market, at if at is not None else 0.5, refs=ctx["refs"], map_probs=mp,
                               p_map=p_map, opp_factor=opp_f, structure="v1")
            version = model.V1_MODEL_VERSION
            extra = {}
        vals = stats.match_values(prow, market)[:20]
        out = {
            "sport": SPORT, "player": pl.get("nickname") or player, "player_id": pl["id"],
            "team": _team_name(ctx, tid), "opponent": _team_name(ctx, opp_id) or opponent,
            "market": market, "market_label": MARKETS[market], "line": at,
            "projection": pr["projection"], "projection_mean": pr["mean"], "model_version": version,
            "drivers": dict(pr["inputs"], opp_elo=round(r_o), team_elo=round(r_t),
                            ref_elo=round(prof.get("ref_elo") or stats.ELO_BASE), **extra),
            "games": [{"date": (v.get("date") or "")[:10], "opponent": _team_name(ctx, v.get("opponent_id")),
                       "value": v["value"]} for v in vals],
        }
        if at is not None:
            out.update(p_over=pr["p_over_settled"], p_under=round(1 - pr["p_over_settled"], 4),
                       p_push=pr["p_push"], lean=pr["lean"], confidence=pr["confidence"], edge=pr["edge"])
        return out
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("cs2 service: project failed for %s %s: %s", player, market, str(exc)[:200])
        return {}


def price_board(rows: list, budget_s: float = 20.0) -> dict:
    """{(player_key, market): ours} for the Board's CS2 rows."""
    out = {}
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
            "prop": MARKETS[mk], "tipoff": g.get("start"), "book": None, "position": None}
    return out


def search(query: str, limit: int = 20) -> list:
    ctx = context()
    if not ctx or not query:
        return []
    q = query.strip().lower()
    out = []
    for pid, rows in ctx["by_player"].items():
        if len(rows) < MIN_MAPS:
            continue
        nick = next((r.get("nickname") for r in reversed(rows) if r.get("nickname")), None)
        if nick and q in nick.lower():
            out.append({"name": nick, "id": pid, "team": _team_name(ctx, rows[-1].get("team_id")),
                        "maps": len(rows)})
    out.sort(key=lambda p: (not p["name"].lower().startswith(q), -p["maps"]))
    return out[:limit]


def _f(v, nd=2, unit=""):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return f"{round(float(v), nd):g}{unit}"
    return str(v)


def _pct(v):
    return f"{round(100 * float(v), 1):g}%" if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def display_drivers_v2(market: str, d: dict) -> dict:
    """v2's short, labelled list for "What the model used" (the Dota 2 /
    Valorant pattern; the full set stays under drivers_raw). v1 drivers pass
    through unchanged. Exposed as `display_drivers` only while STRUCTURE is
    "v2", so the live v1 output is untouched."""
    d = d or {}
    if "kills_per_won_round" not in d:
        return d
    rows = [("Role", d.get("role")),
            ("Kills per round (with form)", _f(d.get("kpr_eff"), 3)),
            ("Kills per round won / lost",
             f"{_f(d.get('kills_per_won_round'), 2)} / {_f(d.get('kills_per_lost_round'), 2)}"),
            ("Kills per map: win / loss",
             f"{_f(d.get('kills_map_win'), 1)} / {_f(d.get('kills_map_loss'), 1)}"
             if d.get("kills_map_win") is not None else None),
            ("Team win chance per map", _pct(d.get("p_map"))),
            ("Expected rounds per map", _f(d.get("exp_rounds_map"), 1)),
            ("Headshot %", _pct(d.get("hs_pct")) if str(market).startswith("hs_") else None),
            ("Team rating / opponent rating",
             f"{_f(d.get('team_elo'), 0)} / {_f(d.get('opp_elo'), 0)}" if d.get("team_elo") is not None else None),
            ("Maps in sample", _f(d.get("maps_sample"), 0))]
    return {k: v for k, v in rows if v not in (None, "")}


if STRUCTURE == "v2":
    display_drivers = display_drivers_v2


def player_log(player: str, n: int = 20) -> list:
    ctx = context()
    if not ctx:
        return []
    pl = lines.resolve(player, None, ctx["index"], ctx["teams"])
    if not pl:
        return []
    rows = ctx["by_player"].get(pl["id"]) or []
    by = defaultdict(lambda: {"kills": 0, "headshots": 0, "maps": 0})
    meta = {}
    for r in rows:
        m = by[r.get("match_id")]
        m["kills"] += r.get("kills") or 0
        m["headshots"] += r.get("headshots") or 0
        m["maps"] += 1
        meta.setdefault(r.get("match_id"), (r.get("date") or "", r.get("opponent_id")))
    out = [{"date": meta[mid][0][:10], "opponent": _team_name(ctx, meta[mid][1]), **v}
           for mid, v in by.items()]
    out.sort(key=lambda x: x["date"], reverse=True)
    return out[:n]
