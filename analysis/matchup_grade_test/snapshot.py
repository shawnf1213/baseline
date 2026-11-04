"""FORWARD TEST of the Matchups grade (operator 2026-11-03: "the match hasnt
started yet there would be no leakage testing this right now").

Snapshots EVERY graded line on the next tennis card — grade, lean, projection,
line, softness — BEFORE the matches start, to analysis/matchup_grade_test/
snapshots/<card>.json. grade.py settles them after the matches and asks
whether the grade predicts the lean (hit rate and projection error by tier).
Read-only: no picks, no priced-play records, nothing posted.

    cd E:\\baseline\\discord-bot
    railway run -p a98a6b90-31b0-4044-b729-cff66387ffe9 -s 40eec350-2998-4423-b6b8-6160ecb673ed \\
        -e production python ../analysis/matchup_grade_test/snapshot.py
"""
import asyncio
import datetime
import json
import logging
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BOT = os.path.join(os.path.dirname(os.path.dirname(HERE)), "discord-bot")
sys.path.insert(0, BOT)
os.chdir(BOT)
logging.basicConfig(level=logging.WARNING, stream=sys.stdout, force=True)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import bot  # noqa: E402
import matchups  # noqa: E402

bot.client.tree._from_interaction = lambda interaction: None   # never answer members
bot.pick_of_day.PRICED_PLAY_FLAG = False


@bot.client.event
async def on_ready():
    try:
        rows = await bot.pick_of_day.matchup_rows()
        rec = await asyncio.to_thread(bot.results_tracker.get_record) or {}
        stars = sorted([p for p in (rec.get("picks") or []) if p.get("is_potd")],
                       key=lambda p: str(p.get("generated_at") or ""))
        star = (stars[-1]["player"], stars[-1]["prop_type"]) if stars else None
        res = matchups.build(rows, star=star)
        card = bot._tennis_next_card()
        now = time.time()
        out = {"card": card, "snapshot_at": now,
               "snapshot_at_iso": datetime.datetime.now(datetime.timezone.utc).isoformat(),
               "star": star, "lines": []}
        for prop, r in res.items():
            for c in r.get("rows") or []:
                st = c.get("start_timestamp")
                out["lines"].append({
                    "prop": prop, "player": c["player"], "opponent": c["opponent"],
                    "tour": c.get("tour"), "tournament": c.get("tournament"),
                    "line": c["line"], "lean": c["lean"], "projection": c.get("projection"),
                    "grade": c["grade"], "score": c["score"], "softness": c.get("softness"),
                    "star": bool(c.get("star")), "start_timestamp": st,
                    # Only lines whose match had not started are part of the test.
                    "pre_match": bool(isinstance(st, (int, float)) and st > now),
                    "metrics": [{k: m[k] for k in ("label", "value", "soft")} for m in c["metrics"]],
                })
        os.makedirs(os.path.join(HERE, "snapshots"), exist_ok=True)
        path = os.path.join(HERE, "snapshots", f"{card}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1, default=str)
        pre = [x for x in out["lines"] if x["pre_match"]]
        print(f"SNAPSHOT {card}: {len(out['lines'])} graded line(s), {len(pre)} pre-match -> {path}")
        by = {}
        for x in pre:
            by.setdefault((x["prop"], x["grade"][0]), 0)
            by[(x["prop"], x["grade"][0])] += 1
        for k in sorted(by):
            print("  ", k, by[k])
    finally:
        await bot.client.close()


if __name__ == "__main__":
    bot.client.run(bot.DISCORD_BOT_TOKEN, reconnect=False, log_handler=None)
