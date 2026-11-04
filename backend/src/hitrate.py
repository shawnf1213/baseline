"""
Hit rates across the sports — what /api/hitrate and /api/hitrate/board answer,
and the tennis adapter (operator 2026-11-03: "most likely will only be
effective for nba and nfl since tennis lines like break points dont exist, but
player aces do at times, and total games exist, sometimes double faults as
well" — so tennis covers Aces, Total Games and Double Faults only).

  player(sport, ...)   one player and prop: every game we hold (newest first)
                       with the fields the graph's filters need, the L{n} read,
                       the season average, the matchup grade, the context chips.
  board(sport, book)   tonight's board for one sport and book: every line with
                       its L{n} strip, count and matchup grade — the
                       "Props Today" list in one request, never one per row.

The NBA and NFL reads live in nba/hitrate.py and nfl/hitrate.py, over the board
rows the bot already published (database.nba_board / nfl_board). Tennis reads
the live market the backend already parses (live_board) with the ids the board
pricer resolved, and the match records the projection already cached.

TENNIS, WHAT A MATCH IS. A finished singles match from the player's Sofascore
history (get_player_stats_by_surface — the same records /api/history reads),
valued by features._history_value, the resolver's own function. A match that
ended early (a retirement) is left out: PrizePicks DNPs an unfinished prop that
had not already cleared, so it was never a miss. The L10 strip is on the match
surface when it is known, as the prop page's tennis L10 is. On the board the
history is read CACHE-ONLY (memory, then the durable copy): the pricer has just
fetched every priced player, and a list must never fan out into a hundred
Sofascore requests. A player not cached shows no strip rather than a fetch.

TENNIS, THE GRADE. Aces only: the opponent's returner factor from the ace
ratings (src/ace_ratings — servers hit `supp` x their usual aces against him),
ranked among every returner with enough matches on the surface, 1 = the
toughest. Total Games and Double Faults have no opponent measure of that kind,
so they carry no grade rather than an invented one.

Cached (a few minutes per board and per player); read-only; never raises.
"""

import logging
import time

from core import hitrate as H

logger = logging.getLogger("baseline.hitrate")

SPORTS = ("nba", "nfl", "tennis")
BOOKS = ("prizepicks", "underdog")
TENNIS_PROPS = {"Aces": "aces", "Total Games": "total_match_games",
                "Double Faults": "double_faults"}
TENNIS_SHORT = {"Aces": "Aces", "Total Games": "Games", "Double Faults": "DF"}
BOARD_TTL = 300
PLAYER_TTL = 300
ACE_RET_MIN = 5.0           # decayed matches on the surface a returner needs to be ranked
ACE_RANK_TTL = 3600

_boards = H.Memo(BOARD_TTL)
_players = H.Memo(PLAYER_TTL)
_ace_ranks = H.Memo(ACE_RANK_TTL)


def empty(sport: str, player: str = "", prop: str = "", line=None, n: int = H.DEFAULT_N,
          reason: str = "") -> dict:
    """The answer when there is nothing to show — the same keys as a real one."""
    return {"sport": sport, "player": player, "prop": prop, "prop_label": prop,
            "line": H.num(line), "opponent": None, "games": [], "strip": [], "hit": None,
            "n": 0, "pct": None, "graph_avg": None, "season_avg": None,
            "season": {"key": None, "label": "", "n": 0}, "role": None,
            "h2h": {"opponent": None, "n": 0}, "matchup": {"label": "matchup", "grade": None},
            "context": [], "ready": False, "reason": reason}


# ── TENNIS ───────────────────────────────────────────────────────────────────
def _short_date(iso: str) -> str:
    try:
        _, m, d = str(iso)[:10].split("-")
        return f"{int(m)}/{int(d)}"
    except Exception:  # noqa: BLE001
        return ""


def _peek_stats(player_id):
    """The player's cached match records, or None. NEVER FETCHES: the newest
    in-memory bucket the Sofascore client holds, then its durable copy."""
    try:
        pid = int(player_id)
    except (TypeError, ValueError):
        return None
    try:
        from src.api import sofascore_client as sc
        state = sc.st.session_state
        prefix = f"ss_surface_v6_{pid}_"
        best, best_b = None, -1
        for k in list(state.keys()):
            if not str(k).startswith(prefix):
                continue
            try:
                b = int(str(k).rsplit("_", 1)[1])
            except (ValueError, IndexError):
                continue
            v = state.get(k) or {}
            if v.get("all_matches") and b > best_b:
                best, best_b = v, b
        if best is not None:
            return best
        d = sc._player_surface_from_db(pid)
        return d if d and d.get("all_matches") else None
    except Exception as exc:  # noqa: BLE001 — Rule 2
        logger.warning("hitrate: tennis cache peek failed for %s: %s", player_id, str(exc)[:120])
        return None


