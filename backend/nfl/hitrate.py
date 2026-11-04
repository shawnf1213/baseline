"""
NFL hit rates — every regular-season game across the last three seasons
against tonight's line, the matchup grade and the opponent's defensive context
(operator 2026-11-03: the L10 hit-rate list, the player graph and its filter
bar). Mirrors nba/hitrate.py.

WHAT A GAME IS — THE GRADER'S RULE (recap, FREEZE_LOG 82). A regular-season
game he PLAYED, valued by the prop's column (queries.PROP_COL, the column recap
grades on); playoffs are a different kind of game and the record grades the
regular season. "Played" is decided the way the grader decides it: a snap of
any kind that week (nflverse snap counts) is a game played, and a stat the
weekly file does not carry for it is a ZERO — Cade Otton's 57-snap, no-target
week is a real miss, not a missing row. A stats row with no involvement and no
snap is a player who dressed and never played: a VOID, so it is left out. With
no snap file for a season, the stat table's own rule stands (no involvement =
no game). Weeks are the labels — the weekly file carries no date — and
home/away comes from nflverse's game_id (season_week_AWAY_HOME).

SNAPS. Each game carries its offensive snap share (0-100), joined on (game_id,
team, name) so two players of one name on different clubs never cross. The
graph's "full snaps" filter keeps the games at or above 85% of his usual share
(core.hitrate.role_floor); a game with no snap row keeps snap_pct None and is
never dropped by a filter it cannot be judged on.

THE MATCHUP GRADE is the defence's rank on the prop's own family
(ratings.defense_table, FREEZE_LOG's in-season blend — the same rank the prop
page's defence panel shows and the same rating opponent_factor applies), 1 =
the toughest of 32, lettered in fifths (core.hitrate.grade_for_rank). It is
labelled "matchup": a reading of the defence, not a pick.

THE CONTEXT CHIPS are that rank plus three more columns of the same blended
team ratings: success rate allowed, explosive plays allowed, and — for pass
yards — the pass rush's sack rate. Rank 1 always means the toughest.

Read-only and local; Rule 2: never raises, [] / None when there is no data.
"""

import logging
import time

from core import hitrate as H

log = logging.getLogger("baseline.nfl.hitrate")

SEASONS = 3
INDEX_TTL = 3600           # seconds; the weekly files themselves refresh on client.TTL_CURRENT
PROP_SHORT = {"pass_yards": "Pass Yds", "rush_yards": "Rush Yds",
              "receiving_yards": "Rec Yds", "receptions": "Rec"}
# Which defensive family each prop reads — ratings.PROP_METRIC, in words.
FAMILY = {"receiving_yards": ("Pass D", "yds/att"), "pass_yards": ("Pass D", "yds/att"),
          "rush_yards": ("Run D", "yds/carry"), "receptions": ("Catch D", "comp %")}
_STAT_COLS = ("receptions", "receiving_yards", "rushing_yards", "passing_yards",
              "targets", "carries", "attempts")
# recap.INVOLVEMENT — the columns that prove he touched the ball.
_INVOLVED = ("targets", "carries", "attempts", "receptions", "passing_yards",
             "rushing_yards", "receiving_yards")
# The columns a game keeps once indexed: the four props' own (queries.PROP_COL).
_PROP_COLS = ("receptions", "receiving_yards", "rushing_yards", "passing_yards")

_memo = {"at": 0.0, "idx": {}}


def _home_of(game_id: str, team: str):
    """True home / False away / None, from 'YYYY_WW_AWAY_HOME'."""
    try:
        parts = str(game_id or "").split("_")
        if len(parts) >= 4 and team:
            from .client import normalize_team
            if normalize_team(parts[-1]) == team:
                return True
            if normalize_team(parts[-2]) == team:
                return False
    except Exception:  # noqa: BLE001
        pass
    return None


def _snaps(seasons: list, keys: set = None) -> dict:
    """{(game_id, team, name key): {pct, total, season, week, opponent}} —
    regular season only, for the name keys in `keys` when given. `pct` is the
    offensive share 0-100, `total` every snap of any kind. A season with no
    snap file adds nothing, so the stat table's own rule stands for it."""
    from . import client as _c, queries as _q
    out = {}
    for yr in seasons:
        try:
            sc = _c.load("snap_counts", yr, ext="csv")
        except Exception:  # noqa: BLE001 — one missing season is not an error
            continue
        if sc is None or not len(sc) or "offense_pct" not in sc.columns:
            continue
        d = sc[sc["game_type"].astype(str) == "REG"] if "game_type" in sc.columns else sc
        names = d["player"].map(_q._norm_name)
        if keys is not None:
            d, names = d[names.isin(keys)], names[names.isin(keys)]
        cols = {c: (d[c].tolist() if c in d.columns else [None] * len(d))
                for c in ("offense_pct", "offense_snaps", "defense_snaps", "st_snaps",
                          "team", "opponent", "season", "week")}
        for i, (gid, key) in enumerate(zip(d["game_id"].astype(str), names)):
            pct = H.num(cols["offense_pct"][i])
            total = sum(H.num(cols[c][i]) or 0.0 for c in ("offense_snaps", "defense_snaps", "st_snaps"))
            team = _c.normalize_team(str(cols["team"][i] or ""))
            out[(gid, team, key)] = {
                "pct": round(pct * 100.0, 1) if pct is not None else None, "total": total,
                "season": int(H.num(cols["season"][i]) or yr), "week": H.num(cols["week"][i]),
                "opponent": _c.normalize_team(str(cols["opponent"][i] or ""))}
    return out


