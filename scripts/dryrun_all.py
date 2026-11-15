"""DRY RUN of every sport's board (FREEZE_LOG 82): the real scans, the real slip
rule (slips only from confidence bands with a 60%+ graded record, the rest
singles) and the real post builders — posted to the TEST channel ONLY (pass
--print to post nothing at all). Nothing reaches a member channel, nobody is
pinged, no pick or priced play is logged.

    railway run -p a98a6b90-31b0-4044-b729-cff66387ffe9 -s 40eec350-2998-4423-b6b8-6160ecb673ed \
        -e production python scripts/dryrun_all.py [--print] [--sports tennis,nba,nfl]
"""
import asyncio
import datetime
import logging
import os
import sys
import time

HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "discord-bot")
sys.path.insert(0, HERE)
os.chdir(HERE)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                    stream=sys.stdout, force=True)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import discord  # noqa: E402
import bot  # noqa: E402
import nba_waves  # noqa: E402

# A LOCAL RUN SHARES THE BOT'S TOKEN WITH THE LIVE BOT, so Discord hands it the
# members' slash commands too. It must never answer one: on 2026-11-03 six
# /prop calls failed on the live bot ("Unknown interaction") while a dry run
# was connected and acknowledged them first. Interactions stay with the live bot.
bot.client.tree._from_interaction = lambda interaction: None

PRINT_ONLY = "--print" in sys.argv
# Where the dry run posts (operator 2026-11-03: "it needs to post here
# 1564444694778478722" — the test channel). --channel <id> overrides.
CHANNEL = int(sys.argv[sys.argv.index("--channel") + 1] if "--channel" in sys.argv
              else os.getenv("DRYRUN_CHANNEL_ID", "1564444694778478722"))
SPORTS = (sys.argv[sys.argv.index("--sports") + 1].split(",") if "--sports" in sys.argv
          else ["tennis", "nba", "nfl"])
# --clean posts ONLY what subscribers would receive — each board's live
# messages, grouped exactly as bot._post_list_and_slips sends them — with no
# banner and no notes (operator 2026-11-03: "the extra text needs to be removed
# by the time boards post to subscribers"). Nobody is pinged either way.
CLEAN = "--clean" in sys.argv
# --record (NBA waves): read today's record, read only, so the mock shows what
# tonight's remaining live waves will post — not a fresh day's.
RECORD = "--record" in sys.argv
NONE = discord.AllowedMentions.none()
log = logging.getLogger("dryrun")
bot.pick_of_day.PRICED_PLAY_FLAG = False        # no priced-play records from a dry run
RESULTS = []                                     # (sport, book, summary, embeds)
LIVE = []                                        # (head, msgs) per board, in RESULTS order


def _bands_line(b):
    tab = ", ".join(f"{k} {w}-{l} ({100 * w / (w + l):.0f}%)" for k, (w, l) in sorted(b["table"].items()))
    return f"qualifying bands: {', '.join(sorted(b['ok'])) or 'none'} | record: {tab}"


def _summary(sport, book, star, slips, lst, rows_n, bands, extra=""):
    return (f"**{sport} · {book}** — {rows_n} qualified play(s) on the scan; "
            f"⭐ {('**' + str(star.get('player')) + '**') if star else 'none'}; "
            f"list of {len(lst)}, {len(slips)} slip(s){extra}\n{_bands_line(bands)}")


# --fanduel stamps FanDuel's line on each play FanDuel lists, exactly as the
# live post does with FD_ON_BOARDS=1 (operator 2026-11-04: "add it to lists
# and slips too but send these to test channel first").
FANDUEL = "--fanduel" in sys.argv


async def _embeds(star, slips, lst, **kw):
    """Exactly the live post's messages (bot.board_post: the list, then the
    slips), flattened; the head line rides first as text. The unflattened
    messages are kept for --clean."""
    if FANDUEL:
        n = await bot.annotate_fanduel(kw.get("sport"), [star] + list(lst or []) + [x for s in slips for x in s],
                                       force=True)
        log.info("dry run: %s — %d play(s) carry FanDuel's line", kw.get("sport"), n)
    head, msgs = bot.board_post(star, slips, lst, **kw)
    LIVE.append((head, msgs))
    return head, [e for m in msgs for e in m]


