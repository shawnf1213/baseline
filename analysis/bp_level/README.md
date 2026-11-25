# Challenger / level study, 2026-11-24 (FREEZE_LOG 114)

Research scripts behind `2026.11.24-bp-level`. They run from a working folder holding the
read-only pulls (not committed): `record.json` and `priced_plays.json` (`pull.py`), `corpus.json`
(`pull_corpus.py`), the stat corpus through 11/24 (`analysis/tennis_overs_fix/pull_corpus.py` +
`merge_corpus.py`) and its replay (`replay_scratch.py` -> `records_h365_1124.pkl`).

- `study1-4.py` — the posted record and the priced plays by level, prop, lean and level gap.
- `bp_level_bias.py` — the live break rate's level-gap error (unselected replay).
- `bp_mix_level_bias.py` — the same after the production mixture.
- `bp_candidates.py`, `bp_refit.py`, `bp_rolling_cal.py` — the candidates on the 2026 replay.
- `realline_bp.py`, `realline_wta.py` — every graded priced play / posted pick, by model version.
- `tg_hold_bias.py` — Total Games' hold input by level (not the cause).
- `today_examples.py`, `probe_bp.py` — 11/24's posted plays; `verify_level_cal.py` — production = study.
