"""
Position defence, fitted, and head-to-head in shadow (operator 2026-10-31: "h2h
performance a player has against a team and position defense are not actually
factored into the projection, they simply exist for end user show and they
need to factor into projection"; "im referring to h2h player performance like
pritarchds stats vs the bulls h2h regardless of team hes played on").

WHAT WAS THERE. ratings.opponent_factor swapped the team-level rank for a
positional one whenever the player's position was known — a rank band on what
the defence allowed his position per game — and through the first month of a
season it read LAST season's positional table outright
(ratings.DVP_CURRENT_MIN_GAMES). On 10/30 Payton Pritchard's Fantasy Score
UNDER took x0.955 for "rank 7 of 30 vs G" from 2025-26 while the current
team-level read (rank 26) said x1.06. Only board rows carrying a position took
the swap: since 10/26 every PrizePicks stat cell did and 10 of 56 Underdog
cells did (the roster reader fails on the bot), so one player in one game was
priced against two different defences. Points and threes on the shot model
took no positional term at all, and head-to-head was shown, never priced.

WHAT THIS DOES (2026.10.31-matchup). The team-level read stays as it was —
opponent_factor, now always team-level, and the shot model's shot-type
defence. On top of it, per stat, the defence's treatment of HIS POSITION beyond
what it allows everyone:

    D = P / T,   factor = 1 + BETA x (D - 1), clamped ±CLAMP

  E  each player-game's expected output: his to-date per-minute rate in that
     season, blended with his own previous-season rate (worth W_PLAYER
     minutes) or his position group's league rate (W_GROUP), x the minutes he
     played;
  T  everything an opponent allowed this season, sum A / sum E, blended with
     its last-season figure at K_TEAM team games (ratings.PRIOR_TEAM_GAMES);
  P  the same over his group (G/F/C). Pace and the defence's general level
     cancel in P / T, so nothing the projection already counts is counted
     again.

BETA is the smaller of the 2024-25 and 2025-26 fits, net of the team-level
read, on 43,960 replay player-games (scratchpad minutes/matchup_*.py): points
0.176, rebounds 0.056, assists 0.212, threes 0 (the seasons disagree on its
sign). Small on purpose: a position's own deviation runs about ±5% at the 5th
and 95th percentiles, so most players move about ±1%. Fantasy weights the
three by his own mix, as nba/teammates.py does; on the shot model the
two-point attempts and free throws carry what the threes do not.

HEAD-TO-HEAD RIDES IN SHADOW. His own meetings with this opponent, whatever
team he was on (2023-24 on in the replay; this season and last live), tested
raw and net of the defence's level:
raw H2H predicts only as far as the opponent's defence does — its coefficient
falls to about zero or below once the team-level read is in, in both seasons
— and net of it, it never predicted in both seasons. It is computed and logged
on every priced line at weight 0 for the pre-registered read, and shown in the
basis; it is never applied.

POSITIONS ARE THE SAME ON EVERY BOOK: the roster reader, else the shipped
snapshot (positions_snapshot.json, from the same roster reader through the
stats proxy, 2026-10-27), else the board row's own position — the order the
table files every opposing player under, so a book's listing (PrizePicks has
LeBron James at F, the rosters C) cannot price one player two ways.

Neutral before the tag and on a dated re-run (as_of). Rule 2: never raises.
"""

import json
import logging
import os
import time

log = logging.getLogger("baseline.nba.matchup")

STATS = ("pts", "reb", "ast", "fg3m")
BETA = {"pts": 0.1757, "reb": 0.0558, "ast": 0.2122, "fg3m": 0.0}
W_PLAYER = 300.0
W_GROUP = 150.0
K_TEAM = 10.0
CLAMP = 0.05
NOTE_FROM = 0.005
FS_WEIGHTS = {"pts": 1.0, "reb": 1.2, "ast": 1.5}
H2H_K = 8.0              # meetings that halve the shadow H2H reading
H2H_CLIP = (0.6, 1.6)

TABLE_TTL = 1800
_tables, _tables_at = {}, {}
_snapshot = {}
_SNAPSHOT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "positions_snapshot.json")


