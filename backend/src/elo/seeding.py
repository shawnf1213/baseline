"""
Level-aware starting ratings (operator calibration ruling, 2026-10-14).

WHY. With every player starting at 1500, Challenger and ITF regulars who win
steadily against other 1500-starters climb past tour players they never meet
often enough to be pulled back — our first replay put Gea 13th and Dietrich
19th on the ATP ladder. The fix the operator asked for: seed a new player from
their official ranking where one exists, otherwise from the level of their
first events, so an ITF debutant does not start equal to a tour player.

HOW THE SEEDS ARE FITTED (no hand-picked numbers). A flat-start replay of the
whole corpus is run first and read in two ways:

  rank curve   for players who hold a current official ranking (Sofascore,
               1–500 per tour) and have at least 10 results: the median
               flat-replay rating by rank band, interpolated on log10(rank).
  level seeds  for each pool (ATP, WTA) and debut level (tour, Challenger,
               ITF): the median flat-replay rating of players whose FIRST
               corpus event was at that level and who have at least 20
               results — the cohort's resting level, which is the
               mean-reversion target a new entrant at that level deserves.

Then the seeded replay uses, for a player seen for the first time:

  1. the rank curve at their current official ranking, when their first
     corpus event is within RECENT_DAYS of the corpus end (a recent debut, so
     today's ranking describes the player at debut well enough) — we hold no
     historical rankings, and seeding a 2021 debut from a 2026 ranking would
     be look-ahead;
  2. otherwise the level seed of their first event;
  3. otherwise 1500.

The fitted table is stored with the ratings (elo_meta.seeding) so the report
and the daily incremental replay use the same seeds.
"""
from __future__ import annotations

import logging
import math
import statistics

logger = logging.getLogger("baseline.elo.seeding")

RECENT_DAYS = 365
RANK_BANDS = [(1, 5), (6, 10), (11, 20), (21, 35), (36, 50), (51, 75), (76, 100),
              (101, 150), (151, 200), (201, 300), (301, 500)]
LEVELS = {"ATP": "tour", "WTA": "tour", "Challenger": "challenger", "WTA 125": "challenger",
          "ITF Men": "itf", "ITF Women": "itf"}


def level_of(category) -> str:
    return LEVELS.get(category or "", "tour")


def fit(flat_players: dict, rankings: dict) -> dict:
    """Read the seed table off a flat-start replay. flat_players is
    Ratings.players; rankings is {player_id: official rank}."""
    # rank curve: median rating per band (both pools together — a rank is a
    # tour-relative position and the pools are rated on the same scale)
    by_band = {b: [] for b in RANK_BANDS}
    for pid, p in flat_players.items():
        rk = rankings.get(pid)
        if rk is None:
            try:
                rk = rankings.get(int(pid))
            except (TypeError, ValueError):
                rk = None
        if rk is None or (p.get("n") or 0) < 10:
            continue
        for b in RANK_BANDS:
            if b[0] <= rk <= b[1]:
                by_band[b].append(float(p["overall"]))
                break
    curve = []
    for b in RANK_BANDS:
        vals = by_band[b]
        if len(vals) >= 3:
            curve.append({"lo": b[0], "hi": b[1], "log_mid": (math.log10(b[0]) + math.log10(b[1])) / 2.0,
                          "elo": round(statistics.median(vals), 1), "n": len(vals)})
    # level seeds per pool
    cohorts = {}
    for pid, p in flat_players.items():
        if (p.get("n") or 0) < 20:
            continue
        key = (p.get("tour") or "?", level_of(p.get("first_category")))
        cohorts.setdefault(key, []).append(float(p["overall"]))
    levels = {}
    for (tour, lvl), vals in cohorts.items():
        if len(vals) >= 10:
            levels[f"{tour}:{lvl}"] = {"elo": round(statistics.median(vals), 1), "n": len(vals)}
    out = {"rank_curve": curve, "levels": levels, "recent_days": RECENT_DAYS}
    logger.info("ELO seeding | rank curve %s | levels %s",
                [(c["lo"], c["hi"], c["elo"], c["n"]) for c in curve], levels)
    return out


def rank_seed(seeds: dict, rank) -> float | None:
    curve = (seeds or {}).get("rank_curve") or []
    if not curve or not isinstance(rank, (int, float)) or rank < 1:
        return None
    x = math.log10(float(rank))
    if x <= curve[0]["log_mid"]:
        return float(curve[0]["elo"])
    if x >= curve[-1]["log_mid"]:
        return float(curve[-1]["elo"])
    for a, b in zip(curve, curve[1:]):
        if a["log_mid"] <= x <= b["log_mid"]:
            t = (x - a["log_mid"]) / max(1e-9, (b["log_mid"] - a["log_mid"]))
            return float(a["elo"] + t * (b["elo"] - a["elo"]))
    return None


def make_seed_fn(seeds: dict, rankings: dict, corpus_end_ts: int):
    """The seed_fn Ratings calls for a first-seen player."""
    recent_cutoff = int(corpus_end_ts or 0) - RECENT_DAYS * 86400
    levels = (seeds or {}).get("levels") or {}

    def seed(pid, tour, first_category, first_ts):
        rk = rankings.get(pid)
        if rk is None:
            try:
                rk = rankings.get(int(pid))
            except (TypeError, ValueError):
                rk = None
        if rk is not None and int(first_ts or 0) >= recent_cutoff:
            v = rank_seed(seeds, rk)
            if v is not None:
                return v
        lv = levels.get(f"{tour}:{level_of(first_category)}")
        if lv:
            return float(lv["elo"])
        return None
    return seed
