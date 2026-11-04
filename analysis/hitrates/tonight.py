"""Tonight's NBA and NFL lines with their L10 hit-rate strips — a read-only
look at what /api/hitrate/board will answer once deployed (operator
2026-11-03: the L10 hit-rate feature).

WHAT IT DOES
  1. GETs the boards the bot published (/api/nba/board, /api/nfl/board) from
     the backend, with the service token when the environment has one.
  2. Reads every line's last ten games against TONIGHT's line, and its matchup
     grade, with the same functions the endpoint calls (backend/nba/hitrate.py,
     backend/nfl/hitrate.py) — on this machine's game-log caches.
  3. Prints each sport, book and prop, best L10 first, and a text preview of
     the "🔥 Hit Rates" embeds discord-bot/hitrates.py builds. NOTHING IS
     POSTED.

READ-ONLY. No database import, no writes, no Discord. The proxy is switched off
for this process so any data a cache lacks is fetched directly, and the caches
are read as they are (NBA_CACHE_TTL / NFL_CACHE_TTL default to a week here) so
the run never refreshes a season it already holds. Positions come from the
shipped snapshot (nba/positions_snapshot.json) rather than 30 roster calls.

RUN (from discord-bot/, so the bot's environment carries the service token):
  railway run -p a98a6b90-31b0-4044-b729-cff66387ffe9 \\
      -s 40eec350-2998-4423-b6b8-6160ecb673ed -e production \\
      python ../analysis/hitrates/tonight.py [--top 8] [--book prizepicks]

  NBA_CACHE_DIR / NFL_CACHE_DIR point it at a cache other than the repo's.
"""
import argparse
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
BACKEND = os.path.join(ROOT, "backend")
BOT = os.path.join(ROOT, "discord-bot")

# Before any backend import: the caches as they are, and no proxy.
os.environ.setdefault("NBA_CACHE_DIR", os.path.join(BACKEND, "nba", "_cache"))
os.environ.setdefault("NFL_CACHE_DIR", os.path.join(BACKEND, "nfl", "_cache"))
os.environ.setdefault("NBA_CACHE_TTL", str(7 * 24 * 3600))
os.environ.setdefault("NFL_CACHE_TTL", str(7 * 24 * 3600))
for _k in ("PROXY_USERNAME", "PROXY_PASSWORD", "PROXY_PORT_LIST"):
    os.environ[_k] = ""
sys.path.insert(0, BACKEND)
sys.path.insert(0, BOT)

import logging  # noqa: E402

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

API = (os.getenv("BASELINE_API_URL") or "https://backend-production-84ab.up.railway.app").rstrip("/")
SQ = {1: "🟩", 0: "🟥", None: "⬜"}


def get(path: str) -> dict:
    """One read-only GET to the backend; {} with the status printed on failure."""
    tok = (os.getenv("BASELINE_SERVICE_TOKEN") or "").strip()
    req = urllib.request.Request(API + path, headers={"X-Service-Token": tok} if tok else {})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"  GET {path} failed: {getattr(exc, 'code', '')} {str(exc)[:120]}")
        return {}


def squares(strip: list) -> str:
    """Oldest left -> newest right, as the website and the embed draw it."""
    return "".join(SQ.get(s, "⬜") for s in reversed(strip or []))


def show(sport: str, book: str, rows: list, top: int) -> None:
    from hitrates import rank_rows, SHORT
    props = []
    for r in rows:
        if r["prop"] not in props:
            props.append(r["prop"])
    rated = sum(1 for r in rows if r.get("n"))
    print(f"\n=== {sport.upper()} · {book} · {len(rows)} lines, {rated} with history ===")
    for p in props:
        mine = [r for r in rows if r["prop"] == p]
        best = rank_rows(mine, top=top, min_games=5)
        print(f"\n  {mine[0].get('prop_label') or p} — {len(mine)} lines, best L10 first")
        for r in best:
            avg = "—" if r.get("avg") is None else f"{r['avg']:g}"
            season = "—" if r.get("season_avg") is None else f"{r['season_avg']:g}"
            rank = f" (#{r['grade_rank']} of {r['grade_of']})" if r.get("grade_rank") else ""
            print(f"    {squares(r['strip'])} {r['hit']:>2}/{r['n']:<2} "
                  f"{r['player'][:24]:<24} {(r.get('team') or ''):>3} vs {(r.get('opponent') or ''):<3} "
                  f"{r['line']:>6g} {SHORT.get(p, p):<8} avg {avg:>5} season {season:>5} "
                  f"matchup {r.get('grade') or '—'}{rank}")
        none = [r["player"] for r in mine if not r.get("n")]
        if none:
            print(f"    no games on record: {', '.join(none[:6])}{' …' if len(none) > 6 else ''}")


def preview(board: dict, when) -> None:
    from hitrates import embed_payloads
    for p in embed_payloads(board, when, top=5):
        print(f"\n  ┌ {p['title']}")
        for line in p["description"].splitlines():
            if line.strip("​"):
                print(f"  │ {line}")
        for f in p["fields"][:3]:
            print(f"  │ {f['name']}")
            for line in f["value"].splitlines():
                if line.strip("​"):
                    print(f"  │   {line}")
        print(f"  └ {len(p['fields'])} field(s) · {p['footer']['text']}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--book", default="", help="prizepicks | underdog (default: both)")
    args = ap.parse_args()
    books = [args.book] if args.book else ["prizepicks", "underdog"]

    from nba import ratings as _r
    _r.player_positions = lambda season=None: {}      # snapshot positions only (see docstring)
    from nba import hitrate as nba_hr, board as nba_board
    from nfl import hitrate as nfl_hr, board as nfl_board
    import datetime as _dt

    print(f"backend {API} · token {'present' if os.getenv('BASELINE_SERVICE_TOKEN') else 'absent'}")
    print(f"caches: nba {os.environ['NBA_CACHE_DIR']} · nfl {os.environ['NFL_CACHE_DIR']}")
    for sport, mod, cut in (("nba", nba_hr, str(nba_board.slate_date())),
                            ("nfl", nfl_hr, str(nfl_board.slate_date()))):
        d = get(f"/api/{sport}/board")
        rows = [r for r in (d.get("rows") or []) if str(r.get("slate_date") or "") >= cut]
        slates = sorted({r["slate_date"] for r in rows if r.get("slate_date")})
        if sport == "nba" and slates:
            rows = [r for r in rows if r.get("slate_date") == slates[0]]   # the live slate only
            slates = slates[:1]
        print(f"\n{sport.upper()} board: {len(rows)} line(s) on {', '.join(slates) or 'no slate'}")
        for book in books:
            mine = [r for r in rows if (r.get("book") or "prizepicks") == book]
            if not mine:
                continue
            out = mod.board_rows(mine, 10)
            show(sport, book, out, args.top)
            counts = {}
            for r in out:
                counts[r["prop"]] = counts.get(r["prop"], 0) + 1
            board = {"sport": sport, "n": 10, "rows": out,
                     "props": [{"key": k, "label": next(x["prop_label"] for x in out if x["prop"] == k),
                                "count": v} for k, v in counts.items()]}
            day = _dt.date.fromisoformat(slates[0]) if slates else _dt.date.today()
            print(f"\n  Discord preview ({book}) — built, not posted:")
            preview(board, day)


if __name__ == "__main__":
    main()
