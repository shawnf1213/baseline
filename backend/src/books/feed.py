"""
The revamp's props feed (FREEZE_LOG 104): one card per prop with
  - every book's line and prices (the merged board, aggregate.group),
  - OUR projection where the model priced the prop (the published NBA/NFL
    board: projection, lean, confidence — never recomputed here),
  - hit windows at the consensus line: L5 / L10 / L20 / H2H / SZN, plus the
    last 20 values for the bars.

Read-only. Display data: nothing here changes a projection, a pick or a
record. Sports without a hit-rate source yet return hits None; sports without
a published board return ours None.

The NBA/NFL game logs come from nba/hitrate.py and nfl/hitrate.py's own
readers (_raw, prop_games) — imported, never edited, so the projshare
fingerprint of nba/ and nfl/ does not move.
"""
from __future__ import annotations

import logging
import time

from core import hitrate as H

from . import specials as SP
from .schema import player_key

log = logging.getLogger("baseline.books.feed")

# our board's prop keys -> the books layer's canonical market keys
OUR_MARKET = {
    "nba": {"pts": "points", "reb": "rebounds", "ast": "assists", "fg3m": "threes",
            "pra": "pts_reb_ast", "pr": "pts_reb", "pa": "pts_ast", "ra": "reb_ast",
            "nba_fantasy_pts": "fantasy"},
    "nfl": {"pass_yards": "pass_yds", "rush_yards": "rush_yds",
            "receiving_yards": "rec_yds", "receptions": "receptions"},
}
FROM_MARKET = {s: {v: k for k, v in m.items()} for s, m in OUR_MARKET.items()}
WINDOWS = (("l5", 5), ("l10", 10), ("l20", 20))
_memo = H.Memo(300)

# tennis: the live board's prop types and the hit-rate board's prop keys
TENNIS_MARKET = {"Aces": "aces", "Double Faults": "double_faults", "Total Games": "total_games",
                 "Player Total Games Won": "games_won", "Break Points Won": "bp_won",
                 "Fantasy Score": "tennis_fantasy"}
TENNIS_HIT_MARKET = {"aces": "aces", "total_match_games": "total_games", "double_faults": "double_faults"}


def _tennis_ours() -> dict:
    """The tennis board's stored prices (src/board_pricer) on the live PrizePicks
    market — READ ONLY: nothing is priced, queued or changed here."""
    try:
        from src import board_pricer, live_board
        rows = board_pricer.merge([dict(r) for r in (live_board.live_board("prizepicks").get("rows") or [])])
    except Exception as exc:  # noqa: BLE001
        log.warning("feed: tennis board unavailable: %s", str(exc)[:160])
        return {}
    out = {}
    for r in rows:
        mk = TENNIS_MARKET.get(r.get("prop_type"))
        if not mk or r.get("pricing") != "priced":
            continue
        proj, ln = H.num(r.get("projection")), H.num(r.get("line"))
        out[(player_key(r.get("player") or ""), mk)] = {
            "projection": proj, "line": ln, "book": "prizepicks",
            "lean": str(r.get("lean") or "").upper() or None, "confidence": H.num(r.get("confidence")),
            "edge": (round(proj - ln, 2) if proj is not None and ln is not None else None),
            "opponent": r.get("opponent"), "team": None, "position": None,
            "tipoff": r.get("starts_at") or None, "prop": r.get("prop_type"),
            # what the Projections tool needs to re-run this exact projection
            # ("Full projection"): the ids the pricer resolved and the match
            "player_id": r.get("player_id"), "opponent_id": r.get("opponent_id"),
            "tour": r.get("tour"), "surface": r.get("surface_used") or r.get("surface"),
            "court": r.get("tournament") or ""}
    return out


def _tennis_values() -> dict:
    """{(player_key, market): last values newest first} from the tennis hit-rate
    board (cache-only reads; src/hitrate.py)."""
    hit = _memo.get(("tennis-values",))
    if hit is not None:
        return hit
    out = {}
    try:
        from src import hitrate as _hr
        b = _hr.board("tennis", "prizepicks", 20)
        for r in b.get("rows") or []:
            mk = TENNIS_HIT_MARKET.get(r.get("prop"))
            if mk and r.get("values"):
                out[(player_key(r.get("player") or ""), mk)] = list(r["values"])
    except Exception as exc:  # noqa: BLE001
        log.warning("feed: tennis values unavailable: %s", str(exc)[:160])
    return _memo.put(("tennis-values",), out)


