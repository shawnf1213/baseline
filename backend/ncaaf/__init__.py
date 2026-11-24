"""
College football (NCAAF, FBS) player props — FREEZE_LOG 107.

Operator 2026-11-24: every sport on the Board gets projection logic like the
tennis / NBA / NFL models, "catered to the given sport", shown to members once
it passes its backtest (docs/models/INTERFACE.md).

THE MODEL MIRRORS THE NFL'S (nfl/props.py, nfl/model2.py, nfl/volume.py):
volume x share x efficiency, the game script from the market's spread and
total, pace and defence clamped separately, combos as sums, the fair line =
the median, calibrated confidence — catered to college football where the
NFL's assumptions break:
  - BLOWOUTS ARE ROUTINE. Spreads of 20-50 points are common, and a starter
    on a big favourite sits the fourth quarter: the team's play mix AND the
    player's share of it read the spread (stats.script_* / stats.share_*).
  - OPPONENTS DIFFER HUGELY. A September of overmatched opponents inflates
    every efficiency: rates are measured against the defences IN THE
    PLAYER'S OWN SAMPLE, from opponent-adjusted team ratings.
  - TEMPO DIFFERS HUGELY. FBS offences run 55 to 85 plays a game: team
    volume is opponent-adjusted tempo, anchored to the market total.
  - ROSTERS TURN OVER. Last season's rates and shares are a prior, shrunk.

PIPELINE (data plumbing mirrors ncaab/ and esports/cs2/):
    client    ESPN site API (scoreboard + summary) + core-API lines for 2025
    store     ncaaf_* tables on their own metadata, idempotent upserts
    backfill  resumable pull of both seasons
    stats     the State (everything known before a date) + every rate/factor
    model     project() / price_board() / search() / player_log()
    backtest  the walk-forward 11/03-rule backtest -> analysis/ncaaf_backtest/

Nothing here posts or publishes; integration into the Board is the lead's.
"""

SPORT = "ncaaf"
