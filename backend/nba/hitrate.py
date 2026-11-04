"""
NBA hit rates — every game this season and last against tonight's line, the
matchup grade, and the opponent's defensive context (operator 2026-11-03: the
L10 hit-rate list, the player graph and its filter bar).

WHAT A GAME IS. A regular-season box score with minutes > 0, this season and
last (queries._frames, the frames client.load already holds — the preseason is
never mixed in). A zero-minute row is a player who dressed and never played:
the grader calls that a VOID (recap._played), so it is not a red segment here.
Combos are summed from their parts exactly as recap.RESULT_COL grades them, so
"cleared" means what a graded result means.

THE MATCHUP GRADE comes from the position-defence fit the projection already
prices on (nba/matchup.py, FREEZE_LOG 78, key `position_defence`): for each
opponent, what it allowed to players of HIS position (G/F/C) against those
players' own expected output, this season blended with last (P = T x D in
matchup's terms; T alone when his position is unknown). The prop's stats are
weighted by his own last-10 output (fantasy by its 1 / 1.2 / 1.5 scoring
weights, as matchup.adjust does), the thirty opponents ranked on it — 1 = the
toughest — and the rank lettered in fifths (core.hitrate.grade_for_rank). It
is labelled "matchup" everywhere. It is a reading of the defence, not a pick,
and it is not the projection's adjustment (that is clamped to ±5% and carries
a fitted beta).

THE CONTEXT CHIPS are the same tables the prop page's defence panel prints
(/api/nba/matchup): the position-defence rank above, the team-level allowed
per 100 possessions (ratings.defense_table, the projection's team-level term),
pace, and the shot-type defence for points and threes. Rank 1 always allows
the least.

Read-only and local: nothing here fetches beyond what those modules already
do, and nothing writes. Rule 2: never raises; [] / None when there is no data.
"""

import logging
import sys
import time

from core import hitrate as H

log = logging.getLogger("baseline.nba.hitrate")

SEASONS = 2
INDEX_TTL = 1800           # seconds; the logs themselves refresh on client.TTL_CURRENT
STATS = ("pts", "reb", "ast", "fg3m")
STAT_SHORT = {"pts": "PTS", "reb": "REB", "ast": "AST", "fg3m": "3PM",
              "nba_fantasy_pts": "FS", "pra": "PRA", "pr": "PR", "pa": "PA", "ra": "RA"}
_COLS = ("_key", "player_name", "team_abbreviation", "game_id", "game_date", "matchup",
         "wl", "min", "pts", "reb", "ast", "fg3m", "nba_fantasy_pts", "season_year")

_memo = {"at": 0.0, "idx": {}}


def season_label(s) -> str:
    """'2026-27' -> '26/27' (the prop page's own label)."""
    s = str(s or "")
    return f"{s[2:4]}/{s[-2:]}" if len(s) >= 7 else s


def _short_date(iso: str) -> str:
    try:
        _, m, d = str(iso)[:10].split("-")
        return f"{int(m)}/{int(d)}"
    except Exception:  # noqa: BLE001
        return ""


def _index() -> dict:
    """{name key: [game, ...] newest first} over the seasons held. Rebuilt at
    most every INDEX_TTL seconds; an empty result is never kept."""
    if _memo["idx"] and (time.time() - _memo["at"]) < INDEX_TTL:
        return _memo["idx"]
    try:
        import pandas as pd
        from . import client as _c, queries as _q
        frames = _q._frames("player_game_logs", SEASONS)
        parts = []
        for df in frames or []:
            if df is None or not len(df) or "player_name" not in df.columns:
                continue
            d = df[[c for c in _COLS if c in df.columns]].copy()
            if "_key" not in d.columns:
                d["_key"] = d["player_name"].map(_c._norm_name)
            parts.append(d)
        if not parts:
            return {}
        d = pd.concat(parts, ignore_index=True)
        d["min"] = pd.to_numeric(d["min"], errors="coerce")
        d = d[d["min"].fillna(0) > 0]
        d = d.sort_values(["game_date", "game_id"], ascending=False)
        idx = {}
        # Interned: thirty thousand games share a few hundred dates, thirty
        # opponents and two seasons, so the index holds each string once.
        intern = sys.intern
        for r in d.to_dict("records"):
            opp = _q._matchup_opponent(r.get("matchup"))
            g = {"date": intern(str(r.get("game_date") or "")[:10]),
                 "opponent": intern(_c.normalize_team(opp)) if opp else "",
                 "home": _q._matchup_home(r.get("matchup")),
                 "season": intern(str(r.get("season_year") or "")),
                 "wl": intern(str(r.get("wl") or "")), "min": round(float(r["min"]), 1)}
            for c in (*STATS, "nba_fantasy_pts"):
                g[c] = H.num(r.get(c))
            idx.setdefault(r.get("_key") or "", []).append(g)
        idx.pop("", None)
        _memo.update(at=time.time(), idx=idx)
        return idx
    except Exception:  # noqa: BLE001 — Rule 2
        log.exception("nba hitrate index failed")
        return {}