# ── ours ─────────────────────────────────────────────────────────────────────
def ours(sport: str, groups: list = None) -> dict:
    """{(player_key, market): our row} — our model's number for every prop it
    priced on the sport's current slate. Prefers the PrizePicks row, then
    Underdog.

    FREEZE_LOG 107 (operator 11/24: "the logic that provides the lean seems to
    only come from L5, L10, etc, projection logic ... need to be used for every
    sport present"):
      - NBA / NFL: the published board's plays AND every other line the bot's
        scans priced (the nbapp:/nflpp: store, src/nba_priced.py — the latest
        pre-tip pricing), so the Board's lean comes from the model on every
        priced line, not on the posted plays only. The published row wins
        where both exist;
      - the new sports: their model through src/sportmodels.py, live sports and
        markets only (each shown once its backtest passed)."""
    if sport == "tennis":
        return _tennis_ours()
    try:
        from src import sportmodels as _sm
        if sport in _sm.REGISTRY:
            return _sm.price_board(sport, groups or [])
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("feed: %s model unavailable: %s", sport, str(exc)[:160])
        return {}
    if sport not in OUR_MARKET:
        return {}
    out = _published_ours(sport)
    for k, v in _priced_ours(sport).items():
        out.setdefault(k, v)
    return out


def _priced_ours(sport: str) -> dict:
    """Every line the bot's NBA / NFL scans priced for the coming slate(s)
    (src/nba_priced.py, src/nfl_priced.py: one row per (slate, book, player,
    prop), the latest pre-tip pricing). READ ONLY."""
    hit = _memo.get(("priced-ours", sport))
    if hit is not None:
        return hit
    out = {}
    try:
        import datetime as _dt
        from zoneinfo import ZoneInfo
        from src import database
        prefix = {"nba": "nbapp:", "nfl": "nflpp:"}[sport]
        today = _dt.datetime.now(ZoneInfo("America/New_York")).date()
        days = 1 if sport == "nba" else 7                 # the NBA slate is a night; the NFL's a week
        rows = []
        for d in range(days + 1):
            rows.extend(database.cache_values_with_prefix(f"{prefix}{(today + _dt.timedelta(days=d)).isoformat()}:",
                                                          limit=6000) or [])
        rank = {"prizepicks": 0, "underdog": 1}
        for r in rows:
            if r.get("status") not in (None, "pending"):
                continue
            # NBA rows say prop / projection / tipoff; NFL rows prop_type /
            # model_projection / kickoff (11/24 production rows)
            prop = r.get("prop") or r.get("prop_type")
            mk = OUR_MARKET[sport].get(prop)
            proj = H.num(r.get("projection") if r.get("projection") is not None else r.get("model_projection"))
            ln = H.num(r.get("line"))
            if not mk or proj is None or ln is None:
                continue
            k = (player_key(r.get("player") or ""), mk)
            prev = out.get(k)
            if prev and rank.get(prev.get("book"), 9) <= rank.get(r.get("book"), 9):
                continue
            # the Board reads confidence on 0-100; the NFL store keeps it as a
            # probability (0.7671 on 11/24), the NBA store as a percent
            conf = H.num(r.get("confidence"))
            if conf is not None and conf <= 1.0:
                conf = round(conf * 100.0, 1)
            out[k] = {"projection": proj, "line": ln, "book": r.get("book"),
                      "lean": str(r.get("lean") or "").upper() or None,
                      "confidence": conf,
                      "edge": round(proj - ln, 2), "opponent": r.get("opponent") or None,
                      "team": r.get("team") or None, "position": r.get("position") or None,
                      "tipoff": r.get("tipoff") or r.get("kickoff"), "prop": prop, "priced": True}
    except Exception as exc:  # noqa: BLE001
        log.warning("feed: %s priced lines unavailable: %s", sport, str(exc)[:160])
    return _memo.put(("priced-ours", sport), out)


