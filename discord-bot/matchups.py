"""Tennis Matchups — the top three best and worst matchups on tonight's board
for each prop (operator 2026-11-03: "is it possible to add a feature like this
first focusing on tennis" / "if its discord it has to use an embed but id like
this to appear on the website as well" / "fantasy score could be used too since
it uses multiple props").

A MATCHUP GRADE, NOT A PICK. For each prop it asks how soft tonight's opponent
(and court) is for the player's stat, against every other line of that prop on
the same board: three context numbers per prop, each turned into a percentile
across tonight's lines (1 = softest), averaged, and lettered A+ .. F. The line
and the player's last five on the surface sit beside it, as context.

Every number comes from the projection the board already prices
(/api/prop/calculate): opponent_stats / player_stats, opponent_ace_against,
court_pace_index, match_win_prob, the tiebreak rates and player_surface_matches.
The same result feeds the Discord embed (bot.py) and the website
(/api/tennis/matchups). Pure functions: no I/O, never raises on a bad row.
"""
from __future__ import annotations

import unicodedata

PROPS = ("Break Points Won", "Aces", "Total Games", "Fantasy Score")
SHOW = 3                          # best / worst rows per prop


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None   # NaN -> None


def _opp(d, k):
    return _f((d.get("opponent_stats") or {}).get(k))


def _ply(d, k):
    return _f((d.get("player_stats") or {}).get(k))


def _mean(*xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _fav(d):
    wp = _f(d.get("match_win_prob"))
    return None if wp is None else max(wp, 100.0 - wp)


# (label, getter, direction, format). direction +1: a higher value is a softer
# matchup for the player's count; -1: a lower value is softer.
METRICS = {
    "Break Points Won": [
        ("Opp BP faced", lambda d: _opp(d, "bp_faced_count"), +1, "{:.1f}"),
        ("Opp hold", lambda d: _opp(d, "service_games_won_pct"), -1, "{:.0f}%"),
        ("Opp 2nd serve", lambda d: _opp(d, "second_serve_pts_won"), -1, "{:.0f}%"),
    ],
    "Aces": [
        ("Opp aces allowed", lambda d: _f(d.get("opponent_ace_against")), +1, "{:.1f}"),
        ("Court pace", lambda d: _f(d.get("court_pace_index")), +1, "{:.0f}"),
        ("Opp 1st-serve return", lambda d: _opp(d, "return_first_serve_pts_won"), -1, "{:.0f}%"),
    ],
    "Total Games": [
        ("Favourite", _fav, -1, "{:.0f}%"),
        ("Holds", lambda d: _mean(_ply(d, "service_games_won_pct"),
                                  _opp(d, "service_games_won_pct")), +1, "{:.0f}%"),
        ("Tiebreaks", lambda d: _mean(_f(d.get("player_tiebreak_rate")),
                                      _f(d.get("opponent_tiebreak_rate"))), +1, "{:.0f}%"),
    ],
    "Fantasy Score": [
        ("Win chance", lambda d: _f(d.get("match_win_prob")), +1, "{:.0f}%"),
        ("Opp hold", lambda d: _opp(d, "service_games_won_pct"), -1, "{:.0f}%"),
        ("Opp aces allowed", lambda d: _f(d.get("opponent_ace_against")), +1, "{:.1f}"),
    ],
}

GRADES = ((0.90, "A+"), (0.80, "A"), (0.72, "A-"), (0.64, "B+"), (0.56, "B"),
          (0.50, "B-"), (0.44, "C+"), (0.38, "C"), (0.32, "C-"), (0.26, "D+"),
          (0.18, "D"), (0.10, "D-"), (0.0, "F"))


def grade(score: float) -> str:
    for cut, g in GRADES:
        if score >= cut:
            return g
    return "F"


def _fantasy(m: dict):
    """PrizePicks tennis Fantasy Score of one past match, the backend's formula
    (calculations/props.fantasy_score_mixture): 10 + games won - games lost
    + 3 x (sets won - sets lost) + 0.5 x (aces - double faults)."""
    gw, tot = _f(m.get("total_games_won")), _f(m.get("total_match_games"))
    sets = _f(m.get("sets_played"))
    if gw is None or tot is None or sets is None or m.get("match_ended_early"):
        return None
    need = 3 if sets >= 4 else 2
    sw, sl = (need, sets - need) if m.get("won") else (sets - need, need)
    return (10.0 + gw - (tot - gw) + 3.0 * (sw - sl)
            + 0.5 * ((_f(m.get("aces")) or 0.0) - (_f(m.get("double_faults")) or 0.0)))


_L5 = {"Break Points Won": lambda m: _f(m.get("bp_converted_count")),
       "Aces": lambda m: _f(m.get("aces")),
       "Total Games": lambda m: _f(m.get("total_match_games")),
       "Fantasy Score": _fantasy}


def _norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in s if not unicodedata.combining(c)).lower().strip()


