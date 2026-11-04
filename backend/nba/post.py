"""
NBA Discord output — embeds and channel routing.

CHANNELS (given by the operator 2026-10-02):

    prizepicks board   1555685687708225617
    underdog board     1555685733694705694
    projections        1555685789323497492   /nbaprop lives here
    line changes       1555685763918860298

Each is an env override so a channel move is a Railway variable, not a deploy.

MIND THE DUPLICATE NAMES. The BASELINE guild has several channels called
"#prizepicks" — the tennis POTD channel, an older one, and the NFL one. They are
indistinguishable by name in the client, and the first NFL test post went to the
wrong one and looked like a silent failure. The four ids above were created as
one batch (1555685...) and belong together; verify by id, never by name.

EVERY POST SAYS WHAT IT KNEW. A projection built on prior-season usage, one
whose minutes are volatile, one on the second night of a back-to-back, or one
lifted by a teammate being OUT — each says so on the row. That is not
decoration: NFL's week-1 board measured +25% relative error precisely on its
unlabelled rows, and a number that cannot explain itself is how that ends up
looking like edge.
"""

import logging
import os

log = logging.getLogger("baseline.nba.post")

COLOR = 0xC8102E          # NBA red — distinct from tennis, NFL navy and MLB blue
COLOR_SHADOW = 0x4F545C   # grey, so a shadow board is obvious at a glance

CHANNELS = {
    ("board", "prizepicks"): int(os.getenv("NBA_PP_BOARD_CHANNEL_ID",
                                           "1555685687708225617") or 0),
    ("board", "underdog"):   int(os.getenv("NBA_UD_BOARD_CHANNEL_ID",
                                           "1555685733694705694") or 0),
    ("projections", None):   int(os.getenv("NBA_PROJECTIONS_CHANNEL_ID",
                                           "1555685789323497492") or 0),
    ("lines", None):         int(os.getenv("NBA_LINE_CHANNEL_ID",
                                           "1555685763918860298") or 0),
}

# TWO FOOTERS, BECAUSE TENNIS HAS TWO. A board carries the projections
# disclaimer; a recap carries the brand line. Using one everywhere made the NBA
# recap read differently from the tennis recap sitting directly above it in the
# same track-record channel.
FOOTER_GENERIC = "Baseline · Model projections, not betting advice"
FOOTER_RECAP = "Baseline — Data Driven. Optimizer Backed."


def channel_for(kind: str = "board", book: str = None) -> int:
    """Channel id for a post kind. 0 when unset — callers must treat that as
    'do not post' rather than falling back to some other channel."""
    return CHANNELS.get((kind, book), 0)


def _fmt(v, nd=1):
    return f"{v:.{nd}f}" if isinstance(v, (int, float)) else "—"


def _md(slate) -> str:
    """An ISO slate date as M/D — the form tennis titles and footers use.

    ONE HELPER, shared by the board, the recap and both footers, so a date
    cannot be formatted three ways in one channel. Returns "" rather than
    guessing when the input is not a date.
    """
    try:
        y, m, d = str(slate).split("-")
        return f"{int(m)}/{int(d)}"
    except Exception:  # noqa: BLE001
        return ""


def _side(row: dict) -> str:
    return (row.get("lean") or "").upper()


def _prob(row: dict):
    lean = _side(row)
    return row.get("p_over") if lean == "OVER" else row.get("p_under")


def _caveats(row: dict) -> list:
    """Everything a reader needs in order to discount this number."""
    out = []
    if row.get("prior_season_only"):
        out.append("priced on last season only")
    if row.get("early_season"):
        _n = int(row.get("games_current") or 0)
        out.append("opening game — priced on last season's role and rates"
                   if _n == 0 else
                   f"early season — {_n} game{'s' if _n != 1 else ''} this season, "
                   f"last season blended in")
    if row.get("preseason"):
        _pm = row.get("pre_minutes") or []
        out.append(f"preseason — minutes from {row.get('pre_games') or 0} "
                   f"exhibition game(s)"
                   + (f" ({', '.join(f'{m:g}' for m in _pm[:5])})" if _pm else "")
                   + (f", {row['pre_dnp']} DNP" if row.get("pre_dnp") else "")
                   + "; per-minute rates from last season")
    if row.get("rotation") == "volatile":
        out.append(f"ROTATION RISK (minutes cv {row.get('minutes_cv')})")
    elif row.get("rotation") == "variable":
        out.append("minutes move week to week")
    if row.get("back_to_back"):
        out.append("2nd night of a back-to-back")
    if row.get("traded"):
        out.append("changed team this season")
    if row.get("stale") == "red":
        out.append(f"has not played in {row.get('days_since_last')} days")
    elif row.get("stale") == "amber":
        out.append(f"{row.get('days_since_last')}d since last game")
    if row.get("availability"):
        _d = row.get("availability_detail")
        out.append(f"injury report: {str(row['availability']).upper()}"
                   + (f" ({str(_d).lower()})" if _d else ""))
    # What moved the minutes off the usage blend (item 3) — only when
    # something did, so the line is information rather than wallpaper.
    if row.get("minutes_components") and row.get("minutes_basis"):
        out.append(f"minutes {row.get('minutes')} from a {row.get('minutes_base')} "
                   f"blend — {row['minutes_basis']}")
    if row.get("usage_out"):
        names = ", ".join(row["usage_out"][:3])
        out.append(f"usage up — OUT: {names}")
    if row.get("coin_flip"):
        out.append("projection sits within a coin flip of the line")
    if row.get("cap_reason"):
        out.append(row["cap_reason"])
    return out