async def _tennis():
    bands = await bot.slip_bands("tennis")
    # Exactly the board's call: open (posted, ungraded) plays leave first.
    _pre_keys, _pre_matches = await bot._open_play_filters()
    bundle = await bot.pick_of_day.generate_ranked_and_slip(exclude=_pre_keys,
                                                            exclude_matches=_pre_matches,
                                                            drop_props=bot._tennis_drop_props())
    ranked = bundle.get("ranked")
    if ranked is None:
        RESULTS.append(("Tennis", "prizepicks", "**Tennis** — the PrizePicks board could not be read", []))
        return
    star = ranked[0] if (bundle.get("has_star") and ranked) else None
    # The list pass, exactly as _post_daily_picks runs it (every prop).
    is_open = (lambda p: bot.pick_of_day.is_open_play(p, _pre_keys, _pre_matches))
    list_ranked = None
    if bot._tennis_drop_props():
        lb = await bot.pick_of_day.generate_ranked_and_slip(exclude=_pre_keys,
                                                            exclude_matches=_pre_matches,
                                                            drop_props=None)
        list_ranked = [p for p in (lb.get("ranked") or []) if not is_open(p)]
    legs = await bot._slip_legs_for("tennis", ranked, bot.pick_of_day._match_key, star)
    slips = bot.pair_slips(legs)
    lst = list(list_ranked) if list_ranked else list(ranked)
    if star is not None:
        lst = [star] + [r for r in lst if bot._tennis_play_key(r) != bot._tennis_play_key(star)]
    lst = lst[:bot.pick_of_day.MAX_RANKED_PLAYS]
    when = bot._slate_date([star] if star else (lst or ranked))
    head, embeds = await _embeds(star, slips, lst, when=when, sport="Tennis",
                           leg=bot._tennis_pairing_leg, board=bot.tennis_board_embeds)
    RESULTS.append(("Tennis", "prizepicks",
                    _summary("Tennis", "prizepicks", star, slips, lst, len(ranked), bands)
                    + f"\nhead: {head.replace('@everyone', '[everyone ping]')}", embeds))


async def _nba():
    nb = bot._nba_import("nba.board")
    nprops = bot._nba_import("nba.props")
    bands = await bot.slip_bands("nba")
    leg = (lambda r: bot._nba_pairing_leg(r, nprops.PROP_LABEL))
    for book in ("prizepicks", "underdog"):
        rows, slate = [], str(nb.slate_date())
        base = datetime.date.fromisoformat(slate)
        for k in range(0, 3):                       # tonight's slate, else the next with games
            d = base + datetime.timedelta(days=k)
            # The slate as a STRING, exactly as the live board passes it:
            # nba.board.games_on cannot parse a date object and then prices
            # every upcoming game under the wrong day (11/03's dry run did).
            rows = await asyncio.to_thread(nb.scan_board, book, None, True, str(d)) or []
            if rows:
                slate = str(d)
                break
        star = nb.pick_star(rows) if rows else None
        top = rows[:bot.NBA_MAX_PLAYS]
        if star is not None:
            top = [star] + [r for r in top if r is not star][:max(0, bot.NBA_MAX_PLAYS - 1)]
        plays = await bot._slip_legs_for("nba", rows, bot._nba_game_of, star)
        slips = bot.pair_slips(plays)
        when = datetime.date.fromisoformat(slate)
        _sh = bool(getattr(bot._nba_import("nba"), "SHADOW", False))   # as the live post reads it
        head, embeds = await _embeds(star, slips, top, when=when, sport="NBA", leg=leg,
                               board=lambda r_, st, b=book, s=slate, sh=_sh: bot.nba_board_embeds(
                                   r_, st, book=b, slate=s, shadow=sh))
        cal = [f"{r.get('player')} {r.get('prop')}: shown {r.get('confidence')} "
               f"(framework {r.get('confidence_framework')})" for r in plays]
        RESULTS.append(("NBA", book, _summary("NBA", book, star, slips, top, len(rows), bands,
                                              f" · slate {slate}")
                        + ("\ncalibrated confidence: " + "; ".join(cal) if cal else "")
                        + f"\nhead: {head.replace('@everyone', '[everyone ping]')}", embeds))