def _snap() -> dict:
    """{normalised name: G|F|C} from the shipped snapshot; {} if unreadable."""
    if not _snapshot:
        try:
            with open(_SNAPSHOT_PATH, encoding="utf-8") as f:
                _snapshot.update(json.load(f) or {})
        except Exception as exc:  # noqa: BLE001 — Rule 2
            log.warning("nba matchup: positions snapshot unreadable: %s", str(exc)[:120])
    return _snapshot


def _positions(season: int) -> dict:
    """The roster reader over the snapshot: live where it answers."""
    from . import ratings as _rat
    out = dict(_snap())
    try:
        out.update(_rat.player_positions(season) or {})
    except Exception:  # noqa: BLE001 — Rule 2
        pass
    return out


def position_for(player: str, board_position: str = None, season: int = None) -> str:
    """The position every book prices on: the roster reader's, else the
    snapshot's — the same source the table files every opposing player under
    — and the board's own only for a player neither knows. Board first let
    the books disagree (PrizePicks lists LeBron James F, the rosters C).
    '' when none knows him."""
    from . import client as _c
    from . import ratings as _rat
    g = _positions(season or _c.current_season()).get(_c._norm_name(player or ""), "")
    return g or _rat.position_group(board_position or "")


def _frame(df, pos: dict):
    from . import client as _c
    if df is None or not len(df) or "matchup" not in df.columns:
        return None
    d = df[df["min"].fillna(0) > 0][["game_id", "game_date", "team_abbreviation", "player_name",
                                      "matchup", "min", *STATS]].copy()
    d["key"] = d["player_name"].astype(str).map(_c._norm_name)
    m = d["matchup"].astype(str)
    d["opp"] = [_c.normalize_team((x.split(" @ ", 1)[1] if " @ " in x else
                                   x.split(" vs. ", 1)[1] if " vs. " in x else "").strip())
                for x in m]
    d["g"] = d["key"].map(lambda k: pos.get(k, ""))
    for c in ("min", *STATS):
        d[c] = d[c].astype(float).fillna(0.0)
    return d.sort_values(["game_date", "game_id"]).reset_index(drop=True)


def _expected(d, prev):
    """E_s per row: to-date rate this season blended with a prior, x minutes."""
    base = prev if prev is not None else d
    lg = {}
    for g in ("G", "F", "C", ""):
        b = base[base["g"] == g] if g else base
        mins = float(b["min"].sum())
        lg[g] = {s: (float(b[s].sum()) / mins if mins > 0 else 0.0) for s in STATS}
    pri = {}
    if prev is not None:
        tot = prev.groupby("key")[["min", *STATS]].sum()
        tot = tot[tot["min"] >= 200]
        pri = {s: (tot[s] / tot["min"]).to_dict() for s in STATS}
    d = d.sort_values(["key", "game_date", "game_id"]).copy()
    gk = d.groupby("key")
    cmin = gk["min"].cumsum() - d["min"]
    has = d["key"].isin(set(pri.get("pts", {}))) if pri else d["key"].map(lambda _: False)
    w = has.map(lambda h: W_PLAYER if h else W_GROUP)
    for s in STATS:
        cs = gk[s].cumsum() - d[s]
        fb = d["g"].map(lambda g, s=s: lg.get(g or "", lg[""])[s])
        pr = d["key"].map(pri.get(s, {})).where(has, fb).astype(float) if pri else fb.astype(float)
        d[f"E_{s}"] = (cs + w * pr) / (cmin + w) * d["min"]
    return d.sort_values(["game_date", "game_id"]).reset_index(drop=True)


def _ratios(d, by):
    agg = d.groupby(by)[[f"{p}{s}" for p in ("", "E_") for s in STATS]].sum()
    out = {}
    for idx, r in agg.iterrows():
        out[idx] = {s: (float(r[s]) / float(r[f"E_{s}"]) if float(r[f"E_{s}"]) > 0 else 1.0)
                    for s in STATS}
    return out


