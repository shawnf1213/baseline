# READ 1 — minutes (FREEZE_LOG 69, due 2026-11-03)
Minutes error = actual minutes − projected minutes, on de-duplicated graded lines
(one row per player-slate: minutes do not depend on the prop).

## 2026.10.16-early-season
- all player-slates: n    64  MAE 4.165  bias -1.442

## 2026.10.21-points-by-shot
- all player-slates: n   125  MAE 4.738  bias -1.992

## 2026.10.22-fair-edge
- all player-slates: n   540  MAE 4.556  bias +0.407

## 2026.10.27-opponent-absences
- all player-slates: n   178  MAE 4.550  bias +0.797
- term `blowout` (moved 54 player-slates): with 5.292 (bias +1.682) vs without 5.403 (bias +1.100); with − without -0.111 [-0.399, +0.190]

## 2026.10.28-absence-fit
- all player-slates: n   372  MAE 4.232  bias +0.297
- with a listed-out teammate (fitted term): n   188  MAE 4.281  bias +0.920
- term `absence` (moved 310 player-slates): with 4.269 (bias +0.562) vs without 4.390 (bias +0.773); with − without -0.122 [-0.214, -0.030]
- term `blowout` (moved 73 player-slates): with 4.836 (bias -0.366) vs without 4.761 (bias -0.605); with − without +0.074 [-0.076, +0.230]
- term `rest` (moved 55 player-slates): with 5.171 (bias +2.525) vs without 5.017 (bias +1.780); with − without +0.154 [-0.054, +0.352]
- vs the previous tag's re-priced minutes (rows where they differ, n 26): this 5.132 vs previous 5.470

## 2026.10.31-matchup
- all player-slates: n   329  MAE 4.450  bias +0.691
- with a listed-out teammate (fitted term): n   198  MAE 4.781  bias +1.290
- term `absence` (moved 295 player-slates): with 4.451 (bias +0.745) vs without 4.575 (bias +0.991); with − without -0.124 [-0.239, -0.004]
- term `blowout` (moved 104 player-slates): with 5.060 (bias +0.002) vs without 5.152 (bias -0.322); with − without -0.092 [-0.243, +0.062]
- term `rest` (moved 71 player-slates): with 5.226 (bias +2.892) vs without 5.008 (bias +2.198); with − without +0.219 [+0.049, +0.387]

## 2026.11.03-calibrated
- all player-slates: n  1158  MAE 4.420  bias +0.401
- with a listed-out teammate (fitted term): n   670  MAE 4.632  bias +0.604
- term `absence` (moved 1041 player-slates): with 4.385 (bias +0.470) vs without 4.518 (bias +0.575); with − without -0.133 [-0.190, -0.078]
- term `role_trend` (moved 41 player-slates): with 5.222 (bias +1.979) vs without 5.465 (bias +3.815); with − without -0.242 [-1.227, +0.902]
- term `blowout` (moved 389 player-slates): with 4.840 (bias +0.092) vs without 4.838 (bias -0.162); with − without +0.001 [-0.082, +0.084]
- term `rest` (moved 191 player-slates): with 5.028 (bias +1.449) vs without 4.976 (bias +0.782); with − without +0.052 [-0.045, +0.148]

# READ 2 — the league-wide teammate term (FREEZE_LOG 77, due 2026-11-04)
Projection without the term = projection_mean / (minutes factor m × the stat's rate factor).
Points use the shot model, whose two-point/free-throw factor is built so the points
total scales by the fitted points factor; dividing the mean by m × pts is that inverse.
Star out = a listed-out teammate whose name carries ':out' and whose removal moved the
player's points factor by 5%+ (the term's own size; no outcome used).

## 2026.10.28-absence-fit
- pts  all: with 5.484 (bias -0.685) vs without 5.587 (bias -0.695), n 310
  - moved 2%+: n 204: with 5.737 (bias -0.633) vs without 5.877 (bias -0.611); with − without -0.140 [-0.267, -0.007]
  - star out (n 63): with 5.237 (bias -0.553) vs without 5.385 (bias +0.161)
- reb  all: with 2.089 (bias +0.013) vs without 2.084 (bias -0.009), n 231
  - moved 2%+: n 100: with 2.020 (bias +0.175) vs without 2.006 (bias +0.142); with − without +0.015 [-0.030, +0.059]
  - star out (n 39): with 2.249 (bias +0.755) vs without 2.215 (bias +0.816)
- ast  all: with 1.795 (bias -0.042) vs without 1.797 (bias +0.010), n 172
  - moved 2%+: n 98: with 2.042 (bias +0.330) vs without 2.038 (bias +0.424); with − without +0.004 [-0.044, +0.052]
  - star out (n 30): with 1.892 (bias -0.796) vs without 1.833 (bias -0.561)