def _published_ours(sport: str) -> dict:
    """The published board's plays (database.nba_board / nfl_board)."""
    try:
        from src import database
        if sport == "nba":
            from nba import board as _b
            rows = database.nba_board(not_before=str(_b.slate_date()))
        else:
            from nfl import board as _b
            rows = database.nfl_board(not_before=str(_b.slate_date()))
    except Exception as exc:  # noqa: BLE001
        log.warning("feed: %s board unavailable: %s", sport, str(exc)[:160])
        return {}
    rank = {"prizepicks": 0, "underdog": 1}
    out = {}
    for r in rows or []:
        mk = OUR_MARKET[sport].get(r.get("prop_type") or r.get("prop"))
        if not mk:
            continue
        k = (player_key(r.get("player") or ""), mk)
        prev = out.get(k)
        if prev and rank.get(prev.get("book"), 9) <= rank.get(r.get("book"), 9):
            continue
        proj = H.num(r.get("model_projection"))
        ln = H.num(r.get("line"))
        out[k] = {"projection": proj, "line": ln, "book": r.get("book"),
                  "lean": str(r.get("lean") or "").upper() or None,
                  "confidence": H.num(r.get("confidence")),
                  "edge": (round(proj - ln, 2) if proj is not None and ln is not None else None),
                  "opponent": r.get("opponent"), "team": r.get("team"),
                  "position": r.get("position"), "tipoff": r.get("tipoff"),
                  "prop": r.get("prop_type") or r.get("prop")}
    return out


# ── hits ─────────────────────────────────────────────────────────────────────
def _window(vals: list, line, n: int) -> dict:
    s = H.summarize(vals, line, n)
    return {"hit": s["hit"], "n": s["n"], "pct": s["pct"]}


_EMPTY_W = {"hit": None, "n": 0, "pct": None}


def _cs2_ctx() -> dict:
    """The CS2 store's player index and teams (esports/cs2), memoised 5 min;
    {} when the store is not bound (no database / ESPORTS_DB_URL)."""
    hit = _memo.get(("cs2-ctx",))
    if hit is not None:
        return hit
    ctx = {}
    try:
        from esports.cs2 import lines as L, store as S
        if not S.ready():
            S.init()
        if S.ready():
            ctx = {"index": L.build_index(S.players()), "teams": S.teams()}
    except Exception as exc:  # noqa: BLE001
        log.warning("feed: cs2 store unavailable: %s", str(exc)[:160])
    return _memo.put(("cs2-ctx",), ctx)


def _cs2_windows(player: str, market: str, line, team: str = None, opponent: str = None):
    """Per-match maps 1(-2) values from bo3.gg's per-map stats (esports/cs2):
    L5/L10/L20, H2H against tonight's opponent, and ALL held as SZN."""
    if line is None:
        return None
    key = ("cs2", player_key(player), market, float(line), opponent or "")
    hit = _memo.get(key)
    if hit is not None:
        return hit or None
    ctx = _cs2_ctx()
    if not ctx:
        return None
    try:
        from esports.cs2 import lines as L, stats as ST, store as S
        if market not in ST.MARKET_STAT:
            return None
        p = L.resolve(player, team, ctx["index"], ctx["teams"])
        if not p:
            _memo.put(key, {})
            return None
        vals = ST.match_values(S.player_maps(player_id=p["id"]), market)
        if not vals:
            _memo.put(key, {})
            return None
        v = [x["value"] for x in vals]
        out = {k: _window(v, line, n) for k, n in WINDOWS}
        opp_id = L.team_id_for(opponent, ctx["teams"]) if opponent else None
        h2h = [x["value"] for x in vals if opp_id is not None and x.get("opponent_id") == opp_id]
        out["h2h"] = _window(h2h, line, len(h2h)) if h2h else dict(_EMPTY_W)
        out["szn"] = _window(v, line, len(v))
        teams = ctx["teams"] or {}
        out["games"] = [{"label": (x.get("date") or "")[5:10].replace("-", "/"),
                         "opponent": (teams.get(x.get("opponent_id")) or {}).get("name") or "",
                         "value": x["value"], "home": None} for x in vals[:20]]
        out["avg10"], out["median10"], out["season_avg"] = H.mean(v[:10]), H.median(v[:10]), H.mean(v)
        out["source"] = "bo3.gg"
        return _memo.put(key, out)
    except Exception as exc:  # noqa: BLE001 — one prop never costs the feed
        log.warning("feed: cs2 hits failed (%s %s): %s", player, market, str(exc)[:160])
        _memo.put(key, {})
        return None


