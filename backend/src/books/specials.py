"""
Goblins and demons on the Board (FREEZE_LOG 120).

Operator 2026-11-27: "goblins and demons are being shown but not being priced
they should always be priced signifying they're goblins or demons for all
sports but should not populate boards posted in discord at this time".

PrizePicks lists two kinds of alternate line beside, or instead of, its
standard line: a GOBLIN (an easier line that pays less) and a DEMON (a harder
line that pays more). Both can be played MORE only (FREEZE_LOG 5: "over-only by
platform rule"). The books layer keeps them as alternates of the PrizePicks
entry; when PrizePicks lists nothing but goblins/demons for a prop and no other
book has a main line, the card had no line at all ("—") and no price.

What this module does (display only, nothing is recorded):
  lines(g)       the prop's goblin/demon lines, from the group's alternates.
  card_line(g)   for a prop with no main line at any book: the line its card
                 shows. That is the highest goblin, else the lowest demon: the
                 lines nearest PrizePicks' own missing standard line.
  as_card(c, p)  the card in that line's terms: the line, `kind`, `over_only`,
                 the label "… · 👺 Goblin" / "… · 😈 Demon", and the PrizePicks
                 chip at that line. Copies, never the cached group.
  price(...)     our model at each line, through the sport's own entry point:
                   tennis    the board pricer's goblin/demon pass (background,
                             priced_play=False); read here, never computed.
                   nba, nfl  the model's project() at the line, with the
                             schedule this process holds and the injury
                             report the Projections route shares. No game
                             means no price, as on the bot's board. Run by
                             one background worker, never in a request.
                   others    src/sportmodels at the line, for live sports and
                             markets only.
  present(...)   the card's `ours`:
                   - the projection, always;
                   - the lean, the confidence and the edge only when the
                     model makes the OVER the likelier side, the one side
                     PrizePicks takes on these lines;
                   - the chance shown is the model's own P(over) at the line
                     (over_chance), never a confidence calibrated on standard
                     lines; model_lean and model_confidence ride along.

Isolation (NORTH_STAR rule 2; operator: "should not populate boards posted in
discord"):
  - The Discord bot reads none of this. It parses its own PrizePicks board and
    drops goblins and demons before anything is priced (pick_of_day._parse_board,
    nba/lines.py, nfl/lines.py).
  - The books layer's groups and line moves are not changed (main lines only).
  - Nothing is written to the priced-play record, the NBA/NFL priced stores or
    the bias correction.
"""
from __future__ import annotations

import logging
import queue
import sys
import threading
import time

from .schema import player_key

log = logging.getLogger("baseline.books.specials")

KINDS = ("goblin", "demon")
LABEL = {"goblin": "👺 Goblin", "demon": "😈 Demon"}
MEMO_S = 1200.0                  # a goblin/demon price is kept 20 minutes
_memo: dict = {}                 # key -> (at, value)
_lock = threading.Lock()


def _mget(key, ttl: float = MEMO_S):
    with _lock:
        hit = _memo.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1], True
    return None, False


def _mput(key, value):
    with _lock:
        if len(_memo) > 6000:
            for k in sorted(_memo, key=lambda k: _memo[k][0])[:1500]:
                _memo.pop(k, None)
        _memo[key] = (time.time(), value)
    return value


def clear() -> None:
    with _lock:
        _memo.clear()


# ── the lines ────────────────────────────────────────────────────────────────
def lines(g: dict) -> list:
    """[{book, line, kind}] for every goblin/demon line of the prop, by line."""
    out, seen = [], set()
    for b, e in ((g or {}).get("books") or {}).items():
        rows = list(e.get("alts") or [])
        if e.get("kind") in KINDS:
            rows.append({"line": e.get("line"), "kind": e.get("kind")})
        for a in rows:
            if a.get("kind") not in KINDS or a.get("line") is None:
                continue
            k = (b, float(a["line"]), a["kind"])
            if k in seen:
                continue
            seen.add(k)
            out.append({"book": b, "line": float(a["line"]), "kind": a["kind"]})
    out.sort(key=lambda x: (x["line"], x["kind"], x["book"]))
    return out


def card_line(g: dict):
    """The goblin/demon line a prop's card shows when NO book has a main line
    for it: the highest goblin, else the lowest demon. None otherwise."""
    if (g or {}).get("line") is not None:
        return None
    ls = lines(g)
    gob = [x for x in ls if x["kind"] == "goblin"]
    if gob:
        return max(gob, key=lambda x: x["line"])
    dem = [x for x in ls if x["kind"] == "demon"]
    return min(dem, key=lambda x: x["line"]) if dem else None


