"""
NBA opponent absences — the defenders the other team is missing tonight.

OPERATOR, 2026-10-27: "its important to track opposing team injuries for a
prop as well, star offensive player out against a good defense can lead to
blowouts reducing minutes on both sides of the ball, opposing team injury can
make an offensive player stats inflate if the person guarding them is a
strong defender and they're out" — and: "that build is going to be done
immediately".

TWO EFFECTS, TWO PLACES.

  GAME SCRIPT (minutes). A missing star moves the betting spread, and the
  spread drives the blowout term in nba/minutes.py, refitted on the real
  pre-game spreads of 2024-25 to 2026-27 (2026.10.27-blowout-fit). Within a
  spread band, a missing 28+ minute regular on either side moved starters'
  minutes about 1% beyond what the spread already said, so the spread carries
  it and no second minutes term is added here.

  THE MAN GUARDING HIM (per-minute rates) — this module. The opponent's
  regulars AT HIS POSITION (G / F / C, the same roster groups as the
  defence-vs-position table) who are listed Out or Doubtful tonight. Replayed
  on every player-game of 2024-25 and 2025-26 (35,347 with 10+ games of his
  own), his points per minute ran +4.0% when the opponent was missing a
  regular at his position and +5.7% with two or more, against +1.4% when it
  was missing someone elsewhere; assists +4.2%, threes +4.2%, rebounds +1.9%;
  a missing centre the most (opposing centres +10.7% points per minute).

RELATIVE TO HIS OWN BASE GAMES. His per-minute base already met opponents
missing players at some rate, so what moves tonight is how many MORE of the
opponent's regulars at his position are out than in those games:

    delta  = out tonight - the same count over his games THIS season,
             weighted like the base (0.65 decayed last ten + 0.35 mean)
    factor = 1 + BETA[stat] x delta, clamped at ±CLAMP

This season's games only, also early: the early-season base leans on last
season's per-minute rate, but last season's late-season absence rate is not
imported against it — same-team players' per-minute points in a new season's
first ten games ran 1.02x last season's (2026.10.22-prior-minutes study), so
nothing says October's rates sit below last season's.

BETA is the SMALLER of the two seasons' fits (fitted on one, scored on the
other: from 2024-25 onto 2025-26 every stat improved, points by 3.7 standard
errors; the larger 2025-26 betas over-corrected 2024-25), so the term cannot
over-correct. In both seasons it cut the under-projection in games where the
opponent was missing defenders at his position (points −0.49 → −0.13 and
−0.76 → −0.41 a game).

THIS SEASON FIRST. A "regular" is 20+ minutes a game over 3+ of the team's
games THIS season, before tonight — so a player out since opening night is no
one's regular (his absence is already in every game this season) and a
team's first two games count nobody.

Rule 2 throughout: never raises; failure is "no adjustment", stated.
"""

import logging
import math
import time

log = logging.getLogger("baseline.nba.opponents")

BETA = {"pts": 0.015, "reb": 0.009, "ast": 0.011, "fg3m": 0.013}
CLAMP = 0.10
REGULAR_MIN = 20.0
REGULAR_GAMES = 3
RECENT_N, HALFLIFE, RECENT_W = 10, 5.0, 0.65
# Fantasy points take the points, rebounds and assists factors in proportion
# to his own per-minute scoring of each (1 / 1.2 / 1.5 a unit).
FS_WEIGHTS = {"pts": 1.0, "reb": 1.2, "ast": 1.5}

TABLE_TTL = 1800
_tables, _tables_at = {}, {}


def _blend(vals: list) -> float:
    """Newest first: 0.65 x the decayed newest ten + 0.35 x the mean."""
    if not vals:
        return 0.0
    v = vals[:RECENT_N]
    lam = math.log(2) / HALFLIFE
    w = [math.exp(-lam * i) for i in range(len(v))]
    return RECENT_W * sum(a * b for a, b in zip(v, w)) / sum(w) + (1 - RECENT_W) * sum(vals) / len(vals)


def _table(season: int) -> dict:
    """{(game_id, team): [player keys]} — each team-game's regulars (as of that
    game, this season) who have no box-score row in it, and {"regulars":
    {team: {key: (games, mean minutes)}}} through the latest game. Cached."""
    from . import client as _c
    hit = _tables.get(season)
    if hit is not None and time.time() - _tables_at.get(season, 0) < TABLE_TTL:
        return hit
    out, regs_now = {}, {}
    df = _c.load("player_game_logs", season)
    if df is not None and len(df) and "game_id" in df.columns:
        d = df[df["min"].fillna(0) > 0][["game_id", "game_date", "team_abbreviation", "player_name", "min"]].copy()
        d["team"] = d["team_abbreviation"].astype(str).map(_c.normalize_team)
        d["key"] = d["player_name"].astype(str).map(_c._norm_name)
        d = d.sort_values("game_date")
        for team, g in d.groupby("team"):
            tot, cnt = {}, {}
            for gid, here in g.groupby("game_id", sort=False):
                present = set(here["key"])
                out[(str(gid), team)] = [k for k in tot
                                         if cnt[k] >= REGULAR_GAMES and tot[k] / cnt[k] >= REGULAR_MIN
                                         and k not in present]
                for k, m in zip(here["key"], here["min"]):
                    tot[k] = tot.get(k, 0.0) + float(m)
                    cnt[k] = cnt.get(k, 0) + 1
            regs_now[team] = {k: (cnt[k], tot[k] / cnt[k]) for k in tot}
    res = {"out": out, "regulars": regs_now}
    _tables[season], _tables_at[season] = res, time.time()
    return res


