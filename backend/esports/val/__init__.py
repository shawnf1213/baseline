"""Valorant (sport key "val") — bo3.gg data, the kills model, its walk-forward
backtest and the shared model interface (docs/models/INTERFACE.md).

    client    bo3.gg Valorant (discipline 2, the /vlr/ resources)
    store     val_* tables on their own metadata
    backfill  resumable pull of finished matches
    stats     walk-forward map Elo, round-level kill rates by agent role,
              the player's level and role mix, series correlation
    model     scenario mixture over Valorant map scorelines (first to 13,
              win-by-two overtime), NB kills, maps 1-2 with a shared series
              strength and a shared player frailty; fair line = the median
    service   the interface (project / price_board / search / player_log /
              ready / display_drivers)
    lines     the books' Valorant lines and the name join
    backtest  the walk-forward backtest (analysis/val_backtest/)
"""
