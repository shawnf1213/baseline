"""
Signal 7 — motivation and situation (shadow). FREEZE_LOG entry 17, Phase 7.

Phase 0 spec: defending champion, home country, first match back after 30+
days, recent retirements, qualifier in the main draw; CONFIDENCE ONLY. Points
defended are skipped (operator ruling, 2026-10-14).

WHAT IT READS, all from data already in hand — nothing is fetched:

    home country        the player's country against the venue table's
                        country for the tournament. Nationality comes from
                        the durable search cache (the board resolves every
                        player through search) or ONE read of Sofascore's
                        /team/{id} made by the paced prefetch job (06:45 and
                        12:15 ET) and cached forever; never fetched at pick
                        time — the event payload carries no country
    defending champion  the results corpus: the Final of the same tournament
                        (the venue row's unique tournament ids) 300-430 days
                        before this match, won by the player
    first match back    30 or more days since the player's previous match
                        (the match history the projection fetched)
    recent retirement   a loss by retirement or default (status 92 / 93) in
                        the corpus within the last 30 days
    qualifier           qualifying matches this week and this match is not a
                        qualifying match

Each flag is logged for BOTH players; only the player's flags adjust, and
only confidence. The sign follows the lean: a lean that needs the player to
perform (OVER on Aces, Break Points Won, Fantasy Score, Player Total Games
Won, Break Points Saved; UNDER on Double Faults) is "performance-positive",
the opposite lean is "performance-negative"; Total Games has no side and
logs the flags with no adjustment.

THE PROPOSAL (declared, provisional; the weekly evaluation grades each flag
on its own by the hit rate of the picks it fired on):

    flag                 performance-positive lean   performance-negative lean
    home country         +2                          −2
    defending champion   +2                          −2
    first match back     −3                           0
    recent retirement    −4                          −2
    qualifier            +1                           0

Summed and capped at ±6 confidence points (the program cap); `confidence_only`
is the posted confidence plus the capped sum, clamped to 0-100 and rounded as
the posted number is. The projection and lean are untouched.
"""
from __future__ import annotations

import json
import time

from . import clamp_confidence, missing

RUST_DAYS = 30
RETIRE_DAYS = 30
CHAMPION_LO_D, CHAMPION_HI_D = 300, 430
EFFECTS = {"home": (2, -2), "defending_champion": (2, -2), "first_match_back": (-3, 0),
           "recent_retirement": (-4, -2), "qualifier": (1, 0)}
POSITIVE_OVER = {"Aces", "Break Points Won", "Fantasy Score", "Player Total Games Won", "Break Points Saved"}
NEGATIVE_OVER = {"Double Faults"}        # an OVER here needs the player to play badly


COUNTRY_KEY = "player_country:%s"


def _search_cache_country(pid) -> dict | None:
    """Nationality from the durable search cache (`ss_search:*` rows carry
    countryAcr / countryCode per player the board has ever resolved)."""
    from .. import database
    spid = str(pid)
    for rows in database.cache_values_with_prefix("ss_search:", limit=20000):
        if not isinstance(rows, list):
            continue
        for e in rows:
            if isinstance(e, dict) and str(e.get("id")) == spid and (e.get("countryAcr") or e.get("countryCode")):
                return {"alpha3": (e.get("countryAcr") or None), "alpha2": (e.get("countryCode") or None),
                        "name": None, "source": "search cache"}
    return None


