"""
Elo vs the de-vigged market, on the picks we actually posted (operator,
2026-10-14): how far apart are they, where do they disagree most, and which
one the results favoured. Runs inside the backend as a job; stores its
summary in the durable cache (elo_market_compare) for the admin status.

Posted picks carry no player ids, so each pick is matched to the corpus by
normalised names and the pick's date (±2 days). The pre-match Elo expectation
comes from a fresh seeded replay that records the expectation of each target
event BEFORE applying its result — no look-ahead through the match itself.
"""
from __future__ import annotations

import json
import logging
import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.elo.compare")


def _norm(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", " ", s.lower()).strip()


def _key(name: str) -> str:
    parts = _norm(name).split()
    return (parts[-1] + " " + parts[0][0]) if len(parts) >= 2 else (parts[0] if parts else "")


def run(days: int = 14) -> dict:
    from .. import database
    from . import Ratings
    from .seeding import make_seed_fn

    picks = database.picks_recent(days)
    now = datetime.now(timezone.utc)
    lo_day = (now - timedelta(days=days + 2)).strftime("%Y-%m-%d")
    events = database.tennis_matches_between(lo_day, now.strftime("%Y-%m-%d"))
    # index events by (normalised pair, day)
    by_pair = {}
    for e in events:
        k = frozenset((_key(e["home_name"]), _key(e["away_name"])))
        by_pair.setdefault(k, []).append(e)

    targets = {}      # event_id -> list of pick dicts
    unmatched = 0
    for p in picks:
        mi = {}
        try:
            mi = json.loads(p.get("model_inputs") or "{}") or {}
        except Exception:  # noqa: BLE001
            mi = {}
        mkt = mi.get("market_wp")
        if not isinstance(mkt, (int, float)):
            continue
        if mkt > 1.0:
            mkt = mkt / 100.0
        k = frozenset((_key(p["player"]), _key(p["opponent"])))
        cands = by_pair.get(k) or []
        pday = (p.get("generated_at") or now).strftime("%Y-%m-%d")
        best = None
        for e in cands:
            if abs((datetime.strptime(e["day"], "%Y-%m-%d") - datetime.strptime(pday, "%Y-%m-%d")).days) <= 2:
                if best is None or e["day"] >= best["day"]:
                    best = e
        if best is None:
            unmatched += 1
            continue
        player_is_home = _key(p["player"]) == _key(best["home_name"])
        targets.setdefault(best["event_id"], []).append(
            {"pick": p, "market": float(mkt), "model": mi.get("model_wp"), "player_is_home": player_is_home,
             "event": best})

    # seeded replay with pre-match snapshots of the target events
    meta = database.cache_get("elo_meta") or {}
    seeds = meta.get("seeding") or {}
    rankings = {}
    try:
        from ..api.sofascore_client import get_current_rankings
        rankings = get_current_rankings() or {}
    except Exception:  # noqa: BLE001
        rankings = {}
    corpus_end = int(meta.get("last_ts") or now.timestamp())
    r = Ratings(seed_fn=make_seed_fn(seeds, rankings, corpus_end) if seeds else None)
    pre = {}
    for m in database.tennis_matches_iter(since_ts=0):
        eid = m.get("event_id")
        if eid in targets:
            # expectation for the HOME player before this result
            ev = targets[eid][0]["event"]
            h, a = ev["home_id"], ev["away_id"]
            # make sure both exist (a debutant gets their seed here)
            r._p(h, ev["home_name"], m.get("tour"), m.get("category"), int(m.get("start_timestamp") or 0))
            r._p(a, ev["away_name"], m.get("tour"), m.get("category"), int(m.get("start_timestamp") or 0))
            pre[eid] = {"home_wp": r.pre_match(h, a, ev.get("surface")),
                        "home_rating": r.rating(h, ev.get("surface")), "away_rating": r.rating(a, ev.get("surface"))}
        r.update(m["winner_id"], m["loser_id"], m.get("surface"), int(m.get("start_timestamp") or 0),
                 m.get("winner_name"), m.get("loser_name"), m.get("tour"), m.get("category"))

    rows = []
    for eid, lst in targets.items():
        snap = pre.get(eid)
        if not snap or snap.get("home_wp") is None:
            continue
        for t in lst:
            elo_wp = snap["home_wp"] if t["player_is_home"] else 1.0 - snap["home_wp"]
            ev = t["event"]
            player_won = (ev["winner"] == 1) == t["player_is_home"]
            p = t["pick"]
            rows.append({
                "date": ev["day"], "player": p["player"], "opponent": p["opponent"], "prop": p["prop_type"],
                "line": p.get("line"), "pick_result": p.get("result"),
                "market_wp": round(t["market"], 4), "elo_wp": round(elo_wp, 4),
                "model_wp": (round(float(t["model"]), 4) if isinstance(t["model"], (int, float)) else None),
                "gap_pts": round(100.0 * (elo_wp - t["market"]), 1), "player_won": player_won,
                "elo_n": ((snap["home_rating"] if t["player_is_home"] else snap["away_rating"]) or {}).get("n"),
                "tournament": ev.get("tournament"), "category": ev.get("category"),
            })

    def brier(key):
        vals = [((r_["%s" % key] - (1.0 if r_["player_won"] else 0.0)) ** 2) for r_ in rows]
        return round(sum(vals) / len(vals), 4) if vals else None

    def logloss(key):
        tot = 0.0
        for r_ in rows:
            pr = min(0.99, max(0.01, r_[key]))
            tot += -math.log(pr if r_["player_won"] else 1.0 - pr)
        return round(tot / len(rows), 4) if rows else None

    gaps = [r_["gap_pts"] for r_ in rows]
    absg = [abs(g) for g in gaps]
    # unique matches (many picks share a match)
    uniq = {}
    for r_ in rows:
        uniq.setdefault((r_["date"], frozenset((_key(r_["player"]), _key(r_["opponent"])))), r_)
    urows = list(uniq.values())
    ugaps = [abs(r_["gap_pts"]) for r_ in urows]
    corr = None
    if len(urows) >= 5:
        xs = [r_["market_wp"] for r_ in urows]; ys = [r_["elo_wp"] for r_ in urows]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        sxx = sum((x - mx) ** 2 for x in xs); syy = sum((y - my) ** 2 for y in ys)
        sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        corr = round(sxy / math.sqrt(sxx * syy), 3) if sxx > 0 and syy > 0 else None
    out = {
        "days": days, "picks_with_market": sum(len(v) for v in targets.values()) + unmatched,
        "picks_matched": len(rows), "picks_unmatched": unmatched, "matches_compared": len(urows),
        "mean_gap_pts_signed": (round(sum(gaps) / len(gaps), 2) if gaps else None),
        "mean_abs_gap_pts": (round(sum(absg) / len(absg), 2) if absg else None),
        "median_abs_gap_pts": (round(sorted(absg)[len(absg) // 2], 2) if absg else None),
        "matches_mean_abs_gap_pts": (round(sum(ugaps) / len(ugaps), 2) if ugaps else None),
        "share_within_5_pts": (round(sum(1 for g in ugaps if g <= 5) / len(ugaps), 3) if ugaps else None),
        "share_over_15_pts": (round(sum(1 for g in ugaps if g > 15) / len(ugaps), 3) if ugaps else None),
        "correlation_matches": corr,
        "brier_market": brier("market_wp"), "brier_elo": brier("elo_wp"),
        "logloss_market": logloss("market_wp"), "logloss_elo": logloss("elo_wp"),
        "biggest_disagreements": sorted(urows, key=lambda r_: -abs(r_["gap_pts"]))[:12],
        "at": now.isoformat(timespec="seconds"),
    }
    database.cache_set("elo_market_compare", out)
    logger.info("ELO compare | %s", {k: v for k, v in out.items() if k != "biggest_disagreements"})
    return out
