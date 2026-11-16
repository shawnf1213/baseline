"""
Post the PrizePicks TENNIS board out of schedule, through the bot's own poster.

    cd E:/baseline && railway run python scripts/tennis_board_now.py          # dry run
    cd E:/baseline && railway run python scripts/tennis_board_now.py --post   # send

The token is injected by `railway run`; nothing is typed or stored.

IT CALLS THE BOT'S OWN POSTER, `_post_daily_picks` — what the 5 PM trigger runs:
same ranking, star, 3x, still-open filter, logging and line monitor. The dry run
shows the board that call would post (the same generate_ranked_and_slip and
still-open filter) without sending or logging anything.

Used on 2026-10-17 to replace the 5 PM board after the court fix (operator:
"conduct another board scan, unlog the picks originally posted at 5pm, and
replace them with the new scan"); the 5 PM rows were excluded first with
scripts/exclude_picks.py, so the still-open filter does not hide them.
"""

import argparse
import asyncio
import logging
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(_HERE)
for p in (os.path.join(_REPO, "backend"), os.path.join(_REPO, "discord-bot"), _REPO):
    if p not in sys.path:
        sys.path.insert(0, p)

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
log = logging.getLogger("tennis_board_now")


def _p_side(r: dict):
    po = r.get("bp_p_over") or r.get("fs_p_over") or r.get("ptgw_p_over")
    if not isinstance(po, (int, float)):
        return None
    return po if (r.get("lean") or "").upper() == "OVER" else 1 - po


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--post", action="store_true", help="send to Discord (otherwise dry run)")
    a = ap.parse_args()
    token = os.getenv("DISCORD_BOT_TOKEN")
    if a.post and not token:
        print("REFUSING TO POST: DISCORD_BOT_TOKEN is not set — run through `railway run`.")
        return 2

    import bot as B
    P = B.pick_of_day
    if not a.post:
        # A dry run records nothing anywhere (operator 7/26: research scans stay
        # no-post / no-DB) — including the backend's priced-play log (FREEZE_LOG 29).
        P.PRICED_PLAY_FLAG = False
        # The same pre-rank filter _post_daily_picks uses (FREEZE_LOG 25): open
        # plays and their matches leave BEFORE the dedupe and caps.
        keys, matches = await B._open_play_filters()
        bundle = await P.generate_ranked_and_slip(exclude=keys, exclude_matches=matches,
                                                  drop_props=B._tennis_drop_props())
        ranked, slip = bundle.get("ranked") or [], bundle.get("slip") or []
        drop = [r for r in ranked if P.is_open_play(r, keys, matches)]
        ranked = [r for r in ranked if not P.is_open_play(r, keys, matches)]
        slip = [r for r in slip if not P.is_open_play(r, keys, matches)]
        if ranked:
            ranked, has_star = P._promote_star(ranked)
        else:
            has_star = False
        print(f"DRY RUN — {len(ranked)} ranked{' (⭐ ' + ranked[0]['player'] + ')' if has_star and ranked else ' (no ⭐)'}"
              f"; still-open plays dropped: {[r.get('player') for r in drop]}")
        for i, r in enumerate(ranked, 1):
            ps = _p_side(r)
            print(f"  {i}. {r.get('player')} v {r.get('opponent')} | {r.get('prop_type')} {r.get('lean')} "
                  f"{r.get('line')} | proj {r.get('projection')} conf {r.get('confidence')}"
                  f"{f' | P(side) {ps:.2f}' if ps is not None else ''} | {r.get('tournament')}")
        if B.POTD_PAIR_ONLY:
            # The list and slips _tennis_potd_slip would post from this board:
            # the list pass (every prop), then legs from the list's own plays
            # (FREEZE_LOG 98).
            star = ranked[0] if has_star and ranked else None
            list_ranked = None
            if B._tennis_drop_props():
                lb = await P.generate_ranked_and_slip(exclude=keys, exclude_matches=matches,
                                                      drop_props=None)
                list_ranked = [r for r in (lb.get("ranked") or [])
                               if not P.is_open_play(r, keys, matches)]
            lst = B.tennis_board_list(ranked, star, list_ranked)
            slips = B.pair_slips(await B.tennis_slip_legs(lst, star))
            _leg = lambda r: f"{r.get('player')} {r.get('prop_type')} {r.get('lean')} {r.get('line')}"
            print("  list:", [_leg(r) for r in lst] or "none")
            for i, s in enumerate(slips):
                print("  ⭐ slip:" if (i == 0 and star is not None and s[0] is star) else f"  slip {i + 1}:",
                      [_leg(r) for r in s])
            if not slips:
                print("  slips: none" + (" (the ⭐ card heads the list)" if star else ""))
        else:
            print("  3x:", [f"{r.get('player')} {r.get('prop_type')} {r.get('lean')} {r.get('line')}" for r in slip] or "none")
        print("dry run — nothing sent, nothing logged. add --post to send.")
        return 0

    import discord
    client = discord.Client(intents=discord.Intents.default())
    rc = {"code": 0}

    @client.event
    async def on_ready():
        try:
            ch = client.get_channel(B.POD_CHANNEL_ID) or await client.fetch_channel(B.POD_CHANNEL_ID)
            status = await B._post_daily_picks(ch, track=True)
            print(f"posted -> channel {B.POD_CHANNEL_ID}: {status}")
        except Exception as exc:  # noqa: BLE001
            log.exception("post failed")
            print(f"FAILED: {type(exc).__name__}: {str(exc)[:200]}")
            rc["code"] = 1
        finally:
            await client.close()

    await client.start(token)
    return rc["code"]


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