def _ranked_line(row: dict, rank: int) -> str:
    """One play, TWO SHORT LINES — the tennis board's shape, exactly.

        **1. LeBron James**
        🟢 **OVER 16.5 POINTS** · Proj 19.0 · 65%

    EVERYTHING ELSE WAS CUT (operator, 2026-10-04: "all the extra text needs to
    be removed... it should look like tennis"). What went:

      p 86%        the model's probability, printed beside a confidence that is
                   ALSO a percentage. Two different percentages on one line and
                   no way for a reader to tell which is which.
      PHX @ DET    the matchup. Tennis drops the opponent for a stated reason:
                   it is visible on PrizePicks when the prop is actually played,
                   so it is redundant width here.
      the caveats  "priced on last season only · minutes move week to week ·
                   priced on prior-season usage — no current-season games",
                   which also said prior-season TWICE in one breath.

    Edge is omitted for the same reason tennis omits it: it is projection minus
    line, derivable from what is shown, and it cost the width that forced a
    third wrapped line on a phone.

    The caveats are not lost. _caveats still builds them and build_prop_embed
    still shows them on the single-prop card, which is where depth belongs.
    """
    side = _side(row)
    dot = "🟢" if side == "OVER" else "🔴"
    play = (f"{side} {_fmt(row.get('line'))} "
            f"{row.get('label') or row.get('prop') or ''}").upper()
    bits = [f"{dot} **{play}**"]
    if isinstance(row.get("projection"), (int, float)):
        bits.append(f"Proj {_fmt(row.get('projection'))}")
    conf = row.get("confidence")
    if isinstance(conf, (int, float)):
        bits.append(f"{conf:.0f}%")
    # THE ONE CAVEAT THAT EARNS A PLACE ON THE RANKED LINE (operator,
    # 2026-10-16: "Show 'Questionable' on those cards"). Out and Doubtful
    # never reach this line — the board drops them before pricing.
    if str(row.get("availability") or "").lower() == "questionable":
        _d = row.get("availability_detail")
        bits.append("❓ Questionable" + (f" ({str(_d).lower()})" if _d else ""))
    return f"**{rank}. {row.get('player')}**\n" + " · ".join(bits)


PRESEASON_NOTE = ("Preseason — minutes from this preseason's games, per-minute "
                  "rates from last season. Tracked apart from the record.")


def _play_key(row: dict):
    """(player, prop) — the identity of a play across the day's scans."""
    return (row.get("player"), row.get("prop") or row.get("prop_type"))


def additional_title(book: str) -> str:
    """The rescan's title — tennis's, with the NBA ball (bot._post_second_wave:
    "🎾 Additional Plays" on PrizePicks, "🎾 Underdog Additional Plays")."""
    return "🏀 Underdog Additional Plays" if book == "underdog" else "🏀 Additional Plays"


def build_board_embed(rows: list, book: str, shadow: bool = True,
                      slate: str = None, preseason: bool = False,
                      start_rank: int = 1, title_override: str = None):
    """The ranked NBA board for one book — tennis's and NFL's board, exactly.

    Operator, 2026-10-19: "the formatting of the rescan and initial post for
    nba does not match tennis or nfl at all in discord". What now matches
    (bot.ranked_embeds, nfl.post.build_board_embed):
      - title "🏀 M/D PrizePicks Board" — the sport's ball, the date, the book,
        "Board" (the extra "NBA" word went; the channel already says NBA);
      - the ⭐ is NOT on the list: it has its own embed (build_potd_embed),
        posted first in the same message, and the list starts at #2;
      - no 🆕, no "off the board" list, no banner — a rescan posts only the
        plays that are new, under additional_title(), like tennis's;
      - the conviction divider, the two-line plays and the dated footer, as
        before.
    Returns None for an empty board, like NFL's: an empty board is not posted.
    """
    import discord
    if not rows:
        return None
    label = "PrizePicks" if book == "prizepicks" else "Underdog"
    md = _md(slate)
    title = title_override or (f"🏀 {md} {label} " + ("Preseason Board" if preseason else "Board"))
    foot = FOOTER_GENERIC + (f" • {md}" if md else "")
    e = discord.Embed(title=title.replace("  ", " ").strip(),
                      colour=COLOR_SHADOW if shadow else COLOR)
    # THE SAME CONVICTION DIVIDER THE TENNIS BOARD DRAWS, at the first sub-80
    # play, and only when the board actually spans both tiers.
    blocks, divided = [], False
    has_conviction = any(isinstance(r.get("confidence"), (int, float))
                         and r["confidence"] >= 80 for r in rows)
    for i, r in enumerate(rows, start_rank):
        c = r.get("confidence")
        if (has_conviction and not divided
                and isinstance(c, (int, float)) and c < 80):
            blocks.append("**— Volume plays (60–79%) —**")
            divided = True
        # FanDuel's line under the play when the bot stamped one (`fd_line`).
        blocks.append(_ranked_line(r, i) + (f"\n{r['fd_line']}" if r.get("fd_line") else ""))
    e.description = "\n\n".join(blocks)[:4000]
    if preseason:
        e.description = (PRESEASON_NOTE + "\n\n" + e.description)[:4000]
    e.set_footer(text=foot)
    return e


