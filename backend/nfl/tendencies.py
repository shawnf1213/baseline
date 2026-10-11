"""
Defensive and offensive tendencies — LOGGED WITH EVERY PICK, SHOWN NOWHERE.

Operator, 2026-10-11: "build both of these, do not show embed context
anywhere." This module answers "how does this defence play, and how did it
play this offence", and the board writes the answer into the pick's stored
drivers so the graded record can later say whether it matters. Nothing here
is rendered on a Discord embed, the website or the app, and nothing here
touches a projection.

TWO SOURCES, TWO CLOCKS.

  COVERAGE (man/zone and the shell: Cover 0/1/2/3/4/6/9, 2-Man) comes from
  nflverse's participation file, charted by FTN Data and released AFTER each
  season — the 2025 file arrived 2026-02-10. So during a season the newest
  coverage data is LAST season's, and this module says so on every row
  (`cov_season`). It reads the newest season that exists, which is also how a
  licensed in-season export in the same schema would be picked up: drop it in
  the cache as pbp_participation_<season>.parquet, or point
  NFL_COVERAGE_FEED_URL at it, and the current season takes over with no code
  change.

  PRESSURE AND BOXES (blitzers, pass rushers, defenders in the box) and the
  OFFENCE'S HABITS (play action, motion, screens, RPO, no-huddle, shotgun)
  come from FTN's free weekly charting file for the CURRENT season, joined to
  play-by-play for the teams. That one is live — five weeks of 2026 were on
  disk the day this was written.

WHAT EXISTS ALREADY, AND IS NOT DUPLICATED. usage.coverage_splits and
usage.team_coverage_tendency feed props.matchup_factor — a receiver's own
man/zone split crossed with the defence's man rate. That path asks for the
CURRENT season's participation file, which does not exist until February, so
in-season it finds nothing and the factor stays 1.000. This module does not
change that; it records what the factor would have had to work with.

Rule 2 throughout: every function returns {} on failure and never raises.
"""

import logging
import os
import time

log = logging.getLogger("baseline.nfl.tendencies")

# Seasons to look back for a participation file: the current one (a licensed
# feed), then last season, then the one before.
COV_LOOKBACK = 3
# A defence needs this many charted pass plays before its rates mean anything;
# a per-opponent split needs this many.
COV_MIN_PLAYS = 100
COV_VS_MIN_PLAYS = 20
# Box thresholds on designed runs: light boxes invite the run, heavy ones stuff it.
LIGHT_BOX, HEAVY_BOX = 6, 8

SHELLS = ("COVER_0", "COVER_1", "COVER_2", "2_MAN", "COVER_3", "COVER_4",
          "COVER_6", "COVER_9", "COMBO")

_MEMO = {}
_MEMO_AT = {}
_TTL = 3 * 3600          # current-season tables are rebuilt when the weekly file grows


def _memo(key, ttl=None):
    v = _MEMO.get(key)
    if v is None:
        return None
    if ttl is not None and (time.time() - _MEMO_AT.get(key, 0.0)) > ttl:
        return None
    return v


def _put(key, val):
    _MEMO[key] = val
    _MEMO_AT[key] = time.time()
    return val


# ── COVERAGE (participation) ─────────────────────────────────────────────────
def _load_participation(season: int):
    """The participation frame for one season; a licensed feed first."""
    from . import client
    import pandas as pd
    url = (os.getenv("NFL_COVERAGE_FEED_URL") or "").strip()
    if url and season == client.current_season():
        try:
            path = client._cache_path("pbp_participation", season, "parquet")
            fresh = (os.path.exists(path)
                     and (time.time() - os.path.getmtime(path)) <= client.TTL_CURRENT)
            if fresh or client._download(url, path):
                return pd.read_parquet(path)
        except Exception as exc:  # noqa: BLE001
            log.warning("nfl tendencies: coverage feed failed: %s", str(exc)[:160])
    return client.load("pbp_participation", season)


def coverage_season(season: int = None):
    """The newest season with a participation file, or None."""
    from . import client
    season = season or client.current_season()
    hit = _memo(("cov_season", season), _TTL)
    if hit is not None:
        return hit or None
    for s in range(season, season - COV_LOOKBACK, -1):
        try:
            if len(_load_participation(s)):
                return _put(("cov_season", season), s)
        except Exception:  # noqa: BLE001
            continue
    _put(("cov_season", season), 0)
    return None