def as_card(c: dict, pick: dict) -> dict:
    """The card in the goblin/demon line's terms. `c` is the feed's own copy of
    the group; its books are copied before the chip is set, so the cached
    board (and the line moves saved from it) never sees the change."""
    c["line"] = pick["line"]
    c["kind"] = pick["kind"]
    c["over_only"] = True
    c["market_label_base"] = c.get("market_label")
    c["market_label"] = f"{c.get('market_label')} · {LABEL[pick['kind']]}"
    books = dict(c.get("books") or {})
    e = dict(books.get(pick["book"]) or {})
    e.update(line=pick["line"], kind=pick["kind"], over=None, under=None)
    books[pick["book"]] = e
    c["books"] = books
    return c


# ── the price ────────────────────────────────────────────────────────────────
def present(raw: dict, line: float, kind: str, book: str = "prizepicks"):
    """The card's `ours` for a goblin/demon line, or None when unpriced."""
    if not isinstance(raw, dict):
        return None
    try:
        proj = float(raw.get("projection"))
    except (TypeError, ValueError):
        return None
    lean = str(raw.get("lean") or "").upper()
    conf = raw.get("confidence")
    conf = float(conf) if isinstance(conf, (int, float)) and not isinstance(conf, bool) else None
    po = raw.get("p_over")
    po = round(float(po), 4) if isinstance(po, (int, float)) and not isinstance(po, bool) else None
    # THE CHANCE OF THE OVER IS THE MODEL'S OWN P(over) AT THIS LINE. Not the
    # shown confidence: the NBA's is sigmoid(k * logit p) with k ~0.18, fitted on
    # lines at the market's median, and it read a demon 7 rebounds above the
    # projection (raw P(over) 0.06) as a 38% over (11/27); the tennis one is the
    # edge-capped framework number, not a probability. Only a model that gives
    # no P(over) falls back to its confidence (the lean side, 1 - it otherwise).
    if po is not None:
        over = po
    elif conf is not None and lean == "OVER":
        over = conf / 100.0
    elif conf is not None and lean == "UNDER":
        over = 1.0 - conf / 100.0
    else:
        over = None
    is_over = (over >= 0.5) if over is not None else lean == "OVER"
    out = {"projection": round(proj, 2), "line": float(line), "book": book, "kind": kind,
           "over_only": True,
           "lean": "OVER" if is_over else None,
           "confidence": (round(100.0 * over, 1) if over is not None else conf) if is_over else None,
           "edge": round(proj - float(line), 2) if is_over else None,
           "over_chance": round(over, 4) if over is not None else None,
           "p_over": po, "model_lean": lean or None, "model_confidence": conf,
           "priced": True}
    for k in ("opponent", "team", "position", "tipoff", "prop", "player_id", "opponent_id",
              "tour", "surface", "court", "model_version"):
        if raw.get(k) is not None:
            out[k] = raw.get(k)
    return out


def _tennis_table() -> dict:
    """{(player_key, market, line, kind): priced row} from the board pricer's
    goblin/demon pass (src/board_pricer.merge_specials). READ ONLY."""
    hit, ok = _mget(("tennis-table",), ttl=60.0)        # the pricer's table, a minute old at most
    if ok:
        return hit
    out = {}
    try:
        from src import board_pricer, live_board
        from .feed import TENNIS_MARKET
        rows = board_pricer.merge_specials([dict(r) for r in (live_board.live_specials("prizepicks").get("rows") or [])])
        for r in rows:
            mk = TENNIS_MARKET.get(r.get("prop_type"))
            if not mk or r.get("pricing") != "priced":
                continue
            out[(player_key(r.get("player") or ""), mk, float(r.get("line")), (r.get("odds_type") or "").lower())] = {
                "projection": r.get("projection"), "lean": r.get("lean"), "confidence": r.get("confidence"),
                "p_over": r.get("p_over"), "opponent": r.get("opponent"), "tipoff": r.get("starts_at") or None,
                "prop": r.get("prop_type"), "player_id": r.get("player_id"), "opponent_id": r.get("opponent_id"),
                "tour": r.get("tour"), "surface": r.get("surface_used") or r.get("surface"),
                "court": r.get("tournament") or ""}
    except Exception as exc:  # noqa: BLE001
        log.warning("specials: tennis table unavailable: %s", str(exc)[:160])
    return _mput(("tennis-table",), out)