def _fetch_stats(player_id, tour: str):
    """The player's match records, fetched when not cached — for ONE player
    (the graph), never for a board."""
    try:
        from src.api.sofascore_client import get_player_stats_by_surface
        return get_player_stats_by_surface(str(player_id), tour or "ATP") or None
    except Exception as exc:  # noqa: BLE001 — Rule 2
        logger.warning("hitrate: tennis stats unavailable for %s: %s", player_id, str(exc)[:120])
        return None


def tennis_games(stats: dict, prop: str, tour: str = "", line=None) -> list:
    """Every finished match with a value for `prop`, newest first."""
    from src import features
    field = TENNIS_PROPS.get(prop)
    out = []
    if not field or not stats:
        return out
    for m in stats.get("all_matches") or []:
        if not isinstance(m, dict) or m.get("match_ended_early"):
            continue
        v = features._history_value(m, prop, field, tour)
        if v is None:
            continue
        day = str(m.get("date") or "")[:10]
        out.append({"date": day, "label": _short_date(day), "season": day[:4],
                    "opponent": m.get("opponent_name") or "",
                    "opponent_id": str(m.get("opponent_id") or "") or None,
                    "surface": m.get("surface") or "", "tournament": m.get("tournament") or "",
                    "won": bool(m.get("won")), "value": round(float(v), 1),
                    "hit": H.hit_of(v, line)})
    return out


def _same_name(a: str, b: str) -> bool:
    try:
        from src import features
        return features._same_opponent(features._norm(a or ""), features._norm(b or ""))
    except Exception:  # noqa: BLE001
        return False


def _ace_returners(surface: str) -> dict:
    """{player id: returner factor} on `surface` for every returner with
    ACE_RET_MIN decayed matches there. {} when the ratings are not built."""
    surf = surface if surface in ("Hard", "Clay", "Grass") else "Hard"
    hit = _ace_ranks.get(surf)
    if hit is not None:
        return hit
    out = {}
    try:
        from src import ace_ratings as A
        r = A._ratings() or {}
        for pid in (r.get("players") or {}):
            lk = A.lookup(None, pid, surf, "ATP")
            if lk and float(lk.get("n_ret_surf") or 0.0) >= ACE_RET_MIN:
                out[str(pid)] = float(lk["supp"])
    except Exception as exc:  # noqa: BLE001 — Rule 2
        logger.warning("hitrate: ace ratings unavailable: %s", str(exc)[:120])
        return {}
    if out:
        _ace_ranks.put(surf, out)
    return out


def tennis_grade(prop: str, opponent_id, surface: str) -> dict:
    out = {"label": "matchup", "grade": None, "rank": None, "of": None, "basis": ""}
    if prop != "Aces":
        out["basis"] = "no opponent measure for this prop"
        return out
    vals = _ace_returners(surface)
    oid = str(opponent_id or "")
    if not vals or oid not in vals:
        out["basis"] = "no returner rating for this opponent on this surface"
        return out
    ranks = H.rank_map(vals, tough_low=True)
    rank, of, supp = ranks[oid], len(ranks), vals[oid]
    out.update(grade=H.grade_for_rank(rank, of), rank=rank, of=of, ratio=round(supp, 4),
               basis=(f"servers hit {supp * 100:.0f}% of their usual aces against him on "
                      f"{surface or 'hard'} — #{rank} of {of} returners, 1 = toughest"))
    return out


