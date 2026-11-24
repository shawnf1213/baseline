"""
Dota 2 — player kills / assists / deaths on maps 1-2, and map 3 kills.

SOURCE: OpenDota (api.opendota.com, public, no key; client.py). One explorer
SQL call returns thousands of pro player-game rows; the free tier allows 60
calls a minute and 3,000 a day per IP, shared with the Board's hit windows
(src/books/dota_logs.py), so the package keeps its own daily budget.

LINES: PrizePicks / Underdog / Sleeper through the books layer (src/books/),
read by lines.py. Market keys are the books layer's: kills_m12, kills_m3,
assists_m12, deaths_m12 (fantasy is a per-book formula and is not modelled).

PIPELINE (mirrors esports/cs2/): client -> store -> stats -> model ->
service (the shared interface, docs/models/INTERFACE.md) -> backtest.
Nothing here posts.
"""

SPORT = "dota2"
