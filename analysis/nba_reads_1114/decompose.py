"""Re-price every graded single-stat NBA line with the PRODUCTION projector,
walk-forward (game logs strictly before the slate; the defence/pace tables built
from those games only; ESPN's pre-game spread and total), once in full and once
with each game term switched off, to measure each term's effective factor on
that line:

    pace       ratings.pace_factor
    defence    ratings.opponent_factor + ratings.shot_factors (points/threes)
    market     market.factor (team implied total)
    home       usage.home_factor

Teammates, opponents' absences and position defence are NOT recomputed (they
need that night's injury report); their stored factors ride along from the row.
Writes decomp.json: one record per (version, slate, player, prop). OFFLINE apart
from the files already fetched (logs, odds); nothing is posted anywhere.
"""
import json
import math
import os
import sys
import time

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
LOGS = os.getenv("NBA_LOGS", r"D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94"
                             r"\scratchpad\status1114\logs")
RAW = os.getenv("NBAPP_RAW", r"D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94"
                             r"\scratchpad\status1114\nbapp_raw.json")
os.environ["NBA_CACHE_DIR"] = LOGS
sys.path.insert(0, r"E:\baseline\backend")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import logging  # noqa: E402
logging.disable(logging.WARNING)

from nba import client, props, ratings, market, usage, matchup  # noqa: E402

VERSIONS = ("2026.10.22-fair-edge", "2026.10.27-opponent-absences", "2026.10.28-absence-fit",
            "2026.10.31-matchup", "2026.11.03-calibrated")
PROPS = ("pts", "reb", "ast", "fg3m")

# ── frames: player logs, and team logs built from them (same columns) ────────
FR = {}
for s in (2026, 2027):
    p = pd.read_parquet(os.path.join(LOGS, f"player_game_logs_{s}.parquet"))
    p["game_date"] = pd.to_datetime(p["game_date"])
    FR[("player_game_logs", s)] = client._add_key(p)
    cols = ["pts", "reb", "ast", "fg3m", "fga", "fgm", "fg3a", "fta", "oreb", "tov", "min"]
    t = (p.groupby(["game_id", "team_abbreviation", "game_date"], as_index=False)[cols].sum())
    FR[("team_game_logs", s)] = t
CUTOFF = {"d": None}
_EMPTY = pd.DataFrame()


def fake_load(dataset="player_game_logs", season=None, pre=False, max_age=None):
    season = season or client.current_season()
    if pre:
        return _EMPTY
    df = FR.get((dataset, season))
    if df is None:
        return _EMPTY
    if season == 2027 and CUTOFF["d"] is not None:
        df = df[df["game_date"] < CUTOFF["d"]]
    return df


client.load = fake_load
client.current_season = lambda today=None: 2027

_mods = []
for name in ("ratings", "usage", "matchup", "opponents", "teammates", "absences", "shots", "market", "rotation"):
    try:
        _mods.append(__import__(f"nba.{name}", fromlist=[name]))
    except Exception:  # noqa: BLE001
        pass


def clear_caches():
    for m in _mods:
        for k, v in list(vars(m).items()):
            if isinstance(v, dict) and k.startswith("_") and any(w in k for w in ("cache", "table", "memo", "mem")):
                v.clear()


# usage memo (the expensive part); keyed on everything that changes it
_orig_usage = usage.player_usage
_umemo = {}


def memo_usage(player, season=None, as_of=None, preseason=False, team=None, version=None):
    k = (player, season, str(as_of), preseason, team, version)
    if k not in _umemo:
        _umemo[k] = _orig_usage(player, season=season, as_of=as_of, preseason=preseason, team=team, version=version)
    return _umemo[k]


usage.player_usage = memo_usage
# position defence is taken from the stored row, never recomputed here
matchup.adjust = lambda *a, **k: {"applied": False, "factors": {}, "basis": "off (stored factor used)"}

ORIG = {"pace": ratings.pace_factor, "opp": ratings.opponent_factor, "shot": ratings.shot_factors,
        "market": market.factor, "home": usage.home_factor}
NEUT_SHOT = {k: {"factor": 1.0, "rank": None, "allowed": None, "league": None} for k in ("fg2a", "fg3a", "fta", "p2")}


def set_terms(pace=True, defence=True, mk=True, home=True):
    ratings.pace_factor = ORIG["pace"] if pace else (lambda *a, **k: {"factor": 1.0, "basis": "off", "rank": None})
    ratings.opponent_factor = ORIG["opp"] if defence else (
        lambda *a, **k: {"factor": 1.0, "basis": "off", "rank": None, "by_position": False})
    ratings.shot_factors = ORIG["shot"] if defence else (lambda *a, **k: {**NEUT_SHOT, "basis": "off"})
    market.factor = ORIG["market"] if mk else (lambda *a, **k: {"factor": 1.0, "basis": "off"})
    usage.home_factor = ORIG["home"] if home else (lambda *a, **k: {"factor": 1.0, "basis": "off"})


