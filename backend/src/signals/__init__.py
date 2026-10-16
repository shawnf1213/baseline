"""
Shadow signals — FREEZE_LOG entry 17 (planned 2026-10-14, operator-directed).

WHAT A SIGNAL IS HERE. An adjustment to the tennis projection that is computed
and LOGGED with every pick but never applied to anything a member sees until
the operator approves that one signal. Each signal records, per pick:

    inputs          the raw values it read (or `missing`, with the reason)
    adjustment      what it would move, in the units the cap is written in
    projection_only the projection with ONLY this signal applied, alongside
                    the posted projection, so each signal is measured alone
    capped          whether the cap bound the adjustment

THE THREE RULES THIS PACKAGE ENFORCES, so no signal can forget them:

  1. OFF BY DEFAULT, SWITCHED WITHOUT A DEPLOY. `enabled(name)` is read at
     pick time from the durable cache override (set through
     /api/admin/signals) and falls back to the SIGNAL_<NAME>_ENABLED env var,
     which defaults off. Nothing in the projection path may apply a signal
     unless enabled() says so — and in this build nothing does.
  2. CAPS ARE FIXED IN CODE. Win probability ±8 points, projection ±8 percent,
     confidence ±6 points (operator, 2026-10-14). `clamp_*` are the only way a
     signal produces a number, and they report when they bind.
  3. MISSING MEANS NO ADJUSTMENT. A signal with no data logs `missing` and the
     reason; it never guesses.

`COMPUTE` is the master switch for the shadow computation itself (env
SIGNALS_SHADOW_COMPUTE, default on). It exists so the whole layer can be
silenced instantly, and so the byte-identical check can run the projection
with the layer off and on in one process and diff everything but `signals`.
"""
from __future__ import annotations

import logging
import os
import time

logger = logging.getLogger("baseline.signals")

NAMES = ("market", "elo", "fatigue", "weather", "pressure", "motivation")

CAPS = {
    "win_prob_pts": 8.0,       # points of win probability (0.08 as a fraction)
    "projection_pct": 8.0,     # percent of the posted projection
    "confidence_pts": 6.0,     # points of confidence
}

# Master switch for computing (not applying) the shadow layer.
COMPUTE = os.getenv("SIGNALS_SHADOW_COMPUTE", "1").strip() not in ("0", "false", "False", "off")


def compute_enabled() -> bool:
    return bool(COMPUTE)


# ── PER-SIGNAL ENABLE FLAG: durable override, then env, default off ──────────
_OVERRIDE_TTL_S = 20
_memo: dict = {}      # name -> (read_at, value or None)


def _env_on(name: str) -> bool:
    return os.getenv(f"SIGNAL_{name.upper()}_ENABLED", "").strip().lower() in (
        "1", "true", "yes", "on")


def _cache_key(name: str) -> str:
    return f"signal_enabled:{name}"


def enabled(name: str) -> bool:
    """Is this signal approved to APPLY? Override in the durable cache wins;
    otherwise the env var; otherwise off. Memoised 20 seconds."""
    if name not in NAMES:
        return False
    now = time.time()
    at, val = _memo.get(name, (0.0, None))
    if now - at > _OVERRIDE_TTL_S:
        val = None
        try:
            from .. import database
            v = database.cache_get(_cache_key(name))
            val = v.get("on") if isinstance(v, dict) else None
        except Exception:  # noqa: BLE001
            val = None
        _memo[name] = (now, val)
    if isinstance(val, bool):
        return val
    return _env_on(name)


def set_enabled(name: str, on) -> bool:
    """Admin switch. None clears the override (back to the env default)."""
    if name not in NAMES:
        return False
    try:
        from .. import database
        if on is None:
            database.cache_set(_cache_key(name), {"on": None}, ttl_seconds=1)
            _memo[name] = (time.time(), None)
        else:
            database.cache_set(_cache_key(name), {"on": bool(on)})
            _memo[name] = (time.time(), bool(on))
        logger.warning("SIGNALS | %s override set to %s", name, on)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("SIGNALS | could not set %s override: %s", name, exc)
        return False


def status() -> dict:
    return {"compute": compute_enabled(), "caps": dict(CAPS),
            "signals": {n: {"enabled": enabled(n), "env_default": _env_on(n),
                            "override": _memo.get(n, (0, None))[1]} for n in NAMES}}


# ── CAPS ─────────────────────────────────────────────────────────────────────
def clamp_win_prob(current: float, proposed: float) -> tuple:
    """(value within ±8 points of current, capped?)"""
    lim = CAPS["win_prob_pts"] / 100.0
    lo, hi = current - lim, current + lim
    v = min(hi, max(lo, proposed))
    return (max(0.02, min(0.98, v)), v != proposed)


def clamp_projection(current: float, proposed: float) -> tuple:
    """(value within ±8% of current, capped?). A zero or missing current
    projection cannot be capped relatively, so the proposal stands unclamped
    and that is reported."""
    if not isinstance(current, (int, float)) or current == 0:
        return (proposed, False)
    lim = abs(current) * CAPS["projection_pct"] / 100.0
    v = min(current + lim, max(current - lim, proposed))
    return (v, v != proposed)


def clamp_confidence(current: float, proposed: float) -> tuple:
    lim = CAPS["confidence_pts"]
    v = min(current + lim, max(current - lim, proposed))
    return (max(0.0, min(100.0, v)), v != proposed)


def missing(reason: str, **inputs) -> dict:
    """The record a signal returns when it has nothing to say."""
    return {"missing": True, "reason": reason, "inputs": inputs,
            "adjustment": None, "projection_only": None, "capped": False}


# ── SIZE BUDGET (operator, 2026-10-15) ───────────────────────────────────────
# The per-pick signals block stays under 15 KB as signals are added. Past
# SUMMARY_AT_BYTES the full block is stored server-side and the calculate
# response — the copy the bot carries back to /api/results/log — holds only
# this summary plus a reference; the results log swaps the full block back in
# when the pick is recorded, so picks.signals always keeps full detail.
BLOCK_BUDGET_BYTES = 15000
SUMMARY_AT_BYTES = 12000

_SUMMARY_KEYS = ("applies", "missing", "uncertain", "reason", "wp_shadow", "adjustment", "projection_only",
                 "p_over_only", "lean_only", "capped", "elo_wp", "fatigue_differential",
                 "multipliers", "conditions_used", "es_shadow", "es_delta",
                 "signals_in", "signals_out", "wp_combined", "es_combined", "confidence_only", "flags_fired",
                 "provisional")


def summary(block: dict) -> dict:
    """The compact form of a signals block: per signal, the outcome fields only."""
    out = {"version": block.get("version"), "summary": True}
    for k, v in (block or {}).items():
        if isinstance(v, dict) and k != "caps":
            out[k] = {kk: v.get(kk) for kk in _SUMMARY_KEYS if kk in v}
    return out