def _pct(values: list) -> list:
    """Mid-rank percentile of each value among `values` (0 lowest, 1 highest)."""
    n = len(values)
    if n <= 1:
        return [0.5] * n
    order = sorted(range(n), key=lambda i: values[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2.0
        i = j + 1
    return [r / (n - 1) for r in ranks]


MIN_REF = 4      # values a tour needs before it is graded against itself alone


def _tour(r) -> str:
    t = str(r.get("tour") or "").upper()
    return "WTA" if "WTA" in t else "ATP" if "ATP" in t else t or "?"


def _fd_index(fd_rows) -> dict:
    """{(player, prop): [FanDuel rows]} from /api/fanduel/props?sport=tennis —
    the book's line and prices where FanDuel lists the same prop (operator
    2026-11-03: "the fanduel odds for where props can be fetched need to be
    shown to end users as well")."""
    idx = {}
    for f in fd_rows or []:
        if not isinstance(f, dict) or not isinstance(f.get("line"), (int, float)):
            continue
        idx.setdefault((_norm(f.get("player")), f.get("prop")), []).append(f)
    return idx


# A ladder rung counts as FanDuel's price for our line only this close to it.
FD_RUNG_MAX = 1.0


def _fd_p_over(f: dict) -> float:
    if f.get("over_decimal"):
        return 1.0 / float(f["over_decimal"])
    if f.get("under_decimal"):
        return 1.0 - 1.0 / float(f["under_decimal"])
    return 0.5


def _fd_pick(rows, line):
    """FanDuel's row for one of our lines, or None. Its MAIN line when it has
    one (its own number even when ours differs); with no main line (tennis
    aces are a ladder) the rung nearest our line, only within FD_RUNG_MAX —
    the 0.5-aces rung at -700 says nothing about a 4.5 line. Ties: two-sided
    first, then nearest even money. The website's fanduel.js uses the same
    rule."""
    if not rows:
        return None
    has = isinstance(line, (int, float))
    dist = (lambda f: abs(f["line"] - line)) if has else (lambda f: 0.0)
    pool = [f for f in rows if f.get("market") == "main"]
    if not pool:
        if not has:
            return None
        pool = [f for f in rows if dist(f) <= FD_RUNG_MAX + 1e-9]
        if not pool:
            return None
    return min(pool, key=lambda f: (dist(f), bool(f.get("one_sided")), abs(_fd_p_over(f) - 0.5)))


def _fd_view(f):
    if not f:
        return None
    return {"line": f.get("line"), "over": f.get("over_american"),
            "under": None if f.get("one_sided") else f.get("under_american"),
            "one_sided": bool(f.get("one_sided"))}


def build(rows: list, star=None, fd=None) -> dict:
    """{prop: {"metrics": [labels], "n": lines graded, "best": [...], "worst": [...]}}
    from the board's priced rows (each with the backend's answer in row["data"]).
    One row per player per prop; Total Games once per match.

    GRADED WITHIN THE TOUR (operator 2026-11-03, on Fritz's D-: "why would it be
    ranked a d- if its stating his opponent holds 82% of the time ..."). The
    first version ranked every line against the whole board, ATP and WTA
    together, so every WTA opponent read soft (holds of 64-79%) and every ATP
    one tough (Molčan's 84%) — the best three were all WTA, the worst all ATP:
    a tour effect, not a matchup. Each context number is now a percentile among
    the same tour's values on tonight's card, pooled across the four props (an
    opponent's hold is the same number in every prop), the tours pooled only
    when one has fewer than MIN_REF values."""
    cands = {}
    fdx = _fd_index(fd)
    for prop in PROPS:
        spec = METRICS[prop]
        cand, seen = [], set()
        for r in rows or []:
            if not isinstance(r, dict) or r.get("prop_type") != prop:
                continue
            d = r.get("data") or {}
            line = _f(r.get("line") if r.get("line") is not None else r.get("prop_line"))
            if not d or line is None:
                continue
            p, o = r.get("player") or "", r.get("opponent") or ""
            key = (frozenset((_norm(p), _norm(o))) if prop == "Total Games" else _norm(p))
            if key in seen:
                continue
            vals = [fn(d) for _, fn, _, _ in spec]
            if any(v is None for v in vals):
                continue
            seen.add(key)
            hist = [_L5[prop](m) for m in (d.get("player_surface_matches") or [])[:5]
                    if isinstance(m, dict)]
            hist = [h for h in hist if h is not None]
            lean = str(r.get("lean") or d.get("lean") or "").upper()
            if lean not in ("OVER", "UNDER"):
                continue                  # no projection, nothing to grade against
            proj = _f(r.get("projection") if r.get("projection") is not None
                      else d.get("model_projection"))
            cand.append({
                "player": p, "opponent": o, "line": line,
                "lean": lean, "projection": round(proj, 1) if proj is not None else None,
                "tournament": r.get("tournament") or d.get("tournament") or "",
                "surface": r.get("surface") or "", "tour": _tour(r),
                "start_timestamp": r.get("start_timestamp"),
                "vals": vals, "l5": hist,
                "l5_hit": sum(1 for h in hist if h > line),
                # The last five counted in the LEAN's direction: overs for an
                # OVER lean, unders for an UNDER lean.
                "l5_lean_hit": sum(1 for h in hist if (h > line if lean == "OVER" else h < line)),
                "l5_avg": round(sum(hist) / len(hist), 1) if hist else None,
                # Total Games is the match's line, listed under either player.
                "fd": _fd_view(_fd_pick(fdx.get((_norm(p), prop))
                                        or (fdx.get((_norm(o), prop)) if prop == "Total Games" else None),
                                        line)),
            })
        if cand:
            cands[prop] = cand

    # The reference each number is graded against: that metric's values among
    # the same tour's lines tonight, across every prop, one value per player
    # and opponent (so a match counted in three props counts once).
    ref, seen_ref = {}, set()
    for prop, cand in cands.items():
        for c in cand:
            for (lab, _, _, _), v in zip(METRICS[prop], c["vals"]):
                k = (lab, c["tour"], _norm(c["player"]), _norm(c["opponent"]))
                if k not in seen_ref:
                    seen_ref.add(k)
                    ref.setdefault((lab, c["tour"]), []).append(v)
                    ref.setdefault((lab, "*"), []).append(v)

    def soft(lab, tour, value, sign) -> float:
        pool = ref.get((lab, tour)) or []
        if len(pool) < MIN_REF:
            pool = ref.get((lab, "*")) or [value]
        xs = sorted(x * sign for x in pool)
        v = value * sign
        below = sum(1 for x in xs if x < v)
        equal = sum(1 for x in xs if x == v)
        return (below + max(0, equal - 1) / 2.0) / max(1, len(xs) - 1) if len(xs) > 1 else 0.5

    # GRADED AGAINST THE BOT'S LEAN (operator 2026-11-03: "the ranking should
    # reflect the lean based on bot projection"). Softness favours the OVER, so
    # for an UNDER lean a TOUGH matchup is the supporting one: the grade, the
    # ranking and every chip read "how far this matchup backs the bot's lean".
    # Fritz U2.5 (proj 2.0) against Molčan's serve is now a strong UNDER
    # matchup instead of a "D". `soft` keeps the raw softness beside it.
    out = {}
    for prop, cand in cands.items():
        spec = METRICS[prop]
        for c in cand:
            softs = [round(min(1.0, max(0.0, soft(lab, c["tour"], v, sign))), 3)
                     for (lab, _, sign, _), v in zip(spec, c["vals"])]
            over = c["lean"] == "OVER"
            c["pct"] = [s if over else round(1.0 - s, 3) for s in softs]
            c["softness"] = round(sum(softs) / len(spec), 3)
            c["score"] = round(sum(c["pct"]) / len(spec), 3)
            c["grade"] = grade(c["score"])
            c["metrics"] = [{"label": lab, "value": round(c["vals"][j], 2),
                             "display": fmt.format(c["vals"][j]), "pct": c["pct"][j],
                             "soft": softs[j]}
                            for j, (lab, _, _, fmt) in enumerate(spec)]
            del c["vals"]
        # THE ⭐ IS A+ (operator 2026-11-03: "pick of the days should essentially
        # default to being A+ tier on the list"): the card's Pick of the Day, when
        # it is one of these props, is graded A+ and leads its list. Its context
        # numbers stay as measured.
        if star:
            s_player, s_prop = _norm(star[0]), star[1]
            for c in cand:
                if prop == s_prop and _norm(c["player"]) == s_player:
                    c["star"], c["grade"], c["score"] = True, "A+", 1.01
        cand.sort(key=lambda c: (-c["score"], c["player"]))
        k = min(SHOW, len(cand) // 2)          # best and worst never overlap
        # A row is only "best" when it backs the lean better than average and
        # only "worst" when it backs it worse — on a two-line night an A must
        # never sit under WORST.
        # Both lists read in grade order (operator: "this isn't alphabetical
        # order"): best A+ -> A-, worst C- -> F — the worst k, least bad first.
        out[prop] = {"metrics": [lab for lab, _, _, _ in spec], "n": len(cand),
                     "best": [c for c in cand[:k] if c["score"] >= 0.5],
                     "worst": [c for c in cand[len(cand) - k:] if c["score"] < 0.5],
                     # Every graded line, strongest first — the forward test of
                     # whether the grade predicts the lean (operator 2026-11-03).
                     "rows": cand}
    return out


# ── Discord ─────────────────────────────────────────────────────────────────
def chip(p: float) -> str:
    """Three marks that differ in SHAPE, not just shade (operator: "the squares
    are too close together to tell a difference between them" — red, orange
    and yellow squares blur at embed size): backs the lean / neutral / against."""
    return "✅" if p >= 0.6 else "➖" if p >= 0.4 else "❌"


def grade_dot(g: str) -> str:
    return "🟢" if g[:1] in ("A", "B") else "🟡" if g[:1] == "C" else "🔴"


def _short(name: str) -> str:
    parts = str(name or "").split()
    return parts[-1] if parts else ""


ZWS = "​"     # an empty line Discord keeps — the spacing between rows


def row_field(c: dict) -> tuple:
    """One matchup as one embed FIELD (operator 2026-11-03: "there needs to be
    more spacing for this"): the grade, player, opponent and line as the field
    name; the last five and the three context numbers below, one per line,
    with an empty line after so rows never run together."""
    over = c.get("lean") == "OVER"
    # Green = that game went the lean's way.
    dots = "".join("⚪" if h == c["line"] else
                   ("🟢" if (h > c["line"]) == over else "🔴") for h in c["l5"])
    l5 = (f"L5  {dots}  **{c['l5_lean_hit']}/{len(c['l5'])} {c['lean'].lower()}** · avg {c['l5_avg']:g}"
          if c["l5"] else "L5  —")
    ctx = "\n".join(f"{chip(m['pct'])}  {m['label']}  **{m['display']}**" for m in c["metrics"])
    fd = c.get("fd")
    if fd and fd.get("line") is not None:
        def _am(v):
            return "—" if not isinstance(v, (int, float)) else (f"+{int(v)}" if v > 0 else str(int(v)))
        sides = (f"O {_am(fd.get('over'))}" + ("" if fd.get("one_sided") else f" / U {_am(fd.get('under'))}"))
        ctx += f"\n💵  FanDuel  **{fd['line']:g}** · {sides}"
    proj = f" · proj {c['projection']:g}" if isinstance(c.get("projection"), (int, float)) else ""
    name = (f"{grade_dot(c['grade'])}  {c['grade']}   ·   {'⭐ ' if c.get('star') else ''}"
            f"{c['player']} vs {_short(c['opponent'])}   ·   {c['lean']} {c['line']:g}{proj}")
    return name[:256], f"{l5}\n{ctx}\n{ZWS}"


EMOJI = {"Break Points Won": "🎾", "Aces": "🚀", "Total Games": "🔢", "Fantasy Score": "⭐"}


def embed_payloads(result: dict, when) -> list:
    """[(title, description, [(field name, field value)], n)] for the Discord
    embeds — kept free of discord.py so the website shares the module."""
    out = []
    for prop in PROPS:
        r = result.get(prop)
        if not r or not r.get("best"):
            continue
        fields = ([("🟢  BEST MATCHUPS", ZWS)] + [row_field(c) for c in r["best"]]
                  + [("🔴  WORST MATCHUPS", ZWS)] + [row_field(c) for c in r["worst"]])
        out.append((f"{EMOJI.get(prop, '🎾')}  {prop} · Matchups {when.month}/{when.day}",
                    f"How strongly each matchup backs our projection's lean, graded against "
                    f"the same tour's {r['n']} lines on the card.\n{ZWS}", fields, r["n"]))
    return out
