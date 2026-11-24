"""
League of Legends — player kills / assists / deaths on maps 1-2, map 3 kills
and map 1 kills.

SOURCE: Leaguepedia's Cargo API (lol.fandom.com/api.php, CC BY-SA 3.0;
client.py). bo3.gg was the first choice (CS2's source) and was probed on
2026-11-24: it lists LoL series (discipline 3) but parses none of them —
`parsed_status=done` counts 0 of 14,922 finished LoL matches (CS2: 44,030),
and the Worlds 2026 final comes back with `games: []` — so it has no
per-player LoL stats. Leaguepedia's ScoreboardPlayers carries every player of
every game: kills, deaths, assists, role, champion, gold, CS; its
ScoreboardGames the length and the winner; its MatchSchedule the format.

LINES: PrizePicks / Underdog / Sleeper through the books layer (src/books/),
read by lines.py. Market keys are the books layer's: kills_m12, assists_m12,
deaths_m12, kills_m3, kills_m1.

PIPELINE (mirrors esports/dota2/): client -> store -> stats -> model ->
service (the shared interface, docs/models/INTERFACE.md) -> backtest. The
registry (src/sportmodels.py) names `esports.lol.model`, which re-exports the
interface from service.py. Nothing here posts.

THE OFF-SEASON. Pro LoL stops after Worlds (early November) and resumes in
January; books post no LoL lines in between. service.ready() is true only
while the newest stored game is at most 10 days old, so the sport hides
itself in the off-season and shows itself once games resume.
"""

SPORT = "lol"