def _involved(r: dict) -> bool:
    return any((H.num(r.get(c)) or 0.0) != 0.0 for c in _INVOLVED)


def _index() -> dict:
    """{name key: [game, ...] newest first} over the last SEASONS seasons —
    every game the grader would grade (see the module docstring). Only
    players who touched the ball at least once in the window are kept (the
    rest are defenders and kickers no prop is listed for), and the snap table
    is dropped once joined, so the index stays a few megabytes. Rebuilt at
    most every INDEX_TTL seconds; empty is never kept."""
    if _memo["idx"] and (time.time() - _memo["at"]) < INDEX_TTL:
        return _memo["idx"]
    try:
        import pandas as pd
        from . import client as _c, queries as _q
        cur = _c.current_season()
        seasons = list(range(cur, cur - SEASONS, -1))
        parts = []
        for yr in seasons:
            df = _c.load("stats_player_week", yr)
            if df is None or not len(df):
                continue
            if "season_type" in df.columns:
                df = df[df["season_type"].astype(str) == "REG"]
            col = "player_display_name" if "player_display_name" in df.columns else "player_name"
            keep = [c for c in (col, "season", "week", "team", "opponent_team", "game_id",
                                *_STAT_COLS) if c in df.columns]
            d = df[keep].copy()
            d["_name"] = d[col].astype(str)
            parts.append(d)
        if not parts:
            return {}
        d = pd.concat(parts, ignore_index=True)
        d["_key"] = d["_name"].map(_q._norm_name)
        d["_team"] = d["team"].astype(str).map(_c.normalize_team) if "team" in d.columns else ""
        # A player on a club is kept when he touched the ball for it at least
        # once in the window — per club, so a defender who shares a name with
        # a quarterback (Josh Allen, JAX and BUF) is never folded into him.
        inv = [c for c in _INVOLVED if c in d.columns]
        touched = d[inv].apply(pd.to_numeric, errors="coerce").fillna(0).ne(0).any(axis=1)
        kt = d["_key"] + "|" + d["_team"]
        d = d[kt.isin(set(kt[touched])) & (d["_key"] != "")]
        snaps = _snaps(seasons, keys=set(d["_key"]))
        idx, seen, teams = {}, set(), {}
        for r in d.to_dict("records"):
            key, team = r["_key"], r["_team"] or ""
            gid = str(r.get("game_id") or "")
            season = int(r["season"]) if H.num(r.get("season")) is not None else None
            sn = snaps.get((gid, team, key))
            # The grader's rule: no involvement and no snap is a VOID.
            if not _involved(r) and not (sn and sn["total"] > 0):
                continue
            g = {"season": season,
                 "week": int(r["week"]) if H.num(r.get("week")) is not None else None,
                 "opponent": (_c.normalize_team(str(r.get("opponent_team")))
                              if r.get("opponent_team") else ""),
                 "home": _home_of(gid, team),
                 "snap_pct": sn["pct"] if sn else None}
            for c in _PROP_COLS:
                g[c] = H.num(r.get(c)) or 0.0
            idx.setdefault(key, []).append(g)
            seen.add((gid, key))
            teams.setdefault((key, season), set()).add(team)
        # A snap and no stats row: he played and recorded nothing — a zero,
        # for a player the weekly file knows, on a club he played for that
        # season (so a namesake on another club is never folded in).
        for (gid, team, key), sn in snaps.items():
            if (gid, key) in seen or sn["total"] <= 0 or key not in idx:
                continue
            if team not in teams.get((key, sn["season"]), ()):
                continue
            g = {"season": sn["season"], "week": int(sn["week"]) if sn["week"] is not None else None,
                 "opponent": sn["opponent"], "home": _home_of(gid, team), "snap_pct": sn["pct"]}
            for c in _PROP_COLS:
                g[c] = 0.0
            idx[key].append(g)
        for games in idx.values():
            games.sort(key=lambda g: ((g["season"] or 0), (g["week"] or 0)), reverse=True)
        _memo.update(at=time.time(), idx=idx)
        return idx
    except Exception:  # noqa: BLE001 — Rule 2
        log.exception("nfl hitrate index failed")
        return {}