# canonical tennis market -> the classic prop name features.get_history scores
TENNIS_PROP = {"aces": "Aces", "double_faults": "Double Faults", "total_games": "Total Games",
               "games_won": "Player Total Games Won", "bp_won": "Break Points Won",
               "tennis_fantasy": "Fantasy Score"}


def _tennis_windows(player: str, market: str, line, o: dict = None):
    """The current site's tennis read, on the board (operator 11/23: "tennis is
    having issues pulling in L10 szn averages on the surface for the match
    being projected"). The SAME source as the tennis prop page
    (features.get_history): the player's match history
    (get_player_stats_by_surface — the pricer has just read it, so it is cached),
    each match valued by features._history_value, the resolver's own function.
      L5 / L10 / L20  on the match's surface
      H2H             against tonight's opponent, every surface
      SZN             this calendar year, every surface
    Only for a row our pricer resolved (it carries the player id, tour and
    surface); a Fantasy Score row only on the PrizePicks formula."""
    base, _, only = str(market or "").partition(":")
    prop = TENNIS_PROP.get(base)
    o = o or {}
    pid, tour, surf = o.get("player_id"), (o.get("tour") or "ATP"), (o.get("surface") or "")
    if not prop or not pid or line is None or (only and only != "prizepicks"):
        return None
    surf = str(surf).title()
    opp = o.get("opponent") or ""
    key = ("tennis", str(pid), prop, surf, float(line), opp)
    hit = _memo.get(key)
    if hit is not None:
        return hit or None
    try:
        from src import features as F
        data = F.get_player_stats_by_surface(pid, tour) or {}
        field = F.PROP_FIELD.get(prop)
        vals = []                                     # (match, value) newest first
        for m in data.get("all_matches") or []:
            v = F._history_value(m, prop, field, tour)
            if v is not None:
                vals.append((m, v))
        if not vals:
            _memo.put(key, {})
            return None
        on_surf = [(m, v) for m, v in vals if not surf or m.get("surface") == surf]
        sv = [v for _, v in on_surf]
        year = str(time.gmtime().tm_year)
        szn = [v for m, v in vals if str(m.get("date") or "").startswith(year)]
        h2h = [v for m, v in vals if opp and F._same_opponent(opp, m.get("opponent_name") or "")]
        out = {k: _window(sv, line, n) for k, n in WINDOWS}
        out["h2h"] = _window(h2h, line, len(h2h)) if h2h else dict(_EMPTY_W)
        out["szn"] = _window(szn, line, len(szn)) if szn else dict(_EMPTY_W)
        out["games"] = [{"label": str(m.get("date") or "")[5:10].replace("-", "/"),
                         "opponent": m.get("opponent_name") or "", "value": v, "home": None}
                        for m, v in on_surf[:20]]
        out["avg10"], out["median10"] = H.mean(sv[:10]), H.median(sv[:10])
        out["season_avg"] = H.mean(szn)
        out["surface"] = surf or None
        out["source"] = "match history"
        return _memo.put(key, out)
    except Exception as exc:  # noqa: BLE001 — one prop never costs the feed
        log.warning("feed: tennis hits failed (%s %s): %s", player, market, str(exc)[:160])
        _memo.put(key, {})
        return None


