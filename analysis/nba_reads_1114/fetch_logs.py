"""Fetch this season's NBA regular-season player game logs (2026-27) from
stats.nba.com, read-only, into a SCRATCH cache folder (never the repo's
nba/_cache), in the exact shape nba/client.load writes. Prints counts only."""
import os
import sys

import pandas as pd
import requests

OUT = os.getenv("NBA_LOGS_OUT", r"D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94"
                                r"\scratchpad\status1114\logs")
os.makedirs(OUT, exist_ok=True)
H = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/125.0.0.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nba.com/", "Origin": "https://www.nba.com",
    "x-nba-stats-origin": "stats", "x-nba-stats-token": "true", "Connection": "keep-alive",
}
season = int(sys.argv[1]) if len(sys.argv) > 1 else 2027
r = requests.get("https://stats.nba.com/stats/playergamelogs", headers=H, timeout=90,
                 params={"LeagueID": "00", "Season": f"{season - 1}-{str(season)[-2:]}",
                         "SeasonType": "Regular Season"})
print("status", r.status_code, len(r.content))
r.raise_for_status()
rs = (r.json().get("resultSets") or [{}])[0]
df = pd.DataFrame(rs.get("rowSet") or [], columns=[str(h).lower() for h in rs.get("headers") or []])
df["game_date"] = pd.to_datetime(df["game_date"], errors="coerce")
df["season_type"] = "REG"
path = os.path.join(OUT, f"player_game_logs_{season}.parquet")
df.to_parquet(path, index=False)
print("rows", len(df), "dates", df["game_date"].min(), "->", df["game_date"].max(), "->", path)