def _raw(player: str) -> list:
    """His games, newest first. An exact name first; then the queries module's
    forgiving surname match, which refuses an ambiguous name rather than
    guessing (queries._rows_from)."""
    from . import queries as _q
    idx = _index()
    key = _q._norm_name(player or "")
    got = idx.get(key)
    if got:
        return list(got)
    try:
        rows = _q._player_rows_multi(player, SEASONS)
        if rows is None or isinstance(rows, dict) or not len(rows):
            return []
        col = "player_display_name" if "player_display_name" in rows.columns else "player_name"
        name = str(rows[col].iloc[-1])
        return list(idx.get(_q._norm_name(name)) or [])
    except Exception:  # noqa: BLE001
        return []


def prop_games(raw: list, prop: str, line=None) -> list:
    from .queries import PROP_COL
    col = PROP_COL.get(prop)
    out = []
    if not col:
        return out
    for g in raw or []:
        v = H.num(g.get(col))
        if v is None:
            continue
        out.append({"date": None, "label": f"W{g['week']}" if g.get("week") else "",
                    "season": g.get("season"), "week": g.get("week"),
                    "opponent": g.get("opponent") or "", "home": g.get("home"),
                    "snap_pct": g.get("snap_pct"), "value": round(v, 1), "hit": H.hit_of(v, line)})
    return out


# ── THE MATCHUP ──────────────────────────────────────────────────────────────
def _fmt(v):
    """A defensive figure for print: one decimal, or None."""
    x = H.num(v)
    return None if x is None else f"{x:.1f}"


def _defense(prop: str) -> dict:
    try:
        from . import ratings as _r
        return _r.defense_table(prop) or {}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nfl hitrate: defence table unavailable: %s", str(exc)[:160])
        return {}


def matchup_grade(prop: str, opponent: str, table: dict = None) -> dict:
    from .client import normalize_team
    out = {"label": "matchup", "grade": None, "rank": None, "of": None, "basis": ""}
    try:
        opp = normalize_team(opponent or "")
        if not opp:
            out["basis"] = "no opponent"
            return out
        t = table if table is not None else _defense(prop)
        row = t.get(opp)
        if not row:
            out["basis"] = "no defensive rating for this opponent yet"
            return out
        fam, _unit = FAMILY.get(prop, ("Def", ""))
        raw = _fmt(row.get("raw"))
        lab = str(row.get("raw_label") or "").strip()
        shown = f" ({raw}{' ' + lab if lab else ''})" if raw is not None else ""
        out.update(grade=H.grade_for_rank(row.get("rank"), row.get("of")),
                   rank=row.get("rank"), of=row.get("of"), factor=row.get("factor"),
                   basis=(f"{opp} {fam.lower()} #{row.get('rank')} of {row.get('of')}{shown}, "
                          f"1 = toughest; this season blended with last"))
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nfl hitrate: matchup grade failed: %s", str(exc)[:160])
        out["basis"] = "error"
        return out


def context(prop: str, opponent: str, grade: dict = None, table: dict = None) -> list:
    """The defence on this prop, as chips: the grade's family rank, success
    rate and explosive plays allowed, and the sack rate for pass yards."""
    from . import client as _c, ratings as _r
    chips = []
    try:
        opp = _c.normalize_team(opponent or "")
        if not opp or prop not in FAMILY:
            return []
        t = table if table is not None else _defense(prop)
        mu = grade if grade is not None else matchup_grade(prop, opp, t)
        fam, unit = FAMILY[prop]
        row = t.get(opp) or {}
        if mu.get("rank"):
            raw = _fmt(row.get("raw"))
            chips.append(H.chip("family", f"{fam} · {unit}", mu["rank"], mu["of"],
                                value=(f"{raw} {row.get('raw_label') or ''}".strip()
                                       if raw is not None else None),
                                note=mu.get("basis")))
        season = _c.current_season()
        rt = _r.team_ratings_blended(season=season, through_week=max(0, _c.current_week() - 1)) or {}
        de = {tm: (v.get("defense") or {}) for tm, v in rt.items() if isinstance(v, dict)}
        # (key, label, rating field, lowest value is the toughest?) — a higher
        # sack rate is the TOUGHER pass rush, so it ranks the other way.
        measures = [("success", "Success rate allowed", "success_rate", True),
                    ("explosive", "Explosive plays allowed", "explosive_rate", True)]
        if prop == "pass_yards":
            measures.append(("sacks", "Sack rate", "sack_rate", False))
        for key, label, field, tough_low in measures:
            vals = {tm: d.get(field) for tm, d in de.items() if d}
            ranks = H.rank_map(vals, tough_low=tough_low)
            if opp in ranks:
                v = H.num(vals.get(opp))
                chips.append(H.chip(key, label, ranks[opp], len(ranks),
                                    value=(f"{(v - 1) * 100:+.0f}% vs avg" if v is not None else None)))
        return chips
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nfl hitrate: context failed: %s", str(exc)[:160])
        return chips


