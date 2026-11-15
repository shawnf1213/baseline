"""Shared set-up for the nfl_v3_rushpass analysis (2026-11-15).

Same arrangement as analysis/nfl_v2_fix/_env.py: this tree's backend/ first on
sys.path, the nflverse cache pointed at a SCRATCH copy (NFL_CACHE_DIR, refreshed
through 2026 week 10 by refresh.py), logging silenced. The production-information
rotation helpers (the reconstructed injury report, production's active-set rule)
are reused from the v3 analysis unchanged.

Read-only: nothing here writes outside the cache directory it is given.
"""
import logging
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
BACKEND = os.path.join(ROOT, "backend")
SCRATCH = (r"D:\claude-tmp\claude\9cd73c0fba3c2402"
           r"\e8d667b1-a1a0-4c03-a151-233c281e0f94\scratchpad")
DEFAULT_CACHE = os.path.join(SCRATCH, "nfl4", "cache")
os.environ.setdefault("NFL_CACHE_DIR", DEFAULT_CACHE)
os.environ.setdefault("NFL_CACHE_TTL", str(30 * 24 * 3600))   # never re-download mid-run
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
V3 = os.path.join(ROOT, "analysis", "nfl_v2_fix")
if V3 not in sys.path:
    sys.path.append(V3)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass
logging.disable(logging.CRITICAL)

# The graded priced lines (read-only dump of nflpp:* rows, 2026-11-15) and the
# earlier production fetches (posted picks weeks 2-8, website board snapshots).
PRICED = os.path.join(SCRATCH, "status1114", "nflpp_raw.json")
PROD_DIR_V3 = (r"D:\claude-tmp\claude\E--claude-tennis-app"
               r"\e8d667b1-a1a0-4c03-a151-233c281e0f94\scratchpad\nflfix")
OUT = os.path.join(SCRATCH, "nfl4")
