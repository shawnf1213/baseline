"""
Hit rates — how often a player has cleared TONIGHT's line, sport-agnostic
(operator 2026-11-03: the L10 hit-rate list, the player graph and the
"🔥 Hit Rates" embed).

WHAT A SEGMENT MEANS. Every game is read against tonight's line, not against
the line the book hung that night: a segment is a HIT when the game's value
went over the line, a MISS when it fell short, and a PUSH (exactly on it) is
neither colour. "x/y" is hits over the games counted, so a push counts in y and
not in x — the tally the prop page has always printed (PropPage.jsx `rate`).

WHAT THE GRADE MEANS. A matchup grade, NOT A PICK: where tonight's opponent
ranks on the defensive measure each sport already computes for its projection,
in even fifths of the league — A the softest fifth for the stat, F the toughest
(see grade_for_rank). The sport modules choose the measure and say which.

Pure functions: no I/O, nothing raises on a bad value. The sport modules
(nba/hitrate.py, nfl/hitrate.py, src/hitrate.py for tennis) feed them.
"""

import math
import threading
import time

GRADES = ("A", "B", "C", "D", "F")
DEFAULT_N = 10
MAX_N = 100

# A "full role" game is one where he played at least this share of his usual
# minutes (NBA) or snap share (NFL), usual being the median of his last
# ROLE_RECENT games. Filters out the early exit, the blowout and the minutes
# restriction without asking the reader to pick a number.
ROLE_SHARE = 0.85
ROLE_RECENT = 20
ROLE_MIN_GAMES = 5


def num(x):
    """float(x), or None for None / NaN / anything unparseable."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def clamp_n(n, default: int = DEFAULT_N) -> int:
    v = num(n)
    if v is None:
        return default
    return max(1, min(MAX_N, int(v)))


def hit_of(value, line):
    """True over the line, False under it, None on it or when either is missing."""
    v, ln = num(value), num(line)
    if v is None or ln is None or v == ln:
        return None
    return v > ln


def summarize(values, line, n: int = DEFAULT_N) -> dict:
    """The L{n} read of `values` (NEWEST FIRST) against `line`.

    {strip: [1 hit | 0 miss | None push] newest first, hit, n, pct, avg}.
    With no line the strip is empty and hit/pct are None; avg still stands.
    """
    vals = [v for v in (num(x) for x in (values or [])) if v is not None][:clamp_n(n)]
    ln = num(line)
    avg = round(sum(vals) / len(vals), 1) if vals else None
    if ln is None or not vals:
        return {"strip": [], "hit": None, "n": len(vals), "pct": None, "avg": avg}
    strip = [None if v == ln else (1 if v > ln else 0) for v in vals]
    hit = sum(1 for s in strip if s == 1)
    return {"strip": strip, "hit": hit, "n": len(vals),
            "pct": int(round(100.0 * hit / len(vals))), "avg": avg}


def mean(values):
    vals = [v for v in (num(x) for x in (values or [])) if v is not None]
    return round(sum(vals) / len(vals), 1) if vals else None


def median(values):
    vals = sorted(v for v in (num(x) for x in (values or [])) if v is not None)
    if not vals:
        return None
    k = len(vals) // 2
    return vals[k] if len(vals) % 2 else (vals[k - 1] + vals[k]) / 2.0


def role_floor(values, share: float = ROLE_SHARE, recent: int = ROLE_RECENT,
               min_games: int = ROLE_MIN_GAMES):
    """share x the median of the most recent `recent` values (NEWEST FIRST),
    floored to a whole number; None with fewer than `min_games` values."""
    vals = [v for v in (num(x) for x in (values or [])) if v is not None][:recent]
    if len(vals) < min_games:
        return None
    m = median(vals)
    if m is None or m <= 0:
        return None
    return float(math.floor(m * share))


# ── RANKS AND GRADES ─────────────────────────────────────────────────────────
# Every rank here follows the app's convention: 1 = the TOUGHEST defence (the
# one that allows the least), `of` = the softest.
def rank_map(values: dict, tough_low: bool = True) -> dict:
    """{key: rank} over the keys with a number. tough_low: the LOWEST value is
    the toughest (rank 1) — true of anything "allowed"; False when a higher
    value is the tougher one (a sack rate). Ties take consecutive ranks in key
    order, so the result never depends on dict order."""
    have = [(k, num(v)) for k, v in (values or {}).items()]
    have = [(k, v) for k, v in have if v is not None]
    have.sort(key=lambda kv: ((kv[1] if tough_low else -kv[1]), str(kv[0])))
    return {k: i + 1 for i, (k, _) in enumerate(have)}


def grade_for_rank(rank, of):
    """A..F in even fifths of the field: A the softest fifth, F the toughest.

    q = (rank - 1) / (of - 1) runs 0 (toughest) to 1 (softest). Of 30: ranks
    25-30 A, 19-24 B, 13-18 C, 7-12 D, 1-6 F. Of 32: 26-32 A ... 1-7 F."""
    r, o = num(rank), num(of)
    if r is None or o is None or o < 2 or r < 1 or r > o:
        return None
    q = (r - 1.0) / (o - 1.0)
    return ("A" if q >= 0.8 else "B" if q >= 0.6 else "C" if q >= 0.4
            else "D" if q >= 0.2 else "F")


def tone_for_rank(rank, of) -> str:
    """'soft' (the softest third), 'tough' (the toughest third) or 'neutral'."""
    r, o = num(rank), num(of)
    if r is None or o is None or o < 2:
        return "neutral"
    q = (r - 1.0) / (o - 1.0)
    return "soft" if q > 2.0 / 3.0 else "tough" if q < 1.0 / 3.0 else "neutral"


def chip(key: str, label: str, rank, of, value=None, note: str = None) -> dict:
    """One context chip: what the opponent's defence ranks on one measure.
    Informational, never a pick."""
    r, o = num(rank), num(of)
    return {"key": key, "label": label,
            "rank": int(r) if r is not None else None,
            "of": int(o) if o is not None else None,
            "tone": tone_for_rank(r, o),
            "value": value, "note": note}


# ── A SMALL TTL MEMO ─────────────────────────────────────────────────────────
# The board read is the same for every member for minutes at a time, and the
# per-player index is the same for every request until the logs change.
class Memo:
    def __init__(self, ttl: float):
        self.ttl = float(ttl)
        self._d = {}
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            hit = self._d.get(key)
            if hit and (time.time() - hit[0]) < self.ttl:
                return hit[1]
        return None

    def put(self, key, value):
        with self._lock:
            self._d[key] = (time.time(), value)
            if len(self._d) > 4096:            # never grows without bound
                for k in sorted(self._d, key=lambda k: self._d[k][0])[:1024]:
                    self._d.pop(k, None)
        return value

    def clear(self):
        with self._lock:
            self._d.clear()