def _key_stats(row: dict) -> str:
    """What this number is made of, on one line — the POTD's Key Stats, in the
    shape NFL's carries (volume and efficiency, the projection's own terms):
    minutes, the opponent's defence against the position, the team's total."""
    import re
    out = []
    if isinstance(row.get("minutes"), (int, float)):
        out.append(f"Minutes {row['minutes']:.1f}")
    # A points or threes play quotes the shot-type defence its number used
    # (2026.10.21-points-by-shot); every other prop its stat's rank.
    if row.get("shot_def") and row.get("prop") in ("pts", "fg3m", "pra", "pr", "pa"):
        out.append(f"Opp D allows {row['shot_def']}")
    else:
        m = re.search(r"rank (\d+) of 30 vs (\w+)", str(row.get("def_basis") or ""))
        if m:
            out.append(f"Opp D #{m.group(1)} vs {m.group(2)}")
    m = re.search(r"team implied ([\d.]+)", str(row.get("market_basis") or ""))
    if m:
        out.append(f"Team total {float(m.group(1)):.1f}")
    gc, pg = row.get("games_current"), row.get("prior_games")
    if isinstance(gc, (int, float)):
        out.append(f"Games {int(gc)}" + (f" (+{int(pg)} last season)" if row.get("early_season") and pg else ""))
    return " · ".join(out)


def build_potd_embed(row: dict, slate: str = None):
    """⭐ NBA Pick of the Day — the NFL card's shape (nfl.post.build_potd_embed),
    which is tennis's: the player and prop, the play in bold behind its lean dot,
    Proj · Edge · Conf, the matchup, then one Key Stats line. The only place on
    the board with depth. Returns None for an empty row."""
    import discord
    if not row:
        return None
    md = _md(slate)
    side = _side(row)
    head = [f"**{row.get('player')}** — {row.get('label') or row.get('prop') or ''}",
            f"{'🟢' if side == 'OVER' else '🔴'} **{side} {_fmt(row.get('line'))}**"]
    bits = []
    if isinstance(row.get("projection"), (int, float)):
        bits.append(f"Proj {_fmt(row.get('projection'))}")
    if isinstance(row.get("edge"), (int, float)):
        bits.append(f"Edge {row['edge']:+.1f}")
    if isinstance(row.get("confidence"), (int, float)):
        bits.append(f"Conf {row['confidence']:.0f}%")
    if bits:
        head.append(" · ".join(bits))
    if row.get("matchup"):
        head.append(str(row["matchup"]))
    elif row.get("team") and row.get("opponent"):
        head.append(f"{row['team']} vs {row['opponent']}")
    if str(row.get("availability") or "").lower() == "questionable":
        _d = row.get("availability_detail")
        head.append("❓ Questionable" + (f" ({str(_d).lower()})" if _d else ""))
    # FanDuel's line for the ⭐ when the bot stamped one (`fd_line`, display
    # only — discord-bot annotate_fanduel, FD_ON_BOARDS).
    if row.get("fd_line"):
        head.append(str(row["fd_line"]))
    e = discord.Embed(title="⭐ NBA PICK OF THE DAY" + (f" — {md}" if md else ""),
                      colour=COLOR, description="\n".join(head))
    ks = _key_stats(row)
    if ks:
        e.add_field(name="Key Stats", value=ks[:1024], inline=False)
    e.set_footer(text=FOOTER_GENERIC + (f" • {md}" if md else ""))
    return e


STAT_WORD = {"pts": "Points", "reb": "Rebounds", "ast": "Assists", "fg3m": "3PM",
             "nba_fantasy_pts": "Fantasy"}


def _ordinal(n) -> str:
    try:
        v = int(n)
    except (TypeError, ValueError):
        return "—"
    if 11 <= v % 100 <= 13:
        return f"{v}th"
    return f"{v}{({1: 'st', 2: 'nd', 3: 'rd'}).get(v % 10, 'th')}"


def _fx(f) -> str:
    """What a term did to the number — the website's badge: ▲ up, ▼ down,
    — no change (under half a per cent)."""
    if not isinstance(f, (int, float)) or abs(f - 1) < 0.005:
        return "—"
    return f"{'▲' if f > 1 else '▼'} {abs(round((f - 1) * 100))}%"


def _pct(x) -> str:
    return f"{round(x * 100)}%" if isinstance(x, (int, float)) else "—"