async def _nba_waves():
    """NBA WAVES (operator 2026-11-15), simulated as a FRESH wave day over
    tonight's remaining waves: each wave built by bot.nba_wave_build exactly as
    the live wave builds it, the day's ⭐ and slips carried from wave to wave.
    Nothing is logged; the record is not read (a fresh day)."""
    nb = bot._nba_import("nba.board")
    nprops = bot._nba_import("nba.props")
    bands = await bot.slip_bands("nba")
    leg = (lambda r: bot._nba_pairing_leg(r, nprops.PROP_LABEL))
    slate = str(nb.slate_date())
    plan = await bot._nba_wave_plan_for(slate)
    now = datetime.datetime.now(datetime.timezone.utc)
    _sh = bool(getattr(bot._nba_import("nba"), "SHADOW", False))
    for book in ("prizepicks", "underdog"):
        rows = await asyncio.to_thread(nb.scan_board, book, None, True, slate) or []
        # --record: start from today's RECORD (read only), as the live waves do —
        # the day's ⭐ already posted, the players already shown, the waves
        # already in the record skipped. Without it, a fresh day.
        record = []
        if RECORD:
            record = await bot._nba_record_today(bot._nba_import("nba.store"), book, slate) or []
        star_done, slips_held, shown = False, 0, set()
        for w in plan.get("waves") or []:
            if w["first_tip"] <= now:
                continue                                  # tipped: its games are off the scan
            if record and nba_waves.already_posted(record, rows, w):
                continue
            b = await bot.nba_wave_build(nb, book, slate, rows, w, plan, record, star_done=star_done,
                                         slips_held=slips_held, shown_extra=shown)
            post_at = (w["first_tip"] - datetime.timedelta(minutes=bot.NBA_WAVE_LEAD_MIN)
                       ).astimezone(bot.POD_TZINFO).strftime("%H:%M")
            if not b["top"] and not b["slips"]:
                RESULTS.append(("NBA wave", book, f"**NBA wave {w['id'] + 1} · {book}** — {w['label']} "
                                f"(posts {post_at} ET): nothing to post"
                                + (" — no slip (a slip needs plays from two of the wave's games)"
                                   if bot.NBA_WAVE_SLIPS else ""), []))
                continue
            head, embeds = await _embeds(b["star"], b["slips"], b["top"],
                                         when=datetime.date.fromisoformat(slate), sport="NBA", leg=leg,
                                         board=lambda r_, st, bk=book, s=slate, sh=_sh: bot.nba_board_embeds(
                                             r_, st, book=bk, slate=s, shadow=sh), head=b["head"])
            star_done = star_done or b["star"] is not None
            slips_held += len(b["slips"])
            shown |= {str(r.get("player")) for r in list(b["top"]) + [p for s in b["slips"] for p in s]}
            RESULTS.append(("NBA wave", book,
                            _summary(f"NBA wave {w['id'] + 1}", book, b["star"], b["slips"], b["top"],
                                     len([r for r in rows if str(r.get("game_id")) in set(w["game_ids"])]),
                                     bands, f" · {w['label']} · posts {post_at} ET"
                                            f"{' · the ⭐ wave' if w['id'] == plan.get('potd') else ''}")
                            + f"\nhead: {head.replace('@everyone', '[everyone ping]')}", embeds))


