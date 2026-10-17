"""
Post the tennis Late Value list (the evening rescan) out of schedule.

    cd E:/baseline && railway run python scripts/late_value_now.py          # dry run
    cd E:/baseline && railway run python scripts/late_value_now.py --post   # send
    ... --max 4 --title "🎾 Late Value (updated)"

The bot's token is injected by `railway run`; nothing is typed or stored.

WHAT IT POSTS: the same list the 8 PM rescan builds — the bot's own
_rank_board, the plays not already on today's board or still pending from an
earlier one, held to EVENING_RESCAN_MIN_CONF and ordered by room — EXCEPT that
plays already posted in tonight's Late Value stay eligible, so a corrected
list can be re-sent whole (operator, 2026-10-16: "resend out the late value
rescan with the new value rescan a maximum of 4 props").

WHAT IT LOGS: only the plays not already in the record. The bot's own
_log_picks_pending skips a (player, prop, group) logged in the last 18 hours,
so a play re-shown here is never counted twice.
"""

import argparse
import asyncio
import datetime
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
log = logging.getLogger("late_value_now")

GROUP = "evening-rescan"


async def _late_value_keys_today(B) -> set:
    """(norm player, prop) already posted in tonight's Late Value (last 18h)."""
    keys = set()
    rec = await asyncio.to_thread(B.results_tracker.get_record)
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=18)
    for q in (rec or {}).get("picks", []):
        if (q.get("pick_group") or "") != GROUP:
            continue
        try:
            dt = datetime.datetime.fromisoformat((q.get("generated_at") or "").replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
        except Exception:  # noqa: BLE001
            continue
        if dt >= cutoff:
            keys.add((B.pick_of_day._norm(q.get("player", "")), q.get("prop_type")))
    return keys


async def build(B, max_plays: int, min_conf: int):
    P = B.pick_of_day
    exclude = await B._todays_posted_keys()
    exclude |= await B._pending_pick_keys()
    tonight = await _late_value_keys_today(B)
    exclude -= tonight
    ordered, _thin = await P._rank_board()
    if not ordered:
        return [], tonight
    cands = [p for p in ordered if (P._norm(p.get("player", "")), p.get("prop_type")) not in exclude]
    cands = [p for p in cands if (p.get("confidence") or 0) >= min_conf]
    cands.sort(key=lambda p: -(P._rel_edge(p) or 0))
    return cands[:max_plays], tonight


async def main() -> int:
    import bot as B
    ap = argparse.ArgumentParser()
    ap.add_argument("--post", action="store_true", help="send to Discord (otherwise dry run)")
    ap.add_argument("--max", type=int, default=B.EVENING_RESCAN_MAX)
    ap.add_argument("--min-conf", type=int, default=B.EVENING_RESCAN_MIN_CONF)
    ap.add_argument("--title", default="🎾 Late Value")
    a = ap.parse_args()

    token = os.getenv("DISCORD_BOT_TOKEN")
    if a.post and not token:
        print("REFUSING TO POST: DISCORD_BOT_TOKEN is not set — run through `railway run`.")
        return 2

    adds, tonight = await build(B, a.max, a.min_conf)
    print(f"late value: {len(adds)} play(s) (max {a.max}, conf >= {a.min_conf}); "
          f"already in tonight's Late Value: {sorted(k[0] for k in tonight)}")
    for i, r in enumerate(adds, 1):
        k = (B.pick_of_day._norm(r.get("player", "")), r.get("prop_type"))
        print(f"  {i}. {r.get('player')} v {r.get('opponent')} | {r.get('prop_type')} "
              f"{r.get('lean')} {r.get('line')} | proj {r.get('projection')} conf {r.get('confidence')}"
              f"{'  (already posted at 8 PM — shown, not re-logged)' if k in tonight else '  (new)'}")
    if not a.post:
        print("dry run — nothing sent. add --post to send.")
        return 0
    if not adds:
        print("nothing to post.")
        return 0

    import discord
    client = discord.Client(intents=discord.Intents.default())
    rc = {"code": 0}

    @client.event
    async def on_ready():
        try:
            ch = client.get_channel(B.POD_CHANNEL_ID) or await client.fetch_channel(B.POD_CHANNEL_ID)
            await B._annotate_form_alerts(adds)
            embeds = B.ranked_embeds(adds, start_rank=1, total=len(adds),
                                     title_override=a.title, suppress_correlation_note=True)
            await ch.send(content="@everyone", embeds=embeds[:10],
                          allowed_mentions=B.EVERYONE_MENTION)
            await B._log_picks_pending(adds, group=GROUP)
            print(f"posted -> channel {B.POD_CHANNEL_ID}: {len(adds)} play(s)")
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
