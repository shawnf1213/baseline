"""
Elo vs the de-vigged market, on the picks we actually posted (operator,
2026-10-14 / 2026-10-15): how far apart are they, where do they disagree
most, and which one the results favoured.

Two entry points, both run inside the backend:

  run(days)   the one-off window report (first run 2026-10-15 over 14 days);
              summary in the durable cache under `elo_market_compare`.
  running()   the RUNNING LINE for the Monday log: cumulative since
              RUNNING_SINCE (2026-10-01, the start of the first report's
              window), so the first value reproduces that report and every
              week adds to the same sample. Under `elo_market_running`.

Where each probability comes from, per pick:

  logged      the shadow signal's own pick-time values (picks.signals.elo:
              elo_wp, and the market read the posted blend used). Fully
              prospective — what we knew when the pick was made. Every pick
              since Phase 2 shipped (2026-10-14 18:15 ET) has them.
  replayed    for earlier picks: a fresh seeded replay of the corpus that
              records each target match's expectation BEFORE its result is
              applied (no look-ahead through the match), against the market
              probability the pick recorded in model_inputs. Caveat stated in
              the report: the seeds are fitted on the whole corpus, so a
              replayed row has mild look-ahead in the rating SCALE, not in
              the match.

Scoring is per MATCH (several picks on one match count once; a logged row
beats a replayed one for the same match) and per pick (to compare with the
first report). Every figure is also split by model_version (operator,
2026-10-15: no comparison pools picks across model versions). Elo and the
market do not depend on the model version, but the picks — and so which
matches are in the sample — do.

Posted picks carry no player ids, so each pick is matched to its corpus event
by normalised names and the pick's date (±2 days).
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.elo.compare")

RUNNING_SINCE = os.getenv("ELO_MARKET_SINCE", "2026-10-01")


def _norm(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", " ", s.lower()).strip()


def _key(name: str) -> str:
    parts = _norm(name).split()
    return (parts[-1] + " " + parts[0][0]) if len(parts) >= 2 else (parts[0] if parts else "")


def _json(s):
    if isinstance(s, dict):
        return s
    try:
        return json.loads(s or "{}") or {}
    except Exception:  # noqa: BLE001
        return {}


def _p01(v):
    if not isinstance(v, (int, float)):
        return None
    v = float(v)
    return v / 100.0 if v > 1.0 else v


def _index_events(lo_day: str, hi_day: str) -> dict:
    from .. import database
    by_pair = {}
    for e in database.tennis_matches_between(lo_day, hi_day):
        by_pair.setdefault(frozenset((_key(e["home_name"]), _key(e["away_name"]))), []).append(e)
    return by_pair


def _match_event(p: dict, by_pair: dict, now: datetime):
    cands = by_pair.get(frozenset((_key(p["player"]), _key(p["opponent"])))) or []
    pday = (p.get("generated_at") or now).strftime("%Y-%m-%d")
    best = None
    for e in cands:
        if abs((datetime.strptime(e["day"], "%Y-%m-%d") - datetime.strptime(pday, "%Y-%m-%d")).days) <= 2:
            if best is None or e["day"] >= best["day"]:
                best = e
    return best


def _replay_prematch(events: dict) -> dict:
    """{event_id: {"home_wp", "home_rating", "away_rating"}} from a seeded
    replay that snapshots each target event before applying its result."""
    from .. import database
    from . import Ratings
    from .seeding import make_seed_fn
    if not events:
        return {}
    meta = database.cache_get("elo_meta") or {}
    seeds = meta.get("seeding") or {}
    try:
        from ..api.sofascore_client import get_current_rankings
        rankings = get_current_rankings() or {}
    except Exception:  # noqa: BLE001
        rankings = {}
    corpus_end = int(meta.get("last_ts") or datetime.now(timezone.utc).timestamp())
    r = Ratings(seed_fn=make_seed_fn(seeds, rankings, corpus_end) if seeds else None)
    pre = {}
    for m in database.tennis_matches_iter(since_ts=0):
        eid = m.get("event_id")
        if eid in events:
            ev = events[eid]
            h, a = ev["home_id"], ev["away_id"]
            ts = int(m.get("start_timestamp") or 0)
            r._p(h, ev["home_name"], m.get("tour"), m.get("category"), ts)
            r._p(a, ev["away_name"], m.get("tour"), m.get("category"), ts)
            pre[eid] = {"home_wp": r.pre_match(h, a, ev.get("surface")),
                        "home_rating": r.rating(h, ev.get("surface")),
                        "away_rating": r.rating(a, ev.get("surface"))}
        r.update(m["winner_id"], m["loser_id"], m.get("surface"), int(m.get("start_timestamp") or 0),
                 m.get("winner_name"), m.get("loser_name"), m.get("tour"), m.get("category"))
    return pre


def _rows(picks: list, now: datetime, lo_day: str) -> tuple:
    """Per-pick rows with both probabilities and the match outcome.
    Returns (rows, counts)."""
    by_pair = _index_events(lo_day, now.strftime("%Y-%m-%d"))
    counts = {"picks": len(picks), "no_market": 0, "unmatched": 0, "logged": 0, "replayed": 0}
    pending_replay = []        # (pick, event, market, model)
    rows = []
    for p in picks:
        ev = _match_event(p, by_pair, now)
        sig = _json(p.get("signals"))
        elo = sig.get("elo") if isinstance(sig.get("elo"), dict) else {}
        mi = _json(p.get("model_inputs"))
        logged_elo = _p01(elo.get("elo_wp")) if not elo.get("missing") else None
        logged_mkt = _p01((elo.get("inputs") or {}).get("market_p")) if logged_elo is not None else None
        mi_mkt = _p01(mi.get("market_wp"))
        if logged_elo is None and mi_mkt is None:
            counts["no_market"] += 1
            continue
        if ev is None:
            counts["unmatched"] += 1
            continue
        player_is_home = _key(p["player"]) == _key(ev["home_name"])
        player_won = (ev["winner"] == 1) == player_is_home
        base = {"event_id": ev["event_id"], "date": ev["day"], "player": p["player"], "opponent": p["opponent"],
                "generated_at": (p["generated_at"].isoformat(timespec="seconds")
                                 if isinstance(p.get("generated_at"), datetime) else p.get("generated_at")),
                "prop": p.get("prop_type"), "line": p.get("line"), "pick_result": p.get("result"),
                "model_version": p.get("model_version") or "pre-a2", "player_won": player_won,
                "tournament": ev.get("tournament"), "category": ev.get("category"),
                "_player_is_home": player_is_home, "_event": ev}
        if logged_elo is not None and logged_mkt is not None:
            rows.append(dict(base, source="logged", elo_wp=round(logged_elo, 4), market_wp=round(logged_mkt, 4),
                             elo_n=((elo.get("inputs") or {}).get("player") or {}).get("n")))
            counts["logged"] += 1
        elif mi_mkt is not None:
            pending_replay.append((base, mi_mkt))
        else:
            counts["no_market"] += 1
    if pending_replay:
        pre = _replay_prematch({b["event_id"]: b["_event"] for b, _ in pending_replay})
        for b, mkt in pending_replay:
            snap = pre.get(b["event_id"])
            if not snap or snap.get("home_wp") is None:
                counts["unmatched"] += 1
                continue
            hw = snap["home_wp"]
            elo_wp = hw if b["_player_is_home"] else 1.0 - hw
            rows.append(dict(b, source="replayed", elo_wp=round(elo_wp, 4), market_wp=round(mkt, 4),
                             elo_n=((snap["home_rating"] if b["_player_is_home"] else snap["away_rating"]) or {}).get("n")))
            counts["replayed"] += 1
    for r_ in rows:
        r_.pop("_event", None)
        r_.pop("_player_is_home", None)
        r_["gap_pts"] = round(100.0 * (r_["elo_wp"] - r_["market_wp"]), 1)
    return rows, counts


def _per_match(rows: list) -> list:
    best = {}
    for r_ in rows:
        k = r_["event_id"]
        if k not in best or (best[k]["source"] == "replayed" and r_["source"] == "logged"):
            best[k] = r_
    return list(best.values())


def _score(rows: list) -> dict:
    if not rows:
        return {"n": 0}
    y = [1.0 if r_["player_won"] else 0.0 for r_ in rows]

    def brier(k):
        return round(sum((r_[k] - yy) ** 2 for r_, yy in zip(rows, y)) / len(rows), 4)

    def logloss(k):
        tot = 0.0
        for r_, yy in zip(rows, y):
            pr = min(0.99, max(0.01, r_[k]))
            tot += -math.log(pr if yy else 1.0 - pr)
        return round(tot / len(rows), 4)

    gaps = [r_["gap_pts"] for r_ in rows]
    absg = sorted(abs(g) for g in gaps)
    corr = None
    if len(rows) >= 5:
        xs = [r_["market_wp"] for r_ in rows]
        ys = [r_["elo_wp"] for r_ in rows]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        syy = sum((v - my) ** 2 for v in ys)
        sxy = sum((x - mx) * (v - my) for x, v in zip(xs, ys))
        corr = round(sxy / math.sqrt(sxx * syy), 3) if sxx > 0 and syy > 0 else None
    be, bm = brier("elo_wp"), brier("market_wp")
    return {"n": len(rows), "brier_elo": be, "brier_market": bm, "brier_diff": round(be - bm, 4),
            "logloss_elo": logloss("elo_wp"), "logloss_market": logloss("market_wp"),
            "mean_gap_pts_signed": round(sum(gaps) / len(gaps), 2),
            "mean_abs_gap_pts": round(sum(absg) / len(absg), 2),
            "median_abs_gap_pts": round(absg[len(absg) // 2], 2),
            "share_within_5_pts": round(sum(1 for g in absg if g <= 5) / len(absg), 3),
            "share_over_15_pts": round(sum(1 for g in absg if g > 15) / len(absg), 3),
            "correlation": corr}


def _split(rows: list, key: str) -> dict:
    out = {}
    for r_ in rows:
        out.setdefault(r_.get(key) or "?", []).append(r_)
    return {k: _score(v) for k, v in sorted(out.items())}


def _report(picks: list, now: datetime, lo_day: str, label: dict, rows_out: list = None) -> dict:
    rows, counts = _rows(picks, now, lo_day)
    if rows_out is not None:
        rows_out.extend(rows)
    matches = _per_match(rows)
    return dict(label, **{
        "counts": counts,
        "per_match": _score(matches),
        "per_pick": _score(rows),
        "per_match_by_source": _split(matches, "source"),
        "per_match_by_model_version": _split(matches, "model_version"),
        "per_pick_by_model_version": _split(rows, "model_version"),
        # By the event's corpus category (ATP, WTA, Challenger, WTA 125, ITF),
        # so a corpus change — WTA 125 added 2026-10-15 — can be read on the
        # matches it touched apart from the ones it did not.
        "per_match_by_category": _split(matches, "category"),
        "biggest_disagreements": sorted(matches, key=lambda r_: -abs(r_["gap_pts"]))[:12],
        "at": now.isoformat(timespec="seconds"),
        "caveat": ("replayed rows use seeds fitted on the whole corpus (mild look-ahead in the rating scale, "
                   "none through the match); logged rows are the pick-time values"),
    })


def run(days: int = 14) -> dict:
    from .. import database
    now = datetime.now(timezone.utc)
    picks = database.picks_recent(days)
    out = _report(picks, now, (now - timedelta(days=days + 2)).strftime("%Y-%m-%d"), {"days": days})
    # Back-compatible flat keys (the first report read these).
    pm = out["per_pick"]
    out.update({"picks_matched": pm.get("n"), "matches_compared": out["per_match"].get("n"),
                "brier_elo": pm.get("brier_elo"), "brier_market": pm.get("brier_market"),
                "logloss_elo": pm.get("logloss_elo"), "logloss_market": pm.get("logloss_market"),
                "mean_abs_gap_pts": pm.get("mean_abs_gap_pts"), "mean_gap_pts_signed": pm.get("mean_gap_pts_signed")})
    database.cache_set("elo_market_compare", out)
    logger.info("ELO compare | %s", {k: v for k, v in out.items() if k != "biggest_disagreements"})
    return out


def running(since: str = None) -> dict:
    """The running line: cumulative since RUNNING_SINCE, plus the last 7 days."""
    from .. import database
    now = datetime.now(timezone.utc)
    since = since or RUNNING_SINCE
    since_dt = datetime.strptime(since, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    picks = database.picks_recent(since=since_dt)
    lo_day = (since_dt - timedelta(days=2)).strftime("%Y-%m-%d")
    rows = []
    out = _report(picks, now, lo_day, {"since": since}, rows_out=rows)
    week_lo = (now - timedelta(days=7)).isoformat(timespec="seconds")
    rows_wk = [r_ for r_ in rows if (r_.get("generated_at") or "") >= week_lo[:19]]
    out["last_7_days_per_match"] = _score(_per_match(rows_wk))
    database.cache_set("elo_market_running", out)
    logger.info("ELO running | since %s | per match %s | by source %s", since, out["per_match"],
                out["per_match_by_source"])
    return out
