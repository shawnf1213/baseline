"""Refresh the 2026 nflverse files in the scratch cache (_env.DEFAULT_CACHE)
through nfl/client.py — the files production itself reads. Prints the weeks each
file now covers."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ["NFL_CACHE_TTL"] = "60"        # anything older than a minute is stale
import _env  # noqa: E402,F401
import logging  # noqa: E402
logging.disable(logging.NOTSET)
logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")

from nfl import client  # noqa: E402

print("cache:", client.CACHE_DIR)
for ds, ext in (("stats_player_week", "parquet"), ("stats_team_week", "parquet"),
                ("snap_counts", "csv"), ("depth_charts", "parquet"),
                ("injuries", "parquet"), ("roster_weekly", "parquet"),
                ("play_by_play", "parquet")):
    df = client.load(ds, 2026, ext=ext)
    wk = sorted(df["week"].dropna().unique().tolist()) if len(df) and "week" in df.columns else None
    print(ds, len(df), "weeks:", wk)
path = os.path.join(client.CACHE_DIR, "games.csv")
print("games.csv", client._download(client.GAMES_CSV, path))