async def _nfl():
    nb = bot._nfl_import("nfl.board")
    bands = await bot.slip_bands("nfl")
    today = datetime.datetime.now(bot.POD_TZINFO).date()
    for book in ("prizepicks", "underdog"):
        rows, day = [], None
        for k in range(0, 7):                       # the next slate with lines
            d = today + datetime.timedelta(days=k)
            rows = await asyncio.to_thread(nb.scan_board, book, None, True, True, d, None) or []
            if rows:
                day = d
                break
        if not rows:
            RESULTS.append(("NFL", book, f"**NFL · {book}** — no slate with qualifying plays in the next 7 days", []))
            continue
        shown = rows[:bot.NFL_MAX_PLAYS]
        p0 = bot._nfl_win_prob(shown[0]) if shown else None
        star = shown[0] if (isinstance(p0, (int, float)) and p0 >= bot.NFL_POTD_MIN_PROB) else None
        multi = len({r.get("game_id") for r in rows if r.get("game_id")}) > 1
        _game = ((lambda r: r.get("game_id") or ("player", r.get("player"))) if multi
                 else (lambda r: ("player", r.get("player"))))
        legs = await bot._slip_legs_for("nfl", rows, _game, star)
        slips = bot.pair_slips(legs)
        shadow = not getattr(bot._nfl_import("nfl"), "NFL_ENABLED", False)
        head, embeds = await _embeds(star, slips, shown, when=day, sport="NFL", leg=bot._nfl_pairing_leg,
                               board=lambda r_, st, b=book, d=day, sh=shadow: bot.nfl_board_embeds(
                                   r_, st, book=b, when=d, date_label=f"{d.month}/{d.day}", shadow=sh))
        vers = sorted({str(r.get("model_version")) for r in rows})
        RESULTS.append(("NFL", book, _summary("NFL", book, star, slips, shown, len(rows), bands,
                                              f" · slate {day} · priced by {', '.join(vers)}")
                        + f"\nhead: {head.replace('@everyone', '[everyone ping]')}", embeds))


async def run_all():
    t0 = time.time()
    for s, fn in (("tennis", _tennis), ("nba", _nba), ("nbawaves", _nba_waves), ("nfl", _nfl)):
        if s not in SPORTS:
            continue
        try:
            await fn()
        except Exception as exc:  # noqa: BLE001
            log.exception("%s dry run FAILED", s)
            RESULTS.append((s, "-", f"**{s}** — DRY RUN FAILED: {type(exc).__name__}: {str(exc)[:200]}", []))
    log.info("dry run finished in %.0fs", time.time() - t0)


@bot.client.event
async def on_ready():       # REPLACES bot.on_ready — no other startup work runs
    try:
        await run_all()
        for sport, book, summary, embeds in RESULTS:
            print("\n" + summary)
            for e in embeds:
                print(f"  [{e.title}]\n    " + (e.description or "").replace("\n", "\n    "))
        if not PRINT_ONLY and CLEAN:
            # What subscribers receive, message for message — nothing added.
            ch = bot.client.get_channel(CHANNEL) or await bot.client.fetch_channel(CHANNEL)
            for head, msgs in LIVE:
                if not msgs:
                    continue
                await ch.send(content=head, embeds=msgs[0], allowed_mentions=NONE)
                for m in msgs[1:]:
                    await ch.send(embeds=m, allowed_mentions=NONE)
                await asyncio.sleep(0.5)
        elif not PRINT_ONLY:
            ch = bot.client.get_channel(CHANNEL) or await bot.client.fetch_channel(CHANNEL)
            stamp = datetime.datetime.now(bot.POD_TZINFO).strftime("%Y-%m-%d %H:%M ET")
            await ch.send(f"🧪 **DRY RUN — {stamp}** (FREEZE_LOG 82). Every sport's real scan, built "
                          f"with this release's code and posted HERE only: nothing went to a member "
                          f"channel, nobody was pinged, no pick was logged. Each board posts its "
                          f"list, then slips from its top four plays. These notes are the dry run's own — the board "
                          f"posts carry none of them (--clean shows only what subscribers get).",
                          allowed_mentions=NONE)
            for sport, book, summary, embeds in RESULTS:
                await ch.send(summary[:1900], allowed_mentions=NONE)
                for e in embeds:
                    await ch.send(embed=e, allowed_mentions=NONE)
                await asyncio.sleep(0.5)
    except Exception:  # noqa: BLE001
        log.exception("dry run FAILED")
    finally:
        await bot.client.close()


if __name__ == "__main__":
    bot.client.run(bot.DISCORD_BOT_TOKEN, reconnect=False, log_handler=None)
