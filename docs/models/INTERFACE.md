# Sport models — the shared interface (FREEZE_LOG 107)

Operator 2026-11-24: "projection logic used in tennis nfl and nba need to be used for every sport present catered
to the given sport or esport", and "they should be shown to members as backtests pass".

Every new sport model lives in its own package and exposes the same functions. The Board (`src/books/feed.py`), the
Projections tab and the record plug into them once.

## Packages
- Traditional sports: `backend/nhl/`, `backend/ncaab/`, `backend/ncaaf/`.
- Esports: `backend/esports/<game>/` (`cs2` exists; `dota2`, `val`, `lol`).
- Mirror what exists; don't invent a parallel design (memory: mirror-tennis-for-new-sports):
  - **The model's structure:** `nba/props.py` for basketball (minutes × per-minute rate × pace × opponent, the fair
    line = the median, calibrated confidence) and the NFL model for football. Hockey follows the same volume × rate
    shape (time on ice × per-60 rate × opponent).
  - **The data plumbing:** `esports/cs2/` (`client` / `store` / `backfill` / `stats` / `model`).

## Files
| file | what |
|---|---|
| `client.py` | The source. Polite rate, retries; never raises (returns None / []). |
| `store.py` | SQLAlchemy tables on OWN metadata (not `database.Base`), named `<pkg>_*`. Idempotent merges on natural keys. `init(url)`: a SQLite file locally, the backend's engine in production. Never raises into a caller. Copy `esports/cs2/store.py`. |
| `backfill.py` | `run(days=None, since=None, verbose=False) -> report`. Resumable and idempotent. |
| `stats.py` | Rates, shrinkage, opponent and pace factors, from the store. |
| `model.py` | `SPORT`, `MODEL_VERSION`, `MARKETS`, `project()`, `price_board()`, `search()`, `player_log()`. |
| `backtest.py` | The walk-forward backtest below. Writes `analysis/<pkg>_backtest/report.md` + `metrics.json`. |
| `backend/tests/test_<pkg>.py` | unittest, offline, fixtures in `tests/fixtures/<pkg>/`. |

Market keys are the books layer's (`src/books/schema.py` `MARKETS`), so a projection joins the Board's rows.

## `project(player, market, line, *, team=None, opponent=None, start=None, home=None, **ctx) -> dict`
- Returns `{}` when it can't price. **It never raises** (NORTH_STAR rule 2).
- Otherwise it returns:
  - `sport`, `player`, `player_id`, `team`, `opponent`, `market`, `line`;
  - `projection` — **the fair line: the median of the projected distribution, the number shown.** The lean and the
    edge come from it, so they agree by construction (operator 2026-10-12: a projection above the line with an UNDER
    beside it is a bug);
  - `projection_mean`;
  - `p_over`, `p_under`, `p_push` — the side priced on settled outcomes: P(over) / (1 − P(push)), the tennis rule;
  - `lean` (`"OVER"` / `"UNDER"`), `edge` (projection − line);
  - `confidence` — an int: the calibrated P(lean) × 100, calibrated on the backtest;
  - `model_version`;
  - `drivers` — every named input with its value: minutes/TOI, rates, opponent factor, pace, …;
  - `games` — `[{date, opponent, value}]`, newest first, up to 20.
- With `line=None`, it returns the projection without line probabilities.

## `price_board(rows) -> {(player_key, market): ours}`
- `rows` are the Board's groups: `{player, player_key, market, line, team, opponent, home, away, start}`.
- `ours` = `{projection, line, lean, confidence, edge, p_over, model_version, opponent, team, prop (label),
  tipoff (start), book: None}`.
- It reads the store only (no network per row), works within a time budget, and never raises.

## `search(query, limit=20) -> [{name, team, id}]` and `player_log(name, n=20) -> [{date, opponent, ...stats}]`
These are what the Projections tab's player picker and chart read.

## The backtest — the 11/03 rule for a new sport
"It ships only if it's better (hit rate and projection error) and calibration isn't worse", measured against what
members saw on that sport before the model: the L10 lean and the L10 average.

- **Walk-forward.** Each game is projected from data strictly before it (no look-ahead: rates, opponent factors and
  calibration maps are built only from earlier games). It runs over at least one full prior season plus the current
  season to date.
- **1. Projection error.** MAE and RMSE of `projection` against the actual, next to two naive baselines: the
  prior-10 average and the season-to-date average. **It must beat the prior-10 average.**
- **2. Hit rate.**
  - Compare the model's lean with the L10 lean (the side the player cleared in more of his last 10 at that line).
  - (a) **Proxy lines:** the prior-10 average rounded to the nearest x.5 (0.5 for goals/assists-type markets
    whose average is under 1). **It must beat the L10 lean here.**
  - (b) **Real captured lines** where we have them (`book_line_moves`, since 11/23, for the polled sports): report
    them with n; at small n they inform, not decide.
  - Pushes are excluded. Ties in the L10 lean count as no lean.
- **3. Calibration.**
  - Reliability in 5-point bins of P(lean).
  - The calibration slope, plus a Brier score compared with the L10 rate used as a probability.
  - Confidence is calibrated on the earlier part of the backtest (slope or isotonic) and re-checked on the held-out
    last month.
- **Report each market on its own.** Never pool markets or seasons in the pass/fail (memory:
  split-by-model-version), and say plainly when a market fails or there is too little data. A market that fails
  is simply not shown; the others can ship.