def player_country(pid, fetch: bool = False, stats: dict = None) -> dict | None:
    """The player's country, cached forever as `player_country:{id}`.

    At pick time (`fetch=False`) this reads the cache only, then the durable
    search cache; a player neither knows is logged missing. The paced prefetch
    job (`fetch=True`, 06:45 and 12:15 ET) fills the gaps with ONE read of
    Sofascore's /team/{id} per unseen player through the throttled client —
    the near-events payload the moneyline read uses carries no country, so
    this is the one place nationality comes from."""
    from .. import database
    if pid is None:
        return None
    key = COUNTRY_KEY % pid
    v = database.cache_get(key)
    if isinstance(v, dict) and (v.get("alpha2") or v.get("alpha3")):
        return v
    v = _search_cache_country(pid)
    if v:
        database.cache_set(key, v)
        return v
    if not fetch:
        return None
    from ..api import sofascore_client as sc
    data, status = sc._get(f"{sc.BASE_URL}/team/{int(pid)}", with_status=True)
    if stats is not None:
        stats["country_requests"] = stats.get("country_requests", 0) + 1
        try:
            stats["bytes_est"] = stats.get("bytes_est", 0) + (len(json.dumps(data, separators=(",", ":")))
                                                              if isinstance(data, (dict, list)) else 0)
        except Exception:  # noqa: BLE001
            pass
    c = ((data or {}).get("team") or {}).get("country") if isinstance(data, dict) else None
    if isinstance(c, dict) and (c.get("alpha2") or c.get("alpha3")):
        v = {"alpha3": c.get("alpha3"), "alpha2": c.get("alpha2"), "name": c.get("name"), "source": "sofascore team"}
        database.cache_set(key, v)
        return v
    if status in (200, 404):
        database.cache_set(key, {"alpha3": None, "alpha2": None, "name": None, "source": "none (%s)" % status})
    return None


def lean_side(prop_type: str, lean) -> str | None:
    """'positive' when the lean needs the player to perform, 'negative' when
    it needs them to struggle, None when the prop has no side."""
    ln = (lean or "").upper()
    if ln not in ("OVER", "UNDER"):
        return None
    if prop_type in POSITIVE_OVER:
        return "positive" if ln == "OVER" else "negative"
    if prop_type in NEGATIVE_OVER:
        return "negative" if ln == "OVER" else "positive"
    return None


def _alpha2(country: dict | None) -> str | None:
    if not isinstance(country, dict):
        return None
    a2 = (country.get("alpha2") or "").upper()
    if a2:
        return a2
    a3 = (country.get("alpha3") or "").upper()
    if a3:
        try:
            from ..api.sofascore_client import _IOC_TO_ALPHA2
            return _IOC_TO_ALPHA2.get(a3) or None
        except Exception:  # noqa: BLE001
            return None
    return None


def _venue_cc(venue: dict | None) -> str | None:
    if not isinstance(venue, dict):
        return None
    cc = (venue.get("country_code") or venue.get("cc") or "").upper()
    return cc or None