def _nhl_windows(player: str, market: str, line, team: str = None, opponent: str = None):
    """The NHL's own game logs (src/books/nhl_logs): L5/L10/L20, H2H against
    tonight's opponent, this season as SZN."""
    if line is None:
        return None
    key = ("nhl", player_key(player), market, float(line), opponent or "")
    hit = _memo.get(key)
    if hit is not None:
        return hit or None
    try:
        from . import nhl_logs
        gs = nhl_logs.games(player, market, team)
        if not gs:
            _memo.put(key, {})
            return None
        cur = nhl_logs.season_now()
        v = [g["value"] for g in gs]
        out = {k: _window(v, line, n) for k, n in WINDOWS}
        from .schema import team_key
        opp, opp_k = (opponent or "").upper(), team_key(opponent or "", "nhl")
        h2h = [g["value"] for g in gs if opp and ((g.get("opponent") or "").upper() == opp
                                                  or (opp_k and team_key(g.get("opponent_name") or "", "nhl") == opp_k))]
        szn = [g["value"] for g in gs if g.get("season") == cur]
        out["h2h"] = _window(h2h, line, len(h2h)) if h2h else dict(_EMPTY_W)
        out["szn"] = _window(szn, line, len(szn)) if szn else dict(_EMPTY_W)
        out["games"] = [{"label": g["label"], "opponent": g.get("opponent"), "value": g["value"],
                         "home": g.get("home")} for g in gs[:20]]
        out["avg10"], out["median10"], out["season_avg"] = H.mean(v[:10]), H.median(v[:10]), H.mean(szn)
        out["source"] = "NHL"
        return _memo.put(key, out)
    except Exception as exc:  # noqa: BLE001
        log.warning("feed: nhl hits failed (%s %s): %s", player, market, str(exc)[:160])
        _memo.put(key, {})
        return None


def _dota_windows(player: str, market: str, line, team: str = None):
    """OpenDota series (src/books/dota_logs): maps 1+2 of each tournament
    series, L5/L10/L20 and everything held as SZN. No H2H: the player's game
    list carries no opponent."""
    if line is None:
        return None
    key = ("dota2", player_key(player), market, float(line))
    hit = _memo.get(key)
    if hit is not None:
        return hit or None
    try:
        from . import dota_logs
        gs = dota_logs.games(player, market, team)
        if not gs:
            _memo.put(key, {})
            return None
        v = [g["value"] for g in gs]
        out = {k: _window(v, line, n) for k, n in WINDOWS}
        out["h2h"] = dict(_EMPTY_W)
        out["szn"] = _window(v, line, len(v))
        out["games"] = [{"label": g["label"], "opponent": "", "value": g["value"], "home": None} for g in gs[:20]]
        out["avg10"], out["median10"], out["season_avg"] = H.mean(v[:10]), H.median(v[:10]), H.mean(v)
        out["source"] = "OpenDota"
        return _memo.put(key, out)
    except Exception as exc:  # noqa: BLE001
        log.warning("feed: dota hits failed (%s %s): %s", player, market, str(exc)[:160])
        _memo.put(key, {})
        return None


def windows(sport: str, player: str, market: str, line, opponent: str = None, team: str = None) -> dict:
    """L5/L10/L20/H2H/SZN over-rates at `line`, the last 20 games for the bars,
    the averages. None when the sport has no game-log source or no games."""
    if sport == "cs2":
        return _cs2_windows(player, market, line, team, opponent)
    if sport == "nhl":
        return _nhl_windows(player, market, line, team, opponent)
    if sport == "dota2":
        return _dota_windows(player, market, line, team)
    if sport == "tennis":
        vals = _tennis_values().get((player_key(player), market))
        if not vals or line is None:
            return None
        out = {k: _window(vals, line, n) for k, n in WINDOWS}
        out["h2h"] = {"hit": None, "n": 0, "pct": None}
        out["szn"] = {"hit": None, "n": 0, "pct": None}
        out["games"] = [{"label": f"M{i + 1}", "opponent": "", "value": v, "home": None}
                        for i, v in enumerate(vals[:20])]
        out["avg10"], out["median10"], out["season_avg"] = H.mean(vals[:10]), H.median(vals[:10]), None
        return out
    prop = FROM_MARKET.get(sport, {}).get(market)
    if not prop or line is None:
        return None
    key = (sport, player_key(player), market, float(line), opponent or "")
    hit = _memo.get(key)
    if hit is not None:
        return hit or None
    try:
        if sport == "nba":
            from nba import hitrate as NH, client as C
        else:
            from nfl import hitrate as NH, client as C
        gs = NH.prop_games(NH._raw(player), prop, line)
        if not gs:
            _memo.put(key, {})
            return None
        try:
            cur = C.season_str(C.current_season())
        except Exception:  # noqa: BLE001
            cur = gs[0].get("season")
        opp = opponent
        try:
            opp = C.normalize_team(opponent) if opponent else None
        except Exception:  # noqa: BLE001
            pass
        vals = [g["value"] for g in gs]
        out = {k: _window(vals, line, n) for k, n in WINDOWS}
        h2h = [g["value"] for g in gs if opp and g.get("opponent") == opp]
        szn = [g["value"] for g in gs if g.get("season") == cur]
        out["h2h"] = _window(h2h, line, len(h2h)) if h2h else {"hit": None, "n": 0, "pct": None}
        out["szn"] = _window(szn, line, len(szn)) if szn else {"hit": None, "n": 0, "pct": None}
        out["games"] = [{"label": g.get("label"), "opponent": g.get("opponent"), "value": g["value"],
                         "home": g.get("home")} for g in gs[:20]]
        out["avg10"] = H.mean(vals[:10])
        out["season_avg"] = H.mean(szn)
        out["median10"] = H.median(vals[:10])
        _memo.put(key, out)
        return out
    except Exception as exc:  # noqa: BLE001 — one prop never costs the feed
        log.warning("feed: hits failed (%s %s %s): %s", sport, player, market, str(exc)[:160])
        _memo.put(key, {})
        return None


