"""Hit Rates — tonight's lines ranked by how often the player cleared them over
his last ten games, as Discord embeds (operator 2026-11-03: "if its discord it
has to use an embed").

A BUILDER ONLY. Nothing here posts and bot.py does not call it: the operator
decides when, and whether, it goes out (operator 2026-11-03: "DO NOT PUBLISH
ANYTHING"). When it is wired, each payload is a dict in the shape
`discord.Embed.from_dict` takes, so the call site is one line:

    for p in hitrates.embed_payloads(board, when):
        await channel.send(embed=discord.Embed.from_dict(p))

INPUT is what GET /api/hitrate/board returns (backend/src/hitrate.py): a dict
with `sport` and `rows`, each row {player, team, opponent, prop, prop_label,
line, strip, hit, n, pct, avg, season_avg, grade}. `strip` is newest first,
1 = over the line, 0 = under, None = exactly on it.

READS ONE WAY. The strip runs oldest -> newest, left to right, as the
website's does (🟩 over the line, 🟥 under it, ⬜ on it). The matchup grade is
the opponent's defence on the stat, A softest -> F toughest — a reading of the
defence, never a pick — and the embed says so.

Spacing follows matchups.py (operator 2026-11-03: "there needs to be more
spacing for this"): one field per line with an empty "​" line after it, so
rows never run together.

Pure functions: no I/O, no discord import, never raises on a bad row.
"""
from __future__ import annotations

ZWS = "​"            # an empty line Discord keeps — the spacing between rows
HIT, MISS, PUSH = "🟩", "🟥", "⬜"
COLOR_HITRATES = 0xFF9100  # amber — apart from the boards' greens and reds
TOP = 10                   # lines per embed
MIN_GAMES = 5              # games a line needs before its rate is worth listing

SPORT_EMOJI = {"nba": "🏀", "nfl": "🏈", "tennis": "🎾"}
SPORT_NAME = {"nba": "NBA", "nfl": "NFL", "tennis": "Tennis"}
WINDOW_WORD = {"nba": "games", "nfl": "games", "tennis": "matches"}
GRADE_DOT = {"A": "🟢", "B": "🟢", "C": "🟡", "D": "🟠", "F": "🔴"}
SHORT = {"pts": "Pts", "reb": "Reb", "ast": "Ast", "fg3m": "3PM", "nba_fantasy_pts": "FS",
         "pra": "PRA", "pr": "P+R", "pa": "P+A", "ra": "R+A",
         "pass_yards": "Pass Yds", "rush_yards": "Rush Yds", "receiving_yards": "Rec Yds",
         "receptions": "Rec", "Aces": "Aces", "Total Games": "Games", "Double Faults": "DF"}

# Discord's own limits — a payload over any of them is refused whole.
MAX_TITLE, MAX_DESC, MAX_FIELDS, MAX_NAME, MAX_VALUE, MAX_TOTAL = 256, 4096, 25, 256, 1024, 6000


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def _g(x) -> str:
    """A number as the boards print it: 6.5, 23, 1.5."""
    v = _f(x)
    return "—" if v is None else f"{v:g}"


def strip(row: dict) -> str:
    """The L10 as squares, oldest left -> newest right."""
    out = []
    for s in reversed(list(row.get("strip") or [])):
        out.append(PUSH if s is None else HIT if s else MISS)
    return "".join(out)


def rank_rows(rows: list, top: int = TOP, min_games: int = MIN_GAMES) -> list:
    """The lines worth listing, best L10 first: a line, at least `min_games`
    games behind the rate; then the higher rate, the longer record, the
    bigger cushion over the line, the name."""
    keep = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        n, hit, line = r.get("n") or 0, r.get("hit"), _f(r.get("line"))
        if line is None or hit is None or n < min_games:
            continue
        avg = _f(r.get("avg"))
        keep.append((-(hit / n), -n, -((avg - line) if avg is not None else -1e9),
                     str(r.get("player") or ""), r))
    keep.sort(key=lambda t: t[:4])
    return [t[-1] for t in keep[:max(0, int(top))]]