def _shot_net(sh: dict, st: str) -> float:
    """The shot-type defence's net effect: on threes made it is the 3PA term
    alone; on points, each shot type's points against what they would be
    without its defensive factor (drivers.jsx shotOppNet)."""
    if st == "fg3m":
        return sh.get("opp_fg3a_factor") or 1.0
    parts = [(sh.get("pts_from_2"), (sh.get("opp_fg2a_factor") or 1) * (sh.get("opp_p2_factor") or 1)),
             (sh.get("pts_from_3"), sh.get("opp_fg3a_factor") or 1),
             (sh.get("pts_from_ft"), sh.get("opp_fta_factor") or 1)]
    parts = [(p, f) for p, f in parts if isinstance(p, (int, float)) and f]
    without = sum(p / f for p, f in parts)
    return (sum(p for p, _ in parts) / without) if without > 0 else 1.0


def _stat_rows(r: dict, st: str, dr: dict) -> list:
    """One stat's rows, as the website's "What the number is built from"
    draws them: Form, Shots, Opp D, Venue, Out, Total — label, value, effect."""
    import re
    rows = [f"**Form** {_fmt(dr.get('baseline'))}/g · "
            + (f"{dr['per_minute']:.2f}/min" if isinstance(dr.get("per_minute"), (int, float)) else "—")]
    sh = dr.get("shots")
    if sh:
        rows.append(f"**Shots** 2s {_fmt(sh.get('fg2a'))}·{_pct(sh.get('p2'))} · "
                    f"3s {_fmt(sh.get('fg3a'))}·{_pct(sh.get('p3'))} · "
                    f"FT {_fmt(sh.get('fta'))}·{_pct(sh.get('pft'))}")
        rows.append(f"**Opp D** 3PA {_ordinal(sh.get('opp_fg3a_rank'))} · 2PA {_ordinal(sh.get('opp_fg2a_rank'))} · "
                    f"FTA {_ordinal(sh.get('opp_fta_rank'))} · 2P% {_ordinal(sh.get('opp_p2_rank'))}"
                    f"  {_fx(_shot_net(sh, st))}")
    elif dr.get("opponent_rank"):
        pos = r.get("position") if dr.get("opponent_by_position") else ""
        rows.append(f"**Opp D** {_ordinal(dr['opponent_rank'])} of 30"
                    + (f" vs {pos}" if pos else "") + f"  {_fx(dr.get('opponent_factor'))}")
    else:
        rows.append("**Opp D** no opponent")
    if r.get("home") is None:
        rows.append("**Venue** unknown  —")
    else:
        here, there = ((dr.get("home_avg"), dr.get("away_avg")) if r.get("home")
                       else (dr.get("away_avg"), dr.get("home_avg")))
        rows.append(f"**Venue** {'Home' if r.get('home') else 'Away'}"
                    + (f" · {_fmt(here)} vs {_fmt(there)}"
                       if isinstance(here, (int, float)) and isinstance(there, (int, float)) else "")
                    + f"  {_fx(dr.get('home_factor'))}")
    af = dr.get("absence_factor")
    if isinstance(af, (int, float)) and abs(af - 1) >= 0.005:
        rows.append(f"**Out** teammates out  {_fx(af)}")
    mb = str(dr.get("market_basis") or "")
    if "does not read the market" not in mb:
        m = re.search(r"implied ([\d.]+).*?vs ([\d.]+) season avg", mb)
        rows.append(f"**Total** {m.group(1)} vs {m.group(2)} avg  {_fx(dr.get('market_factor'))}"
                    if m else "**Total** no line  —")
    return rows


