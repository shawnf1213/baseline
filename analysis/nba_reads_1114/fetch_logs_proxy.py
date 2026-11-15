"""Fetch this season's NBA player game logs through the production client and
its proxy (run under `railway run` so the proxy settings are present), into a
SCRATCH cache folder — NBA_CACHE_DIR is pointed away from the repo before the
client is imported. One GET. Prints counts only."""
import os
import sys

OUT = os.getenv("NBA_LOGS_OUT", r"D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94"
                                r"\scratchpad\status1114\logs")
os.makedirs(OUT, exist_ok=True)
os.environ["NBA_CACHE_DIR"] = OUT
sys.path.insert(0, r"E:\baseline\backend")
from nba import client  # noqa: E402

season = int(sys.argv[1]) if len(sys.argv) > 1 else 2027
df = client.load("player_game_logs", season, max_age=0)
print("rows", len(df), "dates", (df["game_date"].min() if len(df) else None), "->",
      (df["game_date"].max() if len(df) else None), "| cache dir", client.CACHE_DIR)
