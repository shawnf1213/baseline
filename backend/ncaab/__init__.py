"""
Men's college basketball (NCAAB, Division I) player props — FREEZE_LOG 107.

Operator 2026-11-24: every sport on the Board gets projection logic like the
tennis / NBA / NFL models, "catered to the given sport", shown to members once
it passes its backtest (docs/models/INTERFACE.md).

THE MODEL MIRRORS nba/props.py (minutes x per-minute rate x pace x opponent,
combos as sums, the fair line = the median, calibrated confidence), catered to
college basketball where the NBA's assumptions break:
  - BLOWOUTS ARE ROUTINE. Spreads of 20-40 points are common (buy games), and
    a starter on a 30-point favourite sits most of the second half. Minutes
    read the game's market spread through a fitted curve (stats.blowout_*).
  - OPPONENTS DIFFER HUGELY. A November schedule of low-majors inflates every
    rate; conference play deflates it. Every opponent and pace term is
    measured against the opponents and paces IN THE PLAYER'S OWN SAMPLE, from
    opponent-adjusted team ratings — not against a league average a college
    schedule never resembles.
  - ROSTERS TURN OVER. Early in a season the previous season's per-minute
    rates are blended in by minutes played (a transfer keeps his ESPN id),
    and everything thin is shrunk toward position x role means.
  - THE MARKET IS THE ANCHOR WHERE IT EXISTS (NORTH_STAR rule 6): the game's
    DraftKings total and spread (ESPN pickcenter) anchor pace and scoring, by
    weights fitted walk-forward.

PIPELINE (data plumbing mirrors esports/cs2/):
    client    ESPN site API (scoreboard + summary), paced, never raises
    store     ncaab_* tables on their own metadata, idempotent upserts
    backfill  resumable pull of both seasons
    stats     the State (everything known before a date) + every rate/factor
    model     project() / price_board() / search() / player_log()
    backtest  the walk-forward 11/03-rule backtest -> analysis/ncaab_backtest/

Nothing here posts or publishes; integration into the Board is the lead's.
"""

SPORT = "ncaab"