def build_prop_embed(r: dict, line=None, hist: dict = None, game: dict = None):
    """A single on-demand projection — what /nbaprop returns — in the website
    prop page's format (operator, 2026-10-21: "projections need to be cleaned
    up to better reflect how a projection would look on the website").

    The header is the website's tiles: the game, the call, Proj · Edge · Conf,
    and how the last ten went against the line. Below it, "Built from" with
    the website's rows for each stat, each with its effect on the number.
    The old card printed every basis sentence in full ("F pts allowed 8.8/g
    (rank 4 of 30 vs F, pace-adjusted, n=58) → ×0.93") and the same caveat
    twice; this keeps the numbers and drops the prose.
    """
    import discord
    if not r:
        return None
    side = _side(r)
    colour = COLOR if side == "OVER" else 0x8B0000 if side == "UNDER" else COLOR
    e = discord.Embed(
        title=f"🏀 {r.get('player')} — {r.get('label') or r.get('prop')}",
        colour=colour)

    head = []
    g = game or {}
    team, opp = r.get("team") or g.get("player_team"), r.get("opponent")
    if opp:
        vs = "vs" if r.get("home") is not False else "@"
        when = ""
        if g.get("tipoff"):
            try:
                import datetime as _dt
                from zoneinfo import ZoneInfo
                t = _dt.datetime.fromisoformat(str(g["tipoff"]).replace("Z", "+00:00"))
                if t.tzinfo is None:
                    t = t.replace(tzinfo=_dt.timezone.utc)
                t = t.astimezone(ZoneInfo("America/New_York"))
                when = f" · {t:%a} {t.hour % 12 or 12}:{t:%M} {t:%p} ET"
            except Exception:  # noqa: BLE001 — the time is decoration
                when = ""
        elif g.get("scheduled") is False:
            when = " · not on the schedule"
        head.append(f"{team or ''} {vs} {opp}{when}".strip())
    else:
        head.append("No game attached — league-average opponent")
    if r.get("line") is not None and side:
        head.append(f"{'🟢' if side == 'OVER' else '🔴'} **{side} {_fmt(r.get('line'))}**")
    bits = [f"**Proj {_fmt(r.get('projection'))}**"]
    if isinstance(r.get("edge"), (int, float)):
        bits.append(f"Edge {r['edge']:+.1f}")
    if isinstance(r.get("confidence"), (int, float)):
        bits.append(f"Conf {r['confidence']:.0f}%")
    head.append(" · ".join(bits))
    vals = [v for v in ((hist or {}).get("values") or []) if isinstance(v, (int, float))]
    if vals:
        l10 = vals[:10]
        s = f"L10 avg {sum(l10) / len(l10):.1f}"
        ln = r.get("line")
        if isinstance(ln, (int, float)):
            o10 = sum(1 for v in l10 if v > ln)
            o5 = sum(1 for v in l10[:5] if v > ln)
            s += f" · over {ln:g} in **{o10}/{len(l10)}** · L5 {o5}/{min(5, len(l10))}"
        else:
            s += " · last 5: " + " ".join(f"{v:g}" for v in l10[:5])
        head.append(s)
    e.description = "\n".join(head)

    # THE TOP CHIPS: minutes, the opponent's pace, who is out.
    pace = "—"
    if r.get("pace_rank") and opp:
        pr = int(r["pace_rank"])
        pace = (f"{opp} {_ordinal(31 - pr)}-fastest" if pr > 15 else f"{opp} {_ordinal(pr)}-slowest") \
            + f"  {_fx(r.get('pace_factor'))}"
    ab = r.get("absences") or {}
    out = [x if isinstance(x, str) else (x or {}).get("player") or (x or {}).get("name")
           for x in (ab.get("absent") or [])]
    out = [x for x in out if x]
    chips = [f"**Minutes** {_fmt(r.get('minutes'))}" + (f" · {r['rotation']}" if r.get("rotation") else ""),
             f"**Pace** {pace}",
             "**Out** " + (", ".join(out[:3]) + ("" if ab.get("applied") else " (no adj.)") if out else "none")]
    e.add_field(name="Built from", value="\n".join(chips)[:1024], inline=False)

    drivers = r.get("drivers") or {}
    comps = r.get("components") or {}
    for st, dr in drivers.items():
        if not isinstance(dr, dict):
            continue
        val = comps.get(st)
        if val is None and len(drivers) == 1:
            val = r.get("projection_mean", r.get("projection"))
        e.add_field(name=f"{STAT_WORD.get(st, st)}" + (f" · {_fmt(val)}" if isinstance(val, (int, float)) else ""),
                    value="\n".join(_stat_rows(r, st, dr))[:1024], inline=False)

    # A short note, two lines at most, each said once. The Minutes and Out
    # rows above already carry the minutes and absence caveats, and the
    # confidence cap's reason repeated the early-season caveat word for word.
    cr = r.get("cap_reason")
    cav = []
    for c in _caveats(r):
        if c.startswith("minutes ") or c.startswith("usage up"):
            continue
        if c == cr and r.get("early_season") and str(cr).startswith("early season"):
            continue
        if c not in cav:
            cav.append(c)
    if cav:
        e.add_field(name="Note", value="\n".join(f"⚠️ {c}" for c in cav[:2])[:1024], inline=False)
    e.set_footer(text="Opp D rank: 1st allows the least · ▲▼ effect on the projection · "
                      + FOOTER_GENERIC)
    return e


STATUS_WORD = {"out": "Out", "doubtful": "Doubtful", "questionable": "Questionable",
               "probable": "Probable", "available": "Available"}
BOOK_TAG = {"prizepicks": "PP", "underdog": "UD"}


def _status_icon(new: str) -> str:
    s = (new or "available").lower()
    return "🔻" if s in ("out", "doubtful") else "❓" if s == "questionable" else "✅"


def _et_clock(iso_ts) -> str:
    try:
        import datetime as _dt
        from zoneinfo import ZoneInfo
        t = _dt.datetime.fromisoformat(str(iso_ts).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=_dt.timezone.utc)
        t = t.astimezone(ZoneInfo("America/New_York"))
        return f"{t.hour % 12 or 12}:{t:%M} {t:%p} ET"
    except Exception:  # noqa: BLE001
        return ""


