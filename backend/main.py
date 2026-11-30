"""
Baseline Tennis Analytics - FastAPI backend.

Wraps all existing Python calculation logic in REST endpoints.
No logic is rewritten here - only imported and exposed via HTTP.

Endpoints:
  POST /api/search          - player search
  POST /api/player/stats    - surface stats + archetype
  POST /api/prop/calculate  - full prop projection
  POST /api/h2h             - head-to-head record + stats
"""

import asyncio
import datetime
import json
import os
import sys
import time
import types
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Mock streamlit BEFORE any src imports.
# sofascore_client uses st.session_state as an in-memory cache dict.
# We provide a plain dict subclass that supports both [] and .get() access.
# ---------------------------------------------------------------------------
class _SessionState(dict):
    def __getattr__(self, key):
        return self.get(key)
    def __setattr__(self, key, value):
        self[key] = value

_st_mock = types.ModuleType("streamlit")
_st_mock.session_state = _SessionState()
_st_mock.spinner = lambda *a, **kw: __import__("contextlib").nullcontext()
sys.modules["streamlit"] = _st_mock
sys.modules["streamlit.runtime"] = types.ModuleType("streamlit.runtime")

# ---------------------------------------------------------------------------
# Normal imports (after mock)
# ---------------------------------------------------------------------------
import hmac
from fastapi import FastAPI, HTTPException, Request, Body
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional
from dotenv import load_dotenv

load_dotenv()

from src.api.sofascore_client import (
    init_session,
    search_players,
    get_current_rankings,
    get_player_stats_by_surface,
    get_player_surface_hold,
    peek_surface_hold,
    get_player_next_match,
    get_match_moneyline_prob,
    get_match_total_games_line,
    get_h2h_summary,
    get_h2h_stat_avg,
    SofascoreBlockedError,
)

# FS market anchor (1A): weight on the de-vigged market win prob when blending
# with the model prob. blended = w·market + (1−w)·model.
WINPROB_MARKET_WEIGHT = 0.7

# Model win-probability de-compression lives in props.py so the ace chain,
# which blends internally, shares one definition with the mixture props.
from src.calculations.props import decompress_win_prob as _decompress_wp
# FREEZE_LOG 18: the match's one shared win probability is estimated once per
# request with the same estimator every projector calls.
from src.calculations.props import _estimate_win_prob
from src.calculations.props import _expected_sets_from_gap
# Total Games market anchor: weight on the sportsbook's "Total games won" O/U line
# when blending with the model's total-games projection.
# blended = w·book_line + (1−w)·model_proj. |model − book| > this many games flags
# a divergence (the model disagrees materially with the sharp market).
TG_MARKET_WEIGHT = float(os.getenv("TG_MARKET_WEIGHT", "0.7") or "0.7")
TG_DIVERGENCE_GAMES = 3.0
# Unanchored Total Games (no Sofascore market total — common on lower-tier events
# like WTA 125s / Challengers) runs model-only, with no market line to correct the
# projection. That's where the TG over-projection bit (2026-07-29, user). Cut
# confidence so marginal unanchored TG props drop off the 65 board bar.
TG_UNANCHORED_CONF_PENALTY = float(os.getenv("TG_UNANCHORED_CONF_PENALTY", "12") or "12")
# Strength-of-field: a player ranked worse than this (or unranked / outside the
# top-500 rankings cache) counts as "challenger level". A matchup where BOTH
# players clear this bar is a challenger-vs-challenger play, which the board
# deprioritizes below tour-level matches (2026-07-29, user). 150 chosen against
# the live board: catches Targu Mures ITF (Samson 153 / Sobol 196, Ristic 224 /
# Kotliar 450) while sparing fringe-tour (Bronzetti 118) and tour (McNally 73).
# Env-tunable.
CHALLENGER_RANK_CUTOFF = int(os.getenv("CHALLENGER_RANK_CUTOFF", "150") or "150")
# Aces: projected-edge band where the model has historically been WORST. Graded
# record — edge 1-2 aces 69%, 2-3 40%, 3-5 64%, but 5+ went 3-9 (25%), and losers
# carried a bigger mean edge (4.14) than winners (3.08). A runaway ace projection
# is a warning, not an edge, so past this threshold confidence is pinned BELOW the
# 65 board floor. Provisional (n=12) — env-tunable while the sample grows.
ACE_BIG_EDGE_ACES = float(os.getenv("ACE_BIG_EDGE_ACES", "5") or "5")
# The WTA's own threshold (FREEZE_LOG 29): a WTA match averages ~2.3 aces against
# the ATP's ~4.65, so a flat 5-ace edge could never fire on a WTA play. Scaled to
# the tour's ace level, the same guard is 2.5.
ACE_BIG_EDGE_ACES_WTA = float(os.getenv("ACE_BIG_EDGE_ACES_WTA", "2.5") or "2.5")
ACE_BIG_EDGE_CONF_CAP = int(os.getenv("ACE_BIG_EDGE_CONF_CAP", "64") or "64")
from src.api.tennis_abstract import get_player_ta_stats, build_props_ta_view
from src.api.sackmann import (
    load_player_sackmann_data,
    aggregate_sackmann_stats,
    build_sackmann_chart_log,
    normalize_name_for_sackmann,
)
from src.unified_data import (
    normalize_sofascore_match,
    normalize_sackmann_match,
    merge_and_deduplicate,
    aggregate_unified_stats,
    build_unified_chart_log,
)
from src.calculations.archetypes import classify_archetype
from src.calculations.blended_stats import get_blended_stats
from src.calculations.confidence import calculate_confidence, finalize_confidence
from src.calculations.props import (
    project_aces,
    project_double_faults,
    project_total_games,
    project_break_points,
    project_break_points_saved,
    bp_scenario_mixture,
    bp_fair_line,
    game_spread_mixture,
    project_player_games_won,
    project_fantasy_score,
    opponent_adjusted_hold,
    FS_DIVERGENCE_CONF_CAP,
    surface_affinity,
    generate_scouting_report,
    detect_environment,
    _server_quality_tier_sgw,
    classify_serve_return_archetype,
    ENVIRONMENT_LABELS,
    GRAND_SLAMS,
)
from src.constants import (
    COURT_CPR, CPR_NEUTRAL, GENERIC_SURFACE_CPR,
    get_speed_tier, ST_PACE_PREVIOUS_YEAR, ST_YOY_THRESHOLD,
    resolve_court_name, opponent_quality_weight, tier_proxy_weight, _norm_court,
    is_indoor_court, altitude_ace_factor,
)
from src.api.string_tension import lookup_pace_index

# ── Per-prop bias correction (see the block in the calculate path) ───────────
# ON by default; set PROP_BIAS_CORRECTION=0 to disable without a deploy. The
# window is re-read every _BIAS_TTL seconds rather than per request — it moves
# once a day at most and reading the whole pick log on every projection would be
# absurd.
_BIAS_CORRECTION_ON = (os.getenv("PROP_BIAS_CORRECTION", "1") or "1") not in ("0", "false", "False")
_BIAS_TTL = int(os.getenv("PROP_BIAS_TTL", "1800") or 1800)
_BIAS_DAYS = int(os.getenv("PROP_BIAS_DAYS", "90") or 90)
_bias_cache: dict = {"at": 0.0, "val": {}}


def _prop_bias_cached() -> dict:
    """The rolling per-prop bias, memoised. Never raises."""
    import time as _t
    # An EMPTY answer is memoised too (FREEZE_LOG 29). It used to be re-read on
    # every call while empty, which was cheap against the pick log but is a scan
    # of every priced play now — and "no prop has enough graded plays yet" is
    # the normal state for the first day of every model version.
    if (_t.time() - _bias_cache["at"]) < _BIAS_TTL:
        return _bias_cache["val"]
    try:
        from src import database
        _bias_cache["val"] = database.prop_bias(days=_BIAS_DAYS) or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("prop bias unavailable: %s", exc)
        _bias_cache["val"] = {}
    _bias_cache["at"] = _t.time()
    return _bias_cache["val"]


def _level_pair(req):
    """(player, opponent) 365-day levels (src/elo/levels.level_of: tour 2,
    Challenger / WTA 125 1, ITF 0) for the level-aware scenario games
    (FREEZE_LOG 65), or None when either is unknown — the pooled cells then
    stand, exactly as before. Never raises."""
    try:
        from src.elo import levels as _lvl
        a, b = _lvl.level_of(req.player_id), _lvl.level_of(req.opponent_id)
        return (float(a), float(b)) if isinstance(a, (int, float)) and isinstance(b, (int, float)) else None
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(title="Baseline Tennis API", version="1.0.0")

_ALLOWED_ORIGINS = [
    "https://baselineev.com",                 # primary domain
    "https://www.baselineev.com",
    "https://baselineev.vercel.app",          # kept working
    "https://baseline-app-three.vercel.app",  # original alias, kept working
    "http://localhost:5173",
    "http://localhost:5174",
]

# THE MEMBER GATE (src/gate.py) — registered BEFORE CORS so CORS wraps it and
# a 401/403 it returns still carries the CORS headers the website needs to
# read it. Off unless PREMIUM_ENFORCE=1 or the admin override says so.
@app.middleware("http")
async def _member_gate(request: Request, call_next):
    try:
        from src import gate as _gate
    except Exception:  # noqa: BLE001 — a broken gate must never take the API down
        return await call_next(request)
    return await _gate.middleware(request, call_next)


app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def startup():
    logger.info("Initialising Sofascore client / proxy session...")
    init_session()
    # Results tracker DB (Feature 1). Isolated: failure only disables the tracker.
    try:
        from src import database
        database.init_db()
    except Exception:  # noqa: BLE001
        logger.exception("Results DB init failed — tracker disabled")

    # Pre-warm today's slate cache in the background so /slate (Feature 4) hits a
    # warm cache instead of a slow cold full-day fetch right after each redeploy.
    def _warm_slate():
        import time as _t
        _t.sleep(8)
        try:
            from src import features
            n = features.get_slate("").get("count", 0)
            logger.info("slate pre-warm complete (%s matches)", n)
        except Exception as exc:  # noqa: BLE001
            logger.warning("slate pre-warm failed: %s", exc)
    try:
        import threading
        threading.Thread(target=_warm_slate, daemon=True).start()
    except Exception:  # noqa: BLE001
        pass

    # Own Elo daily refresh (FREEZE_LOG 17, Signal 2): ~05:30 ET, two days of
    # results re-read and replayed incrementally. Isolated; shadow only.
    try:
        from src.elo import jobs as _elo_jobs
        _elo_jobs.start_daily(enabled=(os.getenv("ELO_DAILY_REFRESH", "1").strip() not in ("0", "false", "off")))
    except Exception:  # noqa: BLE001
        logger.exception("Elo daily refresh thread failed to start (ignored)")
    # Signal 6 (pressure, shadow): paced point-by-point prefetch for the board's
    # players at 06:45 and 12:15 ET, plus the weekly population baseline.
    try:
        from src.signals import pressure as _pr_jobs
        _pr_jobs.start_daily(enabled=(os.getenv("PRESSURE_PREFETCH", "1").strip() not in ("0", "false", "off")))
    except Exception:  # noqa: BLE001
        logger.exception("pressure prefetch thread failed to start (ignored)")
    # Ace ratings (FREEZE_LOG 29): server aces per service game and returner
    # aces allowed, replayed from the cached corpus — built at startup when the
    # stored table is missing or stale, then daily at 06:15 ET. Never fetches.
    try:
        from src import ace_ratings as _acer
        _acer.start_daily()
    except Exception:  # noqa: BLE001
        logger.exception("ace ratings thread failed to start (ignored)")
    # Point-level aces and double faults (FREEZE_LOG 49): the same corpus
    # replay, per service point — built at startup when missing or stale, then
    # daily at 06:20 ET. Until it is built, aces fall back to the ratings above.
    try:
        from src import ace_points as _acp_jobs
        _acp_jobs.start_daily()
    except Exception:  # noqa: BLE001
        logger.exception("ace points thread failed to start (ignored)")
    # Level-calibrated Elo, the match win probability's model share (FREEZE_LOG
    # 50): a full seeded replay refitted on the last 365 days — built at
    # startup when missing or stale, then daily at 06:40 ET. Until it is
    # built, the model share stays props._estimate_win_prob.
    try:
        from src.elo import levels as _elo_levels_jobs
        _elo_levels_jobs.start_daily()
    except Exception:  # noqa: BLE001
        logger.exception("elo levels thread failed to start (ignored)")
    # Opponent-adjusted break rates, ATP Break Points Won's matchup level
    # (FREEZE_LOG 51): built at startup when missing or stale, then daily at
    # 06:30 ET. Until built, the C1-C6 chain's level stands.
    try:
        from src import bp_points as _bpp_jobs
        _bpp_jobs.start_daily()
    except Exception:  # noqa: BLE001
        logger.exception("bp points thread failed to start (ignored)")
    # Calibration maps for the mixture props, SHADOW (FREEZE_LOG 33): refit at
    # 07:05 and 13:35 ET, after each priced-play grading.
    try:
        from src import calibration as _calib_jobs
        _calib_jobs.start_daily()
    except Exception:  # noqa: BLE001
        logger.exception("calibration thread failed to start (ignored)")
    # Double Faults serve-level ratings, SHADOW (FREEZE_LOG 32): 06:25 ET daily.
    try:
        from src import df_ratings as _dfr_jobs
        _dfr_jobs.start_daily()
    except Exception:  # noqa: BLE001
        logger.exception("df ratings thread failed to start (ignored)")
    # Every priced play graded (FREEZE_LOG 29): 06:45 and 13:15 ET, after the
    # corpus refresh and well before the board pre-warms.
    try:
        from src import priced_plays as _ppj
        _ppj.start_daily()
    except Exception:  # noqa: BLE001
        logger.exception("priced plays grader failed to start (ignored)")
    # FanDuel plays graded (FREEZE_LOG 81): 06:50 and 13:20 ET.
    try:
        from src import book_plays as _bkj
        _bkj.start_daily()
    except Exception:  # noqa: BLE001
        logger.exception("book plays grader failed to start (ignored)")

    # The live tennis board is priced here, on a schedule, one row at a time
    # (src/board_pricer) — never by the phones. Isolated: failure only leaves
    # board rows pending.
    try:
        from src import board_pricer
        board_pricer.start()
    except Exception:  # noqa: BLE001
        logger.exception("board pricer failed to start — board rows stay pending")

    # The books poller (FREEZE_LOG 104): every book's lines refreshed per sport
    # and line moves recorded. BOOKS_POLL=1 only — off by default (dark); the
    # /api/books routes still fetch on demand behind a 4-minute cache.
    try:
        from src.books import jobs as _books_jobs
        _books_jobs.start_poller()
    except Exception:  # noqa: BLE001
        logger.exception("books poller failed to start (ignored)")
    # Esports in SHADOW (FREEZE_LOG 104, NORTH_STAR rule 4): CS2 matches from
    # bo3.gg into the cs2_* tables, today's CS2 lines projected and logged to
    # cs2_shadow, graded from results. Never posts. ESPORTS_JOBS=0 turns it off.
    try:
        from esports import jobs as _esports_jobs
        _esports_jobs.start()
    except Exception:  # noqa: BLE001
        logger.exception("esports shadow job failed to start (ignored)")
    # The new sports' model data (FREEZE_LOG 109): each package's store filled
    # from its public source and refreshed every few hours. MODEL_JOBS=0 off.
    try:
        from src import model_jobs as _model_jobs
        _model_jobs.start()
    except Exception:  # noqa: BLE001
        logger.exception("model data jobs failed to start (ignored)")
    # Total Games against the sharp books (FREEZE_LOG 118): a forward test,
    # logged only — every pending TG priced play's sharp read under tgsharp:.
    # TG_SHARP_LOG=0 turns it off.
    try:
        from src import tg_market as _tg_market
        _tg_market.start()
    except Exception:  # noqa: BLE001
        logger.exception("tg market logger failed to start (ignored)")

    logger.info("Backend ready.")


# ════════════════════════════════════════════════════════════════════════════
# Feature 1 — Pick of the Day results tracker (durable Postgres-backed record)
# ════════════════════════════════════════════════════════════════════════════
class ResultLogRequest(BaseModel):
    player: str
    opponent: str = ""
    prop_type: str
    line: float | None = None
    model_projection: float | None = None
    lean: str = ""                      # OVER / UNDER
    confidence: float | None = None
    result: str = "PENDING"             # W / L / PENDING / NEEDS REVIEW
    original_line: float | None = None
    tournament: str = ""
    surface: str = ""
    pick_group: str = "potd"             # "potd" or "3x"
    # THE ⭐, AND IT HAS TO BE DECLARED HERE OR IT IS SILENTLY THROWN AWAY.
    # The bot has always sent it (bot._pick_to_record) and the column has always
    # existed (database.Pick.is_potd), but this model did not list it — and
    # results_log does `rec = req.dict()`, so pydantic dropped the field on the
    # way through without a word. Every board wrote is_potd=0, the Pick of the
    # Day record could never grow, and the only stars in the table were the 13
    # that potd_backfill recovered by hand from Discord history. Silent, because
    # an undeclared extra on a pydantic model is not an error.
    #
    # pick_group cannot answer this: every play on the board carries "potd", so
    # it says "this came off the board", not "this was THE pick".
    is_potd: int = 0                     # 1 = this play carried the ⭐
    confidence_breakdown: str = ""       # JSON snapshot of the confidence components
    odds_type: str = "standard"          # "standard" or "demon"
    board_policy_version: str = "v2"     # board qualification policy in force
    # JSON snapshot of WHAT THE MODEL ACTUALLY USED at pick time. Not diagnostics
    # — this is what makes a pick measurable after the fact. See the column.
    model_inputs: str = ""
    # ── THE CONFIDENCE/EDGE SPLIT, IN SHADOW (2026-09-24) ────────────────────
    # DECLARE THEM OR PYDANTIC EATS THEM. results_log does `rec = req.dict()`,
    # and an undeclared extra on a pydantic model is silently dropped, not an
    # error — exactly how is_potd above wrote 0 on every board for months.
    #   edge_sigma            |projection − line| / σ, the value signal
    #   confidence_data_only  evidence with no line-derived ceiling
    edge_sigma: float | None = None
    confidence_data_only: float | None = None
    # ── TOUR LEVEL (2026-09-24) ──────────────────────────────────────────────
    # Stored because the tournament string CANNOT answer "was this a challenger
    # match". Sofascore gives a bare city — 'Tolentino, Italy' is an ITF event
    # and 'Cincinnati, USA' is a Masters, and nothing in either string says so.
    # A string match for 'challenger'/'itf' finds NOTHING and produces the false
    # conclusion that the board has no lower-tier matches on it.
    # Ranks are the only honest basis, and we already compute them per pick.
    player_rank: int | None = None
    opponent_rank: int | None = None
    # ── SHADOW PICKS (2026-09-26) ────────────────────────────────────────────
    # 1 = graded like any other pick but never counted in the published record.
    # Declared here for the reason stated above: without it pydantic drops the
    # field and a shadow pick lands in the record as a normal one, which is the
    # precise failure this whole comment block exists to prevent.
    excluded_from_record: int = 0
    both_challenger_level: int = 0
    # ── SHADOW SIGNALS (FREEZE_LOG entry 17) ─────────────────────────────────
    # JSON block from the calculate response: per signal, inputs, proposed
    # adjustment, signal-only projection. Declared, or pydantic drops it.
    signals: str = ""
    # When the block was over the 12 KB summary mark, the response carried a
    # summary and this reference to the full block stored server-side.
    signals_ref: str = ""


class ResultUpdateRequest(BaseModel):
    id: int
    result: str                          # W / L / PENDING / NEEDS REVIEW
    value: float | None = None           # actual stat recorded (for the recap)


@app.post("/api/results/log")
async def results_log(req: ResultLogRequest):
    """Insert one pick record into the durable results log."""
    from src import database
    rec = req.dict()
    if rec.get("original_line") is None:
        rec["original_line"] = rec.get("line")
    # The full shadow-signal block, when the response only carried a summary.
    _ref = (rec.pop("signals_ref", "") or "").strip()
    if _ref:
        _full = database.cache_get("sigfull:" + _ref)
        if isinstance(_full, dict):
            rec["signals"] = json.dumps(_full, default=str, separators=(",", ":"))
    stored = database.log_pick(rec)
    if not stored:
        return {"ok": False, "error": "results DB unavailable"}
    return {"ok": True, "pick": stored}


# ── NFL results ──────────────────────────────────────────────────────────────
# Separate endpoints against a separate table, same database. Not a `sport=`
# parameter on the tennis routes: one shared path is how a filter gets
# forgotten and an NFL row ends up in the public tennis record.
@app.post("/api/nfl/results/log")
async def nfl_results_log(payload: dict = Body(...)):
    """Insert NFL picks as PENDING. Body: {"picks": [ ... ]}."""
    from src import database
    rows = payload.get("picks") or []
    n = database.nfl_log_picks(rows)
    return {"ok": database.is_ready(), "written": n, "submitted": len(rows)}


# ── NFL BOARD (the full scanned market, not the posted picks) ────────────────
# WRITE IS TOKEN-GATED. Without it anyone could POST an arbitrary board and the
# website would render invented projections under our name — the same class of
# hole as an unauthenticated results endpoint, but public-facing. Unset token
# disables writes entirely rather than defaulting to open.
NFL_BOARD_TOKEN = os.getenv("NFL_BOARD_TOKEN", "")


@app.post("/api/nfl/board")
async def nfl_board_push(req: Request, payload: dict = Body(...)):
    """Replace the stored board for one (book, slate). Bot only."""
    from src import database
    if not NFL_BOARD_TOKEN:
        raise HTTPException(status_code=503,
                            detail="NFL board ingest disabled (no token configured)")
    # HEADER, never a query parameter: a token in a URL lands in access logs,
    # browser history and referrer headers.
    supplied = req.headers.get("x-nfl-board-token", "")
    if not hmac.compare_digest(supplied, NFL_BOARD_TOKEN):
        raise HTTPException(status_code=401, detail="bad token")
    rows = payload.get("rows") or []
    book = (payload.get("book") or "prizepicks").strip()
    slate = (payload.get("slate_date") or "").strip()
    if not slate:
        raise HTTPException(status_code=400, detail="slate_date required")
    n = database.nfl_board_replace(rows, book, slate)
    return {"ok": database.is_ready(), "written": n, "submitted": len(rows)}


@app.post("/api/nfl/players")
async def nfl_players_push(req: Request, payload: dict = Body(...)):
    """Replace published player profiles for one slate. Bot only, token-gated."""
    from src import database
    if not NFL_BOARD_TOKEN:
        raise HTTPException(status_code=503, detail="NFL ingest disabled")
    if not hmac.compare_digest(req.headers.get("x-nfl-board-token", ""),
                               NFL_BOARD_TOKEN):
        raise HTTPException(status_code=401, detail="bad token")
    slate = (payload.get("slate_date") or "").strip()
    if not slate:
        raise HTTPException(status_code=400, detail="slate_date required")
    rows = payload.get("players") or []
    n = database.nfl_players_replace(rows, slate)
    return {"ok": database.is_ready(), "written": n, "submitted": len(rows)}


@app.get("/api/results/bias")
async def results_bias(days: int = 90):
    """Per-prop projection bias — mean(actual − projection) over a window.

    Public and read-only: it is a property of our own published record, which is
    already public, and both the app and the bot may want to show it.
    """
    from src import database
    if days == _BIAS_DAYS:
        return {"days": days, "bias": _prop_bias_cached(), "source": "priced plays (FREEZE_LOG 29)"}
    loop = asyncio.get_event_loop()
    return {"days": days, "bias": await loop.run_in_executor(None, database.prop_bias, days)}


@app.get("/api/courts")
async def courts_get():
    """The tournament picker, split by tour and surface, with pace indexes.

    THE reason this is an endpoint rather than a constant in each client: the
    bot and the web app each maintained their own list and drifted apart — 43
    tournaments against 118 — so a court the site could price was simply not
    offered in Discord and that projection fell back to generic surface pace.
    Both now read this, so there is one list to update and it sits next to the
    COURT_CPR values it has to agree with.

    Clients cache the response; it changes only when a tournament is added.
    """
    try:
        from src.constants import tournaments_payload
        return {"tours": tournaments_payload()}
    except Exception as exc:  # noqa: BLE001 — Rule 2: never raise at the edge.
        # The clients all ship a fallback copy, so an empty answer degrades to
        # "use your snapshot" rather than an empty picker.
        logger.warning("courts payload unavailable: %s", exc)
        return {"tours": {}, "error": "unavailable"}


# ── APP: WHICH SPORTS ARE SHOWN ──────────────────────────────────────────────
# Controlled from the backend so a sport can be hidden or shown without an
# app release (operator ruling, 2026-10-05). APP_SPORTS is a comma list of the
# visible keys; the order is fixed here so the switch reads the same on every
# device. Public, a few bytes, read on launch.
APP_SPORTS_ALL = [("tennis", "Tennis"), ("nfl", "NFL"), ("nba", "NBA"), ("mlb", "MLB")]
APP_SPORTS_DEFAULT = "tennis,nfl,nba"


@app.get("/api/sports")
async def sports_config():
    raw = os.getenv("APP_SPORTS", APP_SPORTS_DEFAULT) or APP_SPORTS_DEFAULT
    on = {s.strip().lower() for s in raw.split(",") if s.strip()}
    return {"sports": [{"key": k, "label": label, "visible": k in on}
                       for k, label in APP_SPORTS_ALL]}


@app.get("/api/board/live")
async def board_live(book: str = "prizepicks"):
    """The live tennis prop market for one book, unpriced — see src/live_board.
    The website parses the same feeds in the browser; the app reads this so a
    phone never downloads Underdog's whole multi-sport payload."""
    from src import live_board, board_pricer
    b = (book or "prizepicks").strip().lower()
    if b not in ("prizepicks", "underdog"):
        raise HTTPException(status_code=400, detail="book must be prizepicks or underdog")
    loop = asyncio.get_event_loop()
    try:
        out = await asyncio.wait_for(
            loop.run_in_executor(None, live_board.live_board, b), timeout=80.0)
        # A copy, so the cached board is never mutated by the merge.
        out = dict(out)
        out["rows"] = board_pricer.merge([dict(r) for r in (out.get("rows") or [])])
        out["priced"] = sum(1 for r in out["rows"] if r.get("pricing") == "priced")
        out["pricer"] = board_pricer.status()
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2: never raise at the edge
        logger.warning("live board unavailable (%s): %s", b, exc)
        return {"book": b, "rows": [], "count": 0, "available": False}


@app.get("/api/fanduel/props")
async def fanduel_props_get(sport: str = "nba", date: str = None, alt: int = 0):
    """FanDuel's line and over/under prices on the player props we price, for
    members to see beside our own line ("FD 13.5 · O -130 / U -102"). See
    src/fanduel_props for the row. Display data only — nothing here feeds a
    projection or a pick.

    sport  nba | nfl | tennis
    date   an ET date, YYYY-MM-DD; omitted = the sport's window (NBA and
           tennis the next 30 h, NFL the next 7 days)
    alt    1 = every alternative / ladder rung too; default 0 is the compact
           view (the main line, and every rung only where a ladder is all
           FanDuel offers)

    Read-only: FanDuel's public API, cached in-process (~7 min per read);
    writes nothing. A member route (gate PREMIUM, the /api default). Never
    raises at the edge: an unreachable book answers rows [] with available
    false and the reason."""
    from src import fanduel_props as _fdp
    s = (sport or "").strip().lower()
    if s not in _fdp.SPORTS:
        raise HTTPException(status_code=400, detail="sport must be nba, nfl or tennis")
    d = (date or "").strip() or None
    if d:
        try:
            datetime.datetime.strptime(d, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
    loop = asyncio.get_event_loop()
    try:
        rows = await asyncio.wait_for(
            loop.run_in_executor(None, _fdp.props, s, d, bool(alt)), timeout=90.0)
    except Exception as exc:  # noqa: BLE001 — Rule 2: never raise at the edge
        logger.warning("fanduel props unavailable (%s %s): %s", s, d, exc)
        rows = []
    st = _fdp.status(s)
    # available: FanDuel's listing was read (fresh or, while refused, the last
    # good one). refused: this sweep hit a 403/429 and served cached reads.
    return {"sport": s, "date": d, "alt": bool(alt), "rows": rows, "n": len(rows),
            "fetched_at": _fdp.oldest_fetch(rows),
            "available": bool(st.get("available")), "refused": bool(st.get("refused")),
            "reason": st.get("reason"),
            "events": st.get("events"), "missing_reads": st.get("missing")}


# ── the books layer (FREEZE_LOG 104, docs/revamp/PLAN.md) ────────────────────
# Every reachable book's player-prop lines and prices, merged per prop: the
# consensus line, the sharp no-vig fair price, best prices, EV, line moves.
# Display data only — nothing here feeds a projection, a pick or a record.
# Member routes (gate PREMIUM, the /api default); no screen links to them yet.
def _books_sport(sport: str) -> str:
    from src.books.schema import SPORTS as _BS
    s = (sport or "").strip().lower()
    if s not in _BS:
        raise HTTPException(status_code=400, detail="unknown sport")
    return s


def _books_row(g: dict, alts: int = 12) -> dict:
    """A grouped prop as the API shows it. The feed sends no alternates
    (alts=0, with each book's count in n_alts) and no per-game list in the hit
    windows — a phone reads 400 cards at a time; the prop page asks
    /api/books/prop for the full row."""
    out = dict(g)
    if not alts and isinstance(out.get("hits"), dict):
        h = out["hits"]
        out["hits"] = {k: v for k, v in h.items() if k != "games"}
        # the board's L10 bars: the last ten values only, newest first
        out["hits"]["v10"] = [x.get("value") for x in (h.get("games") or [])[:10]]
    out["books"] = {b: {**{k: v for k, v in e.items() if k != "alts"},
                        "n_alts": len(e.get("alts") or []),
                        **({"alts": (e.get("alts") or [])[:alts]} if alts else {})}
                    for b, e in (g.get("books") or {}).items()}
    return out


async def _books_board(sport: str) -> dict:
    from src.books import jobs as _bj
    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(loop.run_in_executor(None, _bj.board, sport), timeout=110.0)
    except Exception as exc:  # noqa: BLE001 — never raise at the edge
        logger.warning("books board unavailable (%s): %s", sport, exc)
        return {"sport": sport, "groups": [], "status": {}, "at": 0, "n_offers": 0}


@app.get("/api/books/props")
async def books_props_get(sport: str = "nba", market: str = None, book: str = None,
                          player: str = None, limit: int = 600):
    """The merged props board for a sport: one row per (player, market) with
    every book's main line and prices, alternates, the consensus line, the fair
    price, best prices and EV. Filters: market, book (rows that book prices),
    player (substring of the name key)."""
    from src.books.schema import player_key as _pk
    s = _books_sport(sport)
    b = await _books_board(s)
    rows = b.get("groups") or []
    if market:
        rows = [g for g in rows if g["market"] == market]
    if book:
        rows = [g for g in rows if book in (g.get("books") or {})]
    if player:
        k = _pk(player)
        rows = [g for g in rows if k and k in g["player_key"]]
    lim = max(1, min(int(limit or 600), 3000))
    return {"sport": s, "at": b.get("at"), "n": len(rows), "rows": [_books_row(g) for g in rows[:lim]],
            "status": b.get("status") or {}, "n_offers": b.get("n_offers", 0)}


@app.get("/api/books/prop")
async def books_prop_get(sport: str, player: str, market: str, hours: float = 72.0):
    """One prop across books, with each book's line movement (main line and
    prices, every change kept 14 days)."""
    from src.books import feed as _bfeed, store as _bstore
    from src.books.schema import group_key as _gk, player_key as _pk
    s = _books_sport(sport)
    k = _gk(s, _pk(player))
    b = await _books_board(s)
    g = next((x for x in b.get("groups") or [] if x["player_key"] == k and x["market"] == market), None)
    loop = asyncio.get_event_loop()
    hist = await loop.run_in_executor(None, _bstore.history, s, k, market, max(1.0, min(float(hours), 336.0)))
    if g:
        g0 = g
        # the prop page's full row: our projection and the hit windows with the
        # last 20 games (the feed sends neither the games nor the alternates)
        try:
            g = (await asyncio.wait_for(loop.run_in_executor(None, _bfeed.cards, s, [g], 20.0), timeout=30.0))[0]
        except Exception as exc:  # noqa: BLE001
            logger.warning("books prop: card failed (%s %s): %s", s, player, exc)
        # FREEZE_LOG 120: every PrizePicks goblin/demon line of this prop, each
        # with our model's price at its own line (display only, never recorded)
        try:
            from src.books import specials as _bsp
            sp = await asyncio.wait_for(loop.run_in_executor(None, _bsp.priced_lines, s, g0, 12.0), timeout=20.0)
            g = dict(g, specials=sp)
        except Exception as exc:  # noqa: BLE001
            logger.warning("books prop: goblin/demon prices failed (%s %s): %s", s, player, exc)
    return {"sport": s, "player_key": k, "market": market, "row": _books_row(g, 40) if g else None,
            "history": hist, "at": b.get("at")}


@app.get("/api/books/feed")
async def books_feed_get(sport: str = "nba", kind: str = "ev", min_ev: float = 0.02, min_gap: float = 1.0,
                         limit: int = 100):
    """The Pro feeds from the merged board: kind=ev (+EV prices against the
    sharp fair line), arb (two-way arbitrage at one line across two books),
    middle (an OVER and a higher UNDER on different books)."""
    from src.books import aggregate as _bagg
    s = _books_sport(sport)
    b = await _books_board(s)
    groups = b.get("groups") or []
    k = (kind or "ev").strip().lower()
    if k == "ev":
        rows = _bagg.best_ev(groups, min_ev=float(min_ev))
    elif k == "arb":
        rows = _bagg.arbitrage(groups)
    elif k == "middle":
        rows = _bagg.middles(groups, min_gap=float(min_gap))
    else:
        raise HTTPException(status_code=400, detail="kind must be ev, arb or middle")
    lim = max(1, min(int(limit or 100), 500))
    slim = []
    for r in rows[:lim]:
        r = dict(r)
        g = r.pop("group")
        r["prop"] = {k2: g.get(k2) for k2 in ("sport", "player", "player_key", "market", "market_label",
                                              "team", "opponent", "start", "line", "fair", "n_books")}
        slim.append(r)
    return {"sport": s, "kind": k, "at": b.get("at"), "n": len(rows), "rows": slim}


# FREEZE_LOG 107: the feed is the same for every reader, so one computation
# serves everyone for FEED_CACHE_S (90 s); concurrent readers of a cold key wait
# for the one in flight instead of each computing ours + hit windows (with the
# revamp open to every member, a slate's first minute would otherwise compute
# the same 400 cards once per reader). FEED_CACHE_S=0 turns it off.
_FEED_CACHE: dict = {}
_FEED_LOCKS: dict = {}
# Stale-while-revalidate (11/24): an NFL feed's first computation after a
# restart took 58 s. Past FEED_CACHE_S, a copy younger than FEED_STALE_S is
# answered at once and refreshed behind it, so only the first read after a
# restart ever waits.
_FEED_STALE_S = float(os.getenv("FEED_STALE_S", "1800") or 1800)
_FEED_REFRESHING: set = set()


async def _feed_refresh(key, s, market, lim):
    try:
        async with _FEED_LOCKS.setdefault(key, asyncio.Lock()):
            out = await _feed_props_compute(s, market, lim)
            if out.get("rows"):
                _FEED_CACHE[key] = (time.time(), out)
    except Exception as exc:  # noqa: BLE001 — the stale copy keeps answering
        logger.warning("feed refresh failed (%s): %s", s, exc)
    finally:
        _FEED_REFRESHING.discard(key)


@app.get("/api/feed/props")
async def feed_props_get(sport: str = "nba", market: str = None, limit: int = 400):
    """The revamp's props feed: the merged board's rows, each with OUR
    projection where the model priced it (lean, confidence, edge) and the hit
    windows at the consensus line (L5 / L10 / L20 / H2H / SZN, last 20 games).
    One request for the whole feed. Read-only display data."""
    s = _books_sport(sport)
    lim = max(1, min(int(limit or 400), 1500))
    ttl = float(os.getenv("FEED_CACHE_S", "90") or 0)
    if ttl <= 0:
        return await _feed_props_compute(s, market, lim)
    key = (s, market or "", lim)
    hit = _FEED_CACHE.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    if hit and time.time() - hit[0] < _FEED_STALE_S:
        if key not in _FEED_REFRESHING:
            _FEED_REFRESHING.add(key)
            asyncio.get_event_loop().create_task(_feed_refresh(key, s, market, lim))
        return hit[1]
    lock = _FEED_LOCKS.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _FEED_CACHE.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        out = await _feed_props_compute(s, market, lim)
        if out.get("rows"):
            _FEED_CACHE[key] = (time.time(), out)
        return out


async def _feed_props_compute(s: str, market, lim: int) -> dict:
    from src.books import feed as _bfeed
    b = await _books_board(s)
    rows = b.get("groups") or []
    if market:
        rows = [g for g in rows if g["market"] == market]
    loop = asyncio.get_event_loop()
    # ranked BEFORE the cut (11/23: the first 400 by start time dropped most of
    # the slate): our priced props first, then the best value, then most books
    try:
        mine = await asyncio.wait_for(loop.run_in_executor(None, _bfeed.ours, s, rows), timeout=40.0)
    except Exception:  # noqa: BLE001
        mine = {}
    total = len(rows)
    rows = _bfeed.rank(rows, mine)[:lim]
    try:
        cards = await asyncio.wait_for(loop.run_in_executor(None, lambda: _bfeed.cards(s, rows, 40.0, mine)),
                                       timeout=60.0)
    except Exception as exc:  # noqa: BLE001 — never raise at the edge
        logger.warning("feed props failed (%s): %s", s, exc)
        cards = [dict(g, ours=None, hits=None) for g in rows]
    # FREEZE_LOG 120: the goblin/demon cards first. The same cards, re-sorted by
    # every client; but the app labels each market's filter with the LAST row of
    # that market, so a plain card must come last wherever one exists.
    cards = [c for c in cards if c.get("over_only")] + [c for c in cards if not c.get("over_only")]
    return {"sport": s, "at": b.get("at"), "n": len(cards), "total": total,
            "rows": [_books_row(c, 0) for c in cards], "status": b.get("status") or {}}


# ── the new sports' projection models (FREEZE_LOG 107; src/sportmodels.py) ──
# Operator 11/24: every sport on the Board gets projection logic "catered to the
# given sport or esport", shown to members as each model passes its backtest.
# These routes answer only for LIVE sports and markets; anything else is an
# empty answer, never an error (rule 2).
@app.get("/api/models")
async def models_catalog():
    """The sports and markets the Projections tab offers beyond tennis / NBA /
    NFL. The app and the website read this, so a sport that ships appears
    without an app release."""
    from src import sportmodels as _sm
    return {"sports": _sm.catalog()}


@app.get("/api/models/status")
async def models_status(req: Request):
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    from src import sportmodels as _sm
    return _sm.status()


@app.get("/api/models/{sport}/search")
async def models_search(sport: str, query: str = "", limit: int = 20):
    if not query or len(query.strip()) < 2:
        return []
    from src import sportmodels as _sm
    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(loop.run_in_executor(
            None, _sm.search, (sport or "").lower(), query.strip(), max(1, min(int(limit or 20), 50))), timeout=20.0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("models search failed (%s): %s", sport, exc)
        return []


@app.get("/api/models/{sport}/player")
async def models_player(sport: str, player: str = "", n: int = 20):
    if not player:
        return {"player": "", "games": []}
    from src import sportmodels as _sm
    loop = asyncio.get_event_loop()
    try:
        games = await asyncio.wait_for(loop.run_in_executor(
            None, _sm.player_log, (sport or "").lower(), player, max(1, min(int(n or 20), 50))), timeout=20.0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("models player failed (%s): %s", sport, exc)
        games = []
    return {"player": player, "games": games}


@app.post("/api/models/{sport}/project")
async def models_project(request: Request, sport: str, payload: dict = Body(...)):
    """Price one prop for a named player with the sport's model. {} when it
    cannot be priced (not live, unknown player, too little history)."""
    from src import sportmodels as _sm
    s = (sport or "").lower()
    player = (payload.get("player") or "").strip()
    market = (payload.get("market") or "").strip()
    line = payload.get("line")
    if not player or not market:
        raise HTTPException(status_code=400, detail="player and market are required")
    _slow_mode_check(request)
    ln = float(line) if isinstance(line, (int, float)) else None
    ctx = {k: payload.get(k) for k in ("team", "opponent", "start", "home") if payload.get(k) not in (None, "")}
    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(loop.run_in_executor(None, lambda: _sm.project(s, player, market, ln, **ctx)),
                                      timeout=60.0)
    except asyncio.TimeoutError:
        logger.error("models project TIMED OUT | %s %s %s", s, player, market)
        return {"error": "timeout"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("models project failed (%s): %s", s, exc)
        return {}


@app.get("/api/books/games")
async def books_games_get(sport: str = "nba"):
    """Moneyline, spread and total for each game across the books, with the
    consensus number, the best price per side and the sharp no-vig price."""
    from src.books import jobs as _bj
    s = _books_sport(sport)
    loop = asyncio.get_event_loop()
    try:
        b = await asyncio.wait_for(loop.run_in_executor(None, _bj.games_board, s), timeout=110.0)
    except Exception as exc:  # noqa: BLE001 — never raise at the edge
        logger.warning("books games unavailable (%s): %s", s, exc)
        b = {"games": [], "status": {}, "at": 0}
    return {"sport": s, "at": b.get("at"), "n": len(b.get("games") or []), "games": b.get("games") or [],
            "status": b.get("status") or {}}


@app.get("/api/feed/popular")
async def feed_popular_get(sport: str = "nba", limit: int = 60):
    """What the pick'em crowd is playing: PrizePicks' trending counts and
    Sleeper's pick splits on the merged board's props, most-played first,
    each with every book's price and the crowd's side."""
    from src.books import feed as _bfeed, popular as _bpop
    s = _books_sport(sport)
    b = await _books_board(s)
    loop = asyncio.get_event_loop()
    try:
        rows = await asyncio.wait_for(loop.run_in_executor(
            None, lambda: _bpop.popular(s, b.get("groups") or [], max(1, min(int(limit or 60), 200)))), timeout=60.0)
        rows = await asyncio.wait_for(loop.run_in_executor(None, _bfeed.cards, s, rows, 20.0), timeout=40.0)
    except Exception as exc:  # noqa: BLE001 — never raise at the edge
        logger.warning("feed popular failed (%s): %s", s, exc)
        rows = []
    return {"sport": s, "at": b.get("at"), "n": len(rows), "rows": [_books_row(r, 0) for r in rows]}


@app.get("/api/esports/status")
async def esports_status_get():
    """The CS2 shadow job: what is in the store, the last backfill, shadow
    pass and grading. Read-only; nothing here is posted anywhere."""
    from esports import jobs as _ej
    return _ej.status()


@app.get("/api/books/status")
async def books_status_get():
    """Each book's last fetch per sport: ok, rows, time taken, the error or the
    challenge that stopped it; and whether the poller is on."""
    from src.books import ADAPTERS, jobs as _bj
    return {"adapters": list(ADAPTERS), **_bj.status()}


@app.get("/api/nfl/players")
async def nfl_players_get(slate_date: str = None, player: str = None):
    """Published NFL player profiles. Public, read-only."""
    from src import database
    return {"players": database.nfl_players(slate_date=slate_date, player=player),
            "ready": database.is_ready()}


@app.get("/api/nfl/board")
async def nfl_board_get(book: str = None, slate_date: str = None):
    """The current scanned NFL board. Public, read-only.

    WITH NO SLATE ASKED FOR, FINISHED SLATES ARE NOT RETURNED. The stored table
    keeps every slate ever scanned (nfl_board_replace only replaces the one it
    is handed), so an unfiltered read served Friday's and Sunday's completed
    games ahead of tonight's — the website calls this with no arguments, so that
    is exactly what the NFL tab showed.

    The cutoff is nfl.board.slate_date(), the SAME function the scanner uses to
    decide which slate it is writing, so the read and the write cannot drift
    apart. If the NFL package is not on this deploy the filter is skipped rather
    than guessed at — a wrong date here would hide a live board.
    """
    from src import database
    not_before = None
    _nfl = _nfl_mod()
    if _nfl is not None:
        try:
            from nfl import board as _b
            not_before = str(_b.slate_date())
        except Exception as exc:  # noqa: BLE001 — Rule 2
            logger.warning("nfl board slate cutoff unavailable: %s", exc)
    return {"rows": database.nfl_board(book=book, slate_date=slate_date,
                                       not_before=not_before),
            "ready": database.is_ready()}


# ── NFL PRICING, IN THE BACKEND ──────────────────────────────────────────────
# The website could show what the bot had already scanned and nothing else,
# because the model lived only where the bot ran. That was never a structural
# decision — `nfl/` is a sibling of `backend/` and `discord-bot/` and imports
# neither; it is a shared library that only ever had one consumer.
#
# What kept it out was the DEPLOY. The backend is its own Railway project,
# uploaded from `backend/`, so a package sitting at the repo root was simply not
# in its build context — the bot could import it and the API could not.
#
# So the packages moved INTO backend/ (nfl/, mlb/, core/), each its own
# subsection, and the bot — which deploys the whole repo — now resolves them
# from there. One copy, two consumers, no duplication and nothing to drift.
# This still degrades to a clear 503 rather than a 500 if the import fails.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)


def _nfl_mod():
    """The nfl package, or None when this deploy does not carry it."""
    try:
        import nfl.props as _p          # noqa: F401
        return __import__("nfl", fromlist=["props", "client", "board", "queries"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("nfl package unavailable to the backend: %s", exc)
        return None


@app.get("/api/nfl/props")
async def nfl_prop_types():
    """Which NFL props can be priced, and whether pricing is available at all.

    The frontend asks this before offering the mode, so an NFL projections tab
    can say "unavailable on this deploy" instead of presenting a form whose
    submit button always fails.
    """
    _nfl = _nfl_mod()
    if _nfl is None:
        return {"ready": False, "props": []}
    from nfl.props import SUPPORTED
    labels = {"receptions": "Receptions", "receiving_yards": "Receiving Yards",
              "rush_yards": "Rush Yards", "pass_yards": "Pass Yards"}
    return {"ready": True,
            "props": [{"key": k, "label": labels.get(k, k)} for k in SUPPORTED]}


@app.get("/api/nfl/search")
async def nfl_search(query: str = "", limit: int = 15):
    """NFL player search — the same index the bot's slash-command autocomplete
    uses, so a name that works in Discord works on the website."""
    if _nfl_mod() is None:
        return {"players": []}
    try:
        from nfl import queries as _q
        return {"players": (_q.search_players(query, limit=limit) or [])}
    except Exception as exc:  # noqa: BLE001
        logger.warning("nfl_search failed: %s", exc)
        return {"players": []}


@app.get("/api/nfl/h2h")
async def nfl_h2h(team: str = "", opponent: str = "", limit: int = 0):
    """Past meetings between two clubs — the NFL answer to the tennis H2H
    panel, and the same function /nflh2h reads in Discord. Read-only.
    Every meeting since 1999 by default (limit=0); relocated clubs are
    counted as one franchise (STL→LA, SD→LAC, OAK→LV).

    The games file is a 2 MB download the first time a container is asked,
    so this runs off the event loop with a generous budget; an empty answer
    is returned rather than an error when it cannot be read.
    """
    if not team or not opponent:
        raise HTTPException(status_code=400, detail="team and opponent required")
    if _nfl_mod() is None:
        return {"ready": False, "meetings": []}
    from nfl import queries as _q
    loop = asyncio.get_event_loop()
    try:
        d = await asyncio.wait_for(
            loop.run_in_executor(None, _q.head_to_head, team, opponent, int(limit)),
            timeout=120.0)
        return {"ready": True, **(d or {"meetings": []})}
    except Exception as exc:  # noqa: BLE001
        logger.warning("nfl h2h failed: %s", exc)
        return {"ready": False, "meetings": []}


# ── SPREAD AND MONEYLINE ON THE WEBSITE (operator, 2026-10-24) ───────────────
# The NFL modes are /nflspread and /nflgame: the MARKET's own spread and total
# turned into a cover chance, a win chance and a projected score
# (nfl.queries.spread_cover / game_outcome, the functions the commands call).
# A reading aid, not an edge, and the website says so, as the embeds do. As
# for the NBA, the cover chance comes back at every half point (here -30 to
# +30, 0 excepted) so another handicap needs no second run.
_NFL_HANDICAPS = [x / 2.0 for x in range(-60, 61) if x]


def _nfl_team_code(raw: str, q, c) -> str:
    """A club as its nflverse code, '' when the text is not exactly one team."""
    code = c.normalize_team((raw or "").strip())
    if code in q.TEAMS:
        return code
    hits = q.search_teams((raw or "").strip(), 2)
    return hits[0]["abbr"] if len(hits) == 1 else ""


@app.get("/api/nfl/slate")
async def nfl_slate():
    """The 32 clubs and the week's games that have not kicked off, with the
    market's spread (home side) and total — the memoised schedule
    game_outcome reads — for the Spread and Moneyline pickers. Read-only."""
    if _nfl_mod() is None:
        return {"ready": False, "teams": [], "games": []}
    from nfl import queries as _q, client as _c
    teams = [{"abbr": a, "name": n}
             for a, n in sorted(_q.TEAMS.items(), key=lambda kv: kv[1])]

    def _work():
        out = []
        for g in sorted(_c.upcoming_week() or [], key=lambda g: str(g.get("kickoff") or "9999")):
            home = _c.normalize_team(g.get("home_abbr") or "")
            away = _c.normalize_team(g.get("away_abbr") or "")
            if home in _q.TEAMS and away in _q.TEAMS:
                out.append({"home": home, "away": away, "kickoff": g.get("kickoff"),
                            "spread_home": g.get("spread_home"), "total": g.get("total")})
        return out

    loop = asyncio.get_event_loop()
    try:
        games = await asyncio.wait_for(loop.run_in_executor(None, _work), timeout=90.0)
    except Exception as exc:  # noqa: BLE001 — the picker still lists every club
        logger.warning("nfl slate failed: %s", exc)
        games = []
    return {"ready": True, "teams": teams, "games": games}


@app.post("/api/nfl/game")
async def nfl_game(request: Request, payload: dict = Body(...)):
    """/nflgame and /nflspread for the website: `team`'s next game from the
    market's spread and total — the win chance and the price that breaks even
    on it, the projected score, and the cover chance at every half point."""
    if _nfl_mod() is None:
        return {"ready": False}
    from nfl import queries as _q, client as _c
    from core.odds import fair_american
    team = payload.get("team") or ""
    tm = _nfl_team_code(team, _q, _c)
    if not tm:
        raise HTTPException(status_code=400,
                            detail=f"Couldn't find an NFL team matching '{team}'.")
    _slow_mode_check(request)          # a member's manual run only (2026-10-22)

    def _work():
        g = _q.game_outcome(tm)
        if not g or g.get("spread") is None:
            return {"ready": True, "team": tm, "error": (
                f"No upcoming game with a posted spread for {tm}.")}
        covers = []
        for h in _NFL_HANDICAPS:
            s = _q.spread_cover(tm, h)
            if isinstance(s.get("cover_prob"), (int, float)):
                covers.append([h, round(s["cover_prob"], 4)])
        pw = g.get("win_prob")
        home = None
        for x in _c.upcoming_week() or []:
            if x.get("kickoff") == g.get("kickoff") and tm in (
                    _c.normalize_team(x.get("home_abbr") or ""),
                    _c.normalize_team(x.get("away_abbr") or "")):
                home = _c.normalize_team(x.get("home_abbr") or "")
                break
        return {"ready": True, **g,
                "team_name": _q.TEAMS.get(tm, tm),
                "opponent_name": _q.TEAMS.get(g.get("opponent"), g.get("opponent")),
                "home": home,
                "expected_margin": -float(g["spread"]), "margin_sd": _q.MARGIN_SD,
                "fair_team": fair_american(pw),
                "fair_opp": fair_american(1.0 - pw) if isinstance(pw, (int, float)) else None,
                "covers": covers}

    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(loop.run_in_executor(None, _work), timeout=120.0)
    except asyncio.TimeoutError:
        logger.error("nfl game TIMED OUT | %s", tm)
        return {"ready": True, "error": "The projection took too long — try again."}
    except Exception as exc:  # noqa: BLE001
        logger.warning("nfl game failed: %s", exc)
        return {"ready": True, "error": "Projection failed."}


@app.get("/api/nfl/history")
async def nfl_history(player: str = "", opponent: str = "", prop: str = None,
                      line: float = None, limit: int = 40):
    """A player's games against one opponent across the last three seasons,
    with the prop's value per game and a tally against the line — "how has he
    done against this one before", the question the tennis player page
    answers from its H2H panel. With no opponent, his recent game log.
    Read-only; {} when the player is unknown, {"ambiguous": [...]} when the
    name matches several people.
    """
    if not player:
        raise HTTPException(status_code=400, detail="player required")
    if _nfl_mod() is None:
        return {"ready": False, "games": []}
    from nfl import queries as _q
    loop = asyncio.get_event_loop()
    try:
        d = await asyncio.wait_for(
            loop.run_in_executor(
                None, lambda: _q.player_vs_opponent(player, opponent or None,
                                                    prop, line, 3, int(limit))),
            timeout=120.0)
        return {"ready": True, **(d or {"games": []})}
    except Exception as exc:  # noqa: BLE001
        logger.warning("nfl history failed: %s", exc)
        return {"ready": False, "games": []}


@app.post("/api/nfl/project")
async def nfl_project(request: Request, payload: dict = Body(...)):
    """Price ONE NFL prop for a named player — the NFL answer to
    /api/prop/calculate.

    The game context (spread, total, which side the player is on) is resolved
    from the schedule the same way nfl/board.py does it, via the same helper —
    a second implementation of that lookup would be free to get the spread sign
    backwards, which inverts every game script it touches.

    Never raises past the error envelope: a projection that cannot be built
    returns a stated reason, because a silent empty result on this endpoint is
    indistinguishable from a bug.
    """
    _nfl = _nfl_mod()
    if _nfl is None:
        raise HTTPException(status_code=503,
                            detail="NFL pricing is not available on this deploy")
    player = (payload.get("player") or "").strip()
    prop = (payload.get("prop") or "").strip()
    line = payload.get("line")
    if not player or not prop:
        raise HTTPException(status_code=400, detail="player and prop required")
    _slow_mode_check(request)          # a member's manual run only (2026-10-22)
    try:
        from nfl import props as _props, board as _board, client as _client
        from nfl.props import SUPPORTED
        if prop not in SUPPORTED:
            raise HTTPException(status_code=400,
                                detail=f"prop must be one of {list(SUPPORTED)}")

        # Resolve the player's game from the upcoming schedule, through the
        # SAME helpers the board uses. _game_for states the spread from the
        # player's own side, and a second implementation of that would be free
        # to get the sign backwards — which inverts every game script it
        # touches, pricing favourites as underdogs.
        #
        # The team can be named by the caller; when it is not, the depth chart
        # knows it. Without a game the projection still runs on league-neutral
        # volume and says so, rather than silently dropping the market term.
        game = {}
        team = (payload.get("team") or "").strip()
        try:
            if not team:
                from nfl import queries as _q
                team = (_q.player_team(player) or "").strip()
            if team:
                # upcoming_week(), NOT get_schedule(). ESPN answers 403 to a
                # datacenter IP through every proxy port, and the nflverse
                # games.csv fallback lives in upcoming_week — calling the raw
                # fetcher gave an empty schedule in production while working on
                # a laptop, which is precisely the bug that fallback exists for.
                # The board calls upcoming_week too; this is now the same path.
                games = _client.upcoming_week() or []
                game = _board._game_for(team, _board._team_index(games)) or {}
        except Exception as exc:  # noqa: BLE001
            logger.info("nfl_project: no schedule context for %s (%s)", player, exc)

        # SHARED WITH DISCORD (projshare.py) — the bot's NFL scans and /nflprop
        # store what they price; this answers from them and stores its own.
        import projshare as _ps
        _ln = float(line) if line is not None else None
        _k = _ps.key_for_game("nfl", player, prop, _ln, game)
        res = _ps.store_get(_k)
        if res is None:
            res = _props.project(player, prop, line=_ln, game=game or None) or {}
            _ps.store_put(_k, res)
        if not res:
            return {"ok": False,
                    "reason": "Not enough usage to price this player — the "
                              "model refuses below board-realistic volume."}
        wp = _board._win_prob(res)
        return {"ok": True, "player": player, "prop": prop, "line": line,
                "game": game,
                # Board-identical: publish.py sends win_prob as `confidence`,
                # so the same play priced here and scanned there cannot show
                # two different numbers.
                "confidence": round(wp * 100, 1) if isinstance(wp, float) else None,
                **res}
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("nfl_project failed")
        raise HTTPException(status_code=500, detail=str(exc)[:200])


# ════════════════════════════════════════════════════════════════════════════
# NBA — the same five endpoints NFL exposes, against nba_picks / nba_board.
#
# A PARALLEL SET, NOT A SPORT-PARAMETERISED ONE. The separate tables only buy
# their guarantee if no single handler can address two of them; collapsing these
# into /api/{sport}/results/* would put that back on a string argument, which is
# exactly the filter that gets forgotten.
# ════════════════════════════════════════════════════════════════════════════
NBA_BOARD_TOKEN = os.getenv("NBA_BOARD_TOKEN", "")


# ── SERVICE CALLERS ──────────────────────────────────────────────────────────
# The bot and the publishers identify themselves with X-Service-Token (see
# core/service_token.py and src/gate.py). Compared constant-time; an unset
# token means no caller can ever be a service caller.
def is_service_request(req: Request) -> bool:
    from src import gate as _gate
    return _gate.is_service(req)


# ── THE ENFORCEMENT SWITCH ───────────────────────────────────────────────────
# Flip member-gate enforcement without a deploy. Admin token only. Body
# {"on": true|false|null} — null clears the override (back to PREMIUM_ENFORCE).
@app.get("/api/admin/enforce")
async def enforce_status(req: Request):
    _require_admin(req)
    from src import gate as _gate
    return _gate.status()


@app.post("/api/admin/enforce")
async def enforce_set(req: Request, payload: dict = Body(default=None)):
    _require_admin(req)
    from src import gate as _gate
    on = (payload or {}).get("on", None)
    if on is not None and not isinstance(on, bool):
        raise HTTPException(status_code=400, detail='send {"on": true|false|null}')
    ok = _gate.set_override(on)
    logger.warning("GATE | enforcement override set to %s (ok=%s)", on, ok)
    return {"ok": ok, **_gate.status()}


# ── SHADOW SIGNAL SWITCHES (FREEZE_LOG entry 17) ─────────────────────────────
# One on/off per signal, off by default, flipped here without a deploy (the
# override lives in the durable cache and is re-read every 20 seconds). In
# this build every signal is shadow-only whatever the switch says; the switch
# exists so an approved signal can be applied later without a release.
@app.get("/api/admin/signals")
async def signals_status(req: Request):
    _require_admin(req)
    from src import signals as _sig
    return _sig.status()


@app.post("/api/admin/signals")
async def signals_set(req: Request, payload: dict = Body(default=None)):
    _require_admin(req)
    from src import signals as _sig
    name = str((payload or {}).get("name") or "").strip().lower()
    on = (payload or {}).get("on", None)
    if name not in _sig.NAMES:
        raise HTTPException(status_code=400, detail=f"name must be one of {list(_sig.NAMES)}")
    if on is not None and not isinstance(on, bool):
        raise HTTPException(status_code=400, detail='send {"name": ..., "on": true|false|null}')
    ok = _sig.set_enabled(name, on)
    return {"ok": ok, **_sig.status()}


# ── OWN ELO: corpus + ratings jobs (FREEZE_LOG entry 17, Signal 2) ───────────
# The results corpus and the ratings are built INSIDE this process (the
# database and the throttled Sofascore client live here). Admin token only.
@app.get("/api/admin/elo")
async def elo_status(req: Request, top: str = ""):
    _require_admin(req)
    from src.elo import jobs as _jobs
    out = _jobs.status()
    if top:
        from src import database as _db
        tour, _, surf = top.partition(":")
        out["top"] = _db.tennis_elo_top(tour.upper() or "ATP", surf or None, limit=20)
    return out


@app.post("/api/admin/elo")
async def elo_job(req: Request, payload: dict = Body(default=None)):
    _require_admin(req)
    from src.elo import jobs as _jobs
    p = payload or {}
    action = str(p.get("action") or "").strip().lower()
    if action == "backfill":
        ok = _jobs.start_backfill(int(p.get("days") or 730), float(p.get("pace") or 2.5))
    elif action == "rebuild":
        ok = _jobs.start_rebuild(bool(p.get("full")))
    elif action == "refresh":
        ok = _jobs.start_refresh()
    elif action == "market_compare":
        ok = _jobs.start_market_compare(int(p.get("days") or 14))
    elif action == "market_running":
        # The weekly log's Elo-vs-market running line, recomputed now (after a
        # corpus change) instead of waiting for Monday's 05:30 ET job.
        ok = _jobs.start_running_compare()
    elif action == "calibration":
        ok = _jobs.start_backfill_then_compare(int(p.get("days") or 1825), float(p.get("pace") or 2.5),
                                               int(p.get("compare_days") or 14))
    else:
        raise HTTPException(status_code=400,
                            detail='action must be backfill | rebuild | refresh | market_compare | market_running | calibration')
    return {"started": ok, **_jobs.status()}


# ── WEEKLY SIGNAL EVALUATION FEED (FREEZE_LOG 17) ────────────────────────────
# Read by the bot's Monday 09:30 ET calibration log (service token). Today it
# carries the Elo-vs-market running line (operator 2026-10-15); the per-signal
# sections of the final phase land here too. Every figure is split by
# model_version. Computed Mondays after the 05:30 ET refresh; recomputed here
# when the cached value is missing or more than eight days old.
_SIGNALS_EVAL_LOCK = asyncio.Lock()


@app.get("/api/signals/evaluation")
async def signals_evaluation(req: Request):
    # Service or admin token, checked here whatever the gate's enforcement
    # setting — the stale path starts a corpus replay, so it must not be open.
    from src import gate as _gate
    if not (_gate.is_service(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import database as _db
    run = _db.cache_get("elo_market_running")
    stale = True
    if isinstance(run, dict) and run.get("at"):
        try:
            age = (datetime.datetime.now(datetime.timezone.utc)
                   - datetime.datetime.fromisoformat(run["at"])).total_seconds()
            stale = age > 8 * 86400
        except Exception:  # noqa: BLE001
            stale = True
    if stale:
        async with _SIGNALS_EVAL_LOCK:           # one replay at a time
            run = _db.cache_get("elo_market_running") or run
            fresh = isinstance(run, dict) and run.get("at") and not run.get("error")
            try:
                if fresh:
                    age = (datetime.datetime.now(datetime.timezone.utc)
                           - datetime.datetime.fromisoformat(run["at"])).total_seconds()
                    fresh = age <= 8 * 86400
            except Exception:  # noqa: BLE001
                fresh = False
            if not fresh:
                try:
                    from src.elo import compare as _cmp
                    run = await asyncio.to_thread(_cmp.running)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("signals evaluation: running comparison failed")
                    run = {"error": str(exc)[:160]}
    if isinstance(run, dict):
        run = dict({k: v for k, v in run.items() if k != "biggest_disagreements"},
                   biggest_disagreements=(run.get("biggest_disagreements") or [])[:5])
    # One section per signal (FREEZE_LOG 17 standing rule), split by model
    # version, with the weather signal's outdoor sample size (operator,
    # 2026-10-15). Read from the record on request; nothing is stored.
    try:
        from src.signals import evaluation as _sev
        weekly = await asyncio.to_thread(_sev.weekly)
    except Exception as exc:  # noqa: BLE001
        logger.exception("signals evaluation: weekly sections failed")
        weekly = {"error": str(exc)[:160]}
    # Background jobs, last 7 days: proxy requests and estimated data per
    # job per day (operator note 3 on the Phase 6 approval, 2026-10-16).
    try:
        from src import jobs_log as _jl
        jobs = await asyncio.to_thread(_jl.summary, 7)
    except Exception as exc:  # noqa: BLE001
        jobs = {"error": str(exc)[:160]}
    # Results by matchup level and prop type (operator, 2026-10-22; FREEZE_LOG
    # 50): the posted record and every priced play, split by model version.
    try:
        from src import level_report as _lrep
        level = await asyncio.to_thread(_lrep.weekly, 30)
    except Exception as exc:  # noqa: BLE001
        logger.exception("signals evaluation: level section failed")
        level = {"error": str(exc)[:160]}
    return {"elo_market_running": run, "signals_weekly": weekly, "jobs_7d": jobs, "level_weekly": level}


# ── STAT CORPUS EXPORT (FREEZE_LOG 29) — read-only, service or admin token ───
# Per-match serve statistics from the durable caches only (never a Sofascore
# request), so the ace model can be measured on EVERY match with statistics
# rather than on the plays we chose to post.
@app.get("/api/admin/stat_corpus")
async def stat_corpus_export(req: Request, since_day: str = "", until_day: str = "",
                             after_event: int = 0, limit: int = 4000, venues: bool = False,
                             results: bool = False, elo: bool = False, pp: bool = False):
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import stat_corpus as _sc
    loop = asyncio.get_event_loop()
    if venues:
        return {"venues": await loop.run_in_executor(None, _sc.venues)}
    if elo:
        return await loop.run_in_executor(None, _sc.elo_state)
    if pp:
        return {"rows": await loop.run_in_executor(None, _sc.priced_plays)}
    return await loop.run_in_executor(None, _sc.export, since_day, until_day,
                                      after_event, limit, results)


@app.get("/api/admin/ace_ratings")
async def ace_ratings_status(req: Request, server_id: str = "", returner_id: str = "",
                             surface: str = "Hard", tour: str = "ATP"):
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import ace_ratings as _acer
    out = _acer.status()
    if server_id or returner_id:
        out["lookup"] = _acer.lookup(server_id, returner_id, surface, tour)
    return out


@app.get("/api/admin/calibration")
async def calibration_status(req: Request, forward_test: bool = False, measure: bool = False,
                             board: bool = False, fit: bool = False, version: str = ""):
    """Calibrated confidence for the mixture props, SHADOW (FREEZE_LOG 33): map
    status; `measure` — raw P(side) calibration on every graded priced play and
    the posted subset (per prop and version); `board` — upcoming plays with both
    numbers; `forward_test` — the pre-registered test; `fit` — refit the maps now."""
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import calibration as _calib
    loop = asyncio.get_event_loop()
    if fit:
        await loop.run_in_executor(None, _calib.fit_maps)
    out = _calib.status()
    if measure:
        out["measure"] = await loop.run_in_executor(None, _calib.measure, version or None)
    if board:
        out["board"] = await loop.run_in_executor(None, _calib.board)
    if forward_test:
        out["forward_test"] = await loop.run_in_executor(None, _calib.forward_test)
    return out


@app.get("/api/admin/df_shadow")
async def df_shadow_status(req: Request, server_id: str = "", returner_id: str = "",
                           surface: str = "Hard", tour: str = "ATP", forward_test: bool = False):
    """The Double Faults serve-level shadow model (FREEZE_LOG 32): ratings
    status, a lookup, or the pre-registered forward test."""
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import df_ratings as _dfr
    loop = asyncio.get_event_loop()
    out = _dfr.status()
    if server_id or returner_id:
        out["lookup"] = _dfr.lookup(server_id, returner_id, surface, tour)
    if forward_test:
        out["forward_test"] = await loop.run_in_executor(None, _dfr.forward_test)
    return out


@app.get("/api/admin/priced_plays")
async def priced_plays_status(req: Request):
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import priced_plays as _pp
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _pp.summary)


@app.post("/api/admin/priced_plays")
async def priced_plays_grade(req: Request):
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import priced_plays as _pp
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _pp.grade_pending)


# ── FANDUEL PLAYS (FREEZE_LOG 81) ────────────────────────────────────────────
# The book log: GET = the record by version and market (calibration against
# FanDuel's own fair price, the posting bar, the posted plays, in units);
# POST = grade now; /mark = the bot flags what it selected or posted;
# /posted = the posted plays, for the recap.
@app.get("/api/admin/book_plays")
async def book_plays_status(req: Request, version: str = ""):
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import book_plays as _bk
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, lambda: _bk.summary(version=version or None))


@app.post("/api/admin/book_plays")
async def book_plays_grade(req: Request):
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import book_plays as _bk
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _bk.grade_pending)


@app.post("/api/admin/book_plays/mark")
async def book_plays_mark(req: Request, payload: dict = Body(default=None)):
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import book_plays as _bk
    plays = (payload or {}).get("plays") or []
    posted = bool((payload or {}).get("posted"))
    loop = asyncio.get_event_loop()
    n = await loop.run_in_executor(None, _bk.mark, plays, posted)
    return {"ok": True, "marked": n, "posted": posted}


@app.get("/api/admin/book_plays/posted")
async def book_plays_posted(req: Request, since_ts: float = 0.0):
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import book_plays as _bk
    loop = asyncio.get_event_loop()
    return {"plays": await loop.run_in_executor(None, _bk.posted_plays, since_ts)}


@app.get("/api/admin/bp_points")
async def bp_points_status(req: Request, returner_id: str = "", server_id: str = "",
                           surface: str = "Hard", tour: str = "ATP", indoor: bool = False,
                           bo5: bool = False):
    """Opponent-adjusted break rates (FREEZE_LOG 51): build status, or one
    matchup's level."""
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import bp_points as _bpp
    out = _bpp.status()
    if returner_id and server_id:
        out["matchup"] = _bpp.matchup(returner_id, server_id, surface, tour, indoor=indoor, best_of_5=bo5)
    return out


@app.get("/api/admin/tg_market")
async def tg_market_status(req: Request):
    """Total Games v the sharp books, the forward test's logger (FREEZE_LOG 118)."""
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import tg_market as _tgm
    return _tgm.status()


@app.get("/api/admin/elo_levels")
async def elo_levels_status(req: Request, player_id: str = "", opponent_id: str = "",
                            surface: str = "Hard", tour: str = "ATP", rebuild: bool = False):
    """Level-calibrated Elo (FREEZE_LOG 50): build status and fits, one
    lookup, or `rebuild` to start a build now."""
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src.elo import levels as _lv
    out = {"started": _lv.start_build()} if rebuild else {}
    out.update(_lv.status())
    if player_id and opponent_id:
        out["lookup"] = _lv.match_win_prob(player_id, opponent_id, surface, tour)
    return out


@app.get("/api/admin/ace_points")
async def ace_points_status(req: Request, server_id: str = "", returner_id: str = "",
                            surface: str = "Hard", tour: str = "ATP", indoor: bool = False,
                            tournament: str = "", p_win: float = 0.5, bo5: bool = False):
    """The point-level ace model (FREEZE_LOG 49): build status, or one projection."""
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import ace_points as _acp
    out = _acp.status()
    if server_id and returner_id:
        out["project"] = _acp.project(server_id, returner_id, surface, tour, indoor=indoor,
                                      tournament=tournament, p_win=p_win, best_of_5=bo5)
    return out


@app.post("/api/admin/ace_points")
async def ace_points_build(req: Request):
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import ace_points as _acp
    return {"started": _acp.start_build(), **_acp.status()}


@app.post("/api/admin/ace_ratings")
async def ace_ratings_build(req: Request):
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import ace_ratings as _acer
    return {"started": _acer.start_build(), **_acer.status()}


# ── VENUE TABLE (FREEZE_LOG 17, Signal 4) ────────────────────────────────────
@app.get("/api/admin/venues")
async def venues_status(req: Request, export: bool = False):
    _require_admin(req)
    from src import venues as _ven
    return _ven.status(export=export)


@app.post("/api/admin/venues")
async def venues_job(req: Request, payload: dict = Body(default=None)):
    _require_admin(req)
    from src import venues as _ven
    p = payload or {}
    action = str(p.get("action") or "").strip().lower()
    if action == "build":
        ok = _ven.start_build(int(p.get("days") or 400))
    elif action == "refresh_new":
        ok = _ven.start_refresh_new()
    else:
        raise HTTPException(status_code=400, detail="action must be build | refresh_new")
    return {"started": ok, **_ven.status()}


# ── SIGNAL 6: PRESSURE (FREEZE_LOG 17, Phase 6) — admin only ─────────────────
@app.get("/api/admin/pressure")
async def pressure_status(req: Request, player_id: str = ""):
    _require_admin(req)
    from src.signals import pressure as _pr
    from src import database as _db
    out = _pr.status()
    if player_id:
        out["player"] = _db.cache_get(_pr.PBP_SUMMARY_KEY % player_id)
    return out


@app.post("/api/admin/pressure")
async def pressure_job(req: Request, payload: dict = Body(default=None)):
    """prefetch {player_ids?: [...], pace?} | baseline {days?} | pbp_baseline"""
    _require_admin(req)
    from src.signals import pressure as _pr
    p = payload or {}
    action = str(p.get("action") or "").strip().lower()
    why = None
    if action == "prefetch":
        ids = [int(x) for x in (p.get("player_ids") or []) if str(x).isdigit()] or None
        ok, why = _pr.start_prefetch(ids, float(p.get("pace") or 2.5))
    elif action == "baseline":
        ok, why = _pr.start_baseline(int(p.get("days") or 730))
    elif action == "pbp_baseline":
        ok = bool(await asyncio.to_thread(_pr.refresh_pbp_baseline))
    else:
        raise HTTPException(status_code=400, detail="action must be prefetch | baseline | pbp_baseline")
    return {"started": ok, "refused": why, **_pr.status()}


@app.post("/api/nba/results/log")
async def nba_results_log(payload: dict = Body(...)):
    """Insert NBA picks as PENDING. Body: {"picks": [ ... ]}."""
    from src import database
    rows = payload.get("picks") or []
    n = database.nba_log_picks(rows)
    return {"ok": database.is_ready(), "written": n, "submitted": len(rows)}


@app.get("/api/nba/results/pending")
async def nba_results_pending():
    from src import database
    return {"pending": database.nba_pending()}


@app.post("/api/nba/results/update")
async def nba_results_update(payload: dict = Body(...)):
    from src import database
    ok = database.nba_update_result(payload.get("pick_id"),
                                    payload.get("result"),
                                    payload.get("value"),
                                    minutes_actual=payload.get("minutes_actual"))
    return {"ok": ok}


@app.get("/api/nba/results/record")
async def nba_results_record(slate_date: str = None, book: str = None,
                             since_days: int = None, preseason: str = None):
    """Every NBA pick, for the recap. Read-only.

    Without `preseason` the exhibition picks are left out — that is what the
    website and the app call, and the preseason is Discord-only (operator,
    2026-10-08). The bot's preseason recap asks with preseason=1; "all" returns
    both. See database.nba_picks.
    """
    from src import database
    return {"picks": database.nba_picks(slate_date=slate_date, book=book,
                                        since_days=since_days,
                                        preseason=preseason),
            "ready": database.is_ready()}


@app.post("/api/nba/tracker/events")
async def nba_tracker_events(payload: dict = Body(...)):
    """Append the live tracker's status changes (bot only, service token).
    Body: {"events": [ ... ]}. See database.NbaStatusEvent."""
    from src import database
    rows = payload.get("events") or []
    n = database.nba_tracker_log(rows)
    return {"ok": database.is_ready(), "written": n, "submitted": len(rows)}


# ── THE NBA RECAP'S POSTED MARK (operator, 2026-10-21) ───────────────────────
# "nba recaps just posted again and it seems they're stuck in a loop". The bot
# knew a recap was up only by finding it in the channel, so a deleted recap
# message was posted — and pushed to phones — again on the next pass. The mark
# is durable and independent of what is still in the channel. Bot only: the
# /api/nba/recap/ prefix is restricted (src/gate.py).
def _nba_recap_key(slate: str, book: str, preseason) -> str:
    return f"nba_recap_posted:{str(slate)[:10]}:{book}:{1 if preseason else 0}"


@app.get("/api/nba/recap/mark")
async def nba_recap_mark_get(slate: str = "", book: str = "", preseason: int = 0):
    from src import database
    if not slate or book not in ("prizepicks", "underdog"):
        raise HTTPException(status_code=400, detail="slate and book required")
    v = database.cache_get(_nba_recap_key(slate, book, preseason))
    return {"ok": database.is_ready(), "posted": bool(v), "mark": v or None}


@app.post("/api/nba/recap/mark")
async def nba_recap_mark_post(payload: dict = Body(...)):
    from src import database
    slate, book = str(payload.get("slate") or ""), str(payload.get("book") or "")
    if not slate or book not in ("prizepicks", "underdog"):
        raise HTTPException(status_code=400, detail="slate and book required")
    ok = database.cache_set(_nba_recap_key(slate, book, payload.get("preseason")),
                            {"at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                             "channel": payload.get("channel"), "message": payload.get("message")})
    return {"ok": bool(ok)}


# ── NBA ROTATIONS (operator, 2026-10-24) ─────────────────────────────────────
# "for nba, starting now, rotations should be tracked and updated at the end of
# each week, in order to sharpen minutes for projections". The bot records who
# started each game date (nba/rotation.py::track) and every Monday builds the
# snapshot of the week just closed; both live here so the bot's scans and this
# process's website projections read the same rotation. Machines only (the
# /api/nba/rotation prefix is restricted in src/gate.py).
def _nba_starters_key(season) -> str:
    return f"nba_rotation_starters:{int(season)}"


@app.get("/api/nba/rotation")
async def nba_rotation_get(week: str = ""):
    """The current snapshot, or the one stored for the week ending `week`."""
    from src import database
    key = f"nba_rotation:week:{week[:10]}" if week else "nba_rotation:current"
    return {"ok": database.is_ready(), "snapshot": database.cache_get(key) or {}}


@app.post("/api/nba/rotation")
async def nba_rotation_post(payload: dict = Body(...)):
    """Store the weekly snapshot as current and under its week."""
    from src import database
    snap = payload.get("snapshot") or {}
    if not snap.get("as_of") or not isinstance(snap.get("players"), dict):
        raise HTTPException(status_code=400, detail="snapshot with as_of and players required")
    ok = database.cache_set("nba_rotation:current", snap)
    database.cache_set(f"nba_rotation:week:{str(snap['as_of'])[:10]}", snap,
                       ttl_seconds=400 * 86400)
    return {"ok": bool(ok)}


@app.get("/api/nba/rotation/starters")
async def nba_rotation_starters_get(season: int = 0):
    """{day: {player_id: team}} — every game date's starters stored so far."""
    from src import database
    if not season:
        raise HTTPException(status_code=400, detail="season required")
    return {"ok": database.is_ready(), "days": database.cache_get(_nba_starters_key(season)) or {}}


@app.post("/api/nba/rotation/starters")
async def nba_rotation_starters_post(payload: dict = Body(...)):
    """One game date's starters, merged into the season's record."""
    from src import database
    season, day = payload.get("season"), str(payload.get("day") or "")[:10]
    st = payload.get("starters")
    if not season or len(day) != 10 or not isinstance(st, dict) or not st:
        raise HTTPException(status_code=400, detail="season, day and starters required")
    days = database.cache_get(_nba_starters_key(season)) or {}
    days[day] = {str(k): str(v) for k, v in st.items()}
    return {"ok": bool(database.cache_set(_nba_starters_key(season), days)), "days": len(days)}


@app.post("/api/nba/tracker/updates")
async def nba_tracker_update_post(payload: dict = Body(...)):
    """Store one tracker update — the same dict the admin alert drew (bot
    only, service token; the /api/nba/tracker/ prefix is restricted)."""
    from src import database
    return {"ok": database.nba_tracker_update_add(payload)}


@app.get("/api/nba/updates")
async def nba_updates(days: int = 3):
    """The NBA status updates for members (operator, 2026-10-21: the website
    "shares the same messages" as the admin alerts, in a sub-tab attached to
    NBA). Newest first; the last `days` slates."""
    from src import database
    loop = asyncio.get_event_loop()
    rows = await loop.run_in_executor(None, database.nba_tracker_updates, days)
    return {"updates": rows}


@app.get("/api/nba/tracker/summary")
async def nba_tracker_summary(days: int = 30):
    """Alert timing for the Monday log. Read-only."""
    from src import database
    return database.nba_tracker_summary(days)


@app.get("/api/nba/calibration")
async def nba_calibration_get():
    """The stored confidence fit (item 8). {} until the Monday job stores one."""
    from src import database
    from src import nba_priced as _np
    loop = asyncio.get_event_loop()
    try:
        slopes = await loop.run_in_executor(None, _np.slope_fits)
    except Exception as exc:  # noqa: BLE001 — Rule 2: the old fields still serve
        logger.warning("nba slope fits unavailable: %s", exc)
        slopes = {}
    # "slopes": the calibrated-confidence slope per model version (FREEZE_LOG 43).
    return {"fit": database.cache_get("nba_calibration:v1") or {},
            "preseason_fit": database.cache_get("nba_calibration:preseason") or {},
            "slopes": slopes}


# ── A MEMBER'S OWN P/L (operator, 2026-10-19) ────────────────────────────────
# The plays a member took from the boards, their stake and what it paid. Every
# route needs a signed-in session and reads or writes only that identity's
# entries — see src/pl.py.
def _pl_user(req: Request) -> str:
    from src import pl as _pl
    u = _pl.user_key(req)
    if not u:
        raise HTTPException(status_code=401, detail="Sign in to track your P/L")
    return u


@app.get("/api/pl/entries")
def pl_entries(req: Request):
    from src import pl as _pl
    return _pl.load(_pl_user(req))


@app.post("/api/pl/entries")
def pl_create(req: Request, payload: dict = Body(...)):
    from src import pl as _pl
    user = _pl_user(req)
    try:
        return _pl.create(user, payload or {})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.patch("/api/pl/entries/{entry_id}")
def pl_update(entry_id: int, req: Request, payload: dict = Body(...)):
    from src import pl as _pl
    user = _pl_user(req)
    try:
        out = _pl.update(user, entry_id, payload or {})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if out is None:
        raise HTTPException(status_code=404, detail="entry not found")
    return out


@app.delete("/api/pl/entries/{entry_id}")
def pl_delete(entry_id: int, req: Request):
    from src import pl as _pl
    if not _pl.delete(_pl_user(req), entry_id):
        raise HTTPException(status_code=404, detail="entry not found")
    return {"ok": True}


@app.get("/api/projshare")
async def projshare_get(req: Request, k: str = ""):
    """One shared NBA/NFL projection (bot only, service token) — the website
    and Discord answer each other's projections; see projshare.py."""
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    import projshare as _ps
    p = _ps.store_get(k)
    return {"hit": p is not None, "payload": p}


@app.post("/api/projshare")
async def projshare_put(req: Request, payload: dict = Body(...)):
    """Store shared NBA/NFL projections (bot only, service token):
    {"items": [{"k": key, "payload": projection}, ...]}."""
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    import projshare as _ps
    n = 0
    for it in (payload.get("items") or [])[:2000]:
        if isinstance(it, dict) and _ps.store_put(str(it.get("k") or ""), it.get("payload")):
            n += 1
    return {"stored": n, **_ps.stats()}


@app.post("/api/nba/priced")
async def nba_priced_record(req: Request, payload: dict = Body(...)):
    """Every priced NBA line from a scheduled scan (bot only, service token):
    {"book", "slate_date", "rows": [...]}. Operator 2026-10-19: "grade every
    priced line nightly" — see src/nba_priced.py and nba/pricedlines.py."""
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    from src import nba_priced as _np
    loop = asyncio.get_event_loop()
    n = await loop.run_in_executor(None, _np.record, str(payload.get("book") or "prizepicks"),
                                   str(payload.get("slate_date") or ""), payload.get("rows") or [])
    return {"written": n}


@app.get("/api/nba/priced/pending")
async def nba_priced_pending(req: Request):
    """Priced lines awaiting a box score (bot only, service token)."""
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    from src import nba_priced as _np
    loop = asyncio.get_event_loop()
    return {"rows": await loop.run_in_executor(None, _np.pending)}


@app.post("/api/nba/priced/grade")
async def nba_priced_grade(req: Request, payload: dict = Body(...)):
    """Settled priced lines from the bot's resolve loop (service token)."""
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    from src import nba_priced as _np
    loop = asyncio.get_event_loop()
    return {"written": await loop.run_in_executor(None, _np.apply_grades, payload.get("results") or [])}


@app.get("/api/admin/nba_priced")
async def nba_priced_summary(req: Request, version: str = ""):
    """Every graded priced NBA line, per model version: bias, error, the lean's
    hit rate by confidence band, cleared-the-bar vs not, posted vs not."""
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import nba_priced as _np
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _np.summary, version or None)


# ── TENNIS MATCHUPS (operator 2026-11-03) ────────────────────────────────────
# The bot builds the top-3 best / worst matchups per prop from the board it
# scans (discord-bot/matchups.py) and pushes them here; the website reads the
# latest. POST is the bot's (service token, gate.RESTRICTED_METHOD); GET is a
# member route.
TENNIS_MATCHUPS_KEY = "tennis_matchups:latest"


@app.post("/api/tennis/matchups")
async def tennis_matchups_push(req: Request, payload: dict = Body(...)):
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    from src import database
    body = {"card": str(payload.get("card") or ""), "generated_at": time.time(),
            "props": payload.get("props") or {}}
    ok = database.cache_set(TENNIS_MATCHUPS_KEY, body, ttl_seconds=3 * 86400)
    return {"ok": bool(ok), "props": len(body["props"])}


@app.get("/api/tennis/matchups")
async def tennis_matchups_get():
    from src import database
    return database.cache_get(TENNIS_MATCHUPS_KEY) or {"card": None, "props": {}}


@app.get("/api/admin/nba_priced/rows")
async def nba_priced_rows(req: Request, version: str = "", graded_only: bool = True):
    """The graded priced NBA lines themselves (trimmed fields), for offline
    re-ranking backtests. Service or admin token; read-only."""
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import nba_priced as _np
    loop = asyncio.get_event_loop()
    rows = await loop.run_in_executor(None, _np.rows, version or None, bool(graded_only))
    return {"rows": rows, "n": len(rows)}


# ── EVERY PRICED NFL LINE (2026-10-25) ───────────────────────────────────────
# The NBA routes above, for the NFL: the rebuild's selection-free record (only
# posted plays reach nfl_picks). Same auth — the service token for the bot's
# writes and reads, service or admin token for the summary. See
# src/nfl_priced.py and nfl/pricedlines.py.
@app.post("/api/nfl/priced")
async def nfl_priced_record(req: Request, payload: dict = Body(...)):
    """Every priced NFL line from a scheduled scan (bot only, service token):
    {"book", "slate_date", "rows": [...]}."""
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    from src import nfl_priced as _fp
    loop = asyncio.get_event_loop()
    n = await loop.run_in_executor(None, _fp.record, str(payload.get("book") or "prizepicks"),
                                   str(payload.get("slate_date") or ""), payload.get("rows") or [])
    return {"written": n}


@app.get("/api/nfl/priced/pending")
async def nfl_priced_pending(req: Request):
    """Priced NFL lines awaiting the weekly stats (bot only, service token)."""
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    from src import nfl_priced as _fp
    loop = asyncio.get_event_loop()
    return {"rows": await loop.run_in_executor(None, _fp.pending)}


@app.post("/api/nfl/priced/grade")
async def nfl_priced_grade(req: Request, payload: dict = Body(...)):
    """Settled priced NFL lines from the bot's resolve pass (service token)."""
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    from src import nfl_priced as _fp
    loop = asyncio.get_event_loop()
    return {"written": await loop.run_in_executor(None, _fp.apply_grades, payload.get("results") or [])}


@app.post("/api/{sport}/results/observe-lines")
async def sport_observe_lines(sport: str, req: Request, payload: dict = Body(...)):
    """NBA / NFL closing lines (FREEZE_LOG 82; service token): {"book",
    "slate_date", "lines": [{player, prop, line}]} onto the PENDING picks."""
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    if sport not in ("nba", "nfl"):
        raise HTTPException(status_code=404, detail="nba or nfl")
    from src import database
    loop = asyncio.get_event_loop()
    n = await loop.run_in_executor(None, database.observe_closing_lines, sport,
                                   str(payload.get("book") or "prizepicks"),
                                   str(payload.get("slate_date") or ""),
                                   payload.get("lines") or [])
    return {"ok": True, "updated": n}


@app.get("/api/nfl/priced/voids")
async def nfl_priced_voids(req: Request, days: int = 70):
    """Voided priced NFL lines for the snap-count regrade (FREEZE_LOG 82;
    service token)."""
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    from src import nfl_priced as _fp
    loop = asyncio.get_event_loop()
    return {"rows": await loop.run_in_executor(None, _fp.voids, days)}


@app.post("/api/nfl/priced/regrade")
async def nfl_priced_regrade(req: Request, payload: dict = Body(...)):
    """Voids the snap counts show were played, settled W / L / PUSH
    (FREEZE_LOG 82; service token). Only void -> settled; nothing else reopens."""
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    from src import nfl_priced as _fp
    loop = asyncio.get_event_loop()
    return {"written": await loop.run_in_executor(
        None, lambda: _fp.apply_grades(payload.get("results") or [], reopen_voids=True))}


@app.get("/api/admin/nfl_priced")
async def nfl_priced_summary(req: Request, version: str = ""):
    """Every graded priced NFL line, per model version: bias, error, the lean's
    hit rate by confidence band and by lean, cleared-the-gates vs not, posted
    vs not, P(side) against the hit rate with Brier and log loss."""
    from src import gate as _gate
    if not (is_service_request(req) or _gate.is_admin(req)):
        raise HTTPException(status_code=401, detail="service or admin token required")
    from src import nfl_priced as _fp
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _fp.summary, version or None)


@app.post("/api/nba/calibration")
async def nba_calibration_set(payload: dict = Body(...)):
    """Store a fit (bot only, service token). Body: {"fit": {...},
    "preseason_fit": {...}}. The apply gate lives in nba/calibration.py."""
    from src import database
    ok = database.cache_set("nba_calibration:v1", payload.get("fit") or {})
    database.cache_set("nba_calibration:preseason", payload.get("preseason_fit") or {})
    return {"ok": bool(ok)}


@app.post("/api/nba/board")
async def nba_board_push(req: Request, payload: dict = Body(...)):
    """Replace the stored board for one (book, slate). Bot only.

    TOKEN-GATED, IN A HEADER. Same reasoning as the NFL ingest: an open endpoint
    would let anyone publish invented projections under our name, and a token in
    a query parameter lands in access logs, browser history and referrers.
    """
    from src import database
    if not NBA_BOARD_TOKEN:
        raise HTTPException(status_code=503,
                            detail="NBA board ingest disabled (no token configured)")
    supplied = req.headers.get("x-nba-board-token", "")
    if not hmac.compare_digest(supplied, NBA_BOARD_TOKEN):
        raise HTTPException(status_code=401, detail="bad token")
    rows = payload.get("rows") or []
    book = (payload.get("book") or "prizepicks").strip()
    slate = (payload.get("slate_date") or "").strip()
    if not slate:
        raise HTTPException(status_code=400, detail="slate_date required")
    n = database.nba_board_replace(rows, book, slate)
    return {"ok": database.is_ready(), "written": n, "submitted": len(rows)}


def _nba_mod():
    """The nba package, or None when this deploy does not carry it."""
    try:
        import nba.props as _p          # noqa: F401
        return __import__("nba", fromlist=["props", "client", "board", "queries"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("nba package unavailable to the backend: %s", exc)
        return None


@app.get("/api/nba/props")
async def nba_prop_types():
    """Which NBA props can be priced, and whether pricing is available at all.

    The frontend asks this before offering the mode, so an NBA tab can say
    "unavailable on this deploy" instead of presenting a form whose submit
    button always fails.
    """
    _nba = _nba_mod()
    if _nba is None:
        return {"available": False, "props": []}
    from nba.props import SUPPORTED, PROP_LABEL, COMBO_PARTS
    return {"available": True,
            "props": [{"value": p, "label": PROP_LABEL.get(p, p),
                       "combo": p in COMBO_PARTS} for p in SUPPORTED]}


@app.get("/api/nba/search")
async def nba_search(query: str = "", limit: int = 25):
    """Player autocomplete over the cached game logs. Read-only."""
    if not query or len(query.strip()) < 2:
        return []
    _nba = _nba_mod()
    if _nba is None:
        return []
    from nba import queries as _q
    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(
            loop.run_in_executor(None, _q.search_players, query, int(limit)),
            timeout=30.0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("nba search failed: %s", exc)
        return []


# The NBA injury report, shared across website projections for _NBA_INJ_TTL
# seconds — each request used to fetch it through the proxy (operator,
# 2026-10-22). The scheduled board scans still read it fresh before posting.
_NBA_INJ = {"at": 0.0, "inj": None}
_NBA_INJ_TTL = int(os.getenv("NBA_INJ_SHARED_TTL", "600") or 600)


def _nba_injuries_shared(client_mod):
    try:
        if _NBA_INJ["inj"] is None or time.time() - _NBA_INJ["at"] > _NBA_INJ_TTL:
            _NBA_INJ.update({"inj": client_mod.injuries() or None, "at": time.time()})
        return _NBA_INJ["inj"]
    except Exception:  # noqa: BLE001 — a missing report is a weaker answer
        return None


@app.post("/api/nba/project")
async def nba_project(request: Request, payload: dict = Body(...)):
    """Price one NBA prop on demand. {} when it cannot be priced.

    Generous timeout for the same reason the tennis one has it: a cold player
    pulls a season of logs through the proxy, and a projection that times out
    looks identical to one that is impossible.
    """
    _nba = _nba_mod()
    if _nba is None:
        return {"available": False}
    from nba import props as _p, board as _b, client as _c
    player = (payload.get("player") or "").strip()
    prop = (payload.get("prop") or "").strip()
    line = payload.get("line")
    if not player or prop not in _p.SUPPORTED:
        raise HTTPException(status_code=400,
                            detail="player and a supported prop are required")
    _slow_mode_check(request)          # a member's manual run only (2026-10-22)

    def _work():
        import projshare as _ps
        game = None
        try:
            team = (payload.get("team") or "").strip()
            if team:
                # THE SCHEDULE THIS PROCESS ALREADY HOLDS FIRST (operator,
                # 2026-10-22: proxy usage) — fetched only when it has no game
                # for this team, and the fetch refreshes the held copy.
                game = _b._game_for(team, _b._team_index(_c.upcoming_cached())) or None
                if game is None:
                    games = _c.upcoming(days=3)
                    game = _b._game_for(team, _b._team_index(games)) or None
        except Exception:  # noqa: BLE001 — a missing game is a weaker answer
            game = None
        ln = float(line) if isinstance(line, (int, float)) else None
        # SHARED WITH DISCORD (projshare.py): the bot's scans and commands
        # store every projection they price; this answers from them, and what
        # it prices itself is stored for the bot.
        k = _ps.key_for_game("nba", player, prop, ln, game)
        hit = _ps.store_get(k)
        if hit is not None:
            return hit
        # THE INJURY REPORT, as the board reads it (2026-10-21): without it a
        # teammate listed out moved the board's number but not this one, so
        # the website and Discord could disagree on the same prop. Shared for
        # _NBA_INJ_TTL seconds across requests (proxy usage).
        inj = _nba_injuries_shared(_c)
        res = _p.project(player, prop, line=ln, game=game, inj=inj,
                         position=payload.get("position") or None)
        _ps.store_put(k, res)
        if isinstance(res, dict) and res.get("player") and \
                _ps._norm(res["player"]) != _ps._norm(player):
            _ps.store_put(_ps.key_for_game("nba", res["player"], prop, ln, game), res)
        return res

    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(loop.run_in_executor(None, _work),
                                      timeout=240.0)
    except asyncio.TimeoutError:
        logger.error("nba project TIMED OUT | %s %s", player, prop)
        return {"error": "timeout"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("nba project failed: %s", exc)
        return {}


@app.get("/api/nba/player")
async def nba_player(player: str = "", games: int = 20):
    """Recent game log for one player — what the player sheet renders."""
    if not player:
        return {"player": "", "games": []}
    _nba = _nba_mod()
    if _nba is None:
        return {"player": player, "games": []}
    from nba import queries as _q, usage as _u
    loop = asyncio.get_event_loop()

    def _work():
        return {"player": player,
                "games": _q.recent_games(player, n=int(games)),
                "usage": _u.player_usage(player)}
    try:
        return await asyncio.wait_for(loop.run_in_executor(None, _work),
                                      timeout=120.0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("nba player failed: %s", exc)
        return {"player": player, "games": []}


@app.get("/api/nba/h2h")
async def nba_h2h(team: str = "", opponent: str = "", limit: int = 8):
    """Past meetings between two clubs, from the team game log of this season
    and last — the NBA answer to the tennis H2H panel. Read-only."""
    if not team or not opponent:
        raise HTTPException(status_code=400, detail="team and opponent required")
    if _nba_mod() is None:
        return {"ready": False, "meetings": []}
    from nba import queries as _q
    loop = asyncio.get_event_loop()
    try:
        d = await asyncio.wait_for(
            loop.run_in_executor(None, _q.head_to_head, team, opponent, int(limit)),
            timeout=120.0)
        return {"ready": True, **(d or {"meetings": []})}
    except Exception as exc:  # noqa: BLE001
        logger.warning("nba h2h failed: %s", exc)
        return {"ready": False, "meetings": []}


@app.get("/api/nba/history")
async def nba_history(player: str = "", opponent: str = "", prop: str = None,
                      line: float = None, n: int = 12):
    """A player's games against one opponent, this season and last, with the
    prop's value per game (combos summed as the resolver sums them) and a
    tally against the line. With no opponent, his recent games. Read-only."""
    if not player:
        raise HTTPException(status_code=400, detail="player required")
    if _nba_mod() is None:
        return {"ready": False, "games": []}
    from nba import queries as _q
    loop = asyncio.get_event_loop()
    try:
        d = await asyncio.wait_for(
            loop.run_in_executor(
                None, lambda: _q.player_vs_opponent(player, opponent or None,
                                                    prop, line, int(n))),
            timeout=120.0)
        return {"ready": True, **(d or {"games": []})}
    except Exception as exc:  # noqa: BLE001
        logger.warning("nba history failed: %s", exc)
        return {"ready": False, "games": []}


@app.get("/api/nba/matchup")
async def nba_matchup(opponent: str = "", team: str = "", position: str = ""):
    """The opponent's defensive picture for the prop page (website revamp,
    2026-10-21): each stat allowed per game and per 100 possessions with its
    rank (1 = allows the least), the same against the player's position, the
    shot-type defence, pace, and the injury report for both clubs. Read-only;
    the same tables the projection uses, so the page cannot disagree with it."""
    if not opponent:
        raise HTTPException(status_code=400, detail="opponent required")
    if _nba_mod() is None:
        return {"ready": False}
    from nba import ratings as _r, client as _c

    def _work():
        t = _r.defense_table() or {}
        opp = _c.normalize_team(opponent)
        tm = _c.normalize_team(team) if team else ""
        row = t.get(opp) or {}
        league = t.get("_league") or {}
        grp = _r.position_group(position)
        cell = ((_r.defense_vs_position() or {}).get(opp) or {}).get(grp) or {} if grp else {}
        stats = {}
        for st in ("pts", "reb", "ast", "fg3m"):
            f = f"{st}_allowed"
            stats[st] = {"per_game": row.get(f), "per_100": row.get(f"{f}_p100"),
                         "rank": row.get(f"{f}_rank"), "league_per_100": league.get(f"{f}_p100"),
                         "vs_pos": cell.get(st), "vs_pos_rank": cell.get(f"{st}_rank"),
                         "vs_pos_n": cell.get("n")}
        shots = {k: {"value": row.get(fld), "rank": row.get(f"{fld}_rank"), "league": league.get(fld)}
                 for k, (fld, _lbl) in _r.SHOT_FACTOR_KEYS.items()}
        injuries = {}
        try:
            report = _c.injuries() or {}
            for side, abbr in (("team", tm), ("opponent", opp)):
                if abbr:
                    injuries[side] = [
                        {"player": e.get("name") or k, "status": e.get("status"),
                         "detail": e.get("detail_text") or e.get("detail") or ""}
                        for k, e in report.items()
                        if _c.normalize_team(str(e.get("team") or "")) == abbr]
        except Exception:  # noqa: BLE001 — the panel shows what it has
            injuries = {}
        return {"ready": bool(row), "opponent": opp, "team": tm or None, "position": grp or None,
                "games": row.get("games"), "season": t.get("_season"),
                "stats": stats, "shots": shots,
                "pace": {"pace": row.get("pace"), "rank": row.get("pace_rank"), "league": league.get("pace")},
                "injuries": injuries}

    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(loop.run_in_executor(None, _work), timeout=120.0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("nba matchup failed: %s", exc)
        return {"ready": False}


# ── SPREAD AND MONEYLINE ON THE WEBSITE (operator, 2026-10-24) ───────────────
# "on the website, nfl and nba do not have a moneyline or spread subtab". The
# NBA modes read the team model /nbaspread and /nbamoneyline read
# (nba.games.project) through the same helpers (cover, fair_american), so the
# website and Discord print the same numbers for the same game.
#
# ONE RUN ANSWERS BOTH MODES. The cover chance comes back at every half point
# from -40 to +40 (0 excepted, which /nbaspread refuses too), so trying another
# spread, or switching to the moneyline, reads off the same answer instead of
# costing a second run under slow mode.
_NBA_SPREADS = [x / 2.0 for x in range(-80, 81) if x]
# The last schedule fetch that came back empty: none is retried for 10 minutes,
# so an ESPN outage cannot turn every run into four failing requests.
_NBA_SCHED_MISS = {"at": 0.0}


def _nba_team_code(raw: str, q, c) -> str:
    """bot.py::_nba_team_code — a club as its stats.nba.com code, '' when the
    text is not exactly one NBA team ("Lakers" finds LAL; "LA" is two)."""
    code = c.normalize_team((raw or "").strip())
    if code in q.TEAMS:
        return code
    hits = q.search_teams((raw or "").strip(), 2)
    return hits[0]["abbr"] if len(hits) == 1 else ""


def _nba_schedule_held(c) -> list:
    """The schedule this process already holds (client.upcoming_cached), and a
    fetch only when it holds none — the venue default needs the meeting, and
    the picker needs tonight's games, but neither is worth a request per use
    (operator, 2026-10-22: proxy usage)."""
    games = c.upcoming_cached()
    if not games and time.time() - _NBA_SCHED_MISS["at"] > 600:
        games = c.upcoming(days=3)
        if not games:
            _NBA_SCHED_MISS["at"] = time.time()
    return list(games or [])


def _not_started(iso_ts) -> bool:
    """True while a tip-off or kick-off is still ahead; True when unparseable,
    as the schedules themselves keep such a game."""
    try:
        t = datetime.datetime.fromisoformat(str(iso_ts).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=datetime.timezone.utc)
        return t > datetime.datetime.now(datetime.timezone.utc)
    except Exception:  # noqa: BLE001
        return True


@app.get("/api/nba/slate")
async def nba_slate():
    """The 30 clubs for the Spread and Moneyline pickers, and the games on the
    schedule this process holds that have not tipped off, soonest first, for
    the "tonight's games" picker. Read-only."""
    if _nba_mod() is None:
        return {"available": False, "teams": [], "games": []}
    from nba import queries as _q, client as _c
    teams = [{"abbr": a, "name": n}
             for a, n in sorted(_q.TEAMS.items(), key=lambda kv: kv[1])]

    def _work():
        out = []
        for g in sorted(_nba_schedule_held(_c), key=lambda g: str(g.get("tipoff") or "9999")):
            home = _c.normalize_team(g.get("home_abbr") or "")
            away = _c.normalize_team(g.get("away_abbr") or "")
            if home in _q.TEAMS and away in _q.TEAMS and _not_started(g.get("tipoff")):
                out.append({"home": home, "away": away, "tipoff": g.get("tipoff")})
        return out

    loop = asyncio.get_event_loop()
    try:
        games = await asyncio.wait_for(loop.run_in_executor(None, _work), timeout=60.0)
    except Exception as exc:  # noqa: BLE001 — the pickers still work without it
        logger.warning("nba slate failed: %s", exc)
        games = []
    return {"available": True, "teams": teams, "games": games}


@app.post("/api/nba/game")
async def nba_game(request: Request, payload: dict = Body(...)):
    """/nbaspread and /nbamoneyline for the website: `team`'s chance to win and
    the fair price on each side, the projected margin and score, the ratings
    they come from, and the cover chance at every half point (see above).

    venue "home" / "away" / "neutral" from `team`'s side; anything else reads
    the meeting off the held schedule, else neutral — as the commands do.
    """
    _nba = _nba_mod()
    if _nba is None:
        return {"available": False}
    from nba import games as _g, queries as _q, client as _c
    team, opponent = payload.get("team") or "", payload.get("opponent") or ""
    tm, op = _nba_team_code(team, _q, _c), _nba_team_code(opponent, _q, _c)
    for raw, code in ((team, tm), (opponent, op)):
        if not code:
            raise HTTPException(status_code=400,
                                detail=f"Couldn't find an NBA team matching '{raw}'.")
    if tm == op:
        raise HTTPException(status_code=400, detail="Pick two different teams.")
    _slow_mode_check(request)          # a member's manual run only (2026-10-22)

    def _work():
        v = str(payload.get("venue") or "").strip().lower()
        chosen = v in ("home", "away", "neutral")
        g = _g.project(tm, op, v if chosen else None,
                       [] if chosen else _nba_schedule_held(_c))
        if not g or g.get("error"):
            logger.warning("nba game projection unavailable (%s vs %s): %s",
                           tm, op, (g or {}).get("error"))
            return {"available": True, "error": (
                "No team projection available right now — the team game logs "
                "did not load. Try again in a few minutes.")}
        pw = g.get("p_win") or 0.0
        covers = []
        for s in _NBA_SPREADS:
            c = _g.cover(g["margin"], s, g.get("sd"))
            covers.append([s, round(c["p_cover"], 4), round(c["p_push"], 4),
                           round(c["p_other"], 4)])
        return {"available": True, **g,
                "team_name": _q.TEAMS.get(tm, tm), "opponent_name": _q.TEAMS.get(op, op),
                "hca_pts": _g.HCA,
                "fair_team": _g.fair_american(pw), "fair_opp": _g.fair_american(1.0 - pw),
                "covers": covers}

    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(loop.run_in_executor(None, _work), timeout=120.0)
    except asyncio.TimeoutError:
        logger.error("nba game TIMED OUT | %s vs %s", tm, op)
        return {"available": True, "error": "The projection took too long — try again."}
    except Exception as exc:  # noqa: BLE001
        logger.warning("nba game failed: %s", exc)
        return {"available": True, "error": "Projection failed."}


@app.get("/api/nba/diag")
async def nba_diag(req: Request):
    """Can this CONTAINER reach the NBA feeds, proxied and direct?

    WHY THIS EXISTS. The whole reason core/proxy.py was written is that public
    sports APIs refuse datacenter ranges, and the symptom is the worst kind:
    everything works on a laptop and fails only in the container. There was no
    way to tell the two apart from outside — the proxy's state reached the logs
    only as a 407 inside some other feature's failure, so "is the proxy up" and
    "does this host accept us" were both answered by guessing.

    This answers them from INSIDE the container, which is the only place the
    question means anything. Probes are HEAD-weight, read-only and run on demand.

    Admin-gated and fails closed, like every other diagnostic route here: it
    reports infrastructure state, which is not public information.
    """
    _require_admin(req)
    out = {"proxy": {}, "probes": []}
    try:
        from core import proxy as _px
        out["proxy"] = _px.status()
    except Exception as exc:  # noqa: BLE001
        out["proxy"] = {"error": str(exc)[:200]}

    targets = [
        ("stats.nba.com",
         "https://stats.nba.com/stats/playergamelogs"
         "?LeagueID=00&Season=2025-26&SeasonType=Regular%20Season&PlayerID=203999"),
        ("espn nba scoreboard",
         "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"),
    ]
    for name, url in targets:
        for mode in ("direct", "proxied"):
            row = {"target": name, "mode": mode}
            t0 = time.time()
            try:
                if mode == "direct":
                    import requests as _rq
                    hdrs = ({"User-Agent": "Mozilla/5.0"}
                            if "espn" in name else
                            {"User-Agent": "Mozilla/5.0", "Referer":
                             "https://www.nba.com/", "Origin":
                             "https://www.nba.com", "x-nba-stats-origin":
                             "stats", "x-nba-stats-token": "true"})
                    r = _rq.get(url, headers=hdrs, timeout=30)
                else:
                    from core import proxy as _px
                    if not _px.configured():
                        row["skipped"] = "proxy not configured"
                        out["probes"].append(row)
                        continue
                    from nba import client as _nc
                    hdrs = (_nc._ESPN_HEADERS if "espn" in name
                            else _nc._STATS_HEADERS)
                    r = _px.get(url, "nba", headers=hdrs, timeout=30)
                row["status"] = getattr(r, "status_code", None) if r else None
                row["bytes"] = len(getattr(r, "content", b"") or b"") if r else 0
            except Exception as exc:  # noqa: BLE001
                row["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            row["seconds"] = round(time.time() - t0, 2)
            out["probes"].append(row)
    return out


@app.get("/api/nba/board")
async def nba_board_get(book: str = None, slate_date: str = None):
    """The current scanned NBA board. Public, read-only.

    WITH NO SLATE ASKED FOR, FINISHED SLATES ARE NOT RETURNED — the same guard
    nfl_board_get needs, and more urgently: the NBA plays nightly, so an
    unfiltered read accumulates dead slates several times faster. The cutoff is
    nba.board.slate_date(), the SAME function the scanner uses to decide which
    slate it is writing, so the read and the write cannot drift apart.
    """
    from src import database
    not_before = None
    try:
        from nba import board as _b
        not_before = str(_b.slate_date())
    except Exception as exc:  # noqa: BLE001 — Rule 2
        logger.warning("nba board slate cutoff unavailable: %s", exc)
    return {"rows": database.nba_board(book=book, slate_date=slate_date,
                                       not_before=not_before),
            "ready": database.is_ready()}


# ── HIT RATES (operator, 2026-11-03) ─────────────────────────────────────────
# How often a player cleared TONIGHT's line over his recent games, with a
# matchup grade beside it — the "Props Today" list, the player graph and its
# filter bar (src/hitrate.py; nba/hitrate.py, nfl/hitrate.py). NBA and NFL
# read the boards the bot published; tennis covers Aces, Total Games and
# Double Faults off the live market. Read-only and cached; a member route
# (the gate's default class); never raises — an empty answer says why.
@app.get("/api/hitrate")
async def hitrate_player(sport: str = "nba", player: str = "", prop: str = "",
                         line: float = None, n: int = 10, opponent: str = "",
                         position: str = "", player_id: str = "", opponent_id: str = "",
                         tour: str = "", surface: str = ""):
    """One player's prop against a line: every game we hold, newest first
    ({date, label, opponent, value, hit, ...} plus minutes, snap share or
    surface for the filters), the L{n} strip and count, season_avg,
    graph_avg (the L{n} average), the matchup grade and the opponent's
    defensive context chips."""
    loop = asyncio.get_event_loop()
    try:
        from src import hitrate as _hr
        return await asyncio.wait_for(loop.run_in_executor(None, lambda: _hr.player(
            sport, player, prop, line, n, opponent, position, player_id, opponent_id,
            tour, surface)), timeout=120.0)
    except Exception as exc:  # noqa: BLE001 — Rule 2: never raise at the edge
        logger.warning("hitrate %s %s %s failed: %s", sport, player, prop, exc)
        return {"sport": sport, "player": player, "prop": prop, "line": line, "games": [],
                "strip": [], "hit": None, "n": 0, "season_avg": None, "graph_avg": None,
                "ready": False, "reason": "unavailable"}


@app.get("/api/hitrate/board")
async def hitrate_board(sport: str = "nba", book: str = "prizepicks", n: int = 10,
                        prop: str = ""):
    """Tonight's board for one sport and book, every line with its L{n} strip,
    hit count, averages and matchup grade — one request for the whole list."""
    loop = asyncio.get_event_loop()
    try:
        from src import hitrate as _hr
        return await asyncio.wait_for(loop.run_in_executor(
            None, lambda: _hr.board(sport, book, n, prop)), timeout=150.0)
    except Exception as exc:  # noqa: BLE001 — Rule 2: never raise at the edge
        logger.warning("hitrate board %s %s failed: %s", sport, book, exc)
        return {"sport": sport, "book": book, "n": n, "rows": [], "props": [],
                "ready": False, "reason": "unavailable"}


@app.get("/api/nfl/results/pending")
async def nfl_results_pending():
    from src import database
    return {"pending": database.nfl_pending()}


@app.post("/api/nfl/results/update")
async def nfl_results_update(payload: dict = Body(...)):
    from src import database
    ok = database.nfl_update_result(payload.get("pick_id"),
                                    payload.get("result"),
                                    payload.get("value"))
    return {"ok": ok}


@app.get("/api/nfl/results/record")
async def nfl_results_record(slate_date: str = None, book: str = None,
                             since_days: int = None):
    """Every NFL pick, for the recap. Read-only."""
    from src import database
    return {"picks": database.nfl_picks(slate_date=slate_date, book=book,
                                        since_days=since_days),
            "ready": database.is_ready()}


@app.get("/api/results/health")
async def results_health():
    """Diagnostic: is the results DB connected? (does not expose the URL)."""
    from src import database
    return {"ready": database.is_ready(),
            "database_url_present": bool(database.DATABASE_URL)}


def _strip_breakdowns(node):
    """Drop `confidence_breakdown` from every pick, at any nesting depth.

    That field is a ~1.3KB JSON-encoded diagnostic of the confidence components,
    stored per pick. Across `picks`, `underdog.picks` and `threex_legs.picks` it
    was about 60% of a 1.09MB response — and NOTHING reads it from here. The one
    consumer, the ConfidenceBreakdown panel, takes it from /api/prop/calculate,
    which computes it live for a single prop.

    A megabyte of JSON is not just slow to download: parsing it blocks the main
    thread, which is exactly when the app is trying to animate its cards in, so
    the entrance animation gets starved of frames and lands as a freeze frame.

    Recursive because the shape nests (underdog carries its own threex_legs).
    """
    if isinstance(node, dict):
        # `signals` is the shadow-signal log (several KB per pick) and is read
        # only by the weekly evaluation, through full=1.
        return {k: _strip_breakdowns(v) for k, v in node.items()
                if k not in ("confidence_breakdown", "signals")}
    if isinstance(node, list):
        return [_strip_breakdowns(v) for v in node]
    return node


@app.get("/api/results/summary")
async def results_summary():
    """Headline record for the PUBLIC landing page. A few hundred bytes.

    The landing page was deriving these from /api/results/record, which returns
    the entire pick log — 620KB before a first-time visitor sees anything, on
    the one screen that decides whether they stay.
    """
    from src import database
    return database.public_summary()


@app.get("/api/results/record")
async def results_record(full: bool = False):
    """Full pick log plus aggregate record (W/L, win rate, avg confidence on
    winners vs losers, current streak). Public — used as a sales record.

    `full=1` restores the per-pick confidence_breakdown for any offline consumer
    that wants it. The default is lean because the app is the hot caller and
    fetches this on every cold start.
    """
    from src import database
    summary = database.record_summary()
    return summary if full else _strip_breakdowns(summary)


@app.get("/api/results/pending")
async def results_pending():
    """Picks still awaiting a result — used by the auto-resolution job."""
    from src import database
    return {"pending": database.pending_picks()}


class ObserveLineRequest(BaseModel):
    player: str
    prop_type: str
    line: float


@app.post("/api/results/observe-line")
async def results_observe_line(req: ObserveLineRequest):
    """Record the line currently showing for a pending pick (closing line value).

    Not admin-gated: it writes ONE float onto a PENDING row and cannot change a
    result, a record, or anything a subscriber sees. The line monitor calls it
    every 30 minutes for every open pick, so a token would be one more secret in
    the bot for no protection — the worst an attacker achieves is a wrong CLV
    number in our own diagnostics.
    """
    from src import database
    n = database.observe_closing_line(req.player, req.prop_type, req.line)
    return {"ok": True, "updated": n}


@app.get("/api/results/audit")
async def results_audit():
    """Read-only record-integrity forensic: EVERY pick row INCLUDING those
    excluded_from_record (which record_summary hides), with compact status fields.
    Lets an auditor reconcile excluded vs graded vs needs-review and detect any
    ID gaps that correspond to DELETED (vanished) rows rather than excluded ones.
    No writes."""
    from src import database
    picks = database.all_picks()
    return {
        "total": len(picks),
        "picks": [{
            "id": p.get("id"), "player": p.get("player"),
            "opponent": p.get("opponent"), "prop_type": p.get("prop_type"),
            "result": p.get("result"),
            "excluded": int(p.get("excluded_from_record") or 0),
            "group": p.get("pick_group"),
            "generated_at": p.get("generated_at"), "resolved_at": p.get("resolved_at"),
        } for p in picks],
    }


@app.post("/api/results/update")
async def results_update(req: ResultUpdateRequest):
    """Set a pick's result (manual admin override or the auto-resolver)."""
    from src import database
    ok = database.update_result(req.id, req.result, req.value)
    return {"ok": ok}


def _require_admin(req: Request) -> None:
    """Shared secret for the destructive admin routes.

    Read from the X-Admin-Token HEADER, never a query parameter — query strings
    land in server logs, browser history and Referer headers, and a secret that
    leaks into any of those is a free key to the route.

    FAILS CLOSED. With ADMIN_TOKEN unset the route is DISABLED rather than open,
    the same rule /api/billing/subscribers already follows: an admin route whose
    guard silently turns itself off when the env var is missing is exactly as
    dangerous as having no guard, and a missing secret is far more likely than a
    wrong one. Compared with compare_digest so a wrong token cannot be recovered
    a byte at a time from response timing.
    """
    import hmac
    expected = os.getenv("ADMIN_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=503,
                            detail="admin routes disabled (ADMIN_TOKEN unset)")
    supplied = req.headers.get("x-admin-token", "")
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="admin token required")


@app.delete("/api/results/{pick_id}")
async def results_delete(req: Request, pick_id: int):
    """Delete a pick row (admin cleanup).

    THIS WAS UNAUTHENTICATED. Anyone who knew the URL could permanently delete
    graded picks one integer at a time — the rows the published record and the
    recaps are computed from, with no undo and no audit trail of who did it.
    Nothing calls it: not the bot, not the frontend (which only ever GETs
    /api/results/record and /summary), so requiring a token breaks no caller.
    """
    _require_admin(req)
    from src import database
    logger.warning("RESULTS_DELETE | pick_id=%s | authorised admin delete", pick_id)
    return {"ok": database.delete_pick(pick_id)}


class ExcludeRequest(BaseModel):
    ids: list[int]
    excluded: bool = True


@app.post("/api/results/exclude")
async def results_exclude(http_req: Request, req: ExcludeRequest):
    """Flag (or unflag) pick rows as excluded_from_record — superseded / duplicate
    picks kept in the DB for audit but removed from the public record + recaps.

    Admin-gated for the same reason as the delete above: this rewrites the
    PUBLISHED record by hiding rows from it, so leaving it open let anyone move
    the advertised win rate. No caller uses it (the bot's grader only touches
    /api/results/log, /update and /resolve), so the token breaks nothing.
    """
    _require_admin(http_req)
    from src import database
    logger.warning("RESULTS_EXCLUDE | ids=%s excluded=%s | authorised admin edit",
                   req.ids, req.excluded)
    return {"updated": database.set_excluded(req.ids, req.excluded)}


class SlateRequest(BaseModel):
    ids: list[int]
    slate_date: str | None = None     # YYYY-MM-DD; null puts the noon rule back


@app.post("/api/results/slate")
async def results_slate(http_req: Request, req: SlateRequest):
    """Move tennis picks onto another day's RECAP (or back), keeping them in the
    record (operator 2026-11-04: the 11/3 22:00 board's Thursday plays — the ⭐
    slip Shubladze + Tjen, and Eala — recap with 11/5). The bot's recaps and
    the website's Picks tab read the date; posting guards keep the board's own
    card, so a moved pick never makes a card look posted. Admin-gated: it
    changes how the published record is grouped. Nothing is deleted."""
    _require_admin(http_req)
    from src import database
    if req.slate_date is not None:
        try:
            datetime.date.fromisoformat(req.slate_date)
        except ValueError:
            raise HTTPException(status_code=400, detail="slate_date must be YYYY-MM-DD or null")
    logger.warning("RESULTS_SLATE | ids=%s slate_date=%s | authorised admin edit",
                   req.ids, req.slate_date)
    return {"updated": database.set_slate_override(req.ids, req.slate_date)}


@app.post("/api/nba/results/exclude")
async def nba_results_exclude(http_req: Request, req: ExcludeRequest):
    """The NBA twin of /api/results/exclude, against nba_picks: test or
    superseded plays leave the record, the recap and the grader, and stay in
    the table for audit. Admin-gated for the same reason — it rewrites the
    published record. First used 2026-10-06 for four test picks posted before
    the season (operator: "they need to be removed and not tracked")."""
    _require_admin(http_req)
    from src import database
    logger.warning("NBA_RESULTS_EXCLUDE | ids=%s excluded=%s | authorised admin edit",
                   req.ids, req.excluded)
    return {"updated": database.nba_set_excluded(req.ids, req.excluded)}


class SetLineRequest(BaseModel):
    id: int
    line: float | None = None
    original_line: float | None = None


@app.post("/api/results/setline")
async def results_setline(http_req: Request, req: SetLineRequest):
    """Correct a pick's line / original_line when it moved between post and log.

    Admin-gated: rewriting the line a pick was graded against silently changes
    whether it won. Unused by the bot and the frontend, so nothing breaks.
    """
    _require_admin(http_req)
    from src import database
    logger.warning("RESULTS_SETLINE | id=%s line=%s original=%s | authorised admin edit",
                   req.id, req.line, req.original_line)
    return {"ok": database.set_line(req.id, req.line, req.original_line)}


class ResolveRequest(BaseModel):
    player: str
    opponent: str = ""
    prop_type: str
    line: float
    lean: str
    # The pick's own timestamp — ties the grade to a match played after it
    # (FREEZE_LOG 25). Optional so an older bot still grades as before.
    generated_at: Optional[str] = None
    # "prizepicks" | "underdog" — the book's own retirement rules (FREEZE_LOG 28).
    book: Optional[str] = None


# ── THE RESOLVE BUDGET ───────────────────────────────────────────────────────
# 90 seconds was smaller than the work this endpoint asks for, and on
# 2026-10-02 that took out grading entirely: all 13 pending picks came back
# NEEDS REVIEW / "resolver error", every call timing out at 90.1s, and nothing
# on the 10/02 card graded. resolve_pick's cache-first read (see features.py)
# fixes the normal case; this gives the fallback refetch of a player's career
# history room to finish instead of being cut off and retried forever.
#
# Nothing waits on this interactively — it is called by the bot's resolver loop
# every two hours, so a slow grade costs nothing a fast wrong answer does not
# cost more. discord-bot/results_tracker.RESOLVE_TIMEOUT must stay ABOVE it, or
# the client gives up first and the server's work is thrown away.
RESOLVE_TIMEOUT_S = float(os.getenv("RESOLVE_TIMEOUT_S", "240") or "240")


@app.post("/api/results/resolve")
async def results_resolve(req: ResolveRequest):
    """Auto-resolve a pending pick from Sofascore's completed-match stats.
    Returns {result: W/L/NEEDS REVIEW, value, ...}. Used by the 11pm job."""
    from src import features
    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(loop.run_in_executor(
            None, features.resolve_pick, req.player, req.opponent,
            req.prop_type, req.line, req.lean, req.generated_at, req.book), timeout=RESOLVE_TIMEOUT_S)
    except asyncio.TimeoutError:
        # Named separately because it is the one failure that says nothing about
        # the pick: the grade may well have been computable with more time, and
        # a generic "resolver error" hid that for a whole day.
        logger.error("resolve TIMED OUT after %.0fs | %s vs %s | %s %s %s",
                     RESOLVE_TIMEOUT_S, req.player, req.opponent,
                     req.prop_type, req.lean, req.line)
        return {"result": "NEEDS REVIEW", "reason": "resolver timeout"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("resolve endpoint error: %s", exc)
        return {"result": "NEEDS REVIEW", "reason": "resolver error"}


# ════════════════════════════════════════════════════════════════════════════
# Features 4-7 — slate, form, history, court report (read-only, isolated)
# ════════════════════════════════════════════════════════════════════════════
@app.get("/api/slate/today")
async def slate_today():
    """Feature 4 — today's ATP/WTA singles with tournament, surface, CPI."""
    from src import features
    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(
            loop.run_in_executor(None, features.get_slate, ""), timeout=70.0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("slate endpoint error: %s", exc)
        return {"available": False, "atp": [], "wta": [], "count": 0}


@app.get("/api/player/form")
async def player_form(player_id: str = "", tour: str = "ATP"):
    """Feature 5 — last-15 form, streak, last-10 results, last5-vs-prev5 trend."""
    if not player_id:
        return {}
    from src import features
    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(
            loop.run_in_executor(None, features.get_form, player_id, tour), timeout=60.0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("form endpoint error: %s", exc)
        return {}


@app.get("/api/player/streak")
async def player_streak(player_id: str = "", tour: str = "ATP"):
    """Feature 5 — lightweight streak only (for the midnight board scan)."""
    if not player_id:
        return {}
    from src import features
    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(
            loop.run_in_executor(None, features.streak_only, player_id, tour), timeout=60.0)
    except Exception:  # noqa: BLE001
        return {}


@app.get("/api/history")
async def history(player_id: str = "", tour: str = "ATP", prop: str = "",
                  surface: str = "", line: float = 0.0):
    """Feature 6 — over/under counts vs line for a prop on a surface."""
    if not player_id or not prop:
        return {}
    from src import features
    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(loop.run_in_executor(
            None, features.get_history, player_id, tour, prop, surface, line), timeout=60.0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("history endpoint error: %s", exc)
        return {}


@app.get("/")
async def root():
    return {"status": "ok", "service": "Baseline Tennis API"}


@app.get("/health")
async def health():
    from datetime import datetime
    return {"status": "ok", "timestamp": datetime.utcnow().isoformat() + "Z"}


@app.get("/api/cache/clear")
async def cache_clear():
    """
    Flush all Sofascore player data from the in-process session_state cache.
    Clears ss_surface_v6_*, ss_events_v2_*, and ss_stats_* keys.
    After clearing, the next player request will trigger a fresh Sofascore fetch.
    """
    ss = _st_mock.session_state
    cleared_keys = [k for k in list(ss.keys()) if k.startswith(("ss_", "ss_stats_"))]
    for k in cleared_keys:
        del ss[k]
    logger.info("CACHE_CLEARED | removed %d keys", len(cleared_keys))
    return {
        "status": "cleared",
        "keys_removed": len(cleared_keys),
        "keys": cleared_keys,
    }


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class SearchRequest(BaseModel):
    query: str
    tour: str = "ATP"


class PlayerStatsRequest(BaseModel):
    player_id: str
    player_name: str = ""
    tour: str = "ATP"


class PropRequest(BaseModel):
    player_id: str
    opponent_id: str
    player_name: str = ""
    opponent_name: str = ""
    tour: str = "ATP"
    surface: str = "Hard"
    court: str = ""
    prop_type: str = "Aces"
    prop_line: float = 0.0
    # Optional: client may send rankings to improve win-prob estimation
    player_rank: Optional[int] = None
    opponent_rank: Optional[int] = None
    # ATP Grand Slam qualifying rounds are best-of-3 (main draw is best-of-5).
    # Only meaningful for ATP Grand Slam courts; ignored otherwise.
    qualifying: bool = False
    # Explicit indoor override. None = work it out from the court name, which is
    # all there was before and which cannot answer for a competition with no
    # venue in its name. Davis Cup is the case in point: the tie's surface and
    # whether it is roofed come from the tie feed, not from "Davis Cup Single
    # Matches". True/False here wins over the name lookup.
    indoor: Optional[bool] = None
    # Optional GAME SPREAD (games handicap) from the selected player's perspective:
    # -4.5 = laying 4.5 games, +4.5 = receiving. When set, the response carries
    # spread_p_cover / spread_margin_proj / spread_scenarios, computed off the same
    # scenario mixture as the set + match outcomes. Ignored when None.
    spread: Optional[float] = None
    # Optional scheduled start (unix seconds) from the board row. Read ONLY by
    # the shadow signal layer (FREEZE_LOG 17: weather, fatigue) when the
    # moneyline read has no start time; nothing a member sees uses it.
    start_timestamp: Optional[float] = None
    # A BOARD pricing (the bot's evaluation and the website board pricer), as
    # opposed to a what-if on the Projections tab: recorded and graded so the
    # bias correction is measured on every priced play (FREEZE_LOG 29).
    priced_play: bool = False
    # The bot's FanDuel pass (FREEZE_LOG 81): when true the response carries
    # `book_markets` — the moneyline, To Win At Least 1 Set and game spread on
    # this match, priced on its scenario probabilities and recorded in the book
    # log (src/book_plays). A request without it is untouched.
    book_markets: bool = False
    # ADMIN DIAGNOSTIC ONLY — when true the response carries `component_trace`,
    # every step of the calculation chain in order with its inputs, its own value
    # and the running result. Opt-in and off by default: no bot or frontend caller
    # sets it, so it can never reach a member-facing post. Permanent
    # instrumentation — future "is the projection right?" audits call this instead
    # of doing log archaeology.
    debug: bool = False


class H2HRequest(BaseModel):
    player1_id: str
    player2_id: str
    tour: str = "ATP"
    surface: Optional[str] = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _safe_matches(matches: list) -> list:
    """Strip non-JSON-serialisable values from match dicts."""
    safe = []
    for m in matches:
        safe.append({
            k: v for k, v in m.items()
            if isinstance(v, (str, int, float, bool, type(None)))
        })
    return safe


def _resolve_lean(proj: float, line: float, model_lean: str) -> str:
    if line > 0:
        if proj == line:
            return "UNDER"
        return "OVER" if proj > line else "UNDER"
    if model_lean in ("OVER", "UNDER"):
        return model_lean
    return "UNDER"


# Off by default — see the call site for the measurement. 1 restores it.
_EDGE_CAP_ENABLED = (os.getenv("EDGE_CAP_ENABLED", "0") or "0").strip().lower() in (
    "1", "true", "yes", "on")

# The retired A1 lopsided BP guard. Shares the name used in props.py so one
# env var controls both copies. 1 restores it.
_BP_LOPSIDED_GUARD_MAIN = (os.getenv("BP_LOPSIDED_GUARD", "0") or "0").strip().lower() in (
    "1", "true", "yes", "on")


def _edge_cap(confidence: int, proj: float, line: float) -> int:
    if line <= 0 or proj <= 0:
        return confidence
    edge_pct = abs(proj - line) / line * 100
    cap = 50 if edge_pct < 5 else 65 if edge_pct < 10 else 80 if edge_pct < 15 else 95
    return min(confidence, cap)


def _build_explanation(req: PropRequest, result: dict, lean: str,
                       proj: float, line: float, cpr: int,
                       sackmann_weight: float = 0.0,
                       sackmann_matches: int = 0,
                       ta_ss_matches: int = 0) -> str:
    parts = []
    pt = req.prop_type

    if pt == "Aces":
        sup = result.get("suppression_factor", 1.0)
        cf  = result.get("cpr_factor", 1.0)
        hf  = result.get("hand_factor", 1.0) or 1.0
        ag  = result.get("ace_against_factor", 1.0) or 1.0
        ph  = result.get("player_hand") or ""
        oh  = result.get("opp_hand") or ""
        hand_note = ""
        if ph and oh and ph != oh:
            direction = "reduces" if hf < 1.0 else "boosts"
            hand_note = f" Handedness ({ph} vs {oh}) {direction} ace projection times {hf:.2f}."
        parts.append(
            f"Surface CPR {cpr} applies times {cf:.2f} court-speed factor."
            f" Opponent return suppression times {sup:.2f}."
            f" Opponent ace-against factor times {ag:.2f}.{hand_note}"
        )
    elif pt == "Double Faults":
        pf = result.get("pressure_factor", 1.0)
        parts.append(
            f"Opponent return aggression factor times {pf:.2f} --"
            f" {'increases' if pf > 1 else 'reduces'} second-serve pressure."
        )
    elif pt == "Total Games":
        env = ENVIRONMENT_LABELS.get(result.get("environment", "STANDARD"), "Standard")
        gps = result.get("games_per_set", 0)
        sets = result.get("expected_sets", 2.3)
        ch   = result.get("combined_hold", 72)
        parts.append(
            f"{env} -- combined hold {ch:.0f}% gives {gps:.1f} games/set "
            f"over {sets:.1f} expected sets."
        )
    elif pt == "Break Points Won":
        env   = ENVIRONMENT_LABELS.get(result.get("environment", "STANDARD"), "Standard")
        conv  = result.get("conv_rate_pct") or 0
        faced = result.get("opp_bp_faced") or 0
        base  = result.get("base_proj") or (conv / 100) * faced
        ta_src = result.get("conv_rate_source", "")
        src_note = f" ({ta_src} data)" if ta_src else ""
        tour_avg_note = (
            " Opponent BP-faced data thin -- tour average used as baseline."
            if result.get("used_opp_tour_avg") else ""
        )
        parts.append(
            f"{env} -- {conv:.0f}% conversion rate times {faced:.1f} BPs opponent faces/match"
            f" = {base:.1f} base.{src_note}{tour_avg_note}"
        )
        # Opportunity scaling note — only shown when multiplier is meaningful (>5%)
        opp_mult = result.get("opp_scaling_factor", 1.0) or 1.0
        ret_factor = result.get("returner_factor", 1.0) or 1.0
        if opp_mult > 1.05:
            pct = round((opp_mult - 1.0) * 100)
            parts.append(f"Break-opportunity feedback adds {pct}% more chances.")
        if ret_factor > 1.03:
            pct = round((ret_factor - 1.0) * 100)
            parts.append(f"Return dominance creates {pct}% additional BP opportunities.")
        elif ret_factor < 0.97:
            pct = round((1.0 - ret_factor) * 100)
            parts.append(f"Return position reduces BP opportunities by {pct}%.")
        cpr_adj = result.get("cpr_adj_pct", 0)
        if cpr_adj:
            sign = "+" if cpr_adj >= 0 else ""
            parts.append(f"Surface CPR {cpr} applies {sign}{cpr_adj:.1f}%.")

    # Sackmann historical supplement note
    if sackmann_weight > 0.05 and sackmann_matches > 0:
        pct = round(sackmann_weight * 100)
        parts.append(
            f"Stats blended with {sackmann_matches}-match historical baseline "
            f"(2015-2020, {pct}% weight) to supplement recent data."
        )

    # NEW SIGNALS — indoor (1), H2H psychological edge (2), tiebreak rate (3).
    for _sig_key in ("_indoor_note", "_h2h_psych_note", "_tiebreak_note"):
        if result.get(_sig_key):
            parts.append(result[_sig_key])

    if line > 0:
        edge = proj - line
        sign = "+" if edge >= 0 else ""
        parts.append(
            f"Model projects {proj:.1f} vs book line {line:.1f} "
            f"(edge {sign}{edge:.1f}) -- {lean}."
        )

    return " ".join(parts)


# ---------------------------------------------------------------------------
# GET /api/search  -- GET avoids CORS preflight entirely
# POST /api/search -- kept for backwards compat
# ---------------------------------------------------------------------------
_SEARCH_UNAVAILABLE = JSONResponse(
    status_code=503,
    content={
        "error":   "data_source_unavailable",
        "message": "Unable to reach player database — try again in a few minutes",
    },
)


@app.get("/api/search/debug")
async def search_debug(q: str = "sinner"):
    """Raw Sofascore response — for diagnosing search filter issues."""
    from src.api.sofascore_client import _get, BASE_URL, SEARCH_BASE_URL, HEADERS
    loop = asyncio.get_event_loop()
    def _raw():
        www = _get(f"{BASE_URL}/search/all", {"q": q})
        api = _get(f"{SEARCH_BASE_URL}/search/all", {"q": q})
        www_items = www.get("results", [])
        api_items = api.get("results", [])
        return {
            "query": q,
            "www_count": len(www_items),
            "api_count": len(api_items),
            "www_first5": [
                {
                    "name":    (i.get("entity") or {}).get("name"),
                    "type":    (i.get("entity") or {}).get("type"),
                    "sport":   ((i.get("entity") or {}).get("sport") or {}).get("name"),
                    "sport_id":((i.get("entity") or {}).get("sport") or {}).get("id"),
                    "gender":  (i.get("entity") or {}).get("gender"),
                    "ranking": (i.get("entity") or {}).get("ranking"),
                    "country": (i.get("entity") or {}).get("country"),
                }
                for i in www_items[:5]
            ],
            "api_first5": [
                {
                    "name":    (i.get("entity") or {}).get("name"),
                    "type":    (i.get("entity") or {}).get("type"),
                    "sport":   ((i.get("entity") or {}).get("sport") or {}).get("name"),
                    "sport_id":((i.get("entity") or {}).get("sport") or {}).get("id"),
                    "gender":  (i.get("entity") or {}).get("gender"),
                    "ranking": (i.get("entity") or {}).get("ranking"),
                }
                for i in api_items[:5]
            ],
        }
    result = await loop.run_in_executor(None, _raw)
    return result


@app.get("/api/proxy/health")
async def proxy_health():
    """Test every Decodo port against the proxy's OWN ip-check endpoint
    (no Sofascore involved). Isolates a proxy account/credential failure
    (all ports fail to tunnel) from a Sofascore-side block (tunnel ok,
    Sofascore 403s)."""
    from src.api.sofascore_client import (
        _PROXY_PORTS, _PROXY_HOST, _PROXY_USER, _PROXY_PASS, _proxy_url,
    )
    loop = asyncio.get_event_loop()
    def _check():
        from curl_cffi import requests as cf
        out = []
        for port in _PROXY_PORTS:
            pu = _proxy_url(port)
            try:
                s = cf.Session(impersonate="chrome124")
                s.proxies = {"http": pu, "https": pu}
                r = s.get("https://ip.decodo.com/json", timeout=8)
                ip = ""
                try:
                    j = r.json()
                    ip = (j.get("proxy") or {}).get("ip") or j.get("ip") or ""
                except Exception:
                    pass
                out.append({"port": port, "status": r.status_code, "ext_ip": ip})
            except Exception as e:
                out.append({"port": port, "status": None, "error": f"{type(e).__name__}: {str(e)[:120]}"})
        return out
    results = await loop.run_in_executor(None, _check)
    return {
        "proxy_host": _PROXY_HOST,
        "username_set": bool(_PROXY_USER),
        "password_set": bool(_PROXY_PASS),
        "ports_tested": len(_PROXY_PORTS),
        "ports_ok": sum(1 for r in results if r.get("status") == 200),
        "results": results,
    }


@app.get("/api/player/next-match")
async def player_next_match(player_id: str = "", tour: str = "ATP"):
    """The player's next scheduled match (tournament + surface + opponent)."""
    if not player_id:
        return {}
    loop = asyncio.get_event_loop()
    try:
        return await asyncio.wait_for(
            loop.run_in_executor(None, get_player_next_match, player_id, tour),
            timeout=20.0,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("next-match endpoint error pid=%s: %s", player_id, e)
        return {}


@app.get("/api/proxy/usage")
async def proxy_usage():
    """Live proxy-vs-cache counts for the current day (STEP 7)."""
    from src.api.sofascore_client import proxy_usage_stats
    return proxy_usage_stats()


@app.get("/api/proxy/session-test")
async def proxy_session_test():
    """Proof that the Decodo sticky-session username format works (sticky +
    rotation + Sofascore 200) before switching the main path over."""
    from src.api.sofascore_client import run_session_format_test
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, run_session_format_test)


@app.get("/api/search/probe")
async def search_probe(q: str = "alcaraz"):
    """Raw HTTP status + body snippet from Sofascore — distinguishes a 403
    block / 407 proxy-auth failure from a genuine empty 200 response."""
    from src.api.sofascore_client import probe_request, BASE_URL, SEARCH_BASE_URL
    loop = asyncio.get_event_loop()
    def _probe():
        return {
            "query": q,
            "www": probe_request(f"{BASE_URL}/search/all", {"q": q}),
            "api": probe_request(f"{SEARCH_BASE_URL}/search/all", {"q": q}),
        }
    return await loop.run_in_executor(None, _probe)


@app.get("/api/search")
async def search_get(query: str = "", tour: str = "ATP", fast: bool = False):
    """`fast=1` is the Discord-autocomplete path — see search_players. It fails
    out of a blocked fetch immediately instead of rotating ports for ~19s, which
    is the only way to answer inside Discord's 3-second autocomplete budget."""
    q = query.strip()
    if len(q) < 3:
        return []
    t0 = time.time()
    loop = asyncio.get_event_loop()
    try:
        # search_players calls blocking requests.get() — must run in executor
        # so it never blocks the event loop and starves other endpoints.
        result = await asyncio.wait_for(
            loop.run_in_executor(None, search_players, q, tour, fast),
            timeout=60.0,
        )
        elapsed = time.time() - t0
        logger.info("SEARCH | q=%r tour=%s t=%.2fs results=%d", q, tour, elapsed, len(result or []))
        return result or []
    except asyncio.TimeoutError:
        logger.warning("SEARCH TIMEOUT | q=%r tour=%s after 60s", q, tour)
        return []
    except SofascoreBlockedError as e:
        logger.error("SEARCH BLOCKED | q=%r tour=%s: %s", q, tour, e)
        return _SEARCH_UNAVAILABLE
    except Exception as e:
        logger.error("SEARCH ERROR | q=%r tour=%s err=%s", q, tour, e)
        return []

@app.post("/api/search")
async def search_post(req: SearchRequest):
    q = req.query.strip()
    if len(q) < 3:
        return []
    t0 = time.time()
    loop = asyncio.get_event_loop()
    try:
        result = await asyncio.wait_for(
            loop.run_in_executor(None, search_players, q, req.tour),
            timeout=60.0,
        )
        elapsed = time.time() - t0
        logger.info("SEARCH | q=%r tour=%s t=%.2fs results=%d", q, req.tour, elapsed, len(result or []))
        return result or []
    except asyncio.TimeoutError:
        logger.warning("SEARCH TIMEOUT | q=%r tour=%s after 60s", q, req.tour)
        return []
    except SofascoreBlockedError as e:
        logger.error("SEARCH BLOCKED | q=%r tour=%s: %s", q, req.tour, e)
        return _SEARCH_UNAVAILABLE
    except Exception as e:
        logger.error("SEARCH ERROR | q=%r tour=%s err=%s", q, req.tour, e)
        return []


# ---------------------------------------------------------------------------
# POST /api/player/stats
# ---------------------------------------------------------------------------
@app.post("/api/player/stats")
async def player_stats(req: PlayerStatsRequest):
    try:
        _loop2 = asyncio.get_event_loop()

        # Fetch Sofascore stats and Tennis Abstract CONCURRENTLY (was sequential,
        # which made a cold /player ~17s Sofascore + up to 30s TA = ~33s+ and blew
        # the bot timeout). Now cold ~= max(Sofascore, TA); TA capped at 12s.
        async def _ta_safe():
            if not req.player_name:
                return None
            try:
                return await asyncio.wait_for(
                    get_player_ta_stats(req.player_name, req.tour), timeout=12.0
                )
            except Exception as e:  # noqa: BLE001
                logger.warning("TA fetch failed for stats endpoint: %s", e)
                return None

        data, ta_data = await asyncio.gather(
            _loop2.run_in_executor(None, get_player_stats_by_surface, req.player_id, req.tour),
            _ta_safe(),
        )
        all_stats = data.get("All", {}) or {}
        archetype = classify_archetype(all_stats, req.tour)

        # Tournament titles (finals won) — reuses the event cache just warmed
        # above, so it's cheap. Isolated: failure just omits the section.
        try:
            from src.api.sofascore_client import get_player_titles
            titles = await _loop2.run_in_executor(
                None, get_player_titles, req.player_id, req.tour)
        except Exception as _te:  # noqa: BLE001
            logger.warning("titles fetch failed: %s", _te)
            titles = {}

        return {
            "titles": titles,
            "All":   data.get("All", {}),
            "Hard":  data.get("Hard", {}),
            "Clay":  data.get("Clay", {}),
            "Grass": data.get("Grass", {}),
            "form":  data.get("form", []),
            "archetype": archetype,
            "all_matches":   _safe_matches(data.get("all_matches", [])),
            "Hard_matches":  _safe_matches(data.get("Hard_matches", [])),
            "Clay_matches":  _safe_matches(data.get("Clay_matches", [])),
            "Grass_matches": _safe_matches(data.get("Grass_matches", [])),
            "ta_stats":      ta_data,
        }
    except Exception as e:
        logger.error("player/stats error: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
_BP_WARM_TASKS: set = set()   # strong refs to background cache-warming fetches


_BP_WARM_MAX_PER_REQUEST = 15   # cap background warm-ups queued per request


async def _bp_quality_adjusted_generated(surface_matches, surface, tour, budget=None):
    """Quality-of-server-adjusted BP generated. Weight each surface match's
    break-points-generated by the OPPONENT's surface hold (service games won %):
    >80% → 1.3 (harder chances, more meaningful), <65% → 0.7 (weak server), else
    1.0. Unresolved opponents take the neutral 1.0 weight.
    Returns (qadj_per_match, raw_per_match, resolved, total).

    CACHE-ONLY. This computation reads ONLY already-cached opponent holds. It
    never awaits a fetch, so its result is a pure function of cache state — not
    of how many network calls happened to land inside a timeout.

    Why: this used to await misses under an 8-second budget and take whatever
    resolved in time. That made the projection depend on fetch timing — the same
    class of defect as the stat-rich count drift. Measured: bp_generated_quality_adj
    read 8.5455 on a cold run and 8.5806 warm, moving a BP projection 6.1 -> 6.0
    between consecutive runs.

    Why not resolve-all (drop the budget and await everything): the POD scan makes
    ~130 of these, each fanning out opponent-hold fetches. Unbounded on a cold
    cache that is precisely the burst that exhausted the Decodo proxy and drew a
    Cloudflare ban on 2026-07-14. Determinism must not be bought with an outage.

    The rule this follows, established by the stat-rich fix: A NETWORK RACE NEVER
    DECIDES A NUMBER. A fetch may improve tomorrow's number by warming the cache;
    it can never change today's mid-computation.

    Misses are still queued for background warming, so the adjustment converges
    over days. `budget` is retained as an accepted-and-ignored kwarg for callers.
    """
    pairs = [
        (m.get("opponent_id"), m.get("return_bp_opportunities"))
        for m in (surface_matches or [])
        if m.get("opponent_id") and m.get("return_bp_opportunities") is not None
    ]
    raw_vals = [bg for _, bg in pairs]
    raw_avg = round(sum(raw_vals) / len(raw_vals), 4) if raw_vals else None
    if not pairs:
        return None, raw_avg, 0, 0

    uniq = list({oid for oid, _ in pairs})
    holds, misses = {}, []
    for oid in uniq:
        h = peek_surface_hold(oid, surface)
        (holds.__setitem__(oid, h) if h is not None else misses.append(oid))

    if misses:
        # Queue background warming and MOVE ON — the result of these fetches is
        # deliberately NOT read into this computation, no matter how fast they
        # land. They exist only to make the NEXT run's cache better. Capped per
        # request to bound proxy load; concurrency kept low for the same reason.
        loop = asyncio.get_event_loop()
        sem = asyncio.Semaphore(3)

        async def _warm(oid):
            async with sem:
                try:
                    await loop.run_in_executor(
                        None, get_player_surface_hold, str(oid), surface, tour)
                except Exception:  # noqa: BLE001 — warming must never break a request
                    pass

        # A strong reference is required — asyncio only holds a weak ref, so
        # without _BP_WARM_TASKS the loop could GC these mid-flight and the cache
        # would never warm.
        for oid in misses[:_BP_WARM_MAX_PER_REQUEST]:
            t = asyncio.create_task(_warm(oid))
            _BP_WARM_TASKS.add(t)
            t.add_done_callback(_BP_WARM_TASKS.discard)

    num = den = 0.0
    for oid, bg in pairs:
        h = holds.get(oid)
        # TOUR-RELATIVE CUT-OFFS (FREEZE_LOG 28): 80/65 are the ATP average hold
        # and 15 below it. On the WTA (average 68) nearly every opponent sat under
        # 65 and read as a "weak server". The same offsets from each tour's own
        # average: ATP 80/65, WTA 68/53.
        _ref = _BP_TOUR_HOLD_REF.get(str(tour or "ATP").upper(), 80.0)
        w = 1.3 if (h is not None and h > _ref) else \
            0.7 if (h is not None and h < _ref - 15.0) else 1.0
        num += w * bg
        den += w
    qadj = round(num / den, 4) if den > 0 else raw_avg
    # Resolved fraction is the convergence metric: it should climb toward 1.0 over
    # days as background warming fills the cache. A persistently low fraction
    # means the adjustment is running mostly on neutral weights and is barely
    # adjusting anything — which should be VISIBLE, not silent.
    _frac = (len(holds) / len(uniq)) if uniq else 0.0
    logger.info(
        "BP_QADJ | surf=%s | opps=%d uniq_opponents=%d resolved=%d (%.0f%% of cache) "
        "| queued_for_warming=%d | raw=%.2f -> qadj=%.2f | CACHE-ONLY (no fetch awaited)",
        surface, len(pairs), len(uniq), len(holds), _frac * 100,
        min(len(misses), _BP_WARM_MAX_PER_REQUEST) if misses else 0,
        raw_avg or 0.0, qadj or 0.0,
    )
    return qadj, raw_avg, len(holds), len(uniq)


# ── Minimum-viable stat fallback (data-extraction reliability) ───────────────
# Tour-average estimates for the fundamental stats a player must always show.
# Used only as a last resort when surface + all-surface data can't produce a
# realistic value (e.g. a player with few stat-bearing matches whose Sofascore
# break-point detail is sparse, yielding a broken 0%).
_TOUR_AVG_MIN_VIABLE = {
    "ATP": {"service_games_won_pct": 80.0, "return_games_won_pct": 19.0,
            "bp_converted": 40.0, "first_serve_pct": 61.0,
            "return_bp_opportunities": 5.5},
    "WTA": {"service_games_won_pct": 67.0, "return_games_won_pct": 33.0,
            "bp_converted": 45.0, "first_serve_pct": 61.0,
            "return_bp_opportunities": 7.5},
}
# Below these a value is implausible for any professional → treat as extraction
# failure and fall back rather than display it.
_MIN_VIABLE_FLOOR = {
    "service_games_won_pct": 50.0, "return_games_won_pct": 3.0,
    "bp_converted": 8.0, "first_serve_pct": 45.0,
    "return_bp_opportunities": 0.5,
}


def _cascade_blend(surf_v, all_v, surf_n):
    """Weighted surface→all-surface blend by surface sample size (Step 3):
    10+ → 100% surface · 5-9 → 60/40 · 3-4 → 40/60 · 1-2 → 20/80 · 0 → all."""
    if surf_v is not None and surf_n >= 10:
        return surf_v
    ws = 0.6 if surf_n >= 5 else 0.4 if surf_n >= 3 else 0.2 if surf_n >= 1 else 0.0
    if surf_v is None:
        return all_v
    if all_v is None:
        return surf_v
    return ws * surf_v + (1.0 - ws) * all_v


def _fill_min_viable(s: dict, all_s: dict, surf_n: int, tour: str) -> list:
    """Cascade-blend the min-viable stats surface→all-surface, then floor to the
    tour average when still null / 0 / implausible. Mutates `s`; returns the list
    of stat keys that fell back to a tour-average estimate (for a UI indicator)."""
    total = max(int(s.get("matches_played", 0) or 0),
                int((all_s or {}).get("matches_played", 0) or 0))
    if total < 5:
        return []   # genuinely too little data — don't fabricate
    avgs = _TOUR_AVG_MIN_VIABLE.get((tour or "ATP").upper(), _TOUR_AVG_MIN_VIABLE["ATP"])
    fell_back = []
    for key, floor in _MIN_VIABLE_FLOOR.items():
        blended = _cascade_blend(s.get(key), (all_s or {}).get(key), surf_n)
        if blended is None or blended < floor:
            blended = avgs[key]
            fell_back.append(key)
        s[key] = round(blended, 2)
    return fell_back


# ── Depth hysteresis (stat-rich count noise guard) ───────────────────────────
# A player's completed match history cannot shrink, so their true stat-rich count
# on a surface is monotonically non-decreasing. Any READING that goes down is
# measurement error (a degraded/partial stats fetch), not new information.
#
# Deterministic event selection + never caching failed stat fetches (see
# sofascore_client) should make the counts reproducible on their own. This is the
# safety net for whatever residual noise survives: once a player has measured
# 15+ stat-rich matches on a surface, they KEEP deep status for that surface for
# 7 days even if a later fetch reads lower. Deep status is gained from any single
# healthy measurement and can only be lost by 7 days of persistently low reads,
# never by one bad fetch.
#
# Deliberately gates DEEP STATUS only, not the raw count — the count still feeds
# sample_size honestly; this just stops a threshold from flapping on noise.
# Underdog games-won UNDER penalty — see the application site near the lean
# resolution. Two tiers rather than a scale: the signal is directional, and a
# smooth ramp would imply a precision the affinity estimate doesn't have.
def _surf_stat_block(matches: list) -> dict:
    """win_rate / service+return games won % over a list of stat-rich match
    records. Rates are SUM/SUM (not a mean of per-match rates), so a match with
    more games carries proportionally more weight — and so a pooled multi-surface
    reference is automatically weighted by each surface's match count, which is
    what makes a 40-hard/6-grass player's reference hard-dominated."""
    if not matches:
        return {}
    wins = sum(1 for m in matches if m.get("won"))
    out = {"win_rate": round(wins / len(matches) * 100, 2)}
    for key, nf, df in (("service_games_won_pct", "service_games_won", "service_games"),
                        ("return_games_won_pct", "return_games_won", "return_games")):
        n = sum(m.get(nf) or 0 for m in matches if isinstance(m.get(nf), (int, float)))
        d = sum(m.get(df) or 0 for m in matches if isinstance(m.get(df), (int, float)))
        out[key] = round(n / d * 100, 2) if d > 0 else None
    return out


def _surface_ranking(pdata: dict, name: str) -> list:
    """Held-out affinity for EVERY surface, best to worst.

    Each surface is measured against the player's OTHER surfaces only — the
    surface being measured never appears in its own reference. One blended number
    hides the shape: 'clay is Jones's second surface at +1.2 while grass is her
    worst at -6.4' is the readable form, and it's what makes an affinity claim
    checkable rather than asserted."""
    rich = [m for m in (pdata.get("all_matches") or [])
            if m.get("surface") and isinstance(m.get("aces"), (int, float))]
    rank = []
    for surf in ("Hard", "Clay", "Grass"):
        same = [m for m in rich if m["surface"] == surf]
        held = [m for m in rich if m["surface"] != surf]
        d = {"player_name": name,
             "surface_stat_n": len(same), "heldout_stat_n": len(held)}
        d.update(_surf_stat_block(same))
        for k, v in _surf_stat_block(held).items():
            d["heldout_" + k] = v
        rank.append({"surface": surf, "affinity": surface_affinity(d),
                     "stat_n": len(same)})
    # Best first; unmeasurable surfaces sort last.
    rank.sort(key=lambda r: (r["affinity"] is None, -(r["affinity"] or 0.0)))
    return rank


UNDERDOG_AFFINITY_MIN_GAP    = 4.0    # meaningful affinity edge to the underdog
UNDERDOG_AFFINITY_STRONG_GAP = 8.0    # strong edge -> the larger penalty
UNDERDOG_UNDER_PENALTY_MIN   = 8
UNDERDOG_UNDER_PENALTY_MAX   = 12
# Weight on the scenario-mixture P(side) when forming Break Points Won
# confidence; the remainder goes to the composite data-quality score. 0.0 = pure
# composite (pre-A2 behaviour), 1.0 = pure probability (what A2 shipped, which
# crowded BP off the board). See the blend site for the measured reasoning.
BP_PROB_CONF_WEIGHT = 0.5
# Break Points Won reads the head-to-head (FREEZE_LOG 42): the meetings' level
# blended into the mixture input, and the confidence term by direction against
# tonight's line instead of +15 for existing. 0 restores the old read.
BP_H2H_ON = (os.getenv("BP_H2H_ON", "1") or "1").strip().lower() in ("1", "true", "yes", "on")
# Break Points Saved anchors its volume on the opponent's C1–C6 break base, not
# the full chain (FREEZE_LOG 28). 0 restores the full-chain anchor.
BPS_ANCHOR_BASE = (os.getenv("BPS_ANCHOR_BASE", "1") or "1").strip().lower() in ("1", "true", "yes", "on")
# Each tour's average service-games-held % — the reference the Break Points
# server-quality cut-offs are measured from (FREEZE_LOG 28). Matches
# ATP_TOUR_AVERAGES / WTA_TOUR_AVERAGES service_games_won.
_BP_TOUR_HOLD_REF = {"ATP": 80.0, "WTA": 68.0}
# Confidence subtracted when the Break Points mixture itself reads a coin flip
# (0.45 <= P(over) <= 0.55). FREEZE_LOG 23 (2026-10-17) — the same -10 Player
# Total Games Won takes in its coin-flip zone (pick_of_day
# PLAYER_TGW_KNIFE_PENALTY). 0 disables.
BP_KNIFE_PENALTY = float(os.getenv("BP_KNIFE_PENALTY", "10") or 10)
# Fantasy Score whose model and book disagree on the OUTCOME BAND — the guard's
# own "verify inputs" case — is held below the board floor (FREEZE_LOG 26).
# OFF since 2026-10-18 evening (FREEZE_LOG 31 — operator: "lines around 14 have
# a +4 edge with 55 confidence. taking an over at 14 means someone merely has to
# win the match"; "a 21 line someone can still clear in 3 sets if that player
# tends to generate a lot of aces with a low double fault count"). The cap
# labelled the line and the fair line with their NEAREST scenario MEAN and capped
# when the labels differed — so it fired between two WIN scenarios (2-0 v 2-1),
# and ignored that scenarios overlap (aces / DF move every one of them). The
# confidence it overrode is the exact mixture probability, which already counts
# every scenario that clears the line. 100 = no cap; the no-moneyline cap (70)
# and FS_CONF_CEILING (80) still apply. Set 55 or 70 to restore a cap.
FS_DIVERGENT_CONF_CAP = int(os.getenv("FS_DIVERGENT_CONF_CAP", "100") or 100)


def coin_flip_penalty(p_over) -> float:
    """Confidence taken off a mixture prop whose own P(over) is a coin flip
    (FREEZE_LOG 23, tapered in 26). Full BP_KNIFE_PENALTY within 0.02 of 0.50,
    linear to 0 at 0.07 — no cliff. Shared by Break Points Won and Player Total
    Games Won so the website, the app and Discord apply one rule."""
    if not isinstance(p_over, (int, float)) or BP_KNIFE_PENALTY <= 0:
        return 0.0
    d = abs(float(p_over) - 0.5)
    frac = max(0.0, min(1.0, (0.07 - d) / 0.05))
    return round(BP_KNIFE_PENALTY * frac, 1)


# Does the C7 momentum bonus ride into the Break Points mixture's input? Off
# since FREEZE_LOG 26 (2026-10-18): the mixture scales against the population's
# REAL breaks, which already contain break-backs. 1 restores the 8/5 behaviour.
BP_MIX_WITH_MOMENTUM = (os.getenv("BP_MIX_WITH_MOMENTUM", "0") or "0").strip().lower() in (
    "1", "true", "yes", "on")

# ── MIXTURE PROBABILITY CALIBRATION (2026-09-29) ──────────────────────────────
# The scenario-mixture props publish confidence built from P(side), and that P
# is badly overconfident. Measured across 579 graded picks:
#
#     stated P    picks   actual
#     56-62%       111    56.8%   ( -2.9 pp)
#     62-68%       184    58.7%   ( -5.5 pp)
#     68-75%       208    52.9%   (-19.0 pp)
#     75%+          74    56.8%   (-24.2 pp)
#     overall  stated 68.2%  ->  actual 56.0%
#
#     Break Points Won   70.2% -> 57.1%
#     Fantasy Score      67.1% -> 59.0%
#     Player TGW         65.8% -> 50.0%
#
# Not just overstated — INVERTED above ~62%: the most confident picks perform
# worse than the moderate ones, which is why a near coin flip reaches the board
# wearing "fair confidence".
#
# Shrinking P toward 0.5 is the honest correction. Fitted WALK-FORWARD (k from
# picks graded before each pick, no lookahead) it converges to 0.33-0.40 and
# takes the mean stated-vs-actual error from 12.4 pp to 1.8 pp.
#
# WHAT THIS DOES NOT DO, stated plainly so nobody expects it: shrinking toward
# 0.5 CANNOT flip a side (measured: 0 lean changes in 549 picks), so it does not
# fix a wrong lean, and the win rate of the surviving picks is unchanged (56.0%).
# It makes the number mean what it says. That is a prerequisite for gating and
# ranking on it, not an edge by itself.
#
# Costs ~9% of mixture picks at the current floor (52 of 579 fall under 60).
# Refit when the sample doubles: the walk-forward k has been drifting down
# (0.63 early, 0.33 latest), so a fixed constant will go stale.
# REVERTED TO OFF (operator, 2026-09-29). 1.0 = no shrink = the behaviour
# before any of this. The measurements above stand, but they answered the wrong
# question: the reported problem was VALUE BEING MISSED because good props are
# under-rated by low confidence, and shrinking confidence toward 0.5 pushes it
# further down — the opposite of what was asked for. Set to 0.40 to re-enable.
MIXTURE_PROB_SHRINK = float(os.getenv("MIXTURE_PROB_SHRINK", "1.0") or 1.0)


def _calibrate_side_prob(p: float) -> float:
    """Shrink a mixture prop's P(side) toward 0.5. Side is preserved."""
    try:
        if not isinstance(p, (int, float)):
            return p
        k = MIXTURE_PROB_SHRINK
        if k >= 1.0:
            return p                      # 1.0 disables the correction
        return 0.5 + (float(p) - 0.5) * k
    except Exception:  # noqa: BLE001 — a projection must never fail on this
        return p

# Outcome reliance — how far a play's probability may lean on the player WINNING
# the match before confidence is docked for it. MIN_GAP 0.10 leaves normal plays
# alone: every OVER on an outcome-dependent prop leans somewhat on winning, and
# only a play running meaningfully ahead of its own win probability is flagged.
# K 60 with a cap of 12 keeps this the same size as the affinity penalty beside
# it, so no single rule can dominate the score: Tauson's 0.16 gap costs 10,
# taking that play from 70 to 60. A 75% favourite's OVER is untouched (it leans
# on winning, but no further than the model already leans), and UNDERs never
# trigger it because they do not need the win.
OUTCOME_RELIANCE_ENABLED = (os.getenv("OUTCOME_RELIANCE_ENABLED", "0") or "0").strip().lower() in (
    "1", "true", "yes", "on")   # off since FREEZE_LOG 28 — see the penalty site
OUTCOME_RELIANCE_MIN_GAP     = 0.10
OUTCOME_RELIANCE_PENALTY_K   = 60
OUTCOME_RELIANCE_PENALTY_MAX = 12

_DEEP_MIN_MATCHES = 15
_DEEP_STATUS_TTL  = 7 * 24 * 3600
_DEEP_STATUS: dict = {}          # (player_id, surface) -> ts last measured deep


def _deep_with_hysteresis(pid, surface: str, measured_n, who: str = "") -> bool:
    """Deep status for (player, surface), with 7-day retention. Logs a retention
    so a play surviving on a remembered measurement is never silent."""
    key = (str(pid), (surface or "").lower())
    now = time.time()
    if isinstance(measured_n, (int, float)) and measured_n >= _DEEP_MIN_MATCHES:
        _DEEP_STATUS[key] = now
        return True
    ts = _DEEP_STATUS.get(key)
    if ts is not None and (now - ts) < _DEEP_STATUS_TTL:
        logger.info(
            "DEPTH_HYSTERESIS | %s pid=%s surface=%s | measured=%s (<%d) but measured "
            "deep %.1fh ago — RETAINING deep status (a completed match history cannot "
            "shrink, so the low read is a degraded fetch, not new information)",
            who, pid, surface, measured_n, _DEEP_MIN_MATCHES, (now - ts) / 3600.0,
        )
        return True
    return False


# ── Opponent-quality weighting (Improvement 1) ───────────────────────────────
_QW_COUNT_STATS = {                       # weighted MEAN of per-match value
    "aces": "aces", "double_faults": "double_faults",
    "return_bp_opportunities": "return_bp_opportunities",   # BP generated
}
_QW_RATE_STATS = {                        # weighted SUM/SUM: (numerator, denominator)
    "bp_converted":          ("bp_converted_count", "return_bp_opportunities"),
    "service_games_won_pct": ("service_games_won", "service_games"),
    "return_games_won_pct":  ("return_games_won", "return_games"),
}


def _date_pm1(d):
    """The date and ±1 day as YYYY-MM-DD strings (Sofascore↔Sackmann match window)."""
    try:
        base = datetime.datetime.strptime(str(d)[:10], "%Y-%m-%d")
        return [(base + datetime.timedelta(days=k)).strftime("%Y-%m-%d") for k in (0, -1, 1)]
    except Exception:  # noqa: BLE001
        return [str(d)[:10]] if d else []


def _opp_quality_weighted(surf_matches, rankings):
    """Stamp each surface match with the opponent's CURRENT Sofascore rank
    (looked up by opponent_id; tournament-tier weight when the opponent isn't in
    the rankings list — retired/unranked/ID mismatch) and compute raw +
    opponent-quality-weighted averages for the key stats.
    Returns ({stat: {raw, weighted}}, ranking_match_rate_pct).

    RANK SOURCE — opponent rank weighting sources ONLY from the Sofascore current-
    rankings cache (get_current_rankings: ATP + WTA singles, ranks 1-500 per tour,
    matched on Sofascore player ID, refreshed weekly), with tier_proxy_weight() as
    the fallback for anyone outside it. Jeff Sackmann's rank CSVs are NOT a source
    here and never fire: load_player_sackmann_data() is a hard no-op since the
    tennis_atp/tennis_wta repos went private (every CSV 404s), so any
    *_sackmann_matches=0 in the logs/response is that dead path, not a lookup miss.
    The proxy is expected on ITF/challenger boards, where opponents rank past 500
    and Sofascore simply doesn't publish a number — that is acceptable degradation,
    not a bug to chase."""
    ms = [m for m in (surf_matches or []) if isinstance(m, dict)]
    if len(ms) < 5:                       # too few matches → weighting is noise
        return {}, 0.0
    rankings = rankings or {}
    rows, ranked = [], 0
    for m in ms:
        oid = m.get("opponent_id")
        rank = None
        if oid is not None:
            try:
                rank = rankings.get(int(oid))
            except (TypeError, ValueError):
                rank = None
        if rank is not None:
            w = opponent_quality_weight(rank)        # rank tier (1-20→1.4 … >150→0.65)
            ranked += 1
        else:
            w = tier_proxy_weight(m.get("comp_tier"), m.get("tournament"))  # fallback
        # _opp_rank / _opp_weight reused by the recent-form pull (Imp 4)
        m["_opp_rank"] = rank if rank is not None else 999
        m["_opp_weight"] = w
        rows.append((m, w))
    # Coverage is reported over the matches the weighting ACTUALLY aggregates —
    # i.e. those carrying a numeric stat field. Stat-poor matches are skipped by
    # the isinstance() guards in the loops below, so counting them in the
    # denominator understates coverage badly: a player with 414 raw clay matches
    # but 39 stat-rich ones reported 37.4% when real coverage on the matches that
    # contribute was 61.5%. Fall back to the full list if no match carries stats,
    # so the figure is never divided by zero.
    _contrib = [m for m, _w in rows
                if any(isinstance(m.get(f), (int, float)) for f in _QW_COUNT_STATS.values())]
    _denom = _contrib or ms
    _ranked_contrib = sum(
        1 for m in _denom
        if m.get("_opp_rank") is not None and m.get("_opp_rank") != 999
    )
    match_rate = round(_ranked_contrib / len(_denom) * 100, 1)
    logger.info(
        "QW_COVERAGE | %d stat-rich of %d raw matches | %.0f%% via current ranking, "
        "rest via tournament-tier fallback",
        len(_contrib), len(ms), match_rate,
    )
    out = {}
    for key, fld in _QW_COUNT_STATS.items():
        wn = wd = rn = rd = 0.0
        for m, w in rows:
            v = m.get(fld)
            if isinstance(v, (int, float)):
                wn += v * w; wd += w; rn += v; rd += 1
        if wd > 0:
            out[key] = {"raw": round(rn / rd, 2), "weighted": round(wn / wd, 2)}
    for key, (nf, dnf) in _QW_RATE_STATS.items():
        wn = wd = rn = rd = 0.0
        for m, w in rows:
            n, d = m.get(nf), m.get(dnf)
            if isinstance(n, (int, float)) and isinstance(d, (int, float)) and d > 0:
                wn += n * w; wd += d * w; rn += n; rd += d
        if wd > 0 and rd > 0:
            out[key] = {"raw": round(rn / rd * 100, 1), "weighted": round(wn / wd * 100, 1)}
    return out, match_rate


def _apply_quality_weighting(s, qw):
    """Scale the blended stat by the opponent-quality ratio (weighted/raw),
    capped ±20% so the multi-tier blend stays the base. Stores *_raw_avg and
    *_weighted_avg for display; the projection then reads the adjusted value."""
    for key, vals in (qw or {}).items():
        raw, wt = vals.get("raw"), vals.get("weighted")
        s[f"{key}_raw_avg"] = raw
        s[f"{key}_weighted_avg"] = wt
        if raw and wt and raw > 0 and isinstance(s.get(key), (int, float)):
            ratio = max(0.80, min(1.20, wt / raw))
            s[key] = round(s[key] * ratio, 2)


def _pstdev(vals):
    n = len(vals)
    if n < 2:
        return 0.0
    mu = sum(vals) / n
    return (sum((x - mu) ** 2 for x in vals) / n) ** 0.5


def _retirement_risk(matches):
    """Improvement 5 — retirement/walkover pattern (Sofascore status 91/92/93).
    RECENCY-DECAYED: a DNF in the last 10 matches counts fully, 11-30 back at
    half weight, >30 back not at all — 2 DNFs spread across 50 matches for a
    veteran is normal wear, not a pattern. Flag when the weighted count >= 2.
    Returns (is_risk, base_confidence_penalty, pct_completed). The caller scales
    the penalty by how early the prop resolves."""
    ms = (matches or [])[:50]
    if len(ms) < 10:
        return False, 0, None
    weighted = raw = 0.0
    for i, m in enumerate(ms):           # newest first
        if m.get("player_retired"):
            raw += 1
            if i < 10:
                weighted += 1.0
            elif i < 30:
                weighted += 0.5
            # index >= 30: does not count toward the flag
    pct = round((1 - raw / len(ms)) * 100, 1)
    flag = weighted >= 2.0
    return flag, (-10 if flag else 0), pct


# ── FRESHNESS / COURT LOAD (2026-09-24, operator) ────────────────────────────
# How much tennis has this player actually played lately, and how hard was it.
#
# GAMES, NOT MATCHES, is the unit. A 6-1 6-2 win is 17 games and about an hour;
# a 7-6 6-7 7-6 is 39 games and three hours. Counting both as "one match" throws
# away most of the signal, and the deep-run case — the one that matters — is
# exactly where the difference compounds round on round.
#
# THREE THINGS COST FRESHNESS, and they are separate:
#   1. REST     — hours since the last match. Back-to-back days is the big one.
#   2. THIS EVENT — games already played in the SAME tournament. A finalist has
#                 spent ~100 games getting there; a first-round player has spent
#                 none. This is the operator's "within a given tournament".
#   3. ROLLING  — games over the last 7 days regardless of event, which catches
#                 a player who went deep last week and flew straight into this one.
#
# Every constant here is a STARTING POINT, not a fitted value — there is no
# backtest behind the magnitudes yet, which is why this returns a score and a
# breakdown rather than quietly multiplying a projection. See the caller.
FRESH_REST_PENALTY = {0: 18.0, 1: 10.0, 2: 4.0}     # days rest -> points off
FRESH_EVENT_FREE_GAMES = 20.0     # one match is free; the grind starts after
FRESH_EVENT_PER_GAME = 0.25
FRESH_EVENT_CAP = 20.0
FRESH_ROLL_FREE_GAMES = 40.0      # ~two matches in a week is normal
FRESH_ROLL_PER_GAME = 0.20
FRESH_ROLL_CAP = 15.0
FRESH_GRIND_BONUS_PENALTY = 5.0   # a 3-setter on short rest compounds


def _court_load(matches, tournament: str = "", now_ts: float = None) -> dict:
    """Court-load freshness, 0-100. 100 = rested. Never raises.

    NAMED `_court_load`, NOT `_freshness`, and that is not cosmetic: there is
    already a local variable called `_freshness` inside prop_calculate (the
    older days-since-last-match advisory). A module-level function sharing that
    name makes Python treat the name as LOCAL for the whole function, so every
    call before the assignment raised UnboundLocalError and the endpoint 500'd
    on every prop. Do not rename this back.

    `matches` is the player's match log, newest first, each carrying
    `timestamp`, `total_match_games`, `sets_played` and `tournament`.

    Returns {"score", "days_rest", "event_games", "event_matches",
             "games_7d", "matches_7d", "last_match_sets", "basis"} — or
    {"score": None, ...} when there is nothing recent enough to judge, which
    the caller must treat as "unknown", NOT as "fresh".
    """
    import time as _t
    out = {"score": None, "days_rest": None, "event_games": 0,
           "event_matches": 0, "games_7d": 0, "matches_7d": 0,
           "last_match_sets": None, "basis": "no recent matches"}
    try:
        now = float(now_ts if now_ts is not None else _t.time())
        ms = [m for m in (matches or [])
              if isinstance(m.get("timestamp"), (int, float)) and m["timestamp"] > 0]
        if not ms:
            return out
        ms = sorted(ms, key=lambda m: -float(m["timestamp"]))
        # Only matches in the PAST — a fixture list can carry scheduled events.
        ms = [m for m in ms if float(m["timestamp"]) <= now]
        if not ms:
            return out

        def _games(m):
            g = m.get("total_match_games")
            if isinstance(g, (int, float)) and g > 0:
                return float(g)
            # Fall back to a typical set length when the score would not parse,
            # so a match still COSTS something rather than being free.
            s = m.get("sets_played")
            return 10.0 * float(s) if isinstance(s, (int, float)) and s else 20.0

        last = ms[0]
        days_rest = (now - float(last["timestamp"])) / 86400.0
        out["days_rest"] = round(days_rest, 2)
        out["last_match_sets"] = last.get("sets_played")

        _tn = (tournament or "").strip()
        for m in ms:
            age = (now - float(m["timestamp"])) / 86400.0
            if age <= 7.0:
                out["games_7d"] += _games(m)
                out["matches_7d"] += 1
            # Same EVENT: name match (raw or canonical court — see
            # _same_event), and within a fortnight so last year's edition of
            # the same tournament cannot count as this week's grind.
            if _tn and age <= 14.0 and _same_event(_tn, m.get("tournament") or ""):
                out["event_games"] += _games(m)
                out["event_matches"] += 1

        rest_pen = FRESH_REST_PENALTY.get(int(days_rest), 0.0) if days_rest < 3 else 0.0
        event_pen = min(FRESH_EVENT_CAP,
                        max(0.0, (out["event_games"] - FRESH_EVENT_FREE_GAMES)
                            * FRESH_EVENT_PER_GAME))
        roll_pen = min(FRESH_ROLL_CAP,
                       max(0.0, (out["games_7d"] - FRESH_ROLL_FREE_GAMES)
                           * FRESH_ROLL_PER_GAME))
        grind_pen = (FRESH_GRIND_BONUS_PENALTY
                     if (days_rest < 2.0
                         and isinstance(last.get("sets_played"), (int, float))
                         and float(last["sets_played"]) >= 3) else 0.0)

        score = 100.0 - rest_pen - event_pen - roll_pen - grind_pen
        out["score"] = int(round(max(0.0, min(100.0, score))))
        out["games_7d"] = round(out["games_7d"])
        out["event_games"] = round(out["event_games"])
        # Reads on a card, not in a log: "3 matches / 49 games this event" beats
        # "3 match(es) / 49 games this event", and the 7-day figure says what it
        # is instead of leaving a bare "3 / 49" to be guessed at.
        _em, _m7 = out["event_matches"], out["matches_7d"]
        out["basis"] = (
            f"{out['days_rest']:.1f}d rest · "
            f"{_em} {'match' if _em == 1 else 'matches'} / {out['event_games']} games "
            f"this event · {_m7} {'match' if _m7 == 1 else 'matches'} / "
            f"{out['games_7d']} games in 7d")
        out["penalties"] = {"rest": round(rest_pen, 1), "event": round(event_pen, 1),
                            "rolling": round(roll_pen, 1), "grind": round(grind_pen, 1)}
        return out
    except Exception:  # noqa: BLE001 — a display signal must never cost a pick
        logger.exception("freshness failed")
        return out


def _tiebreak_rate(surf_log):
    """Surface tiebreak rate (NEW SIGNAL 3) — % of sets across the player's
    matches on this surface that reached a tiebreak. A high rate (>30%) means
    the player consistently holds even under pressure (serve dominance).
    Returns None when there are too few sets for a stable rate."""
    sp = tb = 0
    for m in (surf_log or []):
        if not isinstance(m, dict):
            continue
        _s, _t = m.get("sets_played"), m.get("tiebreak_sets")
        if isinstance(_s, (int, float)) and isinstance(_t, (int, float)):
            sp += _s
            tb += _t
    if sp < 6:
        return None
    return round(tb / sp * 100, 1)


def _same_event(court: str, tournament: str) -> bool:
    """Is a logged match's tournament ("Beijing, China") the event `court`
    names, whatever form the court arrived in?

    THE SAME MATCH PRICED TWO WAYS (2026-10-09). The bot sends Sofascore's own
    string ("Beijing, China"), which resolve_court_name turns into "Beijing
    WTA"; the website's picker sends the canonical "China Open Beijing". Both
    carry the same pace index, but the old test here — the normalised court as
    a SUBSTRING of the log's tournament — matched "beijing" and not "china open
    beijing", so the website never saw Andreeva's four Beijing matches, never
    applied the in-tournament blend, and printed 5.0 OVER against Discord's
    4.0 UNDER on the identical pick.

    So: the substring rule stays, and the event also matches when the log's
    CITY (the part before the first comma, normalised) appears whole inside
    the court's tokens — "beijing" in {china, open, beijing}; "bad homburg" in
    {bad, homburg}. The city is compared, never the country, so "China Open
    Beijing" does not claim a Wuhan match.
    """
    ct = _norm_court(court or "")
    tn_full = _norm_court(tournament or "")
    if not ct or not tn_full:
        return False
    if ct in tn_full:
        return True
    city = _norm_court((tournament or "").split(",")[0])
    if not city:
        return False
    ctoks = ct.split()
    ctoks_set = set(ctoks)
    cityt = city.split()
    if not cityt or not all(t in ctoks_set for t in cityt):
        return False
    # Consecutive, so a multi-word city is matched as a phrase.
    n = len(cityt)
    return any(ctoks[i:i + n] == cityt for i in range(len(ctoks) - n + 1))


# ── RATED ACES (FREEZE_LOG 29) ───────────────────────────────────────────────
# Operator, 2026-10-18: "aces need a big fix, they're still under projecting at
# most times, causing fantasy score projections to be off ... mostly look into
# players average aces and their opponents aces allowed as well as return
# depth". The projection is now
#     the server's aces per service game on this surface   (src/ace_ratings)
#   x this match's expected service games                   (Total Games / 2)
#   x the returner's aces allowed ^ (0.88 - 0.24 ln strength)
#   x court pace, altitude, indoor, surface and tour terms
# with every coefficient fitted on EVERY match with statistics (66,519 server
# records) — not on the plays we posted. The returner term is return position
# made measurable: Medvedev allows 0.55 of a server's usual aces, and a big
# server loses less of his rate to him than an average one does. It replaces
# the chain's damped opponent factor (exponent 0.30, read almost flat), the
# shrink fitted on 91 posted picks (0.839, which pulled every big server down),
# the second surface factor, the hand factor and the game-spread factor —
# Total Games already sizes games per set from both players' holds.
# ACE_MODEL=legacy restores the previous chain.
ACE_MODEL = (os.getenv("ACE_MODEL", "rated") or "rated").strip().lower()


def _point_aces(req, court_for_calc, indoor, p_win, best_of_5, h2h_ace_avg=None,
                 h2h_stat_n=0):
    """(projection, detail) from the point-level model (src/ace_points,
    FREEZE_LOG 49), or (None, reason). Hard and clay only — grass lost the
    backtest and stays on the rated model."""
    if ACE_MODEL not in ("rated", "points"):
        return None, "ACE_MODEL=%s" % ACE_MODEL
    if not isinstance(p_win, (int, float)):
        return None, "no shared win probability"
    try:
        from src import ace_points as _acp
        from src import venues as _ven
        _elev = _ven.elevation_for(req.court or court_for_calc or "")
        if _elev is None and court_for_calc and court_for_calc != req.court:
            _elev = _ven.elevation_for(court_for_calc)
    except Exception:  # noqa: BLE001
        _elev = None
    try:
        pt = _acp.project(req.player_id, req.opponent_id, req.surface, req.tour,
                          indoor=bool(indoor), tournament=req.court or court_for_calc or "",
                          elevation_m=_elev, p_win=float(p_win), best_of_5=bool(best_of_5))
    except Exception as exc:  # noqa: BLE001
        return None, "point model failed: %s" % str(exc)[:80]
    if not pt:
        return None, "point model unavailable for %s" % (req.surface or "this surface")
    proj = pt["aces"]
    from src.calculations.props import _h2h_weight as _hw
    _w = _hw(0.20, h2h_stat_n or 0)
    if isinstance(h2h_ace_avg, (int, float)) and h2h_ace_avg > 0 and _w > 0:
        proj = proj * (1.0 - _w) + float(h2h_ace_avg) * _w
    _r = float(pt.get("nb_r") or 5.0)
    detail = {"ace_model": "ace_points_v1",
              "aces_per_service_point": round(pt["aces_per_service_point"], 5),
              "tour_aces_per_point": round(pt["tour_rate"], 5),
              "server_strength": round(pt["server_strength"], 3),
              "returner_aces_allowed": round(pt["returner_aces_allowed"], 3),
              "event_factor": round(pt["event_factor"], 3), "event": pt["event"],
              "expected_service_games": round(pt["expected_service_games"], 2),
              "expected_service_points": round(pt["expected_service_points"], 1),
              "points_per_service_game": round(pt["points_per_service_game"], 2),
              "service_points_behind_rate": pt["service_points_behind_rate"],
              "factors": pt["terms"], "indoor": pt["indoor"], "elevation_m": _elev,
              "ace_var": round(proj + proj * proj / _r, 3), "nb_r": _r,
              "double_faults": round(pt["double_faults"], 3), "df_var": round(pt["df_var"], 3),
              "df_per_second_serve": round(pt["df_per_second_serve"], 4),
              "h2h_weight": round(_w, 3) if isinstance(h2h_ace_avg, (int, float)) and h2h_ace_avg > 0 else 0.0}
    # FREEZE_LOG 52 / 53: the per-tour level calibration, the first-serve
    # basis, and the same rate per service game and per set.
    detail["ace_model"] = pt.get("model") or detail["ace_model"]
    for k, nd in (("aces_per_service_game", 3), ("aces_per_set", 3), ("expected_sets", 2), ("level_factor", 4),
                  ("server_level", 3), ("returner_level", 3), ("first_serve_pct", 4), ("tour_first_serve_pct", 4),
                  ("aces_per_first_serve_in", 4), ("server_aces_per_first_serve_in", 4),
                  ("tour_aces_per_first_serve_in", 4), ("returner_aces_allowed_per_first_serve", 4),
                  ("expected_first_serves_in", 1)):
        if isinstance(pt.get(k), (int, float)):
            detail[k] = round(float(pt[k]), nd)
    logger.info("ACE_POINTS | %s v %s | %.4f/pt x %.1f pts (%.1f SG x %.2f) | returner %.2f event %.2f "
                "strength %.2f | -> %.2f aces (var %.2f) | DF %.2f",
                req.player_name or req.player_id, req.opponent_name or req.opponent_id,
                pt["aces_per_service_point"], pt["expected_service_points"],
                pt["expected_service_games"], pt["points_per_service_game"],
                pt["returner_aces_allowed"], pt["event_factor"], pt["server_strength"],
                proj, detail["ace_var"], pt["double_faults"])
    return max(0.0, proj), detail


def _rated_aces(req, tg_projection, cpr, court_for_calc, indoor, h2h_ace_avg=None,
                h2h_stat_n=0, p_win=None, best_of_5=False):
    """(projection, detail): the point-level model on hard and clay when the
    shared win probability is supplied (FREEZE_LOG 49), else the ace ratings,
    or (None, reason)."""
    if isinstance(p_win, (int, float)) and req.surface in ("Hard", "Clay"):
        _pp, _pd = _point_aces(req, court_for_calc, indoor, p_win, best_of_5,
                               h2h_ace_avg=h2h_ace_avg, h2h_stat_n=h2h_stat_n)
        if isinstance(_pp, (int, float)):
            return _pp, _pd
        logger.info("ACE_POINTS | fallback to rated model: %s", _pd)
    if ACE_MODEL != "rated":
        return None, "ACE_MODEL=legacy"
    try:
        from src import ace_ratings as _acer
        lk = _acer.lookup(req.player_id, req.opponent_id, req.surface, req.tour)
    except Exception as exc:  # noqa: BLE001
        return None, "ratings lookup failed: %s" % str(exc)[:80]
    if not lk:
        return None, "ace ratings not built"
    if not isinstance(tg_projection, (int, float)) or tg_projection <= 0:
        return None, "no Total Games length"
    from src.constants import GENERIC_SURFACE_CPR as _GSC
    _pace_delta = (float(cpr) - float(_GSC.get(req.surface, 36))) if isinstance(cpr, (int, float)) else 0.0
    try:
        from src import venues as _ven
        _elev = _ven.elevation_for(req.court or court_for_calc or "")
        if _elev is None and court_for_calc and court_for_calc != req.court:
            _elev = _ven.elevation_for(court_for_calc)
    except Exception:  # noqa: BLE001
        _elev = None
    _sg = float(tg_projection) / 2.0          # each player serves half the games
    mult, parts = _acer.multiplier(lk, req.surface, req.tour, _pace_delta, _elev, bool(indoor))
    vs_average = lk["g_surf"] * _sg
    proj = vs_average * mult
    # The H2H blend, sample-gated exactly as before (props._h2h_weight, 20% at
    # five or more meetings), on the per-set H2H scaled to this match.
    from src.calculations.props import _h2h_weight as _hw
    _w = _hw(0.20, h2h_stat_n or 0)
    if isinstance(h2h_ace_avg, (int, float)) and h2h_ace_avg > 0 and _w > 0:
        proj = proj * (1.0 - _w) + float(h2h_ace_avg) * _w
    detail = {"ace_model": "rated_v1", "aces_per_service_game": round(lk["g_surf"], 4),
              "tour_mean_per_service_game": round(lk["mu_sg"], 4),
              "server_strength": round(lk["strength"], 3),
              "returner_aces_allowed": round(lk["supp"], 3),
              "expected_service_games": round(_sg, 2),
              "vs_average_returner": round(vs_average, 2),
              "factors": parts, "multiplier": round(mult, 4),
              "pace_delta": round(_pace_delta, 1), "elevation_m": _elev, "indoor": bool(indoor),
              "h2h_weight": round(_w, 3) if isinstance(h2h_ace_avg, (int, float)) and h2h_ace_avg > 0 else 0.0,
              "n_server_matches": lk["n_srv"], "n_returner_matches": lk["n_ret"]}
    logger.info("ACE_RATED | %s v %s | %.3f/SG x %.1f SG = %.2f vs avg returner | returner %.2f "
                "strength %.2f | x%.3f %s | elev %s | -> %.2f",
                req.player_name or req.player_id, req.opponent_name or req.opponent_id,
                lk["g_surf"], _sg, vs_average, lk["supp"], lk["strength"], mult, parts, _elev, proj)
    return max(0.0, proj), detail


def _in_tournament_blend(s, surf_log, current_tournament, weight=0.35):
    """Improvement 2 — current-tournament form is the highest-weight signal
    (exact same courts/conditions). When the player has ≥2 matches in the
    upcoming event (same tournament + year), blend their in-tournament averages
    into the stat at 35%. Returns True if applied."""
    if not current_tournament:
        return False
    # THIS EDITION, NOT THIS YEAR (FREEZE_LOG 28): "same city, same year" let a
    # May clay Lyon count as this week's October indoor Lyon, and Nottingham 2 as
    # Nottingham 3. An event — qualifying through the final — spans under two
    # weeks, so only matches from the last 14 days are this event's.
    _since = (datetime.datetime.now() - datetime.timedelta(days=14)).strftime("%Y-%m-%d")
    it = [m for m in (surf_log or [])
          if isinstance(m, dict)
          and _same_event(current_tournament, m.get("tournament", ""))
          and str(m.get("date", ""))[:10] >= _since]
    if len(it) < 2:
        return False
    for key, fld in _QW_COUNT_STATS.items():
        vals = [m.get(fld) for m in it if isinstance(m.get(fld), (int, float))]
        if vals and isinstance(s.get(key), (int, float)):
            s[key] = round((1 - weight) * s[key] + weight * (sum(vals) / len(vals)), 2)
    for key, (nf, dnf) in _QW_RATE_STATS.items():
        n = d = 0.0
        for m in it:
            a, b = m.get(nf), m.get(dnf)
            if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b > 0:
                n += a; d += b
        if d > 0 and isinstance(s.get(key), (int, float)):
            s[key] = round((1 - weight) * s[key] + weight * (n / d * 100), 1)
    return True


_RECENT_FORM_STAT = {                     # prop → per-match stat for the form pull
    "Aces": "aces", "Double Faults": "double_faults",
    "Total Games": "total_match_games", "Break Points Won": "bp_converted_count",
    "Player Total Games Won": "total_games_won",
}


def _recent_form_pull(proj_val, surf_matches, prop_type, weight=0.30):
    """Pull the projection toward the player's recent same-surface average for
    the prop's stat (Improvement 4), with each of the last ~5 weighted by the
    opponent's rank (`_opp_rank`, stamped by _opp_quality_weighted): 3 unders vs
    elite returners pull harder than 3 vs weak ones. Returns (tempered, avg)."""
    key = _RECENT_FORM_STAT.get(prop_type)
    if not key or not isinstance(proj_val, (int, float)):
        return proj_val, None
    wn = wd = 0.0
    for m in (surf_matches or [])[:5]:
        v = m.get(key) if isinstance(m, dict) else None
        if not isinstance(v, (int, float)):
            continue
        w = m.get("_opp_weight")
        if not isinstance(w, (int, float)):
            w = opponent_quality_weight(m.get("_opp_rank"))
        wn += v * w; wd += w
    if wd <= 0:
        return proj_val, None
    recent_avg = wn / wd
    return round((1 - weight) * proj_val + weight * recent_avg, 1), round(recent_avg, 1)


# POST /api/prop/calculate
# ---------------------------------------------------------------------------


_PIC_CACHE: dict = {}          # norm name -> (checked_at, url|None, ttl)
_PIC_TTL = 30 * 24 * 3600      # a headshot does not change
# A MISS IS ONLY REMEMBERED FOR LONG WHEN IT IS DEFINITIVE — no article, or
# an article that is not about a player. A timeout, a 429 or a 5xx used to be
# cached as "no photo" for the full 30 days, so one throttled request during a
# board's burst of image loads hid that player's face for a month (Sinner,
# 2026-10-06). Transient misses are retried after ten minutes.
_PIC_MISS_TTL = 90
# TWO upstream lookups at once, spaced, and a 429 is waited out once: a board
# opens with a hundred faces, the lookup can take three requests each, and
# Wikimedia answered a burst of that from one address with 429s — which were
# then remembered as "no photo" (2026-10-07, right after a deploy emptied the
# cache). Hits and real misses now also persist in the database, so a restart
# no longer re-asks for every face at once.
import threading as _threading
_PIC_UPSTREAM = _threading.BoundedSemaphore(2)
_PIC_SPACING_S = 0.15
_PIC_DURABLE_KEY = "pic:v2:{}"


# ── PLAYER PHOTOS: WIKIPEDIA / WIKIMEDIA COMMONS ONLY ────────────────────────
# Operator, 2026-10-07: "remove and replace with free use images". NFL and NBA
# rows used to pull ESPN and NBA.com headshots, which licensed nothing to us;
# App Review asks for authorization for protected third-party material and
# there was none to show. Every sport now goes through the same Wikipedia
# lookup tennis always used, and only a photo hosted on Wikimedia Commons —
# which means a free licence — is accepted. /api/player/image/credit returns
# the file page (author and licence) so the app can give attribution.

# Words the article's description must contain before its photo is trusted,
# per sport — a name match alone returns strangers. NOT bare "football" for
# the NFL: that is every soccer player on Wikipedia.
_PIC_SPORT_WORDS = {"tennis": ("tennis",),
                    "nba": ("basketball",),
                    "nfl": ("american football", "gridiron football", "nfl",
                            "national football league")}
_WIKI_UA = {"User-Agent": "BaselineTennis/1.0 (baselineev.com)"}
_WIKI_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/"
_WIKI_SEARCH = "https://en.wikipedia.org/w/rest.php/v1/search/title"
_PIC_SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}


def _wiki_get(url: str, **kw):
    """One Wikimedia request, spaced, with a single wait-and-retry on 429
    (Retry-After honoured, capped at five seconds). Caller holds the semaphore."""
    import requests as _rq
    time.sleep(_PIC_SPACING_S)
    r = _rq.get(url, headers=_WIKI_UA, timeout=12, **kw)
    if r.status_code == 429:
        try:
            wait = min(5.0, max(1.0, float(r.headers.get("Retry-After") or 2)))
        except ValueError:
            wait = 2.0
        time.sleep(wait)
        r = _rq.get(url, headers=_WIKI_UA, timeout=12, **kw)
    return r


def _pic_norm(s: str) -> list:
    """Name tokens: accents stripped, a trailing "(wide receiver)" dropped,
    hyphens split, generational suffixes removed, lower case."""
    import re
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\s*\(.*?\)\s*$", "", s)
    s = re.sub(r"[^a-z ]", " ", s.lower().replace("-", " "))
    return [t for t in s.split() if t not in _PIC_SUFFIXES]


def _pic_same_person(wanted: str, title: str) -> bool:
    """The article title names the player we asked for: same last name, and
    the same first name or a nickname of it ("Kenny" / "Kenneth"). Without
    this a search for a player with no article returns the next footballer
    alphabetically — Braelon Allen came back as Brandon Allen."""
    a, b = _pic_norm(wanted), _pic_norm(title)
    if len(a) < 2 or len(b) < 2 or a[-1] != b[-1]:
        return False
    fa, fb = a[0], b[0]
    return fa == fb or (len(fa) >= 3 and len(fb) >= 3 and fa[:3] == fb[:3])


def _commons_file_page(url: str) -> str:
    """The Commons file page for a thumbnail or original URL —
    .../wikipedia/commons/thumb/c/c1/NAME.jpg/330px-NAME.jpg -> File:NAME.jpg."""
    path = (url or "").split("?")[0]
    i = path.find("/wikipedia/commons/")
    parts = path[i + len("/wikipedia/commons/"):].split("/") if i >= 0 else []
    if parts and parts[0] == "thumb":
        parts = parts[1:]
    name = parts[2] if len(parts) >= 3 else (parts[-1] if parts else "")
    return "https://commons.wikimedia.org/wiki/File:" + name if name else "https://commons.wikimedia.org/"


def _wiki_pick(j: dict, sp: str):
    """(url, meta) when a page summary is a {sp} player with a Commons photo,
    else None. A disambiguation page, a different sport, no photo, or a photo
    the article hosts on en.wikipedia itself (non-free) all give None."""
    if (j.get("type") or "") != "standard":
        return None
    blurb = ((j.get("description") or "") + " " + (j.get("extract") or "")[:200]).lower()
    if not any(w in blurb for w in _PIC_SPORT_WORDS[sp]):
        return None
    url = ((j.get("thumbnail") or {}).get("source")
           or (j.get("originalimage") or {}).get("source"))
    if not url or "/wikipedia/commons/" not in url:
        return None
    return url, {"title": j.get("title"),
                 "article": ((j.get("content_urls") or {}).get("desktop") or {}).get("page"),
                 "file_page": _commons_file_page(url)}


def _wiki_player_photo(nm: str, sp: str):
    """(url, meta, definitive) for one player. definitive is False only on
    transport trouble (timeouts, 429, 5xx), which is cached briefly; a real
    answer — no article, someone else, no free photo — is cached for the TTL.

    The exact title first (the common case). When that is missing, a
    disambiguation page or about someone else, Wikipedia's title search is
    asked and a candidate must (1) name this player, (2) be described as a
    player of this sport and (3) be the ONLY such candidate: two active NFL
    players called Chris Jones get initials rather than a coin flip."""
    import urllib.parse
    definitive = True
    try:
        with _PIC_UPSTREAM:
            r = _wiki_get(_WIKI_SUMMARY + urllib.parse.quote(nm.replace(" ", "_")))
            if r.status_code == 200:
                got = _wiki_pick(r.json() or {}, sp)
                if got:
                    return got[0], got[1], True
            elif r.status_code != 404:
                definitive = False
                logger.info("player image %s: wikipedia summary HTTP %s", nm, r.status_code)
            s = _wiki_get(_WIKI_SEARCH, params={"q": nm, "limit": 8})
            if s.status_code != 200:
                logger.info("player image %s: wikipedia search HTTP %s (not cached long)", nm, s.status_code)
                return None, None, False
            cands = []
            for p in (s.json() or {}).get("pages") or []:
                if not _pic_same_person(nm, p.get("title") or ""):
                    continue
                if not any(w in (p.get("description") or "").lower() for w in _PIC_SPORT_WORDS[sp]):
                    continue
                cands.append(p.get("key") or "")
            if len(cands) != 1:
                if len(cands) > 1:
                    logger.info("player image %s: %d %s players share the name — no photo", nm, len(cands), sp)
                return None, None, definitive
            r2 = _wiki_get(_WIKI_SUMMARY + urllib.parse.quote(cands[0]))
            if r2.status_code == 200:
                got = _wiki_pick(r2.json() or {}, sp)
                return (got[0], got[1], True) if got else (None, None, True)
            return None, None, r2.status_code == 404
    except Exception:  # noqa: BLE001
        logger.warning("player image lookup failed for %s", nm)
        return None, None, False


def _player_photo(name: str, sport: str):
    """(url, meta) for a player, from the cache or a fresh lookup."""
    nm = (name or "").strip()
    if not nm:
        raise HTTPException(status_code=400, detail="name required")
    sp = (sport or "tennis").strip().lower()
    if sp not in _PIC_SPORT_WORDS:
        sp = "tennis"
    # Tennis keeps its original key so the warm cache survives this change.
    key = nm.lower() if sp == "tennis" else f"{sp}:{nm.lower()}"
    hit = _PIC_CACHE.get(key)
    if hit and (time.time() - hit[0]) < (hit[2] if len(hit) > 2 else _PIC_TTL):
        return hit[1], (hit[3] if len(hit) > 3 else None)
    # The durable copy survives restarts: one database read instead of a
    # Wikipedia burst for every face after a deploy.
    from src import database
    try:
        d = database.cache_get(_PIC_DURABLE_KEY.format(key))
    except Exception:  # noqa: BLE001 — the lookup below still works
        d = None
    if isinstance(d, dict) and "url" in d:
        _PIC_CACHE[key] = (time.time(), d.get("url"), _PIC_TTL, d.get("meta"))
        return d.get("url"), d.get("meta")
    url, meta, definitive = _wiki_player_photo(nm, sp)
    _PIC_CACHE[key] = (time.time(), url, _PIC_TTL if (url or definitive) else _PIC_MISS_TTL, meta)
    if url or definitive:
        try:
            database.cache_set(_PIC_DURABLE_KEY.format(key), {"url": url, "meta": meta}, ttl_seconds=_PIC_TTL)
        except Exception:  # noqa: BLE001
            pass
    return url, meta


@app.get("/api/player/image")
def player_image(name: str = "", player_id: str = "", sport: str = "tennis"):
    """Player photo, from Wikipedia / Wikimedia Commons and nowhere else.

    NOT SOFASCORE: it answers 403 to /player/{id}/image with a bare request,
    with full browser headers, with a sofascore.com Referer AND through our
    residential proxy, and img.sofascore.com 404s. There is no way through.
    NOT ESPN OR NBA.COM EITHER — see the note above _PIC_SPORT_WORDS.

    Wikimedia images are freely licensed and hotlinkable, so this redirects to
    the file rather than proxying the bytes — the browser caches it and we pay
    no bandwidth. /api/player/image/credit gives the file page for attribution.

    IT VERIFIES THE PERSON BEFORE RETURNING A FACE. Wikipedia will happily
    answer "Michael Zheng" or "Lorenzo Giustino" with some other subject
    entirely, and showing a stranger's photograph beside a player's name is far
    worse than showing initials. The article must identify a player of the
    requested sport, by name, or nothing is returned (_wiki_player_photo).

    404 on any miss, so the client falls back to initials — never a placeholder
    face, which would be inventing someone's appearance.
    """
    from fastapi.responses import RedirectResponse
    url, _meta = _player_photo(name, sport)
    if url:
        return RedirectResponse(url, status_code=307)
    raise HTTPException(status_code=404, detail="no image")


@app.get("/api/player/image/credit")
def player_image_credit(name: str = "", sport: str = "tennis"):
    """Where a player's photo comes from, for the attribution its free licence
    asks for: the Wikimedia Commons file page (author and licence) and the
    Wikipedia article. Public, like the image. 404 when there is no photo."""
    url, meta = _player_photo(name, sport)
    if not url:
        raise HTTPException(status_code=404, detail="no image")
    meta = meta or {}
    return {"source": "Wikimedia Commons",
            "file_page": meta.get("file_page") or _commons_file_page(url),
            "article": meta.get("article"), "title": meta.get("title")}


# ── APP AUTH (Discord sign-in) ───────────────────────────────────────────────
# Entitlement order: owner -> premium role in the guild -> Stripe subscription.
# See src/discord_auth.py for why the id must come from OAuth and never from the
# caller.
@app.get("/api/auth/config")
def auth_config():
    from src import discord_auth
    return discord_auth.config_status()


@app.get("/api/auth/login")
def auth_login(redirect: str = "", link_session: str = "", force: int = 0):
    """Begin Discord sign-in. Returns the URL for the client to open.

    `state` is a signed, short-lived value the callback verifies. Without it the
    callback would accept a code from anywhere, which is the standard OAuth CSRF
    hole — an attacker can trick a victim's browser into completing a login as
    the ATTACKER'S account, and anything the victim then does lands in it.

    link_session: an EXISTING app session belonging to somebody who subscribed
    by email and now wants the Discord role. The email is pulled out and carried
    inside the signed state, so the callback knows which subscription to attach
    the Discord id to. It is verified HERE, before it goes into the state — a
    caller-supplied email in the state would let anyone claim a stranger's
    subscription by connecting their own Discord to it.
    """
    from src import discord_auth
    if not discord_auth.is_configured():
        raise HTTPException(status_code=503, detail="discord auth not configured")
    link_email = ""
    if link_session:
        data = discord_auth.read_session(link_session)
        if data and (data.get("k") or "discord") == "email":
            link_email = str(data.get("sub") or "")
    # Validated here as well as at the callback, so an unknown redirect is
    # refused at the START of the flow rather than silently replaced at the end
    # of it — the website passes its own origin, the app passes baseline://auth.
    if redirect and discord_auth.safe_return(redirect) != redirect:
        raise HTTPException(status_code=400, detail="redirect not allowed")
    state = discord_auth.make_session(
        "state", json.dumps({"r": redirect or "", "e": link_email}))
    # force=1 -> prompt=consent, which is the ONLY way to reach Discord's
    # account picker once this user has already authorised the app. Without it
    # Discord silently reuses the existing authorisation, so somebody who
    # connected the wrong account can never reach the right one. Driven by the
    # "use a different Discord account" control on the paywall.
    return {"url": discord_auth.login_url(state=state, force_consent=bool(force))}


@app.get("/api/auth/callback")
def auth_callback(code: str = "", state: str = ""):
    """OAuth redirect target. Verifies state, exchanges the code, issues a
    session, and bounces back to the app with it."""
    from fastapi.responses import RedirectResponse
    from src import discord_auth
    st = discord_auth.read_session(state)
    if not st or st.get("sub") != "state":
        raise HTTPException(status_code=400, detail="invalid state")
    user = discord_auth.exchange_code(code)
    if not user or not user.get("id"):
        raise HTTPException(status_code=400, detail="discord sign-in failed")

    # The state carries {r: return-url, e: email-to-link}. Older states were a
    # bare redirect string, so fall back to treating it as one.
    try:
        meta = json.loads(st.get("u") or "{}")
        if not isinstance(meta, dict):
            raise ValueError
    except Exception:  # noqa: BLE001
        meta = {"r": (st.get("u") or ""), "e": ""}

    # ── ATTACH THE DISCORD ID TO AN EXISTING EMAIL SUBSCRIPTION ─────────────
    # Somebody who bought without Discord has a subscription keyed on their
    # email, and the role sync skips any subscription with no Discord id — so
    # they were paying for a server role they could never receive. This is where
    # that is repaired. The email came from a session we verified at /login, not
    # from the caller.
    link_email = (meta.get("e") or "").strip()
    if link_email:
        try:
            from src import database as _db
            row = _db.find_subscription(email=link_email)
            if row.get("stripe_sub_id"):
                _db.link_subscription(row["stripe_sub_id"],
                                      discord_id=user["id"], email=link_email)
                logger.info("linked discord %s to subscription %s",
                            user["id"], row["stripe_sub_id"])
                # Drop the cached role result so the next check is live rather
                # than waiting out the five-minute window.
                discord_auth.invalidate(user["id"])
        except Exception:  # noqa: BLE001
            logger.exception("failed linking discord to %s", link_email)

    token = discord_auth.make_session(user["id"], user.get("username", ""), oauth=True)
    # THE BOUNCE TARGET IS ALLOWLISTED. `r` was taken from the state as-is,
    # and although the state is signed by us, /login accepted any `redirect`
    # the caller supplied — so a crafted login URL could bounce a victim's
    # fresh session to a third-party host. safe_return() admits the website's
    # origins and the iOS app's `baseline://auth` scheme and nothing else.
    app_url = discord_auth.safe_return(meta.get("r") or "")
    sep = "&" if "?" in app_url else "?"
    return RedirectResponse(f"{app_url}{sep}session={token}", status_code=303)


@app.get("/api/auth/me")
def auth_me(req: Request):
    """Who is this, and do they have access right now?

    Roles are RE-CHECKED here rather than baked into the session, so losing
    premium in Discord takes effect within the role cache window instead of
    lasting until a long-lived token expires.
    """
    from src import discord_auth
    tok = req.headers.get("authorization", "").replace("Bearer ", "").strip()
    data = discord_auth.read_session(tok)
    if not data or data.get("sub") in (None, "", "state"):
        return {"authenticated": False, "active": False}
    # By the session's kind: email, an App Store purchase with no account
    # ("iap", FREEZE_LOG 121), or Discord (sessions issued before `k` existed
    # have no kind and are Discord ids).
    out = discord_auth.access_for_session(data)
    out["authenticated"] = True
    out["features"] = _account_features(data, out)
    return out


def _account_features(session: dict, access: dict = None) -> list:
    """What this account sees beyond the classic site.

    FREEZE_LOG 107 (operator 2026-11-24, after iOS 1.4's approval: "the new
    website can go out live to members as 1.4 has been approved"): the revamp
    for EVERY member — any account whose access is active. REVAMP_MEMBERS=0
    rolls that back to the FREEZE_LOG 104 list: the owner's Discord accounts
    (BILLING_OWNER_DISCORD_IDS; REVAMP_OWNERS=0 turns that off) plus
    REVAMP_ACCOUNTS, a comma list of Discord ids and/or emails. A free-preview
    visitor is not active and keeps the classic preview. Read per request."""
    if (os.getenv("REVAMP_MEMBERS", "1") or "1").strip().lower() not in ("0", "false", "off", "no") \
            and (access or {}).get("active"):
        return ["revamp"]
    raw = os.getenv("REVAMP_ACCOUNTS", "") or ""
    allow = {x.strip().lower() for x in raw.split(",") if x.strip()}
    if (os.getenv("REVAMP_OWNERS", "1") or "1").strip().lower() not in ("0", "false", "off", "no"):
        try:
            from src.discord_auth import OWNER_DISCORD_IDS as _owners
            allow |= {str(x).strip().lower() for x in _owners if str(x).strip()}
        except Exception:  # noqa: BLE001
            pass
    sub = str((session or {}).get("sub") or "").strip().lower()
    return ["revamp"] if sub and sub in allow else []


@app.post("/api/auth/recheck")
def auth_recheck(req: Request):
    """Drop this user's cached Discord roles and check again, live.

    Roles are cached for 5 minutes, which is right for steady state and wrong at
    the one moment it matters: somebody has JUST been given premium in Discord,
    opens the site, and is told they do not have it. Waiting out a cache with no
    way to hurry it reads as "the product is broken", so this is the hurry-up.

    THE IDENTITY COMES FROM THE SIGNED SESSION, NEVER FROM THE BODY. Accepting a
    caller-supplied discord id here would let anyone flush anyone else's cache —
    minor on its own, but it is the same forgeable-id mistake that would make
    the owner check bypassable, and it is not going to be made in this file.

    Email sessions have no Discord roles to flush, so they fall straight through
    to the normal entitlement check.
    """
    from src import discord_auth
    tok = req.headers.get("authorization", "").replace("Bearer ", "").strip()
    data = discord_auth.read_session(tok)
    if not data or data.get("sub") in (None, "", "state"):
        return {"authenticated": False, "active": False}
    if (data.get("k") or "discord") == "discord":
        discord_auth.invalidate(str(data["sub"]))
    out = discord_auth.access_for_session(data)
    out["authenticated"] = True
    out["features"] = _account_features(data, out)
    return out



# ── ACCOUNT DELETION (App Store guideline 5.1.1(v)) ──────────────────────────
# Apple requires in-app account deletion for any app that creates accounts;
# "contact support" is an explicit rejection.
#
# THE IDENTITY COMES FROM THE SIGNED SESSION TOKEN, NEVER FROM THE BODY. A
# delete endpoint that accepts a caller-supplied discord id or email is a
# one-request account-wipe of anyone whose id you can guess — a far worse
# version of the unauthenticated DELETE /api/results/{pick_id} already in this
# file. There is deliberately no way to name someone else's account here.
@app.post("/api/account/delete")
def account_delete(req: Request, payload: dict = Body(default=None)):
    from src import database, discord_auth
    tok = req.headers.get("authorization", "").replace("Bearer ", "").strip()
    data = discord_auth.read_session(tok)
    if not data or data.get("sub") in (None, "", "state"):
        raise HTTPException(status_code=401, detail="sign in first")

    # Typed confirmation, checked server-side. The client shows a confirm
    # dialog, but a destructive endpoint must not depend on the client having
    # done so — this is irreversible and there is no undo.
    if not isinstance(payload, dict) or str(payload.get("confirm", "")).upper() != "DELETE":
        raise HTTPException(status_code=400,
                            detail='send {"confirm": "DELETE"} to proceed')

    kind = (data.get("k") or "discord")
    sub = str(data["sub"])
    # "iap": an App Store purchase signed in with no account (FREEZE_LOG 121).
    res = (database.delete_account(email=sub) if kind == "email"
           else database.delete_account(purchase=sub) if kind == "iap"
           else database.delete_account(discord_id=sub))
    if not res.get("ok"):
        raise HTTPException(status_code=503,
                            detail=res.get("reason") or "could not delete")
    # SIGN IN WITH APPLE TOKENS ARE REVOKED (guideline 5.1.1(v)) and every
    # siwa_* entry for the address forgotten — src/apple_signin.py. Never
    # blocks the deletion, which has already happened.
    apple_revoked = None
    if kind == "email":
        try:
            from src import apple_signin
            apple_revoked = apple_signin.revoke_for_email(sub).get("revoked")
        except Exception:  # noqa: BLE001
            logger.exception("account delete: Sign in with Apple revocation failed")
    # Say plainly that billing is untouched. Cancelling here would throw away
    # time already paid for; leaving it unsaid would surprise them on the next
    # invoice. Neither is acceptable, so it is reported.
    if kind == "iap":
        return {"ok": True, "deleted": {"subscriptions": 0},
                "billing_still_active": res.get("active_subscription", False),
                "note": ("This iPhone's purchase sign-in has been removed, with what it "
                         "stored. Your App Store subscription is NOT cancelled by this — "
                         "cancel it in your App Store settings, or it will renew. Restore "
                         "Purchases signs you back in."
                         if res.get("active_subscription") else
                         "This iPhone's purchase sign-in has been removed, with what it stored.")}
    return {"ok": True,
            "deleted": {"subscriptions": res.get("subscriptions", 0)},
            **({"apple_tokens_revoked": apple_revoked} if apple_revoked is not None else {}),
            "billing_still_active": res.get("active_subscription", False),
            "note": ("Your personal data has been removed. A paid subscription "
                     "is NOT cancelled by deleting your account — manage or "
                     "cancel it from the billing portal, or it will renew."
                     if res.get("active_subscription") else
                     "Your personal data has been removed. No active "
                     "subscription was found.")}


# ── PUSH NOTIFICATIONS (the iOS app) ─────────────────────────────────────────
# register / unregister / prefs are member calls (the gate requires an active
# session; the identity comes from the session, never the body). send is the
# bot's, after a Discord post succeeded — service token only, and the fan-out
# runs in a thread so the bot is never waiting on devices.
def _session_identity(req: Request):
    from src import discord_auth
    tok = req.headers.get("authorization", "").replace("Bearer ", "").strip()
    data = discord_auth.read_session(tok)
    if not data or data.get("sub") in (None, "", "state"):
        raise HTTPException(status_code=401, detail="sign in first")
    return str(data["sub"]), ((data.get("k") or "discord"))


@app.post("/api/push/register")
async def push_register(req: Request, payload: dict = Body(...)):
    from src import database, push
    sub, kind = _session_identity(req)
    token = str((payload or {}).get("token") or "").strip()
    if not token.startswith("ExponentPushToken[") and not token.startswith("ExpoPushToken["):
        raise HTTPException(status_code=400, detail="an Expo push token is required")
    prefs = push.normalise_prefs((payload or {}).get("prefs"))
    ok = database.push_upsert(token, sub, kind, str((payload or {}).get("platform") or "ios")[:16], prefs)
    return {"ok": ok, "prefs": prefs}


@app.post("/api/push/unregister")
async def push_unregister(req: Request, payload: dict = Body(...)):
    from src import database
    _session_identity(req)
    token = str((payload or {}).get("token") or "").strip()
    return {"ok": database.push_delete(token) if token else False}


@app.get("/api/push/prefs")
async def push_prefs_get(req: Request, token: str = ""):
    from src import database, push
    _session_identity(req)
    return {"prefs": push.normalise_prefs(database.push_prefs(token))}


@app.post("/api/push/prefs")
async def push_prefs_set(req: Request, payload: dict = Body(...)):
    from src import database, push
    sub, kind = _session_identity(req)
    token = str((payload or {}).get("token") or "").strip()
    prefs = push.normalise_prefs((payload or {}).get("prefs"))
    ok = database.push_upsert(token, sub, kind, "ios", prefs) if token else False
    return {"ok": ok, "prefs": prefs}


@app.post("/api/push/send")
async def push_send(req: Request, payload: dict = Body(...)):
    """Bot only. {event: board|recap, sport, title, body, data?}. Returns at once."""
    from src import push, database
    if not is_service_request(req):
        raise HTTPException(status_code=401, detail="service token required")
    event = str((payload or {}).get("event") or "").strip().lower()
    sport = str((payload or {}).get("sport") or "").strip().lower()
    if event not in push.EVENTS or sport not in push.SPORTS:
        raise HTTPException(status_code=400, detail="event must be board|recap and sport tennis|nfl|nba|mlb")
    title = str((payload or {}).get("title") or "Baseline")[:80]
    body = str((payload or {}).get("body") or "")[:180]
    push.send_async(event, sport, title, body, (payload or {}).get("data") or {})
    return {"ok": True, "queued": True, "devices": database.push_count()}


# ── MAGIC-LINK SIGN-IN (subscribers without Discord) ─────────────────────────
@app.get("/api/auth/magic/config")
def magic_config():
    from src import magic_link
    return magic_link.config_status()


@app.post("/api/auth/magic/request")
async def magic_request(req: Request):
    """Email a sign-in link to a subscriber.

    Responds identically whether or not the address has a subscription — see
    magic_link.request_link. Anything else turns this into a way to test
    addresses against the customer list.
    """
    from src import magic_link
    body = await req.json()
    out = magic_link.request_link(str(body.get("email") or ""), ip=_client_ip(req))
    if not out.get("ok"):
        raise HTTPException(status_code=400, detail=out.get("error") or "bad request")
    return {"ok": True}


@app.post("/api/auth/magic/verify")
async def magic_verify(req: Request):
    """Trade a link token for an app session.

    Entitlement is re-checked HERE rather than trusted from the token. A link is
    valid for fifteen minutes, and a subscription can be cancelled inside that
    window — the token proves who they are, never that they are still paying.
    """
    from src import magic_link, discord_auth
    body = await req.json()
    email = magic_link.read_token(str(body.get("token") or ""))
    if not email:
        raise HTTPException(status_code=400, detail="link expired or invalid")
    # OPEN SIGN-UP (operator 2026-10-27, FREEZE_LOG 72): a verified address
    # signs in with or without a membership — without one it lands on the
    # paywall (the app's locked screen), where it can buy. Members-only again
    # when EMAIL_OPEN_SIGNUP=0.
    if not magic_link.OPEN_SIGNUP and not discord_auth.access_for_email(email).get("active"):
        raise HTTPException(status_code=403, detail="no active subscription")
    return {"session": discord_auth.make_session(email, email.split("@")[0],
                                                 kind="email"),
            "email": email}


@app.post("/api/auth/magic/code")
async def magic_code(req: Request):
    """Trade the 6-digit code from the sign-in email for an app session.

    The iOS app's path through email sign-in — see magic_link.CODE_TTL. Same
    entitlement re-check as /magic/verify: the code proves the inbox, never
    that the subscription is still live.
    """
    from src import magic_link, discord_auth
    body = await req.json()
    out = magic_link.verify_code(str(body.get("email") or ""),
                                 str(body.get("code") or ""))
    if not out.get("email"):
        raise HTTPException(status_code=400, detail=out.get("error") or "invalid code")
    email = out["email"]
    # OPEN SIGN-UP (operator 2026-10-27, FREEZE_LOG 72): a verified address
    # signs in with or without a membership — without one it lands on the
    # paywall (the app's locked screen), where it can buy. Members-only again
    # when EMAIL_OPEN_SIGNUP=0.
    if not magic_link.OPEN_SIGNUP and not discord_auth.access_for_email(email).get("active"):
        raise HTTPException(status_code=403, detail="no active subscription")
    return {"session": discord_auth.make_session(email, email.split("@")[0],
                                                 kind="email"),
            "email": email}


@app.get("/api/auth/apple/config")
def auth_apple_config():
    """Which Sign in with Apple settings are present (never a value), and
    whether the key loads — so a deploy can be checked without reading it."""
    from src import apple_signin
    out = apple_signin.config_status()
    if out.get("revocation_ready"):
        try:
            apple_signin.client_secret()
            out["key_loads"] = True
        except Exception as exc:  # noqa: BLE001
            out["key_loads"] = False
            out["key_error"] = type(exc).__name__
    return out


@app.post("/api/auth/apple")
async def auth_apple(req: Request):
    """Sign in with Apple (App Review guideline 4.8, 2026-11-07) — see
    src/apple_signin.py. Body: {"identity_token", "authorization_code"?,
    "nonce"?}. Answers like /api/auth/magic/code: an EMAIL session for the
    address Apple vouches for (real, or a private relay with Hide My Email), so
    access, In-App Purchase linking and deletion follow the email paths."""
    from src import apple_signin, discord_auth, magic_link
    try:
        body = await req.json()
    except Exception:  # noqa: BLE001
        body = None
    body = body if isinstance(body, dict) else {}
    tok = str(body.get("identity_token") or "")
    if not tok:
        raise HTTPException(status_code=400, detail="identity_token required")
    try:
        out = await asyncio.to_thread(apple_signin.sign_in, tok,
                                      str(body.get("authorization_code") or ""),
                                      str(body.get("nonce") or ""))
    except apple_signin.NoEmail:
        raise HTTPException(status_code=400,
                            detail="Your Apple ID didn't share an email address. "
                                   "Use Continue with email instead.")
    except apple_signin.NotVerified as exc:
        logger.warning("apple sign-in refused: %s", exc)
        raise HTTPException(status_code=401,
                            detail="Apple sign-in could not be verified. Please try again.")
    email = out["email"]
    # Same open sign-up rule as the email code (FREEZE_LOG 72).
    if not magic_link.OPEN_SIGNUP and not discord_auth.access_for_email(email).get("active"):
        raise HTTPException(status_code=403, detail="no active subscription")
    # A relay address's local part is random letters, so a private one shows
    # as "Apple ID" wherever the app names the account.
    name = "Apple ID" if out.get("private") else email.split("@")[0]
    return {"session": discord_auth.make_session(email, name, kind="email"),
            "email": email, "private_email": bool(out.get("private"))}


# ── BILLING (Stripe) ─────────────────────────────────────────────────────────
# Checkout is Stripe-hosted: we hand back a URL and the card is entered on
# Stripe's domain. No card data reaches this server by design, and no card form
# exists anywhere in this codebase.
@app.get("/api/billing/config")
def billing_config():
    """Which pieces of Stripe configuration are present. Reports only WHETHER
    each secret is set, never its value."""
    from src import billing
    return billing.config_status()


def _client_ip(req: Request) -> str:
    """The visitor's real address.

    req.client.host is the LAST proxy, not the visitor — behind Vercel and
    Railway that is a datacenter address shared by everyone, which would make
    every visitor look like the same person. X-Forwarded-For is a chain the
    proxies append to; the visitor is the leftmost entry.

    Spoofable by a client that sets the header itself, so this is an abuse
    SIGNAL, not an identity. Never gate anything that matters on it alone.
    """
    xff = (req.headers.get("x-forwarded-for") or "").split(",")
    ip = (xff[0] if xff else "").strip()
    if not ip:
        ip = (req.headers.get("x-real-ip") or "").strip()
    if not ip and req.client:
        ip = req.client.host or ""
    return ip[:64]


# ── SLOW MODE FOR PROJECTIONS RUN BY HAND (operator, 2026-10-22) ─────────────
# "there needs to be a 2 minute slow mode cooldown for website projections
# being ran manually by users not when clicking on the prop card shortcut".
# The Projections tab marks a run started by its button (X-Proj-Manual: 1);
# a prop-card shortcut, the board pricer and every bot call send no mark and
# are never held. One marked run per member — the signed-in identity, else the
# address — per PROJ_SLOW_MODE_S; a second inside the window is 429 with
# Retry-After. Service and admin requests are exempt.
PROJ_SLOW_MODE_S = int(os.getenv("PROJ_SLOW_MODE_S", "120") or 120)
_SLOW_LAST: dict = {}


def _slow_mode_check(req: Request) -> None:
    """Raise 429 when this marked manual run is inside its member's window;
    otherwise start the window. Never raises anything else."""
    left = 0
    try:
        if (req.headers.get("x-proj-manual") or "") != "1" or PROJ_SLOW_MODE_S <= 0:
            return
        from src import gate as _gate, pl as _pl
        if is_service_request(req) or _gate.is_admin(req):
            return
        who = _pl.user_key(req) or ("ip:" + _client_ip(req))
        now = time.time()
        gone = now - _SLOW_LAST.get(who, 0.0)
        if gone < PROJ_SLOW_MODE_S:
            left = max(1, int(PROJ_SLOW_MODE_S - gone + 0.999))
        else:
            _SLOW_LAST[who] = now
            if len(_SLOW_LAST) > 20000:
                for k in [k for k, t in _SLOW_LAST.items() if now - t > PROJ_SLOW_MODE_S]:
                    _SLOW_LAST.pop(k, None)
    except Exception:  # noqa: BLE001 — a slow-mode fault never costs a projection
        return
    if left > 0:
        raise HTTPException(
            status_code=429, headers={"Retry-After": str(left)},
            detail=(f"Slow mode: you can run another projection in "
                    f"{left // 60}:{left % 60:02d}. Prop cards on the boards "
                    f"open without waiting."))


def _device_key(req: Request) -> str:
    """Hashed, salted key for a BROWSER, not just an address.

    Address + user-agent. Neither is a real fingerprint and this is not trying to
    be one — the job is narrower: tell two devices behind one household router
    apart, which is the case email and IP both get wrong. Email is free to make,
    and a shared IP would refuse the trial to a genuine second person in the same
    house; the user-agent breaks that tie often enough to be worth reading.

    Salted with the app secret and hashed for the same reason _visitor_key is:
    this needs to RECOGNISE a returning browser, never to identify one, and the
    table should not be reversible into a list of who visited.
    """
    import hashlib
    secret = os.getenv("APP_SESSION_SECRET", "") or "baseline"
    ua = (req.headers.get("user-agent") or "")[:300]
    return hashlib.sha256(
        f"{secret}|dev|{_client_ip(req)}|{ua}".encode()).hexdigest()


def _visitor_key(req: Request) -> str:
    """Hashed, salted visitor key for the anonymous preview clock.

    Salted with the app secret so the table cannot be reversed into a list of
    visiting addresses by anyone who gets a copy of it — this table needs to
    RECOGNISE a repeat visitor, never to identify one.
    """
    import hashlib
    secret = os.getenv("APP_SESSION_SECRET", "") or "baseline"
    return hashlib.sha256(f"{secret}|{_client_ip(req)}".encode()).hexdigest()


def _preview_key(req: Request) -> str:
    """The free-look clock's key. THE iOS APP sends its install id (a random
    UUID kept in the keychain, which survives a reinstall) as x-app-device:
    keyed by address, every phone behind one carrier NAT — and every App
    Review device on Apple's network — would share a single 60 seconds, and
    the first to look would spend it for all of them (operator 2026-10-27:
    "there should be a preview of the app as well that lasts 60 seconds,
    people want to see what they're buying before they buy it"). The website
    keeps its address key. Hashed with the app secret like the address."""
    dev = (req.headers.get("x-app-device") or "").strip().lower()
    if len(dev) == 36 and dev.count("-") == 4 and all(c in "0123456789abcdef-" for c in dev):
        import hashlib
        secret = os.getenv("APP_SESSION_SECRET", "") or "baseline"
        return hashlib.sha256(f"{secret}|app|{dev}".encode()).hexdigest()
    return _visitor_key(req)


# How long an anonymous visitor may browse before the paywall closes.
# 60s (was 120) — operator, 2026-09-13. Long enough to see that the board is
# real and the numbers are specific, short enough that it is a look rather than
# a session.
PREVIEW_WINDOW_SECONDS = int(os.getenv("PREVIEW_WINDOW_SECONDS", "60") or "60")
# 0 = the free look is once, ever. Any positive value reopens it that many hours
# after it first started. Kept at 0 to match the brief, but it is the knob to
# reach for if support starts hearing "I only looked for ten seconds".
PREVIEW_RESET_HOURS = float(os.getenv("PREVIEW_RESET_HOURS", "0") or "0")


@app.get("/api/preview/status")
async def preview_status(req: Request):
    """How much free-look time this visitor has left.

    THE CLOCK IS SERVER-SIDE AND STARTS ON FIRST CONTACT. A refresh, a new tab, a
    private window and a cleared browser all resolve to the same row, because the
    key is the request's address rather than anything the browser stores. A timer
    held in localStorage or a cookie resets in every one of those cases, which is
    the exact bypass this closes.

    Entitled users never see this: the frontend checks its session first and only
    falls back to the preview when there is no subscription behind it.

    THE iPHONE APP AND THE WEBSITE ARE BOTH ANSWERED BY _app_preview_status
    since 2026-11-17 (FREEZE_LOG 100): an account first, one preview per account
    and per device, and a pass that never opens the picks. The app's device is
    its keychain install id (x-app-device), the website's its browser id
    (x-web-device). What follows below is the old anonymous clock, kept only for
    the switches: APP_PREVIEW_ACCOUNT=0 (the app, keyed by install id) and
    WEB_PREVIEW_ACCOUNT=0 (the website, keyed by address).
    """
    from src import app_preview, database
    app_dev = app_preview.device_id(req.headers.get("x-app-device"))
    if app_dev:
        if app_preview.ON:
            return _app_preview_status(req, app_dev)
    elif app_preview.WEB_ON:
        return _app_preview_status(req, app_preview.device_id(req.headers.get("x-web-device")))
    out = database.preview_touch(_preview_key(req), PREVIEW_WINDOW_SECONDS,
                                 reset_hours=PREVIEW_RESET_HOURS)
    allowed = bool(out.get("allowed"))
    remaining = int(out.get("remaining") or 0)
    body = {
        "allowed": allowed,
        "remaining_seconds": remaining,
        "window_seconds": PREVIEW_WINDOW_SECONDS,
        "expired": not allowed,
    }
    # The pass the member routes accept until the window closes (src/gate.py).
    if allowed and remaining > 0:
        from src import gate as _gate
        body["pass"] = _gate.preview_pass(int(time.time()) + remaining)
    return body


def _app_preview_status(req: Request, dev: str):
    """The preview, for the iPhone app and the website (src/app_preview.py):
    signed in, once per account and once per device, no picks. `dev` is the
    device's id, the app's install id or the website's browser id, or "" for
    none.

    Answers, by `reason`:
      sign_in_required  401 — no session. Both clients send the visitor to
                        sign-in first; app 1.1, which predates this, shows its
                        "not available right now" line and still has its
                        sign-in button below.
      device_required   400 — signed in, but no device id: a website bundle
                        from before this change. A reload fetches the new one.
      account_used /    200, allowed false — this account, or this device, has
      device_used       had its preview.
      unavailable       503 — the clock could not be read; nothing granted.
    A grant carries a pass bound to the account (gate.preview_pass_app) and
    `picks: false`: the pass is refused on the posted-picks routes.
    """
    from fastapi.responses import JSONResponse
    from src import app_preview, database, gate as _gate
    base = {"window_seconds": PREVIEW_WINDOW_SECONDS, "scope": "account", "picks": False}
    subj = app_preview.subject(_gate.session_data(req))
    if not subj:
        return JSONResponse({**base, "allowed": False, "expired": False, "remaining_seconds": 0,
                             "reason": "sign_in_required",
                             "detail": "Sign in to start your free preview."}, status_code=401)
    if app_preview.is_reviewer(subj):
        out = {"ok": True, "allowed": True, "remaining": PREVIEW_WINDOW_SECONDS, "reason": ""}
    elif not dev:
        return JSONResponse({**base, "allowed": False, "expired": False, "remaining_seconds": 0,
                             "reason": "device_required",
                             "detail": "Reload the page to start your free preview."}, status_code=400)
    else:
        out = database.preview_claim(
            {"account": app_preview.account_key(subj), "device": app_preview.device_key(dev)},
            PREVIEW_WINDOW_SECONDS, reset_hours=app_preview.RESET_HOURS)
    if not out.get("ok"):
        return JSONResponse({**base, "allowed": False, "expired": False, "remaining_seconds": 0,
                             "reason": "unavailable",
                             "detail": "The preview is not available right now."}, status_code=503)
    remaining = int(out.get("remaining") or 0)
    if not out.get("allowed") or remaining <= 0:
        return {**base, "allowed": False, "expired": True, "remaining_seconds": 0,
                "reason": out.get("reason") or "used"}
    return {**base, "allowed": True, "expired": False, "remaining_seconds": remaining,
            "reason": "",
            "pass": _gate.preview_pass_app(int(time.time()) + remaining,
                                           app_preview.bind_tag(subj))}


@app.post("/api/preview/reset")
async def preview_reset(req: Request, token: str = "", email: str = "",
                        discord_id: str = "", device: str = ""):
    """Clear a preview clock. Shared-secret gated.

    Support tool, and the only way to test the gate twice. With no identity it
    clears the CALLER's website clock, as it always has. With `email`,
    `discord_id` and/or `device` (an app install id) it clears those app
    clocks instead (src/app_preview.py) — the account's preview, the phone's,
    or both.
    """
    expected = os.getenv("BILLING_SYNC_TOKEN", "").strip()
    if not expected or token != expected:
        raise HTTPException(status_code=403, detail="forbidden")
    from src import app_preview, database
    keys = []
    if email.strip():
        keys.append(app_preview.account_key(f"email:{email.strip().lower()}"))
    if discord_id.strip():
        keys.append(app_preview.account_key(f"discord:{discord_id.strip()}"))
    dev = app_preview.device_id(device)
    if dev:
        keys.append(app_preview.device_key(dev))
    if keys:
        return {"ok": True, "cleared": database.preview_forget(keys), "asked": len(keys)}
    if email or discord_id or device:
        raise HTTPException(status_code=400, detail="no valid identity given")
    return {"ok": database.preview_reset(_visitor_key(req))}


@app.get("/api/billing/ip-history")
async def billing_ip_history(ip: str = "", token: str = ""):
    """Subscriptions already started from an address. Shared-secret gated.

    The abuse question email cannot answer: a second free trial from an address
    that already has one. A new email address is free to create; a new address is
    not quite as free.
    """
    expected = os.getenv("BILLING_SYNC_TOKEN", "").strip()
    if not expected or token != expected:
        raise HTTPException(status_code=403, detail="forbidden")
    from src import database
    rows = database.trials_from_ip(ip.strip())
    return {"ip": ip, "count": len(rows), "subscriptions": rows}


@app.post("/api/billing/checkout")
async def billing_checkout(req: Request):
    """Create a Checkout Session and return its URL."""
    from src import billing
    body = await req.json()
    plan = (body.get("plan") or "").lower()
    # THE WEEKLY FREE TRIAL IS CARD FIRST NOW (2026-10-25) and lives on the
    # website (/api/billing/trial/*). The website marks its full-price checkouts
    # full_price; an older client asking for "weekly" (the iOS app's "Weekly ·
    # free trial") is sent to the website's trial page rather than charged.
    if plan == "weekly" and not body.get("full_price") and billing.TRIALS_ENABLED:
        from urllib.parse import urlparse
        u = urlparse(billing.SUCCESS_URL)
        return {"url": f"{u.scheme}://{u.netloc}/?subscribe=trial", "via": "trial_page"}
    ip = _client_ip(req)
    # Remembered against the session id so the webhook — which arrives from
    # Stripe and therefore carries STRIPE's address, not the customer's — can
    # stamp the real signup IP onto the subscription when it lands.
    out = billing.create_checkout_session(
        plan=plan,
        discord_id=str(body.get("discord_id") or ""),
        email=str(body.get("email") or ""),
        signup_ip=ip,
        device=_device_key(req),
        source=body.get("source"),
    )
    if out.get("error"):
        raise HTTPException(status_code=400, detail=out["error"])
    logger.info("CHECKOUT_START | plan=%s ip=%s via=%s", plan, ip or "-",
                out.get("via") or "session")
    return out


@app.get("/api/billing/trial-check")
async def billing_trial_check(req: Request, email: str = ""):
    """Would THIS visitor be offered the free trial? Read-only, creates nothing.

    Exists so the answer can be verified without starting a checkout — the
    alternative is clicking through to Stripe to find out, which is a poor way
    to test an anti-abuse rule. It reports the DECISION and which signal matched,
    never the stored values: echoing back the addresses or device hashes it
    matched on would turn an abuse check into a lookup service.
    """
    from src import billing
    res = billing.trial_available(email=email, ip=_client_ip(req),
                                  device=_device_key(req))
    return {"trial_offered": bool(res.get("allowed")),
            "reason": res.get("reason"),
            "matched_on": res.get("matched_on") or [],
            "trials_enabled": billing.TRIALS_ENABLED}


# ── THE CARD-FIRST FREE TRIAL (operator, 2026-10-25) ─────────────────────────
# start -> Stripe saves the card (setup mode, nothing charged) -> decide applies
# the rules (src/trials.py) and starts the trial or says why not -> accept
# starts a paid plan on that card ($5 first week for a returning card). Public
# routes (src/gate.py): the visitor is not a member yet. Each one verifies the
# caller's session itself, and the trial needs a Discord sign-in.
def _oauth_discord(req: Request) -> str:
    from src import discord_auth, trials
    tok = req.headers.get("authorization", "").replace("Bearer ", "").strip()
    return trials.oauth_discord_id(discord_auth.read_session(tok) or {})


async def _json_body(req: Request) -> dict:
    try:
        body = await req.json()
        return body if isinstance(body, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


@app.post("/api/billing/trial/start")
async def billing_trial_start(req: Request):
    from src import billing
    body = await _json_body(req)
    did, ip, dev = _oauth_discord(req), _client_ip(req), _device_key(req)
    loop = asyncio.get_event_loop()
    out = await loop.run_in_executor(None, lambda: billing.start_trial(
        did, signup_ip=ip, device=dev, source=body.get("source")))
    if out.get("error"):
        raise HTTPException(status_code=400, detail=out["error"])
    return out


@app.post("/api/billing/trial/decide")
async def billing_trial_decide(req: Request):
    from src import billing
    body = await _json_body(req)
    sid = str(body.get("setup_session_id") or "").strip()
    did = _oauth_discord(req)
    loop = asyncio.get_event_loop()
    out = await loop.run_in_executor(None, lambda: billing.decide_trial(sid, did))
    if out.get("error"):
        raise HTTPException(status_code=400, detail=out["error"])
    return out


@app.post("/api/billing/trial/accept")
async def billing_trial_accept(req: Request):
    from src import billing
    body = await _json_body(req)
    sid = str(body.get("setup_session_id") or "").strip()
    plan = str(body.get("plan") or "").strip().lower()
    did = _oauth_discord(req)
    loop = asyncio.get_event_loop()
    out = await loop.run_in_executor(None, lambda: billing.accept_offer(sid, did, plan))
    if out.get("error"):
        raise HTTPException(status_code=400, detail=out["error"])
    return out


@app.post("/api/admin/billing/identities/backfill")
async def admin_identities_backfill():
    """Teach the trial gate every card in Stripe's history (once, after the
    deploy that introduced it). Runs in the background; read the result from
    GET /api/admin/billing/identities or the IDENTITY_BACKFILL log line."""
    from src import billing
    billing._in_background(billing.backfill_identities)
    return {"started": True}


@app.get("/api/admin/billing/identities")
def admin_identities():
    from src import database
    return database.identity_summary()


@app.get("/api/admin/billing/trials")
def admin_trial_decisions(days: int = 60):
    """The trial gate's decisions and what was taken — including how many
    returning cards took the $5 first week (operator: "Track how many take it")."""
    from src import database
    return database.trial_decision_summary(days)


# ── PICK VIEWS (operator, 2026-10-25: "Log an event every time a member views
# a pick (site, app, Discord command)") ──────────────────────────────────────
# The site and app post their own views: the member is the session's identity,
# never a field in the body, and nothing is kept for a visitor without one.
# The bot posts Discord commands with the service token and names the member
# itself (discord:<id>). Capped per member so a stuck client cannot flood it.
_EVENT_LIMIT, _EVENT_SEEN = 400, {}
_EVENT_FIELDS = {"surface": 12, "kind": 20, "sport": 12, "prop": 40, "player": 80, "ref": 120}


@app.post("/api/events")
async def member_events(req: Request):
    from src import database, pl as _pl
    body = await _json_body(req)
    rows = body.get("events") if isinstance(body.get("events"), list) else []
    service = is_service_request(req)
    key = None if service else _pl.user_key(req)
    if not service and not key:
        return {"ok": True, "logged": 0}
    clean = []
    for e in rows[:50]:
        if not isinstance(e, dict):
            continue
        mk = str(e.get("member_key") or "") if service else key
        if not mk or not mk.startswith(("discord:", "email:")):
            continue
        r = {"member_key": mk[:120]}
        for f, n in _EVENT_FIELDS.items():
            v = e.get(f)
            if isinstance(v, (str, int, float)) and str(v).strip():
                r[f] = str(v).strip()[:n]
        if not service:
            r["surface"] = r.get("surface") if r.get("surface") in ("site", "app") else "site"
        clean.append(r)
    hour = int(time.time() // 3600)
    if not service and clean:
        n = _EVENT_SEEN.get((key, hour), 0)
        if n >= _EVENT_LIMIT:
            return {"ok": True, "logged": 0, "capped": True}
        clean = clean[:_EVENT_LIMIT - n]
        _EVENT_SEEN[(key, hour)] = n + len(clean)
        if len(_EVENT_SEEN) > 20000:
            for k in [k for k in _EVENT_SEEN if k[1] < hour]:
                _EVENT_SEEN.pop(k, None)
    loop = asyncio.get_event_loop()
    n = await loop.run_in_executor(None, database.member_events_add, clean)
    return {"ok": True, "logged": n}


@app.get("/api/admin/events")
def admin_member_events(days: int = 7):
    from src import database
    return database.member_events_summary(days)


@app.post("/api/billing/webhook")
async def billing_webhook(req: Request):
    """Stripe webhook receiver.

    THE RAW BODY IS REQUIRED. Signature verification runs over the exact bytes
    Stripe signed, so this must not be parsed as JSON first — re-serialising
    changes whitespace and key order and every signature would fail.

    An invalid signature returns 400 and the payload is never decoded. This
    endpoint is public, so without that check anyone who found the URL could
    POST themselves a subscription.
    """
    from src import billing
    raw = await req.body()
    sig = req.headers.get("stripe-signature", "")
    event = billing.verify_webhook(raw, sig)
    if event is None:
        raise HTTPException(status_code=400, detail="invalid signature")
    try:
        return billing.apply_event(event)
    except Exception:  # noqa: BLE001
        logger.exception("webhook handling failed")
        # 500 makes Stripe retry, which is what we want for a transient DB blip.
        raise HTTPException(status_code=500, detail="handler error")



@app.post("/api/billing/claim")
async def billing_claim(req: Request):
    """Exchange a completed Stripe Checkout Session for an app session.

    This is how somebody who subscribed WITHOUT a Discord account gets in.
    Stripe appends the session id to our success_url; we verify it against
    Stripe server-to-server and, if it is genuinely paid, issue a signed app
    session bound to the email on the payment.

    The id is verified rather than trusted — editing the address bar cannot
    manufacture one — and an unpaid or abandoned session is refused, so reaching
    the payment page without paying grants nothing.
    """
    from src import billing, discord_auth
    body = await req.json()
    sid = str(body.get("session_id") or "").strip()
    if not sid:
        raise HTTPException(status_code=400, detail="session_id required")
    res = billing.claim_session(sid)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error") or "invalid session")
    # Prefer the Discord id when the buyer had one; otherwise the email is the
    # identity, and it is the thing they can prove again later.
    if res.get("discord_id"):
        tok = discord_auth.make_session(res["discord_id"], "", kind="discord")
    elif res.get("email"):
        tok = discord_auth.make_session(res["email"], res["email"].split("@")[0],
                                        kind="email")
    else:
        raise HTTPException(status_code=400, detail="session carried no identity")
    return {"session": tok, "email": res.get("email") or "",
            "discord_id": res.get("discord_id") or ""}



@app.get("/api/odds/coverage")
def odds_coverage(token: str = "", limit: int = 12):
    """Which sportsbook markets exist across TODAY's slate, aggregated.

    THE QUESTION THIS ANSWERS: are Total Aces and break-point lines actually
    priced? Every probe so far ran during US Open qualifying, where events carry
    a skeleton menu — moneyline, set winners, win-a-set, and "Player with Most
    Aces", which is a head-to-head compare and cannot anchor a projection.
    Marquee matches carry the full menu, so the answer changes with the draw and
    has to be re-measured rather than assumed.

    Walks the slate rather than one match because a single event proves nothing:
    a market missing from one qualifier is not a market FanDuel does not offer.

    Read-only, shared-secret gated, and capped — this reads a book per match.
    """
    expected = os.getenv("BILLING_SYNC_TOKEN", "").strip()
    if not expected or token != expected:
        raise HTTPException(status_code=403, detail="forbidden")
    from src.api import book_odds
    import collections

    from src import features
    slate = features.get_slate("") or {}
    matches = []
    for k in ("atp", "wta"):
        matches += [(m.get("p1"), m.get("p2"), m.get("tournament"))
                    for m in (slate.get(k) or [])]

    seen = collections.Counter()
    checked, matched = 0, 0
    detail = []
    for p1, p2, tourn in matches[:limit]:
        if not p1 or not p2:
            continue
        checked += 1
        raw = book_odds.markets_for(p1, p2)
        if not raw.get("found"):
            detail.append({"match": f"{p1} v {p2}", "found": False})
            continue
        matched += 1
        names = [m.get("marketName") for m in raw.get("markets", [])]
        for n in names:
            seen[n] += 1
        detail.append({"match": f"{p1} v {p2}", "tournament": tourn,
                       "found": True, "markets": names})

    def _any(sub):
        return sorted({n for n in seen if n and sub in n.lower()})

    return {
        "ok": True,
        "slate_matches": len(matches),
        "checked": checked,
        "matched_on_book": matched,
        "market_frequency": seen.most_common(),
        # The three questions worth asking every time this runs.
        "ace_markets": _any("ace"),
        "break_markets": _any("break"),
        "total_games_markets": _any("total games"),
        "detail": detail,
    }


@app.get("/api/odds/markets")
def odds_markets(player_id: str = "", event_id: int = 0, token: str = ""):
    """Enumerate EVERY odds market Sofascore carries for one event.

    We already pull this exact feed for the de-vigged moneyline and discard
    everything except "Full time". If it also carries per-player ace or
    break-point markets, we get real priced lines -- flat numbers with juice,
    not .5 pick'em lines -- from a source we are already authenticated against
    and already resolve an event id for on every board scan. That is the market
    anchor those props have never had.

    Read-only and shared-secret gated: it exists to answer that question against
    live events, since Sofascore 403s outside the production host.
    """
    expected = os.getenv("BILLING_SYNC_TOKEN", "").strip()
    if not expected or token != expected:
        raise HTTPException(status_code=403, detail="forbidden")
    from src.api.sofascore_client import _get, BASE_URL
    eid = event_id
    resolved_from = "event_id"
    if not eid:
        if not player_id:
            raise HTTPException(status_code=400, detail="player_id or event_id required")
        ne = _get(f"{BASE_URL}/team/{player_id}/near-events") or {}
        ev = ne.get("nextEvent") or {}
        eid = ev.get("id")
        resolved_from = "player_id -> near-events"
        if not eid:
            return {"ok": False, "reason": "no upcoming event", "player_id": player_id}
    od = _get(f"{BASE_URL}/event/{eid}/odds/1/all") or {}
    markets = od.get("markets") or []
    out = []
    for m in markets:
        out.append({
            "marketName": m.get("marketName"),
            "marketId": m.get("marketId"),
            "choiceGroup": m.get("choiceGroup"),
            "isLive": m.get("isLive"),
            "choices": [{"name": c.get("name"),
                         "fractional": c.get("fractionalValue")}
                        for c in (m.get("choices") or [])][:6],
        })
    return {"ok": True, "event_id": eid, "resolved_from": resolved_from,
            "market_count": len(out), "markets": out}


@app.post("/api/billing/resync")
def billing_resync(token: str = "", limit: int = 100):
    """Rebuild the local subscriptions table from Stripe. Shared-secret gated.

    Idempotent, so it is safe to re-run and doubles as a check that what we hold
    matches Stripe.
    """
    expected = os.getenv("BILLING_SYNC_TOKEN", "").strip()
    if not expected or token != expected:
        raise HTTPException(status_code=403, detail="forbidden")
    from src import billing
    out = billing.resync_from_stripe(limit=limit)
    if not out.get("ok"):
        raise HTTPException(status_code=400, detail=out.get("error") or "resync failed")
    return out


@app.get("/api/billing/status")
def billing_status(req: Request, discord_id: str = "", email: str = "",
                   sync_token: str = ""):
    """Is this person entitled right now? Fails closed.

    The owner token is read from the X-Owner-Token HEADER, never a query
    parameter: query strings land in server logs, browser history and
    Referer headers, and a bypass secret that leaks into any of those is a free
    subscription for whoever reads them.

    discord_id is caller-supplied and therefore untrusted. It is only treated as
    an OWNER id when sync_token proves the caller is our own bot — otherwise
    anyone who knew the owner's Discord id could type it into this URL.
    """
    from src import billing
    owner_token = req.headers.get("x-owner-token", "")
    expected_sync = os.getenv("BILLING_SYNC_TOKEN", "").strip()
    trusted = bool(expected_sync and sync_token == expected_sync)
    return billing.has_access(discord_id=discord_id, email=email,
                              owner_token=owner_token, trusted_discord=trusted)


@app.get("/api/billing/subscribers")
def billing_subscribers(token: str = ""):
    """Discord ids entitled right now — the list the bot syncs roles against.

    Shared-secret gated: it is a list of paying customers and must not be
    public. Absent BILLING_SYNC_TOKEN the route is disabled rather than open.
    """
    expected = os.getenv("BILLING_SYNC_TOKEN", "").strip()
    if not expected or token != expected:
        raise HTTPException(status_code=403, detail="forbidden")
    from src import database as _db
    sets = _db.subscription_role_sets()
    # Diagnostics behind the same shared secret. An empty grant list cannot tell
    # "no subscriptions" apart from "the query threw and was swallowed", and
    # that ambiguity cost real time chasing a billing bug.
    diag = {}
    try:
        diag = _db.subscriptions_debug()
    except Exception as exc:  # noqa: BLE001
        diag = {"error": str(exc)[:200]}
    return {"discord_ids": _db.active_subscriber_discord_ids(),
            "grant": sets["grant"], "revoke": sets["revoke"], "debug": diag}


# ── APPLE IN-APP PURCHASE (App Review 3.1.1, operator 2026-10-27) ────────────
# The same membership, bought through the App Store — src/apple_iap.py. The
# member calls verify their own session (the identity comes from the signed
# session, never the body); Apple's notifications are verified by signature.
@app.post("/api/iap/apple/token")
async def iap_apple_token(req: Request):
    """The appAccountToken the app hands StoreKit for this member's purchase."""
    from src import apple_iap
    sub, kind = _session_identity(req)
    return {"token": apple_iap.account_token(kind, sub)}


@app.post("/api/iap/apple/verify")
async def iap_apple_verify(req: Request, payload: dict = Body(...)):
    """Signed StoreKit 2 transactions from the app (a purchase, a renewal it
    saw, or Restore Purchases), recorded against the signed-in member; returns
    the same access answer /api/auth/me gives, read fresh."""
    from src import apple_iap, discord_auth, gate
    sub, kind = _session_identity(req)
    signed = (payload or {}).get("transactions") or []
    if isinstance(signed, str):
        signed = [signed]
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(None, apple_iap.verify_purchase, list(signed), kind, sub)
    tok = req.headers.get("authorization", "").replace("Bearer ", "").strip()
    gate.forget(tok)
    if kind == "email":
        access = discord_auth.access_for_email(sub)
    elif kind == "iap":
        access = discord_auth.access_for_purchase(sub)
    else:
        discord_auth.invalidate(sub)
        data = discord_auth.read_session(tok) or {}
        access = discord_auth.access_for(sub, data.get("u", ""))
    access["authenticated"] = True
    return {"verified": res, "me": access}


# A purchase made in the app with NO ACCOUNT (App Review 2026-11-30,
# guideline 5.1.1(v): "revise the app to not require users to register before
# purchasing In-App Purchase products that are not account based";
# FREEZE_LOG 121). No session: the signed transactions are the proof.
_CLAIM_HITS: dict = {}
CLAIM_LIMIT, CLAIM_WINDOW_S = 30, 600


def _claim_allowed(req: Request) -> bool:
    """30 claims per address per 10 minutes: each one is a certificate-chain
    check per transaction, and a buyer needs one or two."""
    ip = _client_ip(req) or "?"
    now = time.time()
    hits = [t for t in _CLAIM_HITS.get(ip, []) if now - t < CLAIM_WINDOW_S]
    ok = len(hits) < CLAIM_LIMIT
    if ok:
        hits.append(now)
    if len(_CLAIM_HITS) > 5000:
        _CLAIM_HITS.clear()
    _CLAIM_HITS[ip] = hits
    return ok


@app.post("/api/iap/apple/claim")
async def iap_apple_claim(req: Request, payload: dict = Body(...)):
    """Signed StoreKit 2 transactions from a purchase or a Restore Purchases
    made WITHOUT an account: verified and recorded (src/apple_iap.claim), then
    a session for the purchase itself (kind "iap") and the /api/auth/me answer
    for it. Nothing active, no session: {session: null, me: {reason}}, where
    reason is "ended" or "not_verified". Signing in to an account later stays
    optional and links the purchase to it (/api/iap/apple/verify)."""
    from src import apple_iap, discord_auth
    if not _claim_allowed(req):
        raise HTTPException(status_code=429, detail="too many requests, try again in a few minutes")
    signed = (payload or {}).get("transactions") or []
    if isinstance(signed, str):
        signed = [signed]
    if not isinstance(signed, list):
        raise HTTPException(status_code=400, detail="transactions must be a list")
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(None, apple_iap.claim, [str(x) for x in signed if x])
    verified = {k: v for k, v in res.items() if k != "otx"}
    if not res.get("ok"):
        return {"session": None, "verified": verified,
                "me": {"authenticated": False, "active": False, "reason": res.get("reason") or "not_verified"}}
    session = {"sub": res["otx"], "u": "", "k": "iap"}
    access = discord_auth.access_for_purchase(res["otx"])
    access["authenticated"] = True
    access["features"] = _account_features(session, access)
    return {"session": discord_auth.make_session(res["otx"], "", kind="iap"),
            "verified": verified, "me": access}


@app.post("/api/iap/apple/notifications")
async def iap_apple_notifications(payload: dict = Body(...)):
    """App Store Server Notifications V2 (production and sandbox URLs both
    point here). Always 200 once the body is read, so Apple does not retry a
    notification we have already judged; the outcome is logged."""
    from src import apple_iap
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(None, apple_iap.handle_notification,
                                     str((payload or {}).get("signedPayload") or ""))
    return {"ok": True, "result": res}


@app.post("/api/billing/portal")
async def billing_portal(req: Request):
    """Stripe-hosted portal so a subscriber can change their card or cancel.

    THE CUSTOMER COMES FROM THE SIGNED SESSION, NEVER FROM THE BODY. This used
    to take customer_id straight off the request, which meant anyone holding or
    guessing a Stripe customer id could open that person's billing portal —
    read their card, change it, cancel their subscription. Same rule the account
    deletion endpoint states in this file, and it has to hold here for the same
    reason: an endpoint that accepts a caller-supplied identity has no identity
    check at all.

    Cancellation itself stays on Stripe. We never build a cancel flow, never
    hold card data, and never have to keep a cancel UI in step with their
    dunning, proration and grace-period rules.
    """
    from src import billing, database, discord_auth
    tok = req.headers.get("authorization", "").replace("Bearer ", "").strip()
    data = discord_auth.read_session(tok)
    if not data or data.get("sub") in (None, "", "state"):
        raise HTTPException(status_code=401, detail="sign in first")

    # An App Store purchase with no account (FREEZE_LOG 121) is Apple's to manage.
    if data.get("k") == "iap":
        return {"apple": True, "url": "https://apps.apple.com/account/subscriptions"}
    # Sessions issued before `k` existed have no kind and carry a Discord id.
    sub = (database.find_subscription(email=str(data["sub"]))
           if (data.get("k") or "discord") == "email"
           else database.find_subscription(discord_id=str(data["sub"])))
    customer = (sub or {}).get("stripe_customer_id") or ""
    # An Apple subscription is managed by Apple (src/apple_iap.py): the app
    # opens the App Store's own subscription settings, never Stripe's portal.
    if customer.startswith("apple"):
        return {"apple": True, "url": "https://apps.apple.com/account/subscriptions"}
    if not customer:
        # Someone entitled through Discord/Whop/a comp has no Stripe customer,
        # so there is nothing for Stripe to manage. Say that plainly rather than
        # 500ing or opening an empty portal.
        raise HTTPException(status_code=404,
                            detail="no Stripe subscription on this account")

    # An OPEN REDIRECT here would be handed out by Stripe itself: the portal
    # sends the user to return_url when they finish, so an attacker-supplied
    # value lands them on a page of someone else's choosing straight after a
    # billing action. Only our own origins are accepted; anything else falls
    # back to the configured default.
    _req_return = ""
    try:
        _body = await req.json()
        _req_return = str((_body or {}).get("return_url") or "").strip()
    except Exception:  # noqa: BLE001 — a missing/!json body is fine
        _req_return = ""
    if _req_return and not any(_req_return.startswith(o + "/") or _req_return == o
                               for o in _ALLOWED_ORIGINS):
        logger.warning("BILLING_PORTAL | rejected off-site return_url %r",
                       _req_return[:120])
        _req_return = ""

    out = billing.billing_portal_url(customer, _req_return)
    if out.get("error"):
        raise HTTPException(status_code=400, detail=out["error"])
    logger.info("BILLING_PORTAL | opened for customer %s", customer[:8] + "…")
    return out



def _display_wp(result: dict):
    """The win probability to SHOW, in percent.

    Prefers the market-anchored blend each scenario-mixture prop actually
    projected off, falling back to the model's own read when the prop is
    unanchored (no moneyline) or does not blend. Order is deliberate: at most
    one of these keys is ever set on a given response, since a response carries
    exactly one prop.
    """
    for k in ("bp_blended_wp", "ptgw_blended_wp", "fs_blended_wp"):
        v = result.get(k)
        if isinstance(v, (int, float)):
            return round(float(v) * 100.0, 1)
    v = result.get("p1_win_prob")
    return round(float(v), 1) if isinstance(v, (int, float)) else None


# ── PRICED-PROJECTION CACHE (2026-09-25, operator) ───────────────────────────
# "Every time the website is fully loaded, concurrent sessions should just load
# automatically unless lines on PrizePicks or Underdog have moved."
#
# The app prices every prop on the board on each load, one request per prop, so
# a second tab — or the same person on their phone — pays the full cost again
# for numbers that cannot have changed. The expensive part is the Sofascore
# fetches behind each projection, and those depend only on the inputs.
#
# THE LINE IS PART OF THE KEY, which is what makes this safe and is exactly the
# behaviour asked for: if PrizePicks or Underdog move a line, the request that
# arrives carries the new prop_line, the key changes, nothing matches, and the
# prop re-prices from scratch. No invalidation logic to get wrong — a moved line
# cannot be served from cache because it was never stored under that key.
#
# Everything that can change a projection is in the key. `indoor` matters
# because the same court priced indoor and outdoor is a different number.
# TTL is short enough that form and stats still refresh within a session.
_PROJ_CACHE: dict = {}
_PROJ_CACHE_TTL = int(os.getenv("PROJ_CACHE_TTL", "1800") or 1800)
_PROJ_CACHE_MAX = int(os.getenv("PROJ_CACHE_MAX", "4000") or 4000)


def _record_priced_play(req, payload: dict, raw=None) -> None:
    """Fire-and-forget: record a board pricing for the priced-play grader
    (FREEZE_LOG 29). Never blocks or fails the projection."""
    try:
        from src import priced_plays as _pp, database as _db
        fin = payload.get("model_projection")
        b = payload.get("bias_correction") or 0.0
        if raw is None and isinstance(fin, (int, float)):
            raw = float(fin) - float(b)
        _po = next((payload.get(k) for k in ("bp_p_over", "fs_p_over", "ptgw_p_over", "p_over")
                    if isinstance(payload.get(k), (int, float))), None)
        # The Double Faults shadow model's numbers ride along (FREEZE_LOG 32).
        _extra = None
        _dfs = ((payload.get("raw_result") or {}).get("df_shadow")
                if req.prop_type == "Double Faults" else None)
        if isinstance(_dfs, dict) and isinstance(_dfs.get("mean"), (int, float)):
            _extra = {"shadow_model": _dfs.get("model"), "shadow_mean": _dfs.get("mean"),
                      "shadow_p_over": _dfs.get("p_over")}
        # The mixture props' calibrated-confidence shadow (FREEZE_LOG 33).
        _cs = payload.get("conf_shadow")
        if isinstance(_cs, dict):
            _extra = dict(_extra or {}, side=payload.get("lean"),
                          **{k: _cs.get(k) for k in ("p_side_raw", "p_side_cal", "shadow_conf",
                                                     "ev_pts", "evidence_ok", "posted_conf", "map_n",
                                                     "odds_type", "p_side_rel", "shadow_conf_rel",
                                                     "ev_pts_rel", "map_n_rel", "rel_reliability",
                                                     "rel_level_live", "rel_level") if k in _cs})
        asyncio.get_event_loop().run_in_executor(
            None, _pp.record, req, raw, b, fin, _db.MODEL_VERSION,
            payload.get("match_event_id"), req.start_timestamp, _po, _extra)
    except Exception:  # noqa: BLE001
        logger.debug("priced play record skipped", exc_info=True)


def _price_book_markets(req, mwp, mwp_model, mwp_market, p1_s, p2_s, h2h_games_avg,
                        h2h_games_n, court_for_calc, cpr, match_fmt, player_ta_props,
                        opponent_ta_props, result, match_event_id, match_ml) -> dict:
    """FanDuel's moneyline, To Win At Least 1 Set and game spread on this match,
    priced on its scenario probabilities (FREEZE_LOG 81) and recorded in the
    book log. The scenario probabilities are built exactly as the game-spread
    block above builds them for a non-PTGW request — the shared win probability
    when the moneyline anchors it, the match length recomputed on it — so a
    FanDuel side reads the same match whichever prop carried the request.
    Blocking (FanDuel I/O): run in an executor. Never raises."""
    out = {"found": False}
    try:
        from src.api import book_odds as _bo
        from src import book_plays as _bk, database as _db
        from src.calculations.props import match_scenario_probs as _msp
        start_ts = ((match_ml or {}).get("start_timestamp")
                    if isinstance(match_ml, dict) and match_ml.get("opponent_matches") is not False
                    else None) or req.start_timestamp
        fd = _bo.match_markets(req.player_name or "", req.opponent_name or "", start_ts)
        if not fd.get("found"):
            return dict(out, reason=fd.get("reason") or "not on FanDuel")
        anchored = isinstance(mwp_market, (int, float))
        wp = mwp if anchored else mwp_model
        if not isinstance(wp, (int, float)):
            return dict(out, reason="no win probability")
        gc = (result.get("games_combined")
              if isinstance(result.get("games_combined"), (int, float))
              else result.get("projection") if req.prop_type == "Total Games" else None)
        if anchored:
            try:
                gc = project_total_games(
                    p1_s, p2_s, req.surface, h2h_games_avg, h2h_games_n=h2h_games_n,
                    tour=req.tour, court=court_for_calc, cpr_override=cpr,
                    match_format=match_fmt, player_ta=player_ta_props,
                    opponent_ta=opponent_ta_props, p1_win_prob_override=wp,
                ).get("projection") or gc
            except Exception:  # noqa: BLE001 — the model length still serves
                logger.exception("BOOK_MARKETS | anchored length failed")
        scen = _msp(p1_s, p2_s, wp * 100.0, gc, tour=req.tour, match_format=match_fmt)
        if not scen:
            return dict(out, reason="no scenario probabilities")
        sides = _bk.price_match(
            fd, scen, (req.player_name or "", req.opponent_name or ""),
            (req.player_id, req.opponent_id), tour=req.tour, match_format=match_fmt,
            levels=_level_pair(req))
        n_rec = _bk.record(req, sides, match_event_id, start_ts, fd, round(float(wp), 4),
                           anchored, _db.MODEL_VERSION) if sides else 0
        logger.info("BOOK_MARKETS | %s v %s | fd=%s wp=%.3f%s | %d sides, %d recorded | %s",
                    req.player_name, req.opponent_name, fd.get("event_id"), wp,
                    "" if anchored else " (UNANCHORED)", len(sides), n_rec,
                    "; ".join(f"{s['market']} {s['side_name']}"
                              f"{(' %+.1f' % s['handicap']) if s.get('handicap') is not None else ''}"
                              f" {s['american']} p={s['p']:.3f} fair={s['p_fair']} ev={s['ev']:+.3f}"
                              for s in sides))
        return {"found": True, "anchored": anchored, "win_prob": round(float(wp), 4),
                "games_combined": (round(float(gc), 2) if isinstance(gc, (int, float)) else None),
                "scenario_probs": scen, "event_id": match_event_id, "start_ts": start_ts,
                "gradeable": bool(match_event_id), "fd_event_id": fd.get("event_id"),
                "fd_event_name": fd.get("event_name"), "fd_open_ts": fd.get("open_ts"),
                "model_version": _db.MODEL_VERSION, "sides": sides}
    except Exception as exc:  # noqa: BLE001 — never cost the projection
        logger.exception("BOOK_MARKETS | failed")
        return dict(out, reason=f"error: {str(exc)[:120]}")


def _proj_cache_key(req) -> tuple:
    return (str(req.player_id), str(req.opponent_id), req.prop_type,
            float(req.prop_line or 0), (req.tour or "").upper(),
            (req.surface or ""), (req.court or ""), bool(req.qualifying),
            req.indoor if isinstance(req.indoor, bool) else None,
            # The spread changes the answer and was missing from the key, so a
            # second spread on the same matchup inside the TTL was served the
            # first one's cover probability (2026-10-09).
            float(req.spread) if isinstance(req.spread, (int, float)) else None,
            # FREEZE_LOG 27: the ranks feed the win probability, and `debug`
            # carries the admin-only component trace — a request without it
            # must never be served a cached answer that has it, or the reverse.
            req.player_rank if isinstance(req.player_rank, int) else None,
            req.opponent_rank if isinstance(req.opponent_rank, int) else None,
            bool(getattr(req, "debug", False))) + (
            # FREEZE_LOG 81: only a FanDuel-pass request carries the flag, so
            # every other key is exactly what it was.
            ("book_markets",) if getattr(req, "book_markets", False) else ())


def _proj_cache_get(req):
    try:
        hit = _PROJ_CACHE.get(_proj_cache_key(req))
        if not hit:
            return None
        at, val = hit
        if (time.time() - at) > _PROJ_CACHE_TTL:
            _PROJ_CACHE.pop(_proj_cache_key(req), None)
            return None
        return val
    except Exception:  # noqa: BLE001 — a cache must never cost a projection
        return None


def _proj_cache_put(req, val) -> None:
    try:
        # NEVER CACHE A FAILURE. A refused upstream fetch returns a payload with
        # data_unavailable=True and no projection; storing that pins the outage
        # in place for the full TTL, so the cache keeps serving "temporarily
        # unavailable" long after the cause is fixed and the next request would
        # have succeeded. Exactly that happened on 2026-09-26: one Coleman Wong
        # lookup refused during the block, and the error was still being served
        # from cache in 0.2s after the fix shipped and Sofascore was answering.
        #
        # Same rule the event and statistics caches already state in their own
        # words ("Never cache an empty fetch", "ONLY cache a real payload"): a
        # transient failure must never become sticky. A miss costs one refetch;
        # a poisoned hit costs every caller until the TTL expires.
        if not isinstance(val, dict) or val.get("data_unavailable") \
                or val.get("model_projection") is None:
            logger.info("PROJ_CACHE_SKIP | %s vs %s %s — not caching a failed "
                        "projection", getattr(req, "player_name", "?"),
                        getattr(req, "opponent_name", "?"),
                        getattr(req, "prop_type", "?"))
            return
        if len(_PROJ_CACHE) >= _PROJ_CACHE_MAX:
            for k in sorted(_PROJ_CACHE, key=lambda k: _PROJ_CACHE[k][0])[:500]:
                _PROJ_CACHE.pop(k, None)
        _PROJ_CACHE[_proj_cache_key(req)] = (time.time(), val)
    except Exception:  # noqa: BLE001
        pass


@app.post("/api/prop/calculate")
async def prop_calculate(req: PropRequest, request: Request):
    _slow_mode_check(request)          # a member's manual run only (2026-10-22)
    _cached = _proj_cache_get(req)
    if _cached is not None:
        logger.info("PROJ_CACHE_HIT | %s %s @%s", req.player_name,
                    req.prop_type, req.prop_line)
        if getattr(req, "priced_play", False):
            _record_priced_play(req, _cached, None)
        return _cached
    try:
        # All Sofascore calls are blocking sync — run in executor so they
        # never freeze the event loop and block search / other endpoints.
        _loop = asyncio.get_event_loop()
        p1_data, p2_data, h2h_summary, h2h_stats = await asyncio.gather(
            _loop.run_in_executor(None, get_player_stats_by_surface, req.player_id, req.tour),
            _loop.run_in_executor(None, get_player_stats_by_surface, req.opponent_id, req.tour),
            _loop.run_in_executor(None, get_h2h_summary, req.tour, req.player_id, req.opponent_id, req.surface),
            _loop.run_in_executor(None, get_h2h_stat_avg, req.tour, req.player_id, req.opponent_id, req.surface),
        )

        # Raw Sofascore surface stats (for fallback / return stats)
        p1_surface = p1_data.get(req.surface, {}) or {}
        p1_all     = p1_data.get("All", {}) or {}
        p2_surface = p2_data.get(req.surface, {}) or {}
        p2_all     = p2_data.get("All", {}) or {}
        p1_ss_raw  = p1_surface if p1_surface.get("matches_played", 0) else p1_all
        p2_ss_raw  = p2_surface if p2_surface.get("matches_played", 0) else p2_all

        # Sofascore surface logs (recent form — up to 10 stat-rich surface matches)
        p1_ss_log = p1_data.get(f"{req.surface}_surface_log", [])
        p2_ss_log = p2_data.get(f"{req.surface}_surface_log", [])

        h2h_ace_avg      = h2h_stats.get("ace")
        h2h_df_avg       = h2h_stats.get("df")
        h2h_bp_avg       = h2h_stats.get("bp")
        h2h_games_avg    = h2h_stats.get("games_avg")
        # Meeting counts behind those averages — the H2H sample-gate inputs.
        # stat_n backs ace/df (needs parsed statistics); games_n backs the total-
        # games average (score-derived, so usually the larger sample).
        h2h_stat_n       = h2h_stats.get("stat_n", 0) or 0
        h2h_games_n      = h2h_stats.get("games_n", 0) or 0
        h2h_surf_matches = h2h_summary.get("surface_matches", 0)

        # Canonicalize a free-form court/tournament name (e.g. Sofascore's
        # "Bad Homburg, Germany") to a COURT_CPR key so the right ST Pace Index
        # is used. Exact keys (website, /prop) pass through unchanged.
        # The event's surface must agree with the court a city name resolves
        # to (2026-10-17: "Mallorca, Spain" in October is clay, not the June
        # grass event) — see resolve_court_name.
        court_for_calc = ("" if req.court in ("", "None")
                          else resolve_court_name(req.court, req.tour, req.surface))

        # ── ST Pace Index lookup — dynamic first, hardcoded fallback ─────────
        _fallback_cpr = COURT_CPR.get(court_for_calc,
                         GENERIC_SURFACE_CPR.get(req.surface, CPR_NEUTRAL))
        # lookup_pace_index is blocking; run in executor so it doesn't stall the loop
        _loop_cpr = asyncio.get_event_loop()
        _st_live_val, _st_source = await _loop_cpr.run_in_executor(
            None, lookup_pace_index, court_for_calc, _fallback_cpr, req.surface
        )
        cpr = _st_live_val if _st_live_val is not None else _fallback_cpr
        _st_source_label = "st_live" if _st_source == "st_live" else "hardcoded"

        # Speed tier + year-over-year context
        _speed_tier = get_speed_tier(cpr)
        _yoy = ST_PACE_PREVIOUS_YEAR.get(court_for_calc)
        _yoy_note: Optional[str] = None
        if _yoy and abs(cpr - _yoy["prev"]) >= ST_YOY_THRESHOLD:
            direction = "faster" if cpr > _yoy["prev"] else "slower"
            _yoy_note = (
                f"{_yoy['prev_year'] + 1}: {cpr:.1f} vs {_yoy['prev_year']}: {_yoy['prev']:.1f} "
                f"— significantly {direction} this year"
            )

        logger.info(
            "CPR | court=%r surface=%s | fallback=%.1f | st_val=%.1f | "
            "source=%s | tier=%s | yoy=%s",
            court_for_calc, req.surface, _fallback_cpr, cpr,
            _st_source_label, _speed_tier, _yoy_note or "none",
        )

        # Fetch Tennis Abstract data for both players concurrently (30s timeout each)
        async def _ta_safe(name):
            if not name:
                return None
            try:
                return await asyncio.wait_for(
                    get_player_ta_stats(name, req.tour), timeout=30.0
                )
            except Exception as exc:
                logger.warning("TA fetch failed for '%s': %s", name, exc)
                return None

        # Start Sackmann CSV tasks immediately (run while TA fetches happen)
        # load_player_sackmann_data already has an internal 15s hard cap so
        # asyncio.to_thread will never block longer than that.
        def _sack_load(name: str) -> list:
            """Sync wrapper — safe to call from to_thread; never raises."""
            if not name:
                return []
            try:
                norm = normalize_name_for_sackmann(name)
                return load_player_sackmann_data(norm, req.tour)
            except Exception as exc:
                logger.warning("SACKMANN_FATAL | player=%s | %s", name, exc)
                return []

        sack_task_p1 = asyncio.create_task(
            asyncio.to_thread(_sack_load, req.player_name)
        )
        sack_task_p2 = asyncio.create_task(
            asyncio.to_thread(_sack_load, req.opponent_name)
        )

        # TA fetches run concurrently with the Sackmann tasks above
        player_ta, opponent_ta = await asyncio.gather(
            _ta_safe(req.player_name),
            _ta_safe(req.opponent_name),
        )

        # ── Build Prop-Projection-only TA views ─────────────────────────────
        # The Prop Projection tab must NOT use TA career data — players' levels
        # shift over years. Build views whose surface_stats are the last 52
        # weeks (with 2-yr fallback when sample is thin). All other tabs read
        # the full `player_ta` directly and are unaffected.
        player_ta_props,   p1_recent_meta = build_props_ta_view(player_ta,   req.surface)
        opponent_ta_props, p2_recent_meta = build_props_ta_view(opponent_ta, req.surface)
        logger.info(
            "TA_RECENT | p1=%s tier=%s n=%d (all_52w=%d) warn=%s | "
            "p2=%s tier=%s n=%d (all_52w=%d) warn=%s",
            req.player_name, p1_recent_meta["tier"], p1_recent_meta["surface_n"],
            p1_recent_meta["all_surfaces_n"], p1_recent_meta["warning"],
            req.opponent_name, p2_recent_meta["tier"], p2_recent_meta["surface_n"],
            p2_recent_meta["all_surfaces_n"], p2_recent_meta["warning"],
        )

        # Collect Sackmann results — give them up to 18s total from task creation.
        # If still running, shield cancels the wait but leaves the task alive for cache.
        try:
            p1_sack_matches = await asyncio.wait_for(
                asyncio.shield(sack_task_p1), timeout=18.0
            )
        except (asyncio.TimeoutError, Exception) as exc:
            logger.warning("SACKMANN_SKIPPED | player=%s | %s", req.player_name, exc)
            p1_sack_matches = []

        try:
            p2_sack_matches = await asyncio.wait_for(
                asyncio.shield(sack_task_p2), timeout=18.0
            )
        except (asyncio.TimeoutError, Exception) as exc:
            logger.warning("SACKMANN_SKIPPED | opponent=%s | %s", req.opponent_name, exc)
            p2_sack_matches = []

        # Aggregate Sackmann stats: surface-specific first, all-surface fallback
        p1_sack_surf = aggregate_sackmann_stats(p1_sack_matches, surface_filter=req.surface)
        p1_sack_all  = aggregate_sackmann_stats(p1_sack_matches, surface_filter=None)
        p2_sack_surf = aggregate_sackmann_stats(p2_sack_matches, surface_filter=req.surface)
        p2_sack_all  = aggregate_sackmann_stats(p2_sack_matches, surface_filter=None)

        # ── Unified match pool (Sofascore + Sackmann, deduplicated) ──────────
        # Normalise every source into a common schema, merge, then filter.
        # Used for: match count, win rate display, bar chart.
        # Projection stats still come from get_blended_stats (TA+SS+Sackmann blend).
        p1_ss_all = p1_data.get("all_matches", [])
        p2_ss_all = p2_data.get("all_matches", [])

        p1_unified = merge_and_deduplicate(
            [normalize_sofascore_match(m) for m in p1_ss_all],
            [normalize_sackmann_match(m) for m in p1_sack_matches],
        )
        p2_unified = merge_and_deduplicate(
            [normalize_sofascore_match(m) for m in p2_ss_all],
            [normalize_sackmann_match(m) for m in p2_sack_matches],
        )

        p1_unified_surf = aggregate_unified_stats(p1_unified, surface_filter=req.surface)
        p2_unified_surf = aggregate_unified_stats(p2_unified, surface_filter=req.surface)

        # Build blended stats — RECENCY-FOCUSED for the Prop Projection tab.
        # TA last-52-weeks 40% + SS 3yr 30% + SS last-20 20% + SS last-5 10%.
        # SS all-time (career) is dropped: career averages can mislead because
        # players' levels shift over years.  Sackmann supplements only when SS
        # data is thin.
        p1_blended = get_blended_stats(
            p1_data, p1_ss_log, req.surface, req.tour,
            player_ta=player_ta,
            sackmann_stats=p1_sack_surf, sackmann_all_stats=p1_sack_all,
            recency_focused=True,
            ta_recent_stats=p1_recent_meta["stats"],
        )
        p2_blended = get_blended_stats(
            p2_data, p2_ss_log, req.surface, req.tour,
            player_ta=opponent_ta,
            sackmann_stats=p2_sack_surf, sackmann_all_stats=p2_sack_all,
            recency_focused=True,
            ta_recent_stats=p2_recent_meta["stats"],
        )

        # Inject SS ace-against-per-match (a player's ACES ALLOWED) into the
        # blended dicts so project_aces can read it directly from the stats
        # without a TA dependency. Prefer the surface-specific figure; fall back
        # to the All-surface figure when the surface pool is thin (otherwise the
        # value silently drops to a tour-average default and understates a
        # strong/weak returner). Injected for BOTH players so each side's own
        # aces-allowed is available for display and either projection direction.
        p1_ss_ace_ag = (p1_data.get(f"{req.surface}_ace_against_per_match")
                        or p1_data.get("All_ace_against_per_match"))
        p2_ss_ace_ag = (p2_data.get(f"{req.surface}_ace_against_per_match")
                        or p2_data.get("All_ace_against_per_match"))
        if p1_ss_ace_ag is not None:
            p1_blended["ace_against_per_match"] = p1_ss_ace_ag
        if p2_ss_ace_ag is not None:
            p2_blended["ace_against_per_match"] = p2_ss_ace_ag

        # Merged stats: blended is the primary source; return stats already
        # include return stats from the SS tiers in get_blended_stats.
        def _merge_with_ss(blended: dict, ss_raw: dict) -> dict:
            merged = dict(blended)
            for k in ("return_first_serve_pts_won", "return_second_serve_pts_won",
                      "bp_faced_count"):
                if merged.get(k) is None:
                    merged[k] = ss_raw.get(k)
            return merged

        p1_s = _merge_with_ss(p1_blended, p1_ss_raw)
        p2_s = _merge_with_ss(p2_blended, p2_ss_raw)

        # Competition tier for the total->P(3 sets) mapping (props._match_level).
        # The per-surface aggregates do NOT carry it — only the raw match rows do —
        # so without this every match resolved to "main" and the challenger
        # constants were dead code. Mean over the whole record, not the surface
        # split, so a player thin on this surface still classifies.
        #
        # DELIBERATELY a private key, NOT "competition_level": props.py:1620 has a
        # dormant strength-of-schedule term keyed on that name which defaults to
        # 2.5-2.5=0 because nothing ever populated it. Writing it here would switch
        # that term on for every prop as a side effect of a P(3 sets) fix — it moved
        # Sabalenka/Zhang's projected total 17.3 -> 19.6 in testing. Enabling SoS is
        # a separate decision that needs its own measurement.
        def _comp_level(data: dict):
            tiers = [m.get("comp_tier") for m in (data.get("all_matches") or [])
                     if isinstance(m.get("comp_tier"), (int, float))]
            return round(sum(tiers) / len(tiers), 3) if tiers else None
        for _sd, _raw in ((p1_s, p1_data), (p2_s, p2_data)):
            _cl = _comp_level(_raw)
            if _cl is not None:
                _sd["_comp_tier_mean"] = _cl

        # Override matches_played with unified pool count when it's higher.
        # This ensures challenger players (whose SS stats API fails) show the
        # correct match count from all sources rather than 0 or undercount.
        if p1_unified_surf and p1_unified_surf["matches"] > p1_s.get("matches_played", 0):
            p1_s["matches_played"] = p1_unified_surf["matches"]
        if p2_unified_surf and p2_unified_surf["matches"] > p2_s.get("matches_played", 0):
            p2_s["matches_played"] = p2_unified_surf["matches"]

        # ── Backfill displayed surface SERVE stats from the 52-week TA view ───
        # Sofascore's surface stats can come back empty even for a player with a
        # real surface history (e.g. Sinner's grass: Sofascore returns 0 grass
        # matches in its window, so Aces/DFs/serve% render as "—"), while Tennis
        # Abstract DOES have the matches (the projection already uses them). Fill
        # the display from the SAME 52-week TA surface view project_aces reads,
        # so the panel shows real grass numbers instead of blanks. Percentages
        # map straight across; ace/DF counts convert from per-serve-point % using
        # the tour's average service points per match. Projection math is
        # unaffected — project_aces reads TA directly and prefers it already.
        def _backfill_serve_display(s: dict, ta_props: dict, all_stats: dict,
                                    surf: str, tour: str) -> None:
            # (1) Preferred: surface-specific TA serve stats. Gate on the actual
            # data being present (ace_pct), not a "matches" key — the recent-TA
            # view stores its sample size separately, so an over-strict gate
            # silently skipped real grass data.
            tsurf = (ta_props or {}).get("surface_stats", {}).get(surf) or {}
            if tsurf:
                sp = 80.0 if tour == "ATP" else 70.0
                ap, dp = tsurf.get("ace_pct"), tsurf.get("df_pct")
                if s.get("aces") is None and ap is not None:
                    s["aces"] = round((ap / 100.0) * sp, 1)
                if s.get("double_faults") is None and dp is not None:
                    s["double_faults"] = round((dp / 100.0) * sp, 1)
                for dst, src in (("first_serve_pct", "first_in_pct"),
                                 ("first_serve_pts_won", "first_won_pct"),
                                 ("second_serve_pts_won", "second_won_pct"),
                                 ("bp_converted", "bp_conv_pct"),
                                 ("bp_saved", "bp_saved_pct")):
                    if s.get(dst) is None and tsurf.get(src) is not None:
                        s[dst] = tsurf.get(src)
            # (2) Last-resort: the player's all-surface Sofascore stats, so the
            # panel NEVER shows blanks when the surface sample is empty (e.g.
            # Sofascore returns 0 recent grass matches). All-surface is a fair
            # stand-in and far better than "--"; the projection is unaffected.
            a = all_stats or {}
            for k in ("aces", "double_faults", "first_serve_pct",
                      "first_serve_pts_won", "second_serve_pts_won",
                      "bp_converted", "bp_saved"):
                if s.get(k) is None and a.get(k) is not None:
                    s[k] = a.get(k)

        _backfill_serve_display(p1_s, player_ta_props, p1_all, req.surface, req.tour)
        _backfill_serve_display(p2_s, opponent_ta_props, p2_all, req.surface, req.tour)

        # ── Min-viable stat fallback (Steps 3 + 5): cascade surface→all-surface
        # then tour-average floor, so a fundamental stat (e.g. return games won)
        # never displays as a broken 0% for a player with real history. Runs
        # before the projection so corrected inputs flow into it too.
        _p1_surf_n = int((p1_data.get(req.surface) or {}).get("matches_played", 0) or 0)
        _p2_surf_n = int((p2_data.get(req.surface) or {}).get("matches_played", 0) or 0)
        p1_gw_est = _fill_min_viable(p1_s, p1_all, _p1_surf_n, req.tour)
        p2_gw_est = _fill_min_viable(p2_s, p2_all, _p2_surf_n, req.tour)
        if p1_gw_est or p2_gw_est:
            logger.info("MIN_VIABLE_FALLBACK | p1=%s est=%s | p2=%s est=%s",
                        req.player_name, p1_gw_est, req.opponent_name, p2_gw_est)

        # ── Opponent-quality weighting (Improvement 1): discount stats padded
        # vs weak fields. Adjusts the blended stat by the weighted/raw ratio so
        # the projection reads a quality-aware figure; raw kept for display.
        _p1_surf_log = p1_data.get(f"{req.surface}_matches", []) or []
        _p2_surf_log = p2_data.get(f"{req.surface}_matches", []) or []
        try:
            _rankings = get_current_rankings()        # {player_id: rank}, cached 7d
        except Exception:  # noqa: BLE001
            _rankings = {}

        # ── Strength-of-field flag ───────────────────────────────────────────
        # Both players' current ATP/WTA singles rank (None = unranked / outside the
        # top-500 cache). A matchup where BOTH are challenger-level — ranked worse
        # than CHALLENGER_RANK_CUTOFF, or unranked — is a challenger-vs-challenger
        # play; the board deprioritizes these below tour-level matches (they're
        # thin-data, usually unanchored, and often ITF events the resolver can't
        # grade). A client-supplied rank (req.*) wins over the cache lookup.
        def _world_rank(pid, supplied):
            if supplied:
                return int(supplied)
            try:
                return _rankings.get(int(pid))
            except (TypeError, ValueError):
                return None
        _p1_world_rank = _world_rank(req.player_id, req.player_rank)
        _p2_world_rank = _world_rank(req.opponent_id, req.opponent_rank)
        def _is_challenger(rk):
            return rk is None or rk > CHALLENGER_RANK_CUTOFF
        # Guard: only assert challenger-level when we actually have a ranking basis
        # (the cache loaded, or the client supplied ranks). A total rankings-cache
        # outage would otherwise read both ranks as None and deprioritize the ENTIRE
        # board — so on no basis, default to tour-level (never deprioritize blind).
        _rank_basis = bool(_rankings) or bool(req.player_rank) or bool(req.opponent_rank)
        _both_challenger_level = bool(_rank_basis
                                      and _is_challenger(_p1_world_rank)
                                      and _is_challenger(_p2_world_rank))
        _p1_qw, p1_qw_match_rate = _opp_quality_weighted(_p1_surf_log, _rankings)
        _p2_qw, p2_qw_match_rate = _opp_quality_weighted(_p2_surf_log, _rankings)
        _apply_quality_weighting(p1_s, _p1_qw)
        _apply_quality_weighting(p2_s, _p2_qw)
        logger.info("QUALITY_WEIGHT | p1=%s ranking_rate=%.0f%% | p2=%s rate=%.0f%%",
                    req.player_name, p1_qw_match_rate, req.opponent_name, p2_qw_match_rate)

        def _qw_inflated(s):
            for _k in ("return_bp_opportunities", "bp_converted"):
                _raw, _wt = s.get(f"{_k}_raw_avg"), s.get(f"{_k}_weighted_avg")
                if _raw and _wt and _raw > 0 and _wt < _raw * 0.85:
                    return True
            return False
        p1_stats_inflated = _qw_inflated(p1_s)

        # ── In-tournament form tier (Improvement 2): same courts/conditions ──
        if _in_tournament_blend(p1_s, _p1_surf_log, court_for_calc):
            logger.info("IN_TOURNAMENT | %s blended current-event form", req.player_name)
        _in_tournament_blend(p2_s, _p2_surf_log, court_for_calc)

        # ════════════════════════════════════════════════════════════════════
        # NEW SIGNALS — indoor/outdoor (1), H2H psychological edge (2),
        # tiebreak-rate serve dominance (3). Additive layers; computed here so
        # every downstream consumer (forward factor, projection, displays) sees
        # them. All three log their evaluation for verification.
        # ════════════════════════════════════════════════════════════════════
        # Signal 1 — indoor hard plays faster (no wind, truer bounce) → servers.
        # The caller's explicit flag wins; otherwise fall back to the name.
        _indoor_known = req.indoor if isinstance(req.indoor, bool) else             is_indoor_court(court_for_calc or req.court or "")
        is_indoor_hard = (req.surface == "Hard" and _indoor_known)
        logger.info("SIGNAL1_INDOOR | court=%r surface=%s -> indoor_hard=%s",
                    court_for_calc or req.court, req.surface, is_indoor_hard)
        # Altitude — thin air, faster serves → higher ace projection (aces only).
        # Additive ace modifier; does NOT change the CPI. Applies on any surface.
        alt_factor, alt_pct = altitude_ace_factor(court_for_calc or req.court or "")
        is_altitude = alt_pct > 0
        logger.info("ALTITUDE | court=%r -> altitude=%s (+%d%% aces)",
                    court_for_calc or req.court, is_altitude, alt_pct)

        # Signal 3 — surface tiebreak rate (serve dominance) for both players.
        p1_tb_rate = _tiebreak_rate(_p1_surf_log)
        p2_tb_rate = _tiebreak_rate(_p2_surf_log)
        logger.info("SIGNAL3_TIEBREAK | %s tb_rate=%s%% | %s tb_rate=%s%%",
                    req.player_name, p1_tb_rate, req.opponent_name, p2_tb_rate)

        # Signal 2 — H2H psychological edge on THIS surface (selected = p1).
        _h2h_surf_n = h2h_summary.get("surface_matches", 0) or 0
        _h2h_gap    = ((h2h_summary.get("surface_p1_wins", 0) or 0)
                       - (h2h_summary.get("surface_p2_wins", 0) or 0))
        h2h_psych_mult = 1.0
        h2h_psych_dir  = None
        # Set by the Break Points mixture when it has applied the indoor and H2H
        # adjustments to its own input (FREEZE_LOG 26) — the display step below
        # then must not apply them a second time.
        _bp_adj_in_mix = False
        if _h2h_surf_n >= 4 and abs(_h2h_gap) >= 3:
            _boost = 0.04 if abs(_h2h_gap) <= 5 else 0.07
            if _h2h_gap >= 3:      # p1 owns the matchup → converts better
                h2h_psych_mult, h2h_psych_dir = 1.0 + _boost, "leads"
            else:                  # p2 owns the matchup → p1 creates fewer chances
                h2h_psych_mult, h2h_psych_dir = 1.0 - _boost, "trails"
        logger.info("SIGNAL2_H2H_PSYCH | %s surface H2H gap=%+d (n=%d) -> dir=%s BP_mult=x%.2f",
                    req.player_name, _h2h_gap, _h2h_surf_n, h2h_psych_dir, h2h_psych_mult)

        # Inject identity, rank, and recent form into stats dicts so the
        # expected-sets win-prob estimator has everything it needs.
        p1_s["player_name"] = req.player_name or req.player_id
        p2_s["player_name"] = req.opponent_name or req.opponent_id
        if req.player_rank:
            p1_s["rank"] = int(req.player_rank)
        if req.opponent_rank:
            p2_s["rank"] = int(req.opponent_rank)
        # Recent form: derived from the unified surface match list (newest first)
        _p1_recent_matches = p1_data.get(f"{req.surface}_matches", []) or []
        _p2_recent_matches = p2_data.get(f"{req.surface}_matches", []) or []
        p1_s["form"] = [{"won": bool(m.get("won"))} for m in _p1_recent_matches[:10]]
        p2_s["form"] = [{"won": bool(m.get("won"))} for m in _p2_recent_matches[:10]]
        # All-surface stats — the win-prob estimator shrinks thin-sample surface
        # win rate AND serve/return toward these, so a few (or zero) grass matches
        # with corrupted stats can't invert the matchup.
        _p1_at = p1_data.get("All_all_time_stats") or {}
        _p2_at = p2_data.get("All_all_time_stats") or {}
        # Strength-of-schedule must reflect the player's CURRENT level, not their
        # whole career (a player who climbed through ITF/Challenger has a low
        # career tier but plays ATP now). Use the last-20-matches tier, falling
        # back to the 3-year then all-time average.
        _p1_recent = p1_data.get("All_last_20") or {}
        _p2_recent = p2_data.get("All_last_20") or {}
        _p1_3yr = p1_data.get("All_recent_3yr_stats") or {}
        _p2_3yr = p2_data.get("All_recent_3yr_stats") or {}
        for _s, _at, _rec, _3y in ((p1_s, _p1_at, _p1_recent, _p1_3yr),
                                   (p2_s, _p2_at, _p2_recent, _p2_3yr)):
            _s["overall_win_rate"]                    = _at.get("win_rate")
            # Surface-affinity inputs: each surface stat needs its all-surface
            # twin so affinity can measure the player against THEIR OWN baseline
            # (see surface_affinity in props.py). Without these the affinity score
            # silently falls back to win rate alone.
            _s["overall_service_games_won_pct"]       = _at.get("service_games_won_pct")
            _s["overall_return_games_won_pct"]        = _at.get("return_games_won_pct")
            _s["overall_first_serve_pts_won"]         = _at.get("first_serve_pts_won")
            _s["overall_second_serve_pts_won"]        = _at.get("second_serve_pts_won")
            _s["overall_return_first_serve_pts_won"]  = _at.get("return_first_serve_pts_won")
            _s["overall_return_second_serve_pts_won"] = _at.get("return_second_serve_pts_won")
            _s["competition_level"] = (_rec.get("competition_level")
                                       or _3y.get("competition_level")
                                       or _at.get("competition_level"))

        # ── HELD-OUT surface baseline (affinity reference) ───────────────────
        # Affinity asks "is this surface better FOR THIS PLAYER than their norm".
        # Measuring against overall_* is circular: overall INCLUDES the surface
        # being measured, so a clay specialist's clay results inflate the very
        # baseline they're compared to and every affinity shrinks toward zero.
        # The honest reference is the player's OTHER surfaces, held out.
        # Built from the raw per-match records (stat-rich only — a match with no
        # parsed statistics tells us nothing about how the surface suits them).
        for _s, _pdata in ((p1_s, p1_data), (p2_s, p2_data)):
            _held = [m for m in (_pdata.get("all_matches") or [])
                     if m.get("surface") and m.get("surface") != req.surface
                     and isinstance(m.get("aces"), (int, float))]
            _same = [m for m in (_pdata.get("all_matches") or [])
                     if m.get("surface") == req.surface
                     and isinstance(m.get("aces"), (int, float))]
            _s["surface_stat_n"] = len(_same)
            _s["heldout_stat_n"] = len(_held)
            if _held:
                _wins = sum(1 for m in _held if m.get("won"))
                _s["heldout_win_rate"] = round(_wins / len(_held) * 100, 2)
                for _pct_key, _num_f, _den_f in (
                        ("heldout_service_games_won_pct", "service_games_won", "service_games"),
                        ("heldout_return_games_won_pct",  "return_games_won",  "return_games")):
                    _n = sum(m.get(_num_f) or 0 for m in _held
                             if isinstance(m.get(_num_f), (int, float)))
                    _d = sum(m.get(_den_f) or 0 for m in _held
                             if isinstance(m.get(_den_f), (int, float)))
                    _s[_pct_key] = round(_n / _d * 100, 2) if _d > 0 else None
            # Full best-to-worst surface ranking (CHANGE 2) — each surface held
            # out of its own reference. Stored so it's auditable, not just logged.
            _s["surface_ranking"] = _surface_ranking(_pdata, _s.get("player_name", "?"))
            # SINGLE SOURCE for affinity. The ranking computes both sides of every
            # delta from RAW match records; _s's own surface stats have been
            # through quality-weighting, so letting the differential re-derive
            # affinity from _s compared a quality-weighted surface figure against
            # a raw held-out reference — apples to oranges, and it produced a
            # different number than the ranking for the same player+surface
            # (Urgesi clay: ranking -2.10, differential -15.09). Quality weighting
            # is deliberately excluded from affinity: it adjusts for OPPONENT
            # strength, which is exactly the thing affinity must not absorb — a
            # surface preference is about the player, not who they happened to face.
            _s["surface_affinity_precomputed"] = next(
                (r["affinity"] for r in _s["surface_ranking"]
                 if r["surface"] == req.surface), None)
            _rank_txt = " > ".join(
                "%s %s%s" % (r["surface"],
                             ("%+.1f" % r["affinity"]) if r["affinity"] is not None else "n/a",
                             "(n=%d)" % r["stat_n"])
                for r in _s["surface_ranking"])
            logger.info(
                "AFFINITY_BASELINE | %s | measuring %s: stat-rich=%d, held-out "
                "other-surface stat-rich=%d | held-out ref WR=%s SGW=%s RGW=%s | "
                "surface ranking (best->worst): %s",
                _s.get("player_name", "?"), req.surface, len(_same), len(_held),
                _s.get("heldout_win_rate"), _s.get("heldout_service_games_won_pct"),
                _s.get("heldout_return_games_won_pct"), _rank_txt,
            )

        # All-surface ace rate + surface ace sample size — lets project_aces
        # regress a thin-surface ace base toward the player's broader rate so one
        # high-ace match can't define a clay player's grass projection.
        _now_ts = time.time()
        for _s, _pdata, _pall in ((p1_s, p1_data, p1_all), (p2_s, p2_data, p2_all)):
            _s["overall_aces"] = _pall.get("aces")
            _surf_log = _pdata.get(f"{req.surface}_matches", []) or []
            _s["ace_surface_n"] = sum(1 for _m in _surf_log
                                      if isinstance(_m.get("aces"), (int, float)))
            # Recency-weighted ace average (half-life 120d): recent / post-injury
            # form dominates and stale matches (e.g. last year's grass peak) decay,
            # so the base reflects how the player is serving NOW, not a year ago.
            _num = _den = 0.0
            # Weighted PER-SET, not per-match. A match is not a fixed unit of
            # serving: a three-setter offers ~50% more service games than a
            # straight-sets win, so a per-match mean rewards long matches as if
            # the player had served better in them. The projector then divides
            # that by a tour-wide 2.35 sets, which never saw this player's
            # actual match lengths — the inflation compounds.
            #
            # Weighting aces/set keeps the 120d half-life exactly as it was and
            # removes the length confound at the same time. Denominator is the
            # summed weighted SETS, so this is still a proper weighted rate and
            # long matches carry the extra weight they earn, once.
            _num_sets = 0.0
            for _m in _surf_log:
                _a, _ts = _m.get("aces"), _m.get("timestamp") or 0
                _sp = _m.get("sets_played")
                if not isinstance(_a, (int, float)) or not _ts:
                    continue
                _w = 0.5 ** (max(0.0, (_now_ts - _ts) / 86400.0) / 120.0)
                _num += _w * _a
                _den += _w
                if isinstance(_sp, (int, float)) and _sp > 0:
                    _num_sets += _w * _sp
            _s["recency_weighted_aces"] = (_num / _den) if _den > 0 else None
            _s["recency_weighted_aces_per_set"] = (
                (_num / _num_sets) if _num_sets > 0 else None)

        # ── Match format: strict rules, logged for every request ────────────────
        # ATP Grand Slam MAIN DRAW → best_of_5. ATP Grand Slam QUALIFYING →
        # best_of_3. ALL WTA events → best_of_3 (no exceptions; WTA Grand Slams
        # are NEVER BO5). All ATP non-GS → best_of_3.
        _is_atp_gs   = court_for_calc in GRAND_SLAMS and req.tour == "ATP"
        # Wimbledon ATP FINAL qualifying round (3rd round) is played best-of-5 —
        # treat it like a main-draw round, not best-of-3 like the earlier qual
        # rounds. Detected from the raw court/tournament string (which carries the
        # round, e.g. "Wimbledon, London, GB, Qualifying, 3rd Round").
        _raw_court_l = (req.court or "").lower()
        _wimb_final_qual = (req.tour == "ATP" and "wimbledon" in _raw_court_l
                            and "qualif" in _raw_court_l
                            and ("3rd round" in _raw_court_l or "final" in _raw_court_l))
        _qualifying  = bool(req.qualifying) and _is_atp_gs and not _wimb_final_qual
        match_fmt    = "best_of_5" if (_is_atp_gs and not _qualifying) else "best_of_3"
        # Human-readable label for the UI/bot so the format is confirmable.
        if _is_atp_gs:
            if _wimb_final_qual:
                _round_lbl = "Final Qualifying Round"
            else:
                _round_lbl = "Qualifying" if _qualifying else "Main Draw"
            _fmt_lbl = "Best of 5" if match_fmt == "best_of_5" else "Best of 3"
            match_format_label = f"{court_for_calc} — {_round_lbl} — {_fmt_lbl}"
        else:
            match_format_label = "Best of 3"
        logger.info(
            "MATCH_FORMAT | court=%s | tour=%s | is_atp_gs=%s | qualifying=%s | match_fmt=%s",
            court_for_calc or "generic", req.tour, _is_atp_gs, _qualifying, match_fmt,
        )

        # ── Total data-availability guard (ISSUE 1) ─────────────────────────
        # "SS 0 recent" means Sofascore returned zero matches (Varnish JS
        # challenge / 403). When the unified pool (Sofascore + Sackmann) AND
        # Tennis Abstract both return nothing for a player, every component
        # below falls back to tour-average defaults and manufactures a
        # projection from no data. Refuse to project instead of guessing.
        p1_total_data = len(p1_unified or []) + (p1_blended.get("_ta_career_matches", 0) or 0)
        p2_total_data = len(p2_unified or []) + (p2_blended.get("_ta_career_matches", 0) or 0)
        p1_stale = bool(p1_data.get("_stale_cache"))
        p2_stale = bool(p2_data.get("_stale_cache"))
        logger.info(
            "DATA_AVAIL | p1=%s total=%d stale=%s | p2=%s total=%d stale=%s",
            req.player_name, p1_total_data, p1_stale,
            req.opponent_name, p2_total_data, p2_stale,
        )
        _no_data = [
            n for n, t in (
                (req.player_name or "Player 1", p1_total_data),
                (req.opponent_name or "Player 2", p2_total_data),
            ) if t == 0
        ]
        if _no_data:
            who = " and ".join(_no_data)
            logger.error("DATA_GAP_REFUSE | no match data across any source for: %s", who)
            return {
                "model_projection": None,
                "lean": None,
                "confidence": 0,
                "note": (
                    f"Unable to load player match data — Sofascore temporarily "
                    f"unavailable ({who}). Please try again in a few minutes."
                ),
                "data_unavailable": True,
            }

        # ── Limited-surface-data threshold (ISSUE 2) ─────────────────────────
        # Fewer than 10 matches on the SELECTED surface (from the unified pool)
        # flags limited data, applied consistently to both players. 10+ → none.
        p1_surface_n = (p1_unified_surf or {}).get("matches", 0) or 0
        p2_surface_n = (p2_unified_surf or {}).get("matches", 0) or 0
        player_limited_data   = p1_surface_n < 10
        opponent_limited_data = p2_surface_n < 10
        logger.info(
            "SURFACE_DATA | %s n=%d limited=%s | %s n=%d limited=%s (threshold=10)",
            req.player_name, p1_surface_n, player_limited_data,
            req.opponent_name, p2_surface_n, opponent_limited_data,
        )

        # Component trace — populated only when req.debug is set (admin
        # diagnostic). None on every normal call, which makes each _trace() call
        # inside the projectors a no-op, so this costs nothing in production.
        _ctrace = [] if req.debug else None

        # ── ONE MATCH WIN PROBABILITY FOR EVERY PROP (FREEZE_LOG 18, 2026-10-14) ──
        # Before this, each prop derived its own: Fantasy Score, Player Total
        # Games Won, Break Points Won and Aces blended the model's read with the
        # de-vigged moneyline (0.7 market / 0.3 decompressed model), while Total
        # Games, Double Faults and Break Points Saved sized their match length
        # on the model's read alone, and Break Points Saved estimated it without
        # recent form. Sakkari v Pohankova, 2026-10-14: Player Total Games Won
        # at 0.62, Total Games at 0.48, one match. The operator ruled this a
        # data bug: the match has ONE win probability and every prop uses it.
        #
        # model   the estimator every projector already calls, with form and
        #         the surface-affinity shift (the Total Games variant)
        # market  the de-vigged moneyline, read once; ignored when the next
        #         event is against somebody else
        # shared  0.7 market + 0.3 decompressed model when a moneyline exists,
        #         else the model alone — exactly the blend the mixture props
        #         used before, now handed to every projector as an override
        _mwp_detail = {}
        _mwp_p, _mwp_o, _mwp_gap = _estimate_win_prob(
            p1_s, p2_s,
            p_rank=p1_s.get("rank") or p1_s.get("currentRank"),
            o_rank=p2_s.get("rank") or p2_s.get("currentRank"),
            p_form=p1_s.get("form") or p1_s.get("recent_form"),
            o_form=p2_s.get("form") or p2_s.get("recent_form"),
            detail=_mwp_detail,
        )
        _mwp_model = max(0.02, min(0.98, float(_mwp_p) / 100.0))
        # ── THE MODEL SHARE IS THE LEVEL-CALIBRATED ELO (FREEZE_LOG 50) ──────
        # Operator, 2026-10-22: the strength measure is our Elo, recalibrated
        # across levels. On the 274 posted-pick matches that logged it, the
        # estimator above scored log loss 0.620 against 0.569 for the
        # calibrated Elo, and its 0.3 share left the blend WORSE than the
        # market alone (0.5718 v 0.5623); the calibrated share brings the blend
        # level with it. The estimator stays as the fallback when either player
        # has no rating, and its number is logged beside the one used.
        _mwp_heuristic = _mwp_model
        _mwp_source = "heuristic"
        _mwp_level = None
        try:
            from src.elo import levels as _elo_levels
            _mwp_level = _elo_levels.match_win_prob(req.player_id, req.opponent_id, req.surface, req.tour)
        except Exception:  # noqa: BLE001
            logger.debug("level-calibrated Elo unavailable", exc_info=True)
            _mwp_level = None
        if isinstance(_mwp_level, dict) and isinstance(_mwp_level.get("p"), (int, float)):
            _mwp_model = max(0.02, min(0.98, float(_mwp_level["p"])))
            _mwp_source = "elo_level"
        _match_ml = await asyncio.to_thread(
            get_match_moneyline_prob, req.player_id, req.opponent_id, req.tour,
            req.player_name or "", req.opponent_name or "")
        _mwp_market = None
        if (isinstance(_match_ml, dict) and _match_ml.get("opponent_matches") is not False
                and isinstance(_match_ml.get("market_p1"), (int, float))):
            _mwp_market = float(_match_ml["market_p1"])
        _mwp_anchored = _mwp_market is not None
        _mwp = ((WINPROB_MARKET_WEIGHT * _mwp_market
                 + (1.0 - WINPROB_MARKET_WEIGHT) * _decompress_wp(_mwp_model))
                if _mwp_anchored else _mwp_model)
        _mwp = max(0.02, min(0.98, float(_mwp)))
        logger.info("MATCH_WINPROB | %s v %s | %s | model=%.3f (%s; estimator %.3f, raw Elo %s, levels %s v %s) "
                    "market=%s shared=%.3f anchored=%s (%s)",
                    req.player_name or "player", req.opponent_name or "opp", req.prop_type,
                    _mwp_model, _mwp_source, _mwp_heuristic,
                    ("%.3f" % _mwp_level["p_raw"]) if _mwp_level else "n/a",
                    (_mwp_level or {}).get("level_player"), (_mwp_level or {}).get("level_opponent"),
                    ("%.3f" % _mwp_market) if _mwp_anchored else "None", _mwp,
                    _mwp_anchored,
                    (_match_ml.get("reason") if isinstance(_match_ml, dict) else "no data") or "ok")

        # ── H2H ON THIS MATCH'S LENGTH (FREEZE_LOG 29) ───────────────────────
        # Operator: "bo5 projections can use bo3 h2h meetings, the extra set(s)
        # just need to be accounted for". get_h2h_stat_avg sums every surface
        # meeting PER SET; here each rate becomes this match's count at its own
        # expected sets — the length the ace and DF projectors use, from the
        # match's one shared win probability and its format. A Slam meeting and
        # a best-of-three one now inform both formats on the same footing. With
        # no set counts at all, only a best-of-three projection may fall back
        # to the raw per-meeting means (they are best-of-three-length numbers).
        if isinstance(h2h_stats, dict):
            _h2h_es, _ = _expected_sets_from_gap(abs(2.0 * _mwp - 1.0) * 100.0,
                                                 match_fmt == "best_of_5")

            def _h2h_len(per_set_key, raw):
                ps = h2h_stats.get(per_set_key)
                if isinstance(ps, (int, float)):
                    return round(float(ps) * _h2h_es, 2)
                return raw if match_fmt != "best_of_5" else None

            h2h_ace_avg   = _h2h_len("ace_per_set", h2h_ace_avg)
            h2h_df_avg    = _h2h_len("df_per_set", h2h_df_avg)
            h2h_bp_avg    = _h2h_len("bp_per_set", h2h_bp_avg)
            h2h_games_avg = _h2h_len("games_per_set", h2h_games_avg)
            logger.info("H2H_LENGTH | %s | expected sets %.2f (%s) -> ace=%s df=%s bp=%s games=%s",
                        req.player_name or "player", _h2h_es, match_fmt,
                        h2h_ace_avg, h2h_df_avg, h2h_bp_avg, h2h_games_avg)

        # Run projection
        if req.prop_type == "Aces":
            # MARKET-ANCHORED MATCH LENGTH (2026-07-30). Aces scale one-for-one
            # with expected_sets, and this was the only serve prop still sizing the
            # match off the model's own win prob while FS/PTGW/BP used the de-vigged
            # moneyline. Same 0.7 market / 0.3 model blend as those props; no
            # moneyline -> blended_wp stays None and project_aces falls back to its
            # own estimate exactly as before.
            # FREEZE_LOG 18: the match's one shared win probability sizes the
            # length; the names below are kept for the shadow signal layer.
            _ace_ml = _match_ml
            _ace_mkt_wp = _mwp_market
            result = project_aces(
                p1_s, p2_s, court_for_calc, h2h_ace_avg, cpr_override=cpr,
                player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                tour=req.tour, surface=req.surface,
                match_format=match_fmt,
                trace=_ctrace,
                h2h_stat_n=h2h_stat_n,
                market_wp=_ace_mkt_wp,
                market_weight=WINPROB_MARKET_WEIGHT,
                p1_win_prob_override=_mwp,
            )
            # RATED ACES (FREEZE_LOG 29): the match's own length from Total Games
            # (one match, one length), then the ratings model. The chain above
            # stays for its display fields and as the fallback.
            _ace_tg = project_total_games(
                p1_s, p2_s, req.surface, h2h_games_avg, h2h_games_n=h2h_games_n,
                tour=req.tour, court=court_for_calc, cpr_override=cpr, match_format=match_fmt,
                player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                p1_win_prob_override=_mwp)
            _rated_proj, _rated_detail = _rated_aces(
                req, (_ace_tg or {}).get("projection"), cpr, court_for_calc, _indoor_known,
                h2h_ace_avg=h2h_ace_avg, h2h_stat_n=h2h_stat_n,
                p_win=_mwp, best_of_5=(match_fmt == "best_of_5"))
            if isinstance(_rated_proj, (int, float)):
                result["legacy_projection"] = result.get("projection")
                result["projection"] = round(_rated_proj, 1)
                result["ace_rated"] = _rated_detail
                _trace_ace = (lambda: _ctrace.append({
                    "step": len(_ctrace) + 1, "name": "rated_aces_v1",
                    "inputs": _rated_detail, "value": _rated_detail.get("multiplier"),
                    "running": round(_rated_proj, 3),
                    "note": "FREEZE_LOG 29: server aces/service game x expected service games x "
                            "returner aces allowed ^ (0.88 - 0.24 ln strength) x pace, altitude, "
                            "indoor, surface, tour — fitted on every match with statistics; "
                            "REPLACES the chain above"}) if _ctrace is not None else None)
                _trace_ace()
            else:
                result["ace_rated"] = {"ace_model": "legacy", "reason": _rated_detail}
        elif req.prop_type == "Break Points Saved":
            # A break point the OPPONENT wins is, by definition, one this player
            # failed to save — and converting a break point ends the game, so the
            # opponent's Break Points Won IS this player's breaks conceded. Rather
            # than infer breaks from the hold rate, run the existing BP Won
            # projector with the sides swapped and anchor to that. It is the
            # model's best-graded prop, and tying the two together means the two
            # markets can never contradict each other on the same match.
            _bpw_opp = project_break_points(
                p2_s, p1_s,
                player_all_stats=p2_all, opponent_all_stats=p1_all,
                h2h_bp_avg=None, cpr_override=cpr,
                player_ta=opponent_ta_props, opponent_ta=player_ta_props,
                surface=req.surface, tour=req.tour,
                match_format=match_fmt, court=court_for_calc,
                p1_win_prob_override=(1.0 - _mwp),          # FREEZE_LOG 18: the opponent's side of the same number
            )
            # The C1–C6 BASE, not the full chain (FREEZE_LOG 28): "projection" adds
            # the C7 momentum bonus (break-backs counted twice — FREEZE_LOG 26) and
            # the C8 format scale, and project_break_points_saved scales by
            # expected sets itself, so the full chain counted length twice too.
            # Every error in this anchor is multiplied by save/(1 - save) — about
            # 2.6 for a 72% saver — which is how a server whose own history is
            # 2.9 saves projected 5.7.
            _breaks = None
            if isinstance(_bpw_opp, dict):
                _breaks = (_bpw_opp.get("base_proj") if BPS_ANCHOR_BASE
                           else _bpw_opp.get("projection"))
                if not isinstance(_breaks, (int, float)):
                    _breaks = _bpw_opp.get("projection")
            logger.info("BPS_ANCHOR | %s | opponent %s projected BP won = %s "
                        "(= breaks conceded)", req.player_name or "player",
                        req.opponent_name or "opp", _breaks)
            result = project_break_points_saved(
                p1_s, p2_s, tour=req.tour, match_format=match_fmt, trace=_ctrace,
                breaks_anchor=_breaks,
                p1_win_prob_override=_mwp,                   # FREEZE_LOG 18
            )
        elif req.prop_type == "Double Faults":
            result = project_double_faults(
                p1_s, p2_s, h2h_df_avg,
                h2h_stat_n=h2h_stat_n,
                player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                tour=req.tour, surface=req.surface,
                match_format=match_fmt,
                court=court_for_calc,
                p1_win_prob_override=_mwp,                   # FREEZE_LOG 18
            )
            # ── SHADOW: the serve-level model `df-serve-1` (FREEZE_LOG 32) ───
            # Computed on every pricing, on the match's own Total Games length,
            # and recorded with the priced play for the pre-registered forward
            # test. It moves NO posted number: the projection, lean and
            # confidence above stay the current chain's until the test is won.
            try:
                from src import df_ratings as _dfr
                _df_tg = project_total_games(
                    p1_s, p2_s, req.surface, h2h_games_avg, h2h_games_n=h2h_games_n,
                    tour=req.tour, court=court_for_calc, cpr_override=cpr, match_format=match_fmt,
                    player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                    p1_win_prob_override=_mwp)
                _dfs, _dfs_why = _dfr.project(req, (_df_tg or {}).get("projection"), cpr,
                                              court_for_calc, _indoor_known, req.prop_line)
                result["df_shadow"] = _dfs if _dfs else {"model": _dfr.MODEL, "reason": _dfs_why}
                if _dfs:
                    logger.info("DF_SHADOW | %s v %s | %s | mean %.2f P(over %s) %s | first %.1f%% "
                                "miss/2nd %.1f%% | chain %s",
                                req.player_name or "player", req.opponent_name or "opp", _dfr.MODEL,
                                _dfs["mean"], req.prop_line, _dfs["p_over"], _dfs["first_serve_pct"],
                                _dfs["second_serve_miss_pct"], result.get("projection"))
            except Exception:  # noqa: BLE001 — a shadow must never cost a projection
                logger.exception("DF_SHADOW failed (ignored)")
        elif req.prop_type == "Total Games":
            result = project_total_games(
                p1_s, p2_s, req.surface, h2h_games_avg,
                h2h_games_n=h2h_games_n,
                tour=req.tour, court=court_for_calc, cpr_override=cpr,
                match_format=match_fmt,
                player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                p1_win_prob_override=_mwp,                   # FREEZE_LOG 18
            )
            # ── SPORTSBOOK TOTAL-GAMES ANCHOR ────────────────────────────────
            # Sofascore's "Total games won" O/U is the sharp market's expected
            # match total. Blend the model projection toward the book line
            # (blended = w·book + (1−w)·model) so the number tracks the market
            # while still voicing a model edge. No book market -> model-only,
            # flagged unanchored. A gap of > TG_DIVERGENCE_GAMES between model
            # and book raises a divergence flag (surfaced, not auto-suppressed).
            _tg_model_proj = float(result.get("projection") or 0.0)
            _tg_line = await asyncio.to_thread(
                get_match_total_games_line,
                req.player_id, req.opponent_id, req.tour)
            _tg_book = (_tg_line or {}).get("book_line")
            if _tg_book is not None and _tg_model_proj > 0:
                _tg_blended = (TG_MARKET_WEIGHT * float(_tg_book)
                               + (1.0 - TG_MARKET_WEIGHT) * _tg_model_proj)
                result["projection"] = round(_tg_blended, 1)
                result["tg_book_line"] = float(_tg_book)
                result["tg_model_proj"] = round(_tg_model_proj, 1)
                result["tg_blended_proj"] = round(_tg_blended, 1)
                result["tg_book_over_prob"] = _tg_line.get("over_prob")
                result["tg_book_under_prob"] = _tg_line.get("under_prob")
                result["tg_anchored"] = True
                # Edge vs the PrizePicks line the user is actually betting.
                if req.prop_line is not None:
                    result["tg_book_edge"] = round(_tg_blended - float(req.prop_line), 2)
                result["tg_divergent"] = abs(_tg_model_proj - float(_tg_book)) > TG_DIVERGENCE_GAMES
            else:
                result["tg_anchored"] = False
                result["tg_divergent"] = False
                # Unanchored guard: no market total to correct the model, so the
                # projection stands alone — riskier. Cut confidence so marginal
                # unanchored TG drops off the board (this is where TG lost most).
                if isinstance(result.get("confidence"), (int, float)):
                    result["confidence"] = max(0.0, result["confidence"] - TG_UNANCHORED_CONF_PENALTY)
                    logger.info("TG_UNANCHORED | %s | no market total — conf -%.0f -> %s",
                                req.player_name or "player", TG_UNANCHORED_CONF_PENALTY,
                                result["confidence"])
        elif req.prop_type == "Fantasy Score":
            # FS is a COMPOSITE: it needs the player's ace + DF projections and the
            # match set structure (win prob + expected sets), then runs the
            # scenario mixture. The component projectors are called here purely to
            # feed FS — none of their own math changes.
            _ace_r = project_aces(
                p1_s, p2_s, court_for_calc, h2h_ace_avg, cpr_override=cpr,
                player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                tour=req.tour, surface=req.surface, match_format=match_fmt,
                h2h_stat_n=h2h_stat_n,
                p1_win_prob_override=_mwp,                   # FREEZE_LOG 18
            )
            _df_r = project_double_faults(
                p1_s, p2_s, h2h_df_avg, h2h_stat_n=h2h_stat_n,
                player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                tour=req.tour, surface=req.surface, match_format=match_fmt,
                court=court_for_calc,
                p1_win_prob_override=_mwp,                   # FREEZE_LOG 18
            )
            _tg_r = project_total_games(
                p1_s, p2_s, req.surface, h2h_games_avg, h2h_games_n=h2h_games_n,
                tour=req.tour, court=court_for_calc, cpr_override=cpr, match_format=match_fmt,
                player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                p1_win_prob_override=_mwp,                   # FREEZE_LOG 18
            )
            # ── MARKET WIN-PROB ANCHOR (1A) ──────────────────────────────────
            # The model systematically underrates favourites. De-vig the two-way
            # moneyline of the upcoming Sofascore event into a market win prob and
            # blend: blended = w·market + (1−w)·model. No moneyline -> model-only,
            # flagged 'unanchored' (confidence capped at 70 downstream). The blended
            # prob feeds the mixture, so P(3 sets|win/lose) and the whole scenario
            # distribution shift consistently.
            #
            # THIS RUNS BEFORE THE GAMES MARGIN, and that ordering is the point.
            # The margin is built from the Total Games projection, which is itself
            # a function of the win probability. Computing the margin first meant
            # it described the UNANCHORED match while the scenario probabilities
            # below described the ANCHORED one — the same self-contradiction PTGW
            # had, where match length and scenarios disagreed about who was
            # favoured. Anchoring first, then re-deriving the total, keeps one
            # match behind both halves of the projection.
            # FREEZE_LOG 18: the match's one shared win probability. The names
            # are kept — the response fields and the shadow layer read them.
            _model_wp = _mwp_model
            _ml = _match_ml
            _mkt_wp = _mwp_market
            _anchored = _mwp_anchored
            _blended_wp = _mwp
            logger.info("FS_WINPROB | %s | model=%.3f market=%s blended=%.3f anchored=%s (%s)",
                        req.player_name or "player", _model_wp,
                        ("%.3f" % _mkt_wp) if _anchored else "None",
                        _blended_wp, _anchored,
                        (_ml.get("reason") if isinstance(_ml, dict) else "no data") or "ok")
            if _anchored:
                _tg_anchored_fs = project_total_games(
                    p1_s, p2_s, req.surface, h2h_games_avg, h2h_games_n=h2h_games_n,
                    tour=req.tour, court=court_for_calc, cpr_override=cpr, match_format=match_fmt,
                    player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                    p1_win_prob_override=_blended_wp,
                )
                logger.info("FS_LENGTH | model_total=%.1f -> anchored_total=%.1f "
                            "(win_prob %.3f)",
                            float(_tg_r.get("projection") or 0),
                            float(_tg_anchored_fs.get("projection") or 0), _blended_wp)
                _tg_r = _tg_anchored_fs

            # ── THE ACES PROP'S OWN NUMBER (FREEZE_LOG 29) ───────────────────
            # Operator: aces were "under projecting at most times, causing
            # fantasy score projections to be off". FS read the old chain's
            # aces, which the Aces prop then moved again (indoor, altitude,
            # bias) — two ace numbers for one player in one match. FS now takes
            # the rated ace projection on this match's own length, plus the
            # Aces prop's bias correction when one has been measured, so the
            # two props carry the same aces.
            _fs_rated, _fs_rated_detail = _rated_aces(
                req, _tg_r.get("projection"), cpr, court_for_calc, _indoor_known,
                h2h_ace_avg=h2h_ace_avg, h2h_stat_n=h2h_stat_n,
                p_win=_blended_wp, best_of_5=(match_fmt == "best_of_5"))
            # The point-level model's spread and double faults (FREEZE_LOG 49):
            # Fantasy Score takes the full distribution of both counts.
            _fs_ace_var = _fs_df_var = None
            if (isinstance(_fs_rated, (int, float)) and isinstance(_fs_rated_detail, dict)
                    and str(_fs_rated_detail.get("ace_model") or "").startswith("ace_points")):
                _fs_ace_var = _fs_rated_detail.get("ace_var")
                if isinstance(_fs_rated_detail.get("double_faults"), (int, float)):
                    _df_r = dict(_df_r, projection=round(_fs_rated_detail["double_faults"], 2),
                                 df_model=_fs_rated_detail.get("ace_model"))
                    _fs_df_var = _fs_rated_detail.get("df_var")
            # ── FANTASY SCORE'S DOUBLE FAULTS (FREEZE_LOG 65) ────────────────
            # The returner-aware serve-level model (df-serve-1, FREEZE_LOG 32) on
            # this match's own length replaces the point model's count here, with
            # its negative-binomial variance (operator, 2026-10-26: "Switch FS
            # now"). The mixture then splits it by scenario — a straight-sets win
            # carries fewer double faults than a lost decider — from the service
            # games it was built on (df_svc = Total Games / 2). The posted Double
            # Faults prop keeps its own chain until its 11/02 test.
            _fs_df_svc = None
            try:
                from src import df_ratings as _dfr_fs
                _fs_dfs, _fs_dfs_why = _dfr_fs.project(req, _tg_r.get("projection"), cpr,
                                                       court_for_calc, _indoor_known, None)
                if _fs_dfs and isinstance(_fs_dfs.get("mean"), (int, float)):
                    _fs_dfm = float(_fs_dfs["mean"])
                    _df_r = dict(_df_r, projection=round(_fs_dfm, 2), df_model=_dfr_fs.MODEL)
                    _fs_df_var = _fs_dfm + float(_fs_dfs.get("nb_alpha") or _dfr_fs.NB_ALPHA) * _fs_dfm ** 2
                else:
                    logger.info("FS_DF | %s | df-serve unavailable (%s) — point model kept",
                                req.player_name or "player", _fs_dfs_why)
            except Exception:  # noqa: BLE001 — never cost the projection
                logger.exception("FS_DF | df-serve failed — point model kept")
            if isinstance(_tg_r.get("projection"), (int, float)) and _tg_r["projection"] > 0:
                _fs_df_svc = float(_tg_r["projection"]) / 2.0
            _fs_levels = _level_pair(req)
            if isinstance(_fs_rated, (int, float)):
                _fs_ace_bias = 0.0
                if _BIAS_CORRECTION_ON:
                    try:
                        _b = _prop_bias_cached().get("Aces")
                        _fs_ace_bias = float(_b) if isinstance(_b, (int, float)) else 0.0
                    except Exception:  # noqa: BLE001
                        _fs_ace_bias = 0.0
                logger.info("FS_ACES | %s | chain %.2f -> rated %.2f (+ bias %+.2f)",
                            req.player_name or "player", float(_ace_r.get("projection") or 0),
                            _fs_rated, _fs_ace_bias)
                _ace_r = dict(_ace_r, projection=round(max(0.0, _fs_rated + _fs_ace_bias), 2),
                              ace_rated=_fs_rated_detail)

            # ── FS GAMES-MARGIN from HOLDS + BREAK-POINTS-WON (capper method) ──
            # The FS games swing is who holds and who breaks — not a tour average.
            # games_won  = service_games·player_hold% + BP_won (the BP projection)
            # games_lost = service_games·opp_hold%    + service games lost (opp
            #              break points = player's non-holds). service_games ≈ half
            #              the match total. The margin shifts every FS scenario in
            #              props.fantasy_score_mixture. None (missing inputs) -> the
            #              prior generic-fit behaviour.
            _fs_bp_r = project_break_points(
                p1_s, p2_s, cpr_override=cpr, tour=req.tour, surface=req.surface,
                match_format=match_fmt, court=court_for_calc,
                player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                # The match's ONE shared win probability (FREEZE_LOG 18) — this
                # call was the one left on the model's own read (FREEZE_LOG 27).
                p1_win_prob_override=_mwp)
            _fs_total = _tg_r.get("projection")
            # ── HOLD RATES ADJUSTED FOR THIS OPPONENT, NOT THE FIELD ─────────
            # These were raw season hold rates, i.e. each player measured against
            # their AVERAGE opponent. In a mismatch that is the wrong number on
            # both sides at once: Pegula holds ~90% against the world #110, not
            # her season 70%, and the margin built from those rates put a 98%
            # favourite at a 7-6 7-6 scoreline.
            #
            # log5 combines each player's rate with the other's complementary
            # rate and divides out the tour baseline, so an average opponent
            # returns the rate unchanged and only a genuine mismatch moves it.
            _fs_hp_raw = p1_s.get("service_games_won_pct")
            _fs_ho_raw = p2_s.get("service_games_won_pct")
            _fs_hp = opponent_adjusted_hold(
                _fs_hp_raw, p2_s.get("return_games_won_pct"), req.tour)
            _fs_ho = opponent_adjusted_hold(
                _fs_ho_raw, p1_s.get("return_games_won_pct"), req.tour)
            if (isinstance(_fs_hp, (int, float)) and isinstance(_fs_hp_raw, (int, float))
                    and abs(_fs_hp - _fs_hp_raw) > 0.05):
                logger.info("FS_HOLD_ADJ | %s | hold %.1f -> %.1f | opp hold %.1f -> %.1f",
                            req.player_name or "player", _fs_hp_raw, _fs_hp,
                            _fs_ho_raw if isinstance(_fs_ho_raw, (int, float)) else -1,
                            _fs_ho if isinstance(_fs_ho, (int, float)) else -1)
            _fs_bp_won = _fs_bp_r.get("projection")
            # Breakability (shared 3-set overlay): mean service-hold fraction.
            _fs_mean_hold = (((_fs_hp + _fs_ho) / 2.0) / 100.0
                             if isinstance(_fs_hp, (int, float)) and isinstance(_fs_ho, (int, float))
                             else None)
            # Hold ASYMMETRY — a separate axis from the level. 70/70 and 85/55
            # average the same but are different matches (grind vs blowout), and
            # the gap moves decider rate harder than the level does.
            _fs_hold_gap = (abs(_fs_hp - _fs_ho) / 100.0
                            if isinstance(_fs_hp, (int, float)) and isinstance(_fs_ho, (int, float))
                            else None)
            _fs_games_margin = None
            _fs_games_error = None      # games_won+games_lost − total; see below
            if all(isinstance(x, (int, float)) for x in (_fs_total, _fs_hp, _fs_ho, _fs_bp_won)) and _fs_total > 0:
                _fs_S = _fs_total / 2.0                     # each player serves ~half the games
                _fs_hp_f, _fs_ho_f = _fs_hp / 100.0, _fs_ho / 100.0
                _fs_gw = _fs_S * _fs_hp_f + _fs_bp_won                    # holds + breaks
                _fs_gl = _fs_S * _fs_ho_f + _fs_S * (1.0 - _fs_hp_f)      # opp holds + player's service losses
                _fs_games_margin = _fs_gw - _fs_gl
                # NOTE (2026-09-01): replacing the BP term with the accounting
                # identity S*(1-opp_hold) was tried and REVERTED. The identity
                # argument is sound -- games won plus games lost must equal the
                # match total, which forces that term -- but the diagnostic behind
                # it compared bp_base_proj (the C1-C6 SUB-TOTAL shipped in the API
                # response) against the implied breaks, while the value actually
                # used here is project_break_points()["projection"], the full
                # chain. The measured "-3.97 break under-credit" was therefore the
                # wrong field, and live the change moved FS projections DOWN 1-2
                # rather than up ~4 as predicted -- degrading projection accuracy
                # on a prop that wins 59.8%. Redo the measurement against the
                # right field before attempting this again.
                # ── GAMES-ACCOUNTING ERROR, MEASURED AND SURFACED (2026-09-24)
                # games_won + games_lost MUST equal the match total — it is an
                # identity, not a modelling choice. It does not hold here,
                # because games_won takes its break term from the Break Points
                # Won chain while games_lost takes its from opponent hold, and
                # nothing reconciles the two. Substituting BP_won -> S*(1-ho)
                # forces it, was tried on 2026-09-01, and was reverted.
                #
                # Re-measured 2026-09-24 against the RIGHT field (the full
                # project_break_points chain, not bp_base_proj) over 14 live
                # matchups: mean gap only -0.71 breaks, BUT sd 1.76 and a range
                # of -2.63 to +3.30. So there is no large systematic bias to
                # correct — the defect is VARIANCE, and any one match can be
                # 2-3 games incoherent. Volynets/Birrell was +3.30, which is
                # what let "Volynets over 19 fantasy" and "Birrell over 9.5
                # games" onto the same board.
                #
                # Published rather than silently corrected: a number this
                # unstable should not be patched by a constant, and the board
                # now refuses to stack props from one match regardless.
                _fs_games_error = (_fs_gw + _fs_gl) - _fs_total
                logger.info("FS_GAMES_MARGIN | %s | total=%.1f hold=%.0f%%/%.0f%% BP_won=%.2f "
                            "-> games %.1f-%.1f margin=%+.2f | ACCOUNTING_ERROR=%+.2f",
                            req.player_name or "player",
                            _fs_total, _fs_hp, _fs_ho, _fs_bp_won, _fs_gw, _fs_gl,
                            _fs_games_margin, _fs_games_error)
                if abs(_fs_games_error) > 2.0:
                    logger.warning(
                        "FS_INCOHERENT | %s vs %s | games %.1f+%.1f=%.1f but total=%.1f "
                        "(error %+.2f) — Fantasy Score is off the scoreline by ~%.1f pts",
                        req.player_name or "player", req.opponent_name or "opp",
                        _fs_gw, _fs_gl, _fs_gw + _fs_gl, _fs_total,
                        _fs_games_error, abs(_fs_games_error))
            result = project_fantasy_score(
                p_sel=max(0.02, min(0.98, _blended_wp)),
                ace_proj=_ace_r.get("projection"),
                df_proj=_df_r.get("projection"),
                expected_sets=_tg_r.get("expected_sets"),
                prop_line=req.prop_line,
                tour=req.tour, match_format=match_fmt,
                player_name=req.player_name or "player",
                player_games_margin=_fs_games_margin,
                mean_hold=_fs_mean_hold,
                hold_gap=_fs_hold_gap,
                trace=_ctrace,
                ace_var=_fs_ace_var, df_var=_fs_df_var,
                levels=_fs_levels, df_svc=_fs_df_svc,
            )
            result["fs_df_model"] = _df_r.get("df_model") or "chain"
            result["fs_df_svc"] = round(_fs_df_svc, 2) if _fs_df_svc else None
            result["fs_levels"] = ([round(x, 3) for x in _fs_levels] if _fs_levels else None)
            # Carry win prob forward for the guard/display, like PTGW does.
            for _k in ("p1_win_prob", "p2_win_prob"):
                result.setdefault(_k, _tg_r.get(_k))
            result["fs_model_wp"] = round(_model_wp, 4)
            result["fs_market_wp"] = round(_mkt_wp, 4) if _anchored else None
            result["fs_blended_wp"] = round(_blended_wp, 4)
            result["fs_anchored"] = _anchored
            # Surface the FS drivers so the display can show what composed the number:
            # the player's projected aces, projected double faults, and the match's
            # expected set count. (FS = 10 + games_margin + 3·set_margin + 0.5·(aces−DF),
            # so these three are exactly the visible levers.)
            result["fs_ace_proj"] = _ace_r.get("projection")
            # Which ace model fed this Fantasy Score (FREEZE_LOG 29) — the
            # rated detail, or why the old chain was used instead.
            result["fs_ace_rated"] = (_fs_rated_detail if isinstance(_fs_rated, (int, float))
                                      else {"ace_model": "legacy", "reason": _fs_rated_detail})
            result["fs_df_proj"] = _df_r.get("projection")
            result.setdefault("expected_sets", _tg_r.get("expected_sets"))
            result.setdefault("competitiveness", _tg_r.get("competitiveness"))
        else:  # Break Points Won  OR  Player Total Games Won (both use the BP model)
            # All-surface player stats for Step 9 sanity check
            _p1_all_at = p1_data.get("All_all_time_stats") or {}
            p1_all_ref = {
                "bp_converted":                _p1_all_at.get("bp_converted"),
                "return_bp_opportunities":     _p1_all_at.get("return_bp_opportunities"),
                "return_bp_converted":         _p1_all_at.get("return_bp_converted"),
                "bp_faced_count":              _p1_all_at.get("bp_faced_count"),
                "return_first_serve_pts_won":  _p1_all_at.get("return_first_serve_pts_won"),
                "return_second_serve_pts_won": _p1_all_at.get("return_second_serve_pts_won"),
                "return_games_won_pct":        _p1_all_at.get("return_games_won_pct"),  # C2 career baseline
                "service_games_won_pct":       _p1_all_at.get("service_games_won_pct"),
            }
            if not p1_all_ref["bp_converted"] and player_ta:
                _ta_all = (player_ta.get("surface_stats") or {}).get("All") or {}
                p1_all_ref["bp_converted"] = _ta_all.get("bp_conv_pct")

            # All-surface opponent stats (for opponent opportunity blending)
            _p2_all_at = p2_data.get("All_all_time_stats") or {}
            p2_all_ref = {
                "bp_converted":                _p2_all_at.get("bp_converted"),
                "return_bp_opportunities":     _p2_all_at.get("return_bp_opportunities"),
                "bp_faced_count":              _p2_all_at.get("bp_faced_count"),
                "matches_played":              _p2_all_at.get("matches_played", 0),
                "return_first_serve_pts_won":  _p2_all_at.get("return_first_serve_pts_won"),
                "return_second_serve_pts_won": _p2_all_at.get("return_second_serve_pts_won"),
            }

            # ── BP quality-of-server adjustment (Break Points prop only) ──────
            # Gated on the BP prop so Player Total Games Won — which reuses
            # bp_result for its breaks component — is left exactly as before.
            is_bp_prop = (req.prop_type == "Break Points Won")
            bp_qadj = bp_raw_gen = None
            _q_res = _q_tot = 0
            bp_forward_factor = 1.0
            if is_bp_prop:
                _bp_surf_matches = p1_data.get(f"{req.surface}_matches", []) or []
                bp_qadj, bp_raw_gen, _q_res, _q_tot = await _bp_quality_adjusted_generated(
                    _bp_surf_matches, req.surface, req.tour,
                )
                # Cache depth behind the quality adjustment — surfaced so a
                # thin-cache computation is visible in the trace rather than
                # silently running on neutral weights.
                if _ctrace is not None:
                    _ctrace.append({
                        "step": len(_ctrace) + 1, "name": "quality_adj_cache_depth",
                        "inputs": {"opponents_resolved": _q_res,
                                   "opponents_total": _q_tot,
                                   "raw_bp_generated": bp_raw_gen},
                        "value": bp_qadj, "running": bp_qadj,
                        "note": ("CACHE-ONLY: %d/%d opponents resolved from cache "
                                 "(%.0f%%); the rest take a neutral 1.0 weight. No "
                                 "fetch is awaited, so this is a pure function of "
                                 "cache state, never of fetch timing. Feeds C1."
                                 % (_q_res, _q_tot,
                                    (_q_res / _q_tot * 100) if _q_tot else 0.0)),
                    })
                _opp_sgw = (p2_s or {}).get("service_games_won_pct")
                if _opp_sgw is None:
                    _opp_sgw = (p2_data.get("All") or {}).get("service_games_won_pct")
                # Tour-relative (FREEZE_LOG 28): strong = above the tour's average
                # hold, weak = 15 below it — ATP 80/65 as before, WTA 68/53. The
                # ATP cut-offs read most WTA servers as weak (x1.10).
                _hold_ref = _BP_TOUR_HOLD_REF.get(str(req.tour or "ATP").upper(), 80.0)
                if _opp_sgw is not None and _opp_sgw > _hold_ref:
                    bp_forward_factor = 0.85    # strong server → fewer chances created
                elif _opp_sgw is not None and _opp_sgw < _hold_ref - 15.0:
                    bp_forward_factor = 1.10    # weak server → more chances created
                # Imp 1 forward factor: harder to create chances vs elite
                # opponents. Prefer the request rank; fall back to current rankings.
                _cur_opp_rank = req.opponent_rank
                if _cur_opp_rank is None and req.opponent_id:
                    try:
                        _cur_opp_rank = _rankings.get(int(req.opponent_id))
                    except (TypeError, ValueError):
                        _cur_opp_rank = None
                if _cur_opp_rank is not None and _cur_opp_rank <= 20:
                    bp_forward_factor *= 0.90
                elif _cur_opp_rank is not None and _cur_opp_rank > 100:
                    bp_forward_factor *= 1.10

                # Signal 3 — opponent tiebreak rate as a BP-opportunity signal.
                # A very low tiebreak rate (<15%) means the opponent's sets end
                # decisively: cross-reference hold % to tell vulnerable from
                # dominant. Low TB + low hold → broken often → more chances;
                # low TB + high hold → crushing on serve → fewer chances.
                if p2_tb_rate is not None and p2_tb_rate < 15.0 and _opp_sgw is not None:
                    if _opp_sgw < _hold_ref - 15.0:
                        bp_forward_factor *= 1.08
                        logger.info("SIGNAL3_BP_OPP | opp tb=%.0f%% + low hold %.0f%% -> vulnerable, +8%% opps", p2_tb_rate, _opp_sgw)
                    elif _opp_sgw > _hold_ref:
                        bp_forward_factor *= 0.92
                        logger.info("SIGNAL3_BP_OPP | opp tb=%.0f%% + high hold %.0f%% -> dominant, -8%% opps", p2_tb_rate, _opp_sgw)
                # ONE SIGNAL, ONE RANGE (FREEZE_LOG 28): hold, rank and tiebreak
                # rate are three proxies for the same thing — this server's quality
                # — and they multiplied to as much as x1.31 / x0.70. Together they
                # may say no more than the hold signal alone can (0.85 - 1.10).
                bp_forward_factor = max(0.85, min(1.10, bp_forward_factor))

            bp_result = project_break_points(
                p1_s, p2_s,
                player_all_stats=p1_all_ref,
                opponent_all_stats=p2_all_ref,
                h2h_bp_avg=h2h_bp_avg,
                cpr_override=cpr,
                h2h_match_count=h2h_surf_matches,
                player_ta=player_ta_props,
                opponent_ta=opponent_ta_props,
                surface=req.surface,
                tour=req.tour,
                opp_ss_matches=p2_blended.get("_ss_recent_matches", 0),
                match_format=match_fmt,
                court=court_for_calc,
                bp_prop_mode=is_bp_prop,
                bp_generated_quality_adj=bp_qadj,
                bp_generated_raw=bp_raw_gen,
                bp_forward_server_factor=bp_forward_factor,
                trace=_ctrace,
                p1_win_prob_override=_mwp,                   # FREEZE_LOG 18
            )

            if req.prop_type == "Player Total Games Won":
                # Combine the player's holds (from the combined Total Games
                # projection) with their breaks (the BP-won projection).
                tg_result = project_total_games(
                    p1_s, p2_s, req.surface, h2h_games_avg,
                    h2h_games_n=h2h_games_n,
                    tour=req.tour, court=court_for_calc, cpr_override=cpr,
                    match_format=match_fmt,
                    player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                    p1_win_prob_override=_mwp,               # FREEZE_LOG 18
                )
                # ── MARKET WIN-PROB ANCHOR (same as FS) ───────────────────────
                # FREEZE_LOG 18: the match's one shared win probability. The
                # names are kept — response fields and the shadow layer read them.
                _ptgw_model_wp = _mwp_model
                _ptgw_ml = _match_ml
                _ptgw_mkt_wp = _mwp_market
                _ptgw_anchored = _mwp_anchored
                _ptgw_blended = _mwp
                logger.info("PTGW_WINPROB | %s | model=%.3f market=%s blended=%.3f anchored=%s",
                            req.player_name or "player", _ptgw_model_wp,
                            ("%.3f" % _ptgw_mkt_wp) if _ptgw_anchored else "None",
                            _ptgw_blended, _ptgw_anchored)
                # ── RECOMPUTE THE LENGTH ON THE SAME PROBABILITY ─────────────
                # The scenario mixture keys off the market-anchored blend while
                # the length above was built from the model's own read, so the
                # two halves of one projection could describe different matches.
                # Oliynykova/Andreeva: the mixture had her at 8% and the length
                # model returned ~24 games for a match that went 13.
                if _ptgw_anchored:
                    _tg_anchored = project_total_games(
                        p1_s, p2_s, req.surface, h2h_games_avg,
                        h2h_games_n=h2h_games_n,
                        tour=req.tour, court=court_for_calc, cpr_override=cpr,
                        match_format=match_fmt,
                        player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                        p1_win_prob_override=_ptgw_blended,
                    )
                    logger.info("PTGW_LENGTH | model_total=%.1f -> anchored_total=%.1f "
                                "(win_prob %.3f)",
                                float(tg_result.get("projection") or 0),
                                float(_tg_anchored.get("projection") or 0),
                                _ptgw_blended)
                    tg_result = _tg_anchored
                result = project_player_games_won(
                    p1_s, p2_s, req.surface, cpr,
                    games_combined=tg_result.get("projection"),
                    bp_won=bp_result.get("projection"),
                    p1_win_prob=max(2.0, min(98.0, _ptgw_blended * 100.0)),
                    p2_win_prob=tg_result.get("p2_win_prob"),
                    expected_sets=tg_result.get("expected_sets"),
                    tour=req.tour, match_format=match_fmt,
                    prop_line=req.prop_line,
                    trace=_ctrace,
                    levels=_level_pair(req),                 # FREEZE_LOG 65
                )
                result["ptgw_model_wp"] = round(_ptgw_model_wp, 4)
                result["ptgw_market_wp"] = round(_ptgw_mkt_wp, 4) if _ptgw_anchored else None
                result["ptgw_blended_wp"] = round(_ptgw_blended, 4)
                result["ptgw_anchored"] = _ptgw_anchored
                result["ptgw_blended_wp"] = round(_ptgw_blended, 4)
                # Carry the affinity differential + win prob forward. PTGW's own
                # projector doesn't compute them — it consumes the Total Games
                # projection's — but the underdog games-won confidence penalty
                # below needs both.
                for _k in ("p_affinity", "o_affinity", "affinity_gap",
                           "affinity_shift", "p1_win_prob", "p2_win_prob"):
                    result.setdefault(_k, tg_result.get(_k))
            else:
                result = bp_result
                # ── A2: BP FOUR-SCENARIO OUTCOME MIXTURE (7/23 audit) ─────────
                # The C1–C7 chain yields an outcome-BLIND breaks LEVEL (base_proj).
                # The SAME level implies very different P(over) by outcome: breaks-
                # in-a-win are matchup-wide, breaks-in-a-loss are floor-compressed.
                # Recondition base_proj on the market-anchored win prob via the same
                # scenario mixture as PTGW/FS (winners full matchup scale, losers
                # damped by BP_LOSS_MATCHUP_WEIGHT). Supersedes C8. Aces/DF live in a
                # different branch entirely and are byte-for-byte untouched.
                # base_proj on the result dict is C1–C6 ONLY — the C7 momentum
                # bonus is a separate additive field applied after it. Passing
                # base_proj straight in therefore dropped C7 entirely and the
                # mixture rescaled off a level the chain had already moved past
                # (Bergs/Báez 2026-08-05: chain 1.97, mixture rescaled from 1.59
                # and returned 1.5 against an opponent-implied ~2.06 — the play
                # lost). C8 stays excluded on purpose: the S1–S4 scenarios model
                # match length themselves, so applying both would double-count it.
                _bp_base_c6 = bp_result.get("base_proj")
                _bp_momentum = bp_result.get("momentum_bonus")
                # ── C7 LEAVES THE MIXTURE INPUT (2026-10-18, FREEZE_LOG 26) ──────
                # The 8/5 reasoning above held the CHAIN constant and asked the
                # mixture to keep up with it. But the mixture's scale is
                # base / _BP_BASE_POP, and _BP_BASE_POP (2.01 ATP, 3.96 WTA) is the
                # population's REAL breaks per match — break-backs included. C1×C3
                # (chances × conversion) is already real breaks; adding C7 (20-28%
                # of the opponent's breaks) on top counts the break-backs twice.
                # Measured on 79 live matchups (10/17): the average board
                # matchup scaled 1.36 (ATP) / 1.25 (WTA) with C7, 1.13 / 1.10
                # without — an exactly average player was priced as a strong
                # breaker. C7 stays in the payload for the breakdown.
                # BP_MIX_WITH_MOMENTUM=1 restores the 8/5 behaviour.
                _bp_base = _bp_base_c6
                if (BP_MIX_WITH_MOMENTUM and isinstance(_bp_base_c6, (int, float))
                        and isinstance(_bp_momentum, (int, float))):
                    _bp_base = _bp_base_c6 + _bp_momentum
                # ── THE OPPONENT-ADJUSTED BREAK LEVEL, ATP (FREEZE_LOG 51) ──────
                # Breaks per return game from a corpus replay that weighs every
                # break by the server it came against and every break conceded
                # by the returner it came against (src/bp_points), replacing the
                # C1-C6 chain's unadjusted per-player averages. On the 153
                # posted picks that logged the chain, ATP Brier 0.281 -> 0.221;
                # WTA lost (0.269 -> 0.274) and keeps the chain. Its rate is
                # already indoor/outdoor-hard specific, so the indoor 0.96 below
                # is not applied on top. The chain still runs: its number is
                # logged (bp_chain_base) and stands whenever a side has no
                # statistics. BP_POINTS=0 restores the chain everywhere.
                # FREEZE_LOG 119: with BP_WTA_CVC on, a WOMEN'S Challenger v
                # Challenger match (both players below level 1.5, qualifying
                # rounds included) takes this rate too; matchup() returns None
                # for every other WTA match, so the chain stands there. The
                # WTA elastic mixture below is unchanged (no level split).
                _bp_joint = None
                _bp_level = None          # FREEZE_LOG 114: the match level for the mixture's split
                try:
                    from src import bp_points as _bpp
                    _bp_joint = _bpp.matchup(req.player_id, req.opponent_id, req.surface, req.tour,
                                             indoor=bool(_indoor_known),
                                             best_of_5=(match_fmt == "best_of_5"))
                except Exception:  # noqa: BLE001 — the chain stands
                    logger.debug("bp points unavailable", exc_info=True)
                    _bp_joint = None
                if isinstance(_bp_joint, dict) and isinstance(_bp_joint.get("base"), (int, float)):
                    result["bp_chain_base"] = (round(_bp_base, 3)
                                               if isinstance(_bp_base, (int, float)) else None)
                    result["bp_points"] = {k: (round(v, 4) if isinstance(v, float) else v)
                                           for k, v in _bp_joint.items()}
                    _bp_base = float(_bp_joint["base"])
                    if isinstance(_bp_joint.get("level_avg"), (int, float)):
                        _bp_level = float(_bp_joint["level_avg"])
                    logger.info("BP_POINTS | %s v %s | chain base %s -> opponent-adjusted %.3f "
                                "(returner %.2f, server %.2f, %.3f breaks/return game)",
                                req.player_name or "player", req.opponent_name or "opp",
                                result["bp_chain_base"], _bp_base, _bp_joint["returner_factor"],
                                _bp_joint["server_factor"], _bp_joint["rate_per_return_game"])
                # ── INDOOR AND H2H REACH THE PROBABILITY (FREEZE_LOG 26) ─────────
                # Both used to multiply the PUBLISHED fair line after the mixture,
                # so P(over), the lean and the confidence never saw them: an indoor
                # hard fair line of 4.6 against a 4.5 line displayed 4.4 and still
                # leaned OVER. Applied to the mixture's input instead; the later
                # display step skips Break Points Won when this has run.
                # With the opponent-adjusted level the indoor effect is already in
                # the input, so the display step's indoor 0.96 must stay off too.
                _bp_adj_in_mix = bool(_bp_joint)
                if isinstance(_bp_base, (int, float)) and _bp_base > 0:
                    if is_indoor_hard and not _bp_joint:
                        _bp_base *= 0.96
                        _bp_adj_in_mix = True
                    if h2h_psych_mult != 1.0:
                        _bp_base *= h2h_psych_mult
                        _bp_adj_in_mix = True
                    # ── THE HEAD-TO-HEAD REACHES THE LEVEL (FREEZE_LOG 42) ───────
                    # Her break points won against THIS opponent, per set at this
                    # match's length, blended into the outcome-blind level the
                    # mixture scales — sample-gated as aces are (20% at five or
                    # more meetings with statistics). It was diagnostic only, so
                    # a 4.62 head-to-head sat beside a 3.56 level and moved
                    # nothing. BP_H2H_ON=0 restores the old read.
                    if BP_H2H_ON and isinstance(h2h_bp_avg, (int, float)) and h2h_bp_avg > 0:
                        from src.calculations.props import _h2h_weight as _bp_hw
                        _bp_h2h_w = _bp_hw(0.20, h2h_stat_n or 0)
                        if _bp_h2h_w > 0:
                            result["bp_h2h_level_in"] = round(_bp_base, 3)
                            _bp_base = _bp_base * (1.0 - _bp_h2h_w) + float(h2h_bp_avg) * _bp_h2h_w
                            result["bp_h2h_weight"] = round(_bp_h2h_w, 3)
                            result["bp_h2h_avg"] = round(float(h2h_bp_avg), 2)
                if isinstance(_bp_base, (int, float)) and _bp_base > 0 and req.prop_line is not None:
                    # FREEZE_LOG 18: the match's one shared win probability. The
                    # names are kept — response fields and the shadow layer read them.
                    _bp_model_wp = _mwp_model
                    _bp_ml = _match_ml
                    _bp_mkt_wp = _mwp_market
                    _bp_anchored = _mwp_anchored
                    _bp_blended = _mwp
                    _bp_pw = max(0.02, min(0.98, _bp_blended))
                    # Breakability (shared 3-set overlay): mean service-hold fraction.
                    _bp_hp = bp_result.get("player_service_games_won_pct")
                    _bp_ho = bp_result.get("opp_service_games_won_pct")
                    _bp_mean_hold = (((_bp_hp + _bp_ho) / 2.0) / 100.0
                                     if isinstance(_bp_hp, (int, float)) and isinstance(_bp_ho, (int, float))
                                     else None)
                    # Hold ASYMMETRY (see the FS site for the reasoning).
                    _bp_hold_gap = (abs(_bp_hp - _bp_ho) / 100.0
                                    if isinstance(_bp_hp, (int, float)) and isinstance(_bp_ho, (int, float))
                                    else None)
                    _bp_mix = bp_scenario_mixture(
                        _bp_pw, req.prop_line, _bp_base, req.tour, match_fmt,
                        mean_hold=_bp_mean_hold, hold_gap=_bp_hold_gap, level=_bp_level)
                    _bp_fair = bp_fair_line(_bp_pw, _bp_base, req.tour, match_fmt,
                                            mean_hold=_bp_mean_hold,
                                            hold_gap=_bp_hold_gap, level=_bp_level)
                    result["bp_level_avg"] = round(_bp_level, 3) if _bp_level is not None else None
                    result["bp_level_part"] = _bp_mix.get("level_part")
                    result["projection"] = round(_bp_fair, 1)
                    result["bp_p_over"] = round(_bp_mix["p_over"], 4)
                    result["bp_scenario_probs"] = _bp_mix["scenario_probs"]
                    result["bp_scaled_means"] = _bp_mix["scaled_scenario_means"]
                    result["bp_mixture_mean"] = round(_bp_mix["mixture_mean"], 3)
                    # Per-scenario share of P(over) — the OUTCOME-RELIANCE penalty
                    # below needs to know how much of the play's probability comes
                    # from scenarios where the player WINS the match.
                    result["bp_over_contrib"] = _bp_mix.get("over_contrib")
                    result["bp_fair_line"] = round(_bp_fair, 2)
                    # ── THE LEVEL TRUSTED BY ITS DATA — SHADOW (FREEZE_LOG 34) ──────
                    # The same mixture with the match-up level shrunk toward its
                    # cell's realised centre by how much data stands behind it
                    # (each side's surface matches), and its remaining uncertainty
                    # integrated in. Shown nowhere; nothing posted moves.
                    try:
                        from src import bp_reliability as _bprel
                        from src.calculations.props import _match_level as _bp_lvl_of
                        result["bp_rel_shadow"] = _bprel.mixture(
                            _bp_pw, req.prop_line, _bp_base, req.tour, match_fmt,
                            mean_hold=_bp_mean_hold, hold_gap=_bp_hold_gap,
                            surface=req.surface, level=_bp_lvl_of(p1_s, p2_s),
                            n_server=(p2_s.get("surface_matches") or p2_s.get("matches_played") or 0),
                            n_returner=(p1_s.get("surface_matches") or p1_s.get("matches_played") or 0))
                    except Exception:  # noqa: BLE001 — a shadow must never cost a projection
                        logger.exception("BP reliability shadow failed (ignored)")
                    # NB: this key is later shadowed in the response dict by
                    # "bp_base_proj": result.get("base_proj"), so what ships is
                    # the C1–C6 sub-total — which is what the frontend breakdown
                    # wants, since it lists Momentum Bonus as its own line.
                    result["bp_base_proj"] = round(_bp_base, 3)
                    result["bp_model_wp"] = round(_bp_model_wp, 4)
                    result["bp_blended_wp"] = round(_bp_blended, 4)
                    result["bp_market_wp"] = round(_bp_mkt_wp, 4) if _bp_anchored else None
                    result["bp_blended_wp"] = round(_bp_blended, 4)
                    result["bp_anchored"] = _bp_anchored
                    # A2 upgrade of the A1 guard: re-key the lopsided/contradiction
                    # suspension off the MARKET-ANCHORED win prob (props.py set it off
                    # the model prob). Non-anchored -> blended==model -> unchanged.
                    _bp_wp_pct = _bp_blended * 100.0
                    # LOPSIDED GUARD RETIRED (operator, 2026-09-29). THIS is the
                    # live one — props.py sets bp_suspended first and this
                    # overwrites it off the market-anchored probability, so
                    # retiring it there alone changed nothing.
                    #
                    # The A1 guard existed because the pre-A2 chain had no
                    # outcome conditioning and could project many breaks for a
                    # player who would almost certainly lose. A2 IS that
                    # conditioning: bp_scenario_mixture weights four scenarios by
                    # win probability, so a favourite loads win-in-2/win-in-3
                    # (WTA means 4.73/5.90) and an underdog loads lose-in-3/
                    # lose-in-2 (1.66/0.64). Re-keying it to the market-anchored
                    # blend (above) improved the INPUT but kept a rule whose
                    # reason had already gone.
                    #
                    # The band is also hostile to the prop by construction:
                    # 30-70% excludes every clear favourite and every clear
                    # underdog, when "the favourite breaks serve repeatedly" is
                    # the ordinary case for break points, not an anomaly.
                    #
                    # Measured on the live card: 25 BP lines, 4 suspended, 2 of
                    # them clearing the board floor — Daria Snigur (conf 83,
                    # proj 8.0 vs a 5.5 line, 85% favourite) and Katie Boulter
                    # (conf 66, proj 6.0 vs 5.0, 71%). A dominant winner
                    # projected to break often is a coherent outcome-conditioned
                    # read, and the guard dropped it for being exactly that.
                    #
                    # The contradiction test stays: >=4 breaks while losing is a
                    # genuine inversion, A2 should make it unreachable, and it
                    # costs nothing if so. BP_LOPSIDED_GUARD=1 restores both.
                    _bp_lop = _BP_LOPSIDED_GUARD_MAIN and (
                        _bp_wp_pct < 30.0 or _bp_wp_pct > 70.0)
                    # 2026-10-17 (FREEZE_LOG 23): the "4 breaks" is on the
                    # ATP's scale; on the WTA the mixture's own lose-in-3 mean is
                    # 4.32, so the line is scaled by the tour's population base
                    # (ATP 4.0, WTA 7.9, best of five 6.4) — see
                    # bp_contradiction_line.
                    from src.calculations.props import bp_contradiction_line as _bp_cline
                    _bp_contra_at = _bp_cline(req.tour, match_fmt)
                    _bp_contra = _bp_fair >= _bp_contra_at and _bp_wp_pct < 35.0
                    result["bp_suspended"] = bool(_bp_lop or _bp_contra)
                    result["bp_suspend_reason"] = (
                        "lopsided win prob %.0f%% (outside 30-70)" % _bp_wp_pct if _bp_lop
                        else "contradiction: %.1f breaks at win prob %.0f%% (>=%.1f on this tour)"
                        % (_bp_fair, _bp_wp_pct, _bp_contra_at)
                        if _bp_contra else None)
                    logger.info("BP_WINPROB | %s | model=%.3f market=%s blended=%.3f "
                                "anchored=%s | base=%.2f fair=%.2f p_over=%.3f susp=%s",
                                req.player_name or "player", _bp_model_wp,
                                ("%.3f" % _bp_mkt_wp) if _bp_anchored else "None",
                                _bp_blended, _bp_anchored, _bp_base, _bp_fair,
                                _bp_mix["p_over"], result["bp_suspended"])
                    if _ctrace is not None:
                        _ctrace.append({
                            "step": len(_ctrace) + 1, "name": "bp_scenario_mixture",
                            "inputs": {"base_proj": round(_bp_base, 3),
                                       "p_win_anchored": round(_bp_blended, 4),
                                       "scenario_probs": _bp_mix["scenario_probs"],
                                       "scaled_means": _bp_mix["scaled_scenario_means"]},
                            "value": round(_bp_fair, 2), "running": round(_bp_fair, 2),
                            "note": ("A2 outcome conditioning: base_proj %.2f (C1–C7 blind "
                                     "level) reshaped by win/lose scenario mixture at "
                                     "p_win=%.3f -> P(over %.1f)=%.3f, fair line %.2f. "
                                     "Supersedes C8." % (_bp_base, _bp_blended,
                                     req.prop_line, _bp_mix["p_over"], _bp_fair))})

        proj_val = result.get("projection")
        if proj_val is None:
            return {
                "model_projection": None,
                "lean": None,
                "confidence": 0,
                "note": result.get("note", "Insufficient data for this surface/prop combination."),
            }

        # ── Recent-form pull REMOVED — it double-counted recent form ─────────
        # Recent form is ALREADY inside the blended stat: get_blended_stats has an
        # "SS last-5 on surface = 15%" tier. This post-calc step applied a SECOND
        # recent-form adjustment (up to ~30% toward the last-5 avg), stacking on
        # the blend and dragging projections ~8% below book lines systematically
        # (measured: WITH pull 5-above/7-below lines; WITHOUT, 7-above/5-below —
        # a natural spread). Recent form now moves the NUMBER in exactly one place
        # (the blend); the divergence confidence penalty and warning flag — which
        # adjust TRUST and INFORM the user — are unchanged. recent_form_avg is
        # still computed here for display/warning, but is NOT applied to proj_val.
        proj_val_premodel = proj_val
        # ⚠️ THE PULLED VALUE IS DELIBERATELY DISCARDED — recent form does NOT move
        # the projection. Read that again before assuming otherwise: the name below
        # is _DISCARDED_recent_form_pull precisely so nobody concludes from a
        # live-looking call that this feeds the number. It does not.
        #
        # Why it's disabled (kept, not deleted, so the reasoning survives): the
        # pull dragged projections ~8% under book lines systematically — measured
        # 5-above/7-below WITH the pull vs 7-above/5-below WITHOUT, i.e. the pull
        # turned a natural spread into a one-sided bias. Recent form already moves
        # the NUMBER in exactly one place (the blended-stats recency layer);
        # pulling again here double-counted it.
        #
        # What recent_form_avg IS still used for: the divergence confidence penalty
        # and the warning flag — those adjust TRUST and INFORM the reader. Neither
        # touches proj_val. It is also returned in the response purely for display.
        #
        # Consequently it is NOT a component_trace step, and must never become one
        # unless it is genuinely re-applied to the projection.
        _DISCARDED_recent_form_pull, recent_form_avg = _recent_form_pull(
            proj_val, p1_data.get(f"{req.surface}_matches", []) or [], req.prop_type)
        del _DISCARDED_recent_form_pull      # make the discard explicit, not incidental

        # ════ NEW SIGNALS applied as the top additive projection layer ═══════
        # THESE ARE PART OF THE PROJECTION CHAIN. They live outside the projector
        # function, which meant every audit that read the projector's output was
        # reading an intermediate value, not the number served. Each one is now a
        # labelled trace step so the chain is auditable end to end.
        _trace_pv = (lambda name, inputs, value, running, note:
                     _ctrace.append({"step": len(_ctrace) + 1, "name": name,
                                     "inputs": inputs, "value": value,
                                     "running": running, "note": note})
                     if _ctrace is not None else None)
        # The rated ace model carries indoor and altitude itself, fitted on every
        # match with statistics (FREEZE_LOG 29: indoor +11.6%, +9.4% per 1000 m)
        # — applying the old +6.5% / +2.5-5% on top would count them twice.
        # The point-level model (FREEZE_LOG 49, 53) carries indoor and altitude
        # in its fitted rate too. Matching only "rated_v1" left it out, so from
        # 17:00 ET on 2026-10-22 its hard-court and clay numbers took the old
        # +6.5% indoor and the altitude boost a second time, and the Aces shadow
        # signals re-ran the old chain (FREEZE_LOG 53).
        _ace_model_name = str((result.get("ace_rated") or {}).get("ace_model") or "") \
            if isinstance(result.get("ace_rated"), dict) else ""
        _ace_is_rated = (req.prop_type == "Aces"
                         and (_ace_model_name == "rated_v1" or _ace_model_name.startswith("ace_points")))
        if isinstance(proj_val, (int, float)):
            # Signal 1 — indoor hard: faster, server-favouring conditions.
            if is_indoor_hard and req.prop_type == "Aces" and not _ace_is_rated:
                _pre = proj_val
                proj_val = round(proj_val * 1.065, 1)
                result["_indoor_note"] = "Indoor hard court (faster, no wind) boosts ace projection +6.5%."
                logger.info("SIGNAL1_INDOOR_ACE | %.1f -> %.1f (+6.5%%)", _pre, proj_val)
                _trace_pv("post_indoor_hard", {"in": _pre, "is_indoor_hard": True},
                          1.065, proj_val, "indoor hard boosts aces +6.5%")
            elif is_indoor_hard and req.prop_type == "Break Points Won":
                result["_indoor_note"] = "Indoor hard court favours servers -- break-point conversion trimmed -4%."
                if not _bp_adj_in_mix:
                    _pre = proj_val
                    proj_val = round(proj_val * 0.96, 1)
                    logger.info("SIGNAL1_INDOOR_BP | %.1f -> %.1f (-4%%)", _pre, proj_val)
                    _trace_pv("post_indoor_hard", {"in": _pre, "is_indoor_hard": True},
                              0.96, proj_val, "indoor hard favours servers, BP -4%")
            # Altitude — thin air boosts aces only (does not change the CPI).
            if is_altitude and req.prop_type == "Aces" and not _ace_is_rated:
                _pre = proj_val
                proj_val = round(proj_val * alt_factor, 1)
                result["_altitude_note"] = (
                    f"High-altitude venue (thin air, faster serves) boosts ace projection +{alt_pct}%.")
                logger.info("ALTITUDE_ACE | %.1f -> %.1f (+%d%%)", _pre, proj_val, alt_pct)
                _trace_pv("post_altitude", {"in": _pre, "venue": court_for_calc,
                                            "altitude_pct": alt_pct},
                          alt_factor, proj_val,
                          "high-altitude venue: thin air, faster serves -> aces +%d%%" % alt_pct)
            # Signal 2 — H2H psychological edge (BP prop).
            if req.prop_type == "Break Points Won" and h2h_psych_mult != 1.0:
                _pre = proj_val
                if not _bp_adj_in_mix:     # already inside the mixture's input
                    proj_val = round(proj_val * h2h_psych_mult, 1)
                _pct = round((h2h_psych_mult - 1.0) * 100)
                result["_h2h_psych_note"] = (
                    f"H2H psychological edge: {req.player_name} {h2h_psych_dir} the surface H2H "
                    f"by {abs(_h2h_gap)} of {_h2h_surf_n} -> BP {'+' if _pct >= 0 else ''}{_pct}%."
                )
                logger.info("SIGNAL2_H2H_APPLIED | %.1f -> %.1f (x%.2f)", _pre, proj_val, h2h_psych_mult)
                _trace_pv("post_h2h_psych", {"in": _pre, "surface_h2h": _h2h_surf_n,
                                             "gap": _h2h_gap, "direction": h2h_psych_dir},
                          h2h_psych_mult, proj_val,
                          "H2H psychological edge on the BP prop")

        # ── PER-PROP BIAS CORRECTION ─────────────────────────────────────────
        # The last thing applied to the number, because it corrects the number
        # as a whole rather than modelling anything about this matchup. Measured
        # against realised outcomes (see database.prop_bias), so it is fitted to
        # what players actually did, NOT to the book's line.
        #
        # IT LIVES HERE, IN THE BACKEND, ON PURPOSE. The bot and the web app both
        # read this endpoint; correcting in either client would reintroduce the
        # divergence the court list already cost us once.
        #
        # SCOPE, stated plainly: this moves the projection, the edge and
        # therefore the board's ranking. It does NOT move the lean on Break
        # Points Won, Fantasy Score or PTGW, whose sides come from P(over)
        # rather than from projection-vs-line — so on the props that dominate
        # the board today this shifts the number, not the side.
        bias_correction = 0.0
        _proj_pre_bias = proj_val      # what a priced play is graded against (FREEZE_LOG 29)
        if _BIAS_CORRECTION_ON and isinstance(proj_val, (int, float)):
            try:
                _b = _prop_bias_cached().get(req.prop_type)
                if isinstance(_b, (int, float)) and _b:
                    bias_correction = float(_b)
                    _pre = proj_val
                    # A count is never negative (FREEZE_LOG 28): a WTA clay ace
                    # projection of 1.3 with a -2.0 correction published -0.7.
                    proj_val = round(max(0.0, proj_val + bias_correction), 1)
                    logger.info("PROP_BIAS | %s | %.2f -> %.2f (%+.2f)",
                                req.prop_type, _pre, proj_val, bias_correction)
                    _trace_pv("post_bias_correction",
                              {"in": _pre, "bias": bias_correction},
                              1.0, proj_val,
                              "per-prop bias measured on realised outcomes")
            except Exception as exc:  # noqa: BLE001 — Rule 2: never fail the projection
                logger.warning("bias correction skipped: %s", exc)
                bias_correction = 0.0

        # Signal 3 — tiebreak note (all props) + tiebreak-supplemented opponent
        # serve tier (BP prop). p1 = selected player, p2 = opponent.
        # Break Points Saved is excluded: tiebreak rate reports that a set reached
        # 6-6, which is match-length information and plays no part in how often a
        # server faces or saves a break point. Its own note is written below.
        if (p1_tb_rate is not None or p2_tb_rate is not None) \
                and req.prop_type != "Break Points Saved":
            result["_tiebreak_note"] = (
                f"Tiebreak rate (serve dominance): {req.player_name} "
                f"{('%.0f%%' % p1_tb_rate) if p1_tb_rate is not None else 'n/a'}, "
                f"{req.opponent_name} {('%.0f%%' % p2_tb_rate) if p2_tb_rate is not None else 'n/a'} of sets."
            )
        if req.prop_type == "Break Points Saved":
            _bps_hold = result.get("bps_effective_hold")
            _bps_broken = result.get("bps_games_broken")
            _bps_faced = result.get("bps_faced_proj")
            if all(v is not None for v in (_bps_hold, _bps_broken, _bps_faced)):
                result["_tiebreak_note"] = (
                    f"{req.player_name} holds {_bps_hold:.0f}% against this returner "
                    f"— about {_bps_broken:.1f} break(s) conceded over "
                    f"{result.get('bps_service_games', 0):.0f} service games, which "
                    f"implies {_bps_faced:.1f} break points faced at a "
                    f"{result.get('bps_save_rate', 0):.0f}% save rate."
                )
        if req.prop_type == "Break Points Won":
            _opp_sgw_disp = ((p2_s or {}).get("service_games_won_pct")
                             or (p2_data.get("All") or {}).get("service_games_won_pct"))
            _up_tier = _server_quality_tier_sgw(_opp_sgw_disp, req.tour, p2_tb_rate)
            if _up_tier and result.get("opp_server_quality_tier") != _up_tier:
                logger.info("SIGNAL3_SERVE_TIER | opp tier %s -> %s (tb=%s sgw=%s)",
                            result.get("opp_server_quality_tier"), _up_tier, p2_tb_rate, _opp_sgw_disp)
                result["opp_server_quality_tier"] = _up_tier

        # Confidence — enhanced with TA match counts
        p1_surf_matches = p1_data.get(f"{req.surface}_matches", [])
        p2_surf_matches = p2_data.get(f"{req.surface}_matches", [])
        has_h2h_surface = h2h_summary.get("surface_matches", 0) > 0
        has_h2h_other   = (not has_h2h_surface) and h2h_summary.get("total", 0) > 0

        conf_result = calculate_confidence(
            player_surface_matches=p1_surf_matches,
            opponent_surface_matches=p2_surf_matches,
            prop_type=req.prop_type,
            has_h2h_surface=has_h2h_surface,
            has_h2h_other=has_h2h_other,
            court=court_for_calc,
            ta_career_surface_matches=p1_blended.get("_ta_career_matches", 0),
            ss_recent_surface_matches=p1_blended.get("_ss_recent_matches", 0),
            opp_ta_career_matches=p2_blended.get("_ta_career_matches", 0),
            p1_blended=p1_blended,
            p2_blended=p2_blended,
            projection=proj_val,
            prop_line=req.prop_line,
            p1_deep=_deep_with_hysteresis(req.player_id, req.surface,
                                          p1_blended.get("_ta_career_matches", 0),
                                          req.player_name or "p1"),
            p2_deep=_deep_with_hysteresis(req.opponent_id, req.surface,
                                          p2_blended.get("_ta_career_matches", 0),
                                          req.opponent_name or "p2"),
        )
        # Start from the RAW (unclamped) base total. Every modifier below is
        # additive; the floor/cap is applied EXACTLY ONCE via finalize_confidence
        # at the very end — there is NO intermediate re-clamping in this file.
        confidence = conf_result["raw_total"]
        # Data-quality / variance ceiling (Fixes B/C + ace variance) — passed to
        # the single finalize step so it caps AFTER all modifiers.
        _data_ceiling = conf_result.get("data_ceiling", 95)

        # ══ PTGW: probability base, not the EVR/component grade (FREEZE exception) ══
        # PTGW confidence maps DIRECTLY from the scenario-mixture P(over) computed in
        # props.py. An "80% confidence" now literally means the modelled side hits
        # 80% of the time. The lean is set from P(over) here (not proj-vs-line), and
        # the mean-edge instruments — the +8 dominant bonus, the affinity underdog
        # penalty, and _edge_cap — are ALL skipped for PTGW below, because each is a
        # disguised comparison of the bimodal mean to the line.
        _ptgw_prob_base = False
        _ptgw_p_over = (result.get("ptgw_p_over")
                        if req.prop_type == "Player Total Games Won" else None)
        _ptgw_p_win = None          # selected player's match-win prob (0-1)
        _ptgw_implied_claim = None
        _ptgw_knife_edge = False
        if _ptgw_p_over is not None:
            _ptgw_lean = "OVER" if _ptgw_p_over >= 0.5 else "UNDER"
            result["lean"] = _ptgw_lean            # authoritative for _resolve_lean
            _p_side = _ptgw_p_over if _ptgw_lean == "OVER" else (1.0 - _ptgw_p_over)
            confidence = 100.0 * _p_side
            _ptgw_prob_base = True
            _pw = result.get("ptgw_p_win_match")
            _ptgw_p_win = _pw if isinstance(_pw, (int, float)) else (
                (result.get("p1_win_prob") or 50.0) / 100.0)
            _ptgw_knife_edge = 0.45 <= _ptgw_p_over <= 0.55
            # FLAG ONLY, no penalty (FREEZE_LOG 26). PTGW confidence IS 100·P(side)
            # — "80% now literally means the side hits 80% of the time" (rebuild
            # log) — so a coin flip already scores ~50. The bot's extra -10 on
            # |rounded fair line - line| <= 0.7 docked 70% sides and spared 50%
            # ones, and the website never ran it. The bot now defers to this key.
            result["ptgw_coin_flip"] = bool(_ptgw_knife_edge)
            # Required output field: the implied MATCH claim behind the pick.
            _loses = _ptgw_lean == "UNDER"
            _straight = (result.get("ptgw_scenario_probs") or {})
            _who = req.player_name or "player"
            if _loses:
                _ptgw_implied_claim = (
                    "%s U%.1f ⇒ %s loses, likely in straight sets"
                    % (_who, req.prop_line or 0, _who))
            else:
                _ptgw_implied_claim = (
                    "%s O%.1f ⇒ %s wins, or loses a competitive 3-setter"
                    % (_who, req.prop_line or 0, _who))
            logger.info("PTGW_PROB_BASE | %s line=%.1f p_over=%.3f p_win=%.3f "
                        "lean=%s base_conf=%.1f knife_edge=%s | %s",
                        _who, req.prop_line or 0, _ptgw_p_over, _ptgw_p_win,
                        _ptgw_lean, confidence, _ptgw_knife_edge, _ptgw_implied_claim)

        # ══ FANTASY SCORE: same probability base as PTGW (its own FREEZE prop) ══
        # FS confidence maps directly from the scenario-mixture P(over); the same
        # mean-edge instruments (EVR, _edge_cap, dominant bonus) are skipped. FS
        # does NOT get the PTGW structural guards — those are PTGW-specific — but it
        # shares the probability base and the FS_CONF_CEILING (80) applied downstream.
        _fs_prob_base = False
        _fs_p_over = (result.get("fs_p_over")
                      if req.prop_type == "Fantasy Score" else None)
        _fs_implied_claim = None
        _fs_line_position = None
        _fs_divergent = False
        _fs_guard_note = None
        _fs_knife_edge = False
        if _fs_p_over is not None:
            _fs_lean = "OVER" if _fs_p_over >= 0.5 else "UNDER"
            result["lean"] = _fs_lean
            _fs_side = _fs_p_over if _fs_lean == "OVER" else (1.0 - _fs_p_over)
            confidence = 100.0 * _fs_side
            _fs_prob_base = True
            _fs_knife_edge = 0.45 <= _fs_p_over <= 0.55
            _fs_implied_claim = result.get("fs_implied_claim")
            _fs_line_position = result.get("fs_line_position")
            # ── DIVERGENCE GUARD (point 4) ───────────────────────────────────
            # When the model and the book disagree on WHICH OUTCOME is expected
            # (proj band != line band — e.g. a three-set read against a dominant-
            # win line), the large P(over) is presumed model error, NOT a real
            # edge. Composite props on the platform's own scoring are rarely
            # mispriced by a full outcome band. Cap at 70 and flag; the Badosa
            # absolute-override does NOT extend to FS.
            # UNANCHORED cap (1A): no market moneyline available -> model-only ->
            # cap confidence at 70 (same ceiling as divergence).
            if not result.get("fs_anchored", True) and confidence > FS_DIVERGENCE_CONF_CAP:
                confidence = FS_DIVERGENCE_CONF_CAP
                logger.info("FS_UNANCHORED | %s line=%.1f -> cap %d (no market moneyline)",
                            req.player_name or "player", req.prop_line or 0,
                            FS_DIVERGENCE_CONF_CAP)
            _fs_divergent = bool(result.get("fs_divergent"))
            _fs_guard_note = None
            if _fs_divergent:
                _p1n = p1_blended.get("_ta_career_matches", 0)
                _p2n = p2_blended.get("_ta_career_matches", 0)
                _fs_guard_note = ("model/book scenario disagreement — verify inputs "
                                  "(proj band %s vs line band %s; stat-rich p1=%s p2=%s)"
                                  % (result.get("fs_proj_band"), result.get("fs_line_band"),
                                     _p1n, _p2n))
                # BELOW THE BOARD FLOOR (FREEZE_LOG 26). The note this guard writes
                # says "verify inputs" and the comment above calls the large
                # P(over) "presumed model error" — yet the cap was 70, the board
                # floor's +10 and EXACTLY the 3x floor. On 10/18 it was right:
                # Otto Virtanen's FS U22.0 diverged because Lyon was priced as
                # clay (FREEZE_LOG 24) — and the 70 put it on the board and in the
                # 3x. A play the model itself flags as an input error is not a
                # play. The no-moneyline cap (70) is a different rule and stays.
                if confidence > FS_DIVERGENT_CONF_CAP:
                    confidence = FS_DIVERGENT_CONF_CAP
                logger.info("FS_DIVERGENCE | %s line=%.1f proj_band=%s line_band=%s -> "
                            "cap %d | stat-rich p1=%s p2=%s",
                            req.player_name or "player", req.prop_line or 0,
                            result.get("fs_proj_band"), result.get("fs_line_band"),
                            FS_DIVERGENT_CONF_CAP, _p1n, _p2n)
            logger.info("FS_PROB_BASE | %s line=%.1f p_over=%.3f lean=%s conf=%.1f "
                        "knife_edge=%s divergent=%s | %s | %s",
                        req.player_name or "player", req.prop_line or 0, _fs_p_over,
                        _fs_lean, confidence, _fs_knife_edge, _fs_divergent,
                        _fs_line_position or "?", _fs_implied_claim or "?")
        # ══ BREAK POINTS WON: same probability base (A2 outcome mixture) ═════
        # BP confidence maps from the scenario-mixture P(over) exactly like PTGW/FS.
        # The mean-edge instruments (EVR, _edge_cap, dominant bonus) are skipped —
        # each compares the outcome-BLIND mean to the line, the fallacy A2 removed.
        # Unanchored (no market moneyline) caps at 70, same ceiling as FS.
        _bp_prob_base = False
        _bp_p_over = (result.get("bp_p_over")
                      if req.prop_type == "Break Points Won" else None)
        _bp_implied_claim = None
        _bp_knife_edge = False
        if _bp_p_over is not None:
            _bp_lean = "OVER" if _bp_p_over >= 0.5 else "UNDER"
            result["lean"] = _bp_lean
            _bp_side = _bp_p_over if _bp_lean == "OVER" else (1.0 - _bp_p_over)
            # ── THE HEAD-TO-HEAD BY DIRECTION, NOT BY EXISTENCE (FREEZE_LOG 42) ──
            # The composite's +15 ("H2H data exists on this surface") went to
            # every play with a meeting, even one the meetings contradicted —
            # Fernandez U4.5 against Alexandrova, under the line once in five.
            # Replaced by what the meetings say about THIS line and THIS lean;
            # existence alone earns nothing.
            if BP_H2H_ON:
                from src.calculations.props import h2h_directional as _h2h_dir
                _bd = conf_result.get("breakdown") or {}
                _old_h2h = float(((_bd.get("h2h") or {}).get("score")) or 0)
                _dir = _h2h_dir((h2h_stats or {}).get("bp_counts"), req.prop_line, _bp_lean)
                _new_h2h = float(_dir["score"]) if _dir else 0.0
                if _new_h2h != _old_h2h:
                    confidence = float(confidence) - _old_h2h + _new_h2h
                    _bd["h2h"] = {"score": int(_new_h2h), "max": 15,
                                  "label": (_dir["label"] if _dir else
                                            "H2H: under three meetings with statistics — no credit")}
                    if isinstance(conf_result.get("confidence_data_only"), (int, float)):
                        conf_result["confidence_data_only"] = max(
                            25, min(95, conf_result["confidence_data_only"] - _old_h2h + _new_h2h))
                    logger.info("BP_H2H_DIR | %s line=%s lean=%s | %s -> %+.0f (was %+.0f)",
                                req.player_name or "player", req.prop_line, _bp_lean,
                                _dir["label"] if _dir else "no directional H2H", _new_h2h, _old_h2h)
            # ── BLEND, DON'T REPLACE (2026-08-26) ────────────────────────────
            # This used to be `confidence = 100 * _bp_side`, which threw the
            # composite away entirely. That silently changed what the number
            # MEANS: P(side) rarely clears 0.85 on a real prop, while the
            # composite — sample size, H2H, recency, source agreement — sits in
            # the high 80s/90s when the data is good. Both then get ranked
            # against each other for board selection.
            #
            # Measured consequence: BP carried a -22.5 gap between its breakdown
            # sum and its stored confidence (Aces and Double Faults: 0.0), and
            # BP board volume fell 69% per slate day while every other prop rose
            # 45-230%. BP was not being beaten on merit, it was being scored on
            # a scale that could not compete.
            #
            # The composite was also the regime that produced BP's best results
            # (60.7% over 107 decided picks, the tightest absolute error of any
            # prop at 1.56). So it comes back — but blended, not restored
            # outright, because P(side) is the honest read on a bimodal prop and
            # dropping it would reintroduce the outcome-blind mean fallacy A2
            # was built to remove. Equal weight: neither signal is known to
            # dominate, and a 50/50 is the defensible default until the split is
            # backtested.
            _bp_prob_conf = 100.0 * _bp_side
            # Clamp the composite to the SAME ceiling it would be capped at on
            # its own before blending. At this point in the chain `confidence`
            # is still the pre-cap total and can exceed 100 (observed: 108) —
            # blending that raw would smuggle the overflow past the 95 ceiling
            # and hand BP a number the cap exists to forbid.
            # ...AND to the DATA ceiling (FREEZE_LOG 26). The comment above asks
            # for "the SAME ceiling it would be capped at on its own", but only
            # the 95 was applied: a shallow-data (84), surface-fallback (75) or
            # thin (65) composite entered the blend at full strength and the
            # ceiling then met a diluted number it never binds on.
            _bp_ceiling = (float(_data_ceiling) if isinstance(_data_ceiling, (int, float))
                           else 95.0)
            _bp_composite_conf = max(25.0, min(95.0, _bp_ceiling, float(confidence)))
            confidence = (BP_PROB_CONF_WEIGHT * _bp_prob_conf
                          + (1.0 - BP_PROB_CONF_WEIGHT) * _bp_composite_conf)
            logger.info("BP_CONF_BLEND | prob=%.1f composite=%.1f w=%.2f -> %.1f",
                        _bp_prob_conf, _bp_composite_conf,
                        BP_PROB_CONF_WEIGHT, confidence)
            _bp_prob_base = True
            _bp_knife_edge = 0.45 <= _bp_p_over <= 0.55
            _who = req.player_name or "player"
            # ── COIN-FLIP ZONE (2026-10-17, FREEZE_LOG 23) ───────────────────
            # The 50/50 blend let the evidence composite carry a coin flip to a
            # confident number: Jodar U2.5 on 10/18 read P(side) 0.51 with a 91
            # composite, published 71, and took the star. Deep data says the
            # INPUTS are well measured, not that the side is likely, so a
            # mixture that itself reads 45-55 cannot publish as a strong play.
            # Applied here, not in the bot, so the website, the app and Discord
            # show the same number.
            # TAPERED, not a step (FREEZE_LOG 26): the step put 10 points between
            # P(side) 0.550 (63) and 0.551 (73). Full -10 within 2 points of 50%,
            # easing linearly to nothing at 57%.
            _bp_pen = coin_flip_penalty(_bp_p_over)
            if _bp_pen > 0:
                confidence -= _bp_pen
                result["bp_coin_flip"] = True
                logger.info("BP_KNIFE_EDGE | %s line=%.1f p_over=%.3f -> -%.1f conf "
                            "(coin-flip zone)", _who, req.prop_line or 0, _bp_p_over, _bp_pen)
            _bp_implied_claim = (
                "%s O%.1f BP ⇒ %s breaks repeatedly / wins comfortably"
                % (_who, req.prop_line or 0, _who) if _bp_lean == "OVER" else
                "%s U%.1f BP ⇒ %s rarely breaks / loses without converting"
                % (_who, req.prop_line or 0, _who))
            result["bp_implied_claim"] = _bp_implied_claim
            if not result.get("bp_anchored", True) and confidence > FS_DIVERGENCE_CONF_CAP:
                confidence = FS_DIVERGENCE_CONF_CAP
                logger.info("BP_UNANCHORED | %s line=%.1f -> cap %d (no market moneyline)",
                            _who, req.prop_line or 0, FS_DIVERGENCE_CONF_CAP)
            logger.info("BP_PROB_BASE | %s line=%.1f p_over=%.3f lean=%s conf=%.1f "
                        "knife_edge=%s anchored=%s | %s",
                        _who, req.prop_line or 0, _bp_p_over, _bp_lean, confidence,
                        _bp_knife_edge, result.get("bp_anchored"), _bp_implied_claim)
        # A single flag for the mean-edge skips below (all prob-base props).
        _prob_base = _ptgw_prob_base or _fs_prob_base or _bp_prob_base

        # ── CALIBRATE THE PUBLISHED PROBABILITY ──────────────────────────────
        # Applied HERE, to the final number, because that is the quantity the
        # calibration was fitted against. Doing it to the probability component
        # instead would under-correct Break Points Won, whose confidence is a
        # 50/50 blend of P(side) with the evidence composite — half the shrink
        # would land on half the value.
        #
        # The lean was decided above, from the RAW p_over, and is untouched.
        # Shrinking toward 0.5 cannot change a side (0 flips in 549 graded
        # picks); this only stops a near coin flip being published as a
        # confident play. See MIXTURE_PROB_SHRINK for the measurements.
        if _prob_base and isinstance(confidence, (int, float)):
            _conf_raw = float(confidence)
            _p_pub = _conf_raw / 100.0
            confidence = 100.0 * _calibrate_side_prob(_p_pub)
            if abs(_conf_raw - confidence) >= 0.05:
                logger.info("MIX_CONF_CALIBRATED | %s | %s | %.1f -> %.1f (k=%.2f)",
                            req.player_name or "?", req.prop_type,
                            _conf_raw, confidence, MIXTURE_PROB_SHRINK)
        # Consistency tier for display comes straight from the confidence
        # breakdown — consistency is now scored ONCE, in confidence.py. There is
        # no separate main.py consistency penalty.
        _cons_bd = conf_result.get("breakdown")
        consistency_tier = ((_cons_bd.get("consistency") or {}).get("tier")
                            if isinstance(_cons_bd, dict) else None)

        # ── BP opportunity-volume penalty (Part 1) ───────────────────────────
        # A conversion rate built on a thin opportunity sample is unreliable.
        # THE SAMPLE, NOT THE RATE (FREEZE_LOG 28): this tested chances PER MATCH
        # (< 3.0), which is not a sample size — 40 matches at 2.8 chances is 112
        # observed chances and a sound conversion rate, while 4 matches at 6.0 is
        # 24. It now counts the chances behind the rate (per match x matches) and
        # flags fewer than 50, where the rate's standard error passes ~7 points.
        if req.prop_type == "Break Points Won":
            _bp_gen = result.get("bp_generated_per_match")
            _bp_n = result.get("surf_conv_sample") or result.get("overall_conv_sample")
            _bp_chances = (float(_bp_gen) * float(_bp_n)
                           if isinstance(_bp_gen, (int, float)) and isinstance(_bp_n, (int, float))
                           else None)
            if _bp_chances is not None and _bp_chances < 50.0:
                confidence -= 10
                _bd = conf_result.get("breakdown")
                if isinstance(_bd, list):
                    _bd.append("Low opportunity volume — conversion rate based on limited chances")

        # Retirement risk (Imp 5) — the flag/display always stays, but the PENALTY
        # scales by how early the prop resolves. A DNF only voids a prop if the
        # match ends before it resolves; a low line an elite returner clears in
        # the first set and a half barely cares about a late retirement. So when
        # the projection clears the line by 2x or more the prop resolves early →
        # soften -10 to -3; high lines that need deep sets keep the full penalty.
        retirement_risk, ret_pen, pct_completed = _retirement_risk(p1_ss_all)
        if retirement_risk:
            _line = req.prop_line or 0
            if isinstance(proj_val, (int, float)) and _line and proj_val >= 2 * _line:
                ret_pen = -3
            confidence += ret_pen
            logger.info("RETIREMENT | flag=True pen=%d (proj=%s line=%s)",
                        ret_pen, proj_val, req.prop_line)

        # ── FRESHNESS / COURT LOAD (2026-09-24, operator) ────────────────────
        # How much tennis this player has already played, and how hard — see
        # _court_load. Computed for BOTH players because a tired opponent is a
        # different match from a tired player, and the prop is about the pair.
        #
        # IT MOVES CONFIDENCE, NOT THE PROJECTION, and that is deliberate.
        # There is precedent for the first (retirement risk above does exactly
        # this) and none for the second: nobody has measured how many aces or
        # games a player actually loses per 20 games of recent court time, so a
        # multiplier on the projection would be a guess applied to every pick.
        # The score, its inputs and its penalty are all published, so the effect
        # can be measured on real boards and THEN wired into the number if it
        # earns it. Shipping the guess first is how today's other mistakes
        # happened.
        #
        # The penalty is capped small on purpose: this is a modifier, not a
        # thesis. A fully-ground-down player (score ~50) loses 6 confidence.
        _fresh = _court_load(p1_ss_all, tournament=req.court or "")
        _fresh_opp = _court_load(p2_ss_all, tournament=req.court or "")
        # DISPLAY ONLY — IT DOES NOT TOUCH CONFIDENCE (operator, 2026-09-25).
        #
        # It briefly did: every 8 points of lost freshness cost 1 confidence,
        # capped at 8. The first real board showed why that was wrong. Board
        # confidences cluster tightly in the 65-73 band, so a 1-3 point penalty
        # is not a nudge — it is a gate. The 2026-09-24 19:31 probe went from 4
        # plays to 2, and the 3x died because Tararudee fell 71 -> 69, under a
        # slip floor that had nothing to do with fatigue. BOARD_MIN_CONF was
        # calibrated against pre-freshness numbers, so the effective bar moved
        # without anyone choosing that.
        #
        # There is also no evidence behind the magnitudes. Nobody has measured
        # what a player actually loses per 20 games of recent court time, so
        # every constant in _court_load is a starting point. A signal with no
        # measured effect size should inform a reader, not silently re-rank a
        # board. It is published on the card and recorded on the pick; if it
        # turns out to predict anything, wiring it into the number is a change
        # that can then be justified.
        _fresh_pen = 0
        if isinstance(_fresh.get("score"), (int, float)):
            logger.info("FRESHNESS | %s | score=%d (display only) | %s",
                        req.player_name or "player", _fresh["score"],
                        _fresh.get("basis"))

        # Dominant matchup bonus (+8) — recognise overwhelming edges so the model
        # can express conviction instead of compressing everything into 60-80.
        # Fires only when the projection blows out the line (>1.75x) AND the
        # win-probability gap is lopsided (>30pp) AND the sample is solid (>=15).
        _wp_gap = result.get("win_prob_gap")
        if not isinstance(_wp_gap, (int, float)):
            _w1, _w2 = result.get("p1_win_prob"), result.get("p2_win_prob")
            _wp_gap = ((_w1 - _w2) if isinstance(_w1, (int, float)) and isinstance(_w2, (int, float))
                       else 0)
        if (not _prob_base
                and isinstance(proj_val, (int, float)) and req.prop_line
                and proj_val > req.prop_line * 1.75 and _wp_gap > 30 and _p1_surf_n >= 15):
            confidence += 8
            logger.info("DOMINANT_BONUS | +8 | proj=%.1f > 1.75x line=%.1f | wp_gap=%.0f | n=%d",
                        proj_val, req.prop_line, _wp_gap, _p1_surf_n)

        # Sackmann thin-data penalty (additive; negative). No clamp here.
        sack_penalty = p1_blended.get("_confidence_penalty", 0)
        if sack_penalty:
            confidence += sack_penalty

        # ── Consolidated inactivity penalty (SINGLE mechanism) ────────────────
        # Replaces BOTH the old freshness −15 AND the old per-player recent-data
        # penalty. Per player by days since last match: ≤21 none · 21–45 −5 ·
        # >45 −12. Summed across both players, combined cap −20 for the matchup.
        try:
            from src import features as _feat
            _fresh_p1 = _feat.freshness_from_matches(p1_data.get("all_matches", []) or [])
            _fresh_p2 = _feat.freshness_from_matches(p2_data.get("all_matches", []) or [])
        except Exception:  # noqa: BLE001
            _fresh_p1 = {"level": "", "message": "", "days_since_last": None}
            _fresh_p2 = {"level": "", "message": "", "days_since_last": None}
        _freshness = _fresh_p1   # p1 drives the advisory display flag (unchanged)

        def _inactivity_pen(days):
            if not isinstance(days, (int, float)):
                return 0
            if days <= 21:
                return 0
            if days <= 45:
                return -5
            return -12

        inactivity_pen = max(-20, _inactivity_pen(_fresh_p1.get("days_since_last"))
                                  + _inactivity_pen(_fresh_p2.get("days_since_last")))
        if inactivity_pen:
            confidence += inactivity_pen
            logger.info("INACTIVITY | p1_days=%s p2_days=%s -> combined %+d (cap -20)",
                        _fresh_p1.get("days_since_last"), _fresh_p2.get("days_since_last"),
                        inactivity_pen)

        # Recent-data meta annotations — DISPLAY ONLY (frontend amber/red tiers).
        # These no longer contribute to confidence; the inactivity component above
        # is the sole staleness penalty. Kind classification is unchanged so the
        # visible warnings render exactly as before.
        def _recent_kind(meta):
            if not meta or meta.get("warning") == "ta_unavailable":
                return None
            total_n   = meta.get("all_surfaces_n", 0) or 0
            surface_n = meta.get("surface_n", 0) or 0
            if meta.get("warning") == "insufficient" or total_n < 10:
                return "insufficient"
            if surface_n >= 5:
                return None
            if total_n >= 20:
                return "specialist"
            return "limited"

        for _meta in (p1_recent_meta, p2_recent_meta):
            if _meta:
                _meta["penalty_kind"] = _recent_kind(_meta)
                _meta["penalty"]      = 0   # display metadata only (no confidence effect)

        # Sanity failure: projection fell outside realistic bounds.
        if result.get("sanity_failed"):
            confidence -= 25
            logger.warning("Sanity check failed for %s %s — confidence reduced",
                           req.prop_type, proj_val)

        # PTGW takes its lean from the scenario-mixture P(over), NOT proj-vs-line:
        # the bimodal mean routinely lands ON the line (e.g. mean 11.5 vs line 11.5),
        # where _resolve_lean would tie to UNDER and flip a genuine OVER. For every
        # other prop, _resolve_lean is unchanged.
        if _ptgw_prob_base:
            lean = _ptgw_lean
        elif _fs_prob_base:
            lean = _fs_lean
        elif _bp_prob_base:
            lean = _bp_lean            # from P(over), not the median-vs-line tie
        else:
            lean = _resolve_lean(proj_val, req.prop_line, result.get("lean", ""))

        # ── Underdog games-won UNDER penalty (surface-affinity differential) ──
        # When the underdog is on their best surface against a favourite on their
        # worst, the scoreline that actually shows up is the competitive loss —
        # 4-6 6-7, 6-7 5-7 — which clears a games-won line the level gap said it
        # wouldn't. An UNDER on the underdog's games won is precisely the bet that
        # loses in those matches, so it earns a penalty rather than a bonus.
        # OVERs are untouched: they're the side the affinity argument supports.
        _aff_gap = result.get("affinity_gap")
        _p1wp = result.get("p1_win_prob")
        if (req.prop_type == "Player Total Games Won"
                and not _ptgw_prob_base                # replaced by the mixture + guards
                and lean == "UNDER"
                and isinstance(_aff_gap, (int, float))
                and isinstance(_p1wp, (int, float))
                and _p1wp < 50.0                       # the player IS the underdog
                and _aff_gap >= UNDERDOG_AFFINITY_MIN_GAP):
            _pen = (UNDERDOG_UNDER_PENALTY_MAX
                    if _aff_gap >= UNDERDOG_AFFINITY_STRONG_GAP
                    else UNDERDOG_UNDER_PENALTY_MIN)
            confidence -= _pen
            logger.info(
                "AFFINITY_UNDERDOG_PENALTY | %s %s UNDER | win_prob=%.1f (underdog) | "
                "affinity gap=%+.1f in the underdog's favour -> -%d confidence "
                "(competitive-loss scorelines beat this line)",
                req.player_name, req.prop_type, _p1wp, _aff_gap, _pen,
            )

        # ── OUTCOME RELIANCE: does this play need a result the model doubts? ──
        # Break Points Won and Player Total Games Won are OUTCOME-DEPENDENT: you
        # break serve, and you win games, by being competitive. The scenario
        # mixture already knows this — it prices a straight-sets loss far below a
        # win — but CONFIDENCE never looked at it. Confidence scored data quality
        # only: sample size, H2H, opponent depth, source agreement.
        #
        # Clara Tauson OVER 2.5 break points vs Noskova is what that misses. She
        # was a 47.3% underdog. 60% of the OVER's probability came from the two
        # scenarios where she WINS the match — a play leaning on her winning more
        # than the model thought she would — and it still scored 70 on the
        # strength of a 455-match sample. She lost in straights and finished with
        # one break, which is close to what the model's own losing scenario said
        # she would get (1.83).
        #
        # So compare the two directly: how much of the play's probability rests
        # on winning, against how likely the player is to win. When reliance runs
        # ahead of the win probability, the play needs an outcome the model does
        # not expect, and confidence should say so. This is not an "is underdog"
        # flag — a favourite whose OVER leans entirely on winning is fine, and an
        # underdog whose play survives a loss is fine. Only the gap is penalised.
        _oc = result.get("bp_over_contrib")
        _sp = result.get("bp_scenario_probs")
        _owp = result.get("ptgw_blended_wp") or result.get("bp_blended_wp")
        if _owp is None and isinstance(result.get("p1_win_prob"), (int, float)):
            _owp = result["p1_win_prob"] / 100.0
        # OFF since 2026-10-18 (FREEZE_LOG 28 — operator: "if it doesn't make sense
        # ... fix it"). For these props reliance on winning is STRUCTURAL: breaks
        # and games won rise when a player wins, so an OVER's share of P(over)
        # from the win scenarios always runs ahead of P(win) and an UNDER's never
        # does. Measured: every Break Points OVER tried took -9 to -12, every
        # UNDER 0 — a standing tilt toward UNDERs. The mixture already weights
        # each scenario by the match's win probability; docking the OVER again
        # counts that probability twice. (For PTGW it never fired at all: it read
        # bp_over_contrib.) OUTCOME_RELIANCE_ENABLED=1 restores it.
        if (OUTCOME_RELIANCE_ENABLED
                and req.prop_type in ("Break Points Won", "Player Total Games Won")
                and isinstance(_oc, dict) and isinstance(_owp, (int, float))
                and (lean or "").upper() in ("OVER", "UNDER")):
            _tot = sum(v for v in _oc.values() if isinstance(v, (int, float)))
            _win_part = sum(_oc.get(s, 0.0) for s in ("S1", "S2"))
            if (lean or "").upper() == "UNDER":
                # The UNDER's mass is everything the OVER's is not, so its
                # win-reliance is the complement within each scenario.
                _sp = _sp if isinstance(_sp, dict) else {}
                _all = sum(v for v in _sp.values() if isinstance(v, (int, float))) or 1.0
                _tot = _all - _tot
                _win_part = (_sp.get("S1", 0.0) + _sp.get("S2", 0.0)) - _win_part
            if _tot > 1e-6:
                _reliance = max(0.0, min(1.0, _win_part / _tot))
                _gap = _reliance - float(_owp)
                if _gap > OUTCOME_RELIANCE_MIN_GAP:
                    _pen = min(OUTCOME_RELIANCE_PENALTY_MAX,
                               int(round(_gap * OUTCOME_RELIANCE_PENALTY_K)))
                    if _pen > 0:
                        confidence -= _pen
                        logger.info(
                            "OUTCOME_RELIANCE_PENALTY | %s %s %s | %.0f%% of this "
                            "play's probability needs a MATCH WIN but win_prob is "
                            "%.0f%% (gap %+.2f) -> -%d confidence",
                            req.player_name, req.prop_type, lean,
                            _reliance * 100.0, float(_owp) * 100.0, _gap, _pen)

        # Edge-based ceiling — a SEPARATE rule (caps confidence when the
        # projection barely clears the line), not the floor/cap. Applied before
        # the single finalize step below. SKIPPED for PTGW: |proj − line| / line is
        # the same bimodal-mean-vs-line fallacy the rebuild removed — a high-P(over)
        # PTGW pick can have a tiny mean edge, and edge_cap would wrongly gut it.
        # ── EDGE CAP REMOVED (operator, 2026-09-29) ──────────────────────────
        # This was the heaviest clamp in the system and the direct cause of the
        # reported problem — good props under-rated by low confidence.
        #
        #     cap = 50 if edge_pct < 5 else 65 if < 10 else 80 if < 15 else 95
        #
        # so a prop with a full evidence chain behind it and a 4% edge was
        # published at 50, however strong the data. Measured across 956 picks
        # carrying a stored breakdown, confidence_cap fired on 82% of them and
        # removed 17.2 points on average (mean base 95.4 -> 78.2), with 418 of
        # them landing on exactly 80.0. That is a lookup table, not a ceiling.
        #
        # It is also circular. Confidence is meant to answer "how strongly does
        # the data support this projection"; this overwrote it with "how far is
        # the projection from the book's line", so agreeing with the market
        # scored low no matter how much evidence sat behind it.
        #
        # THE EDGE IS NOT LOST. It ships separately as edge_pct and edge_sigma,
        # which exist precisely so the two ideas stop being multiplexed into one
        # number. Ranking and gating can use either, on purpose, instead of
        # inheriting a hidden blend of both.
        #
        # What the cap excluded was never measurable: a pick capped to 50 never
        # cleared the board floor, so it was never logged. The record contains
        # only picks that survived this, which is why no analysis of stored
        # picks could ever have found it.
        #
        # EDGE_CAP_ENABLED=1 restores it.
        if not _prob_base and _EDGE_CAP_ENABLED:
            confidence = _edge_cap(confidence, proj_val, req.prop_line)

        # ── ACES: a HUGE edge is a warning sign, not a green light (2026-07-30) ──
        # _edge_cap above RAISES the ceiling as the edge grows (50/65/80/95), which
        # assumes a bigger gap to the line means a better bet. For aces the graded
        # record says the opposite: picks with a projected edge of 5+ aces went
        # 3-9 (25%), and LOSERS averaged a bigger projected edge (4.14) than
        # WINNERS (3.08). The edge signal is inverted at the top end — those are
        # the runaway projections (31.2 on a 21 line), not genuine edges.
        # So for aces only, an edge past the threshold is capped BELOW the board
        # floor (BOARD_MIN_CONF 65), keeping the least trustworthy ace projections
        # off the board entirely rather than promoting them to the top of it.
        # PROVISIONAL: based on n=12 in that bucket. Revisit as the sample grows;
        # ACE_BIG_EDGE_ACES / ACE_BIG_EDGE_CONF_CAP are env-tunable.
        _ace_big_edge_reason = None
        if req.prop_type == "Aces" and isinstance(proj_val, (int, float)):
            _ace_edge = abs(proj_val - (req.prop_line or 0))
            _ace_big = (ACE_BIG_EDGE_ACES_WTA if str(req.tour or "").upper() == "WTA"
                        else ACE_BIG_EDGE_ACES)
            if _ace_edge >= _ace_big and confidence > ACE_BIG_EDGE_CONF_CAP:
                logger.info("ACE_BIG_EDGE_CAP | %s | edge %.1f aces (proj %.1f vs line %s) "
                            "| confidence %s -> %s (5+ edge bucket is 3-9 lifetime)",
                            req.player_name or "player", _ace_edge, proj_val,
                            req.prop_line, confidence, ACE_BIG_EDGE_CONF_CAP)
                confidence = ACE_BIG_EDGE_CONF_CAP
                _ace_big_edge_reason = (
                    "Ace edge %.1f over the line — historically the least reliable "
                    "band (3-9), held below the board bar" % _ace_edge)

        # ══ PART 3 — HARD STRUCTURAL GUARDS (cheap invariants, model-independent) ══
        # These hold even if the mixture has a bug. Applied after all modifiers,
        # before the single finalize/clamp.
        _ptgw_guard_note = None
        if _ptgw_prob_base:
            _is_bo5 = result.get("is_bo5") or (match_fmt == "best_of_5")
            _line = req.prop_line or 0
            _p_lose = 1.0 - (_ptgw_p_win if isinstance(_ptgw_p_win, (int, float)) else 0.5)
            # Guard 1 — an UNDER on a line BELOW the winner's floor can only win when
            # the player LOSES: cap UNDER confidence at 100·P(lose).
            # LINE-AWARE (2026-10-18, FREEZE_LOG 28 — operator: "if it doesn't make
            # sense ... fix it"). A best-of-three winner always wins at least 12
            # games (18 in best of five), so the premise holds for EVERY line under
            # 12 — 11.5, 10.5, 9.5 — and for none above it: on 12.5 a 6-4 6-3
            # winner finishes UNDER. The guard used to run on lines >= 11.5 (12.5
            # and 13.5 included, where it is false) and skip 10.5 and 9.5 (where it
            # is strongest). On 10/18 it forced seven 12.5 UNDERs to 25.
            _winner_floor = 18.0 if _is_bo5 else 12.0
            if lean == "UNDER" and _line < _winner_floor:
                _cap = 100.0 * _p_lose
                if confidence > _cap:
                    _ptgw_guard_note = (
                        "UNDER capped at 100·P(lose)=%.0f (line %.1f is below the "
                        "winner's floor of %.0f: this wins only if the player loses)"
                        % (_cap, _line, _winner_floor))
                    logger.info("PTGW_GUARD_1 | conf %.1f -> %.1f | %s",
                                confidence, _cap, _ptgw_guard_note)
                    confidence = min(confidence, _cap)
            # Guard 2 — block a PTGW UNDER when the player is over 40% to win. Its
            # premise is the same ("such a player clears the winner's-floor line the
            # majority of the time"), so it applies on the same lines — below the
            # winner's floor — and nowhere else (FREEZE_LOG 28).
            if (lean == "UNDER" and _line < _winner_floor
                    and isinstance(_ptgw_p_win, (int, float)) and _ptgw_p_win > 0.40):
                _ptgw_guard_note = (
                    "UNDER BLOCKED — model win prob %.0f%% > 40%%; player clears the "
                    "line more often than not" % (_ptgw_p_win * 100))
                logger.info("PTGW_GUARD_2 | conf %.1f -> 25 (blocked) | %s",
                            confidence, _ptgw_guard_note)
                confidence = min(confidence, 25)   # below every qualification bar

        # ── SINGLE floor/cap — the final confidence step, in one place ────────
        # floor 25 / cap 95 (minus any per-prop ceiling, minus the data-quality /
        # variance ceiling), applied exactly once after every bonus and penalty.
        _pre_cap = round(confidence) if isinstance(confidence, (int, float)) else None
        confidence = finalize_confidence(confidence, req.prop_type, _data_ceiling)
        # A cap indicator is shown ONLY when a structural ceiling actually pulled
        # the score down (the pre-cap value exceeded the data ceiling).
        confidence_cap_reason = (
            conf_result.get("cap_tag")
            if (_data_ceiling < 95 and _pre_cap is not None
                and _pre_cap > confidence and confidence == _data_ceiling)
            else None
        )
        # The ace big-edge cap is the binding constraint when it fires, so it owns
        # the displayed reason — this assignment runs after the block above, which
        # would otherwise overwrite it with the (unrelated) data-ceiling tag.
        if _ace_big_edge_reason:
            confidence_cap_reason = _ace_big_edge_reason

        # Archetypes (playing style — also drives value-bet surface modifiers)
        p1_arch = classify_archetype(p1_all, req.tour)
        p2_arch = classify_archetype(p2_all, req.tour)
        # Serve/Return Profile — a distinct serve+return badge (Big Server / Weak
        # Server / Return Specialist / All-Court / WTA Elite-Strong-Average-Weak),
        # earned from hold + ace + break vs tour average. Kept separate from the
        # playing-style archetype above so it never disturbs the value model.
        p1_serve_profile = classify_serve_return_archetype(p1_s, req.tour)["archetype"]
        p2_serve_profile = classify_serve_return_archetype(p2_s, req.tour)["archetype"]

        # Resolve handedness from TA (may be None if TA unavailable)
        player_hand   = player_ta.get("handedness")   if player_ta   else None
        opponent_hand = opponent_ta.get("handedness") if opponent_ta else None

        # Handedness edge: True when one player is left-handed and the other right-handed
        handedness_edge = (
            bool(player_hand and opponent_hand and player_hand != opponent_hand)
        )

        # Opponent ace-against (aces the opponent concedes per match as a
        # returner ON THIS SURFACE). Sofascore is the real source — it's the
        # same value injected into p2_blended above and used by project_aces.
        # TA's ace_against_per_match is a placeholder that is always None
        # (TA match rows don't expose opponent aces), so reading TA first
        # left this field null and the "Aces Conceded/Match" row never
        # rendered in the opponent stat card.
        opponent_ace_against = (
            result.get("opp_ace_against")          # what the ace model actually used
            or p2_blended.get("ace_against_per_match")
            or p2_ss_ace_ag
            or (opponent_ta.get("ace_against_per_match") if opponent_ta else None)
        )

        # Data source transparency fields
        # ⚠️ Despite the "_ta_" / "ta_matches" naming these are SOFASCORE stat-rich
        # surface match counts, NOT Tennis Abstract. See the note in
        # blended_stats.py. They are capped by the valid[:50] stats fetch and span
        # ~52 weeks — they are NOT a career-depth sample, and the response's
        # player_ta_matches / opponent_ta_matches fields inherit the same misnomer.
        p1_ta_career   = p1_blended.get("_ta_career_matches", 0)   # stat-rich SS surface n
        p2_ta_career   = p2_blended.get("_ta_career_matches", 0)   # stat-rich SS surface n
        p1_ss_recent   = p1_blended.get("_ss_recent_matches", 0)
        p2_ss_recent   = p2_blended.get("_ss_recent_matches", 0)
        p1_fallback    = p1_blended.get("_surface_fallback", False)
        p2_fallback    = p2_blended.get("_surface_fallback", False)
        # data_quality is the PLAYER's (p1). The opponent's is exposed separately
        # as opponent_data_quality — the confidence ceilings in confidence.py gate
        # on BOTH sides, so an audit that can only see p1 is blind to half of what
        # actually caps a score.
        data_quality     = p1_blended.get("_data_quality", "moderate")
        opp_data_quality = p2_blended.get("_data_quality", "moderate")
        p1_sack_count  = p1_blended.get("_sackmann_matches", 0)
        p2_sack_count  = p2_blended.get("_sackmann_matches", 0)
        p1_sack_weight = p1_blended.get("_sackmann_weight", 0.0)
        data_warning   = p1_blended.get("_data_warning")

        # Fetch health for BOTH players, read from the Sofascore client.
        _fetch_incomplete, _fetch_detail = False, ""
        try:
            from src.api.sofascore_client import _FETCH_HEALTH
            _bits = []
            for _who, _pid in (("player", req.player_id),
                               ("opponent", req.opponent_id)):
                _h = _FETCH_HEALTH.get(str(_pid)) or {}
                _fp, _tr = _h.get("failed_pages") or [], _h.get("truncated")
                if _fp or _tr:
                    _fetch_incomplete = True
                    _bits.append(
                        f"{_who}: " +
                        (f"{len(_fp)} page(s) unreadable" if _fp else "") +
                        (" and " if _fp and _tr else "") +
                        ("history truncated" if _tr else ""))
            _fetch_detail = "; ".join(_bits)
            if _fetch_incomplete:
                logger.warning("FETCH_INCOMPLETE | %s vs %s | %s",
                               req.player_name, req.opponent_name, _fetch_detail)
        except Exception:  # noqa: BLE001 — never let a diagnostic break a pricing call
            pass

        # AN INCOMPLETE HISTORY STILL PRICES, BUT IT CANNOT LEAD THE CARD.
        # The projection is still returned — a user running /prop wants a number,
        # not an error — but a sample with a known hole in it has earned less
        # trust than one without, and confidence is what every downstream gate
        # reads. The cap sits just under the Break Points Won ⭐ bar (70) and far
        # under the 80 every other prop needs, so such a play can still appear on
        # the board and can never be the Pick of the Day.
        if _fetch_incomplete and isinstance(confidence, (int, float)):
            _cap = int(os.getenv("INCOMPLETE_FETCH_CONF_CAP", "69") or 69)
            if confidence > _cap:
                logger.warning("FETCH_INCOMPLETE_CAP | %s %s | conf %s -> %s (%s)",
                               req.player_name, req.prop_type, confidence, _cap,
                               _fetch_detail)
                confidence = _cap
                # WHAT THE SUBSCRIBER READS, NOT WHAT THE ENGINEER NEEDS.
                # This used to interpolate _fetch_detail, so a card went out
                # saying "History incomplete (player: 1 page(s) unreadable;
                # opponent: 4 page(s) unreadable) — confidence capped at 69".
                # "Pages" are an implementation detail of how we paginate
                # Sofascore; to somebody reading a pick it just looks broken.
                # The cap itself is right and stays — the full detail is already
                # in the FETCH_INCOMPLETE_CAP log line above, which is where it
                # belongs.
                confidence_cap_reason = (
                    f"Limited match history available — confidence capped at {_cap}")

        # ── Bar chart: last 5 matches overall (any surface) ─────────────────────
        # Shows the 5 most recent matches regardless of surface so the user can
        # see whether the prop line was met in recent form, not just on the
        # selected surface.  Matches with has_stats=False render as N/A gray bars.
        p1_chart_log = build_unified_chart_log(p1_unified)   # no surface filter
        chart_source = "sofascore" if any(
            m.get("source") == "sofascore" for m in p1_chart_log[:5]
        ) else "sackmann"

        logger.info(
            "CHART_UNIFIED | player=%s | chart_entries=%d | source=%s",
            req.player_name, len(p1_chart_log), chart_source,
        )

        # Build recent results strings for AI scouting context
        # Format: "W 6-3 6-4 vs Napolitano (Clay, Apr 13)"
        p1_recent = p1_data.get(f"{req.surface}_recent_results", [])
        p2_recent = p2_data.get(f"{req.surface}_recent_results", [])

        # AI scouting report
        h2h_total = h2h_summary.get("total", 0)
        scouting = generate_scouting_report(
            player_name=req.player_name or req.player_id,
            opponent_name=req.opponent_name or req.opponent_id,
            player_surface_stats=p1_s,
            opponent_surface_stats=p2_s,
            player_all_stats=p1_all,
            opponent_all_stats=p2_all,
            surface=req.surface,
            court=court_for_calc,
            prop_type=req.prop_type,
            projection={**result, "lean": lean, "confidence": confidence},
            player_arch=p1_arch,
            opponent_arch=p2_arch,
            h2h_summary=h2h_summary if h2h_total > 0 else None,
            player_hand=player_hand,
            opponent_hand=opponent_hand,
            player_recent_results=p1_recent or None,
            opponent_recent_results=p2_recent or None,
            ta_career_matches=p1_ta_career,
            data_quality=data_quality,
            player_recent_meta=p1_recent_meta,
            opponent_recent_meta=p2_recent_meta,
            prop_line=req.prop_line,
            player_surface_matches=p1_chart_log,
        )

        env_key   = result.get("environment") or detect_environment(p1_s, p2_s, surface=req.surface, tour=req.tour)
        env_label = ENVIRONMENT_LABELS.get(env_key, "Standard")

        # ── Trace FINAL — assert-equal to what the response actually carries ──
        # "FINAL" previously meant "the projector stopped here", while main.py went
        # on to move the number — so the trace disagreed with model_projection and
        # quietly misreported the chain. FINAL now means RESPONSE-EQUAL, and the
        # assertion is what keeps it honest: in debug mode a mismatch is an ERROR,
        # not a trace that lies. If a future adjustment is added without a trace
        # step, this fails loudly on the next audit instead of hiding.
        if _ctrace is not None:
            _ctrace.append({
                "step": len(_ctrace) + 1, "name": "FINAL",
                "inputs": {"response_model_projection": proj_val},
                "value": proj_val, "running": proj_val,
                "note": "response-equal by assertion — this IS the served number",
            })
            _proj_steps = [e for e in _ctrace if e["name"] == "projector_output"]
            if _proj_steps and _proj_steps[0]["running"] != proj_val:
                logger.info(
                    "TRACE_CHAIN | projector_output=%s -> FINAL=%s (post-projector "
                    "adjustments moved the number; each is a labelled step)",
                    _proj_steps[0]["running"], proj_val)
            if isinstance(proj_val, (int, float)):
                _last_running = None
                for _e in reversed(_ctrace[:-1]):
                    if isinstance(_e.get("running"), (int, float)):
                        _last_running = _e["running"]
                        break
                if _last_running is not None and abs(_last_running - proj_val) > 0.05:
                    raise HTTPException(
                        status_code=500,
                        detail=(
                            "component_trace is INCOMPLETE: last traced running value "
                            f"{_last_running} != served model_projection {proj_val}. "
                            "An adjustment is mutating the projection without a trace "
                            "step. Refusing to serve a trace that misreports the chain."
                        ),
                    )

        # Snap the DISPLAY projection to the prop's real outcome grid. Fantasy Score can
        # ONLY land on 0.5 increments (games/sets are integers; aces & DF contribute
        # ±0.5 each), and Player Total Games Won is ALWAYS a whole number (you can't win
        # half a game). This runs AFTER all lean/confidence logic and both props take
        # their lean from P(over), not this value — so it is strictly display, never
        # moves a lean.
        if isinstance(proj_val, (int, float)):
            if req.prop_type == "Fantasy Score":
                proj_val = round(proj_val * 2.0) / 2.0
            elif req.prop_type == "Player Total Games Won":
                proj_val = float(round(proj_val))

        # Serialise H2H DataFrames
        def _df_records(key):
            df = h2h_summary.get(key)
            if df is None or (hasattr(df, "empty") and df.empty):
                return []
            return df.to_dict(orient="records") if hasattr(df, "to_dict") else []

        # ── SPORTSBOOK PRICES (FanDuel) ─────────────────────────────────────
        # Best-effort and last, so it can never delay or break the projection.
        # Cached inside book_odds (board 5min, event 2min), so a board scan
        # pricing several props on one match pays for the lookup once.
        _book_odds = {"found": False}
        try:
            from src.api import book_odds as _bo
            _book_odds = _bo.summary_for(req.player_name or "", req.opponent_name or "")
            if _book_odds.get("found"):
                logger.info(
                    "BOOK_ODDS | %s v %s | ml_p=%s win1set_p=%s markets=%s",
                    req.player_name, req.opponent_name,
                    _book_odds.get("moneyline_p"),
                    _book_odds.get("win_at_least_one_set_p"),
                    _book_odds.get("market_count"))
        except Exception:  # noqa: BLE001
            logger.info("BOOK_ODDS | lookup failed", exc_info=False)

        # ── GAME SPREAD (optional) ───────────────────────────────────────────
        # Settles on the game MARGIN, so it reads off the same scenario mixture as
        # the set/match outcomes — it can never disagree with them. Only computed
        # when the caller passes a spread; None otherwise.
        _spread_res = None
        _spread_wp = None          # the win prob (0-1) the spread was priced on
        _spread_anchored = False
        if req.spread is not None:
            _scen = result.get("ptgw_scenario_probs")
            if _scen:
                _spread_wp = result.get("ptgw_blended_wp")
                _spread_anchored = bool(result.get("ptgw_anchored"))
            else:
                # Not a PTGW request with a line (the website's spread screen
                # asks for Total Games), so build the match's scenario
                # probabilities here — see props.match_scenario_probs — on the
                # SAME market-anchored win probability the games-won and
                # break-point props use, with the length recomputed on it, as
                # the PTGW block above does. Priced on the model's own read the
                # same spread answered 49% to cover through Total Games and
                # 67% through Player Total Games Won (2026-10-09); one match,
                # one number.
                from src.calculations.props import match_scenario_probs as _msp
                # FREEZE_LOG 18: the match's one shared win probability.
                _sp_model = _mwp_model
                _sp_mkt = _mwp_market
                _gc = (result.get("games_combined")
                       if isinstance(result.get("games_combined"), (int, float))
                       else result.get("projection") if req.prop_type == "Total Games"
                       else None)
                if isinstance(_sp_mkt, (int, float)):
                    _spread_anchored = True
                    _spread_wp = _mwp
                    try:
                        _gc = project_total_games(
                            p1_s, p2_s, req.surface, h2h_games_avg,
                            h2h_games_n=h2h_games_n,
                            tour=req.tour, court=court_for_calc, cpr_override=cpr,
                            match_format=match_fmt,
                            player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                            p1_win_prob_override=_spread_wp,
                        ).get("projection") or _gc
                    except Exception:  # noqa: BLE001 — the model length still serves
                        logger.exception("GAME_SPREAD | anchored length failed")
                else:
                    _spread_wp = _sp_model
                _scen = _msp(p1_s, p2_s, _spread_wp * 100.0, _gc,
                             tour=req.tour, match_format=match_fmt)
                logger.info("GAME_SPREAD | %s | scenario probs from the match: "
                            "model_wp=%.3f market=%s used=%.3f games=%s -> %s",
                            req.player_name, _sp_model,
                            ("%.3f" % _sp_mkt) if isinstance(_sp_mkt, (int, float)) else "None",
                            _spread_wp, _gc, _scen)
            _spread_res = game_spread_mixture(
                _scen, req.spread, tour=req.tour, match_format=match_fmt,
                levels=_level_pair(req))                     # FREEZE_LOG 65
            if _spread_res:
                logger.info("GAME_SPREAD | %s %s%.1f | p_cover=%.3f margin_proj=%+.2f",
                            req.player_name, "+" if _spread_res["spread"] > 0 else "",
                            _spread_res["spread"], _spread_res["p_cover"],
                            _spread_res["margin_proj"])

        # ── SHADOW SIGNALS — FREEZE_LOG entry 17 (2026-10-14) ────────────────
        # Computed and LOGGED with the response; never applied. Every name read
        # below is a local the prop branch above already set. A signal that
        # cannot run for this prop records `applies: false`; one with no data
        # records `missing` and the reason. The block is wrapped whole, so no
        # failure inside it can reach the response — the posted projection,
        # lean and confidence above are already final when this runs.
        _signals = {}
        _signals_full = None      # the whole block, kept for the match context even when a summary is sent
        try:
            from src import signals as _sigmod
            if _sigmod.compute_enabled() and isinstance(proj_val, (int, float)):
                from src.signals import market as _sigmkt
                _L = locals()
                _best_of = 5 if match_fmt == "best_of_5" else 3
                _post_delta = ((proj_val - proj_val_premodel)
                               if isinstance(proj_val_premodel, (int, float)) else 0.0)
                _mix_props = {"Fantasy Score", "Player Total Games Won", "Break Points Won"}
                # Finish a shadow projection the way the posted one is finished:
                # add the post-model delta, cap against the posted number, read
                # the lean against the line.
                def _fin(raw):
                    if not isinstance(raw, (int, float)):
                        return None
                    _u = float(raw) + _post_delta
                    _v, _c = _sigmod.clamp_projection(float(proj_val), _u)
                    return {"projection": round(_v, 2), "uncapped": round(_u, 2), "capped": _c,
                            "lean": (("OVER" if _v > req.prop_line else "UNDER" if _v < req.prop_line else None)
                                     if isinstance(req.prop_line, (int, float)) and req.prop_line else None),
                            "adjustment": round(_v - float(proj_val), 2)}
                # Which moneyline read, model and current win probability this
                # prop actually used — the signal is measured against THOSE.
                _sig_ml = _sig_model = _sig_cur = None
                _sig_applies = True
                if req.prop_type == "Fantasy Score":
                    _sig_ml, _sig_model, _sig_cur = _L.get("_ml"), _L.get("_model_wp"), _L.get("_blended_wp")
                elif req.prop_type == "Player Total Games Won":
                    _sig_ml, _sig_model, _sig_cur = (_L.get("_ptgw_ml"), _L.get("_ptgw_model_wp"),
                                                     _L.get("_ptgw_blended"))
                elif req.prop_type == "Break Points Won":
                    _sig_ml, _sig_model, _sig_cur = (_L.get("_bp_ml"), _L.get("_bp_model_wp"),
                                                     _L.get("_bp_blended"))
                elif req.prop_type in ("Aces", "Total Games"):
                    # FREEZE_LOG 18: both are sized on the match's one shared
                    # win probability now, like the mixture props.
                    _sig_ml, _sig_model, _sig_cur = _match_ml, _mwp_model, _mwp
                else:
                    _sig_applies = False
                if not _sig_applies:
                    _cap = {"applies": False, "missing": True,
                            "reason": f"signal does not apply to {req.prop_type}",
                            "projection_only": None, "adjustment": None, "capped": False}
                elif not isinstance(_sig_model, (int, float)) or not isinstance(_sig_cur, (int, float)):
                    _cap = _sigmod.missing("prop ran without a win probability")
                    _cap["applies"] = True
                else:
                    _cap = _sigmkt.capture(req.player_name or "", req.opponent_name or "",
                                           req.prop_type, req.tour, match_fmt, _sig_ml,
                                           float(_sig_model), float(_sig_cur), _decompress_wp)
                    _cap["applies"] = True
                # Re-run THIS prop's own projector at a win probability (0-1),
                # on fresh deep copies of the stat dicts (the projectors annotate
                # what they are handed, and p1_s / p2_s are the response's
                # player_stats / opponent_stats). Expected sets come from the
                # length model at that win probability unless `es` is given.
                # Shared by every signal that proposes a win probability or a
                # match length, so each signal is measured through one path.
                def _reproject(wp, es=None, tg=None, ace_mult=1.0, df_mult=1.0, bp_mult=1.0):
                    # ace_mult / df_mult / bp_mult (Signal 4, weather): scale the
                    # Fantasy Score ace and double-fault inputs and the Break
                    # Points Won base before the mixture is re-run.
                    import copy as _copy
                    c1, c2 = _copy.deepcopy(p1_s), _copy.deepcopy(p2_s)
                    wpc = max(0.02, min(0.98, float(wp)))
                    if tg is None:
                        tg = project_total_games(
                            c1, c2, req.surface, h2h_games_avg, h2h_games_n=h2h_games_n,
                            tour=req.tour, court=court_for_calc, cpr_override=cpr, match_format=match_fmt,
                            player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                            p1_win_prob_override=wpc)
                    rule_sets = tg.get("expected_sets")
                    es_used = float(es) if isinstance(es, (int, float)) else rule_sets
                    out = {"raw": None, "p_over": None, "tg": tg, "rule_sets": rule_sets,
                           "es": es_used, "note": None, "projector_sets": None}
                    if req.prop_type == "Fantasy Score":
                        r = project_fantasy_score(
                            p_sel=wpc,
                            ace_proj=((_L["_ace_r"].get("projection") or 0.0) * float(ace_mult)
                                      if isinstance(_L["_ace_r"].get("projection"), (int, float))
                                      else _L["_ace_r"].get("projection")),
                            df_proj=((_L["_df_r"].get("projection") or 0.0) * float(df_mult)
                                     if isinstance(_L["_df_r"].get("projection"), (int, float))
                                     else _L["_df_r"].get("projection")),
                            expected_sets=es_used, prop_line=req.prop_line,
                            tour=req.tour, match_format=match_fmt,
                            player_name=req.player_name or "player",
                            player_games_margin=_L.get("_fs_games_margin"),
                            mean_hold=_L.get("_fs_mean_hold"), hold_gap=_L.get("_fs_hold_gap"),
                            levels=_L.get("_fs_levels"), df_svc=_L.get("_fs_df_svc"))
                        out.update(raw=r.get("projection"), p_over=r.get("fs_p_over", r.get("p_over")),
                                   note="games margin held at the posted value")
                    elif req.prop_type == "Player Total Games Won":
                        r = project_player_games_won(
                            c1, c2, req.surface, cpr,
                            games_combined=tg.get("projection"),
                            bp_won=_L["bp_result"].get("projection"),
                            p1_win_prob=wpc * 100.0, p2_win_prob=tg.get("p2_win_prob"),
                            expected_sets=es_used, tour=req.tour, match_format=match_fmt,
                            prop_line=req.prop_line, levels=_level_pair(req))
                        out.update(raw=r.get("projection"), p_over=r.get("p_over", r.get("ptgw_p_over")))
                    elif req.prop_type == "Break Points Won":
                        _bpb = (_L["_bp_base"] * float(bp_mult)
                                if isinstance(_L.get("_bp_base"), (int, float)) else _L.get("_bp_base"))
                        out.update(
                            raw=bp_fair_line(wpc, _bpb, req.tour, match_fmt,
                                             mean_hold=_L.get("_bp_mean_hold"), hold_gap=_L.get("_bp_hold_gap"),
                                             level=_L.get("_bp_level")),
                            p_over=bp_scenario_mixture(wpc, req.prop_line, _bpb, req.tour, match_fmt,
                                                       mean_hold=_L.get("_bp_mean_hold"),
                                                       hold_gap=_L.get("_bp_hold_gap"),
                                                       level=_L.get("_bp_level"))["p_over"],
                            note="set betting cannot enter the BP mixture; win probability only")
                    elif req.prop_type == "Aces":
                        # project_aces blends market_wp with ITS OWN internal win
                        # probability and uses market_weight for nothing else, so
                        # full weight lands its blend on wpc exactly. Its expected
                        # sets are BUCKETED by win-prob gap (>25pp -> 2.3 sets,
                        # 10-25pp -> 2.45) unless `es` overrides them (FREEZE_LOG
                        # known issue, 2026-10-14).
                        r = project_aces(
                            c1, c2, court_for_calc, h2h_ace_avg, cpr_override=cpr,
                            player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                            tour=req.tour, surface=req.surface, match_format=match_fmt,
                            h2h_stat_n=h2h_stat_n, market_wp=wpc, market_weight=1.0,
                            expected_sets_override=(float(es) if isinstance(es, (int, float)) else None))
                        _raw_a = r.get("projection")
                        _note_a = "win probability at full weight; sets from the projector's own buckets unless overridden"
                        # The posted Aces number is the RATED model (FREEZE_LOG 29), so
                        # the shadow re-runs that model on the shadow length — never
                        # the chain it replaced, which would compare two models.
                        if _ace_is_rated:
                            _tg_w = project_total_games(
                                c1, c2, req.surface, h2h_games_avg, h2h_games_n=h2h_games_n,
                                tour=req.tour, court=court_for_calc, cpr_override=cpr,
                                match_format=match_fmt, player_ta=player_ta_props,
                                opponent_ta=opponent_ta_props, p1_win_prob_override=wpc,
                                expected_sets_override=(float(es) if isinstance(es, (int, float)) else None))
                            _rp, _rd = _rated_aces(req, (_tg_w or {}).get("projection"), cpr,
                                                   court_for_calc, _indoor_known,
                                                   h2h_ace_avg=h2h_ace_avg, h2h_stat_n=h2h_stat_n,
                                                   p_win=wpc, best_of_5=(match_fmt == "best_of_5"))
                            if isinstance(_rp, (int, float)):
                                _raw_a = _rp
                                _note_a = "rated ace model on the shadow win probability's Total Games length"
                        out.update(raw=_raw_a, projector_sets=r.get("expected_sets"), note=_note_a)
                    elif req.prop_type == "Total Games":
                        tg2 = tg
                        if isinstance(es, (int, float)):
                            tg2 = project_total_games(
                                c1, c2, req.surface, h2h_games_avg, h2h_games_n=h2h_games_n,
                                tour=req.tour, court=court_for_calc, cpr_override=cpr, match_format=match_fmt,
                                player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                                p1_win_prob_override=wpc, expected_sets_override=float(es))
                        raw = tg2.get("projection")
                        # Production anchors Total Games to the book total AFTER
                        # the projector (inside the branch, so not in _post_delta).
                        # That anchor is the CURRENT model, not a signal: re-apply
                        # it exactly so the signal-only number differs from the
                        # posted one by the inputs the signal changed, alone.
                        if (result.get("tg_anchored") and isinstance(result.get("tg_book_line"), (int, float))
                                and isinstance(raw, (int, float)) and raw > 0):
                            raw = round(TG_MARKET_WEIGHT * float(result["tg_book_line"])
                                        + (1.0 - TG_MARKET_WEIGHT) * float(raw), 1)
                            note = ("moneyline and set betting only; the posted book-total anchor "
                                    "is re-applied unchanged, as production does")
                        else:
                            note = "moneyline and set betting only; unanchored, like the posted number"
                        out.update(raw=raw, projector_sets=tg2.get("expected_sets"), note=note)
                    return out

                if _sig_applies and not _cap.get("missing"):
                    _wp = float(_cap["wp_shadow"])
                    _rp0 = _reproject(_wp)
                    _es_sh = _sigmkt.expected_sets_shadow(_cap, _rp0["rule_sets"], _best_of)
                    # FS and PTGW take the market-informed expected sets (median of
                    # the readings); Aces and TG keep their projector's own sets here
                    # and get the set-betting sets as a separate projection below.
                    _rp = (_reproject(_wp, es=_es_sh, tg=_rp0["tg"])
                           if req.prop_type in ("Fantasy Score", "Player Total Games Won") else _rp0)
                    _raw_only, _p_over_only = _rp["raw"], _rp["p_over"]
                    if _rp.get("note"):
                        _cap["note"] = _rp["note"]
                    # FanDuel set betting as expected sets (operator 2026-10-14):
                    # Aces and Total Games get this as its OWN shadow projection,
                    # two ways — shadow win probability + market sets (the whole
                    # signal) and current win probability + market sets (the sets
                    # change alone, which is what would replace the stepped
                    # buckets if it wins).
                    _es_sb = ((_cap.get("inputs") or {}).get("set_betting") or {}).get("expected_sets")
                    _es_sb = float(_es_sb) if isinstance(_es_sb, (int, float)) else None
                    if req.prop_type in ("Aces", "Total Games"):
                        if _es_sb is not None:
                            _cap["set_betting_sets"] = {
                                "expected_sets": round(_es_sb, 3), "source": "fanduel set betting",
                                "projector_sets_posted": result.get("expected_sets"),
                                "projector_sets_shadow_wp": _rp.get("projector_sets"),
                                "book_anchor_reapplied": (bool(result.get("tg_anchored"))
                                                          if req.prop_type == "Total Games" else None),
                                "shadow_wp": _fin(_reproject(_wp, es=_es_sb)["raw"]),
                                "current_wp": _fin(_reproject(float(_sig_cur), es=_es_sb)["raw"])}
                        else:
                            _cap["set_betting_sets"] = {"missing": True, "reason": "no set-betting market"}
                    if isinstance(_raw_only, (int, float)):
                        _unc = float(_raw_only) + _post_delta
                        _po, _pcap = _sigmod.clamp_projection(float(proj_val), _unc)
                        _cap["projection_only_uncapped"] = round(_unc, 2)
                        _cap["projection_only"] = round(_po, 2)
                        _cap["capped"] = bool(_cap.get("capped")) or _pcap
                        if req.prop_type in _mix_props and isinstance(_p_over_only, (int, float)):
                            _cap["p_over_only"] = round(float(_p_over_only), 4)
                            _cap["lean_only"] = "OVER" if _p_over_only >= 0.5 else "UNDER"
                        elif isinstance(req.prop_line, (int, float)) and req.prop_line:
                            _cap["lean_only"] = ("OVER" if _po > req.prop_line
                                                 else "UNDER" if _po < req.prop_line else None)
                        _cap["adjustment"] = dict(_cap.get("adjustment") or {},
                                                  projection=round(_po - float(proj_val), 2))
                    _cap["expected_sets_shadow"] = (round(_es_sh, 3)
                                                    if isinstance(_es_sh, (int, float)) else None)
                _cap["current"] = {"projection": proj_val, "lean": lean,
                                   "win_prob": (round(float(_sig_cur), 4)
                                                if isinstance(_sig_cur, (int, float)) else None)}
                _extra = {}
                # ── ABLATION: Break Points Won WITHOUT the 35% Tennis Abstract
                # conversion blend (operator 2026-10-14, licensing). Its own shadow
                # projection, same production path — the projector with the blend
                # switched off, then the same fair line and mixture at the win
                # probability the posted number used, the same post-model delta —
                # so the weekly evaluation can say whether the blend buys accuracy.
                if req.prop_type == "Break Points Won" and "bp_result" in _L:
                    try:
                        import copy as _copy2
                        _a_p1, _a_p2 = _copy2.deepcopy(_L["p1_s"]), _copy2.deepcopy(_L["p2_s"])
                        _a_res = project_break_points(
                            _a_p1, _a_p2,
                            player_all_stats=_L.get("p1_all_ref"), opponent_all_stats=_L.get("p2_all_ref"),
                            h2h_bp_avg=h2h_bp_avg, cpr_override=cpr, h2h_match_count=h2h_surf_matches,
                            player_ta=player_ta_props, opponent_ta=opponent_ta_props,
                            surface=req.surface, tour=req.tour,
                            opp_ss_matches=p2_blended.get("_ss_recent_matches", 0),
                            match_format=match_fmt, court=court_for_calc,
                            bp_prop_mode=_L.get("is_bp_prop", False),
                            bp_generated_quality_adj=_L.get("bp_qadj"),
                            bp_generated_raw=_L.get("bp_raw_gen"),
                            bp_forward_server_factor=_L.get("bp_forward_factor", 1.0),
                            ta_conversion_blend=False)
                        _a_c6, _a_mom = _a_res.get("base_proj"), _a_res.get("momentum_bonus")
                        # Same mixture input as the live path (FREEZE_LOG 26), so the
                        # ablation differs from the posted number only in the TA blend.
                        _a_base = (_a_c6 + _a_mom if BP_MIX_WITH_MOMENTUM
                                   and isinstance(_a_c6, (int, float))
                                   and isinstance(_a_mom, (int, float)) else _a_c6)
                        if isinstance(_a_base, (int, float)) and _a_base > 0:
                            if is_indoor_hard:
                                _a_base *= 0.96
                            if h2h_psych_mult != 1.0:
                                _a_base *= h2h_psych_mult
                        _a_pw = _L.get("_bp_pw")
                        _a_raw, _a_pover = _a_res.get("projection"), None
                        if (isinstance(_a_base, (int, float)) and _a_base > 0
                                and req.prop_line is not None and isinstance(_a_pw, (int, float))):
                            _a_hp, _a_ho = (_a_res.get("player_service_games_won_pct"),
                                            _a_res.get("opp_service_games_won_pct"))
                            _a_mh = (((_a_hp + _a_ho) / 2.0) / 100.0
                                     if isinstance(_a_hp, (int, float)) and isinstance(_a_ho, (int, float)) else None)
                            _a_hg = (abs(_a_hp - _a_ho) / 100.0
                                     if isinstance(_a_hp, (int, float)) and isinstance(_a_ho, (int, float)) else None)
                            _a_raw = bp_fair_line(_a_pw, _a_base, req.tour, match_fmt,
                                                  mean_hold=_a_mh, hold_gap=_a_hg)
                            _a_pover = bp_scenario_mixture(_a_pw, req.prop_line, _a_base, req.tour,
                                                           match_fmt, mean_hold=_a_mh, hold_gap=_a_hg)["p_over"]
                        _a_fin = _fin(_a_raw)
                        if _a_fin is not None and isinstance(_a_pover, (int, float)):
                            _a_fin["p_over"] = round(float(_a_pover), 4)
                            _a_fin["lean"] = "OVER" if _a_pover >= 0.5 else "UNDER"
                        _extra["bp_no_ta"] = {
                            "applies": True,
                            "ta_blend_in_posted": bool(result.get("ta_used")),
                            "inputs": {"ta_surface_matches": result.get("ta_surface_matches"),
                                       "conv_rate_pct_posted": result.get("conv_rate_pct"),
                                       "conv_rate_pct_without_ta": _a_res.get("conv_rate_pct"),
                                       "base_posted": _L.get("_bp_base"),
                                       "base_without_ta": (round(_a_base, 3) if isinstance(_a_base, (int, float)) else None),
                                       "win_prob": (round(float(_a_pw), 4) if isinstance(_a_pw, (int, float)) else None)},
                            "projection_only": (_a_fin or {}).get("projection"),
                            "p_over_only": (_a_fin or {}).get("p_over"),
                            "lean_only": (_a_fin or {}).get("lean"),
                            "capped": bool((_a_fin or {}).get("capped")),
                            "adjustment": {"projection": (_a_fin or {}).get("adjustment")},
                            "current": {"projection": proj_val, "lean": lean}}
                    except Exception as _a_exc:  # noqa: BLE001
                        _extra["bp_no_ta"] = {"applies": True, "missing": True,
                                              "reason": "ablation failed: %s" % str(_a_exc)[:120]}

                # ── SIGNAL 2: OWN ELO (shadow) — FREEZE_LOG 17, Phase 2 ──────
                # Two uses, both logged, neither applied: (a) the Elo win
                # probability REPLACES THE MODEL'S SHARE of the production blend
                # (the market read and its weight stay exactly as posted), capped
                # against the posted win probability and re-projected through
                # _reproject; (b) opponent strength — an Elo rank fills the
                # official-rankings gaps in each player's surface log and the
                # quality-weighted stats are recomputed beside the posted ones.
                _elo = {"applies": bool(_sig_applies)}
                try:
                    from src import elo as _elomod
                    from src import database as _edb
                    _emeta = _edb.cache_get("elo_meta") or {}
                    if _sig_applies and isinstance(_sig_cur, (int, float)) and isinstance(_sig_model, (int, float)):
                        _ea, _eb = _edb.tennis_elo_get(req.player_id), _edb.tennis_elo_get(req.opponent_id)
                        if not _ea or not _eb:
                            _elo = _sigmod.missing(
                                "no Elo for " + ("either player" if not _ea and not _eb
                                                 else "the player" if not _ea else "the opponent"),
                                player_id=req.player_id, opponent_id=req.opponent_id,
                                corpus_at=_emeta.get("at"), corpus_players=_emeta.get("players"))
                            _elo["applies"] = True
                        else:
                            _R = _elomod.Ratings()
                            _R.players = {"a": _ea, "b": _eb}
                            _ra, _rb = _R.rating("a", req.surface), _R.rating("b", req.surface)
                            _elo_wp = _elomod.win_prob(_ra, _rb)
                            # The market read the posted blend used (None when the
                            # posted number was model-only) and the weight it used.
                            _mkt_p = None
                            if req.prop_type == "Aces":
                                _mkt_p = _L.get("_ace_mkt_wp")
                            elif (req.prop_type != "Total Games" and isinstance(_sig_ml, dict)
                                    and _sig_ml.get("opponent_matches") is not False):
                                _mkt_p = _sig_ml.get("market_p1")
                            _anch = isinstance(_mkt_p, (int, float))
                            _prop_wp = ((WINPROB_MARKET_WEIGHT * float(_mkt_p)
                                         + (1.0 - WINPROB_MARKET_WEIGHT) * _elo_wp) if _anch else _elo_wp)
                            _wp2, _cap2 = _sigmod.clamp_win_prob(float(_sig_cur), _prop_wp)
                            _rp2 = _reproject(_wp2)
                            _f2 = _fin(_rp2["raw"]) or {}
                            _elo = {
                                "applies": True, "missing": False, "reason": None,
                                "inputs": {"player": _ra, "opponent": _rb, "surface": req.surface,
                                           "player_inactive": _elomod.inactive(_ra),
                                           "opponent_inactive": _elomod.inactive(_rb),
                                           "corpus_at": _emeta.get("at"), "corpus_players": _emeta.get("players"),
                                           "market_p": (round(float(_mkt_p), 4) if _anch else None),
                                           "market_weight": (WINPROB_MARKET_WEIGHT if _anch else 0.0),
                                           "model_wp": round(float(_sig_model), 4),
                                           "current_wp": round(float(_sig_cur), 4)},
                                "elo_wp": round(_elo_wp, 4), "wp_proposed": round(_prop_wp, 4),
                                "wp_shadow": round(_wp2, 4),
                                "adjustment": {"win_prob_pts": round(100.0 * (_wp2 - float(_sig_cur)), 2),
                                               "projection": _f2.get("adjustment")},
                                "capped": bool(_cap2 or _f2.get("capped")),
                                "projection_only": _f2.get("projection"),
                                "projection_only_uncapped": _f2.get("uncapped"),
                                "expected_sets_shadow": (round(_rp2["es"], 3)
                                                         if isinstance(_rp2.get("es"), (int, float)) else None),
                                "note": _rp2.get("note"),
                                "current": {"projection": proj_val, "lean": lean,
                                            "win_prob": round(float(_sig_cur), 4)},
                            }
                            if req.prop_type in _mix_props and isinstance(_rp2.get("p_over"), (int, float)):
                                _elo["p_over_only"] = round(float(_rp2["p_over"]), 4)
                                _elo["lean_only"] = "OVER" if _rp2["p_over"] >= 0.5 else "UNDER"
                            else:
                                _elo["lean_only"] = _f2.get("lean")
                    elif not _sig_applies:
                        _elo = {"applies": False, "missing": True,
                                "reason": f"signal does not apply to {req.prop_type}"}

                    # (b) Opponent strength, for the player whose stats are
                    # projected and for the opponent, from the same surface logs
                    # the posted quality weighting read. Logged only.
                    def _elo_strength(surf_log, tour):
                        import copy as _copy
                        ms = [m for m in (surf_log or []) if isinstance(m, dict)]
                        if len(ms) < 5:
                            return {"matches": len(ms), "note": "fewer than 5 matches; the posted weighting is off too"}
                        _rk = _L.get("_rankings") or {}
                        # Count over the STAT-RICH matches, the ones the weighting
                        # actually aggregates (same rule as _opp_quality_weighted's
                        # coverage figure); a raw-match count overstates the gap.
                        _rich = [m for m in ms
                                 if any(isinstance(m.get(f), (int, float)) for f in _QW_COUNT_STATS.values())] or ms
                        oids = []
                        for m in _rich:
                            try:
                                oids.append(int(m.get("opponent_id")))
                            except (TypeError, ValueError):
                                pass
                        unranked = [o for o in oids if _rk.get(o) is None]
                        states = _edb.tennis_elo_get_many(unranked) if unranked else {}
                        aug = dict(_rk)
                        filled = 0
                        for o in unranked:
                            st = states.get(o)
                            if st and (st.get("n") or 0) >= 10:
                                r = _elomod.rank_of(tour, st.get("overall"))
                                if r:
                                    aug[o] = r
                                    filled += 1
                        base_stats, base_rate = _opp_quality_weighted(_copy.deepcopy(ms), _rk)
                        elo_stats, elo_rate = _opp_quality_weighted(_copy.deepcopy(ms), aug)
                        diffs = {}
                        for k, v in (elo_stats or {}).items():
                            b = (base_stats or {}).get(k) or {}
                            if (isinstance(v, dict) and isinstance(v.get("weighted"), (int, float))
                                    and isinstance(b.get("weighted"), (int, float))):
                                diffs[k] = {"posted": round(b["weighted"], 3), "with_elo": round(v["weighted"], 3),
                                            "delta": round(v["weighted"] - b["weighted"], 3)}
                        return {"matches": len(ms), "stat_rich_matches": len(_rich),
                                "official_ranked": len(oids) - len(unranked),
                                "elo_filled": filled, "unresolved": len(unranked) - filled,
                                "match_rate_posted_pct": base_rate, "match_rate_with_elo_pct": elo_rate,
                                "weighted_stats": diffs}
                    _elo["opponent_strength"] = {
                        "player": _elo_strength(_L.get("_p1_surf_log"), req.tour),
                        "opponent": _elo_strength(_L.get("_p2_surf_log"), req.tour),
                        "note": "logged only; the posted weighting still uses official rankings with the tournament-tier fallback"}
                except Exception as _e_exc:  # noqa: BLE001
                    _elo = {"applies": True, "missing": True,
                            "reason": "elo block failed: %s" % str(_e_exc)[:120]}
                _extra["elo"] = _elo

                # ── SIGNAL 3: FATIGUE AND SCHEDULE (shadow) — FREEZE_LOG 17, Phase 3 ──
                # Read from the match history already in hand (plus the venue
                # table); a differential fatigue score proposes a capped win
                # probability and the prop is re-projected through _reproject.
                _fat = {"applies": bool(_sig_applies)}
                try:
                    from src.signals import fatigue as _sigfat
                    if _sig_applies and isinstance(_sig_cur, (int, float)):
                        _fat_start = ((_match_ml.get("start_timestamp") if isinstance(_match_ml, dict) else None)
                                      or getattr(req, "start_timestamp", None))
                        _fat = _sigfat.capture(p1_data.get("all_matches") or [], p2_data.get("all_matches") or [],
                                               _fat_start, req.court or "", float(_sig_cur))
                        _fat["applies"] = True
                        if not _fat.get("missing"):
                            _rp3 = _reproject(float(_fat["wp_shadow"]))
                            _f3 = _fin(_rp3["raw"]) or {}
                            _fat["projection_only"] = _f3.get("projection")
                            _fat["projection_only_uncapped"] = _f3.get("uncapped")
                            _fat["capped"] = bool(_fat.get("capped") or _f3.get("capped"))
                            _fat["adjustment"] = dict(_fat.get("adjustment") or {}, projection=_f3.get("adjustment"))
                            _fat["expected_sets_shadow"] = (round(_rp3["es"], 3) if isinstance(_rp3.get("es"), (int, float)) else None)
                            _fat["note"] = _rp3.get("note")
                            if req.prop_type in _mix_props and isinstance(_rp3.get("p_over"), (int, float)):
                                _fat["p_over_only"] = round(float(_rp3["p_over"]), 4)
                                _fat["lean_only"] = "OVER" if _rp3["p_over"] >= 0.5 else "UNDER"
                            else:
                                _fat["lean_only"] = _f3.get("lean")
                        _fat["current"] = {"projection": proj_val, "lean": lean, "win_prob": round(float(_sig_cur), 4)}
                    elif not _sig_applies:
                        _fat = {"applies": False, "missing": True, "reason": f"signal does not apply to {req.prop_type}"}
                except Exception as _f_exc:  # noqa: BLE001
                    _fat = {"applies": True, "missing": True, "reason": "fatigue block failed: %s" % str(_f_exc)[:120]}
                _extra["fatigue"] = _fat

                # ── SIGNAL 4: WEATHER AND CONDITIONS (shadow) — FREEZE_LOG 17, Phase 4 ──
                # Venue from the venue table, forecast from MET Norway at the
                # scheduled start, provisional multipliers on aces, double
                # faults and breaks. Every prop logs the conditions; Aces,
                # Double Faults, Break Points Won and Fantasy Score get a
                # signal-only projection. The mixture props are re-run with
                # and without the multipliers through _reproject and the
                # DIFFERENCE is added to the posted number, so a multiplier of
                # 1 reproduces the posted projection exactly.
                _wx = {"applies": True}
                try:
                    from src.signals import weather as _sigwx
                    from src import venues as _ven
                    _wx_start = ((_match_ml.get("start_timestamp") if isinstance(_match_ml, dict) else None)
                                 or getattr(req, "start_timestamp", None))
                    _wx_court = (req.court or "").strip()
                    _wx_venue = _ven.lookup(_wx_court, req.surface) if _wx_court else None
                    # Board rows can arrive with no tournament string. The
                    # moneyline read already identified the Sofascore event;
                    # when it is THIS match, read its venue (one cached read
                    # per match) and look the tournament up by that name.
                    if (_wx_venue is None and isinstance(_match_ml, dict) and _match_ml.get("event_id")
                            and _match_ml.get("opponent_matches") is not False):
                        _ev_info = await asyncio.to_thread(_ven._event_venue, _match_ml["event_id"])
                        if (_ev_info or {}).get("tournament_name"):
                            _wx_court = _ev_info["tournament_name"]
                            _wx_venue = _ven.lookup(_wx_court, req.surface)
                    _wx = _sigwx.capture(_wx_court, _wx_venue,
                                         (req.indoor if isinstance(req.indoor, bool) else None),
                                         bool(_indoor_known and req.surface == "Hard"), _wx_start, req.prop_type)
                    if _wx.get("applies") and not _wx.get("missing") and isinstance(_wx.get("multipliers"), dict):
                        _m = _wx["multipliers"]
                        _po_wx, _pov_wx, _pov_base = None, None, None
                        if req.prop_type == "Aces":
                            _po_wx = float(proj_val) * float(_m["aces"])
                        elif req.prop_type == "Double Faults":
                            _po_wx = float(proj_val) * float(_m["df"])
                        elif req.prop_type in ("Break Points Won", "Fantasy Score"):
                            _kw = ({"bp_mult": _m["breaks"]} if req.prop_type == "Break Points Won"
                                   else {"ace_mult": _m["aces"], "df_mult": _m["df"]})
                            _rb, _rw = _reproject(_mwp), _reproject(_mwp, **_kw)
                            if isinstance(_rb.get("raw"), (int, float)) and isinstance(_rw.get("raw"), (int, float)):
                                _po_wx = float(proj_val) + (float(_rw["raw"]) - float(_rb["raw"]))
                            _pov_wx, _pov_base = _rw.get("p_over"), _rb.get("p_over")
                        if isinstance(_po_wx, (int, float)):
                            _v4, _c4 = _sigmod.clamp_projection(float(proj_val), _po_wx)
                            _wx["projection_only_uncapped"] = round(_po_wx, 2)
                            _wx["projection_only"] = round(_v4, 2)
                            _wx["capped"] = bool(_c4)
                            _wx["adjustment"] = {"projection": round(_v4 - float(proj_val), 2),
                                                 "projection_pct": round(100.0 * (_v4 / float(proj_val) - 1.0), 2)
                                                 if float(proj_val) else None}
                            if isinstance(_pov_wx, (int, float)):
                                _wx["p_over_only"] = round(float(_pov_wx), 4)
                                _wx["p_over_rerun_without_signal"] = (round(float(_pov_base), 4)
                                                                      if isinstance(_pov_base, (int, float)) else None)
                                _wx["lean_only"] = "OVER" if _pov_wx >= 0.5 else "UNDER"
                            elif isinstance(req.prop_line, (int, float)) and req.prop_line:
                                _wx["lean_only"] = ("OVER" if _v4 > req.prop_line
                                                    else "UNDER" if _v4 < req.prop_line else None)
                    _wx["current"] = {"projection": proj_val, "lean": lean}
                except Exception as _w_exc:  # noqa: BLE001
                    _wx = {"applies": True, "missing": True, "reason": "weather block failed: %s" % str(_w_exc)[:120]}
                _extra["weather"] = _wx

                # ── SIGNAL 6: PRESSURE AND MOMENTUM (shadow) — FREEZE_LOG 17, Phase 6 ──
                # Bounce-back, closing, tiebreaks (set scores in hand) and serving
                # to stay in / for a set (cached point-by-point), each against the
                # population, propose a change in expected sets. The prop is
                # re-run at its own expected sets and at expected sets + delta,
                # and the DIFFERENCE is added to the posted number, so a zero
                # delta reproduces the posted projection exactly.
                _pr = {"applies": True}
                try:
                    from src.signals import pressure as _sigpr
                    _pr_start = getattr(req, "start_timestamp", None)
                    if (isinstance(_match_ml, dict) and _match_ml.get("opponent_matches") is not False
                            and isinstance(_match_ml.get("start_timestamp"), (int, float))):
                        _pr_start = _match_ml["start_timestamp"]
                    _pr = _sigpr.capture(p1_data.get("all_matches") or [], p2_data.get("all_matches") or [],
                                         _pr_start, req.player_id, req.opponent_id,
                                         (float(_sig_cur) if isinstance(_sig_cur, (int, float)) else
                                          float(_mwp) if isinstance(_mwp, (int, float)) else None),
                                         _best_of, req.prop_type)
                    if (_pr.get("applies") and not _pr.get("missing") and isinstance(_sig_cur, (int, float))
                            and isinstance(_pr.get("es_delta"), (int, float))):
                        _rp6 = _reproject(float(_sig_cur))
                        _es6 = (_rp6.get("projector_sets") if isinstance(_rp6.get("projector_sets"), (int, float))
                                else _rp6.get("es"))
                        if isinstance(_es6, (int, float)):
                            _es6n = max(2.0, min(3.0, float(_es6) + float(_pr["es_delta"])))
                            _rb6 = _reproject(float(_sig_cur), es=float(_es6), tg=_rp6["tg"])
                            _rw6 = _reproject(float(_sig_cur), es=_es6n, tg=_rp6["tg"])
                            _pr["es_base"] = round(float(_es6), 3)
                            _pr["es_shadow"] = round(_es6n, 3)
                            _pr["es_posted_response"] = result.get("expected_sets")
                            if (isinstance(_rb6.get("raw"), (int, float)) and isinstance(_rw6.get("raw"), (int, float))):
                                _u6 = float(proj_val) + (float(_rw6["raw"]) - float(_rb6["raw"]))
                                _v6, _c6 = _sigmod.clamp_projection(float(proj_val), _u6)
                                _pr["projection_only_uncapped"] = round(_u6, 2)
                                _pr["projection_only"] = round(_v6, 2)
                                _pr["capped"] = bool(_pr.get("capped") or _c6)
                                _pr["adjustment"] = dict(_pr.get("adjustment") or {},
                                                         projection=round(_v6 - float(proj_val), 2))
                                if req.prop_type in _mix_props and isinstance(_rw6.get("p_over"), (int, float)):
                                    _pr["p_over_only"] = round(float(_rw6["p_over"]), 4)
                                    _pr["p_over_rerun_without_signal"] = (round(float(_rb6["p_over"]), 4)
                                                                          if isinstance(_rb6.get("p_over"), (int, float))
                                                                          else None)
                                    _pr["lean_only"] = "OVER" if _rw6["p_over"] >= 0.5 else "UNDER"
                                elif isinstance(req.prop_line, (int, float)) and req.prop_line:
                                    _pr["lean_only"] = ("OVER" if _v6 > req.prop_line
                                                        else "UNDER" if _v6 < req.prop_line else None)
                            _pr["note"] = _rw6.get("note")
                    _pr["current"] = {"projection": proj_val, "lean": lean,
                                      "win_prob": (round(float(_sig_cur), 4) if isinstance(_sig_cur, (int, float))
                                                   else None)}
                except Exception as _p_exc:  # noqa: BLE001
                    _pr = {"applies": True, "missing": True, "reason": "pressure block failed: %s" % str(_p_exc)[:120]}
                _extra["pressure"] = _pr

                # ── SIGNAL 7: MOTIVATION AND SITUATION (shadow) — FREEZE_LOG 17, Phase 7 ──
                # Home country (the moneyline event's team countries against the
                # venue table), defending champion (the corpus's final of this
                # tournament last season), first match back after 30+ days,
                # recent retirement (corpus), qualifier in the main draw — all
                # from data already in hand. CONFIDENCE ONLY, capped ±6; the
                # projection and lean are untouched. Points defended skipped.
                _mo = {"applies": True}
                try:
                    from src.signals import motivation as _sigmo
                    _mo_ok = isinstance(_match_ml, dict) and _match_ml.get("opponent_matches") is not False
                    _mo_start = ((_match_ml.get("start_timestamp") if _mo_ok else None)
                                 or getattr(req, "start_timestamp", None))
                    _pc = _match_ml.get("player_country") if isinstance(_match_ml, dict) else None
                    _oc = _match_ml.get("opponent_country") if _mo_ok else None
                    try:
                        _mo_venue = _wx_venue if isinstance(_wx_venue, dict) else None
                    except NameError:
                        _mo_venue = None
                    _mo = _sigmo.capture(req.player_id, req.opponent_id,
                                         p1_data.get("all_matches") or [], p2_data.get("all_matches") or [],
                                         _mo_start, _pc, _oc, _mo_venue, bool(getattr(req, "qualifying", False)),
                                         req.prop_type, lean, confidence)
                except Exception as _m_exc:  # noqa: BLE001
                    _mo = {"applies": True, "missing": True, "reason": "motivation block failed: %s" % str(_m_exc)[:120]}
                _extra["motivation"] = _mo
                logger.info("SIGNAL motivation | %s %s | %s", req.player_name, req.prop_type,
                            ("missing: " + str(_mo.get("reason"))) if _mo.get("missing")
                            else ("no adjustment: " + str(_mo.get("reason"))) if not _mo.get("applies")
                            else "flags %s | conf %s -> %s (%s pts)" % (
                                _mo.get("flags_fired"), confidence, _mo.get("confidence_only"),
                                (_mo.get("adjustment") or {}).get("confidence_pts")))
                logger.info("SIGNAL pressure | %s %s | %s", req.player_name, req.prop_type,
                            ("missing: " + str(_pr.get("reason"))) if _pr.get("missing")
                            else "es %s -> %s (delta %s, uncapped %s) proj %s -> %s lean %s -> %s" % (
                                _pr.get("es_base"), _pr.get("es_shadow"), _pr.get("es_delta"),
                                _pr.get("es_delta_uncapped"), proj_val, _pr.get("projection_only"),
                                lean, _pr.get("lean_only")))
                logger.info("SIGNAL weather | %s %s | %s", req.player_name, req.prop_type,
                            ("missing: " + str(_wx.get("reason"))) if _wx.get("missing")
                            else ("uncertain: " + str(_wx.get("reason"))) if _wx.get("uncertain")
                            else ("no adjustment: " + str(_wx.get("reason"))) if not _wx.get("applies")
                            else "cond %s mult %s proj %s -> %s lean %s -> %s" % (
                                _wx.get("conditions_used"), (_wx.get("multipliers") or {}).get("terms"),
                                proj_val, _wx.get("projection_only"), lean, _wx.get("lean_only")))
                logger.info("SIGNAL fatigue | %s %s | %s", req.player_name, req.prop_type,
                            ("missing: " + str(_fat.get("reason"))) if _fat.get("missing")
                            else "diff %s wp %s -> %s proj %s -> %s lean %s -> %s" % (
                                _fat.get("fatigue_differential"), (_fat.get("current") or {}).get("win_prob"),
                                _fat.get("wp_shadow"), proj_val, _fat.get("projection_only"), lean, _fat.get("lean_only")))
                logger.info("SIGNAL elo | %s %s | %s", req.player_name, req.prop_type,
                            ("missing: " + str(_elo.get("reason"))) if _elo.get("missing")
                            else "elo_wp %s wp %s -> %s proj %s -> %s lean %s -> %s" % (
                                _elo.get("elo_wp"), (_elo.get("inputs") or {}).get("current_wp"),
                                _elo.get("wp_shadow"), proj_val, _elo.get("projection_only"),
                                lean, _elo.get("lean_only")))
                # ── EVERY BUILT SIGNAL AT ONCE (shadow) — operator question, 2026-10-16 ──
                # What the number would be with all of the built signals wired
                # in together, under a DECLARED composition rule, not an
                # operator ruling: the three win-probability signals (market,
                # Elo, fatigue) add their capped adjustments in points to the
                # posted win probability and the total is capped at the same
                # ±8; the market's set-betting expected sets (Fantasy Score,
                # Games Won) and the pressure delta set expected sets; weather's
                # multipliers scale aces, double faults and breaks. The prop is
                # re-run at those inputs and at the posted inputs through the
                # same path and the difference is added to the posted number,
                # so with no signal the posted projection comes back exactly.
                # Capped ±8 %. `confidence_only` replaces the probability base
                # of the mixture props (Fantasy Score, Break Points Won) and
                # holds every other modifier; the other props keep their posted
                # confidence (no built signal adjusts confidence and the edge
                # cap is off), re-checking only the Aces big-edge cap. Logged
                # only: the basis of a counterfactual board, applied to nothing.
                _cb = {"applies": True, "missing": False, "reason": None, "signals_in": [], "signals_out": {},
                       # Operator note 1 on the Phase 6 approval (2026-10-16): market
                       # and Elo both measure strength, so summing their adjustments
                       # double-counts. Preview only; weights fitted to graded
                       # post-guard picks replace the sum once the sample allows.
                       "provisional": True,
                       "provisional_note": ("preview: sums the market, Elo and fatigue win-probability adjustments, "
                                            "which double-counts strength; combination weights fitted to graded "
                                            "post-guard picks will replace the sum")}
                try:
                    _wp_parts, _wp_adj = {}, 0.0
                    for _nm, _blk in (("market", _cap), ("elo", _extra.get("elo")), ("fatigue", _extra.get("fatigue"))):
                        if (isinstance(_blk, dict) and _blk.get("applies") and not _blk.get("missing")
                                and isinstance(_blk.get("wp_shadow"), (int, float)) and isinstance(_sig_cur, (int, float))):
                            _dwp = float(_blk["wp_shadow"]) - float(_sig_cur)
                            _wp_parts[_nm] = round(100.0 * _dwp, 2)
                            _wp_adj += _dwp
                            _cb["signals_in"].append(_nm)
                        else:
                            _cb["signals_out"][_nm] = (str(_blk.get("reason"))[:70] if isinstance(_blk, dict)
                                                       and _blk.get("reason") else "not applicable")
                    _es_d = None
                    if (isinstance(_pr, dict) and _pr.get("applies") and not _pr.get("missing")
                            and isinstance(_pr.get("es_delta"), (int, float))):
                        _es_d = float(_pr["es_delta"])
                        _cb["signals_in"].append("pressure")
                    else:
                        _cb["signals_out"]["pressure"] = (str(_pr.get("reason"))[:70] if isinstance(_pr, dict)
                                                          and _pr.get("reason") else "not applicable")
                    _mw = {"aces": 1.0, "df": 1.0, "breaks": 1.0}
                    if (isinstance(_wx, dict) and _wx.get("applies") and not _wx.get("missing")
                            and not _wx.get("uncertain") and isinstance(_wx.get("multipliers"), dict)):
                        _mw = {k: float(_wx["multipliers"].get(k, 1.0) or 1.0) for k in ("aces", "df", "breaks")}
                        _cb["signals_in"].append("weather")
                    else:
                        _cb["signals_out"]["weather"] = (str(_wx.get("reason"))[:70] if isinstance(_wx, dict)
                                                         and _wx.get("reason") else "not applicable")
                    _cb["wp_adjust_pts"] = _wp_parts
                    _cb["es_delta"] = _es_d
                    _cb["multipliers"] = _mw
                    _uc = None
                    _rpc = None
                    if (isinstance(_sig_cur, (int, float))
                            and req.prop_type in ("Fantasy Score", "Player Total Games Won", "Break Points Won",
                                                  "Aces", "Total Games")):
                        _wp_c, _capw = _sigmod.clamp_win_prob(float(_sig_cur), float(_sig_cur) + _wp_adj)
                        _rpb = _reproject(float(_sig_cur))           # the posted inputs, same path
                        _rp0 = _reproject(_wp_c)                     # combined win probability, own sets
                        _es_c = None
                        _es_m = _cap.get("expected_sets_shadow") if isinstance(_cap, dict) else None
                        if (req.prop_type in ("Fantasy Score", "Player Total Games Won")
                                and "market" in _cb["signals_in"] and isinstance(_es_m, (int, float))):
                            _es_c = float(_es_m)
                        if _es_d is not None and req.prop_type in ("Fantasy Score", "Player Total Games Won",
                                                                   "Aces", "Total Games"):
                            _esb = (_es_c if _es_c is not None
                                    else _rp0.get("projector_sets") if isinstance(_rp0.get("projector_sets"), (int, float))
                                    else _rp0.get("es"))
                            if isinstance(_esb, (int, float)):
                                _es_c = max(2.0, min(3.0, float(_esb) + _es_d))
                        _kwc = {}
                        if req.prop_type == "Break Points Won":
                            _kwc["bp_mult"] = _mw["breaks"]
                        elif req.prop_type == "Fantasy Score":
                            _kwc.update(ace_mult=_mw["aces"], df_mult=_mw["df"])
                        _rpc = _reproject(_wp_c, es=_es_c, tg=_rp0["tg"], **_kwc)
                        _cb.update({"wp_combined": round(_wp_c, 4), "wp_capped": bool(_capw),
                                    "wp_adjust_total_pts": round(100.0 * (_wp_c - float(_sig_cur)), 2),
                                    "es_combined": (round(_es_c, 3) if _es_c is not None else None),
                                    "es_posted_run": (round(float(_rpb["es"]), 3) if isinstance(_rpb.get("es"), (int, float)) else None)})
                        if isinstance(_rpb.get("raw"), (int, float)) and isinstance(_rpc.get("raw"), (int, float)):
                            _uc = float(proj_val) + (float(_rpc["raw"]) - float(_rpb["raw"]))
                            if req.prop_type == "Aces":
                                _uc *= _mw["aces"]              # weather on aces scales the number itself
                        _cb["note"] = _rpc.get("note")
                    elif req.prop_type == "Double Faults":
                        _uc = float(proj_val) * _mw["df"]
                    else:
                        _cb["applies"] = False
                        _cb["reason"] = "no built signal re-projects %s" % req.prop_type
                    if isinstance(_uc, (int, float)):
                        _vc, _cc = _sigmod.clamp_projection(float(proj_val), _uc)
                        _cb.update({"projection_only_uncapped": round(_uc, 2), "projection_only": round(_vc, 2),
                                    "capped": bool(_cc or _cb.get("wp_capped")),
                                    "adjustment": {"projection": round(_vc - float(proj_val), 2),
                                                   "win_prob_pts": _cb.get("wp_adjust_total_pts")}})
                        if (req.prop_type in _mix_props and isinstance(_rpc, dict)
                                and isinstance(_rpc.get("p_over"), (int, float))):
                            _cb["p_over_only"] = round(float(_rpc["p_over"]), 4)
                            _cb["p_over_posted_run"] = (round(float(_rpb["p_over"]), 4)
                                                        if isinstance(_rpb.get("p_over"), (int, float)) else None)
                            _cb["lean_only"] = "OVER" if _rpc["p_over"] >= 0.5 else "UNDER"
                        elif isinstance(req.prop_line, (int, float)) and req.prop_line:
                            _cb["lean_only"] = ("OVER" if _vc > req.prop_line
                                                else "UNDER" if _vc < req.prop_line else None)
                    # Confidence with the combined number in place of the posted one.
                    _cb["confidence_only"], _cb["confidence_method"] = None, None
                    _pcap, _dcl = _L.get("_pre_cap"), _L.get("_data_ceiling")
                    _po_c = _cb.get("p_over_only")
                    if req.prop_type == "Fantasy Score" and isinstance(_po_c, (int, float)) \
                            and isinstance(_pcap, (int, float)) and isinstance(result.get("fs_p_over"), (int, float)):
                        _fp = float(result["fs_p_over"])
                        # The posted number's caps, exactly (FREEZE_LOG 31): no moneyline
                        # 70; a divergent play FS_DIVERGENT_CONF_CAP (100 = none).
                        _lim = 100.0
                        if not result.get("fs_anchored", True):
                            _lim = min(_lim, float(FS_DIVERGENCE_CONF_CAP))
                        if result.get("fs_divergent"):
                            _lim = min(_lim, float(FS_DIVERGENT_CONF_CAP))
                        _bp_ = min(100.0 * max(_fp, 1.0 - _fp), _lim)
                        _bn_ = min(100.0 * max(_po_c, 1.0 - _po_c), _lim)
                        _cb["confidence_only"] = finalize_confidence(float(_pcap) - _bp_ + _bn_, req.prop_type, _dcl)
                        _cb["confidence_method"] = "probability base replaced; every other modifier held"
                    elif req.prop_type == "Break Points Won" and isinstance(_po_c, (int, float)) \
                            and isinstance(_pcap, (int, float)) and isinstance(_L.get("_bp_prob_conf"), (int, float)) \
                            and isinstance(_L.get("_bp_composite_conf"), (int, float)):
                        _w_ = BP_PROB_CONF_WEIGHT
                        _bl_p = _w_ * float(_L["_bp_prob_conf"]) + (1.0 - _w_) * float(_L["_bp_composite_conf"])
                        _bl_n = _w_ * 100.0 * max(_po_c, 1.0 - _po_c) + (1.0 - _w_) * float(_L["_bp_composite_conf"])
                        if not result.get("bp_anchored", True):
                            _bl_p, _bl_n = min(_bl_p, 70.0), min(_bl_n, 70.0)
                        _cb["confidence_only"] = finalize_confidence(float(_pcap) - _bl_p + _bl_n, req.prop_type, _dcl)
                        _cb["confidence_method"] = "probability half of the blend replaced; composite and every other modifier held"
                    elif req.prop_type == "Player Total Games Won":
                        _cb["confidence_method"] = "not recomputed (structural guards depend on the lean)"
                    elif isinstance(_cb.get("projection_only"), (int, float)) and isinstance(confidence, (int, float)):
                        _cc_ = float(confidence)
                        _cb["confidence_method"] = "held at posted (no built signal adjusts confidence; edge cap off)"
                        if (req.prop_type == "Aces" and isinstance(req.prop_line, (int, float))
                                and abs(float(_cb["projection_only"]) - req.prop_line) >= ACE_BIG_EDGE_ACES
                                and _cc_ > ACE_BIG_EDGE_CONF_CAP):
                            _cc_ = float(ACE_BIG_EDGE_CONF_CAP)
                            _cb["confidence_method"] = "held at posted, Aces big-edge cap re-applied"
                        _cb["confidence_only"] = int(round(_cc_))
                    # Signal 7 is confidence-only: its capped points ride on top.
                    _mo_blk = _extra.get("motivation") or {}
                    _mo_adj = (_mo_blk.get("adjustment") or {}).get("confidence_pts_capped")
                    if (isinstance(_cb.get("confidence_only"), (int, float)) and isinstance(_mo_adj, (int, float))
                            and _mo_adj):
                        _cb["confidence_only"] = int(round(max(0.0, min(100.0, float(_cb["confidence_only"]) + float(_mo_adj)))))
                        _cb["signals_in"].append("motivation")
                        _cb["confidence_method"] = (_cb.get("confidence_method") or "") + "; motivation points added"
                    elif _mo_blk.get("missing") or not _mo_blk.get("applies") or not _mo_adj:
                        _cb["signals_out"]["motivation"] = (str(_mo_blk.get("reason"))[:70] if _mo_blk.get("reason")
                                                            else "no flag fired")
                    _cb["current"] = {"projection": proj_val, "lean": lean, "confidence": confidence,
                                      "win_prob": (round(float(_sig_cur), 4) if isinstance(_sig_cur, (int, float)) else None)}
                except Exception as _c_exc:  # noqa: BLE001
                    _cb = {"applies": True, "missing": True, "reason": "combined block failed: %s" % str(_c_exc)[:120]}
                _extra["combined"] = _cb
                logger.info("SIGNAL combined | %s %s | %s", req.player_name, req.prop_type,
                            ("missing: " + str(_cb.get("reason"))) if _cb.get("missing")
                            else "in %s | wp %s -> %s | es %s | proj %s -> %s | lean %s -> %s | conf %s -> %s" % (
                                _cb.get("signals_in"), (_cb.get("current") or {}).get("win_prob"), _cb.get("wp_combined"),
                                _cb.get("es_combined"), proj_val, _cb.get("projection_only"), lean, _cb.get("lean_only"),
                                confidence, _cb.get("confidence_only")))
                _signals = {"version": 1, "caps": dict(_sigmod.CAPS), "market": _cap, **_extra}
                _signals_full = _signals
                logger.info("SIGNAL market | %s %s | %s", req.player_name, req.prop_type,
                            ("missing: " + str(_cap.get("reason"))) if _cap.get("missing")
                            else "wp %.3f -> %.3f proj %s -> %s lean %s -> %s capped=%s" % (
                                float(_sig_cur), float(_cap["wp_shadow"]), proj_val,
                                _cap.get("projection_only"), lean, _cap.get("lean_only"),
                                _cap.get("capped")))
                # ── SIZE BUDGET (operator 2026-10-15): under 15 KB per pick.
                # Past 12 KB the full block goes to the durable cache (4 days)
                # and the response carries a summary + reference; the results
                # log swaps the full block back in when the pick is recorded.
                _sig_s = json.dumps(_signals, default=str, separators=(",", ":"))
                _signals["size_bytes"] = len(_sig_s)
                if len(_sig_s) > _sigmod.SUMMARY_AT_BYTES:
                    import hashlib as _hl
                    from src import database as _sdb
                    _ref = _hl.sha1(("%s|%s|%s|%s|%s" % (req.player_id, req.opponent_id, req.prop_type,
                                                         req.prop_line, time.time())).encode()).hexdigest()[:20]
                    if _sdb.cache_set("sigfull:" + _ref, _signals, ttl_seconds=4 * 86400):
                        _full_n = len(_sig_s)
                        _signals = _sigmod.summary(_signals)
                        _signals.update({"full_ref": _ref, "size_bytes_full": _full_n})
                        logger.warning("SIGNALS | block %d bytes > %d for %s %s — full detail stored "
                                       "server-side as %s, summary sent", _full_n, _sigmod.SUMMARY_AT_BYTES,
                                       req.player_name, req.prop_type, _ref)
                    else:
                        logger.warning("SIGNALS | block %d bytes over the %d summary mark and the durable "
                                       "cache is unavailable — sending the full block", len(_sig_s),
                                       _sigmod.SUMMARY_AT_BYTES)
        except Exception:  # noqa: BLE001 — the shadow layer must never cost a projection
            logger.exception("SIGNALS | shadow block failed for %s %s (ignored)",
                             req.player_name, req.prop_type)
            _signals = {"version": 1, "error": "shadow block failed"}

        # ── MATCH CONTEXT FOR THE PROJECTIONS TAB (operator 2026-10-15) ──────
        # Each player's Elo, the market price, each player's recent schedule
        # and the conditions at the venue, published as member-facing stats.
        # DISPLAY ONLY: read after the posted projection, lean and confidence
        # are final, from readings this request already took, and fed back
        # into nothing. Readings only — no signal adjustment or signal-only
        # projection is published. The start time is the moneyline event's
        # only when that event is THIS match.
        _match_context = None
        try:
            from src import match_context as _mctx
            _mctx_start = getattr(req, "start_timestamp", None)
            if (isinstance(_match_ml, dict) and _match_ml.get("opponent_matches") is not False
                    and isinstance(_match_ml.get("start_timestamp"), (int, float))):
                _mctx_start = _match_ml["start_timestamp"]
            _match_context = _mctx.build(
                _signals_full if isinstance(_signals_full, dict) else _signals,
                req.player_id, req.opponent_id, req.surface, req.tour, _mwp_market,
                p1_data.get("all_matches") or [], p2_data.get("all_matches") or [],
                _mctx_start, req.court or "")
        except Exception:  # noqa: BLE001 — display enrichment must never cost a projection
            logger.exception("MATCH CONTEXT | failed for %s %s (ignored)",
                             req.player_name, req.prop_type)

        # ── CONFIDENCE AS THE CHANCE IT HITS, EDGE AS VALUE — SHADOW (FREEZE_LOG 33)
        # The mixture props' probability of the lean side, its walk-forward
        # calibrated value, the per-leg edge against break-even and the data
        # requirement, kept apart from the number. Nothing posted moves.
        _conf_shadow = None
        try:
            from src import calibration as _calib
            _conf_shadow = _calib.shadow(
                req.prop_type, lean,
                {"Break Points Won": result.get("bp_p_over"),
                 "Player Total Games Won": _ptgw_p_over,
                 "Fantasy Score": _fs_p_over}.get(req.prop_type),
                _data_ceiling, confidence, getattr(req, "odds_type", "standard"))
            # Break Points' level trusted by its data (FREEZE_LOG 34): the same
            # shadow on the reliability-weighted probability, with its own map.
            _rel = result.get("bp_rel_shadow") if req.prop_type == "Break Points Won" else None
            if isinstance(_conf_shadow, dict) and isinstance(_rel, dict):
                _cs_rel = _calib.shadow(req.prop_type, lean, _rel.get("p_over"), _data_ceiling,
                                        confidence, getattr(req, "odds_type", "standard"), variant="rel")
                if isinstance(_cs_rel, dict):
                    _conf_shadow.update({
                        "p_side_rel": _cs_rel["p_side_raw"], "p_side_cal_rel": _cs_rel["p_side_cal"],
                        "shadow_conf_rel": _cs_rel["shadow_conf"], "ev_pts_rel": _cs_rel["ev_pts"],
                        "map_n_rel": _cs_rel["map_n"], "rel_reliability": _rel.get("reliability"),
                        "rel_level_live": _rel.get("level_live"), "rel_level": _rel.get("level_rel"),
                        "rel_cell": _rel.get("cell")})
        except Exception:  # noqa: BLE001 — a shadow must never cost a projection
            logger.exception("calibration shadow failed (ignored)")
        _payload = {
            "conf_shadow":          _conf_shadow,
            "model_projection":     proj_val,
            # What the bias correction moved this number by (0.0 when off or
            # when the prop has too little graded history to estimate it).
            "bias_correction":      round(bias_correction, 3),
            "model_projection_premull": round(proj_val_premodel, 1) if isinstance(proj_val_premodel, (int, float)) else None,
            # Game spread (None unless `spread` was supplied)
            "spread_p_cover":       (_spread_res or {}).get("p_cover"),
            "spread_margin_proj":   (_spread_res or {}).get("margin_proj"),
            "spread_value":         (_spread_res or {}).get("spread"),
            "spread_scenarios":     (_spread_res or {}).get("scenarios"),
            # The win probability the spread was priced on (percent) and
            # whether it blended the market moneyline — shown on the card so
            # the cover answer and the number beside it describe one match.
            "spread_win_prob":      (round(_spread_wp * 100.0, 1)
                                     if isinstance(_spread_wp, (int, float)) and _spread_res
                                     else None),
            "spread_anchored":      bool(_spread_anchored) if _spread_res else False,
            "recent_form_avg":      recent_form_avg,
            "consistency_tier":     consistency_tier,
            "retirement_risk":      retirement_risk,
            "pct_completed":        pct_completed,
            # NEW SIGNALS — indoor flag (1) + surface tiebreak rates (3)
            "indoor_court":         is_indoor_hard,
            # The raw answer, independent of the Hard gate: an indoor CLAY tie
            # is still indoor, and the record should say so even though no
            # adjustment currently applies to it.
            "indoor_venue":         bool(_indoor_known),
            "indoor_source":        ("request" if isinstance(req.indoor, bool)
                                     else "court-name"),
            "altitude_court":        is_altitude,
            "altitude_pct":          alt_pct,
            "player_tiebreak_rate":   p1_tb_rate,
            "opponent_tiebreak_rate": p2_tb_rate,
            "lean":                 lean,
            "confidence":           confidence,
            "confidence_cap_reason": confidence_cap_reason,
            # Shadow-signal log (FREEZE_LOG 17): computed above, applied nowhere.
            "signals":              _signals,
            # Member-facing match context for the Projections tab: readings
            # only (ratings, market, schedule, conditions), display only.
            "match_context":        _match_context,
            # ── EDGE AS ITS OWN NUMBER (2026-09-24) ──────────────────────────
            # edge_sigma  — |projection − line| / σ. How far this projection sits
            #               from the book in units of the player's own spread.
            #               This is the "are we beating the book" number.
            # edge_pct    — the same gap as a fraction of the line. Kept because
            #               _edge_cap still uses it, but it is the WORSE ruler:
            #               a 34% edge is ~1.5 double faults on a 4.5 line and
            #               ~4.3 games on a 12.5 line.
            # confidence_data_only — SHADOW. Confidence with no line-derived
            #               ceiling: data quality + the prop's own variance
            #               ceiling only. Nothing selects on it yet.
            # ── FRESHNESS (2026-09-24) — court load, for display and measurement.
            # health_score 0-100 (100 = rested). `_basis` is the human sentence;
            # the component counts are published so the number can be argued
            # with rather than taken on faith. None = not enough recent match
            # history to judge, which is NOT the same as fresh.
            "health_score":         _fresh.get("score"),
            "health_basis":         _fresh.get("basis"),
            "health_days_rest":     _fresh.get("days_rest"),
            "health_event_games":   _fresh.get("event_games"),
            "health_event_matches": _fresh.get("event_matches"),
            "health_games_7d":      _fresh.get("games_7d"),
            "health_penalties":     _fresh.get("penalties"),
            "health_conf_penalty":  -_fresh_pen if _fresh_pen else 0,
            "opponent_health_score": _fresh_opp.get("score"),
            "opponent_health_basis": _fresh_opp.get("basis"),
            "edge_sigma":           (round(conf_result["edge_sigma"], 3)
                                     if isinstance(conf_result.get("edge_sigma"),
                                                   (int, float)) else None),
            "edge_pct":             (round(abs(proj_val - req.prop_line)
                                           / req.prop_line * 100.0, 2)
                                     if (isinstance(proj_val, (int, float))
                                         and req.prop_line) else None),
            "confidence_data_only": conf_result.get("confidence_data_only"),
            # A1 interim BP outcome-inversion guard (Break Points Won only; None
            # for other props). Projection/confidence are unchanged — the bot
            # excludes suspended BP picks from the board.
            "bp_suspended":         result.get("bp_suspended"),
            "bp_suspend_reason":    result.get("bp_suspend_reason"),
            "confidence_breakdown": conf_result["breakdown"],
            # ── PTGW scenario-mixture surface (None for other props) ──────────────
            "ptgw_p_over":          _ptgw_p_over,
            "ptgw_p_win_match":     (round(_ptgw_p_win, 4)
                                     if isinstance(_ptgw_p_win, (int, float)) else None),
            "ptgw_scenario_probs":  result.get("ptgw_scenario_probs"),
            "ptgw_implied_claim":   _ptgw_implied_claim,
            "ptgw_knife_edge":      _ptgw_knife_edge,
            "ptgw_coin_flip":       result.get("ptgw_coin_flip"),
            "ptgw_guard_note":      _ptgw_guard_note,
            # Win-prob anchor (model / de-vigged market / blended) + anchored flag.
            "ptgw_model_wp":        result.get("ptgw_model_wp"),
            "ptgw_market_wp":       result.get("ptgw_market_wp"),
            "ptgw_blended_wp":      result.get("ptgw_blended_wp"),
            "ptgw_anchored":        result.get("ptgw_anchored"),
            # ── Fantasy Score scenario-mixture surface (None for other props) ─────
            "fs_p_over":            _fs_p_over,
            "fs_scenario_probs":    result.get("fs_scenario_probs"),
            "fs_scenario_breakdown": result.get("fs_scenario_breakdown"),
            "fs_fair_line":         result.get("fs_fair_line"),
            "fs_mixture_mean":      result.get("fs_mixture_mean"),
            "fs_implied_claim":     _fs_implied_claim,
            "fs_line_position":     _fs_line_position,
            "fs_divergent":         _fs_divergent,
            "fs_guard_note":        _fs_guard_note,
            "fs_knife_edge":        _fs_knife_edge,
            # Win-prob anchor (model / de-vigged market / blended) + anchored flag.
            "fs_model_wp":          result.get("fs_model_wp"),
            "fs_market_wp":         result.get("fs_market_wp"),
            "fs_blended_wp":        result.get("fs_blended_wp"),
            "fs_anchored":          result.get("fs_anchored"),
            # FS drivers surfaced for the display (aces / DFs / sets compose the number).
            "fs_ace_proj":          result.get("fs_ace_proj"),
            "fs_df_proj":           result.get("fs_df_proj"),
            # ── Break Points Won scenario-mixture surface (A2; None for others) ───
            "bp_p_over":            _bp_p_over,
            "bp_scenario_probs":    result.get("bp_scenario_probs"),
            "bp_scaled_means":      result.get("bp_scaled_means"),
            "bp_fair_line":         result.get("bp_fair_line"),
            "bp_base_proj":         result.get("bp_base_proj"),
            "bp_mixture_mean":      result.get("bp_mixture_mean"),
            "bp_implied_claim":     _bp_implied_claim,
            "bp_knife_edge":        _bp_knife_edge,
            "bp_coin_flip":         bool(result.get("bp_coin_flip")),
            # ── SPORTSBOOK PRICES for this matchup (FanDuel) ─────────────────
            # A pick'em line is not a market: PrizePicks and Underdog post .5 at
            # a fixed payout to split action, so "our projection vs the line" has
            # never been a comparison against a probability. These are real
            # two-way prices, de-vigged the same proportional way the Sofascore
            # moneyline anchor already is, so the two are directly comparable.
            #
            # Scoped to matches that are ALREADY on a DFS board, because that is
            # the only time this endpoint is called during a scan — reading the
            # whole tour would be ~86 event calls for props we never price.
            #
            # Enrichment, never a dependency: book_odds swallows its own failures
            # and returns {"found": False}, so an unreachable book cannot break a
            # projection that works without it.
            "book_odds":            _book_odds,
            # Win-prob anchor (model / de-vigged market / blended) + anchored flag.
            "bp_model_wp":          result.get("bp_model_wp"),
            "bp_market_wp":         result.get("bp_market_wp"),
            "bp_blended_wp":        result.get("bp_blended_wp"),
            "bp_anchored":          result.get("bp_anchored"),
            # ── Total Games sportsbook anchor (None for other props) ──────────────
            # model proj / de-vigged book O-U line / blended proj + edge vs the
            # PrizePicks line and a divergence flag (|model − book| > 3 games).
            "tg_book_line":         result.get("tg_book_line"),
            "tg_model_proj":        result.get("tg_model_proj"),
            "tg_blended_proj":      result.get("tg_blended_proj"),
            "tg_book_over_prob":    result.get("tg_book_over_prob"),
            "tg_book_under_prob":   result.get("tg_book_under_prob"),
            "tg_book_edge":         result.get("tg_book_edge"),
            "tg_anchored":          result.get("tg_anchored"),
            "tg_divergent":         result.get("tg_divergent"),
            # Feature 3 — data freshness / injury flag (advisory)
            "freshness_level":      _freshness.get("level", ""),
            "freshness_message":    _freshness.get("message", ""),
            "freshness_days":       _freshness.get("days_since_last"),
            "environment":          env_key,
            "environment_label":    env_label,
            "player_stats":         p1_s,
            "opponent_stats":       p2_s,
            # Min-viable stats that fell back to a tour-average estimate (UI shows ~est)
            "player_tour_avg_stats":   p1_gw_est,
            "opponent_tour_avg_stats": p2_gw_est,
            "player_archetype":     p1_arch,
            "opponent_archetype":   p2_arch,
            # Match Charting Project playstyle fields REMOVED 2026-10-14 (operator,
            # licensing: the dataset is CC BY-NC-SA, non-commercial). They were
            # diagnostic only and never rendered; nothing reads them.
            # Serve/Return Profile badge (distinct from playing-style archetype)
            "player_serve_profile":   p1_serve_profile,
            "opponent_serve_profile": p2_serve_profile,
            # Handedness
            "player_handedness":    player_hand,
            "opponent_handedness":  opponent_hand,
            "handedness_edge":      handedness_edge,
            "opponent_ace_against": opponent_ace_against,
            # Data source transparency
            "ta_available":         bool(player_ta or opponent_ta),
            "player_ta_matches":    p1_ta_career,
            "opponent_ta_matches":  p2_ta_career,
            "player_ss_matches":    p1_ss_recent,
            "opponent_ss_matches":  p2_ss_recent,
            "player_surface_fallback":   p1_fallback,
            "opponent_surface_fallback": p2_fallback,
            # ADMIN DIAGNOSTIC — present ONLY when the caller sent debug=true.
            # No bot or frontend caller does, so it never reaches a member-facing
            # post. `None` on every normal request.
            "component_trace":        _ctrace,
            "data_quality":           data_quality,       # player (p1)
            "opponent_data_quality":  opp_data_quality,   # opponent (p2)
            # Surface-affinity differential (positive = this surface suits them
            # relative to their OWN all-surface baseline).
            "player_surface_affinity":   result.get("p_affinity"),
            "opponent_surface_affinity": result.get("o_affinity"),
            "surface_affinity_gap":      result.get("affinity_gap"),
            "surface_affinity_shift":    result.get("affinity_shift"),
            # Full best->worst held-out surface ranking per player.
            "player_surface_ranking":    p1_s.get("surface_ranking"),
            "opponent_surface_ranking":  p2_s.get("surface_ranking"),
            # Depth status AFTER hysteresis — the single source of truth for every
            # depth gate (the backend's own ceilings and the bot's PTGW bar), so a
            # noisy count can't make them disagree.
            "player_deep":            _deep_with_hysteresis(
                req.player_id, req.surface, p1_ta_career, req.player_name or "p1"),
            "opponent_deep":          _deep_with_hysteresis(
                req.opponent_id, req.surface, p2_ta_career, req.opponent_name or "p2"),
            # Limited-surface-data flags (ISSUE 2 — <10 surface matches)
            "player_limited_data":     player_limited_data,
            "opponent_limited_data":   opponent_limited_data,
            "player_surface_n":        p1_surface_n,
            "opponent_surface_n":      p2_surface_n,
            # Stale-cache freshness (ISSUE 1 — served from a prior snapshot)
            # ── WAS THE HISTORY ACTUALLY COMPLETE? ──────────────────────
            # A page of a player's match history can fail to fetch (403, dead
            # proxy port, timeout). That used to be indistinguishable from a page
            # with no matches on it, so ~30 matches would vanish from the middle
            # of the sample and the projection simply came out different from the
            # last run with nothing reporting a problem — the cause of the same
            # prop being priced twice with two different numbers.
            #
            # It is surfaced rather than raised: the card still shows a
            # projection (a user running /prop wants an answer), but it says the
            # history was partial and the confidence is capped, because a number
            # built on a sample with a hole in it has genuinely earned less trust.
            "fetch_incomplete":        _fetch_incomplete,
            "fetch_incomplete_detail": _fetch_detail,
            "data_stale":              p1_stale or p2_stale,
            # Projection quality flags
            "sanity_failed":        result.get("sanity_failed", False),
            "used_opp_tour_avg":    result.get("used_opp_tour_avg", False),
            "conv_rate_fallback":   result.get("conv_rate_fallback", False),
            "data_warning":         data_warning,
            # Break Points — surface vs overall breakdown + momentum (BP prop only)
            "bp_surf_conv_pct":      result.get("surf_conv_pct"),
            "bp_overall_conv_pct":   result.get("overall_conv_pct"),
            "bp_blended_conv_pct":   result.get("conv_rate_pct"),
            "bp_surf_opp_faced":     result.get("surf_opp_bp_faced"),
            "bp_overall_opp_faced":  result.get("overall_opp_bp_faced"),
            "bp_blended_opp_faced":  result.get("opp_bp_faced"),
            "bp_surf_conv_sample":   result.get("surf_conv_sample"),
            "bp_overall_conv_sample": result.get("overall_conv_sample"),
            "bp_opp_surf_sample":    result.get("opp_surf_sample"),
            "bp_surf_only_flag":     result.get("surf_only_flag", False),
            "bp_opp_projected":      result.get("opp_projected_bp_won"),
            "bp_momentum_bonus":     result.get("momentum_bonus"),
            "bp_surf_momentum_mult": result.get("surface_momentum_mult"),
            "bp_bo5_momentum_mult":  result.get("bo5_momentum_mult"),
            "bp_base_proj":          result.get("base_proj"),
            # ── THE MULTIPLIERS THEMSELVES ───────────────────────────────────
            # base = C1 × C2 × (C3/100) × C4 × C5 × C6, and until now only C1
            # and C3 left the backend: C2, C4, C5 and C6 were computed, returned
            # by props.py and dropped here. That is why a base that moved 6.49 ->
            # 4.33 on one matchup could not be attributed — a quarter of the
            # move sat in factors nothing recorded. They are cheap to carry and
            # they are the difference between "the projection changed" and
            # "the projection changed BECAUSE".
            "bp_c1_opp_faced":       result.get("opp_bp_faced"),
            "bp_c1_tour_avg_used":   result.get("used_opp_tour_avg"),
            "bp_c2_returner_mult":   result.get("returner_mult"),
            "bp_c3_conv_pct":        result.get("conv_rate_pct"),
            "bp_c4_serve_quality":   result.get("serve_quality_adj"),
            "bp_c5_surface_adj":     result.get("player_surface_adj"),
            "bp_c5_surf_delta_pp":   result.get("player_surf_delta_pp"),
            "bp_c6_cpr_mod":         result.get("cpr_mod"),
            "bp_hand_factor":        result.get("hand_bp_factor"),
            # momentum cap / raw / capped already ship further down this dict —
            # not repeated here, because a duplicate key in a literal silently
            # wins and the loser is invisible.
            # Opponent serve-quality fields read directly (non-prefixed) by the
            # frontend BP stat comparison — these were previously not exposed,
            # leaving the Hold Rate and Serve Quality cells blank.
            "opp_hold_rate_pct":     result.get("opp_hold_rate_pct"),
            "opp_serve_tier":        result.get("opp_serve_tier"),
            # ── Opponent-quality-weighted averages (Improvement 1) ──
            "bp_generated_raw_avg":       p1_s.get("return_bp_opportunities_raw_avg"),
            "bp_generated_weighted_avg":  p1_s.get("return_bp_opportunities_weighted_avg"),
            "bp_converted_raw_avg":       p1_s.get("bp_converted_raw_avg"),
            "bp_converted_weighted_avg":  p1_s.get("bp_converted_weighted_avg"),
            "quality_match_rate":         p1_qw_match_rate,
            "stats_inflated":             p1_stats_inflated,
            # ── BP generated + games-won + server-quality badge (Parts 1/2/5) ──
            "bp_generated_per_match":     result.get("bp_generated_per_match"),
            "bp_generated_quality_adj":   result.get("bp_generated_quality_adj"),
            "bp_forward_server_factor":   result.get("forward_server_factor"),
            "player_service_games_won_pct": result.get("player_service_games_won_pct"),
            "player_return_games_won_pct":  result.get("player_return_games_won_pct"),
            "opp_service_games_won_pct":    result.get("opp_service_games_won_pct"),
            "opp_return_games_won_pct":     result.get("opp_return_games_won_pct"),
            # Tour-relative badge (Step 7): append the tour so the tier is
            # clearly judged vs WTA/ATP peers, e.g. "Elite Server · WTA".
            "opp_server_quality_tier":      (f"{result.get('opp_server_quality_tier')} · {req.tour}"
                                             if result.get("opp_server_quality_tier") else None),
            # Player return / blended conversion echoed for completeness
            "conv_rate_pct":         result.get("conv_rate_pct"),
            "player_bp_won_per_match":  result.get("player_bp_won_per_match"),
            "player_bp_opps_per_match": result.get("player_bp_opps_per_match"),
            "p1_ret":                result.get("p1_ret"),
            "p2_srv":                result.get("p2_srv"),
            "match_format":          result.get("match_format", match_fmt),
            "match_format_label":    match_format_label,
            "is_atp_gs":             _is_atp_gs,
            "qualifying":            _qualifying,
            # ── Expected-sets engine (all prop types expose these) ────────────
            "expected_sets":         result.get("expected_sets"),
            "competitiveness":       result.get("competitiveness"),
            "win_prob_gap":          result.get("win_prob_gap"),
            # DISPLAYED win probability = the one the projection actually USED.
            #
            # result["p1_win_prob"] is the model's own unanchored read, carried
            # over from the Total Games projector. Every scenario-mixture prop
            # then blends it with the de-vigged market (WINPROB_MARKET_WEIGHT)
            # and projects off THAT, so the card was quoting a number the maths
            # had already overruled. Michelsen v Merida, 9/3 POTD: the card read
            # 39% (model) while the market had him a 60% favourite and the
            # projection used the 50.5% blend — so it showed the pick's own
            # player as a heavy underdog when nothing in the model believed that.
            #
            # FREEZE_LOG 18: every prop on a match now shows the match's ONE
            # shared win probability (the number every projector was sized on).
            "p1_win_prob":           round(_mwp * 100.0, 1),
            "p2_win_prob":           round(100.0 - _mwp * 100.0, 1),
            "match_win_prob":        round(_mwp * 100.0, 1),
            "match_win_prob_model":  round(_mwp_model * 100.0, 1),
            # FREEZE_LOG 50: which model share was used, and the other numbers
            # beside it (the estimator's, the raw Elo, each side's level).
            "match_win_prob_model_source": _mwp_source,
            "match_win_prob_estimator": round(_mwp_heuristic * 100.0, 1),
            "match_win_prob_elo_raw": (round(float(_mwp_level["p_raw"]) * 100.0, 1) if _mwp_level else None),
            "player_level_365d": (_mwp_level or {}).get("level_player"),
            "opponent_level_365d": (_mwp_level or {}).get("level_opponent"),
            "match_win_prob_market": (round(_mwp_market * 100.0, 1) if _mwp_anchored else None),
            "match_win_prob_anchored": bool(_mwp_anchored),
            "match_affinity_shift":  _mwp_detail.get("affinity_shift"),
            "avg_historical_sets":   result.get("avg_historical_sets"),
            "per_set_scale":         result.get("per_set_scale"),
            "is_bo5":                result.get("is_bo5", _is_atp_gs),
            "aces_per_set":          result.get("aces_per_set"),
            "df_per_set":            result.get("df_per_set"),
            "bp_won_per_set":        result.get("bp_won_per_set"),
            # ── Player Total Games Won breakdown (this prop only) ──────────────
            "games_held":            result.get("games_held"),
            "games_broken":          result.get("games_broken"),
            "player_hold_rate":      result.get("hold_rate"),
            "opp_hold_rate_g":       result.get("opp_hold_rate"),
            "player_break_rate":     result.get("break_rate"),
            "games_combined_ref":    result.get("games_combined"),
            # ── ST Pace Index / Surface Speed Tier ────────────────────────────
            "court_pace_index":      round(cpr, 1),
            "court_speed_tier":      _speed_tier,
            "court_st_source":       _st_source_label,   # 'st_live' | 'hardcoded'
            "court_yoy_note":        _yoy_note,
            # Reality-check flags (BP prop only)
            "bp_high_projection":    result.get("bp_high_projection", False),
            "bp_high_threshold":     result.get("bp_high_threshold"),
            "bp_momentum_capped":    result.get("bp_momentum_capped", False),
            "bp_momentum_cap":       result.get("bp_momentum_cap"),
            "bp_momentum_raw":       result.get("bp_momentum_raw"),
            # ── TA recent-window metadata (Prop Projection tab) ───────────────
            "player_ta_recent_tier":      p1_recent_meta["tier"],
            "player_ta_recent_matches":   p1_recent_meta["surface_n"],
            "player_ta_recent_all_n":     p1_recent_meta["all_surfaces_n"],
            "player_ta_recent_warning":   p1_recent_meta["warning"],
            "player_ta_recent_note":      p1_recent_meta["note"],
            "player_ta_penalty_kind":     p1_recent_meta.get("penalty_kind"),
            "player_ta_penalty":          p1_recent_meta.get("penalty", 0),
            "opponent_ta_recent_tier":    p2_recent_meta["tier"],
            "opponent_ta_recent_matches": p2_recent_meta["surface_n"],
            "opponent_ta_recent_all_n":   p2_recent_meta["all_surfaces_n"],
            "opponent_ta_recent_warning": p2_recent_meta["warning"],
            "opponent_ta_recent_note":    p2_recent_meta["note"],
            "opponent_ta_penalty_kind":   p2_recent_meta.get("penalty_kind"),
            "opponent_ta_penalty":        p2_recent_meta.get("penalty", 0),
            # Break Points Saved surface (None for other props): the volume chain
            # the projection is built from, so the display can show WHY rather
            # than only the number.
            "bps_faced_proj":       result.get("bps_faced_proj"),
            "bps_games_broken":     result.get("bps_games_broken"),
            "bps_service_games":    result.get("bps_service_games"),
            "bps_effective_hold":   result.get("bps_effective_hold"),
            "bps_save_rate":        result.get("bps_save_rate"),
            # Strength-of-field: both players' current ATP/WTA singles rank (None =
            # unranked / outside the top-500 cache) and the both-challenger-level
            # flag. The board deprioritizes challenger-vs-challenger matchups.
            "player_rank":                _p1_world_rank,
            "opponent_rank":              _p2_world_rank,
            "both_challenger_level":      _both_challenger_level,
            # Sofascore surface log (for bar chart; may fall back to Sackmann)
            "sofascore_surface_log": p1_chart_log,
            "chart_source":          chart_source,
            # Sackmann historical supplement metadata
            "player_sackmann_matches":   p1_sack_count,
            "opponent_sackmann_matches": p2_sack_count,
            "sackmann_weight":           p1_sack_weight,
            # Unified pool metadata (Sofascore + Sackmann merged)
            "player_unified_matches":    p1_unified_surf["matches"]    if p1_unified_surf else 0,
            "player_unified_win_rate":   p1_unified_surf["win_rate"]   if p1_unified_surf else None,
            "player_unified_sources":    p1_unified_surf["sources"]    if p1_unified_surf else [],
            "opponent_unified_matches":  p2_unified_surf["matches"]    if p2_unified_surf else 0,
            "opponent_unified_win_rate": p2_unified_surf["win_rate"]   if p2_unified_surf else None,
            "opponent_unified_sources":  p2_unified_surf["sources"]    if p2_unified_surf else [],
            "h2h_context": {
                "total":             h2h_total,
                "p1_wins":           h2h_summary.get("p1_wins", 0),
                "p2_wins":           h2h_summary.get("p2_wins", 0),
                "surface_matches":   h2h_surf_matches,
                "surface_p1_wins":   h2h_summary.get("surface_p1_wins", 0),
                "surface_p2_wins":   h2h_summary.get("surface_p2_wins", 0),
                "matches":           _df_records("matches"),
                "surface_matches_list": _df_records("surface_matches_df"),
                "ace_avg":           h2h_ace_avg,
                "df_avg":            h2h_df_avg,
                "bp_avg":            h2h_bp_avg,
                "games_avg":         h2h_games_avg,
                "date_range":        h2h_summary.get("date_range"),
                "surface_breakdown": h2h_summary.get("surface_breakdown", {}),
            },
            "plain_english_explanation": _build_explanation(
                req, result, lean, proj_val, req.prop_line, cpr,
                sackmann_weight=p1_sack_weight,
                sackmann_matches=p1_sack_count,
                ta_ss_matches=p1_ta_career,
            ),
            "ai_writeup": scouting,
            "raw_result": result,
            "player_surface_matches": _safe_matches(p1_surf_matches[:5]),
        }
        # The match's own id, so a priced play can be graded against it
        # (FREEZE_LOG 29) — only when the moneyline event IS this match.
        _payload["match_event_id"] = (
            _match_ml.get("event_id")
            if isinstance(_match_ml, dict) and _match_ml.get("opponent_matches") is not False
            else None)
        # FanDuel's three markets (FREEZE_LOG 81) — only when the bot's FanDuel
        # pass asks; every other request is exactly what it was.
        if getattr(req, "book_markets", False):
            _payload["book_markets"] = await _loop.run_in_executor(
                None, _price_book_markets, req, _mwp, _mwp_model, _mwp_market, p1_s, p2_s,
                h2h_games_avg, h2h_games_n, court_for_calc, cpr, match_fmt, player_ta_props,
                opponent_ta_props, result, _payload.get("match_event_id"), _match_ml)
        if getattr(req, "priced_play", False):
            _record_priced_play(req, _payload, _proj_pre_bias)
        # Cached under the full input signature, LINE INCLUDED — a moved line
        # arrives as a different key and re-prices, so the board a second tab
        # loads is the same board unless the book actually changed.
        _proj_cache_put(req, _payload)
        return _payload

    except Exception as e:
        logger.error("prop/calculate error: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# POST /api/h2h
# ---------------------------------------------------------------------------
@app.post("/api/h2h")
async def h2h_endpoint(req: H2HRequest):
    try:
        _h2h_loop = asyncio.get_event_loop()
        summary, stats = await asyncio.gather(
            _h2h_loop.run_in_executor(
                None, get_h2h_summary, req.tour, req.player1_id, req.player2_id, req.surface
            ),
            _h2h_loop.run_in_executor(
                None, get_h2h_stat_avg, req.tour, req.player1_id, req.player2_id, req.surface
            ),
        )

        def _df(key):
            df = summary.get(key)
            if df is None or (hasattr(df, "empty") and df.empty):
                return []
            return df.to_dict(orient="records") if hasattr(df, "to_dict") else []

        return {
            "total":                summary.get("total", 0),
            "p1_wins":              summary.get("p1_wins", 0),
            "p2_wins":              summary.get("p2_wins", 0),
            "surface_matches":      summary.get("surface_matches", 0),
            "surface_p1_wins":      summary.get("surface_p1_wins", 0),
            "surface_p2_wins":      summary.get("surface_p2_wins", 0),
            "h2h_rate":             summary.get("h2h_rate", 0.5),
            "matches":              _df("matches"),
            "surface_matches_list": _df("surface_matches_df"),
            "ace_avg":              stats.get("ace"),
            "df_avg":               stats.get("df"),
            "bp_avg":               stats.get("bp"),
            "games_avg":            stats.get("games_avg"),
            "date_range":           summary.get("date_range"),
            "surface_breakdown":    summary.get("surface_breakdown", {}),
        }
    except Exception as e:
        logger.error("h2h error: %s", e)
        raise HTTPException(status_code=500, detail=str(e))

# (Board Optimizer removed)
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
