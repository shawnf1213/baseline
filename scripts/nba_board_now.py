"""
Post one book's NBA board out of schedule — the bot's _nba_post_board, by hand
(operator, 2026-10-22: "repost the prizepicks nba board", after the 11:00 board
posted ten OVERs; FREEZE_LOG 47).

Run it through `railway run` on the BOT service so the Discord token and the
service token are INJECTED FROM THE ENVIRONMENT — never from arguments:

    cd E:/baseline && PYTHONIOENCODING=utf-8 railway run -p <bot project> \
        -s <bot service> -e production python scripts/nba_board_now.py \
        --book prizepicks [--post] [--no-ping]

Default is a DRY RUN: it scans the book, prints the board exactly as it would
post, and sends and records nothing. --post sends ONE message in the bot's
shape — the ⭐ Pick of the Day embed, then the board from #2 (no ⭐ earned: the
board from #1 under the bot's no-POTD line) — then logs the posted plays to the
record, records every priced line, shares the projections and republishes the
website board, as the scheduled board does. No phone push: the @everyone ping
is the notice. The bot's in-memory line watch is not armed from here; the
15:00 rescan re-arms it from the record.

The record dedupes on (book, slate, player, prop) over LIVE rows only, so a
play re-posted after its earlier row was excluded is logged with the numbers it
posted at (FREEZE_LOG 47). A live row still blocks a second post of the same
play: run it twice and the second logs nothing.
"""

import argparse
import asyncio
import logging
import os
import sys

# The sport packages and projshare live under backend/.
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))

logging.basicConfig(level=logging.WARNING,
                    format="%(levelname)s %(name)s %(message)s")
log = logging.getLogger("nba_board_now")

NBA_MAX_PLAYS = int(os.getenv("NBA_MAX_PLAYS", "10") or "10")
# Word for word the bot's (discord-bot/bot.py MSG_NO_POTD_HAS_BOARD).
MSG_NO_POTD_HAS_BOARD = (
    "**No Pick of the Day today — no play qualified for the ⭐ slot. Board below.**"
)


def _show(embeds, content):
    print(f"\ncontent: {content!r}")
    for e in embeds:
        print(f"\n== {e.title}\n{e.description or ''}")
        for f in e.fields:
            print(f"-- {f.name}\n{f.value}")
        if e.footer and e.footer.text:
            print(f"[{e.footer.text}]")


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", default="prizepicks", choices=("prizepicks", "underdog"))
    ap.add_argument("--day", metavar="YYYY-MM-DD", help="slate (default: the bot's)")
    ap.add_argument("--post", action="store_true", help="send and record (otherwise a dry run)")
    ap.add_argument("--no-ping", action="store_true", help="post without the @everyone")
    a = ap.parse_args()

    import nba as _nba_pkg
    from nba import board as nb, post as npost, store as nstore
    from nba import publish as npub, pricedlines as npl, versions as nv

    slate = str(a.day or nb.slate_date())
    rows = nb.scan_board(a.book, None, True, slate, 0)
    all_rows = (nb.LAST_SCAN.get(a.book) or {}).get("all_rows") or []
    if not rows:
        print(f"nothing qualified on {a.book} for {slate} (priced {len(all_rows)}) — nothing to post")
        return 1
    if all(r.get("preseason") for r in rows):
        print("preseason slate — this script posts regular-season boards only")
        return 1

    star = nb.pick_star(rows)
    top = rows[:NBA_MAX_PLAYS]
    if star is not None:
        top = [star] + [r for r in top if r is not star][:max(0, NBA_MAX_PLAYS - 1)]
    sh = _nba_pkg.SHADOW
    ping = None if a.no_ping else "@everyone"
    if star is not None:
        embeds = [npost.build_potd_embed(star, slate),
                  npost.build_board_embed(top[1:], a.book, shadow=sh, slate=slate,
                                          preseason=False, start_rank=2)]
        content = ping
    else:
        embeds = [npost.build_board_embed(top, a.book, shadow=sh, slate=slate,
                                          preseason=False, start_rank=1)]
        content = (f"{ping}\n{MSG_NO_POTD_HAS_BOARD}" if ping else MSG_NO_POTD_HAS_BOARD)
    embeds = [e for e in embeds if e is not None]

    n_over = sum(1 for r in top if (r.get("lean") or "").upper() == "OVER")
    print(f"model {nv.MODEL_VERSION} | {a.book} {slate} | priced {len(all_rows)} | "
          f"qualified {len(rows)} | posting {len(top)}: {n_over} OVER / {len(top) - n_over} UNDER"
          f" | star {star['player'] if star else 'none'}")
    _show(embeds, content)
    if not a.post:
        print("\ndry run — nothing sent or recorded. add --post to send.")
        return 0

    token = os.getenv("DISCORD_BOT_TOKEN")
    if not token:
        print("\n  REFUSING TO POST: DISCORD_BOT_TOKEN is not set — run through `railway run`.\n")
        return 2
    cid = npost.channel_for("board", a.book)
    if not cid:
        print(f"no board channel configured for {a.book}")
        return 2

    import discord
    client = discord.Client(intents=discord.Intents.default())
    rc = {"code": 0, "sent": False}

    @client.event
    async def on_ready():
        try:
            ch = client.get_channel(cid)
            if ch is None:
                log.error("NBA board channel %s not visible", cid)
                rc["code"] = 1
                return
            await ch.send(content=content, embeds=embeds,
                          allowed_mentions=(discord.AllowedMentions.none() if a.no_ping
                                            else discord.AllowedMentions(everyone=True)))
            rc["sent"] = True
            print(f"  posted {len(top)} play(s) -> {cid}{'' if a.no_ping else ' (@everyone)'}")
        except Exception:  # noqa: BLE001
            log.exception("post failed")
            rc["code"] = 1
        finally:
            await client.close()

    try:
        await client.start(token)
    except Exception:  # noqa: BLE001
        log.exception("discord login failed")
        return 1
    if not rc["sent"]:
        return rc["code"] or 1

    # What the scheduled board does after posting, in its order.
    n = nstore.log_board(top, a.book, slate,
                         star_player=(star or {}).get("player"), shadow=sh, preseason=False)
    print(f"  logged {n} of {len(top)} posted play(s) to the record")
    print(f"  priced lines recorded: {npl.record(all_rows, a.book, slate)}")
    try:
        import projshare
        print(f"  projections shared: {projshare.put_rows('nba', all_rows)}")
    except Exception:  # noqa: BLE001
        log.exception("projection share failed")
    print(f"  website board rows published: {npub.publish(rows, a.book, slate)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