_NBA_SCHED = {"at": 0.0}


def _nba_game(team: str):
    """The game for `team` from the schedule this process holds; one refresh at
    most every 30 minutes when it holds none (never a request per line)."""
    from nba import board as _b, client as _c
    games = _c.upcoming_cached()
    if not games and time.time() - _NBA_SCHED["at"] > 1800:
        _NBA_SCHED["at"] = time.time()
        try:
            games = _c.upcoming(days=3) or []
        except Exception:  # noqa: BLE001
            games = []
    if not team:
        return None
    return _b._game_for(team, _b._team_index(games)) or None


_NBA_INJ = {"inj": None, "at": 0.0}


def _nba_injuries():
    """The injury report main.py shares with the NBA Projections route, so
    this costs no request of its own; a 10-minute copy when main is absent."""
    from nba import client as _c
    m = sys.modules.get("main")
    fn = getattr(m, "_nba_injuries_shared", None) if m is not None else None
    if callable(fn):
        return fn(_c)
    if _NBA_INJ["inj"] is None or time.time() - _NBA_INJ["at"] > 600:
        try:
            _NBA_INJ.update(inj=_c.injuries() or None, at=time.time())
        except Exception:  # noqa: BLE001
            _NBA_INJ.update(inj=None, at=time.time())
    return _NBA_INJ["inj"]


def _nba_price(player: str, prop: str, line: float, team: str):
    from nba import availability as _avail, board as _b, props as _p
    import projshare as _ps
    game = _nba_game(team)
    if not game:
        return None
    inj = _nba_injuries()
    av = _avail.status_for(inj, player, team, _b._et_date(game.get("tipoff")))
    if av.get("status") in _avail.UNAVAILABLE:
        return None
    k = _ps.key_for_game("nba", player, prop, float(line), game)
    res = _ps.store_get(k)
    if res is None:
        res = _p.project(player, prop, line=float(line), game=game, inj=inj)
        if isinstance(res, dict) and res and not res.get("skipped"):
            _ps.store_put(k, res)
    if not isinstance(res, dict) or not res or res.get("skipped"):
        return None
    return dict(res, opponent=game.get("opponent_team") or res.get("opponent"),
                tipoff=game.get("tipoff"), prop=prop)


_NFL_SCHED = {"at": 0.0, "games": []}


def _nfl_price(player: str, prop: str, line: float, team: str):
    from nfl import board as _b, client as _c, props as _p
    import projshare as _ps
    if not team:
        try:
            from nfl import queries as _q
            team = (_q.player_team(player) or "").strip()
        except Exception:  # noqa: BLE001
            team = ""
    if not team:
        return None
    if time.time() - _NFL_SCHED["at"] > 600:
        _NFL_SCHED["at"] = time.time()
        try:
            _NFL_SCHED["games"] = _c.upcoming_week() or []     # memoised 10 min in the client
        except Exception:  # noqa: BLE001
            pass
    game = _b._game_for(team, _b._team_index(_NFL_SCHED["games"])) or None
    if not game:
        return None
    k = _ps.key_for_game("nfl", player, prop, float(line), game)
    res = _ps.store_get(k)
    if res is None:
        res = _p.project(player, prop, line=float(line), game=game) or {}
        if res and not res.get("skipped"):
            _ps.store_put(k, res)
    if not isinstance(res, dict) or not res or res.get("skipped"):
        return None
    wp = _b._win_prob(res)
    # board-identical: the NFL board shows win_prob as the confidence
    return dict(res, confidence=round(wp * 100, 1) if isinstance(wp, float) else None,
                tipoff=game.get("kickoff") or game.get("tipoff"), prop=prop)


# NBA / NFL lines are priced by ONE background worker, never in a request: a
# cold model (the first read after a restart loads a season of logs) took
# longer than the prop page's 20-30 s and cost the page its card (11/27 19:05).
# A request reads the memo; a line not priced yet is queued and shows as
# unpriced until the worker has it (the next feed read, or the prop page's
# short wait in priced_lines).
_jobs: "queue.Queue" = queue.Queue(maxsize=800)
_queued: set = set()
_worker = {"thread": None}


def _ckey(sport: str, g: dict, base: str, line: float) -> tuple:
    return (sport, g.get("player_key") or player_key(g.get("player") or ""), base, float(line), g.get("team") or "")


