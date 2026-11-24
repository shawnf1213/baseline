"""
NHL player props — the projection model and its backtest (FREEZE_LOG 107).

Operator 2026-11-24: "projection logic used in tennis nfl and nba need to be
used for every sport present catered to the given sport", shown to members
"as backtests pass". The shared contract is docs/models/INTERFACE.md.

MARKETS are the books layer's keys (src/books/schema.py MARKETS), so a
projection joins the Board's rows by (player_key, market):
    shots           Shots on Goal
    goals           Goals
    hockey_assists  Assists
    hockey_points   Points (goals + assists, built from the two)
    blocked_shots   Blocked Shots
    hits            Hits
    saves           Saves (goalies)

THE SHAPE mirrors nba/props.py — volume x rate x opponent — catered to
hockey: time on ice x per-60 rate x the opponent's allowance, with the fair
line = the median of the projected (discrete) distribution and a confidence
that is the calibrated P(lean). See model.py.

SOURCE: the NHL's own public API (api-web.nhle.com boxscores, the
api.nhle.com stats summaries for full names). No key, no challenge. See
client.py.

PIPELINE (the esports/cs2 plumbing): client -> store -> stats -> model, with
backfill.py filling the store and backtest.py scoring the model walk-forward
against the L10 baselines members saw before it.

NOTHING HERE POSTS OR IS WIRED INTO A SURFACE. Integration into the Board,
the Projections tab and the record is a separate, reviewed step.
"""

SPORT = "nhl"