- ALL  all: with 3.494 (bias -0.304) vs without 3.538 (bias -0.302), n 713
  - moved 2%+: n 402: with 3.912 (bias -0.197) vs without 3.978 (bias -0.171); with − without -0.066 [-0.133, +0.002]
  - star out (n 132): with 3.594 (bias -0.222) vs without 3.641 (bias +0.190)

## 2026.10.31-matchup
- pts  all: with 5.472 (bias -0.748) vs without 5.494 (bias -0.673), n 313
  - moved 2%+: n 221: with 5.466 (bias -0.441) vs without 5.484 (bias -0.324); with − without -0.019 [-0.166, +0.129]
  - star out (n 83): with 5.465 (bias -0.217) vs without 5.333 (bias +0.613)
- reb  all: with 1.976 (bias +0.005) vs without 1.987 (bias +0.006), n 243
  - moved 2%+: n 127: with 1.866 (bias +0.159) vs without 1.883 (bias +0.154); with − without -0.017 [-0.071, +0.035]
  - star out (n 56): with 1.846 (bias +0.556) vs without 1.911 (bias +0.705)
- ast  all: with 1.700 (bias +0.180) vs without 1.657 (bias +0.251), n 148
  - moved 2%+: n 103: with 1.761 (bias +0.328) vs without 1.701 (bias +0.434); with − without +0.060 [-0.002, +0.122]
  - star out (n 36): with 1.628 (bias -0.242) vs without 1.537 (bias +0.011)
- ALL  all: with 3.472 (bias -0.293) vs without 3.477 (bias -0.244), n 704
  - moved 2%+: n 451: with 3.606 (bias -0.096) vs without 3.606 (bias -0.017); with − without -0.000 [-0.074, +0.076]
  - star out (n 175): with 3.518 (bias +0.025) vs without 3.457 (bias +0.519)

## 2026.11.03-calibrated
- pts  all: with 4.962 (bias -0.101) vs without 5.056 (bias -0.104), n 1128
  - moved 2%+: n 830: with 4.782 (bias -0.071) vs without 4.899 (bias -0.065); with − without -0.117 [-0.184, -0.044]
  - star out (n 293): with 4.587 (bias -0.010) vs without 4.701 (bias +0.794)
- reb  all: with 2.062 (bias -0.074) vs without 2.083 (bias -0.088), n 892
  - moved 2%+: n 426: with 2.119 (bias -0.010) vs without 2.158 (bias -0.023); with − without -0.040 [-0.068, -0.011]
  - star out (n 185): with 1.989 (bias +0.200) vs without 2.034 (bias +0.401)
- ast  all: with 1.766 (bias -0.014) vs without 1.788 (bias -0.015), n 573
  - moved 2%+: n 361: with 1.767 (bias +0.034) vs without 1.800 (bias +0.039); with − without -0.033 [-0.062, -0.003]
  - star out (n 110): with 1.787 (bias +0.463) vs without 1.830 (bias +0.689)
- ALL  all: with 3.258 (bias -0.073) vs without 3.311 (bias -0.079), n 2593
  - moved 2%+: n 1617: with 3.407 (bias -0.031) vs without 3.485 (bias -0.031); with − without -0.078 [-0.114, -0.040]
  - star out (n 588): with 3.246 (bias +0.145) vs without 3.325 (bias +0.651)

# READ 3 — position defence and head-to-head (FREEZE_LOG 78, due 2026-11-14)
Projection without the position term = projection_mean / factor (single stats).

## 2026.10.31-matchup
- all single-stat lines: with 4.151 (bias -0.427) vs without 4.148 (bias -0.428), n 987
- factor moved 1%+: n 65: with 3.794 (bias +0.114) vs without 3.766 (bias +0.079); with − without +0.028 [-0.023, +0.084]
  - ast: moved 1%+ n 33: with 1.463 vs without 1.445
  - nba_fantasy_pts: moved 1%+ n 4: with 11.550 vs without 11.622
  - pts: moved 1%+ n 28: with 5.434 vs without 5.379
- H2H (shrunk) vs residual log((actual+1)/(proj+1)): n 760, slope +0.257 (SE 0.287, t +0.90), r +0.033. A slope of 1 = the shrunk reading is right as it stands; 0 = no signal.

## 2026.11.03-calibrated
- all single-stat lines: with 4.046 (bias -0.023) vs without 4.048 (bias -0.025), n 3642
- factor moved 1%+: n 260: with 2.725 (bias -0.114) vs without 2.740 (bias -0.162); with − without -0.015 [-0.035, +0.002]
  - ast: moved 1%+ n 148: with 1.752 vs without 1.754
  - nba_fantasy_pts: moved 1%+ n 8: with 4.034 vs without 4.136
  - pts: moved 1%+ n 104: with 4.008 vs without 4.036
- H2H (shrunk) vs residual log((actual+1)/(proj+1)): n 2653, slope -0.101 (SE 0.156, t -0.65), r -0.013. A slope of 1 = the shrunk reading is right as it stands; 0 = no signal.
  - meetings >= 5: n 150, slope +1.762 (SE 0.532, t +3.31)