def _coverage_frame(season: int):
    """Charted pass plays with offence and defence resolved. Cached per season."""
    import pandas as pd
    hit = _memo(("cov_frame", season))
    if hit is not None:
        return hit
    try:
        part = _load_participation(season)
        need = {"nflverse_game_id", "possession_team", "defense_coverage_type",
                "defense_man_zone_type"}
        if not len(part) or not need.issubset(part.columns):
            return _put(("cov_frame", season), pd.DataFrame())
        d = part[list(need)].copy()
        d = d[d["defense_coverage_type"].notna() & (d["defense_coverage_type"] != "")
              & d["possession_team"].notna() & (d["possession_team"] != "")]
        g = d["nflverse_game_id"].astype(str).str.split("_", expand=True)
        if g.shape[1] < 4:
            return _put(("cov_frame", season), pd.DataFrame())
        away, home = g[2], g[3]
        d["offense"] = d["possession_team"]
        d["defense"] = home.where(d["possession_team"] == away, away)
        d["man"] = d["defense_man_zone_type"].astype(str).str.contains("MAN", na=False)
        for s in SHELLS:
            d[s] = d["defense_coverage_type"] == s
        log.info("nfl tendencies: coverage frame %s -> %d charted pass plays",
                 season, len(d))
        return _put(("cov_frame", season), d)
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nfl tendencies: coverage frame failed: %s", exc)
        return _put(("cov_frame", season), pd.DataFrame())


def _rates(d) -> dict:
    n = int(len(d))
    out = {"plays": n}
    if not n:
        return out
    out["man"] = round(float(d["man"].mean()) * 100, 1)
    out["zone"] = round(100.0 - out["man"], 1)
    for s in SHELLS:
        out[s.lower()] = round(float(d[s].mean()) * 100, 1)
    return out


def coverage_profile(defense: str, season: int = None) -> dict:
    """How a defence covers: man/zone and shell rates from the newest season
    with data. {} when unknown."""
    from .client import normalize_team
    try:
        s = coverage_season(season)
        if not s:
            return {}
        d = _coverage_frame(s)
        if not len(d):
            return {}
        tm = normalize_team(defense or "")
        own = d[d["defense"] == tm]
        if len(own) < COV_MIN_PLAYS:
            return {"season": s, "plays": int(len(own)), "basis": "insufficient plays"}
        out = _rates(own)
        lg = _rates(d)
        out.update({"season": s, "league_man": lg.get("man"),
                    "league_cover_2": lg.get("cover_2"),
                    "league_cover_3": lg.get("cover_3")})
        return out
    except Exception as exc:  # noqa: BLE001
        log.exception("nfl tendencies: coverage_profile failed for %r: %s", defense, exc)
        return {}


def coverage_vs(defense: str, offense: str, season: int = None) -> dict:
    """How this defence covered THIS offence (every meeting that season)."""
    from .client import normalize_team
    try:
        s = coverage_season(season)
        if not s:
            return {}
        d = _coverage_frame(s)
        if not len(d):
            return {}
        both = d[(d["defense"] == normalize_team(defense or ""))
                 & (d["offense"] == normalize_team(offense or ""))]
        if len(both) < COV_VS_MIN_PLAYS:
            return {"season": s, "plays": int(len(both)), "basis": "insufficient plays"}
        out = _rates(both)
        out["season"] = s
        return out
    except Exception as exc:  # noqa: BLE001
        log.exception("nfl tendencies: coverage_vs failed for %r v %r: %s",
                      defense, offense, exc)
        return {}


# ── PRESSURE, BOXES AND OFFENSIVE HABITS (FTN weekly charting) ───────────────
def _charting_frame(season: int = None):
    """FTN charting joined to play-by-play for the teams. Cached; rebuilt when
    the weekly file grows (the length is in the key)."""
    from . import client
    import pandas as pd
    season = season or client.current_season()
    try:
        ftn = client.load("ftn_charting", season)
        if not len(ftn):
            return pd.DataFrame(), 0
        key = ("chart_frame", season, len(ftn))
        hit = _memo(key)
        if hit is not None:
            return hit, len(ftn)
        pbp = client.load("play_by_play", season)
        if not len(pbp):
            return pd.DataFrame(), 0
        cols = ["game_id", "play_id", "posteam", "defteam", "play_type", "qb_dropback",
                "rush_attempt", "week"]
        cols = [c for c in cols if c in pbp.columns]
        p = pbp[cols]
        f = ftn.merge(p, left_on=["nflverse_game_id", "nflverse_play_id"],
                      right_on=["game_id", "play_id"], how="inner",
                      suffixes=("", "_pbp"))
        log.info("nfl tendencies: charting frame %s -> %d of %d plays joined "
                 "(weeks %s)", season, len(f), len(ftn),
                 sorted(ftn["week"].dropna().unique().tolist()) if "week" in ftn else "?")
        return _put(key, f), len(ftn)
    except Exception as exc:  # noqa: BLE001
        log.exception("nfl tendencies: charting frame failed: %s", exc)
        return pd.DataFrame(), 0


def _pct(series) -> float:
    try:
        return round(float(series.mean()) * 100, 1) if len(series) else None
    except Exception:  # noqa: BLE001
        return None