def tracker_play_lines(pl: dict) -> list:
    """One play of a tracker update, as short lines — shared by the admin
    card and (in the same words) the website's NBA updates tab."""
    books = " · ".join(BOOK_TAG.get(b, b) for b in pl.get("books") or [])
    out = [f"**{pl.get('player')}** · {pl.get('lean') or ''} {_fmt(pl.get('line'))} {pl.get('label') or ''}"
           + (f" · {books}" if books else "")]
    for c in pl.get("changes") or []:
        who = "Own status" if c.get("why") == "own" else f"{c.get('name')} (teammate)"
        out.append(f"{_status_icon(c.get('new'))} {who}: {STATUS_WORD.get(c.get('old'), c.get('old'))} → "
                   f"**{STATUS_WORD.get(c.get('new'), c.get('new'))}**"
                   + (f" · {str(c['detail']).lower()}" if c.get("detail") else ""))
    if pl.get("lineup"):
        out.append("🧾 " + ("Not in the confirmed starters" if pl["lineup"] == "not_starting"
                            else "Missing from the published lineup"))
    rr = pl.get("rerun")
    if rr and rr.get("skipped"):
        out.append(f"⛔ Off the board — {str(rr.get('reason') or 'not priced').split(' — ')[0].lower()}")
    elif rr:
        bits = [f"Proj {_fmt(rr.get('projection_old'))} → **{_fmt(rr.get('projection'))}**"]
        bits.append(f"⚠️ **lean flipped** {rr.get('lean_old')} → {rr.get('lean')}" if rr.get("flipped")
                    else f"lean holds ({rr.get('lean') or '—'})")
        mo, mn = rr.get("minutes_old"), rr.get("minutes")
        if isinstance(mo, (int, float)) and isinstance(mn, (int, float)) and abs(mn - mo) >= 1:
            bits.append(f"min {mo:.0f} → {mn:.0f}")
        if isinstance(rr.get("confidence"), (int, float)):
            bits.append(f"conf {rr['confidence']:.0f}%")
        out.append(" · ".join(bits))
    return out


def build_tracker_embed(update: dict):
    """The NBA tracker's admin card (operator, 2026-10-21: "admin alert needs
    to be cleaned up"): one card per read, both books, one block per posted
    play — the play, each status change on one line, the re-run on one line.
    Orange when a lean flipped or a posted player is off the board."""
    import discord
    if not update or not update.get("plays"):
        return None
    md = _md(update.get("slate"))
    clock = _et_clock(update.get("seen_at"))
    head = "NBA lineup check" if update.get("kind") == "lineup" else "NBA status update"
    urgent = any((pl.get("rerun") or {}).get("flipped") or (pl.get("rerun") or {}).get("skipped")
                 or pl.get("lineup") for pl in update["plays"])
    e = discord.Embed(title=" · ".join(x for x in (f"🏀 {head}", md, clock) if x),
                      colour=0xE67E22 if urgent else COLOR)
    e.description = "\n\n".join("\n".join(tracker_play_lines(pl)) for pl in update["plays"])[:4000]
    e.set_footer(text="Baseline · NBA availability tracker")
    return e


def build_intro_embed():
    """The 'how this works' post for the NBA projections channel (operator,
    2026-10-21: "there also needs to be a how to use post sent out as well").

    The SAME SHAPE as the tennis and NFL intros (nfl.post.build_intro_embed):
    numbered commands, the options under each, one line on what it returns, a
    rule, then the props and the closing notes. Members already know the
    layout; a third sport should not make them learn another.
    """
    import discord
    rule = "―" * 24
    e = discord.Embed(
        title="🏀 NBA Projections — How To Use",
        color=COLOR,
        description=(
            f"{rule}\n"
            "**Type `/` in this channel to see every command and its "
            "options.**\n\n"

            "1️⃣ `/nbaprop` — Project any prop\n"
            "player · prop · line · opponent\n"
            "Returns the projection, the lean, a confidence % and the edge vs "
            "your line, his last 10 against it, and what the number is built "
            "from. Leave opponent empty for his next game.\n\n"

            "2️⃣ `/nbaform` — Current form\n"
            "player · stat\n"
            "His last 10 games, line by line.\n\n"

            "3️⃣ `/nbahistory` — Over/under history\n"
            "player · prop · line\n"
            "How often he has cleared that number.\n\n"

            "4️⃣ `/nbaspread` — Point spread\n"
            "team · opponent · spread · venue\n"
            "The chance each side covers, the projected margin and what it "
            "is built from. Venue defaults to tonight's schedule.\n\n"

            "5️⃣ `/nbamoneyline` — Moneyline\n"
            "team · opponent · odds · venue\n"
            "Each side's chance to win and its fair price — add the book's "
            "odds to see the edge.\n\n"

            f"{rule}\n"
            "Props: Points · Rebounds · Assists · 3-Pointers Made · "
            "Pts+Rebs+Asts · Pts+Rebs · Pts+Asts · Rebs+Asts · Fantasy Score\n"
            "Teams: type the name or the abbreviation — `BOS`, `Lakers`.\n\n"

            "Replies are private — only you see them. Keep this channel for bot "
            "commands only.\n"
            "_Model projections, not betting advice._"))
    return e


def build_form_embed(player: str, rows: list, stat: str = "pts"):
    """Recent game log with trend arrows — the NBA /nbaform."""
    import discord
    e = discord.Embed(title=f"🏀 {player} — recent form", colour=COLOR)
    if not rows:
        e.description = "No recent games."
        return e
    lines, prev = [], None
    for r in rows[:10]:
        v = r.get(stat)
        arrow = "" if prev is None else (" ▲" if v > prev else " ▼" if v < prev else " ▬")
        lines.append(f"`{str(r.get('game_date'))[:10]}` {r.get('matchup','')} · "
                     f"**{v}** {stat} · {r.get('min')} min{arrow}")
        prev = v
    e.description = "\n".join(lines)
    e.set_footer(text=FOOTER_GENERIC)
    return e


