"""
Post the NBA projections-channel "How To Use" card (operator, 2026-10-21:
"nba is ready to go live to subs in discord ... there also needs to be a how to
use post sent out as well").

The NFL intro's manual path (scripts/nfl_board_now.py --only-intro), for the
NBA. Run it through `railway run` on the BOT service so the token is INJECTED
FROM THE ENVIRONMENT — credentials never come from arguments:

    cd E:/baseline && railway run -p <bot project> -s <bot service> -e production \
        python scripts/nba_intro_now.py --post

Without --post it prints the card and sends nothing. It pings @everyone, as the
tennis and NFL intros did, unless --no-ping.
"""

import argparse
import asyncio
import logging
import os
import sys

# The sport packages live under backend/.
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))

logging.basicConfig(level=logging.WARNING,
                    format="%(levelname)s %(name)s %(message)s")
log = logging.getLogger("nba_intro_now")


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--post", action="store_true",
                    help="send to Discord (otherwise print it and send nothing)")
    ap.add_argument("--no-ping", action="store_true",
                    help="post without the @everyone")
    a = ap.parse_args()

    from nba import post as _p
    e = _p.build_intro_embed()
    cid = _p.channel_for("projections")
    print(f"channel {cid}\n{e.title}\n{e.description}")
    if not a.post:
        print("\ndry run — nothing sent. add --post to send.")
        return 0

    token = os.getenv("DISCORD_BOT_TOKEN")
    if not token:
        print("\n  REFUSING TO POST: DISCORD_BOT_TOKEN is not set.\n"
              "  Run this through `railway run` so the real environment is\n"
              "  injected, rather than putting a token on the command line.\n")
        return 2

    import discord
    client = discord.Client(intents=discord.Intents.default())
    done = asyncio.Event()
    rc = {"code": 0}

    @client.event
    async def on_ready():
        try:
            ch = client.get_channel(cid) if cid else None
            if ch is None:
                log.error("NBA projections channel %s not visible", cid)
                rc["code"] = 1
                return
            ping = (discord.AllowedMentions.none() if a.no_ping
                    else discord.AllowedMentions(everyone=True))
            await ch.send(content=None if a.no_ping else "@everyone", embed=e,
                          allowed_mentions=ping)
            print(f"  posted intro -> {cid}{'' if a.no_ping else ' (@everyone)'}")
        except Exception:  # noqa: BLE001
            log.exception("post failed")
            rc["code"] = 1
        finally:
            done.set()
            await client.close()

    try:
        await client.start(token)
    except Exception:  # noqa: BLE001
        log.exception("discord login failed")
        return 1
    await done.wait()
    return rc["code"]


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
