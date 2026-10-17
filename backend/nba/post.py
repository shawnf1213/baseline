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


def build_board_embed(rows: list, book: str, shadow: bool = True,
                      slate: str = None, star=None, preseason: bool = False,
                      rescan: str = None, new_keys=None, dropped: list = None):
    """The ranked NBA board for one book — the tennis board's shape.

    TITLE IS M/D, NOT AN ISO DATE. It read "2026-10-05 PrizePicks NBA Board"
    against tennis's "10/5 PrizePicks Board". Same information, four times the
    width, and it made the two sports look like different products in the same
    server. _md() is shared by the board, the recap and the footer so the three
    cannot drift.

    The footer carries the slate too, matching tennis's trailing "• 10/5" —
    without it a board scrolled past in a channel has no date on it at all.

    `preseason` names the board as one and adds the one-line note above; an
    exhibition board is otherwise the same shape. `rescan` is the label of a
    later scan of the same slate ("3pm Rescan"): plays in `new_keys` (a set of
    (player, prop)) were not on the earlier board and are marked 🆕, and
    `dropped` lists the earlier plays that no longer clear the bar, so a
    reader can see what moved without diffing two posts.
    """
    import discord
    label = "PrizePicks" if book == "prizepicks" else "Underdog"
    md = _md(slate)
    kind = "NBA Preseason Board" if preseason else "NBA Board"
    title = (f"🏀 {md} {label} {kind}" + (f" · {rescan}" if rescan else "")
             ).replace("  ", " ").strip()
    foot = (FOOTER_GENERIC + (f" • {md}" if md else "")
            + (" · preseason" if preseason else "")
            + (" · shadow" if shadow else ""))
    e = discord.Embed(title=title,
                      colour=COLOR_SHADOW if shadow else COLOR)
    new_keys = set(new_keys or ())
    if not rows:
        e.description = "No plays cleared the bar on this slate."
        if dropped:
            e.description += ("\n\n**Off the board since the earlier scan:** "
                              + " · ".join(dropped)[:800])
        if preseason:
            e.description = PRESEASON_NOTE + "\n\n" + e.description
        e.set_footer(text=foot)
        return e

    # THE SAME CONVICTION DIVIDER THE TENNIS BOARD DRAWS, at the first sub-80
    # play, and only when the board actually spans both tiers. Lets a reader
    # separate conviction from coverage at a glance rather than reading ten
    # percentages and working it out.
    blocks, divided = [], False
    has_conviction = any(isinstance(r.get("confidence"), (int, float))
                         and r["confidence"] >= 80 for r in rows)
    for i, r in enumerate(rows, 1):
        c = r.get("confidence")
        if (has_conviction and not divided
                and isinstance(c, (int, float)) and c < 80):
            blocks.append("**— Volume plays (60–79%) —**")
            divided = True
        line = _ranked_line(r, i)
        if star is not None and r is star:
            line = "⭐ " + line
        elif rescan and _play_key(r) in new_keys:
            line = "🆕 " + line
        blocks.append(line)
    if dropped:
        blocks.append("**Off the board since the earlier scan:** "
                      + " · ".join(dropped)[:800])
    e.description = "\n\n".join(blocks)[:4000]
    if preseason:
        e.description = (PRESEASON_NOTE + "\n\n" + e.description)[:4000]
    if shadow:
        e.description = ("⚠️ **SHADOW** — NBA is in testing. This board is not "
                         "part of the public record.\n\n" + e.description)[:4000]
    e.set_footer(text=foot)
    return e


def build_prop_embed(r: dict, line=None):
    """A single on-demand projection — what /nbaprop returns."""
    import discord
    if not r:
        return None
    side = _side(r)
    colour = COLOR if side == "OVER" else 0x8B0000 if side == "UNDER" else COLOR
    e = discord.Embed(
        title=f"🏀 {r.get('player')} — {r.get('label') or r.get('prop')}",
        colour=colour)
    body = [f"**Projection** {_fmt(r.get('projection'), 2)}"]
    if r.get("fair_line") is not None:
        body.append(f"**Fair line** {_fmt(r.get('fair_line'), 2)}  "
                    f"_(the 50/50 point — the projection is a mean, and this "
                    f"stat is right-skewed)_")
    if r.get("line") is not None:
        body.append(f"**Book line** {_fmt(r.get('line'))} · "
                    f"**{side or '—'}** · edge {_fmt(r.get('edge'), 2)} "
                    f"({_fmt(r.get('edge_sd'), 2)}σ)")
    if r.get("confidence") is not None:
        body.append(f"**Confidence** {r['confidence']}%"
                    + (f" _(capped: {r.get('cap_reason')})_"
                       if r.get("cap_reason") else ""))
    e.description = "\n".join(body)

    if r.get("components"):
        # The components sum to the MEAN; the headline is the fair line.
        _mean = r.get("projection_mean", r.get("projection"))
        e.add_field(
            name="Components",
            value=" + ".join(f"{k} {v}" for k, v in r["components"].items())
                  + f" = {_fmt(_mean, 2)} avg"
                  + (f" · fair line {_fmt(r.get('projection'), 2)}"
                     if r.get("projection_mean") is not None else ""),
            inline=False)

    # ── SUPPORTING STATS ─────────────────────────────────────────────────────
    # Matching the depth the tennis cards give surface stats: the numbers the
    # adjustments are MADE OF, not just the adjusted result. A reader who cannot
    # see "28th vs guards" and "24.1 home / 20.8 away" has to take the
    # projection on trust, which is the opposite of what this product sells.
    ctx = [f"**Minutes** {_fmt(r.get('minutes'))} ({r.get('rotation')})"
           + (f" · preseason, {r.get('pre_games') or 0} games"
              if r.get("preseason") else "")
           + f" · **Games** {r.get('games_in_window')}"]
    if r.get("def_basis"):
        tag = "vs position" if r.get("def_by_position") else "team-level"
        ctx.append(f"**Defense** {r['def_basis']} → ×{r.get('def_factor')} "
                   f"_({tag})_")
    sp = r.get("split") or {}
    if isinstance(sp.get("home"), (int, float)) or isinstance(sp.get("away"), (int, float)):
        where = ("HOME" if r.get("home") else "AWAY") if r.get("home") is not None else "—"
        ctx.append(f"**Home/Away** {_fmt(sp.get('home'))} home / "
                   f"{_fmt(sp.get('away'))} away "
                   f"({sp.get('home_games', 0)}/{sp.get('away_games', 0)} games)"
                   f" · playing **{where}** → ×{r.get('home_factor')}")
        if r.get("home_used"):
            ctx.append(f"_{r['home_used']}_")
    if r.get("pace_basis"):
        ctx.append(f"**Pace** {r['pace_basis']}")
    if r.get("market_basis") and isinstance(r.get("market_factor"), (int, float)) \
            and r.get("market_factor") != 1.0:
        ctx.append(f"**Market** {r['market_basis']}")
    if r.get("usage_vacuum_basis"):
        ctx.append(f"**Usage** {r['usage_vacuum_basis']}")
    e.add_field(name="Supporting stats", value="\n".join(ctx)[:1024],
                inline=False)

    cav = _caveats(r)
    if cav:
        e.add_field(name="Read this with", value="\n".join(f"• {c}" for c in cav)[:1024],
                    inline=False)
    e.set_footer(text=FOOTER_GENERIC)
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