def _run_jobs() -> None:
    while True:
        key, sport, player, prop, line, team = _jobs.get()
        try:
            fn = _nba_price if sport == "nba" else _nfl_price
            res = fn(player, prop, line, team)
        except Exception as exc:  # noqa: BLE001 — one line never stops the worker
            log.warning("specials: %s %s %s @%s failed: %s", sport, player, prop, line, str(exc)[:160])
            res = None
        _mput(key, res)
        with _lock:
            _queued.discard(key)


def _ensure_worker() -> None:
    t = _worker["thread"]
    if t is not None and t.is_alive():
        return
    t = threading.Thread(target=_run_jobs, name="specials-pricer", daemon=True)
    _worker["thread"] = t
    t.start()


def _classic(sport: str, g: dict, base: str, line: float):
    from .feed import FROM_MARKET
    prop = (FROM_MARKET.get(sport) or {}).get(base)
    if not prop:
        return None
    key = _ckey(sport, g, base, line)
    hit, ok = _mget(key)
    if ok:
        return hit
    with _lock:
        if key in _queued:
            return None
        _queued.add(key)
    try:
        _jobs.put_nowait((key, sport, g.get("player") or "", prop, float(line), (g.get("team") or "").strip()))
    except queue.Full:
        with _lock:
            _queued.discard(key)
        return None
    _ensure_worker()
    return None


def _waiting(sport: str, g: dict, items: list) -> bool:
    with _lock:
        return any(_ckey(sport, g, str(g.get("market") or "").partition(":")[0], x["line"]) in _queued
                   for x in items or [])


def _model(sport: str, g: dict, base: str, line: float):
    key = (sport, g.get("player_key") or player_key(g.get("player") or ""), base, float(line), g.get("opponent") or "")
    hit, ok = _mget(key)
    if ok:
        return hit
    try:
        from src import sportmodels as _sm
        pk = g.get("player_key") or player_key(g.get("player") or "")
        row = dict(g, line=float(line), market=base, player_key=pk)
        res = (_sm.price_board(sport, [row], budget_s=8.0) or {}).get((pk, base))
    except Exception as exc:  # noqa: BLE001
        log.warning("specials: %s %s %s @%s failed: %s", sport, g.get("player"), base, line, str(exc)[:160])
        res = None
    return _mput(key, res)


def price(sport: str, g: dict, items: list, budget_s: float = 10.0) -> dict:
    """{(line, kind): the card's `ours` or None} for the goblin/demon `items`
    of one prop. Lines left when the time budget runs out are None (unpriced
    on this read; the next one fills them)."""
    out = {}
    base, _, only = str((g or {}).get("market") or "").partition(":")
    if only and only != "prizepicks":
        return {(x["line"], x["kind"]): None for x in items or []}
    t_end = time.time() + float(budget_s)
    pk = (g or {}).get("player_key") or player_key((g or {}).get("player") or "")
    for x in items or []:
        raw = None
        if sport == "tennis":
            t = _tennis_table()
            raw = (t.get((pk, base, x["line"], x["kind"]))
                   or t.get((player_key((g or {}).get("player") or ""), base, x["line"], x["kind"])))
        elif time.time() < t_end:
            raw = (_classic(sport, g, base, x["line"]) if sport in ("nba", "nfl")
                   else _model(sport, g, base, x["line"]))
        out[(x["line"], x["kind"])] = present(raw, x["line"], x["kind"], x.get("book") or "prizepicks")
    return out


def priced_lines(sport: str, g: dict, budget_s: float = 12.0, wait_s: float = 8.0) -> list:
    """Every goblin/demon line of the prop with our price: the prop page's
    list. [{book, line, kind, label, ours}]. NBA/NFL lines the worker has not
    priced yet are waited for up to `wait_s`; any still pending show unpriced."""
    ls = lines(g)
    if not ls:
        return []
    pr = price(sport, g, ls, budget_s)
    if sport in ("nba", "nfl") and any(v is None for v in pr.values()) and _waiting(sport, g, ls):
        t_end = time.time() + float(wait_s)
        while time.time() < t_end and _waiting(sport, g, ls):
            time.sleep(0.25)
        pr = price(sport, g, ls, budget_s)
    return [dict(x, label=LABEL[x["kind"]], ours=pr.get((x["line"], x["kind"]))) for x in ls]