def build_history_embed(player: str, stat: str, line: float, rows: list):
    """How often the player cleared this line in his last N — /nbahistory."""
    import discord
    e = discord.Embed(
        title=f"🏀 {player} — {stat} vs {line:g}", colour=COLOR)
    if not rows:
        e.description = "No games to compare."
        return e
    vals = [r.get(stat) for r in rows if isinstance(r.get(stat), (int, float))]
    over = sum(1 for v in vals if v > line)
    push = sum(1 for v in vals if v == line)
    e.description = (f"**{over}/{len(vals)}** cleared {line:g} "
                     f"({over / len(vals):.0%})"
                     + (f" · {push} push" if push else ""))
    e.add_field(
        name=f"Last {len(vals)}",
        value=" ".join(("🟢" if v > line else "⚪" if v == line else "🔴")
                       for v in vals)[:1024],
        inline=False)
    e.set_footer(text=FOOTER_GENERIC)
    return e


def build_line_alert_embed(alert: dict):
    """A posted play's line has moved.

    A FLIP IS THE HEADLINE, not the move. A line drifting while our lean holds
    is information; a line crossing our projection means the bet we posted is no
    longer the bet on offer, and those two deserve to look different at a glance
    rather than being the same grey notice with different numbers in it.
    """
    import discord
    from .props import PROP_LABEL
    flipped = bool(alert.get("flipped"))
    prop = PROP_LABEL.get(alert.get("prop"), alert.get("prop") or "")
    e = discord.Embed(
        title=("⚠️ NBA line FLIPPED our lean" if flipped else "🏀 NBA line moved"),
        colour=(0xE67E22 if flipped else COLOR))
    old, new = alert.get("old_line", alert.get("old")), alert.get("new_line", alert.get("new"))
    body = [f"**{alert.get('player')}** · {prop}",
            f"{_fmt(old)} → **{_fmt(new)}**"
            + (f"  ({alert.get('book')})" if alert.get("book") else "")]
    if isinstance(alert.get("projection"), (int, float)):
        body.append(f"Our projection **{_fmt(alert['projection'], 2)}** — unchanged")
    if flipped:
        body.append(f"Lean was **{alert.get('old_lean')}**, now "
                    f"**{alert.get('new_lean')}** at the new number.")
    e.description = "\n".join(body)
    e.set_footer(text=FOOTER_GENERIC)
    return e


# ── /nbaspread and /nbamoneyline (operator, 2026-10-22) ─────────────────────
# The tennis /spread card's shape — the chance each side clears, the projected
# margin, what clearing takes in plain words — on nba/games.py's team model.
GAME_FOOTER = "Ranks of 30: 1st = most scored / fewest allowed / fastest · "


def _game_when(iso_ts) -> str:
    """'Thu 7:30 PM ET' from an ESPN tip-off, '' when unparseable."""
    try:
        import datetime as _dt
        from zoneinfo import ZoneInfo
        t = _dt.datetime.fromisoformat(str(iso_ts).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=_dt.timezone.utc)
        t = t.astimezone(ZoneInfo("America/New_York"))
        return f"{t:%a} {t.hour % 12 or 12}:{t:%M} {t:%p} ET"
    except Exception:  # noqa: BLE001 — the time is decoration
        return ""


def _game_venue(g: dict) -> str:
    """Which venue the number used, and where that came from."""
    from . import games as _g
    tm, op, v = g.get("team"), g.get("opponent"), g.get("venue")
    src = g.get("venue_source")
    if src == "schedule":
        home, away = (tm, op) if v == "home" else (op, tm)
        when = _game_when(g.get("tipoff"))
        return f"{away} @ {home}" + (f" · {when}" if when else "") + " — from the schedule"
    if v == "neutral":
        return ("Neutral court" + (" — your choice" if src == "chosen" else
                                   f" — no meeting on the schedule; set venue for home court "
                                   f"(worth {_g.HCA:.1f} pts)"))
    return f"{tm} {'at home' if v == 'home' else 'on the road'} — your choice"


def _game_built_from(g: dict) -> str:
    """Offence and defence per 100, pace, home court, and how much of each
    rating is this season — the 'where it comes from' rows."""
    tm, op = g.get("team"), g.get("opponent")
    lines = []
    for ab, r in ((tm, g.get("team_ratings") or {}), (op, g.get("opp_ratings") or {})):
        lines.append(f"**{ab}** offense **{_fmt(r.get('ortg'))}** per 100 "
                     f"({_ordinal(r.get('ortg_rank'))}) · defense **{_fmt(r.get('drtg'))}** "
                     f"({_ordinal(r.get('drtg_rank'))})")
    hca = g.get("hca") or 0.0
    lines.append(f"**Pace** {_fmt(g.get('pace'))} possessions · **Home court** "
                 + (f"{abs(hca):.1f} pts to {tm if hca > 0 else op}" if hca else "none (neutral)"))
    tr, orr = g.get("team_ratings") or {}, g.get("opp_ratings") or {}

    def _n(ab, r):
        n = int(r.get("games") or 0)
        return f"{ab} {n} game{'s' if n != 1 else ''}"
    blended = (tr.get("prior_weight") or 0) > 0 or (orr.get("prior_weight") or 0) > 0
    lines.append(f"**This season** {_n(tm, tr)} · {_n(op, orr)}"
                 + (f" — last season counts as {max(tr.get('prior_weight') or 0, orr.get('prior_weight') or 0):g} more"
                    if blended else " — this season only"))
    return "\n".join(lines)