def _table(season: int) -> dict:
    """T and D per opponent (and group), as of the latest game in the logs,
    and every (player, opponent) meeting total for the shadow H2H."""
    from . import client as _c
    hit = _tables.get(season)
    if hit is not None and time.time() - _tables_at.get(season, 0) < TABLE_TTL:
        return hit
    res = {"T": {}, "D": {}, "n": {}, "h2h": {}}
    pos = _positions(season)
    frames, prev = {}, None
    # The two seasons every other NBA term already loads — the season before
    # would be a new stats.nba.com fetch on the bot for a shadow reading.
    for s in (season - 1, season):
        f = _frame(_c.load("player_game_logs", s), pos)
        if f is None:
            prev = None
            continue
        f = _expected(f, prev)
        frames[s] = f
        prev = f
    cur, last = frames.get(season), frames.get(season - 1)
    if cur is None and last is None:
        _tables[season], _tables_at[season] = res, time.time()
        return res
    t_cur = _ratios(cur, "opp") if cur is not None else {}
    t_prev = _ratios(last, "opp") if last is not None else {}
    gd = cur[cur["g"] != ""] if cur is not None else None
    gp = last[last["g"] != ""] if last is not None else None
    p_cur = _ratios(gd, ["opp", "g"]) if gd is not None and len(gd) else {}
    p_prev = _ratios(gp, ["opp", "g"]) if gp is not None and len(gp) else {}
    n_games = cur.groupby("opp")["game_id"].nunique().to_dict() if cur is not None else {}
    teams = set(t_cur) | set(t_prev)
    for o in teams:
        n = float(n_games.get(o, 0))
        def blend(c, p):
            c = c if c is not None else 1.0
            p = p if p is not None else 1.0
            return (n * c + K_TEAM * p) / (n + K_TEAM)
        T = {s: blend((t_cur.get(o) or {}).get(s) if o in t_cur else None,
                      (t_prev.get(o) or {}).get(s) if o in t_prev else None) for s in STATS}
        res["T"][o], res["n"][o] = T, int(n)
        res["D"][o] = {}
        for g in ("G", "F", "C"):
            pc, pp = p_cur.get((o, g)), p_prev.get((o, g))
            if pc is None and pp is None:
                continue
            P = {s: blend((pc or {}).get(s) if pc else None, (pp or {}).get(s) if pp else None)
                 for s in STATS}
            res["D"][o][g] = {s: (P[s] / T[s] if T[s] > 0 else 1.0) for s in STATS}
    allf = [f for f in frames.values() if f is not None]
    if allf:
        import pandas as pd
        a = pd.concat(allf, ignore_index=True)
        h = a.groupby(["key", "opp"]).agg(n=("min", "size"), **{c: (c, "sum") for c in
                                                                (*STATS, *[f"E_{s}" for s in STATS])})
        for (k, o), r in h.iterrows():
            res["h2h"][(k, o)] = {"n": int(r["n"]), "A": {s: float(r[s]) for s in STATS},
                                  "E": {s: float(r[f"E_{s}"]) for s in STATS}}
    _tables[season], _tables_at[season] = res, time.time()
    log.info("nba matchup: tables for %d opponent(s), %d meeting pair(s)", len(res["T"]), len(res["h2h"]))
    return res


def _neutral(basis: str, position: str = "") -> dict:
    return {"applied": False, "position": position,
            "factors": {s: 1.0 for s in (*STATS, "nba_fantasy_pts")}, "shot_pts_factor": 1.0,
            "deviation": {}, "team_allowed": {}, "h2h": {}, "basis": basis}


def _h2h(t: dict, key: str, opp: str) -> dict:
    """The shadow reading: his meetings with this opponent, both seasons loaded,
    whatever team he was on — raw output over his expected, shrunk at H2H_K."""
    m = t["h2h"].get((key, opp))
    if not m or not m["n"]:
        return {"n": 0}
    out = {"n": m["n"], "ratio": {}, "shrunk": {}}
    for s in STATS:
        e = m["E"][s]
        r = (m["A"][s] / e) if e > 0 else 1.0
        r = max(H2H_CLIP[0], min(H2H_CLIP[1], r))
        out["ratio"][s] = round(r, 3)
        out["shrunk"][s] = round(1.0 + (r - 1.0) * m["n"] / (m["n"] + H2H_K), 4)
    e_fs = sum(FS_WEIGHTS[s] * m["E"][s] for s in FS_WEIGHTS)
    if e_fs > 0:
        out["ratio"]["nba_fantasy_pts"] = round(sum(FS_WEIGHTS[s] * m["A"][s] for s in FS_WEIGHTS) / e_fs, 3)
    return out


