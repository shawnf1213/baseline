"""
Signal 1 — market prices (shadow). FREEZE_LOG entry 17.

WHAT IT CAPTURES, at board generation and never after a match has started:

    moneyline     both players' prices from every reachable book, de-vigged
                  proportionally (the method the anchor already uses), and the
                  MEDIAN across books where several exist. Today that is
                  Sofascore and FanDuel; The Odds API was not approved.
    set betting   FanDuel's correct-score market where it exists, de-vigged
                  across its runners -> P(the match goes the distance).
    total games   FanDuel's match total line -> P(3 sets) through the fitted
                  p3_from_match_total. NEVER used for Total Games or Player
                  Total Games Won (operator rule); logged for every prop so
                  the exclusion is visible.

WHAT IT PROPOSES: a win probability at 75% market / 25% model (the production
blend is 70/30 on one book), and an expected-sets estimate from the median of
the available P(3 sets) readings. Both are capped against the CURRENT blended
numbers by signals.clamp_*. The projection with only this signal applied is
computed in main.py by re-running the prop's own mixture on the proposed
values; this module holds no projection maths.

MISSING MEANS MISSING. No moneyline from any book, or a match that has already
started, logs the reason and proposes nothing.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import statistics
import time

from . import clamp_win_prob, missing

logger = logging.getLogger("baseline.signals.market")

MARKET_WEIGHT = 0.75        # shadow blend: market share of the win probability
PROPS_NO_TOTALS = {"Total Games", "Player Total Games Won"}   # operator rule

_SCORE = re.compile(r"\b(\d)\s*[-–:]\s*(\d)\b")


def _dec(v):
    try:
        f = float(v)
        return f if f > 1.0 else None
    except (TypeError, ValueError):
        return None


def _devig(prices: list) -> list:
    """Proportional de-vig across any number of runners -> probabilities."""
    inv = [1.0 / p for p in prices if p]
    tot = sum(inv)
    return [x / tot for x in inv] if tot > 0 else []


def _norm(s: str) -> str:
    import unicodedata
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", " ", s.lower()).strip()


def _surname(name: str) -> str:
    parts = _norm(name).split()
    return parts[-1] if parts else ""


# ── FANDUEL: the full event menu, read once per match ───────────────────────
def _fanduel(player: str, opponent: str, best_of: int) -> dict:
    """{moneyline_p, set_p3, set_runners, total_line, total_p_over} from the
    full FanDuel menu, or {} when the book has no such event. Never raises."""
    out = {}
    try:
        from ..api import book_odds
        raw = book_odds.markets_full_for(player, opponent)
    except Exception as exc:  # noqa: BLE001
        logger.info("SIGNAL market | fanduel unavailable: %s", str(exc)[:120])
        return out
    if not raw.get("found"):
        return out
    me = _surname(player)
    for m in raw.get("markets") or []:
        mt = (m.get("marketType") or "")
        name = (m.get("marketName") or "")
        runners = m.get("runners") or []
        if mt == "MATCH_BETTING" and len(runners) == 2:
            ps = _devig([_dec(runners[0].get("decimal")), _dec(runners[1].get("decimal"))])
            if len(ps) == 2:
                mine = me in _norm(runners[0].get("name") or "")
                out["moneyline_p"] = ps[0] if mine else ps[1]
                out["moneyline_decimal"] = [runners[0].get("decimal"), runners[1].get("decimal")]
        elif mt == "SET_BETTING" or "set betting" in name.lower():
            # MATCH set scores only: 2-0 / 2-1 / 1-2 / 0-2 (best of 3) or the
            # 3-x family (best of 5). A "Set 1 Correct Score" market carries
            # game scores like 6-4 and 7-6 and must not be read as sets — it
            # was, on the first verification run, and said P(distance) = 0.
            win_sets = (best_of + 1) // 2
            scored = []
            for r in runners:
                mm = _SCORE.search(r.get("name") or "")
                d = _dec(r.get("decimal"))
                if not (mm and d):
                    continue
                a, b = int(mm.group(1)), int(mm.group(2))
                if max(a, b) != win_sets or a == b or a + b > best_of:
                    continue
                scored.append((a, b, d, r.get("name")))
            if len(scored) >= 2 and "set_p3" not in out:
                ps = _devig([s[2] for s in scored])
                p_dist = sum(p for (a, b, _, _), p in zip(scored, ps) if a + b == best_of)
                out["set_p3"] = p_dist
                out["set_expected"] = sum((a + b) * p for (a, b, _, _), p in zip(scored, ps))
                out["set_market"] = name
                out["set_runners"] = [{"score": f"{a}-{b}", "decimal": d, "p": round(p, 4)}
                                      for (a, b, d, _), p in zip(scored, ps)]
        elif mt == "MATCH_TOTAL_GAMES" or name.lower().startswith("match total games"):
            over = next((r for r in runners if (r.get("name") or "").lower().startswith("over")), None)
            under = next((r for r in runners if (r.get("name") or "").lower().startswith("under")), None)
            if over and under:
                # The line sits on the runner's handicap, or in its name
                # ("Over 22.5"), or in the market name — FanDuel is not
                # consistent, and a 0 handicap is "not here", not a line.
                line = None
                for cand in (over.get("handicap"), over.get("name"), name):
                    mm = re.search(r"(\d+(?:\.\d+)?)", str(cand or ""))
                    if mm and float(mm.group(1)) > 0:
                        line = float(mm.group(1))
                        break
                ps = _devig([_dec(over.get("decimal")), _dec(under.get("decimal"))])
                if line is not None and len(ps) == 2 and "total_line" not in out:
                    out["total_line"] = line
                    out["total_p_over"] = ps[0]
    return out


# ── THE CAPTURE ──────────────────────────────────────────────────────────────
def capture(player: str, opponent: str, prop_type: str, tour: str, match_format: str,
            sofascore_ml: dict, model_wp: float, current_wp: float,
            decompress) -> dict:
    """Read every source, propose the shadow win probability and P(3 sets).

    sofascore_ml  the dict get_match_moneyline_prob returned for this match
    model_wp      the model's own win probability (0-1) for the selected player
    current_wp    the win probability the posted projection actually used
    decompress    props.decompress_win_prob, applied to model_wp as production does
    """
    captured_at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    best_of = 5 if match_format == "best_of_5" else 3
    sources = []
    inputs = {"captured_at": captured_at, "best_of": best_of, "sources": sources,
              "model_wp": round(model_wp, 4) if isinstance(model_wp, (int, float)) else None,
              "current_wp": round(current_wp, 4) if isinstance(current_wp, (int, float)) else None}

    # Sofascore — the existing anchor's own read, with the raw prices it came from.
    ss = sofascore_ml if isinstance(sofascore_ml, dict) else {}
    start = ss.get("start_timestamp")
    inputs["start_timestamp"] = start
    if isinstance(start, (int, float)) and time.time() >= float(start):
        return missing("match already started — prices not usable", **inputs)
    if ss.get("opponent_matches") is False:
        inputs["sofascore"] = {"skipped": "next event is a different opponent"}
    elif isinstance(ss.get("market_p1"), (int, float)):
        sources.append({"book": "sofascore", "p": round(float(ss["market_p1"]), 4),
                        "decimal": [ss.get("dec_p1"), ss.get("dec_p2")],
                        "overround": ss.get("overround")})
    else:
        inputs["sofascore"] = {"missing": ss.get("reason") or "no moneyline"}

    fd = _fanduel(player, opponent, best_of)
    if isinstance(fd.get("moneyline_p"), (int, float)):
        sources.append({"book": "fanduel", "p": round(fd["moneyline_p"], 4),
                        "decimal": fd.get("moneyline_decimal")})
    else:
        inputs["fanduel"] = {"missing": "no match-betting market"}
    if "set_p3" in fd:
        inputs["set_betting"] = {"book": "fanduel", "market": fd.get("set_market"),
                                 "p_distance": round(fd["set_p3"], 4),
                                 "expected_sets": round(fd["set_expected"], 3),
                                 "runners": fd["set_runners"]}
    if "total_line" in fd:
        inputs["total_games"] = {"book": "fanduel", "line": fd["total_line"],
                                 "p_over": round(fd["total_p_over"], 4),
                                 "allowed_for_this_prop": prop_type not in PROPS_NO_TOTALS}

    if not sources:
        return missing("no moneyline from any book", **inputs)
    if not isinstance(model_wp, (int, float)) or not isinstance(current_wp, (int, float)):
        return missing("no model win probability to blend", **inputs)

    median_p = statistics.median(s["p"] for s in sources)
    proposed = MARKET_WEIGHT * median_p + (1.0 - MARKET_WEIGHT) * float(decompress(model_wp))
    wp_shadow, capped = clamp_win_prob(float(current_wp), proposed)

    # P(3 sets) readings: set betting (when present) and the total line (when
    # allowed for this prop). The rule-based reading from the shadow win
    # probability is added by the caller, which owns project_total_games.
    p3_readings = {}
    if "set_p3" in fd:
        p3_readings["set_betting"] = round(fd["set_p3"], 4)
    if "total_line" in fd and prop_type not in PROPS_NO_TOTALS:
        try:
            from ..calculations.props import p3_from_match_total
            p3 = p3_from_match_total(fd["total_line"], tour=tour, level="main")
            if isinstance(p3, (int, float)):
                p3_readings["total_line"] = round(float(p3), 4)
        except Exception:  # noqa: BLE001
            pass

    return {
        "missing": False, "reason": None, "inputs": inputs,
        "market_median": round(median_p, 4), "books": len(sources),
        "wp_proposed": round(proposed, 4), "wp_shadow": round(wp_shadow, 4),
        "adjustment": {"win_prob_pts": round(100.0 * (wp_shadow - float(current_wp)), 2)},
        "capped": capped, "p3_readings": p3_readings,
        "projection_only": None,            # filled by the caller
    }


def expected_sets_shadow(cap: dict, rule_expected_sets, best_of: int) -> float | None:
    """Median of the available P(distance) readings -> expected sets.
    rule_expected_sets is the length model's own answer at the shadow win
    probability; it is always one of the readings when available."""
    readings = dict(cap.get("p3_readings") or {})
    if isinstance(rule_expected_sets, (int, float)):
        base = 3.0 if best_of == 5 else 2.0
        readings["rule"] = max(0.0, min(1.0, float(rule_expected_sets) - base))
    if not readings:
        return rule_expected_sets if isinstance(rule_expected_sets, (int, float)) else None
    p = statistics.median(readings.values())
    cap["p3_readings"] = {k: round(v, 4) for k, v in readings.items()}
    cap["p3_used"] = round(p, 4)
    # Best-of-5 expected sets lie in [3, 5]; a single "distance" probability
    # spreads over 4 and 5, so take the midpoint of the extra sets.
    return (2.0 + p) if best_of == 3 else (3.0 + 2.0 * p * 0.75)
