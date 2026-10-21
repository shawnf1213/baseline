"""
Fitted parameters for points by shot type (nba/shots.py) — GENERATED, do not hand-edit.

Produced by analysis/nba_points_by_shot.py on the 2024-25 and 2025-26 seasons
(27892 walk-forward player-games, >= 10 earlier games, >= 45 days into a season,
projected minutes >= 12). The make-rate priors come from 2025-26 player totals,
the season before the one being priced.

  league / k        beta prior for each make rate: the league rate and its weight
                    in attempts (method of moments on player-season totals)
  dispersion        gamma variances: a usage shock shared by all three attempt
                    types, and each type's own (two-point makes, threes, free-
                    throw trips)
  minutes_resid     20 equal-probability points of (actual - projected minutes)
                    by projected-minutes band, NOT centred: a 12-20 minute
                    projection plays ~0.7 more and a 34+ one ~0.7 fewer, in
                    both seasons, and the distribution keeps that

Regenerate with `python analysis/nba_points_by_shot.py --refit` and paste the
result here. The write is deliberately MANUAL, as _ratios.py's is.
"""

SHOT_PARAMS = {
    "league": {
        "p2": 0.5523,
        "p3": 0.3631,
        "pft": 0.7879
    },
    "k": {
        "p2": 72,
        "p3": 281,
        "pft": 25
    },
    "dispersion": {
        "usage": 0.0025,
        "fg2": 0.0115,
        "fg3": 0.0,
        "ft_trips": 0.0256
    },
    "minutes_resid": {
        "12-20": [
            -13.01,
            -10.06,
            -7.99,
            -6.31,
            -4.98,
            -3.75,
            -2.77,
            -1.9,
            -0.99,
            -0.09,
            0.75,
            1.67,
            2.62,
            3.73,
            4.87,
            6.09,
            7.56,
            9.36,
            11.91,
            16.71
        ],
        "20-28": [
            -12.39,
            -8.23,
            -6.48,
            -5.1,
            -3.99,
            -3.1,
            -2.25,
            -1.53,
            -0.68,
            0.11,
            0.83,
            1.56,
            2.37,
            3.2,
            4.06,
            5.0,
            6.07,
            7.43,
            9.25,
            12.81
        ],
        "28-34": [
            -12.24,
            -8.19,
            -6.27,
            -4.83,
            -3.76,
            -2.87,
            -2.08,
            -1.28,
            -0.63,
            0.07,
            0.67,
            1.28,
            1.87,
            2.47,
            3.12,
            3.84,
            4.63,
            5.51,
            6.73,
            9.48
        ],
        "34-60": [
            -12.08,
            -7.99,
            -6.05,
            -4.81,
            -3.74,
            -2.79,
            -1.91,
            -1.25,
            -0.76,
            -0.15,
            0.4,
            0.86,
            1.38,
            1.78,
            2.24,
            2.74,
            3.24,
            3.98,
            5.06,
            7.61
        ]
    }
}