def pressure_profile(defense: str, season: int = None) -> dict:
    """Blitz and box habits of a defence this season. {} when unknown."""
    from .client import normalize_team
    try:
        f, _n = _charting_frame(season)
        if not len(f):
            return {}
        tm = normalize_team(defense or "")
        d = f[f["defteam"] == tm]
        if not len(d):
            return {}
        out = {"weeks": sorted(int(w) for w in d["week"].dropna().unique())
               if "week" in d else None}
        db = d[d["qb_dropback"] == 1] if "qb_dropback" in d else d[d["play_type"] == "pass"]
        if len(db):
            out["dropbacks"] = int(len(db))
            out["blitz_rate"] = _pct(db["n_blitzers"].fillna(0) > 0)
            # FTN counts a blitzer as a rusher beyond the front four, so
            # "five or more rushers" is the same number as blitz_rate
            # (measured identical on every defence, 2026 weeks 1-5) and is
            # not kept twice.
            out["rushers_avg"] = round(float(db["n_pass_rushers"].dropna().mean()), 2) \
                if db["n_pass_rushers"].notna().any() else None
        ru = d[d["rush_attempt"] == 1] if "rush_attempt" in d else d[d["play_type"] == "run"]
        ru = ru[ru["n_defense_box"].notna()] if "n_defense_box" in ru else ru.iloc[0:0]
        if len(ru):
            out["rush_plays"] = int(len(ru))
            out["box_avg"] = round(float(ru["n_defense_box"].mean()), 2)
            out["light_box"] = _pct(ru["n_defense_box"] <= LIGHT_BOX)
            out["heavy_box"] = _pct(ru["n_defense_box"] >= HEAVY_BOX)
        return out
    except Exception as exc:  # noqa: BLE001
        log.exception("nfl tendencies: pressure_profile failed for %r: %s", defense, exc)
        return {}


def offense_profile(offense: str, season: int = None) -> dict:
    """An offence's charted habits this season. {} when unknown."""
    from .client import normalize_team
    try:
        f, _n = _charting_frame(season)
        if not len(f):
            return {}
        tm = normalize_team(offense or "")
        o = f[f["posteam"] == tm]
        if not len(o):
            return {}
        db = o[o["qb_dropback"] == 1] if "qb_dropback" in o else o[o["play_type"] == "pass"]
        out = {"plays": int(len(o)), "dropbacks": int(len(db))}
        if len(db):
            out["play_action"] = _pct(db["is_play_action"].fillna(False).astype(bool))
            out["screen"] = _pct(db["is_screen_pass"].fillna(False).astype(bool))
            out["rpo"] = _pct(db["is_rpo"].fillna(False).astype(bool))
        out["motion"] = _pct(o["is_motion"].fillna(False).astype(bool))
        out["no_huddle"] = _pct(o["is_no_huddle"].fillna(False).astype(bool))
        if "qb_location" in o:
            out["shotgun"] = _pct(o["qb_location"].astype(str).str.lower().str.startswith("s"))
        return out
    except Exception as exc:  # noqa: BLE001
        log.exception("nfl tendencies: offense_profile failed for %r: %s", offense, exc)
        return {}


# ── THE ROW'S RECORD ─────────────────────────────────────────────────────────
def tendencies_for(player_team: str, opponent_team: str, season: int = None) -> dict:
    """Everything above for one matchup, compact, for the pick's drivers.

    `def_*`   the opponent's defence: coverage (last available season) and
              pressure/boxes (this season)
    `vs_*`    how that defence covered THIS offence last time (same season as
              def_* coverage)
    `off_*`   the player's own offence's habits this season
    """
    out = {}
    try:
        cov = coverage_profile(opponent_team, season)
        if cov:
            out["cov_season"] = cov.get("season")
            out["def_plays"] = cov.get("plays")
            for k in ("man", "zone", "cover_0", "cover_1", "cover_2", "2_man",
                      "cover_3", "cover_4", "cover_6", "cover_9"):
                if cov.get(k) is not None:
                    out[f"def_{k}"] = cov[k]
            for k in ("league_man", "league_cover_2", "league_cover_3"):
                if cov.get(k) is not None:
                    out[k] = cov[k]
        vs = coverage_vs(opponent_team, player_team, season)
        if vs:
            out["vs_plays"] = vs.get("plays")
            for k in ("man", "cover_2", "cover_3", "cover_4", "cover_1", "cover_0"):
                if vs.get(k) is not None:
                    out[f"vs_{k}"] = vs[k]
        pr = pressure_profile(opponent_team, season)
        if pr:
            out["ftn_weeks"] = pr.get("weeks")
            for k in ("dropbacks", "blitz_rate", "rushers_avg",
                      "rush_plays", "box_avg", "light_box", "heavy_box"):
                if pr.get(k) is not None:
                    out[f"def_{k}"] = pr[k]
        of = offense_profile(player_team, season)
        if of:
            for k in ("dropbacks", "play_action", "screen", "rpo", "motion",
                      "no_huddle", "shotgun"):
                if of.get(k) is not None:
                    out[f"off_{k}"] = of[k]
        return out
    except Exception as exc:  # noqa: BLE001 — a record field must never cost a price
        log.exception("nfl tendencies_for failed (%s v %s): %s", player_team,
                      opponent_team, exc)
        return out