def _opp_of(row: dict) -> str:
    """The opponent in one game-log row, from `matchup` ("PHI @ WAS")."""
    from . import client as _c
    toks = str(row.get("matchup") or "").replace("vs.", "@").split("@")
    return _c.normalize_team(toks[-1].strip()) if len(toks) == 2 else ""


def _count(rows: list, season: int, pos: str, positions: dict) -> list:
    """Per game (newest first): the opponent's regulars at `pos` with no row."""
    from . import client as _c
    t = _table(season)["out"]
    out = []
    for r in rows:
        opp = _opp_of(r)
        keys = t.get((str(r.get("game_id")), opp), []) if opp else []
        out.append(sum(1 for k in keys if positions.get(k) == pos))
    return out


def adjust(player: str, team: str, opponent: str, inj: dict, slate_date: str,
           usage: dict, position: str = None, season: int = None,
           version: str = None, as_of=None) -> dict:
    """The opponent-absence factors for one player tonight.

    {applied, factors{stat}, out[], n_tonight, base_count, delta, position,
    basis}. applied is False (every factor 1.0) when nobody at his position is
    out beyond his base games' usual, the version predates the change, or
    anything is missing."""
    from . import availability as _av, client as _c, ratings as _rat, versions as _v
    from . import usage as _u
    out = {"applied": False, "factors": {s: 1.0 for s in (*BETA, "nba_fantasy_pts")},
           "out": [], "n_tonight": 0, "base_count": None, "delta": 0.0,
           "position": None, "basis": "no opponent absences read"}
    try:
        if not _v.applies("opponent_absences", version):
            out["basis"] = "opponent absences not in this model version"
            return out
        if not opponent or as_of is not None:
            out["basis"] = "no opponent" if not opponent else "dated re-run — not read"
            return out
        season = season or _c.current_season()
        positions = _rat.player_positions(season) or {}
        me = _c._norm_name(player)
        pos = positions.get(me) or _rat.position_group(position or "")
        out["position"] = pos or None
        if not pos:
            out["basis"] = "position unknown — no adjustment"
            return out
        opp = _c.normalize_team(opponent)
        regs = (_table(season)["regulars"] or {}).get(opp) or {}
        tonight = []
        for key, e in (inj or {}).items():
            if _c.normalize_team(e.get("team") or "") != opp:
                continue
            k = _c._norm_name(e.get("name") or key)
            g, m = regs.get(k, (0, 0.0))
            if g < REGULAR_GAMES or m < REGULAR_MIN or positions.get(k) != pos:
                continue
            av = _av.classify(e, slate_date)
            if av.get("status") in _av.UNAVAILABLE:
                tonight.append(e.get("name") or key)
        # His base games: this season's, newest first, blended like the base.
        cur = _u._player_rows(_c.load("player_game_logs", season), me, None, played_only=True)
        base = _blend(_count(cur, season, pos, positions)) if cur else 0.0
        delta = len(tonight) - base
        f = {s: max(1.0 - CLAMP, min(1.0 + CLAMP, 1.0 + b * delta)) for s, b in BETA.items()}
        pm = (usage or {}).get("per_min") or {}
        wsum = sum(FS_WEIGHTS[s] * float(pm.get(s) or 0) for s in FS_WEIGHTS)
        f["nba_fantasy_pts"] = (sum(FS_WEIGHTS[s] * float(pm.get(s) or 0) * f[s] for s in FS_WEIGHTS) / wsum
                                if wsum > 0 else f["pts"])
        applied = abs(delta) >= 0.05
        out.update({"applied": applied, "factors": ({s: round(v, 4) for s, v in f.items()} if applied
                                                    else out["factors"]),
                    "out": tonight, "n_tonight": len(tonight), "base_count": round(base, 3),
                    "delta": round(delta, 3),
                    "basis": (f"{opp} out at {pos}: {', '.join(tonight) if tonight else 'nobody'} "
                              f"({len(tonight)} tonight vs {base:.2f} in his base games) → "
                              f"pts ×{f['pts']:.3f}, reb ×{f['reb']:.3f}, ast ×{f['ast']:.3f}, "
                              f"3pm ×{f['fg3m']:.3f}") if applied else
                             f"{opp} out at {pos}: {', '.join(tonight) if tonight else 'nobody'} — "
                             f"same as his base games, no adjustment"})
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba opponents: adjust failed for %s: %s", player, str(exc)[:160])
        out["basis"] = "error — no adjustment"
        return out
