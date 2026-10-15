"""
Our own tennis Elo — Signal 2 of FREEZE_LOG entry 17 (shadow).

Operator ruling 2026-10-14: calculate overall and surface-specific Elo for ATP
and WTA ourselves, from match results we collect, with a standard method and
surface blending for small samples; include Challenger and ITF players; never
read Tennis Abstract's Elo pages.

THE METHOD (standard tennis Elo, the FiveThirtyEight / Tennis Abstract family):

    expected  E_a = 1 / (1 + 10 ** ((R_b - R_a) / 400))
    update    R_a += K_a * (S_a - E_a),  S_a = 1 for a win, 0 for a loss
    K         K = 250 / (n + 5) ** 0.4   where n = that player's matches so far
              (a new player moves fast — K ≈ 131 on debut — and settles toward
              K ≈ 25 by 200 matches; no margin-of-victory term)
    start     LEVEL-AWARE since the operator's 2026-10-14 calibration ruling
              (src/elo/seeding.py): a new player is seeded from their official
              ranking where one exists and their debut is recent, otherwise
              from the level of their first event (tour / Challenger / ITF),
              with the seed values fitted from our own flat-start replay. A
              flat 1500 start remains the fallback when nothing is known.
    surfaces  one overall rating from every match, and one rating per surface
              (Hard — indoor and outdoor together, Clay, Grass) from that
              surface's matches only, each with its own K schedule.
    retired   a retirement counts as a result (the match was played to a
              decision); walkovers, cancellations and postponements do not.

SURFACE BLENDING FOR SMALL SAMPLES. The surface rating of a player with few
matches on that surface says little, so the rating used for a match is

    R_used = w * R_surface + (1 - w) * R_overall,   w = n_surface / (n_surface + 20)

so a player with 20 surface matches sits halfway between the two and one with
80 is at 80 % surface. The blend is applied at READ time (prediction), never
inside the update, so the stored ratings stay clean.

ATP and WTA are computed in one pass but can never meet, so they are two
independent pools sharing one code path.

Nothing here is applied to a member-facing number; the shadow block logs it.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timezone

logger = logging.getLogger("baseline.elo")

START = 1500.0
K_NUM, K_OFF, K_POW = 250.0, 5.0, 0.4
BLEND_N = 20.0                      # surface sample at which the blend is 50/50
SURFACES = ("Hard", "Clay", "Grass")


def k_factor(n: int) -> float:
    return K_NUM / (float(n) + K_OFF) ** K_POW


def expected(r_a: float, r_b: float) -> float:
    return 1.0 / (1.0 + 10.0 ** ((r_b - r_a) / 400.0))


def _surface_key(surface) -> str | None:
    s = (surface or "").strip().lower()
    if not s or s in ("unknown", "none"):
        return None
    if "grass" in s:
        return "Grass"
    if "clay" in s:
        return "Clay"
    if "hard" in s or "carpet" in s or "indoor" in s:
        return "Hard"
    return None


class Ratings:
    """Mutable rating store for one pass. players[pid] = {
        "name", "tour", "overall", "n", "Hard", "n_Hard", "Clay", "n_Clay",
        "Grass", "n_Grass", "last_ts", "first_ts", "first_category", "start",
        "peak" }

    `seed_fn(pid, tour, first_category, first_ts) -> float | None` supplies a
    level-aware starting rating for a player seen for the first time; None or
    no seed_fn means START (1500)."""

    def __init__(self, seed_fn=None):
        self.players: dict = {}
        self.seed_fn = seed_fn

    def _p(self, pid, name=None, tour=None, category=None, ts=0) -> dict:
        p = self.players.get(pid)
        if p is None:
            start = START
            if self.seed_fn is not None:
                try:
                    s = self.seed_fn(pid, tour, category, ts)
                    if isinstance(s, (int, float)) and 800.0 <= float(s) <= 2600.0:
                        start = float(s)
                except Exception:  # noqa: BLE001
                    start = START
            p = {"name": name, "tour": tour, "overall": start, "n": 0, "last_ts": 0,
                 "first_ts": int(ts or 0), "first_category": category, "start": start, "peak": start}
            for s in SURFACES:
                p[s] = start
                p["n_" + s] = 0
            self.players[pid] = p
        else:
            if name and not p.get("name"):
                p["name"] = name
            if tour and not p.get("tour"):
                p["tour"] = tour
        return p

    def update(self, winner_id, loser_id, surface, ts: int = 0,
               winner_name=None, loser_name=None, tour=None, category=None) -> None:
        w = self._p(winner_id, winner_name, tour, category, ts)
        l = self._p(loser_id, loser_name, tour, category, ts)
        # overall
        e_w = expected(w["overall"], l["overall"])
        kw, kl = k_factor(w["n"]), k_factor(l["n"])
        w["overall"] += kw * (1.0 - e_w)
        l["overall"] += kl * (0.0 - (1.0 - e_w))
        w["n"] += 1
        l["n"] += 1
        # surface
        s = _surface_key(surface)
        if s:
            e_ws = expected(w[s], l[s])
            kws, kls = k_factor(w["n_" + s]), k_factor(l["n_" + s])
            w[s] += kws * (1.0 - e_ws)
            l[s] += kls * (0.0 - (1.0 - e_ws))
            w["n_" + s] += 1
            l["n_" + s] += 1
        for p in (w, l):
            if ts and ts > p["last_ts"]:
                p["last_ts"] = ts
            if p["overall"] > p["peak"]:
                p["peak"] = p["overall"]

    def pre_match(self, a_id, b_id, surface=None) -> float | None:
        """P(a beats b) from the CURRENT state, i.e. before an update — used by
        the replay to record the pre-match expectation of a target event."""
        if a_id not in self.players or b_id not in self.players:
            return None
        return win_prob(self.rating(a_id, surface), self.rating(b_id, surface))

    # ── reads ────────────────────────────────────────────────────────────────
    def rating(self, pid, surface=None) -> dict | None:
        """Blended rating for prediction, with the parts it came from."""
        p = self.players.get(pid)
        if p is None:
            return None
        s = _surface_key(surface)
        out = {"overall": round(p["overall"], 1), "n": p["n"], "peak": round(p["peak"], 1),
               "last_ts": p["last_ts"], "name": p.get("name"), "tour": p.get("tour"),
               "start": round(p.get("start", START), 1)}
        if s:
            n_s = p["n_" + s]
            w = n_s / (n_s + BLEND_N) if n_s else 0.0
            out.update({"surface": s, "surface_rating": round(p[s], 1), "n_surface": n_s,
                        "blend_w": round(w, 3),
                        "used": round(w * p[s] + (1.0 - w) * p["overall"], 1)})
        else:
            out.update({"surface": None, "surface_rating": None, "n_surface": 0,
                        "blend_w": 0.0, "used": round(p["overall"], 1)})
        return out


def run(matches, seed_fn=None) -> Ratings:
    """Replay a chronologically ordered iterable of result dicts:
        {winner_id, loser_id, surface, start_timestamp, winner_name, loser_name, tour, category}
    """
    r = Ratings(seed_fn=seed_fn)
    n = 0
    for m in matches:
        try:
            r.update(m["winner_id"], m["loser_id"], m.get("surface"), int(m.get("start_timestamp") or 0),
                     m.get("winner_name"), m.get("loser_name"), m.get("tour"), m.get("category"))
            n += 1
        except Exception:  # noqa: BLE001
            continue
    logger.info("ELO | replayed %d results for %d players", n, len(r.players))
    return r


def win_prob(r_a: dict | None, r_b: dict | None) -> float | None:
    """P(a beats b) from two `rating()` reads (surface-blended `used`)."""
    if not r_a or not r_b:
        return None
    return expected(float(r_a["used"]), float(r_b["used"]))


_LADDER: dict = {}          # tour -> (read_at, sorted ratings desc)
_LADDER_TTL = 3600.0


def rank_of(tour: str, overall: float) -> int | None:
    """Position of `overall` on the tour's active ladder (1 = highest), read
    from the stored ratings and memoised an hour. The opponent-strength use
    of Signal 2 turns this into the same rank tiers the posted weighting
    uses, where the official-rankings lookup has nothing."""
    import bisect
    import time as _t
    if not tour or not isinstance(overall, (int, float)):
        return None
    at, ladder = _LADDER.get(tour, (0.0, None))
    if ladder is None or (_t.time() - at) > _LADDER_TTL:
        try:
            from .. import database
            ladder = database.tennis_elo_ratings_list(tour)
        except Exception:  # noqa: BLE001
            ladder = []
        _LADDER[tour] = (_t.time(), ladder)
    if not ladder:
        return None
    asc = ladder[::-1]                      # ascending for bisect
    above = len(asc) - bisect.bisect_right(asc, float(overall))
    return above + 1


def inactive(r: dict | None, now_ts: float | None = None, days: int = 365) -> bool:
    """A rating nobody has tested for a year is stale, and the shadow log says so."""
    if not r or not r.get("last_ts"):
        return True
    now_ts = now_ts or datetime.now(timezone.utc).timestamp()
    return (now_ts - float(r["last_ts"])) > days * 86400.0