def _game_profile(g: dict) -> str:
    tm, op = g.get("team"), g.get("opponent")
    pw = g.get("p_win") or 0.0
    return (f"Projected score **{tm} {g.get('pts_team', 0):.0f} – {g.get('pts_opp', 0):.0f} {op}**"
            f" · total {g.get('total', 0):.0f} · **{tm if pw >= 0.5 else op} wins "
            f"{max(pw, 1 - pw) * 100:.0f}%**")


GAME_NOTE = ("⚠️ Team ratings only — tonight's injury report, rest and recent "
             "trades are not in this number.")


def build_spread_embed(g: dict, spread: float):
    """/nbaspread — the chance `team` covers `spread` (negative = laying
    points, positive = receiving them). Settles on the final margin,
    overtime included."""
    import discord
    from . import games as _g
    tm, op = g["team"], g["opponent"]
    c = _g.cover(g["margin"], spread, g.get("sd"))
    pc, pp, po = c["p_cover"], c["p_push"], c["p_other"]
    e = discord.Embed(title="🏀 Point Spread", colour=COLOR if pc >= po else 0x8B0000)
    e.description = f"**{tm}** {spread:+g}  vs  **{op}**\n_{_game_venue(g)}_"

    # Spell out what covering REQUIRES in points — the tennis card's rule.
    whole = float(spread).is_integer()
    n = int(abs(spread))
    if spread < 0:                                   # laying points
        need = f"winning by {n + 1}+"
    else:                                            # receiving points
        max_loss = (n - 1) if whole else n
        need = (f"losing by {max_loss} or fewer, or winning outright"
                if max_loss > 0 else "winning outright")
    push = (f" A {n}-point {tm} {'win' if spread < 0 else 'loss'} is a push." if whole else "")
    m = g.get("margin") or 0.0
    rows = [f"🎯 **{pc * 100:.0f}% chance {tm} covers {spread:+g}**",
            f"↩️ {po * 100:.0f}% chance {op} covers {-spread:+g}"]
    if pp > 0:
        rows.append(f"⚖️ {pp * 100:.0f}% push")
    rows.append(f"📐 Projected margin · **{tm} {'wins' if m >= 0 else 'loses'} by {abs(m):.1f}**")
    rows.append(f"_Covering {spread:+g} means {need}.{push}_")
    e.add_field(name=f"Chance to cover {spread:+g}", value="\n".join(rows)[:1024], inline=False)
    e.add_field(name="Where it comes from", value=_game_built_from(g)[:1024], inline=False)
    e.add_field(name="Game profile", value=_game_profile(g)[:1024], inline=False)
    e.add_field(name="Note", value=GAME_NOTE, inline=False)
    e.set_footer(text=GAME_FOOTER + FOOTER_GENERIC)
    return e


def build_moneyline_embed(g: dict, odds: int = None):
    """/nbamoneyline — each side's chance to win and the price that breaks
    even on it; with the book's odds, their implied chance and the edge in
    percentage points. A single price cannot be de-vigged, so the implied
    figure carries the book's margin and the card says so."""
    import discord
    from . import games as _g
    tm, op = g["team"], g["opponent"]
    pw = g.get("p_win") or 0.0
    po = 1.0 - pw
    e = discord.Embed(title="🏀 Moneyline", colour=COLOR if pw >= 0.5 else 0x8B0000)
    e.description = f"**{tm}**  vs  **{op}**\n_{_game_venue(g)}_"
    ft, fo = _g.fair_american(pw), _g.fair_american(po)
    m = g.get("margin") or 0.0
    rows = [f"🎯 **{tm} wins {pw * 100:.0f}%** · fair price **{ft:+d}**",
            f"↩️ {op} wins {po * 100:.0f}% · fair price {fo:+d}",
            f"📐 Projected margin · **{tm} {'wins' if m >= 0 else 'loses'} by {abs(m):.1f}**",
            "_The fair price is the one that breaks even at that chance._"]
    e.add_field(name="Chance to win", value="\n".join(rows)[:1024], inline=False)
    imp = _g.implied(odds) if odds is not None else None
    if imp is not None:
        edge = (pw - imp) * 100.0
        e.add_field(
            name=f"Against {tm} {int(odds):+d}",
            value=(f"Book's implied chance **{imp * 100:.1f}%** (its margin included)\n"
                   f"Model **{pw * 100:.1f}%** → edge **{edge:+.1f} pts** "
                   f"({'the model is above the price' if edge > 0 else 'the price already asks more than the model gives'})"),
            inline=False)
    e.add_field(name="Where it comes from", value=_game_built_from(g)[:1024], inline=False)
    e.add_field(name="Game profile", value=_game_profile(g)[:1024], inline=False)
    e.add_field(name="Note", value=GAME_NOTE, inline=False)
    e.set_footer(text=GAME_FOOTER + FOOTER_GENERIC)
    return e