# ── cards ────────────────────────────────────────────────────────────────────
def best_ev(g: dict):
    """The better of the two sides' EV at their best price, or None."""
    out = None
    for sd in ("over", "under"):
        b = (g.get("best") or {}).get(sd)
        if not b:
            continue
        v = (((g.get("ev") or {}).get(b["book"]) or {}).get(sd) or {}).get("ev")
        if v is not None and (out is None or v > out):
            out = v
    return out


def rank(groups: list, mine: dict) -> list:
    """The feed's order before it is cut to a page: the props our model priced
    first, then the best value against the sharp line, then the most books."""
    def key(g):
        base = g["market"].partition(":")[0]
        has = (g["player_key"], base) in mine
        ev = best_ev(g)
        return (0 if has else 1, -(ev if ev is not None else -1.0), -int(g.get("n_books") or 0))
    return sorted(groups or [], key=key)


def cards(sport: str, groups: list, budget_s: float = 40.0, mine: dict = None) -> list:
    """The merged board's rows with `ours` and `hits` attached. Hit windows are
    computed until the time budget runs out; the rest carry hits None and fill
    on the next call (memoised 5 min)."""
    mine = ours(sport, groups) if mine is None else mine
    t_end = time.time() + budget_s
    # the goblin/demon cards' prices get their own share of the time (FREEZE_LOG 120)
    sp_end = time.time() + min(15.0, budget_s / 2.0)
    out = []
    for g in groups or []:
        c = dict(g)
        base, _, only = g["market"].partition(":")
        o = mine.get((g["player_key"], base)) or mine.get((player_key(g["player"]), base))
        if only and o and o.get("book") != only:
            o = None                         # our fantasy number is on another app's formula
        # GOBLINS AND DEMONS (FREEZE_LOG 120): a prop no book prices at a main
        # line ("—" until now) shows its PrizePicks goblin/demon line, labelled,
        # with our model's price at THAT line (src/books/specials.py).
        pick = SP.card_line(g)
        if pick:
            SP.as_card(c, pick)
            o = SP.price(sport, g, [pick], max(0.0, sp_end - time.time())).get((pick["line"], pick["kind"]))
        c["ours"] = o
        opp = (o or {}).get("opponent") or g.get("opponent")
        hit_market = base if (not only or only == "prizepicks") else None
        if sport == "tennis":
            # our line where we priced it: the windows describe the number on the row
            at = (o or {}).get("line") or c.get("line")
            c["hits"] = _tennis_windows(g["player"], g["market"], at, o) if time.time() < t_end else None
        else:
            at = c.get("line")
            c["hits"] = (windows(sport, g["player"], hit_market, at, opp, g.get("team"))
                         if hit_market and time.time() < t_end else None)
        if isinstance(c["hits"], dict):
            c["hits"] = dict(c["hits"], at=at)          # the line the windows were counted at
        out.append(c)
    return out
