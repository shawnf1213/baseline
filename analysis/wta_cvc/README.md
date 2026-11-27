# Women's Challenger v Challenger Break Points Won, 2026-11-27 (FREEZE_LOG 119)

Research behind `BP_WTA_CVC` in `backend/src/bp_points.py`. The scripts run from a working folder
holding the read-only pulls (not committed):
- `priced_plays.json` and `record.json` (`pull.py`);
- `results_1001.json` (`pull_results.py`, plus the 11/24 `corpus_2025.json`);
- the stat corpus through 11/27 (`analysis/tennis_overs_fix/pull_corpus.py` since 11/10, merged with the 11/24 corpus by `merge2.py`);
- its replay (`replay.py` -> `records_h365_1127.pkl`).

- `rl_summary.py`, `conf_check.py` — every graded WTA BP priced play by level, surface, event and version; shown confidence v P(side) v result.
- `wta_corpus1.py`, `wta_event.py` — break rates by level/surface/month; between-event variation at WTA 125 events.
- `chain_replay.py` — the live C1-C6 chain replayed walk-forward (Sofascore-like 50-match windows, Elo win probability) -> `chain_records.pkl`.
- `chain_eval.py` — fidelity v the inputs stored on posted picks; the chain's bias by cell and returner factor.
- `chain_score.py`, `chain_calib.py` — 2026 scoring by cell and month, calibration curves.
- `chain_refine.py`, `chain_fix*.py` — the calibration candidates fitted on 2025 and scored on 2026 (none adopted).
- `realline_wta2.py`, `today_cvc.py` — real lines per model version; this week's Buenos Aires lines.
- `verify_prod_code.py` — production `Replay`/`matchup()` on the real corpus: the men's package identical, the study's numbers reproduced.
