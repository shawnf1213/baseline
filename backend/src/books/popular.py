"""
Popular (FREEZE_LOG 104): what the pick'em crowd is playing.

  PrizePicks  attributes.trending_count on a projection (how many entries
              have it — up to tens of thousands), standard lines only;
  Sleeper     pick_stats on a line: {counts: {over, under, total}, popularity}.

Both come from payloads the books layer already holds (core.prizepicks's
shared board, src/books/sleeper's cached lines): no extra requests. Joined to
the merged board in the route, so each popular prop shows every book's price.
Display data only.
"""
from __future__ import annotations

import logging

from .schema import player_key

log = logging.getLogger("baseline.books.popular")


def prizepicks_trending(sport: str) -> dict:
    """{(player_key, market): {"count", "line", "player"}} — standard lines."""
    out = {}
    try:
        from core.prizepicks import board as _board
        from . import prizepicks as P
        js = _board(caller="books-popular") or {}
        inc = js.get("included") or []
        leagues = {i.get("id"): (i.get("attributes") or {}).get("name") for i in inc if i.get("type") == "league"}
        people = {i.get("id"): i.get("attributes") or {} for i in inc if i.get("type") == "new_player"}
        for p in js.get("data") or []:
            a = p.get("attributes") or {}
            n = a.get("trending_count")
            if not n or (a.get("odds_type") or "") != "standard":
                continue
            rel = p.get("relationships") or {}
            if P._LEAGUES.get(leagues.get(((rel.get("league") or {}).get("data") or {}).get("id"))) != sport:
                continue
            mk = P._market(sport, a.get("stat_type"))
            pl = people.get(((rel.get("new_player") or {}).get("data") or {}).get("id")) or {}
            if not mk or pl.get("combo"):
                continue
            name = pl.get("display_name") or pl.get("name") or ""
            k = (player_key(name), mk)
            if k[0] and int(n) > (out.get(k) or {}).get("count", 0):
                out[k] = {"count": int(n), "line": a.get("line_score"), "player": name}
    except Exception as exc:  # noqa: BLE001
        log.warning("popular: prizepicks trending unavailable (%s): %s", sport, str(exc)[:160])
    return out


def sleeper_crowd(sport: str) -> dict:
    """{(player_key, market): {"over", "under", "total", "popularity", "line"}}."""
    out = {}
    try:
        from . import sleeper as S
        ss = S._SLEEPER_SPORT.get(sport)
        stat_map = S._STATS.get(sport, {})
        if not ss or not stat_map:
            return out
        people = S.players(sport)
        for ln in S.lines():
            if ln.get("sport") != ss or ln.get("subject_type") != "player":
                continue
            ps = ln.get("pick_stats") or {}
            c = ps.get("counts") or {}
            mk = stat_map.get(ln.get("wager_type"))
            if not mk or not c.get("total"):
                continue
            name = S._name(sport, people.get(str(ln.get("subject_id"))) or {})
            k = (player_key(name), mk)
            line = next((o.get("outcome_value") for o in ln.get("options") or [] if o.get("outcome_value") is not None), None)
            if k[0] and int(c.get("total") or 0) > (out.get(k) or {}).get("total", 0):
                out[k] = {"over": int(c.get("over") or 0), "under": int(c.get("under") or 0),
                          "total": int(c.get("total") or 0), "popularity": ps.get("popularity"), "line": line}
    except Exception as exc:  # noqa: BLE001
        log.warning("popular: sleeper crowd unavailable (%s): %s", sport, str(exc)[:160])
    return out


def popular(sport: str, groups: list, limit: int = 60) -> list:
    """The board's rows with a `popular` block, most-played first: PrizePicks
    entries first, Sleeper's pick count as the tie-break and the crowd's side."""
    pp = prizepicks_trending(sport)
    sl = sleeper_crowd(sport)
    out = []
    for g in groups or []:
        k = (g["player_key"], g["market"])
        a, b = pp.get(k), sl.get(k)
        if not a and not b:
            continue
        crowd = None
        if b and b["total"]:
            crowd = {"over": round(b["over"] / b["total"], 3), "under": round(b["under"] / b["total"], 3),
                     "picks": b["total"], "line": b["line"]}
        out.append(dict(g, popular={"prizepicks": a, "sleeper": b, "crowd": crowd,
                                    "score": (a or {}).get("count", 0) + (b or {}).get("total", 0) * 50}))
    out.sort(key=lambda r: -r["popular"]["score"])
    return out[:limit]