def _raw(player: str) -> list:
    from . import client as _c
    return list(_index().get(_c._norm_name(player or "")) or [])


def value_of(g: dict, prop: str):
    """The prop's value in one game — the resolver's columns, summed."""
    from .recap import RESULT_COL
    cols = RESULT_COL.get(prop)
    if not cols:
        return None
    vals = [H.num(g.get(c)) for c in cols]
    if any(v is None for v in vals):
        return None
    return round(sum(vals), 1)


def prop_games(raw: list, prop: str, line=None) -> list:
    """Every game with a value for `prop`, newest first, each with hit vs line."""
    out = []
    for g in raw or []:
        v = value_of(g, prop)
        if v is None:
            continue
        out.append({"date": g["date"], "label": _short_date(g["date"]), "opponent": g["opponent"],
                    "home": g["home"], "season": g["season"], "wl": g["wl"],
                    "min": g["min"], "value": v, "hit": H.hit_of(v, line)})
    return out


# ── THE MATCHUP ──────────────────────────────────────────────────────────────
def _pos_table() -> dict:
    """matchup.py's position-defence tables (T, D, n), {} when unbuilt."""
    try:
        from . import matchup as _m, client as _c
        t = _m._table(_c.current_season()) or {}
        return t if t.get("T") else {}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba hitrate: position-defence tables unavailable: %s", str(exc)[:160])
        return {}


def _position(player: str, position: str = None) -> str:
    try:
        from . import matchup as _m
        return _m.position_for(player, position) or ""
    except Exception:  # noqa: BLE001
        return ""


def weights(prop: str, raw: list) -> dict:
    """The prop's stats, weighted by his own last-10 per-game output."""
    from .recap import RESULT_COL
    from .matchup import FS_WEIGHTS
    if prop == "nba_fantasy_pts":
        parts, base = ("pts", "reb", "ast"), FS_WEIGHTS
    else:
        parts, base = tuple(c for c in (RESULT_COL.get(prop) or ()) if c in STATS), {}
    if not parts:
        return {}
    if len(parts) == 1:
        return {parts[0]: 1.0}
    recent = (raw or [])[:10]
    out = {}
    for s in parts:
        avg = H.mean([g.get(s) for g in recent])
        out[s] = float(base.get(s, 1.0)) * (avg if avg and avg > 0 else 1.0)
    return out


def _allowed_ratio(t: dict, opp: str, group: str, w: dict):
    T = (t.get("T") or {}).get(opp) or {}
    if not T or not w:
        return None
    D = (((t.get("D") or {}).get(opp) or {}).get(group) or {}) if group else {}
    den = sum(w.values())
    if den <= 0:
        return None
    return sum(w[s] * float(T.get(s, 1.0)) * float(D.get(s, 1.0)) for s in w) / den


def matchup_grade(player: str, prop: str, opponent: str, position: str = None,
                  raw: list = None, table: dict = None) -> dict:
    """{label, grade, rank, of, ratio, position, basis} — see the module
    docstring. grade None (with a basis saying why) when it cannot be read."""
    from . import client as _c
    out = {"label": "matchup", "grade": None, "rank": None, "of": None, "ratio": None,
           "position": None, "basis": ""}
    try:
        opp = _c.normalize_team(opponent or "")
        if not opp:
            out["basis"] = "no opponent"
            return out
        t = table if table is not None else _pos_table()
        if not t:
            out["basis"] = "position-defence tables not built yet"
            return out
        raw = raw if raw is not None else _raw(player)
        w = weights(prop, raw)
        if not w:
            out["basis"] = "no defensive measure for this prop"
            return out
        g = _position(player, position)
        ratios = {o: _allowed_ratio(t, o, g, w) for o in (t.get("T") or {})}
        ranks = H.rank_map(ratios, tough_low=True)
        if opp not in ranks:
            out["basis"] = f"no defensive read for {opp}"
            return out
        rank, of, r = ranks[opp], len(ranks), ratios[opp]
        who = f"{g}s" if g else "everyone"
        lbl = STAT_SHORT.get(prop, prop)
        out.update(grade=H.grade_for_rank(rank, of), rank=rank, of=of, ratio=round(r, 4),
                   position=g or None,
                   basis=(f"{opp} allowed {(r - 1) * 100:+.1f}% vs expectation to {who} on "
                          f"{lbl} ({(t.get('n') or {}).get(opp, 0)} games this season, blended "
                          f"with last) — #{rank} of {of}, 1 = toughest"))
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba hitrate: matchup grade failed for %s: %s", player, str(exc)[:160])
        out["basis"] = "error"
        return out


