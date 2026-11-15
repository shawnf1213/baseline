# NBA candidate C vs live on the graded book lines
Lines: 13217 graded on 2026.10.31-matchup, 2026.11.03-calibrated; priced both ways 13217 (no replay: 0).

## 2026.10.31-matchup (3 slates)
- projection error (one row per player/prop/slate, n 1969): MAE live 4.8949 → candidate 4.9058 (Δ +0.0109 [+0.0005, +0.0213]); bias -0.628 → -0.696; mean projection 15.375 → 15.443
- every line: hit live 50.85% → candidate 50.18% (n 2716 / 2716); Brier 0.2506 → 0.2507; log loss 0.6944 → 0.6945
- leans flipped: 82
  - OVER: live 436-650 (40.1%) → candidate 446-678 (39.7%)
  - UNDER: live 945-685 (58.0%) → candidate 917-675 (57.6%)
  - gap ≥ 0.25 sd: live 50.99% (n 906) → candidate 52.45% (n 898)
  - gap ≥ 0.5 sd: live 56.32% (n 261) → candidate 54.47% (n 235)
  - the live board's qualified lines (same rows): live 51.60% → candidate 51.60% (n 595)
  - check: live arm's lean equals the stored lean on 2568 of 2716 lines
  - by prop (hit live → candidate): ast 55.7→56.1 (n 212); fg3m 59.9→54.1 (n 157); nba_fantasy_pts 50.4→50.4 (n 250); pa 48.1→47.1 (n 208); pr 46.9→46.9 (n 254); pra 48.4→47.9 (n 570); pts 48.3→48.9 (n 524); ra 54.4→53.3 (n 195); reb 54.6→52.9 (n 346)
  - back-to-back lines (n 377): MAE 4.780 → 4.828, bias +0.693 → +0.310

## 2026.11.03-calibrated (11 slates)
- projection error (one row per player/prop/slate, n 7333): MAE live 4.7030 → candidate 4.7034 (Δ +0.0004 [-0.0052, +0.0059]); bias -0.053 → -0.104; mean projection 14.887 → 14.938
- every line: hit live 51.29% → candidate 51.46% (n 10368 / 10368); Brier 0.2501 → 0.2502; log loss 0.6935 → 0.6935
- leans flipped: 437
  - OVER: live 2138-2268 (48.5%) → candidate 2242-2355 (48.8%)
  - UNDER: live 3180-2782 (53.3%) → candidate 3093-2678 (53.6%)
  - gap ≥ 0.25 sd: live 54.64% (n 2998) → candidate 53.74% (n 2951)
  - gap ≥ 0.5 sd: live 54.71% (n 680) → candidate 53.69% (n 637)
  - the live board's qualified lines (same rows): live 53.72% → candidate 53.72% (n 2014)
  - check: live arm's lean equals the stored lean on 9847 of 10368 lines
  - by prop (hit live → candidate): ast 53.9→53.7 (n 827); fg3m 49.1→47.6 (n 588); nba_fantasy_pts 52.2→51.7 (n 965); pa 51.3→51.9 (n 798); pr 49.6→49.9 (n 991); pra 50.8→51.3 (n 2069); pts 51.0→51.5 (n 1995); ra 50.8→51.4 (n 760); reb 52.6→52.7 (n 1375)
  - back-to-back lines (n 1207): MAE 4.957 → 4.972, bias +0.542 → +0.175