def tennis_player(player: str, prop: str, line=None, n: int = H.DEFAULT_N,
                  opponent: str = "", player_id: str = "", opponent_id: str = "",
                  tour: str = "", surface: str = "", cached_only: bool = False) -> dict:
    base = empty("tennis", player, prop, line, n)
    base["prop_label"] = prop
    if prop not in TENNIS_PROPS or not player:
        base["reason"] = "tennis hit rates cover Aces, Total Games and Double Faults"
        return base
    n, ln = H.clamp_n(n), H.num(line)
    try:
        pid, tr = str(player_id or ""), (tour or "").upper()
        if not pid:
            from src import features
            p = features.resolve_player(player, tr) or {}
            pid, tr = str(p.get("id") or ""), (p.get("tour") or tr or "ATP")
        if not pid:
            base["reason"] = "player not found"
            return base
        stats = _peek_stats(pid) if cached_only else (_peek_stats(pid) or _fetch_stats(pid, tr))
        allg = tennis_games(stats or {}, prop, tr, ln)
        surf = (surface or "").title()
        on = [g for g in allg if g["surface"] == surf] if surf else allg
        s = H.summarize([g["value"] for g in on], ln, n)
        year = time.strftime("%Y")
        season_vals = [g["value"] for g in allg if g["season"] == year]
        h2h = [g for g in allg if (opponent_id and g.get("opponent_id") == str(opponent_id))
               or (not opponent_id and opponent and _same_name(opponent, g["opponent"]))]
        mu = tennis_grade(prop, opponent_id, surf) if opponent_id else {"label": "matchup", "grade": None}
        ctx = []
        if mu.get("rank"):
            ctx.append(H.chip("returner", "Opp aces allowed", mu["rank"], mu["of"],
                              value=f"{mu['ratio'] * 100:.0f}% of norm", note=mu.get("basis")))
        base.update(
            opponent=opponent or None, games=allg, strip=s["strip"], hit=s["hit"], n=s["n"],
            pct=s["pct"], graph_avg=s["avg"], season_avg=H.mean(season_vals),
            season={"key": year, "label": year, "n": len(season_vals)},
            # The surface is the tennis "role" filter, ON by default: the
            # strip above is on it.
            role=({"key": "surface", "op": "eq", "value": surf, "label": f"On {surf.lower()}",
                   "default": True} if surf else None),
            h2h={"opponent": opponent or None, "n": len(h2h),
                 "opponent_id": str(opponent_id) if opponent_id else None},
            matchup=mu, context=ctx, player_id=pid, tour=tr, surface=surf or None,
            ready=bool(allg), reason="" if allg else ("not cached yet" if cached_only else "no matches"))
        return base
    except Exception:  # noqa: BLE001 — Rule 2
        logger.exception("hitrate: tennis player failed (%s %s)", player, prop)
        return base


def tennis_board_rows(rows: list, n: int = H.DEFAULT_N) -> list:
    """The live tennis board (board_pricer.merge's rows) -> hit-rate rows for
    Aces, Total Games and Double Faults, cache-only."""
    out = []
    for r in rows or []:
        try:
            prop = r.get("prop_type")
            if prop not in TENNIS_PROPS or not r.get("player_id"):
                continue
            surf = (r.get("surface_used") or r.get("surface") or "").title()
            res = tennis_player(r.get("player") or "", prop, r.get("line"), n,
                                opponent=r.get("opponent") or "", player_id=r.get("player_id"),
                                opponent_id=r.get("opponent_id") or "", tour=r.get("tour") or "",
                                surface=surf, cached_only=True)
            on = [g for g in res["games"] if g["surface"] == surf] if surf else res["games"]
            out.append({
                "sport": "tennis", "player": r.get("player") or "", "team": r.get("tour") or "",
                "opponent": r.get("opponent") or "", "matchup": "",
                "start": r.get("start_timestamp"), "slate_date": None, "book": r.get("book"),
                "prop": prop, "prop_label": prop, "line": H.num(r.get("line")),
                "lean": str(r.get("lean") or "").upper() or None,
                "projection": H.num(r.get("projection")), "confidence": H.num(r.get("confidence")),
                "strip": res["strip"], "hit": res["hit"], "n": res["n"], "pct": res["pct"],
                "avg": res["graph_avg"], "values": [g["value"] for g in on[:H.clamp_n(n)]],
                "season_avg": res["season_avg"],
                "grade": res["matchup"].get("grade"), "grade_rank": res["matchup"].get("rank"),
                "grade_of": res["matchup"].get("of"),
                "player_id": str(r.get("player_id")), "opponent_id": str(r.get("opponent_id") or "") or None,
                "tour": r.get("tour") or "", "surface": surf or None,
                "over_price": r.get("over_price"), "under_price": r.get("under_price"),
            })
        except Exception as exc:  # noqa: BLE001 — one row never costs the board
            logger.warning("hitrate: tennis board row failed (%s): %s", r.get("player"), str(exc)[:160])
    return out