def _ordinal(n: int) -> str:
    t = n % 100
    if 11 <= t <= 13:
        return f"{n}th"
    return f"{n}{({1: 'st', 2: 'nd', 3: 'rd'}).get(n % 10, 'th')}"


def _parts(prop: str) -> dict:
    """The prop's box-score stats as team-table weights: 1 each for a single
    stat or a combo (so PRA reads as points + rebounds + assists allowed), the
    1 / 1.2 / 1.5 scoring weights for fantasy (its pts/reb/ast part)."""
    from .recap import RESULT_COL
    from .matchup import FS_WEIGHTS
    if prop == "nba_fantasy_pts":
        return dict(FS_WEIGHTS)
    return {s: 1.0 for s in (RESULT_COL.get(prop) or ()) if s in STATS}


def context(player: str, prop: str, opponent: str, position: str = None,
            raw: list = None, table: dict = None, grade: dict = None) -> list:
    """The opponent's defence on this prop, as chips (core.hitrate.chip):
    the grade's position-defence rank, the team-level allowed per 100
    possessions, pace, and the shot-type defence for points and threes."""
    from . import client as _c, ratings as _r
    chips = []
    try:
        opp = _c.normalize_team(opponent or "")
        parts = _parts(prop)
        if not opp or not parts:
            return []
        lbl = STAT_SHORT.get(prop, prop)
        mu = grade if grade is not None else matchup_grade(player, prop, opp, position, raw, table)
        if mu.get("rank"):
            who = mu.get("position") or ""
            chips.append(H.chip("pos_def", f"Def vs {who} · {lbl}" if who else f"Def (all) · {lbl}",
                                mu["rank"], mu["of"],
                                value=(f"{(mu['ratio'] - 1) * 100:+.1f}% vs norm"
                                       if isinstance(mu.get("ratio"), float) else None),
                                note=mu.get("basis")))
        dt = _r.defense_table() or {}
        teams = {k: v for k, v in dt.items() if not str(k).startswith("_") and isinstance(v, dict)}
        row = teams.get(opp)
        if not row:
            return chips
        # Team level, per 100 possessions — the projection's team-level term.
        per100 = {}
        for tm, v in teams.items():
            vals = [H.num(v.get(f"{s}_allowed_p100")) for s in parts]
            if all(x is not None for x in vals):
                per100[tm] = sum(parts[s] * x for s, x in zip(parts, vals))
        ranks = H.rank_map(per100, tough_low=True)
        if opp in ranks:
            chips.append(H.chip("team_def", f"Team def · {lbl}", ranks[opp], len(ranks),
                                value=f"{per100[opp]:.1f} per 100",
                                note="allowed per 100 possessions, every position"))
        # Pace: rank 1 is the slowest, which is the toughest for an over.
        pr = row.get("pace_rank")
        if isinstance(pr, int):
            of = len(teams)
            word = f"{_ordinal(of + 1 - pr)} fastest" if pr > of / 2 else f"{_ordinal(pr)} slowest"
            chips.append(H.chip("pace", "Pace", pr, of, value=word,
                                note=f"{float(row.get('pace') or 0):.1f} possessions a game"))
        shots = []
        if "pts" in parts:
            shots += [("p2", "2P% allowed", "fg2pct_allowed"), ("fta", "FTA allowed", "fta_allowed_p100")]
        if "fg3m" in parts:
            shots += [("fg3a", "3PA allowed", "fg3a_allowed_p100")]
        for key, name, field in shots:
            rk = row.get(f"{field}_rank")
            if not isinstance(rk, int):
                continue
            v = H.num(row.get(field))
            chips.append(H.chip(key, name, rk, len(teams),
                                value=(None if v is None else f"{v * 100:.1f}%" if key == "p2"
                                       else f"{v:.1f} per 100")))
        return chips
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba hitrate: context failed for %s: %s", player, str(exc)[:160])
        return chips