ODDS = json.load(open(os.path.join(HERE, "odds.json"), encoding="utf-8"))
games_by_date = {}
for gid, g in ODDS.items():
    games_by_date.setdefault(g["date"], []).append(g)
ALIAS = {"GS": "GSW", "SA": "SAS", "NY": "NYK", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS", "PHO": "PHX", "BRK": "BKN"}


def game_for(team, slate):
    tm = ALIAS.get(str(team or "").upper(), str(team or "").upper())
    for g in games_by_date.get(slate, []):
        if tm in (g["home"], g["away"]):
            opp = g["away"] if tm == g["home"] else g["home"]
            return {"opponent_team": opp, "player_team": tm, "home_abbr": g["home"], "away_abbr": g["away"],
                    "spread_home": g["spread_home"], "total": g["total"], "tipoff": g["tipoff"],
                    "scheduled": True, "preseason": False}
    return None


D = json.load(open(RAW, encoding="utf-8"))["rows"]
best = {}
for r in D:
    if (r.get("model_version") in VERSIONS and r.get("status") == "graded" and r.get("prop") in PROPS
            and isinstance(r.get("actual"), (int, float)) and isinstance(r.get("projection_mean"), (int, float))):
        k = (r["model_version"], r["slate_date"], r["player"], r["prop"])
        if k not in best or r.get("book") == "prizepicks":
            best[k] = r
todo = sorted(best.values(), key=lambda r: r["slate_date"])
if os.getenv("LIMIT"):
    todo = todo[:int(os.getenv("LIMIT"))]
print("lines to decompose:", len(todo), flush=True)


def mean_of(out):
    if not out or out.get("skipped"):
        return None
    v = out.get("projection_mean") if isinstance(out.get("projection_mean"), (int, float)) else out.get("projection")
    return float(v) if isinstance(v, (int, float)) else None


res = []
t0 = time.time()
cur_slate = None
for i, r in enumerate(todo):
    if r["slate_date"] != cur_slate:
        cur_slate = r["slate_date"]
        CUTOFF["d"] = pd.Timestamp(cur_slate)
        clear_caches()
        _umemo.clear()
    g = game_for(r.get("team"), r["slate_date"])
    if g is None:
        continue
    vals = {}
    for mode, kw in (("full", {}), ("no_pace", {"pace": False}), ("no_def", {"defence": False}),
                     ("no_mk", {"mk": False}), ("no_home", {"home": False}),
                     ("base", {"pace": False, "defence": False, "mk": False, "home": False})):
        set_terms(**kw)
        try:
            out = props.project(r["player"], r["prop"], line=None, game=g, season=2027,
                                as_of=r["slate_date"], inj={}, position=None)
        except Exception:  # noqa: BLE001
            out = None
        vals[mode] = mean_of(out)
    set_terms()
    if any(v is None or v <= 0 for v in vals.values()):
        continue
    af = r.get("absence_fit") or {}
    pdf = r.get("position_defence") or {}
    res.append({"version": r["model_version"], "slate": r["slate_date"], "book": r.get("book"), "player": r["player"],
                "prop": r["prop"], "line": r.get("line"), "actual": r["actual"], "pm_live": r["projection_mean"],
                "fair_live": r.get("fair_line"), "edge": r.get("edge"), "edge_sd": r.get("edge_sd"),
                "lean": r.get("lean"), "qualified": r.get("qualified"),
                **{f"p_{k}": v for k, v in vals.items()},
                "f_team": (af.get("m") or 1.0) * (af.get(r["prop"]) or 1.0) if af else 1.0,
                "f_pos": (pdf.get(r["prop"]) if (pdf.get("applied") and isinstance(pdf.get(r["prop"]), (int, float)))
                          else 1.0),
                "opp_delta": r.get("opp_absent_delta") or 0.0,
                "spread": g["spread_home"], "total": g["total"]})
    if (i + 1) % 500 == 0:
        print(f"  {i + 1} / {len(todo)} done, kept {len(res)}, {time.time() - t0:.0f}s", flush=True)
json.dump(res, open(os.path.join(HERE, "decomp.json"), "w", encoding="utf-8"))
print("kept", len(res), "of", len(todo), f"in {time.time() - t0:.0f}s")