def _flags(player_id, matches: list, start_ts: float, country: dict | None, venue: dict | None,
           this_is_qualifying: bool) -> dict:
    """The five flags for one player, each with the fact behind it or why it
    is missing."""
    from .. import database
    out = {"missing": []}
    # home country
    pcc, vcc = _alpha2(country), _venue_cc(venue)
    if pcc and vcc:
        out["home"] = {"flag": pcc == vcc, "player": pcc, "venue": vcc}
    else:
        out["home"] = {"flag": None}
        out["missing"].append("home (%s)" % ("player country unknown" if not pcc else "venue country unknown"))
    # defending champion
    uids = []
    try:
        uids = json.loads((venue or {}).get("unique_ids") or "[]") or []
    except Exception:  # noqa: BLE001
        uids = []
    if uids:
        finals = database.tennis_tournament_finals(uids, int(start_ts - CHAMPION_HI_D * 86400),
                                                   int(start_ts - CHAMPION_LO_D * 86400))
        if finals:
            won = [f for f in finals if str(f.get("winner_id")) == str(player_id)]
            out["defending_champion"] = {"flag": bool(won),
                                         "last_final": {k: finals[0].get(k) for k in ("day", "tournament", "winner_name")}}
        else:
            out["defending_champion"] = {"flag": None}
            out["missing"].append("defending champion (no final of this tournament in the corpus for last season)")
    else:
        out["defending_champion"] = {"flag": None}
        out["missing"].append("defending champion (tournament not in the venue table)")
    # first match back
    prev = [m for m in (matches or []) if isinstance(m, dict) and isinstance(m.get("timestamp"), (int, float))
            and 0 < float(m["timestamp"]) < float(start_ts)]
    if prev:
        last = max(float(m["timestamp"]) for m in prev)
        days = (float(start_ts) - last) / 86400.0
        out["first_match_back"] = {"flag": days >= RUST_DAYS, "days_since_last_match": round(days, 1)}
    else:
        out["first_match_back"] = {"flag": None}
        out["missing"].append("first match back (no match history)")
    # recent retirement (corpus: status 92 retired / 93 defaulted, as a loss)
    rows = database.tennis_matches_for_player(player_id, limit=30, since_ts=int(start_ts - RETIRE_DAYS * 86400))
    rows = [r for r in rows if isinstance(r.get("start_timestamp"), (int, float)) and r["start_timestamp"] < start_ts]
    if rows:
        ret = [r for r in rows if r.get("status_code") in (92, 93)
               and ((r.get("side") == "home") != (r.get("winner") == 1))]
        out["recent_retirement"] = {"flag": bool(ret), "matches_checked": len(rows),
                                    "last": ({"day": ret[0].get("day"), "tournament": ret[0].get("tournament"),
                                              "status": ret[0].get("status_code")} if ret else None)}
    else:
        out["recent_retirement"] = {"flag": False, "matches_checked": 0,
                                    "note": "no corpus result in the window; a player who has not played cannot have retired"}
    # qualifier in the main draw
    try:
        from .fatigue import player_profile
        prof = player_profile(matches or [], float(start_ts), "")
        q = prof.get("qualifying_this_week")
        out["qualifier"] = ({"flag": (q > 0) and not this_is_qualifying, "qualifying_matches_this_week": q}
                            if isinstance(q, int) else {"flag": None})
        if not isinstance(q, int):
            out["missing"].append("qualifier (no match history)")
    except Exception:  # noqa: BLE001
        out["qualifier"] = {"flag": None}
        out["missing"].append("qualifier (profile failed)")
    return out


def capture(player_id, opponent_id, p_matches: list, o_matches: list, start_ts, p_country, o_country,
            venue: dict | None, this_is_qualifying: bool, prop_type: str, lean, confidence) -> dict:
    st = float(start_ts) if isinstance(start_ts, (int, float)) and start_ts > 0 else time.time()
    side = lean_side(prop_type, lean)
    # Nationality: the caller's value when it has one, else the cache the
    # paced prefetch fills (never a fetch at pick time).
    try:
        p_country = p_country or player_country(player_id)
        o_country = o_country or player_country(opponent_id)
    except Exception:  # noqa: BLE001
        pass
    inputs = {"start_timestamp": int(st), "lean_side": side, "effects": EFFECTS,
              "venue": ({k: (venue or {}).get(k) for k in ("city", "country", "country_code", "matched_by")}
                        if venue else None)}
    try:
        inputs["player"] = _flags(player_id, p_matches, st, p_country, venue, this_is_qualifying)
        inputs["opponent"] = _flags(opponent_id, o_matches, st, o_country, venue, False)
    except Exception as exc:  # noqa: BLE001
        return dict(missing("flags failed: %s" % str(exc)[:100], **inputs), applies=True)
    if side is None:
        return {"applies": False, "missing": False,
                "reason": "%s has no performance side; flags logged, no adjustment" % prop_type,
                "inputs": inputs, "adjustment": None, "projection_only": None, "confidence_only": None,
                "capped": False}
    if not isinstance(confidence, (int, float)):
        return dict(missing("no posted confidence", **inputs), applies=True)
    parts, total = {}, 0
    for name, (pos, neg) in EFFECTS.items():
        f = (inputs["player"].get(name) or {}).get("flag")
        if f is True:
            v = pos if side == "positive" else neg
            parts[name] = v
            total += v
    conf_only, capped = clamp_confidence(float(confidence), float(confidence) + total)
    return {"applies": True, "missing": False, "reason": None, "inputs": inputs,
            "flags_fired": parts, "adjustment": {"confidence_pts": total, "confidence_pts_capped": round(conf_only - float(confidence), 1)},
            "capped": capped, "projection_only": None, "confidence_only": int(round(conf_only)),
            "current": {"confidence": confidence, "lean": lean}}