# ── ONE PLAYER, ONE PROP ─────────────────────────────────────────────────────
def player_hitrate(player: str, prop: str, line=None, n: int = H.DEFAULT_N,
                   opponent: str = None, position: str = None) -> dict:
    """Every game we hold for the graph (newest first) plus the L{n} read,
    the season average, the "full minutes" floor, the meetings with tonight's
    opponent, the matchup grade and the context chips."""
    from . import client as _c
    from .props import PROP_LABEL, SUPPORTED
    n = H.clamp_n(n)
    ln = H.num(line)
    opp = _c.normalize_team(opponent or "") if opponent else ""
    cur = _c.season_str(_c.current_season())
    base = {"sport": "nba", "player": player, "prop": prop,
            "prop_label": PROP_LABEL.get(prop, prop), "line": ln, "opponent": opp or None,
            "games": [], "strip": [], "hit": None, "n": 0, "pct": None,
            "graph_avg": None, "season_avg": None,
            "season": {"key": cur, "label": season_label(cur), "n": 0},
            "role": None, "h2h": {"opponent": opp or None, "n": 0},
            "matchup": {"label": "matchup", "grade": None}, "context": [], "ready": False}
    if prop not in SUPPORTED or not player:
        return base
    try:
        raw = _raw(player)
        gs = prop_games(raw, prop, ln)
        s = H.summarize([g["value"] for g in gs], ln, n)
        season_vals = [g["value"] for g in gs if g["season"] == cur]
        floor = H.role_floor([g["min"] for g in gs])
        t = _pos_table() if opp else {}
        mu = matchup_grade(player, prop, opp, position, raw, t) if opp else base["matchup"]
        base.update(
            games=gs, strip=s["strip"], hit=s["hit"], n=s["n"], pct=s["pct"],
            graph_avg=s["avg"], season_avg=H.mean(season_vals),
            season={"key": cur, "label": season_label(cur), "n": len(season_vals)},
            role=({"key": "min", "floor": floor, "label": f"{int(floor)}+ min",
                   "usual": H.median([g["min"] for g in gs][:H.ROLE_RECENT])}
                  if floor else None),
            h2h={"opponent": opp or None, "n": sum(1 for g in gs if opp and g["opponent"] == opp)},
            matchup=mu,
            context=context(player, prop, opp, position, raw, t, mu) if opp else [],
            ready=bool(raw))
        return base
    except Exception:  # noqa: BLE001 — Rule 2
        log.exception("nba player_hitrate failed (%s %s)", player, prop)
        return base


# ── TONIGHT'S BOARD ──────────────────────────────────────────────────────────
def board_rows(rows: list, n: int = H.DEFAULT_N) -> list:
    """Board rows (nba_board's shape) -> hit-rate rows: the L{n} strip and
    count, the averages and the matchup grade. One table read for the lot."""
    from . import client as _c
    from .props import PROP_LABEL, SUPPORTED
    n = H.clamp_n(n)
    out = []
    t = _pos_table()
    cur = _c.season_str(_c.current_season())
    for r in rows or []:
        try:
            prop, player = r.get("prop_type") or r.get("prop"), r.get("player") or ""
            if prop not in SUPPORTED or not player:
                continue
            ln = H.num(r.get("line"))
            raw = _raw(player)
            gs = prop_games(raw, prop, ln)
            s = H.summarize([g["value"] for g in gs], ln, n)
            opp = _c.normalize_team(r.get("opponent") or "")
            mu = matchup_grade(player, prop, opp, r.get("position"), raw, t)
            out.append({
                "sport": "nba", "player": player, "team": _c.normalize_team(r.get("team") or ""),
                "opponent": opp, "matchup": r.get("matchup") or "", "start": r.get("tipoff") or "",
                "slate_date": r.get("slate_date"), "book": r.get("book"),
                "prop": prop, "prop_label": PROP_LABEL.get(prop, prop), "line": ln,
                "lean": str(r.get("lean") or "").upper() or None,
                "projection": H.num(r.get("model_projection")),
                "confidence": H.num(r.get("confidence")),
                "strip": s["strip"], "hit": s["hit"], "n": s["n"], "pct": s["pct"], "avg": s["avg"],
                "values": [g["value"] for g in gs[:n]],
                "season_avg": H.mean([g["value"] for g in gs if g["season"] == cur]),
                "grade": mu.get("grade"), "grade_rank": mu.get("rank"), "grade_of": mu.get("of"),
                "position": mu.get("position"),
            })
        except Exception as exc:  # noqa: BLE001 — one row never costs the board
            log.warning("nba hitrate: board row failed (%s): %s", r.get("player"), str(exc)[:160])
    return out