# ── DISPATCH ─────────────────────────────────────────────────────────────────
def player(sport: str, player: str = "", prop: str = "", line=None, n: int = H.DEFAULT_N,
           opponent: str = "", position: str = "", player_id: str = "", opponent_id: str = "",
           tour: str = "", surface: str = "") -> dict:
    """One player's prop against a line — see the module docstring."""
    sport = (sport or "").strip().lower()
    n, ln = H.clamp_n(n), H.num(line)
    if sport not in SPORTS or not player or not prop:
        return empty(sport, player, prop, ln, n, reason="sport, player and prop are required")
    key = (sport, player.strip().lower(), prop, ln, n, (opponent or "").upper(), position or "",
           str(player_id or ""), str(opponent_id or ""), (tour or "").upper(), (surface or "").title())
    hit = _players.get(key)
    if hit is not None:
        return hit
    try:
        if sport == "nba":
            from nba import hitrate as _nh
            out = _nh.player_hitrate(player, prop, ln, n, opponent or None, position or None)
        elif sport == "nfl":
            from nfl import hitrate as _fh
            out = _fh.player_hitrate(player, prop, ln, n, opponent or None)
        else:
            out = tennis_player(player, prop, ln, n, opponent, player_id, opponent_id, tour, surface)
    except Exception as exc:  # noqa: BLE001 — Rule 2: never raise at the edge
        logger.warning("hitrate: %s player failed (%s %s): %s", sport, player, prop, str(exc)[:160])
        return empty(sport, player, prop, ln, n, reason="unavailable")
    if out.get("ready"):
        _players.put(key, out)
    return out


def _board_source(sport: str, book: str) -> tuple:
    """(rows, slates) — the published board for NBA/NFL, the live market for
    tennis. ([], []) when it cannot be read."""
    if sport == "tennis":
        from src import live_board, board_pricer
        b = live_board.live_board(book) or {}
        rows = board_pricer.merge([dict(r, book=book) for r in (b.get("rows") or [])])
        return rows, [b.get("slate_date")] if b.get("slate_date") else []
    from src import database
    if sport == "nba":
        from nba import board as _b
        rows = database.nba_board(book=book, not_before=str(_b.slate_date())) or []
        slates = sorted({r.get("slate_date") for r in rows if r.get("slate_date")})
        # ONE slate, the live one — the website's NBA board shows the same.
        rows = [r for r in rows if slates and r.get("slate_date") == slates[0]]
        return rows, slates[:1]
    from nfl import board as _b
    rows = database.nfl_board(book=book, not_before=str(_b.slate_date())) or []
    return rows, sorted({r.get("slate_date") for r in rows if r.get("slate_date")})


def _prop_order(sport: str) -> list:
    try:
        if sport == "nba":
            from nba.props import PROP_LABEL
            return list(PROP_LABEL.items())
        if sport == "nfl":
            from nfl.post import PROP_LABEL
            return list(PROP_LABEL.items())
    except Exception:  # noqa: BLE001
        pass
    return [(k, k) for k in TENNIS_PROPS]


def board(sport: str, book: str = "prizepicks", n: int = H.DEFAULT_N, prop: str = "") -> dict:
    """Tonight's board with every line's L{n} read — see the module docstring."""
    sport = (sport or "").strip().lower()
    book = (book or "prizepicks").strip().lower()
    n = H.clamp_n(n)
    out = {"sport": sport, "book": book, "n": n, "rows": [], "props": [], "slates": [],
           "ready": False, "generated_at": None}
    if sport not in SPORTS or book not in BOOKS:
        out["reason"] = "sport must be nba, nfl or tennis and book prizepicks or underdog"
        return out
    key = (sport, book, n)
    full = _boards.get(key)
    if full is None:
        try:
            rows, slates = _board_source(sport, book)
            if sport == "nba":
                from nba import hitrate as _nh
                got = _nh.board_rows(rows, n)
            elif sport == "nfl":
                from nfl import hitrate as _fh
                got = _fh.board_rows(rows, n)
            else:
                got = tennis_board_rows(rows, n)
            counts = {}
            for r in got:
                counts[r["prop"]] = counts.get(r["prop"], 0) + 1
            full = {**out, "rows": got, "slates": slates, "ready": True,
                    "props": [{"key": k, "label": lbl, "count": counts[k]}
                              for k, lbl in _prop_order(sport) if counts.get(k)],
                    "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            _boards.put(key, full)
        except Exception as exc:  # noqa: BLE001 — Rule 2: never raise at the edge
            logger.warning("hitrate: %s board failed (%s): %s", sport, book, str(exc)[:160])
            out["reason"] = "unavailable"
            return out
    if prop:
        return {**full, "rows": [r for r in full["rows"] if r.get("prop") == prop]}
    return full
