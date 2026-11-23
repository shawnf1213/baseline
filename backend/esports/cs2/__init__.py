"""
Counter-Strike 2 — player kills / headshots on maps 1-2 (and map 1), SHADOW.

The operator's model requirements (2026-11-09) are the spec:
  - a player's performance on each map
  - his performance against specific teams
  - an "opponent weight factor"
  - the player's role ("very important")

SOURCE: api.bo3.gg (no official API; open JSON, no challenge — probed 11/23).
One match detail call carries every map with its scoreline and the winning
team's id; one call per map carries all ten players' kills, deaths, assists,
headshots, first kills/deaths, KAST, ADR and rating, with the bo3 player and
team (and the team's rank) embedded. See client.py.

LINES: PrizePicks / Underdog / Sleeper via the books layer (src/books/), read
through lines.py. Nothing here fetches a book itself.

PIPELINE (mirrors nba/): client -> store -> stats -> model -> shadow log.
Nothing posts: there is no post.py until the operator names CS2 live.
"""

SPORT = "cs2"