def row_field(r: dict, sport: str = "") -> dict:
    """One line as one embed field: who and against whom as the name; the
    strip, the count and the line, then the matchup and the averages, then an
    empty line."""
    who = str(r.get("player") or "?")
    team, opp = str(r.get("team") or ""), str(r.get("opponent") or "")
    if sport == "tennis":
        name = f"{who} vs {opp}" if opp else who
    else:
        name = f"{who} · {team} vs {opp}" if team and opp else (f"{who} vs {opp}" if opp else who)
    short = SHORT.get(r.get("prop"), r.get("prop_label") or r.get("prop") or "")
    line1 = f"{strip(r)}  **{r.get('hit')}/{r.get('n')}** · {_g(r.get('line'))} {short}".rstrip()
    bits = []
    g = r.get("grade")
    if g:
        bits.append(f"Matchup {GRADE_DOT.get(g, '⚪')} **{g}**")
    if _f(r.get("avg")) is not None:
        bits.append(f"L{r.get('n')} avg {_g(r.get('avg'))}")
    if _f(r.get("season_avg")) is not None:
        bits.append(f"season {_g(r.get('season_avg'))}")
    value = f"{line1}\n{' · '.join(bits)}\n{ZWS}" if bits else f"{line1}\n{ZWS}"
    return {"name": name[:MAX_NAME], "value": value[:MAX_VALUE], "inline": False}


def _size(p: dict) -> int:
    return (len(p.get("title") or "") + len(p.get("description") or "")
            + len((p.get("footer") or {}).get("text") or "")
            + sum(len(f["name"]) + len(f["value"]) for f in p.get("fields") or []))


def embed_payload(sport: str, prop: str, prop_label: str, rows: list, when=None,
                  top: int = TOP, min_games: int = MIN_GAMES, n_window: int = 10) -> dict | None:
    """One prop's embed, or None when no line qualifies."""
    ranked = rank_rows(rows, top, min_games)
    if not ranked:
        return None
    sp = str(sport or "").lower()
    date = f" · {when.month}/{when.day}" if when is not None and hasattr(when, "month") else ""
    title = f"🔥 Hit Rates · {SPORT_EMOJI.get(sp, '')} {SPORT_NAME.get(sp, sp.upper())} {prop_label}{date}"
    word = WINDOW_WORD.get(sp, "games")
    # The NFL board is the whole week's slate (Thursday to Monday), not tonight's.
    when_word = "This week's" if sp == "nfl" else "Tonight's"
    desc = (f"{when_word} {prop_label} lines by how often the player cleared them in his last "
            f"{n_window} {word} — oldest → newest, {HIT} over · {MISS} under.\n"
            f"Matchup = the opponent's defence on the stat, A softest → F toughest. "
            f"A reading, not a pick.\n{ZWS}")
    p = {"title": title.replace("  ", " ")[:MAX_TITLE], "description": desc[:MAX_DESC],
         "color": COLOR_HITRATES,
         "fields": [row_field(r, sp) for r in ranked][:MAX_FIELDS],
         "footer": {"text": "Baseline · hit rates are history against tonight's line, not a projection"}}
    while p["fields"] and _size(p) > MAX_TOTAL:      # never sent over Discord's cap
        p["fields"].pop()
    return p


def embed_payloads(board: dict, when=None, props: list = None, top: int = TOP,
                   min_games: int = MIN_GAMES) -> list:
    """Every prop's embed for one sport's board, in the board's prop order.
    `props` narrows it to those keys."""
    if not isinstance(board, dict):
        return []
    sport = str(board.get("sport") or "")
    rows = [r for r in (board.get("rows") or []) if isinstance(r, dict)]
    order = [p.get("key") for p in (board.get("props") or []) if isinstance(p, dict)]
    for r in rows:
        if r.get("prop") not in order:
            order.append(r.get("prop"))
    labels = {p.get("key"): p.get("label") for p in (board.get("props") or []) if isinstance(p, dict)}
    out = []
    for key in order:
        if not key or (props and key not in props):
            continue
        mine = [r for r in rows if r.get("prop") == key]
        label = labels.get(key) or (mine[0].get("prop_label") if mine else key) or key
        p = embed_payload(sport, key, label, mine, when, top, min_games,
                          int(board.get("n") or 10))
        if p:
            out.append(p)
    return out