# ── ONE PLAYER, ONE PROP ─────────────────────────────────────────────────────
def player_hitrate(player: str, prop: str, line=None, n: int = H.DEFAULT_N,
                   opponent: str = None) -> dict:
    from . import client as _c
    from .props import SUPPORTED
    from .post import PROP_LABEL
    n = H.clamp_n(n)
    ln = H.num(line)
    opp = _c.normalize_team(opponent or "") if opponent else ""
    cur = _c.current_season()
    base = {"sport": "nfl", "player": player, "prop": prop,
            "prop_label": PROP_LABEL.get(prop, prop), "line": ln, "opponent": opp or None,
            "games": [], "strip": [], "hit": None, "n": 0, "pct": None,
            "graph_avg": None, "season_avg": None,
            "season": {"key": cur, "label": str(cur), "n": 0},
            "role": None, "h2h": {"opponent": opp or None, "n": 0},
            "matchup": {"label": "matchup", "grade": None}, "context": [], "ready": False}
    if prop not in SUPPORTED or not player:
        return base
    try:
        raw = _raw(player)
        gs = prop_games(raw, prop, ln)
        s = H.summarize([g["value"] for g in gs], ln, n)
        season_vals = [g["value"] for g in gs if g["season"] == cur]
        snaps = [g["snap_pct"] for g in gs if g.get("snap_pct") is not None]
        floor = H.role_floor(snaps, recent=10)
        t = _defense(prop) if opp else {}
        mu = matchup_grade(prop, opp, t) if opp else base["matchup"]
        base.update(
            games=gs, strip=s["strip"], hit=s["hit"], n=s["n"], pct=s["pct"],
            graph_avg=s["avg"], season_avg=H.mean(season_vals),
            season={"key": cur, "label": str(cur), "n": len(season_vals)},
            role=({"key": "snap_pct", "floor": floor, "label": f"{int(floor)}%+ snaps",
                   "usual": H.median(snaps[:10])} if floor else None),
            h2h={"opponent": opp or None, "n": sum(1 for g in gs if opp and g["opponent"] == opp)},
            matchup=mu, context=context(prop, opp, mu, t) if opp else [], ready=bool(raw))
        return base
    except Exception:  # noqa: BLE001 — Rule 2
        log.exception("nfl player_hitrate failed (%s %s)", player, prop)
        return base


# ── TONIGHT'S BOARD ──────────────────────────────────────────────────────────
def board_rows(rows: list, n: int = H.DEFAULT_N) -> list:
    from . import client as _c
    from .props import SUPPORTED
    from .post import PROP_LABEL
    n = H.clamp_n(n)
    cur = _c.current_season()
    tables, out = {}, []
    for r in rows or []:
        try:
            prop, player = r.get("prop_type") or r.get("prop"), r.get("player") or ""
            if prop not in SUPPORTED or not player:
                continue
            if prop not in tables:
                tables[prop] = _defense(prop)
            ln = H.num(r.get("line"))
            gs = prop_games(_raw(player), prop, ln)
            s = H.summarize([g["value"] for g in gs], ln, n)
            opp = _c.normalize_team(r.get("opponent") or "")
            mu = matchup_grade(prop, opp, tables[prop])
            conf = H.num(r.get("confidence"))
            out.append({
                "sport": "nfl", "player": player, "team": _c.normalize_team(r.get("team") or ""),
                "opponent": opp, "matchup": r.get("matchup") or "", "start": r.get("kickoff") or "",
                "slate_date": r.get("slate_date"), "book": r.get("book"),
                "prop": prop, "prop_label": PROP_LABEL.get(prop, prop), "line": ln,
                "lean": str(r.get("lean") or "").upper() or None,
                "projection": H.num(r.get("model_projection")),
                # NFL stores a probability; the website reads 0-100 everywhere.
                "confidence": (round(conf * 100, 1) if conf is not None and conf <= 1 else conf),
                "strip": s["strip"], "hit": s["hit"], "n": s["n"], "pct": s["pct"], "avg": s["avg"],
                "values": [g["value"] for g in gs[:n]],
                "season_avg": H.mean([g["value"] for g in gs if g["season"] == cur]),
                "grade": mu.get("grade"), "grade_rank": mu.get("rank"), "grade_of": mu.get("of"),
            })
        except Exception as exc:  # noqa: BLE001 — one row never costs the board
            log.warning("nfl hitrate: board row failed (%s): %s", r.get("player"), str(exc)[:160])
    return out