def adjust(player: str, team: str, opponent: str, position: str = None, usage: dict = None,
           season: int = None, version: str = None, as_of=None) -> dict:
    """The position-defence term for one player tonight, and the shadow H2H.

    {applied, position, factors{stat, nba_fantasy_pts}, shot_pts_factor,
    deviation{stat}, team_allowed{stat}, h2h{n, ratio, shrunk}, basis}."""
    from . import client as _c
    from . import versions as _v
    try:
        if not _v.applies("matchup_fit", version):
            return _neutral("matchup term not in this model version")
        if as_of:
            return _neutral("dated re-run — no matchup term")
        opp = _c.normalize_team(opponent or "")
        if not opp:
            return _neutral("no opponent")
        season = season or _c.current_season()
        t = _table(season)
        g = position_for(player, position, season)
        key = _c._norm_name(player or "")
        pm = (usage or {}).get("per_min") or {}
        h2h = _h2h(t, key, opp)
        h_note = ""
        if h2h.get("n"):
            rp = h2h["ratio"].get("nba_fantasy_pts", h2h["ratio"].get("pts", 1.0))
            h_note = (f"; H2H vs {opp}: {h2h['n']} meeting{'s' if h2h['n'] != 1 else ''}, "
                      f"{(rp - 1) * 100:+.0f}% over his norm — shadow, not applied")
        cell = ((t["D"].get(opp) or {}).get(g) or {}) if g else {}
        T = t["T"].get(opp) or {}
        if not cell:
            why = (f"no position for {player}" if not g else f"no {g} split for {opp}")
            res = _neutral(f"{why} — no position term{h_note}", g)
            res["h2h"], res["team_allowed"] = h2h, {s: round(v, 4) for s, v in T.items()}
            return res
        f = {}
        for s in STATS:
            v = 1.0 + BETA[s] * (float(cell.get(s, 1.0)) - 1.0)
            f[s] = max(1.0 - CLAMP, min(1.0 + CLAMP, v))
        pm_fs = float(pm.get("nba_fantasy_pts") or 0.0)
        core = sum(FS_WEIGHTS[s] * float(pm.get(s) or 0.0) for s in FS_WEIGHTS)
        if pm_fs > 0 and core > 0:
            rest = max(0.0, pm_fs - core)
            f["nba_fantasy_pts"] = (sum(FS_WEIGHTS[s] * float(pm.get(s) or 0.0) * f[s]
                                        for s in FS_WEIGHTS) + rest) / (core + rest)
        else:
            f["nba_fantasy_pts"] = (sum(FS_WEIGHTS[s] * float(pm.get(s) or 0.0) * f[s] for s in FS_WEIGHTS)
                                    / core) if core > 0 else f["pts"]
        p_pts, p_3 = float(pm.get("pts") or 0.0), float(pm.get("fg3m") or 0.0)
        share3 = min(0.85, max(0.0, 3.0 * p_3 / p_pts)) if p_pts > 0 else 0.0
        shot_pts = (f["pts"] - share3 * f["fg3m"]) / (1.0 - share3)
        shot_pts = max(1.0 - CLAMP - 0.03, min(1.0 + CLAMP + 0.03, shot_pts))
        n = t["n"].get(opp, 0)
        dev = ", ".join(f"{lbl} {(float(cell.get(s, 1.0)) - 1) * 100:+.1f}%"
                        for s, lbl in (("pts", "points"), ("reb", "rebounds"), ("ast", "assists")))
        basis = (f"{opp} vs {g}: {dev} beyond what they allow everyone ({n} games this season + last "
                 f"season) → pts ×{f['pts']:.3f}, reb ×{f['reb']:.3f}, ast ×{f['ast']:.3f}, "
                 f"fantasy ×{f['nba_fantasy_pts']:.3f}{h_note}")
        applied = any(abs(v - 1.0) >= NOTE_FROM for v in f.values())
        return {"applied": applied, "position": g,
                "factors": {s: round(v, 4) for s, v in f.items()},
                "shot_pts_factor": round(shot_pts, 4),
                "deviation": {s: round(float(cell.get(s, 1.0)), 4) for s in STATS},
                "team_allowed": {s: round(v, 4) for s, v in T.items()},
                "h2h": h2h, "basis": basis[:600]}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba matchup: adjust failed for %s: %s", player, str(exc)[:160])
        return _neutral("error — no position term")
